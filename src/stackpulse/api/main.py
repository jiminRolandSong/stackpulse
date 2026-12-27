"""FastAPI read-only serving layer for StackPulse."""

from __future__ import annotations

import os
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware

from stackpulse.db import connect
from stackpulse.metrics.scoring import ProjectSignalInput, compute_quadrant

RANGE_TO_DAYS = {"7d": 7, "30d": 30, "90d": 90}


def create_app() -> FastAPI:
    app = FastAPI(
        title="StackPulse API",
        version="0.1.0",
        description="Read-only API for open-source data & AI infrastructure health, adoption, discourse, and live SLO status.",
    )

    allowed_origins = os.environ.get("STACKPULSE_CORS_ORIGINS", "*").split(",")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in allowed_origins if o.strip()],
        allow_methods=["GET"],
        allow_headers=["*"],
    )

    @app.get("/api/v1/health")
    def health() -> dict[str, Any]:
        try:
            with connect() as conn, conn.cursor() as cur:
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

        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT project_id, display_name, category
                FROM stackpulse.projects
                WHERE is_active = true
                  AND (%s::text IS NULL OR category = %s::text)
                ORDER BY display_name ASC
                """,
                (category, category),
            )
            projects = cur.fetchall()

            inputs: list[ProjectSignalInput] = []
            for p in projects:
                pid = p["project_id"]

                cur.execute(
                    """
                    SELECT
                        COALESCE(SUM(CASE WHEN event_time >= %s THEN 1 ELSE 0 END), 0) AS cur_m,
                        COALESCE(SUM(CASE WHEN event_time >= %s AND event_time < %s THEN 1 ELSE 0 END), 0) AS prev_m
                    FROM stackpulse.social_mentions
                    WHERE project_id = %s AND match_confidence >= 0.80
                    """,
                    (cur_start, prev_start, cur_start, pid),
                )
                m_row = cur.fetchone() or {}

                cur.execute(
                    """
                    SELECT
                        SUM(CASE WHEN date_day >= %s THEN downloads_daily END) AS cur_dl,
                        SUM(CASE WHEN date_day >= %s AND date_day < %s THEN downloads_daily END) AS prev_dl
                    FROM stackpulse.package_daily_metrics
                    WHERE project_id = %s
                    """,
                    (cur_start, prev_start, cur_start, pid),
                )
                d_row = cur.fetchone() or {}

                cur.execute(
                    """
                    SELECT
                        COALESCE(SUM(CASE WHEN date_day >= %s THEN unique_contributors ELSE 0 END), 0) AS cur_c,
                        COALESCE(SUM(CASE WHEN date_day >= %s AND date_day < %s THEN unique_contributors ELSE 0 END), 0) AS prev_c
                    FROM stackpulse.github_daily_metrics
                    WHERE project_id = %s
                    """,
                    (cur_start, prev_start, cur_start, pid),
                )
                g_row = cur.fetchone() or {}

                cur.execute(
                    """
                    SELECT source, score, open_advisories
                    FROM (
                        SELECT DISTINCT ON (source) source, score, open_advisories
                        FROM stackpulse.trust_snapshots
                        WHERE project_id = %s
                        ORDER BY source, snapshot_date DESC
                    ) t
                    """,
                    (pid,),
                )
                trust_rows = {r["source"]: r for r in cur.fetchall()}

                cur.execute(
                    """
                    SELECT status
                    FROM stackpulse.data_quality_checks
                    WHERE project_id = %s AND source = 'gh_archive'
                    ORDER BY window_date DESC
                    LIMIT 1
                    """,
                    (pid,),
                )
                dq_row = cur.fetchone()

                inputs.append(
                    ProjectSignalInput(
                        project_id=pid,
                        display_name=p["display_name"],
                        category=p["category"],
                        mentions_current=int(m_row.get("cur_m") or 0),
                        mentions_previous=int(m_row.get("prev_m") or 0),
                        downloads_current=int(d_row["cur_dl"]) if d_row.get("cur_dl") is not None else None,
                        downloads_previous=int(d_row["prev_dl"]) if d_row.get("prev_dl") is not None else None,
                        contributors_current=int(g_row.get("cur_c") or 0),
                        contributors_previous=int(g_row.get("prev_c") or 0),
                        scorecard_score=(
                            float(trust_rows["openssf_scorecard"]["score"])
                            if "openssf_scorecard" in trust_rows and trust_rows["openssf_scorecard"]["score"] is not None
                            else None
                        ),
                        open_advisories=(
                            int(trust_rows["deps_dev"]["open_advisories"])
                            if "deps_dev" in trust_rows and trust_rows["deps_dev"]["open_advisories"] is not None
                            else None
                        ),
                        dq_status=dq_row["status"] if dq_row else "inconclusive",
                    )
                )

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

        with connect() as conn, conn.cursor() as cur:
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
                WHERE project_id = %s AND event_time >= %s AND match_confidence >= 0.80
                GROUP BY 1, 2
                ORDER BY 1 ASC
                """,
                (project_id, start_day),
            )
            social_series = cur.fetchall()

            cur.execute(
                """
                SELECT window_date, source, metric_name, observed_value,
                       reference_value, completeness_ratio, status, notes
                FROM stackpulse.data_quality_checks
                WHERE project_id = %s AND window_date >= %s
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
        with connect() as conn, conn.cursor() as cur:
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
