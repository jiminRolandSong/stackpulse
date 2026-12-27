"""Daily scheduled ingestion job: GH Archive export, packages, GH API DQ audit, and 90-day TTL cleanup."""

from __future__ import annotations

import argparse
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

from stackpulse.connectors.gh_archive import (
    export_and_fetch_gh_archive_day,
    fetch_gh_archive_day_via_query_results,
    load_github_repo_id_map,
    upsert_github_daily_metrics,
)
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


def run_gh_archive_sync(
    catalog: SeedCatalog,
    *,
    target_date: date,
    athena_client: Any = None,
    s3_client: Any = None,
) -> int | None:
    """Sync one UTC day from gh-archive-lakehouse via Athena UNLOAD (if S3 prefix set) or GetQueryResults."""
    source_table = os.environ.get("STACKPULSE_ATHENA_SOURCE_TABLE", "").strip()
    if not source_table:
        log_event(
            "gh_archive_sync_skipped",
            reason="STACKPULSE_ATHENA_SOURCE_TABLE not configured",
        )
        return None

    s3_prefix = os.environ.get("STACKPULSE_ATHENA_S3_PREFIX", "").strip()
    athena_db = os.environ.get("STACKPULSE_ATHENA_DATABASE", "gh_archive_silver").strip() or "gh_archive_silver"
    athena_wg = os.environ.get("STACKPULSE_ATHENA_WORKGROUP", "gh-archive").strip() or "gh-archive"

    with connect() as conn, JobRunner(conn, "gh_archive_sync") as state:
        repo_id_map = load_github_repo_id_map(conn)
        if len(repo_id_map) < len(catalog.projects):
            sync_catalog_to_db(conn, catalog, resolve_github_ids=True)
            repo_id_map = load_github_repo_id_map(conn)
        if not repo_id_map:
            raise RuntimeError("No numeric GitHub repo_id mappings resolved in stackpulse.project_sources")

        if s3_prefix:
            rows = export_and_fetch_gh_archive_day(
                source_table=source_table,
                target_s3_prefix=s3_prefix,
                athena_database=athena_db,
                athena_workgroup=athena_wg,
                date_day=target_date,
                repo_id_to_project=repo_id_map,
                athena_client=athena_client,
                s3_client=s3_client,
            )
        else:
            rows = fetch_gh_archive_day_via_query_results(
                source_table=source_table,
                athena_database=athena_db,
                athena_workgroup=athena_wg,
                date_day=target_date,
                repo_id_to_project=repo_id_map,
                athena_client=athena_client,
            )
        written = upsert_github_daily_metrics(conn, rows)
        state.rows_processed = written
        state.cursor_key = target_date.isoformat()
        return written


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
                    try:
                        val = fetch_pypi_daily(pkg, http)
                        if val is not None:
                            rows.append(PackageDailyRow(p.project_id, "pypi", pkg, target_date, val, None))
                    except httpx.HTTPError as exc:
                        log_event("connector_fetch_error", source="pypi", project_id=p.project_id, package=pkg, error=str(exc))
                for pkg in p.npm:
                    try:
                        val = fetch_npm_daily(pkg, http)
                        if val is not None:
                            rows.append(PackageDailyRow(p.project_id, "npm", pkg, target_date, val, None))
                    except httpx.HTTPError as exc:
                        log_event("connector_fetch_error", source="npm", project_id=p.project_id, package=pkg, error=str(exc))
                for crate in p.crates:
                    try:
                        total = fetch_crates_total(crate, http)
                        if total is not None:
                            prev = get_previous_total(
                                conn, project_id=p.project_id, registry="crates", package_name=crate, date_day=target_date
                            )
                            delta = compute_cumulative_delta(total, prev)
                            rows.append(PackageDailyRow(p.project_id, "crates", crate, target_date, delta, total))
                    except httpx.HTTPError as exc:
                        log_event("connector_fetch_error", source="crates", project_id=p.project_id, package=crate, error=str(exc))
                for img in p.dockerhub:
                    try:
                        total = fetch_dockerhub_total(img, http)
                        if total is not None:
                            prev = get_previous_total(
                                conn, project_id=p.project_id, registry="dockerhub", package_name=img, date_day=target_date
                            )
                            delta = compute_cumulative_delta(total, prev)
                            rows.append(PackageDailyRow(p.project_id, "dockerhub", img, target_date, delta, total))
                    except httpx.HTTPError as exc:
                        log_event("connector_fetch_error", source="dockerhub", project_id=p.project_id, package=img, error=str(exc))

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
    http = client or httpx.Client(headers=headers, timeout=20.0, follow_redirects=True)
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

                    api_delta: int | None = None
                    try:
                        resp = http.get(f"https://api.github.com/repos/{p.github}")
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
                    except httpx.HTTPError as exc:
                        log_event("connector_fetch_error", source="github_api", project_id=p.project_id, error=str(exc))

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
    default_date = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    parser = argparse.ArgumentParser(description="Run StackPulse daily ingestion, DQ audit, and TTL prune.")
    parser.add_argument("--seed", default="seed/projects.yaml")
    parser.add_argument("--date", default=default_date, help="Completed UTC target date (YYYY-MM-DD)")
    args = parser.parse_args()

    target_date = date.fromisoformat(args.date)
    catalog = load_seed_catalog(Path(args.seed))

    with connect() as conn:
        apply_schema(conn)
        sync_catalog_to_db(conn, catalog)

    gh_count = run_gh_archive_sync(catalog, target_date=target_date)
    pkg_count = run_package_sync(catalog, target_date=target_date)
    dq_count = run_gh_archive_dq_audit(catalog, window_date=target_date)

    with connect() as conn, JobRunner(conn, "social_ttl_prune") as state:
        deleted = prune_expired_social_mentions(conn, retention_days=90)
        state.rows_processed = deleted

    log_event(
        "daily_pipeline_complete",
        gh_archive_rows=gh_count,
        packages=pkg_count,
        dq_checks=dq_count,
        pruned_mentions=deleted,
    )


if __name__ == "__main__":
    main()
