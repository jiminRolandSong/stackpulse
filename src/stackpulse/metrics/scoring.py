"""Deterministic Hype x Adoption scoring with honest abstention and separated Trust badges."""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class ProjectSignalInput:
    project_id: str
    display_name: str
    category: str
    # None in any window means it was not observed for long enough to compare, unlike a real 0
    mentions_current: int | None
    mentions_previous: int | None
    downloads_current: int | None
    downloads_previous: int | None
    contributors_current: int | None
    contributors_previous: int | None
    scorecard_score: float | None = None
    open_advisories: int | None = None
    dq_status: str = "inconclusive"


@dataclass(frozen=True)
class ProjectQuadrantPoint:
    project_id: str
    display_name: str
    category: str
    hype_score: float | None
    adoption_score: float | None
    quadrant: str  # 'breakout' | 'hype_heavy' | 'quiet_workhorse' | 'emerging' | 'insufficient_data'
    scorecard_score: float | None
    open_advisories: int | None
    dq_status: str


def _log_growth(current: float, previous: float) -> float:
    """Symmetric log-ratio growth with Laplace smoothing (+1) so zero baselines don't explode."""
    return math.log1p(max(current, 0.0)) - math.log1p(max(previous, 0.0))


def _observed_growth(current: int | None, previous: int | None) -> float | None:
    """Growth between two windows, or None when either was not observed or both are empty."""
    if current is None or previous is None or (current == 0 and previous == 0):
        return None
    return _log_growth(current, previous)


def _percentile_scores(raw_map: dict[str, float | None]) -> dict[str, float | None]:
    valid = [(pid, val) for pid, val in raw_map.items() if val is not None]
    if not valid:
        return {pid: None for pid in raw_map}
    if len(valid) == 1:
        pid = valid[0][0]
        return {k: (50.0 if k == pid else None) for k in raw_map}

    sorted_vals = sorted(v for _, v in valid)
    n = len(sorted_vals)
    result: dict[str, float | None] = {}
    for pid, val in raw_map.items():
        if val is None:
            result[pid] = None
            continue
        # Average rank for ties for deterministic output
        less = sum(1 for x in sorted_vals if x < val)
        equal = sum(1 for x in sorted_vals if x == val)
        avg_rank = less + (equal - 1) / 2.0
        result[pid] = round((avg_rank / (n - 1)) * 100.0, 1)
    return result


def classify_quadrant(hype: float | None, adoption: float | None) -> str:
    if hype is None or adoption is None:
        return "insufficient_data"
    if hype >= 50.0 and adoption >= 50.0:
        return "breakout"
    if hype >= 50.0 and adoption < 50.0:
        return "hype_heavy"
    if hype < 50.0 and adoption >= 50.0:
        return "quiet_workhorse"
    return "emerging"


def compute_quadrant(inputs: list[ProjectSignalInput]) -> list[ProjectQuadrantPoint]:
    """Compute Hype (social mention growth) x Adoption (download + contributor growth) scores."""
    raw_hype: dict[str, float | None] = {}
    raw_adoption: dict[str, float | None] = {}

    for item in inputs:
        raw_hype[item.project_id] = _observed_growth(item.mentions_current, item.mentions_previous)

        parts = [
            growth
            for growth in (
                _observed_growth(item.downloads_current, item.downloads_previous),
                _observed_growth(item.contributors_current, item.contributors_previous),
            )
            if growth is not None
        ]
        raw_adoption[item.project_id] = sum(parts) / len(parts) if parts else None

    hype_scores = _percentile_scores(raw_hype)
    adoption_scores = _percentile_scores(raw_adoption)

    points: list[ProjectQuadrantPoint] = []
    for item in inputs:
        h = hype_scores[item.project_id]
        a = adoption_scores[item.project_id]
        points.append(
            ProjectQuadrantPoint(
                project_id=item.project_id,
                display_name=item.display_name,
                category=item.category,
                hype_score=h,
                adoption_score=a,
                quadrant=classify_quadrant(h, a),
                scorecard_score=item.scorecard_score,
                open_advisories=item.open_advisories,
                dq_status=item.dq_status,
            )
        )
    return points
