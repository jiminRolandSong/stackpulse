"""Daily scheduled ingestion job: packages (PyPI/npm/Crates/Docker Hub), GH API DQ audit, and 90-day TTL cleanup."""

from __future__ import annotations

import argparse
import os
from datetime import date, timedelta
from pathlib import Path

import httpx

from stackpulse.connectors.packages import (
    PackageDailyRow,
    compute_cumulative_delta,
    fetch_crates_total,
    fetch_dockerhub_total,
    fetch_npm_daily,
    fetch_pypi_daily,
    get_previous_total,
    upsert_package_daily_metrics,
)
from stackpulse.connectors.social import prune_expired_social_mentions
from stackpulse.db import apply_schema, connect
from stackpulse.jobs.base import JobRunner, log_event
from stackpulse.jobs.dq_audit import evaluate_gh_archive_star_audit, upsert_data_quality_checks
from stackpulse.jobs.seed_sync import sync_catalog_to_db
from stackpulse.seed_loader import SeedCatalog, load_seed_catalog


def run_package_sync(
    catalog: SeedCatalog,
    *,
    target_date: date,
    client: httpx.Client | None = None,
) -> int:
    own_client = client is None
    http = client or httpx.Client(timeout=20.0)
    rows: list[PackageDailyRow] = []
    try:
        with connect() as conn, JobRunner(conn, "package_sync") as state:
            for p in catalog.projects:
                for pkg in p.pypi:
                    val = fetch_pypi_daily(pkg, http)
                    if val is not None:
                        rows.append(PackageDailyRow(p.project_id, "pypi", pkg, target_date, val, None))
                for pkg in p.npm:
                    val = fetch_npm_daily(pkg, http)
                    if val is not None:
                        rows.append(PackageDailyRow(p.project_id, "npm", pkg, target_date, val, None))
                for crate in p.crates:
                    total = fetch_crates_total(crate, http)
                    if total is not None:
                        prev = get_previous_total(
                            conn, project_id=p.project_id, registry="crates", package_name=crate, date_day=target_date
                        )
                        delta = compute_cumulative_delta(total, prev)
                        rows.append(PackageDailyRow(p.project_id, "crates", crate, target_date, delta, total))
                for img in p.dockerhub:
                    total = fetch_dockerhub_total(img, http)
                    if total is not None:
                        prev = get_previous_total(
                            conn, project_id=p.project_id, registry="dockerhub", package_name=img, date_day=target_date
                        )
                        delta = compute_cumulative_delta(total, prev)
                        rows.append(PackageDailyRow(p.project_id, "dockerhub", img, target_date, delta, total))

            written = upsert_package_daily_metrics(conn, rows)
            state.rows_processed = written
            state.cursor_key = target_date.isoformat()
            return written
    finally:
        if own_client:
            http.close()


def run_gh_archive_dq_audit(
    catalog: SeedCatalog,
    *,
    window_date: date,
    client: httpx.Client | None = None,
) -> int:
    """Compare stored GH Archive stars against GitHub API star deltas without mutating raw metrics."""
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "stackpulse/0.1"}
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"

    own_client = client is None
    http = client or httpx.Client(headers=headers, timeout=20.0)
    try:
        with connect() as conn, JobRunner(conn, "dq_audit") as state:
            checks = []
            with conn.cursor() as cur:
                for p in catalog.projects:
                    cur.execute(
                        """
                        SELECT SUM(star_count) AS stars
                        FROM stackpulse.github_daily_metrics
                        WHERE project_id = %s AND date_day = %s
                        """,
                        (p.project_id, window_date),
                    )
                    row = cur.fetchone()
                    observed = int(row["stars"]) if row and row["stars"] is not None else None

                    # Record current total star snapshot in trust_snapshots or compute delta if prior snapshot exists
                    resp = http.get(f"https://api.github.com/repos/{p.github}")
                    api_delta: int | None = None
                    if resp.status_code == 200:
                        stars_total = resp.json().get("stargazers_count")
                        if isinstance(stars_total, int):
                            cur.execute(
                                """
                                SELECT reference_value
                                FROM stackpulse.data_quality_checks
                                WHERE project_id = %s
                                  AND source = 'gh_archive'
                                  AND metric_name = 'github_api_stars_total'
                                  AND window_date = %s
                                """,
                                (p.project_id, window_date - timedelta(days=1)),
                            )
                            prev_snap = cur.fetchone()
                            if prev_snap and prev_snap["reference_value"] is not None:
                                prev_val = int(prev_snap["reference_value"])
                                if stars_total >= prev_val:
                                    api_delta = stars_total - prev_val

                            # Save daily total snapshot as reference baseline for next day
                            cur.execute(
                                """
                                INSERT INTO stackpulse.data_quality_checks (
                                    project_id, source, window_date, metric_name,
                                    observed_value, reference_value, completeness_ratio,
                                    status, notes, checked_at
                                ) VALUES (%s, 'gh_archive', %s, 'github_api_stars_total', NULL, %s, NULL, 'ok', 'Daily GitHub API stargazers snapshot', now())
                                ON CONFLICT (project_id, source, window_date, metric_name) DO UPDATE SET
                                    reference_value = EXCLUDED.reference_value,
                                    checked_at = now()
                                """,
                                (p.project_id, window_date, stars_total),
                            )

                    checks.append(
                        evaluate_gh_archive_star_audit(
                            project_id=p.project_id,
                            window_date=window_date,
                            gh_archive_stars=observed,
                            github_api_star_delta=api_delta,
                        )
                    )

            written = upsert_data_quality_checks(conn, checks)
            state.rows_processed = written
            state.cursor_key = window_date.isoformat()
            return written
    finally:
        if own_client:
            http.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run StackPulse daily ingestion, DQ audit, and TTL prune.")
    parser.add_argument("--seed", default="seed/projects.yaml")
    parser.add_argument("--date", default=date.today().isoformat(), help="UTC target date (YYYY-MM-DD)")
    args = parser.parse_args()

    target_date = date.fromisoformat(args.date)
    catalog = load_seed_catalog(Path(args.seed))

    with connect() as conn:
        apply_schema(conn)
        sync_catalog_to_db(conn, catalog)

    pkg_count = run_package_sync(catalog, target_date=target_date)
    dq_count = run_gh_archive_dq_audit(catalog, window_date=target_date)

    with connect() as conn, JobRunner(conn, "social_ttl_prune") as state:
        deleted = prune_expired_social_mentions(conn, retention_days=90)
        state.rows_processed = deleted

    log_event("daily_pipeline_complete", packages=pkg_count, dq_checks=dq_count, pruned_mentions=deleted)


if __name__ == "__main__":
    main()
