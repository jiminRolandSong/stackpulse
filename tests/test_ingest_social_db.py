"""PostgreSQL tests for ingestion failures, replays of past dates, and which stored rows the API counts."""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from stackpulse import EntityResolver, load_seed_catalog
from stackpulse.api.main import create_app
from stackpulse.connectors.gh_archive import GitHubDailyRow, upsert_github_daily_metrics
from stackpulse.connectors.github_api import GitHubApiDailyRow, upsert_github_api_daily_metrics
from stackpulse.connectors.social import SocialMentionRow, insert_social_mentions
from stackpulse.db import apply_schema, connect, get_watermark
from stackpulse.connectors.packages import PackageDailyRow, upsert_package_daily_metrics
from stackpulse.jobs import ingest_social
from stackpulse.jobs.base import JobRunner
from stackpulse.jobs.ingest_daily import run_gh_archive_dq_audit, run_package_sync
from stackpulse.jobs.ingest_social import run_bluesky_public_search, run_hn_search
from stackpulse.jobs.seed_sync import sync_catalog_to_db

pytestmark = pytest.mark.integration

CATALOG = load_seed_catalog(Path(__file__).resolve().parent.parent / "seed" / "projects.yaml")
JOB = "bluesky_matcher"


@pytest.fixture
def conn() -> Iterator[psycopg.Connection]:
    dsn = os.environ.get("STACKPULSE_DATABASE_URL")
    if not dsn:
        pytest.skip("STACKPULSE_DATABASE_URL not set")
    with connect(dsn) as connection:
        apply_schema(connection)
        with connection.cursor() as cur:
            cur.execute("TRUNCATE stackpulse.projects CASCADE")
            cur.execute("TRUNCATE stackpulse.ingestion_watermarks")
        connection.commit()
        sync_catalog_to_db(connection, CATALOG)
        yield connection


def _run(conn: psycopg.Connection, now: datetime, *, fail_queries: dict[str, int]) -> list[str]:
    """Run one search pass and return the `since` value sent with each request."""
    seen_since: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_since.append(request.url.params["since"])
        query = request.url.params["q"]
        if query in fail_queries:
            return httpx.Response(fail_queries[query], json={"error": "blocked"})
        posts = []
        if query == "DuckDB":
            posts = [
                {
                    "uri": "at://did:plc:a/app.bsky.feed.post/1",
                    "cid": "cid1",
                    "indexedAt": (now - timedelta(minutes=20)).isoformat(),
                    "author": {"handle": "a.bsky.social"},
                    "record": {"text": "DuckDB is fast"},
                }
            ]
        return httpx.Response(200, json={"posts": posts})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client, JobRunner(conn, JOB) as state:
        run_bluesky_public_search(
            conn,
            state,
            catalog=CATALOG,
            resolver=EntityResolver(CATALOG),
            client=client,
            now=now,
            lookback_hours=72,
        )
    return seen_since


def test_failed_bluesky_search_holds_cursor_and_retries_window(conn: psycopg.Connection) -> None:
    first = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
    _run(conn, first, fail_queries={})
    wm = get_watermark(conn, JOB)
    assert (wm["last_status"], wm["cursor_time"], wm["rows_processed"]) == ("ok", first, 1)

    # One rate-limited and one blocked project fail the run, even though the other 34 succeeded
    second = first + timedelta(minutes=30)
    with pytest.raises(RuntimeError, match="2/36 projects"):
        _run(conn, second, fail_queries={"Trino": 429, "Polars": 403})
    wm = get_watermark(conn, JOB)
    assert wm["last_status"] == "failed"
    assert "HTTP 429 x1" in wm["last_error"] and "HTTP 403 x1" in wm["last_error"]
    assert wm["cursor_time"] == first

    # Next run searches from the held cursor, then recovers
    third = first + timedelta(minutes=60)
    since = _run(conn, third, fail_queries={})
    assert {datetime.fromisoformat(s) for s in since} == {first - timedelta(minutes=5)}
    wm = get_watermark(conn, JOB)
    assert (wm["last_status"], wm["last_error"], wm["cursor_time"]) == ("ok", None, third)


def test_partial_failure_keeps_mentions_already_found(conn: psycopg.Connection) -> None:
    now = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
    with pytest.raises(RuntimeError):
        _run(conn, now, fail_queries={"Prometheus": 403})
    wm = get_watermark(conn, JOB)
    assert wm["rows_processed"] == 1
    assert wm["cursor_time"] is None
    with conn.cursor() as cur:
        cur.execute("SELECT project_id FROM stackpulse.social_mentions")
        assert [r["project_id"] for r in cur.fetchall()] == ["duckdb"]


