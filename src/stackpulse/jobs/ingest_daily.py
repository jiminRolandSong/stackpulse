"""Daily scheduled ingestion job: GH Archive export, packages, GH API DQ audit, and 90-day TTL cleanup."""

from __future__ import annotations

import argparse
import os
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import psycopg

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
    fetch_npm_range,
    fetch_pypi_range,
    get_previous_total,
    upsert_package_daily_metrics,
)
from stackpulse.connectors.social import prune_expired_social_mentions
from stackpulse.db import apply_schema, connect
from stackpulse.jobs.base import JobRunner, collect_failure, describe_http_error, log_event
from stackpulse.jobs.dq_audit import evaluate_gh_archive_star_audit, upsert_data_quality_checks
from stackpulse.jobs.seed_sync import sync_catalog_to_db
from stackpulse.seed_loader import SeedCatalog, load_seed_catalog

DEFAULT_PACKAGE_DAYS = 7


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


def is_latest_completed_day(target_date: date) -> bool:
    """Sources that only report a current total can describe this day and no earlier one."""
    return target_date >= datetime.now(timezone.utc).date() - timedelta(days=1)


def run_package_sync(
    catalog: SeedCatalog,
    *,
    target_date: date,
    package_days: int = DEFAULT_PACKAGE_DAYS,
    client: httpx.Client | None = None,
) -> int:
    """Sync downloads for the `package_days` days ending on target_date.

    PyPI and npm publish per-day history, so each value is stored under its own date and days that
    were late or missed are filled in. Crates.io and Docker Hub only expose the current total, so
    they are skipped for past dates instead of storing today's total under an old day.
    """
    own_client = client is None
    http = client or httpx.Client(timeout=20.0)
    start = target_date - timedelta(days=package_days - 1)
    rows: list[PackageDailyRow] = []
    failures: Counter[str] = Counter()

    def record_failure(source: str, project_id: str, package: str, exc: httpx.HTTPError) -> None:
        failures[f"{source} {describe_http_error(exc)}"] += 1
        log_event("connector_fetch_error", source=source, project_id=project_id, package=package, error=str(exc))

    try:
        with connect() as conn, JobRunner(conn, "package_sync") as state:
            for p in catalog.projects:
                for registry, packages, fetch_range in (
                    ("pypi", p.pypi, fetch_pypi_range),
                    ("npm", p.npm, fetch_npm_range),
                ):
                    for pkg in packages:
                        try:
                            daily = fetch_range(pkg, start, target_date, http)
                        except httpx.HTTPError as exc:
                            record_failure(registry, p.project_id, pkg, exc)
                            continue
                        rows.extend(
                            PackageDailyRow(p.project_id, registry, pkg, day, val, None)
                            for day, val in daily.items()
                        )
                if not is_latest_completed_day(target_date):
                    continue
                for registry, packages, fetch_total in (
                    ("crates", p.crates, fetch_crates_total),
                    ("dockerhub", p.dockerhub, fetch_dockerhub_total),
                ):
                    for pkg in packages:
                        try:
                            total = fetch_total(pkg, http)
                        except httpx.HTTPError as exc:
                            record_failure(registry, p.project_id, pkg, exc)
                            continue
                        if total is None:
                            continue
                        prev = get_previous_total(
                            conn, project_id=p.project_id, registry=registry, package_name=pkg, date_day=target_date
                        )
                        delta = compute_cumulative_delta(total, prev)
                        rows.append(PackageDailyRow(p.project_id, registry, pkg, target_date, delta, total))

            written = upsert_package_daily_metrics(conn, rows)
            state.rows_processed = written
            if failures:
                reasons = ", ".join(f"{reason} x{count}" for reason, count in failures.most_common())
                raise RuntimeError(f"{failures.total()} package fetches failed ({reasons}); the rest were saved")
            state.cursor_key = target_date.isoformat()
            return written
    finally:
        if own_client:
            http.close()


def _load_star_snapshot(cur: psycopg.Cursor, project_id: str, day: date) -> int | None:
    cur.execute(
        """
        SELECT reference_value
        FROM stackpulse.data_quality_checks
        WHERE project_id = %s
          AND source = 'gh_archive'
          AND metric_name = 'github_api_stars_total'
          AND window_date = %s
        """,
        (project_id, day),
    )
    row = cur.fetchone()
    return int(row["reference_value"]) if row and row["reference_value"] is not None else None


def _save_star_snapshot(cur: psycopg.Cursor, project_id: str, day: date, stars_total: int) -> None:
    """Save the daily total as the reference baseline for the next day."""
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
        (project_id, day, stars_total),
    )


def run_gh_archive_dq_audit(
    catalog: SeedCatalog,
    *,
    window_date: date,
    client: httpx.Client | None = None,
) -> int:
    """Compare stored GH Archive stars against GitHub API star deltas without mutating raw metrics.

    GitHub only reports the current star total, so a past window_date reuses the snapshots stored at
    the time instead of saving today's total under an old day.
    """
    use_live_total = is_latest_completed_day(window_date)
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

                    stars_total: int | None = None
                    if use_live_total:
                        try:
                            resp = http.get(f"https://api.github.com/repos/{p.github}")
                            if resp.status_code == 200:
                                stars_total = resp.json().get("stargazers_count")
                        except httpx.HTTPError as exc:
                            log_event("connector_fetch_error", source="github_api", project_id=p.project_id, error=str(exc))
                        if stars_total is not None:
                            _save_star_snapshot(cur, p.project_id, window_date, stars_total)
                    else:
                        stars_total = _load_star_snapshot(cur, p.project_id, window_date)

                    prev_total = _load_star_snapshot(cur, p.project_id, window_date - timedelta(days=1))
                    api_delta = (
                        stars_total - prev_total
                        if stars_total is not None and prev_total is not None and stars_total >= prev_total
                        else None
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
    default_date = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    parser = argparse.ArgumentParser(description="Run StackPulse daily ingestion, DQ audit, and TTL prune.")
    parser.add_argument("--seed", default="seed/projects.yaml")
    parser.add_argument("--date", default=default_date, help="Completed UTC target date (YYYY-MM-DD)")
    parser.add_argument(
        "--package-days",
        type=int,
        default=DEFAULT_PACKAGE_DAYS,
        help="Days of PyPI and npm history to sync, ending on --date (PyPI keeps 180)",
    )
    args = parser.parse_args()
    if args.package_days < 1:
        parser.error("--package-days must be at least 1")

    target_date = date.fromisoformat(args.date)
    catalog = load_seed_catalog(Path(args.seed))

    with connect() as conn:
        apply_schema(conn)
        sync_catalog_to_db(conn, catalog)

    failures: list[Exception] = []
    gh_count = pkg_count = dq_count = deleted = None
    with collect_failure(failures):
        gh_count = run_gh_archive_sync(catalog, target_date=target_date)
    with collect_failure(failures):
        pkg_count = run_package_sync(catalog, target_date=target_date, package_days=args.package_days)
    with collect_failure(failures):
        dq_count = run_gh_archive_dq_audit(catalog, window_date=target_date)
    with collect_failure(failures), connect() as conn, JobRunner(conn, "social_ttl_prune") as state:
        deleted = prune_expired_social_mentions(conn, retention_days=90)
        state.rows_processed = deleted

    log_event(
        "daily_pipeline_complete",
        gh_archive_rows=gh_count,
        packages=pkg_count,
        dq_checks=dq_count,
        pruned_mentions=deleted,
        failed_steps=len(failures),
    )
    if failures:
        raise SystemExit("; ".join(str(exc) for exc in failures))


if __name__ == "__main__":
    main()
