"""Unit tests for GH Archive, Bluesky, Hacker News, package, trust connectors, and API rate limiter."""

from __future__ import annotations

import gzip
import io
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from stackpulse import EntityResolver, load_seed_catalog
from stackpulse.api.main import create_app
from stackpulse.connectors.gh_archive import (
    build_athena_export_sql,
    build_silver_events_daily_sql,
    export_and_fetch_gh_archive_day,
    fetch_gh_archive_day_via_query_results,
    parse_athena_json_lines,
    parse_s3_uri,
)
from stackpulse.connectors.packages import (
    compute_cumulative_delta,
    fetch_crates_total,
    fetch_dockerhub_total,
    fetch_npm_range,
    fetch_pypi_range,
)
from stackpulse.connectors.social import (
    extract_hashtags_from_bsky_record,
    extract_urls_from_bsky_record,
    fetch_bluesky_public_mentions,
    fetch_hn_mentions,
    match_bluesky_post_row,
)
from stackpulse.connectors.trust import fetch_deps_dev_advisories, fetch_openssf_scorecard

SEED_PATH = Path(__file__).resolve().parent.parent / "seed" / "projects.yaml"


def _resolver() -> EntityResolver:
    return EntityResolver(load_seed_catalog(SEED_PATH))


def test_parse_s3_uri_and_athena_export_sql() -> None:
    assert parse_s3_uri("s3://stackpulse-exports/gh/date_day=2026-12-26/") == (
        "stackpulse-exports",
        "gh/date_day=2026-12-26/",
    )
    with pytest.raises(ValueError):
        parse_s3_uri("https://example.com/bucket")

    sql = build_athena_export_sql(
        source_table="gh_archive.int_repo_daily_stats",
        target_s3_prefix="s3://stackpulse-exports/gh",
        date_day=date(2026, 12, 26),
        repo_ids=[141492576, 100, 141492576],
    )
    assert "FROM gh_archive.int_repo_daily_stats" in sql
    assert "WHERE date_day = DATE '2026-12-26'" in sql
    assert "repo_id IN (100, 141492576)" in sql
    assert "s3://stackpulse-exports/gh/date_day=2026-12-26/" in sql


def test_build_silver_events_daily_sql_bounds_day_and_categories() -> None:
    sql = build_silver_events_daily_sql(
        source_table="gh_archive_silver.silver_events",
        date_day=date(2026, 12, 26),
        repo_ids=[141492576, 60246359],
    )
    assert "FROM gh_archive_silver.silver_events" in sql
    assert "TIMESTAMP '2026-12-26 00:00:00'" in sql
    assert "TIMESTAMP '2026-12-27 00:00:00'" in sql
    assert "repo_id IN (60246359, 141492576)" in sql
    assert "WatchEvent" in sql and "ReleaseEvent" in sql and "PullRequestReviewCommentEvent" in sql


def test_contributors_exclude_star_only_accounts() -> None:
    day = date(2026, 12, 26)
    silver_sql = build_silver_events_daily_sql(
        source_table="gh_archive_silver.silver_events", date_day=day, repo_ids=[1]
    )
    assert "count(DISTINCT CASE WHEN event_type <> 'WatchEvent' THEN actor_id END) AS unique_contributors" in silver_sql

    # Pre-aggregated tables cannot separate star-only accounts, so the signal stays unknown
    export_sql = build_athena_export_sql(
        source_table="t", target_s3_prefix="s3://b/p", date_day=day, repo_ids=[1]
    )
    assert "unique_contributors" not in export_sql
    rows = parse_athena_json_lines(
        '{"repo_id": 1, "repo_name": "duckdb/duckdb", "date_day": "2026-12-26", "star_count": 9000}',
        repo_id_to_project={1: "duckdb"},
    )
    assert rows[0].star_count == 9000
    assert rows[0].unique_contributors is None


