"""Integration tests against real PostgreSQL 18 (Docker Compose).

Verifies:
1. db/schema.sql idempotency
2. seed_sync idempotency across 36 seed projects
3. Idempotent upserts for github, packages, trust, DQ, and social mentions
4. 90-day TTL pruning of expired social_mentions
5. Live FastAPI endpoints (/health, single-CTE /projects, /timeseries, /compare, /status)
6. GH Archive audits and internal baseline snapshots never reach the API, which serves GitHub API data
"""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from stackpulse.api.main import create_app
from stackpulse.connectors.gh_archive import GitHubDailyRow, upsert_github_daily_metrics
from stackpulse.connectors.github_api import GitHubApiDailyRow, upsert_github_api_daily_metrics
from stackpulse.connectors.packages import PackageDailyRow, compute_cumulative_delta, get_previous_total, upsert_package_daily_metrics
from stackpulse.connectors.social import SocialMentionRow, insert_social_mentions, prune_expired_social_mentions
from stackpulse.connectors.trust import TrustSnapshotRow, upsert_trust_snapshots
from stackpulse.db import apply_schema, connect
from stackpulse.jobs.base import JobRunner
from stackpulse.jobs.dq_audit import (
    DataQualityCheckRow,
    evaluate_gh_archive_star_audit,
    evaluate_github_api_coverage,
    upsert_data_quality_checks,
)
from stackpulse.jobs.seed_sync import sync_catalog_to_db
from stackpulse.seed_loader import load_seed_catalog

SEED_PATH = Path(__file__).resolve().parent.parent / "seed" / "projects.yaml"


