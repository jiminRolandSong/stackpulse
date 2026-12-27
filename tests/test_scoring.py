"""Unit tests for deterministic Hype x Adoption scoring and honest abstention."""

from stackpulse.metrics.scoring import ProjectSignalInput, compute_quadrant


def test_scoring_separates_breakout_hype_and_quiet_workhorse() -> None:
    inputs = [
        ProjectSignalInput(
            project_id="breakout-db",
            display_name="BreakoutDB",
            category="olap",
            mentions_current=200,
            mentions_previous=40,
            downloads_current=500_000,
            downloads_previous=150_000,
            contributors_current=90,
            contributors_previous=40,
            scorecard_score=8.5,
            open_advisories=0,
            dq_status="ok",
        ),
        ProjectSignalInput(
            project_id="hype-db",
            display_name="HypeDB",
            category="ai-infra",
            mentions_current=300,
            mentions_previous=50,
            downloads_current=10_000,
            downloads_previous=15_000,
            contributors_current=12,
            contributors_previous=15,
            scorecard_score=5.2,
            open_advisories=2,
            dq_status="warn",
        ),
        ProjectSignalInput(
            project_id="quiet-db",
            display_name="QuietDB",
            category="db",
            mentions_current=20,
            mentions_previous=35,
            downloads_current=2_000_000,
            downloads_previous=600_000,
            contributors_current=140,
            contributors_previous=70,
            scorecard_score=9.1,
            open_advisories=0,
            dq_status="ok",
        ),
        ProjectSignalInput(
            project_id="silent-db",
            display_name="SilentDB",
            category="lakehouse",
            mentions_current=0,
            mentions_previous=0,
            downloads_current=None,
            downloads_previous=None,
            contributors_current=0,
            contributors_previous=0,
            dq_status="inconclusive",
        ),
    ]

    points = {p.project_id: p for p in compute_quadrant(inputs)}
    assert points["breakout-db"].quadrant == "breakout"
    assert points["hype-db"].quadrant == "hype_heavy"
    assert points["quiet-db"].quadrant == "quiet_workhorse"
    assert points["silent-db"].quadrant == "insufficient_data"
    assert points["silent-db"].hype_score is None
    assert points["silent-db"].adoption_score is None

    # Trust badges stay separate and untouched
    assert points["hype-db"].scorecard_score == 5.2
    assert points["hype-db"].open_advisories == 2
    assert points["hype-db"].dq_status == "warn"