def test_parse_athena_json_lines_skips_unknown_repos() -> None:
    raw = (
        '{"repo_id": 141492576, "repo_name": "duckdb/duckdb", "date_day": "2026-12-26", '
        '"star_count": 77, "fork_count": 10, "code_event_count": 40, "issue_count": 5, '
        '"release_count": 1, "unique_contributors": 22, "total_events": 155}\n'
        '{"repo_id": 999999, "repo_name": "other/repo", "date_day": "2026-12-26", "star_count": 999}\n'
    )
    rows = parse_athena_json_lines(raw, repo_id_to_project={141492576: "duckdb"})
    assert len(rows) == 1
    assert rows[0].project_id == "duckdb"
    assert rows[0].star_count == 77
    assert rows[0].release_count == 1


def test_export_and_fetch_gh_archive_day_clears_prefix_and_reads_gzip() -> None:
    calls: list[str] = []

    class FakeAthena:
        def __init__(self, state: str = "SUCCEEDED", scanned: int = 1024) -> None:
            self._state = state
            self._scanned = scanned
            self._polls = 0

        def start_query_execution(self, **kwargs: Any) -> dict[str, Any]:
            calls.append(f"start:{kwargs['WorkGroup']}")
            return {"QueryExecutionId": "qid-1"}

        def get_query_execution(self, **kwargs: Any) -> dict[str, Any]:
            self._polls += 1
            if self._polls == 1 and self._state == "SUCCEEDED":
                return {"QueryExecution": {"Status": {"State": "RUNNING"}}}
            return {
                "QueryExecution": {
                    "Status": {"State": self._state, "StateChangeReason": "boom"},
                    "Statistics": {"DataScannedInBytes": self._scanned},
                }
            }

    payload = (
        '{"repo_id": 141492576, "repo_name": "duckdb/duckdb", "date_day": "2026-12-26", '
        '"star_count": 55, "unique_contributors": 18, "total_events": 120}\n'
    ).encode("utf-8")
    gz_payload = gzip.compress(payload)

    class FakeS3:
        def __init__(self) -> None:
            self._listed = 0

        def list_objects_v2(self, **kwargs: Any) -> dict[str, Any]:
            self._listed += 1
            if self._listed == 1:
                return {"Contents": [{"Key": "gh/date_day=2026-12-26/stale.json"}]}
            return {
                "Contents": [
                    {"Key": "gh/date_day=2026-12-26/part-000.json.gz"},
                    {"Key": "gh/date_day=2026-12-26/part-000.json.gz.metadata"},
                ]
            }

        def delete_objects(self, **kwargs: Any) -> dict[str, Any]:
            calls.append("delete_old")
            return {}

        def get_object(self, **kwargs: Any) -> dict[str, Any]:
            assert kwargs["Key"].endswith("part-000.json.gz")
            return {"Body": io.BytesIO(gz_payload)}

    rows = export_and_fetch_gh_archive_day(
        source_table="gh_archive.int_repo_daily_stats",
        target_s3_prefix="s3://stackpulse-exports/gh",
        athena_database="gh_archive_silver",
        athena_workgroup="gh-archive",
        date_day=date(2026, 12, 26),
        repo_id_to_project={141492576: "duckdb"},
        athena_client=FakeAthena(),
        s3_client=FakeS3(),
        poll_interval_seconds=0.0,
    )
    assert calls == ["delete_old", "start:gh-archive"]
    assert len(rows) == 1
    assert rows[0].project_id == "duckdb" and rows[0].star_count == 55

    with pytest.raises(RuntimeError, match="scan cutoff"):
        export_and_fetch_gh_archive_day(
            source_table="t",
            target_s3_prefix="s3://b/p",
            athena_database="db",
            athena_workgroup="wg",
            date_day=date(2026, 12, 26),
            repo_id_to_project={1: "duckdb"},
            scan_cutoff_bytes=500,
            athena_client=FakeAthena(scanned=999),
            s3_client=FakeS3(),
            poll_interval_seconds=0.0,
        )

    with pytest.raises(RuntimeError, match="FAILED"):
        export_and_fetch_gh_archive_day(
            source_table="t",
            target_s3_prefix="s3://b/p",
            athena_database="db",
            athena_workgroup="wg",
            date_day=date(2026, 12, 26),
            repo_id_to_project={1: "duckdb"},
            athena_client=FakeAthena(state="FAILED"),
            s3_client=FakeS3(),
            poll_interval_seconds=0.0,
        )