@pytest.mark.integration
def test_end_to_end_postgres_idempotency_ttl_and_api(monkeypatch: pytest.MonkeyPatch) -> None:
    dsn = os.environ.get("STACKPULSE_DATABASE_URL")
    if not dsn:
        pytest.skip("STACKPULSE_DATABASE_URL not set")

    catalog = load_seed_catalog(SEED_PATH)
    today = date.today()
    yesterday = today - timedelta(days=1)

    with connect(dsn) as conn:
        # Apply schema twice to guarantee idempotency
        apply_schema(conn)
        apply_schema(conn)

        # Clean tables before run
        with conn.cursor() as cur:
            cur.execute("TRUNCATE stackpulse.projects CASCADE")
            cur.execute("TRUNCATE stackpulse.ingestion_watermarks")
        conn.commit()

        # Sync 36 projects twice — must stay idempotent
        assert sync_catalog_to_db(conn, catalog) == 36
        assert sync_catalog_to_db(conn, catalog) == 36

        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM stackpulse.projects")
            assert cur.fetchone()["c"] == 36

        # Resolving numeric GitHub IDs replaces slug rows and subsequent non-resolving syncs stay deduplicated
        import httpx

        repo_id_by_slug = {p.github.lower(): 100000 + idx for idx, p in enumerate(catalog.projects, start=1)}

        def gh_handler(request: httpx.Request) -> httpx.Response:
            slug = request.url.path.removeprefix("/repos/").lower()
            rid = repo_id_by_slug.get(slug)
            if rid is None:
                return httpx.Response(404)
            return httpx.Response(200, json={"id": rid})

        with httpx.Client(transport=httpx.MockTransport(gh_handler)) as mock_client:
            assert sync_catalog_to_db(conn, catalog, resolve_github_ids=True, http_client=mock_client) == 36

        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM stackpulse.project_sources WHERE source_type = 'github'")
            assert cur.fetchone()["c"] == 36
            cur.execute(
                "SELECT COUNT(*) AS c FROM stackpulse.project_sources WHERE source_type = 'github' AND external_id ~ '^[0-9]+$'"
            )
            assert cur.fetchone()["c"] == 36

        # Subsequent daily sync without resolve_github_ids must keep exactly 36 numeric rows
        assert sync_catalog_to_db(conn, catalog, resolve_github_ids=False) == 36
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM stackpulse.project_sources WHERE source_type = 'github'")
            assert cur.fetchone()["c"] == 36
            cur.execute(
                "SELECT COUNT(*) AS c FROM stackpulse.project_sources WHERE source_type = 'github' AND external_id ~ '^[0-9]+$'"
            )
            assert cur.fetchone()["c"] == 36

        # Upsert GitHub metrics twice
        gh_rows = [
            GitHubDailyRow("duckdb", 141492576, today, "duckdb/duckdb", star_count=88, fork_count=12, code_event_count=60, unique_contributors=34, total_events=190),
            GitHubDailyRow("clickhouse", 60246359, today, "ClickHouse/ClickHouse", star_count=45, fork_count=9, code_event_count=120, unique_contributors=51, total_events=260),
        ]
        upsert_github_daily_metrics(conn, gh_rows)
        upsert_github_daily_metrics(conn, gh_rows)

        api_row = GitHubApiDailyRow("duckdb", today, star_count=120, commit_count=40, unique_contributors=30)
        assert upsert_github_api_daily_metrics(conn, [api_row]) == 1
        assert upsert_github_api_daily_metrics(conn, [api_row]) == 1

        # Package cumulative delta test (Docker Hub)
        upsert_package_daily_metrics(
            conn,
            [
                PackageDailyRow("clickhouse", "dockerhub", "clickhouse/clickhouse-server", yesterday, None, 100_000_000),
                PackageDailyRow("duckdb", "pypi", "duckdb", today, 220_000, None),
            ],
        )
        prev = get_previous_total(
            conn, project_id="clickhouse", registry="dockerhub", package_name="clickhouse/clickhouse-server", date_day=today
        )
        assert prev == 100_000_000
        delta = compute_cumulative_delta(100_180_000, prev)
        assert delta == 180_000
        upsert_package_daily_metrics(
            conn,
            [PackageDailyRow("clickhouse", "dockerhub", "clickhouse/clickhouse-server", today, delta, 100_180_000)],
        )

        # Trust snapshots
        upsert_trust_snapshots(
            conn,
            [
                TrustSnapshotRow("duckdb", "openssf_scorecard", today, score=8.6),
                TrustSnapshotRow("duckdb", "deps_dev", today, open_advisories=0),
            ],
        )

        # DQ audit (GitHub API coverage, a GH Archive degraded case, and the internal github_api_stars_total baseline snapshot)
        dq_row = evaluate_gh_archive_star_audit(
            project_id="duckdb", window_date=today, gh_archive_stars=2, github_api_star_delta=100
        )
        baseline_row = DataQualityCheckRow(
            project_id="duckdb",
            source="gh_archive",
            window_date=today,
            metric_name="github_api_stars_total",
            observed_value=None,
            reference_value=32500.0,
            completeness_ratio=None,
            status="ok",
            notes="Daily GitHub API stargazers snapshot",
        )
        coverage_row = evaluate_github_api_coverage(project_id="duckdb", window_date=today, stored_days=20)
        upsert_data_quality_checks(conn, [dq_row, baseline_row, coverage_row])
        with conn.cursor() as cur:
            cur.execute("SELECT star_count FROM stackpulse.github_daily_metrics WHERE project_id = 'duckdb' AND date_day = %s", (today,))
            assert cur.fetchone()["star_count"] == 88  # original untouched

        # Social mentions idempotency + 90-day TTL cleanup
        now = datetime.now(timezone.utc)
        fresh = SocialMentionRow("duckdb", "bluesky", "at://1#rev1", now - timedelta(hours=1), "did:plc:1", "https://github.com/duckdb/duckdb", "DuckDB 2.0 release", "github_url", 1.0, ("release",))
        expired = SocialMentionRow("duckdb", "hackernews", "old-999", now - timedelta(days=95), "olduser", "https://news.ycombinator.com", "Old thread", "keyword", 0.8, ())
        assert insert_social_mentions(conn, [fresh, expired]) == 2
        assert insert_social_mentions(conn, [fresh]) == 0  # duplicate ignored

        pruned = prune_expired_social_mentions(conn, retention_days=90)
        assert pruned == 1

        # Record watermark via JobRunner
        with JobRunner(conn, "hn_fetcher") as st:
            st.rows_processed = 1
            st.cursor_time = now

    # Verify FastAPI endpoints live against PostgreSQL 18 (with lifespan ConnectionPool)
    monkeypatch.setenv("STACKPULSE_DATABASE_URL", dsn)
    monkeypatch.setenv("STACKPULSE_RATE_LIMIT_RPM", "0")
    with TestClient(create_app()) as client:
        r_health = client.get("/api/v1/health")
        assert r_health.status_code == 200
        assert r_health.json()["database"] == "reachable"

        r_projects = client.get("/api/v1/projects?range=30d")
        assert r_projects.status_code == 200
        body = r_projects.json()
        assert body["count"] == 36
        duck = next(p for p in body["projects"] if p["project_id"] == "duckdb")
        assert duck["scorecard_score"] == 8.6
        assert duck["open_advisories"] == 0
        # Comes from the GitHub API coverage, not from GH Archive ('degraded') or the snapshot ('ok')
        assert duck["dq_status"] == "warn"

        r_olap = client.get("/api/v1/projects?category=olap&range=30d")
        assert r_olap.status_code == 200
        assert r_olap.json()["count"] == 6

        r_ts = client.get("/api/v1/projects/duckdb/timeseries?range=30d")
        assert r_ts.status_code == 200
        dq_metrics = [row["metric_name"] for row in r_ts.json()["data_quality"]]
        assert dq_metrics == ["daily_coverage"]
        assert r_ts.json()["github"] == [
            {"date_day": today.isoformat(), "star_count": 120, "commit_count": 40, "unique_contributors": 30}
        ]

        r_cmp = client.get("/api/v1/compare?a=duckdb&b=clickhouse&range=30d")
        assert r_cmp.status_code == 200
        assert r_cmp.json()["left"]["project"]["project_id"] == "duckdb"
        assert r_cmp.json()["right"]["project"]["project_id"] == "clickhouse"

        r_status = client.get("/api/v1/status")
        assert r_status.status_code == 200
        status_body = r_status.json()
        assert any(j["job_name"] == "hn_fetcher" and j["last_status"] == "ok" for j in status_body["jobs"])
        # GH Archive rows must be excluded from data_quality_7d
        assert status_body["data_quality_7d"] == {"warn": 1}