def test_api_counts_context_keywords_and_ignores_gh_archive(
    conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime.now(timezone.utc)
    [match] = EntityResolver(CATALOG).resolve("Trino is great for SQL")
    assert match.match_confidence == 0.70

    def mention(event_id: str, confidence: float) -> SocialMentionRow:
        return SocialMentionRow(
            "trino", "hackernews", event_id, now, None, None, None, "keyword", confidence
        )

    insert_social_mentions(conn, [mention("counted", match.match_confidence), mention("too-weak", 0.69)])
    # Hacker News has been collected since before the previous window, which was empty for Trino
    old = now - timedelta(days=61)
    insert_social_mentions(
        conn, [SocialMentionRow("duckdb", "hackernews", "old", old, None, None, None, "keyword", 0.80)]
    )
    # GH Archive misses most events, so its rows must not reach the scores or charts
    upsert_github_daily_metrics(
        conn,
        [
            GitHubDailyRow("trino", 1, now.date() - timedelta(days=n), "trinodb/trino", unique_contributors=n)
            for n in range(61)
        ],
    )

    monkeypatch.setenv("STACKPULSE_RATE_LIMIT_RPM", "0")
    with TestClient(create_app()) as client:
        projects = client.get("/api/v1/projects?range=30d").json()["projects"]
        series = client.get("/api/v1/projects/trino/timeseries?range=30d").json()

    trino = next(p for p in projects if p["project_id"] == "trino")
    assert trino["hype_score"] is not None
    assert trino["adoption_score"] is None
    assert [row["mentions"] for row in series["social"]] == [1]
    assert series["github"] == []


def _run_hn(
    conn: psycopg.Connection, now: datetime, *, status_code: int = 200, backfill_days: int = 0
) -> list[tuple[int, int]]:
    """Run one Hacker News pass and return the distinct (since, until) windows in request order."""
    windows: list[tuple[int, int]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        lower, upper = request.url.params["numericFilters"].split(",")
        window = (int(lower.removeprefix("created_at_i>")), int(upper.removeprefix("created_at_i<=")))
        if window not in windows:
            windows.append(window)
        return httpx.Response(status_code, json={"hits": []})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client, JobRunner(conn, "hn_fetcher") as state:
        run_hn_search(
            conn,
            state,
            catalog=CATALOG,
            resolver=EntityResolver(CATALOG),
            client=client,
            now=now,
            lookback_hours=72,
            backfill_days=backfill_days,
        )
    return windows


def test_failed_hn_search_holds_cursor(conn: psycopg.Connection) -> None:
    first = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
    _run_hn(conn, first)
    with pytest.raises(RuntimeError, match="36/36 projects"):
        _run_hn(conn, first + timedelta(minutes=30), status_code=503)
    wm = get_watermark(conn, "hn_fetcher")
    assert (wm["last_status"], wm["cursor_time"]) == ("failed", first)

    third = first + timedelta(minutes=60)
    assert _run_hn(conn, third) == [(int((first - timedelta(minutes=10)).timestamp()), int(third.timestamp()))]


def test_hn_backfill_covers_whole_period_newest_first(conn: psycopg.Connection) -> None:
    now = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
    windows = _run_hn(conn, now, backfill_days=60)
    assert windows[0][1] == int(now.timestamp())
    assert windows[-1][0] == int((now - timedelta(days=60)).timestamp())
    assert all(newer[0] == older[1] for newer, older in zip(windows, windows[1:]))


def test_hn_failure_does_not_skip_bluesky(conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_client(**kwargs: object) -> httpx.Client:
        return real_client(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(503)
                if "algolia" in request.url.host
                else httpx.Response(200, json={"posts": []})
            )
        )

    real_client = httpx.Client
    monkeypatch.setattr(ingest_social.httpx, "Client", fake_client)
    monkeypatch.setattr("sys.argv", ["ingest_social"])
    monkeypatch.delenv("BLUESKY_REPLICA_DSN", raising=False)
    with pytest.raises(SystemExit, match="hackernews"):
        ingest_social.main()
    assert get_watermark(conn, "hn_fetcher")["last_status"] == "failed"
    assert get_watermark(conn, JOB)["last_status"] == "ok"


def _package_handler(request: httpx.Request) -> httpx.Response:
    host = request.url.host
    if host == "pypistats.org":
        today = datetime.now(timezone.utc).date()
        days = [today - timedelta(days=n) for n in range(1, 181)]
        return httpx.Response(
            200,
            json={
                "data": [
                    {"category": "without_mirrors", "date": d.isoformat(), "downloads": d.toordinal()} for d in days
                ]
            },
        )
    if host == "api.npmjs.org":
        return httpx.Response(200, json={"downloads": []})
    if host == "crates.io":
        return httpx.Response(200, json={"crate": {"downloads": 5000}})
    if host == "hub.docker.com":
        return httpx.Response(200, json={"pull_count": 7000})
    return httpx.Response(200, json={"stargazers_count": 40_000})


def _package_rows(conn: psycopg.Connection) -> list[dict]:
    with conn.cursor() as cur:
        cur.execute("SELECT registry, date_day, downloads_daily FROM stackpulse.package_daily_metrics")
        return cur.fetchall()


def test_past_date_stores_that_days_values_only(conn: psycopg.Connection) -> None:
    past = datetime.now(timezone.utc).date() - timedelta(days=30)
    with httpx.Client(transport=httpx.MockTransport(_package_handler)) as client:
        run_package_sync(CATALOG, target_date=past, package_days=3, client=client)
        rows = _package_rows(conn)
        # Crates.io and Docker Hub only know today's total, so nothing is stored for them
        assert {r["registry"] for r in rows} == {"pypi"}
        assert {r["date_day"] for r in rows} == {past - timedelta(days=n) for n in range(3)}
        assert all(r["downloads_daily"] == r["date_day"].toordinal() for r in rows)
        conn.commit()

        run_package_sync(CATALOG, target_date=past + timedelta(days=29), client=client)
        assert {r["registry"] for r in _package_rows(conn)} == {"pypi", "crates", "dockerhub"}


def test_past_date_audit_does_not_store_todays_star_total(conn: psycopg.Connection) -> None:
    past = datetime.now(timezone.utc).date() - timedelta(days=30)

    def snapshots(day: date) -> int:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) AS c FROM stackpulse.data_quality_checks "
                "WHERE metric_name = 'github_api_stars_total' AND window_date = %s",
                (day,),
            )
            count = cur.fetchone()["c"]
        conn.commit()
        return count

    with httpx.Client(transport=httpx.MockTransport(_package_handler)) as client:
        run_gh_archive_dq_audit(CATALOG, window_date=past, client=client)
        assert snapshots(past) == 0
        yesterday = past + timedelta(days=29)
        run_gh_archive_dq_audit(CATALOG, window_date=yesterday, client=client)
        assert snapshots(yesterday) == 36