def test_fetch_gh_archive_day_via_query_results_parses_silver_events() -> None:
    captured_sql: list[str] = []

    class FakeAthena:
        def start_query_execution(self, **kwargs: Any) -> dict[str, Any]:
            captured_sql.append(kwargs["QueryString"])
            return {"QueryExecutionId": "qid-silver"}

        def get_query_execution(self, **kwargs: Any) -> dict[str, Any]:
            return {
                "QueryExecution": {
                    "Status": {"State": "SUCCEEDED"},
                    "Statistics": {"DataScannedInBytes": 4096},
                }
            }

        def get_query_results(self, **kwargs: Any) -> dict[str, Any]:
            cols = [
                "repo_id",
                "repo_name",
                "date_day",
                "star_count",
                "fork_count",
                "code_event_count",
                "issue_count",
                "release_count",
                "unique_contributors",
                "total_events",
            ]
            return {
                "ResultSet": {
                    "Rows": [
                        {"Data": [{"VarCharValue": c} for c in cols]},
                        {
                            "Data": [
                                {"VarCharValue": "141492576"},
                                {"VarCharValue": "duckdb/duckdb"},
                                {"VarCharValue": "2026-12-26"},
                                {"VarCharValue": "88"},
                                {"VarCharValue": "12"},
                                {"VarCharValue": "60"},
                                {"VarCharValue": "9"},
                                {"VarCharValue": "1"},
                                {"VarCharValue": "34"},
                                {"VarCharValue": "204"},
                            ]
                        },
                    ]
                }
            }

    rows = fetch_gh_archive_day_via_query_results(
        source_table="gh_archive_silver.silver_events",
        athena_database="gh_archive_silver",
        athena_workgroup="gh-archive",
        date_day=date(2026, 12, 26),
        repo_id_to_project={141492576: "duckdb"},
        athena_client=FakeAthena(),
        poll_interval_seconds=0.0,
    )
    assert "FROM gh_archive_silver.silver_events" in captured_sql[0]
    assert len(rows) == 1
    assert rows[0].project_id == "duckdb"
    assert rows[0].unique_contributors == 34
    assert rows[0].total_events == 204


def test_athena_export_sql_rejects_empty_repo_ids_or_non_s3() -> None:
    with pytest.raises(ValueError):
        build_athena_export_sql(
            source_table="t", target_s3_prefix="s3://b/p", date_day=date(2026, 12, 26), repo_ids=[]
        )
    with pytest.raises(ValueError):
        build_athena_export_sql(
            source_table="t", target_s3_prefix="https://example.com", date_day=date(2026, 12, 26), repo_ids=[1]
        )


def test_bluesky_post_row_matching_and_delete_skip() -> None:
    resolver = _resolver()
    rev_time = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)

    deleted_row = {
        "uri": "at://did:plc:abc/app.bsky.feed.post/1",
        "rev": "rev1",
        "rev_time": rev_time,
        "did": "did:plc:abc",
        "operation": "delete",
        "record": None,
        "hashtags": [],
    }
    assert match_bluesky_post_row(deleted_row, resolver) == []

    create_row = {
        "uri": "at://did:plc:abc/app.bsky.feed.post/2",
        "rev": "rev2",
        "rev_time": rev_time,
        "did": "did:plc:abc",
        "operation": "create",
        "record": {
            "text": "DuckDB 2.0 benchmark shows 2x faster Parquet scans!",
            "facets": [
                {"features": [{"uri": "https://github.com/duckdb/duckdb/releases/tag/v2.0.0"}]}
            ],
        },
        "hashtags": ["duckdb"],
    }
    urls = extract_urls_from_bsky_record(create_row["record"])
    assert urls == ["https://github.com/duckdb/duckdb/releases/tag/v2.0.0"]

    matched = match_bluesky_post_row(create_row, resolver)
    assert len(matched) == 1
    assert matched[0].project_id == "duckdb"
    assert matched[0].source == "bluesky"
    assert matched[0].source_event_id == "at://did:plc:abc/app.bsky.feed.post/2#rev2"
    assert matched[0].match_confidence == 1.0
    assert set(matched[0].topic_tags) == {"benchmark", "release"}


