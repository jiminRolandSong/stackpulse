"""Unit tests for Data Quality Auditor thresholds and honest abstention."""

from datetime import date

from stackpulse.jobs.dq_audit import (
    classify_completeness,
    evaluate_gh_archive_star_audit,
    evaluate_github_api_coverage,
)


def test_dq_completeness_thresholds() -> None:
    ratio, status, _ = classify_completeness(92, 100)
    assert ratio == 0.92
    assert status == "ok"

    ratio, status, _ = classify_completeness(72, 100)
    assert ratio == 0.72
    assert status == "warn"

    ratio, status, _ = classify_completeness(40, 100)
    assert ratio == 0.40
    assert status == "degraded"


def test_dq_abstains_on_small_sample_or_missing_values() -> None:
    ratio, status, _ = classify_completeness(2, 3)
    assert ratio is None
    assert status == "inconclusive"

    ratio, status, _ = classify_completeness(None, 100)
    assert ratio is None
    assert status == "inconclusive"


def test_evaluate_gh_archive_star_audit_preserves_raw_values() -> None:
    row = evaluate_gh_archive_star_audit(
        project_id="duckdb",
        window_date=date(2026, 12, 26),
        gh_archive_stars=65,
        github_api_star_delta=100,
    )
    assert row.observed_value == 65.0
    assert row.reference_value == 100.0
    assert row.completeness_ratio == 0.65
    assert row.status == "warn"


def test_github_api_coverage_rates_stored_days() -> None:
    def status(stored_days: int) -> str:
        return evaluate_github_api_coverage(
            project_id="duckdb", window_date=date(2026, 12, 26), stored_days=stored_days
        ).status

    assert [status(n) for n in (30, 20, 7, 0)] == ["ok", "warn", "degraded", "degraded"]
