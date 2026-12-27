"""PostgreSQL tests for Bluesky failure handling and which stored rows the API counts."""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from stackpulse import EntityResolver, load_seed_catalog
from stackpulse.api.main import create_app
from stackpulse.connectors.gh_archive import GitHubDailyRow, upsert_github_daily_metrics
from stackpulse.connectors.social import SocialMentionRow, insert_social_mentions
from stackpulse.db import apply_schema, connect, get_watermark
from stackpulse.jobs.base import JobRunner
from stackpulse.jobs.ingest_social import run_bluesky_public_search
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


def test_api_counts_context_keywords_and_ignores_unknown_contributors(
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
    # Star surge from a source that cannot separate star-only accounts
    upsert_github_daily_metrics(
        conn, [GitHubDailyRow("trino", 1, now.date(), "trinodb/trino", star_count=9000)]
    )

    monkeypatch.setenv("STACKPULSE_RATE_LIMIT_RPM", "0")
    with TestClient(create_app()) as client:
        projects = client.get("/api/v1/projects?range=30d").json()["projects"]
        series = client.get("/api/v1/projects/trino/timeseries?range=30d").json()

    trino = next(p for p in projects if p["project_id"] == "trino")
    assert trino["hype_score"] is not None
    assert trino["adoption_score"] is None
    assert [row["mentions"] for row in series["social"]] == [1]
    assert series["github"][0]["unique_contributors"] is None