def test_bluesky_public_search_fallback() -> None:
    resolver = _resolver()

    def ok_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.bsky.app"  # the public.api host blocks searchPosts
        return httpx.Response(
            200,
            json={
                "posts": [
                    {
                        "uri": "at://did:plc:xyz/app.bsky.feed.post/99",
                        "cid": "bafycid99",
                        "indexedAt": "2026-12-26T14:05:00Z",
                        "author": {"handle": "alice.bsky.social"},
                        "record": {
                            "text": "Testing ClickHouse release benchmark #clickhouse",
                            "createdAt": "2020-01-01T00:00:00Z",  # untrusted client timestamp
                            "facets": [
                                {"features": [{"$type": "app.bsky.richtext.facet#tag", "tag": "clickhouse"}]},
                                {"features": [{"uri": "https://github.com/ClickHouse/ClickHouse/releases"}]},
                            ],
                        },
                    }
                ]
            },
        )

    since = datetime(2026, 12, 26, 13, 0, tzinfo=timezone.utc)
    with httpx.Client(transport=httpx.MockTransport(ok_handler)) as client:
        rows = fetch_bluesky_public_mentions("ClickHouse", since_time=since, resolver=resolver, client=client)

    assert len(rows) == 1
    assert rows[0].project_id == "clickhouse"
    assert rows[0].source == "bluesky"
    assert rows[0].source_event_id == "at://did:plc:xyz/app.bsky.feed.post/99#bafycid99"
    assert rows[0].event_time.year == 2026  # used server indexedAt, not client createdAt
    assert extract_hashtags_from_bsky_record({"facets": [{"features": [{"$type": "app.bsky.richtext.facet#tag", "tag": "#DuckDB"}]}]}) == ["DuckDB"]



@pytest.mark.parametrize("status_code", [403, 404, 429, 503])
def test_bluesky_public_search_error_is_not_an_empty_result(status_code: int) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(status_code, json={"error": "blocked"}))
    with httpx.Client(transport=transport) as client, pytest.raises(httpx.HTTPStatusError):
        fetch_bluesky_public_mentions(
            "ClickHouse",
            since_time=datetime(2026, 12, 26, 13, 0, tzinfo=timezone.utc),
            resolver=_resolver(),
            client=client,
        )


