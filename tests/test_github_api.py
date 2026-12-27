"""GitHub API connector and sync job tests."""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
import psycopg
import pytest

from stackpulse import load_seed_catalog
from stackpulse.connectors.github_api import GitHubApiDailyRow, GitHubRateLimitError, fetch_github_daily
from stackpulse.db import apply_schema, connect, get_watermark
from stackpulse.jobs.ingest_daily import run_github_api_coverage_audit, run_github_api_sync
from stackpulse.jobs.seed_sync import sync_catalog_to_db

CATALOG = load_seed_catalog(Path(__file__).resolve().parent.parent / "seed" / "projects.yaml")
SUNDAY = date(2026, 12, 20)


def _week(first_day: date, days: list[int]) -> dict:
    start = datetime(first_day.year, first_day.month, first_day.day, tzinfo=timezone.utc)
    return {"week": int(start.timestamp()), "total": sum(days), "days": days}


def _commit(timestamp: str, login: str | None, email: str = "x@example.com", kind: str = "User") -> dict:
    return {
        "commit": {"committer": {"date": timestamp}, "author": {"email": email}},
        "author": {"login": login, "type": kind} if login else None,
    }


def _issue(timestamp: str, login: str) -> dict:
    return {"created_at": timestamp, "user": {"login": login, "type": "User"}}


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_daily_rows_count_people_once_and_keep_quiet_days() -> None:
    issue_pages = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal issue_pages
        path = request.url.path
        if path.endswith("/stargazers/history"):
            weeks = [_week(SUNDAY, [1, 2, 3, 4, 5, 6, 7]), _week(SUNDAY - timedelta(days=7), [9] * 7)]
            return httpx.Response(200, json=weeks)
        if path.endswith("/commits"):
            assert request.url.params["since"] == "2026-12-19T00:00:00Z"
            assert request.url.params["until"] == "2026-12-21T23:59:59Z"
            if request.url.params.get("page") == "2":
                return httpx.Response(200, json=[_commit("2026-12-19T23:59:59Z", None, "Tom@example.com")])
            return httpx.Response(
                200,
                json=[
                    _commit("2026-12-21T10:00:00Z", "Ann"),
                    _commit("2026-12-21T09:00:00Z", "ann"),
                    _commit("2026-12-21T08:00:00Z", "ci[bot]", kind="Bot"),
                ],
                headers={"link": f'<{request.url.copy_merge_params({"page": "2"})}>; rel="next"'},
            )
        issue_pages += 1
        return httpx.Response(
            200,
            json=[
                _issue("2026-12-22T01:00:00Z", "late"),
                _issue("2026-12-21T12:00:00Z", "ann"),
                _issue("2026-12-21T11:00:00Z", "bob"),
                _issue("2026-12-18T23:00:00Z", "early"),
            ],
            headers={"link": f'<{request.url.copy_merge_params({"page": "2"})}>; rel="next"'},
        )

    with _client(handler) as client:
        rows = fetch_github_daily("duckdb", "duckdb/duckdb", date(2026, 12, 19), date(2026, 12, 21), client)

    assert rows == [
        GitHubApiDailyRow("duckdb", date(2026, 12, 19), star_count=9, commit_count=1, unique_contributors=1),
        GitHubApiDailyRow("duckdb", date(2026, 12, 20), star_count=1, commit_count=0, unique_contributors=0),
        GitHubApiDailyRow("duckdb", date(2026, 12, 21), star_count=2, commit_count=3, unique_contributors=2),
    ]
    assert issue_pages == 1  # stops at the first issue older than the period


def test_rate_limit_is_told_apart_from_other_refusals() -> None:
    def fetch(headers: dict[str, str]) -> None:
        with _client(lambda request: httpx.Response(403, headers=headers)) as client:
            fetch_github_daily("duckdb", "duckdb/duckdb", SUNDAY, SUNDAY, client)

    with pytest.raises(GitHubRateLimitError):
        fetch({"x-ratelimit-remaining": "0"})
    with pytest.raises(httpx.HTTPStatusError):
        fetch({"x-ratelimit-remaining": "900"})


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


@pytest.mark.integration
def test_backfill_continues_after_a_rate_limit(conn: psycopg.Connection) -> None:
    target = SUNDAY + timedelta(days=6)
    since: list[str] = []

    def run(max_projects: int) -> None:
        """Sync 30 days with a rate limit that allows max_projects projects."""
        since.clear()

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/stargazers/history"):
                if len(since) == max_projects:
                    return httpx.Response(429)
                weeks = [_week(SUNDAY - timedelta(weeks=n), [1] * 7) for n in range(5)]
                return httpx.Response(200, json=weeks)
            if request.url.path.endswith("/commits"):
                since.append(request.url.params["since"][:10])
            return httpx.Response(200, json=[])

        with _client(handler) as client:
            run_github_api_sync(CATALOG, target_date=target, github_days=30, client=client)

    with pytest.raises(RuntimeError, match="rate limit"):
        run(max_projects=20)
    assert since == ["2026-11-27"] * 20
    assert get_watermark(conn, "github_api_sync")["last_status"] == "failed"

    # The 20 finished projects only refresh the last week
    run(max_projects=36)
    assert since == ["2026-12-20"] * 20 + ["2026-11-27"] * 16
    assert get_watermark(conn, "github_api_sync")["last_status"] == "ok"

    run_github_api_coverage_audit(CATALOG, window_date=target)
    with conn.cursor() as cur:
        cur.execute("SELECT status, COUNT(*) AS c FROM stackpulse.data_quality_checks GROUP BY status")
        assert cur.fetchall() == [{"status": "ok", "c": 36}]


@pytest.mark.integration
def test_one_failing_repo_does_not_stop_the_others(conn: psycopg.Connection) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "/trinodb/" in request.url.path:
            return httpx.Response(502)
        if request.url.path.endswith("/stargazers/history"):
            return httpx.Response(200, json=[_week(SUNDAY, [1] * 7)])
        return httpx.Response(200, json=[])

    with _client(handler) as client, pytest.raises(RuntimeError, match="HTTP 502 x1"):
        run_github_api_sync(CATALOG, target_date=SUNDAY + timedelta(days=6), client=client)
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) AS c FROM stackpulse.github_api_daily_metrics")
        assert cur.fetchone()["c"] == 35 * 7
