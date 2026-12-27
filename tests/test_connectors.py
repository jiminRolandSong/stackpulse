"""Unit tests for GH Archive, Bluesky, Hacker News, package, and trust connectors."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

import httpx
import pytest

from stackpulse import EntityResolver, load_seed_catalog
from stackpulse.connectors.gh_archive import build_athena_export_sql
from stackpulse.connectors.packages import (
    compute_cumulative_delta,
    fetch_crates_total,
    fetch_dockerhub_total,
    fetch_npm_daily,
    fetch_pypi_daily,
)
from stackpulse.connectors.social import (
    extract_urls_from_bsky_record,
    fetch_hn_mentions,
    match_bluesky_post_row,
)
from stackpulse.connectors.trust import fetch_deps_dev_advisories, fetch_openssf_scorecard

SEED_PATH = Path(__file__).resolve().parent.parent / "seed" / "projects.yaml"


def _resolver() -> EntityResolver:
    return EntityResolver(load_seed_catalog(SEED_PATH))


def test_athena_export_sql_bounds_date_and_repo_ids() -> None:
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
    assert compute_cumulative_delta(900, 1000) is None  # counter reset -> None, never negative or fake 0


def test_package_connectors_parse_mock_responses() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "pypistats.org" in url:
            return httpx.Response(200, json={"data": {"last_day": 123456}})
        if "api.npmjs.org" in url:
            return httpx.Response(200, json={"downloads": 45678})
        if "crates.io" in url:
            assert "stackpulse" in request.headers.get("User-Agent", "")
            return httpx.Response(200, json={"crate": {"downloads": 987654}})
        if "hub.docker.com" in url:
            return httpx.Response(200, json={"pull_count": 55000000})
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert fetch_pypi_daily("duckdb", client) == 123456
        assert fetch_npm_daily("@duckdb/duckdb-wasm", client) == 45678
        assert fetch_crates_total("duckdb", client) == 987654
        assert fetch_dockerhub_total("clickhouse/clickhouse-server", client) == 55000000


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