def test_hn_algolia_connector_resolves_hits() -> None:
    resolver = _resolver()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "hits": [
                    {
                        "objectID": "429991",
                        "title": "Apache Iceberg v3 release notes",
                        "url": "https://github.com/apache/iceberg/releases",
                        "author": "data_eng",
                        "created_at_i": 1798243200,
                    },
                    {
                        "objectID": "429992",
                        "title": "Fresh iceberg lettuce farming tips",
                        "url": "https://example.com/salad",
                        "author": "farmer",
                        "created_at_i": 1798243300,
                    },
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        rows = fetch_hn_mentions("Iceberg", since_epoch=1798200000, resolver=resolver, client=client)

    assert len(rows) == 1
    assert rows[0].project_id == "apache-iceberg"
    assert rows[0].source == "hackernews"
    assert rows[0].source_event_id == "429991"
    assert rows[0].match_confidence == 1.0


def test_cumulative_delta_handles_missing_prior_and_resets_honestly() -> None:
    assert compute_cumulative_delta(1500, None) is None
    assert compute_cumulative_delta(1500, 1000) == 500
    assert compute_cumulative_delta(900, 1000) is None


def test_package_connectors_parse_mock_responses() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "pypistats.org" in url:
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"category": "without_mirrors", "date": "2026-12-20", "downloads": 1},
                        {"category": "without_mirrors", "date": "2026-12-25", "downloads": 111},
                        {"category": "without_mirrors", "date": "2026-12-26", "downloads": 222},
                    ]
                },
            )
        if "api.npmjs.org" in url:
            assert "/range/2026-12-25:2026-12-26/@duckdb/duckdb-wasm" in url
            return httpx.Response(
                200,
                json={
                    "downloads": [
                        {"day": "2026-12-25", "downloads": 333},
                        {"day": "2026-12-26", "downloads": 0},  # not processed yet
                    ]
                },
            )
        if "crates.io" in url:
            assert "stackpulse" in request.headers.get("User-Agent", "")
            return httpx.Response(200, json={"crate": {"downloads": 987654}})
        if "hub.docker.com" in url:
            return httpx.Response(200, json={"pull_count": 55000000})
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        start, end = date(2026, 12, 25), date(2026, 12, 26)
        assert fetch_pypi_range("duckdb", start, end, client) == {start: 111, end: 222}
        assert fetch_npm_range("@duckdb/duckdb-wasm", start, end, client) == {start: 333}
        assert fetch_crates_total("duckdb", client) == 987654
        assert fetch_dockerhub_total("clickhouse/clickhouse-server", client) == 55000000


def test_package_connectors_separate_missing_packages_from_errors() -> None:
    day = date(2026, 12, 26)
    with httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(404))) as client:
        assert fetch_pypi_range("gone", day, day, client) == {}
        assert fetch_crates_total("gone", client) is None
    with httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(429))) as client:
        with pytest.raises(httpx.HTTPStatusError):
            fetch_npm_range("duckdb", day, day, client)
        with pytest.raises(httpx.HTTPStatusError):
            fetch_dockerhub_total("a/b", client)


def test_trust_connectors_parse_scorecard_and_deps_dev() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "api.securityscorecards.dev" in url:
            return httpx.Response(
                200,
                json={
                    "date": "2026-12-21",
                    "score": 8.4,
                    "checks": [{"name": "Maintained", "score": 10}, {"name": "Branch-Protection", "score": 8}],
                },
            )
        if url.endswith("/packages/duckdb"):
            return httpx.Response(
                200,
                json={"versions": [{"versionKey": {"version": "2.0.0"}, "isDefault": True}]},
            )
        if url.endswith("/versions/2.0.0"):
            return httpx.Response(
                200,
                json={"advisoryKeys": [{"id": "GHSA-0001"}]},
            )
        return httpx.Response(404)

    snap_date = date(2026, 12, 26)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        sc = fetch_openssf_scorecard("duckdb", "duckdb/duckdb", snap_date, client)
        dd = fetch_deps_dev_advisories("duckdb", system="PYPI", package_name="duckdb", snapshot_date=snap_date, client=client)

    assert sc is not None
    assert sc.score == 8.4
    assert sc.details["checks"]["Maintained"] == 10
    assert dd is not None
    assert dd.open_advisories == 1
    assert dd.details["version"] == "2.0.0"


def test_api_rate_limiter_enforces_rpm_and_exempts_health(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STACKPULSE_RATE_LIMIT_RPM", "2")
    monkeypatch.delenv("STACKPULSE_DATABASE_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)

    client = TestClient(create_app())
    assert client.get("/api/v1/projects?range=invalid").status_code == 400
    assert client.get("/api/v1/projects?range=invalid").status_code == 400
    limited = client.get("/api/v1/projects?range=invalid")
    assert limited.status_code == 429
    assert limited.headers.get("Retry-After") == "60"

    # /api/v1/health is exempt from rate limiting (503 because DB URL unset, never 429)
    assert client.get("/api/v1/health").status_code == 503


def test_ingest_social_cli_entrypoint_invokes_main() -> None:
    import subprocess
    import sys

    proc = subprocess.run(
        [sys.executable, "-m", "stackpulse.jobs.ingest_social", "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "--lookback-hours" in proc.stdout

