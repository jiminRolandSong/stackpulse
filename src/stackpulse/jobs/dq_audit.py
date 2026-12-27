"""Data Quality Auditor: GitHub API coverage, and GH Archive daily metrics against GitHub REST API deltas.

Design invariant (ADR-001): NEVER overwrite or backfill raw github_daily_metrics.
Always record completeness_ratio and status ('ok', 'warn', 'degraded', 'inconclusive')
into stackpulse.data_quality_checks.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Iterable

import psycopg

MIN_REFERENCE_DELTA = 5
COVERAGE_DAYS = 30


@dataclass(frozen=True)
class DataQualityCheckRow:
    project_id: str
    source: str
    window_date: date
    metric_name: str
    observed_value: float | None
    reference_value: float | None
    completeness_ratio: float | None
    status: str  # 'ok' | 'warn' | 'degraded' | 'inconclusive'
    notes: str | None = None


def classify_completeness(
    observed: float | None,
    reference: float | None,
    *,
    min_reference: float = MIN_REFERENCE_DELTA,
) -> tuple[float | None, str, str]:
    """Classify completeness ratio without mutating source metrics."""
    if observed is None or reference is None:
        return None, "inconclusive", "Missing observed or reference measurement."
    if reference < min_reference:
        return None, "inconclusive", f"Reference delta ({reference}) below minimum sample size ({min_reference})."

    ratio = round(observed / reference, 4)
    if ratio >= 0.85:
        return ratio, "ok", "Within expected completeness threshold (>= 85%)."
    if ratio >= 0.60:
        return ratio, "warn", "Partial undercount detected (60%–85% of reference)."
    return ratio, "degraded", "Severe undercount detected (< 60% of reference)."


def evaluate_gh_archive_star_audit(
    *,
    project_id: str,
    window_date: date,
    gh_archive_stars: int | None,
    github_api_star_delta: int | None,
) -> DataQualityCheckRow:
    ratio, status, notes = classify_completeness(gh_archive_stars, github_api_star_delta)
    return DataQualityCheckRow(
        project_id=project_id,
        source="gh_archive",
        window_date=window_date,
        metric_name="daily_star_delta",
        observed_value=float(gh_archive_stars) if gh_archive_stars is not None else None,
        reference_value=float(github_api_star_delta) if github_api_star_delta is not None else None,
        completeness_ratio=ratio,
        status=status,
        notes=notes,
    )


def evaluate_github_api_coverage(*, project_id: str, window_date: date, stored_days: int) -> DataQualityCheckRow:
    """Rate how many of the last COVERAGE_DAYS days have GitHub API data."""
    ratio, status, _ = classify_completeness(stored_days, COVERAGE_DAYS)
    return DataQualityCheckRow(
        project_id=project_id,
        source="github_api",
        window_date=window_date,
        metric_name="daily_coverage",
        observed_value=stored_days,
        reference_value=COVERAGE_DAYS,
        completeness_ratio=ratio,
        status=status,
        notes=f"GitHub API data is stored for {stored_days} of the last {COVERAGE_DAYS} days.",
    )


def upsert_data_quality_checks(
    conn: psycopg.Connection,
    rows: Iterable[DataQualityCheckRow],
) -> int:
    count = 0
    with conn.cursor() as cur:
        for r in rows:
            cur.execute(
                """
                INSERT INTO stackpulse.data_quality_checks (
                    project_id, source, window_date, metric_name,
                    observed_value, reference_value, completeness_ratio,
                    status, notes, checked_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, now())
                ON CONFLICT (project_id, source, window_date, metric_name) DO UPDATE SET
                    observed_value = EXCLUDED.observed_value,
                    reference_value = EXCLUDED.reference_value,
                    completeness_ratio = EXCLUDED.completeness_ratio,
                    status = EXCLUDED.status,
                    notes = EXCLUDED.notes,
                    checked_at = now()
                """,
                (
                    r.project_id,
                    r.source,
                    r.window_date,
                    r.metric_name,
                    r.observed_value,
                    r.reference_value,
                    r.completeness_ratio,
                    r.status,
                    r.notes,
                ),
            )
            count += 1
    conn.commit()
    return count
