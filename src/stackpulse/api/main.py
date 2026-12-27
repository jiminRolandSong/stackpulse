"""FastAPI read-only serving layer for StackPulse."""

from __future__ import annotations

import math
import os
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager, contextmanager
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, AsyncIterator, Iterator

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from stackpulse.db import connect, get_database_url
from stackpulse.entity_resolver import MIN_COUNTED_CONFIDENCE
from stackpulse.metrics.scoring import ProjectSignalInput, compute_quadrant

RANGE_TO_DAYS = {"7d": 7, "30d": 30, "90d": 90}

# Share of days that must have data in both windows before their growth is compared. Below 1.0
# because registries publish a day or two late, which matters most for the 7-day range.
MIN_WINDOW_COVERAGE = 0.7


@contextmanager
def _db_conn(app: FastAPI) -> Iterator[psycopg.Connection]:
    pool: ConnectionPool | None = getattr(app.state, "pool", None)
    if pool is not None and not pool.closed:
        with pool.connection() as conn:
            yield conn
    else:
        with connect() as conn:
            yield conn


def _optional_int(value: Any) -> int | None:
    return round(value) if value is not None else None


def _parse_rate_limit_rpm() -> int:
    raw = os.environ.get("STACKPULSE_RATE_LIMIT_RPM", "120").strip()
    try:
        return max(0, int(raw))
    except ValueError:
        return 120


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app_instance: FastAPI) -> AsyncIterator[None]:
        pool: ConnectionPool | None = None
        if os.environ.get("STACKPULSE_DATABASE_URL") or os.environ.get("DATABASE_URL"):
            pool = ConnectionPool(
                conninfo=get_database_url(),
                min_size=1,
                max_size=5,
                kwargs={"row_factory": dict_row},
                open=True,
            )
        app_instance.state.pool = pool
        try:
            yield
        finally:
            if pool is not None:
                pool.close()
                app_instance.state.pool = None

    app = FastAPI(
        title="StackPulse API",
        version="0.1.0",
        description="Read-only API for open-source data & AI infrastructure health, adoption, discourse, and live SLO status.",
        lifespan=lifespan,
    )
    app.state.pool = None

    allowed_origins = os.environ.get("STACKPULSE_CORS_ORIGINS", "*").split(",")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in allowed_origins if o.strip()],
        allow_methods=["GET"],
        allow_headers=["*"],
    )

    rate_limit_rpm = _parse_rate_limit_rpm()
    hits_by_ip: dict[str, deque[float]] = defaultdict(deque)
    rate_lock = threading.Lock()

    @app.middleware("http")
    async def rate_limit_middleware(request: Request, call_next: Any) -> Response:
        if rate_limit_rpm > 0 and request.url.path != "/api/v1/health":
            forwarded = request.headers.get("x-forwarded-for", "")
            client_ip = (
                forwarded.split(",")[0].strip()
                if forwarded
                else (request.client.host if request.client else "unknown")
            )
            now = time.monotonic()
            cutoff = now - 60.0
            with rate_lock:
                bucket = hits_by_ip[client_ip]
                while bucket and bucket[0] <= cutoff:
                    bucket.popleft()
                if len(bucket) >= rate_limit_rpm:
                    return JSONResponse(
                        status_code=429,
                        content={"detail": "rate limit exceeded"},
                        headers={"Retry-After": "60"},
                    )
                bucket.append(now)
        return await call_next(request)

    @app.get("/api/v1/health")
    def health() -> dict[str, Any]:
        try:
            with _db_conn(app) as conn, conn.cursor() as cur:
                cur.execute("SELECT 1 AS ok")
                cur.fetchone()
            return {"status": "ok", "database": "reachable"}
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"database unavailable: {exc}") from exc

    @app.get("/api/v1/projects")
    def list_projects(
        response: Response,
        category: str | None = Query(default=None),
        range_key: str = Query(default="30d", alias="range"),
    ) -> dict[str, Any]:
        days = RANGE_TO_DAYS.get(range_key)
        if days is None:
            raise HTTPException(status_code=400, detail="range must be one of 7d, 30d, 90d")

        response.headers["Cache-Control"] = "public, max-age=300, stale-while-revalidate=600"
        today = date.today()
        cur_start = today - timedelta(days=days)
        prev_start = cur_start - timedelta(days=days)

        with _db_conn(app) as conn, conn.cursor() as cur:
            cur.execute(
                """
                WITH active_projects AS (
                    SELECT project_id, display_name, category
                    FROM stackpulse.projects
                    WHERE is_active = true
                      AND (%(category)s::text IS NULL OR category = %(category)s::text)
                ),
                -- Only sources collected since the start of the previous window can be compared
                covered_social_sources AS (
                    SELECT source
                    FROM stackpulse.social_mentions
                    GROUP BY source
                    HAVING MIN(event_time) < %(prev_start)s::date + INTERVAL '1 day'
                ),
                social_agg AS (
                    SELECT
                        project_id,
                        COALESCE(SUM(CASE WHEN event_time >= %(cur_start)s THEN 1 ELSE 0 END), 0) AS cur_m,
                        COALESCE(SUM(CASE WHEN event_time >= %(prev_start)s AND event_time < %(cur_start)s THEN 1 ELSE 0 END), 0) AS prev_m
                    FROM stackpulse.social_mentions
                    WHERE match_confidence >= %(min_confidence)s::numeric
                      AND event_time >= %(prev_start)s
                      AND source IN (SELECT source FROM covered_social_sources)
                    GROUP BY project_id
                ),
                -- Daily averages, so a missing day does not look like a drop
                pkg_windows AS (
                    SELECT
                        project_id,
                        AVG(downloads_daily) FILTER (WHERE date_day >= %(cur_start)s) AS cur_avg,
                        AVG(downloads_daily) FILTER (WHERE date_day < %(cur_start)s) AS prev_avg,
                        COUNT(downloads_daily) FILTER (WHERE date_day >= %(cur_start)s) AS cur_days,
                        COUNT(downloads_daily) FILTER (WHERE date_day < %(cur_start)s) AS prev_days
                    FROM stackpulse.package_daily_metrics
                    WHERE date_day >= %(prev_start)s
                    GROUP BY project_id, registry, package_name
                ),
                pkg_agg AS (
                    SELECT
                        project_id,
                        SUM(cur_avg) * %(days)s AS cur_dl,
                        SUM(prev_avg) * %(days)s AS prev_dl
                    FROM pkg_windows
                    WHERE cur_days >= %(min_days)s AND prev_days >= %(min_days)s
                    GROUP BY project_id
                ),
                -- A quiet repo has no row for a day, so coverage is counted across all repos
                gh_coverage AS (
                    SELECT
                        COUNT(DISTINCT date_day) FILTER (WHERE date_day >= %(cur_start)s) AS cur_days,
                        COUNT(DISTINCT date_day) FILTER (WHERE date_day < %(cur_start)s) AS prev_days
                    FROM stackpulse.github_daily_metrics
                    WHERE date_day >= %(prev_start)s AND unique_contributors IS NOT NULL
                ),
                gh_agg AS (
                    SELECT
                        g.project_id,
                        COALESCE(SUM(g.unique_contributors) FILTER (WHERE g.date_day >= %(cur_start)s), 0)
                            * %(days)s::numeric / c.cur_days AS cur_c,
                        COALESCE(SUM(g.unique_contributors) FILTER (WHERE g.date_day < %(cur_start)s), 0)
                            * %(days)s::numeric / c.prev_days AS prev_c
                    FROM stackpulse.github_daily_metrics g
                    JOIN gh_coverage c ON c.cur_days >= %(min_days)s AND c.prev_days >= %(min_days)s
                    WHERE g.date_day >= %(prev_start)s
                    GROUP BY g.project_id, c.cur_days, c.prev_days
                ),
                latest_trust_rows AS (
                    SELECT DISTINCT ON (project_id, source)
                        project_id, source, score, open_advisories
                    FROM stackpulse.trust_snapshots
                    ORDER BY project_id, source, snapshot_date DESC
                ),
                latest_trust AS (
                    SELECT
                        project_id,
                        MAX(CASE WHEN source = 'openssf_scorecard' THEN score END) AS scorecard_score,
                        MAX(CASE WHEN source = 'deps_dev' THEN open_advisories END) AS open_advisories
                    FROM latest_trust_rows
                    GROUP BY project_id
                ),
                latest_dq AS (
                    SELECT DISTINCT ON (project_id)
                        project_id, status AS dq_status
                    FROM stackpulse.data_quality_checks
                    WHERE source = 'gh_archive'
                      AND metric_name = 'daily_star_delta'
                    ORDER BY project_id, window_date DESC
                )
                SELECT
                    p.project_id,
                    p.display_name,
                    p.category,
                    CASE WHEN EXISTS (SELECT 1 FROM covered_social_sources) THEN COALESCE(s.cur_m, 0) END AS cur_m,
                    CASE WHEN EXISTS (SELECT 1 FROM covered_social_sources) THEN COALESCE(s.prev_m, 0) END AS prev_m,
                    pk.cur_dl,
                    pk.prev_dl,
                    g.cur_c,
                    g.prev_c,
                    t.scorecard_score,
                    t.open_advisories,
                    COALESCE(dq.dq_status, 'inconclusive') AS dq_status
                FROM active_projects p
                LEFT JOIN social_agg s ON s.project_id = p.project_id
                LEFT JOIN pkg_agg pk ON pk.project_id = p.project_id
                LEFT JOIN gh_agg g ON g.project_id = p.project_id
                LEFT JOIN latest_trust t ON t.project_id = p.project_id
                LEFT JOIN latest_dq dq ON dq.project_id = p.project_id
                ORDER BY p.display_name ASC
                """,
                {
                    "category": category,
                    "cur_start": cur_start,
                    "prev_start": prev_start,
                    "days": days,
                    "min_days": math.ceil(days * MIN_WINDOW_COVERAGE),
                    "min_confidence": MIN_COUNTED_CONFIDENCE,
                },
            )
            rows = cur.fetchall()

        inputs = [
            ProjectSignalInput(
                project_id=r["project_id"],
                display_name=r["display_name"],
                category=r["category"],
                mentions_current=_optional_int(r["cur_m"]),
                mentions_previous=_optional_int(r["prev_m"]),
                downloads_current=_optional_int(r["cur_dl"]),
                downloads_previous=_optional_int(r["prev_dl"]),
                contributors_current=_optional_int(r["cur_c"]),
                contributors_previous=_optional_int(r["prev_c"]),
                scorecard_score=float(r["scorecard_score"]) if r["scorecard_score"] is not None else None,
                open_advisories=int(r["open_advisories"]) if r["open_advisories"] is not None else None,
                dq_status=str(r["dq_status"] or "inconclusive"),
            )
            for r in rows
        ]
        points = [asdict(pt) for pt in compute_quadrant(inputs)]
        return {"range": range_key, "count": len(points), "projects": points}

    @app.get("/api/v1/projects/{project_id}/timeseries")
    def project_timeseries(
        project_id: str,
        response: Response,
        range_key: str = Query(default="30d", alias="range"),
    ) -> dict[str, Any]:
        days = RANGE_TO_DAYS.get(range_key)
        if days is None:
            raise HTTPException(status_code=400, detail="range must be one of 7d, 30d, 90d")

        response.headers["Cache-Control"] = "public, max-age=300, stale-while-revalidate=600"
        start_day = date.today() - timedelta(days=days)

        with _db_conn(app) as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT project_id, display_name, category FROM stackpulse.projects WHERE project_id = %s",
                (project_id,),
            )
            proj = cur.fetchone()
            if proj is None:
                raise HTTPException(status_code=404, detail=f"project '{project_id}' not found")

            cur.execute(
                """
                SELECT date_day, star_count, fork_count, code_event_count,
                       issue_count, release_count, unique_contributors
                FROM stackpulse.github_daily_metrics
                WHERE project_id = %s AND date_day >= %s
                ORDER BY date_day ASC
                """,
                (project_id, start_day),
            )
            github_series = cur.fetchall()

            cur.execute(
                """
                SELECT date_day, registry, package_name, downloads_daily, downloads_total
                FROM stackpulse.package_daily_metrics
                WHERE project_id = %s AND date_day >= %s
                ORDER BY date_day ASC
                """,
                (project_id, start_day),
            )
            package_series = cur.fetchall()

            cur.execute(
                """
                SELECT date_trunc('day', event_time)::date AS date_day,
                       source, COUNT(*) AS mentions
                FROM stackpulse.social_mentions
                WHERE project_id = %s AND event_time >= %s AND match_confidence >= %s::numeric
                GROUP BY 1, 2
                ORDER BY 1 ASC
                """,
                (project_id, start_day, MIN_COUNTED_CONFIDENCE),
            )
            social_series = cur.fetchall()

            cur.execute(
                """
                SELECT window_date, source, metric_name, observed_value,
                       reference_value, completeness_ratio, status, notes
                FROM stackpulse.data_quality_checks
                WHERE project_id = %s
                  AND window_date >= %s
                  AND metric_name <> 'github_api_stars_total'
                ORDER BY window_date DESC
                """,
                (project_id, start_day),
            )
            dq_checks = cur.fetchall()

        return {
            "project": proj,
            "range": range_key,
            "github": github_series,
            "packages": package_series,
            "social": social_series,
            "data_quality": dq_checks,
        }

    @app.get("/api/v1/compare")
    def compare_projects(
        response: Response,
        a: str = Query(..., description="First project_id"),
        b: str = Query(..., description="Second project_id"),
        range_key: str = Query(default="30d", alias="range"),
    ) -> dict[str, Any]:
        if a == b:
            raise HTTPException(status_code=400, detail="a and b must be different projects")
        left = project_timeseries(a, response, range_key)
        right = project_timeseries(b, response, range_key)
        return {"range": range_key, "left": left, "right": right}

    @app.get("/api/v1/status")
    def pipeline_status(response: Response) -> dict[str, Any]:
        response.headers["Cache-Control"] = "public, max-age=60"
        now = datetime.now(timezone.utc)
        with _db_conn(app) as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT job_name, cursor_time, last_run_started_at, last_run_ended_at,
                       last_status, rows_processed, last_error, updated_at
                FROM stackpulse.ingestion_watermarks
                ORDER BY job_name ASC
                """
            )
            watermarks = cur.fetchall()

            cur.execute(
                """
                SELECT status, COUNT(*) AS count
                FROM stackpulse.data_quality_checks
                WHERE window_date >= CURRENT_DATE - INTERVAL '7 days'
                  AND metric_name <> 'github_api_stars_total'
                GROUP BY status
                """
            )
            dq_summary = {r["status"]: int(r["count"]) for r in cur.fetchall()}

        jobs = []
        for w in watermarks:
            ref_time = w["last_run_ended_at"] or w["updated_at"]
            lag_seconds = int((now - ref_time).total_seconds()) if ref_time else None
            jobs.append({**w, "lag_seconds": lag_seconds})

        return {
            "generated_at": now.isoformat(),
            "jobs": jobs,
            "data_quality_7d": dq_summary,
        }

    return app


app = create_app()
