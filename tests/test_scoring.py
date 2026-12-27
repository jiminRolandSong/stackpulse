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


def _signals(project_id: str, **overrides: int | None) -> ProjectSignalInput:
    values: dict[str, int | None] = {
        "mentions_current": 10,
        "mentions_previous": 5,
        "downloads_current": 100,
        "downloads_previous": 50,
        "contributors_current": 10,
        "contributors_previous": 5,
    }
    return ProjectSignalInput(project_id=project_id, display_name=project_id, category="db", **(values | overrides))


def test_unobserved_previous_window_abstains_instead_of_counting_as_zero() -> None:
    points = {
        p.project_id: p
        for p in compute_quadrant(
            [
                _signals("full"),
                _signals("no-history", mentions_previous=None, downloads_previous=None, contributors_previous=None),
                _signals("real-zero", mentions_previous=0),
                _signals("downloads-only", contributors_current=None, contributors_previous=None),
            ]
        )
    }
    assert points["no-history"].hype_score is None
    assert points["no-history"].adoption_score is None
    assert points["no-history"].quadrant == "insufficient_data"
    # A window that was observed and empty is still a valid baseline
    assert points["real-zero"].hype_score == 100.0
    assert points["downloads-only"].adoption_score is not None