def test_api_scores_only_after_both_windows_are_collected(
    conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime.now(timezone.utc)
    monkeypatch.setenv("STACKPULSE_RATE_LIMIT_RPM", "0")

    def scores(range_key: str) -> dict[str, tuple[float | None, float | None]]:
        with TestClient(create_app()) as client:
            projects = client.get(f"/api/v1/projects?range={range_key}").json()["projects"]
        return {p["project_id"]: (p["hype_score"], p["adoption_score"]) for p in projects}

    def collect(first_day: int, last_day: int) -> None:
        """Store data for the days from first_day to last_day ago."""
        for n in range(last_day, first_day + 1):
            at = now - timedelta(days=n)
            insert_social_mentions(
                conn,
                [SocialMentionRow("duckdb", "hackernews", f"d{n}", at, None, None, None, "keyword", 0.80)],
            )
            upsert_package_daily_metrics(conn, [PackageDailyRow("duckdb", "pypi", "duckdb", at.date(), 100)])
            upsert_github_api_daily_metrics(conn, [GitHubApiDailyRow("trino", at.date(), 1, 9, 5)])

    collect(20, 1)
    assert scores("7d")["duckdb"] != (None, None)
    assert scores("7d")["trino"][1] is not None
    assert set(scores("30d").values()) == {(None, None)}

    # Bluesky started late, so its posts must not look like growth over the Hacker News baseline
    collect(61, 21)
    before = scores("30d")
    assert None not in before["duckdb"]
    insert_social_mentions(
        conn,
        [
            SocialMentionRow("trino", "bluesky", f"b{n}", now, None, None, None, "keyword", 0.80)
            for n in range(50)
        ],
    )
    assert scores("30d") == before
