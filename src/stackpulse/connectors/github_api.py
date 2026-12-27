"""GitHub REST API connector: daily stars, commits, and contributors for the tracked repos (ADR-002).

Every request is a public read that works with the GitHub Actions token.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

import httpx
import psycopg

API_URL = "https://api.github.com"


class GitHubRateLimitError(RuntimeError):
    """GitHub refused the request because of a rate limit, so later requests would fail too."""


@dataclass(frozen=True)
class GitHubApiDailyRow:
    project_id: str
    date_day: date
    star_count: int
    commit_count: int
    unique_contributors: int


def _get(client: httpx.Client, url: str, params: dict[str, Any] | None = None) -> httpx.Response:
    resp = client.get(url, params=params)
    rate_limited = resp.status_code == 429 or (
        resp.status_code == 403
        and (resp.headers.get("x-ratelimit-remaining") == "0" or "retry-after" in resp.headers)
    )
    if rate_limited:
        raise GitHubRateLimitError(f"GitHub API rate limit reached (HTTP {resp.status_code})")
    resp.raise_for_status()
    return resp


def _iter_items(client: httpx.Client, url: str, params: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Yield items from every page, following the Link header."""
    resp = _get(client, url, params)
    while True:
        yield from resp.json()
        next_url = resp.links.get("next", {}).get("url")
        if not next_url:
            return
        resp = _get(client, next_url)


def _parse_day(timestamp: str) -> date:
    return datetime.fromisoformat(timestamp).astimezone(timezone.utc).date()


def _human_login(user: dict[str, Any] | None) -> str | None:
    """Return the login, or None for bots and deleted accounts."""
    if not user or user.get("type") == "Bot" or user["login"].endswith("[bot]"):
        return None
    return user["login"].lower()


def fetch_daily_stars(slug: str, start: date, end: date, client: httpx.Client) -> dict[date, int]:
    """Stars gained per day. GitHub returns weeks newest first, each with seven daily counts."""
    stars: dict[date, int] = {}
    url = f"{API_URL}/repos/{slug}/stargazers/history"
    for week in _iter_items(client, url, {"per_page": 30}):
        first_day = datetime.fromtimestamp(week["week"], timezone.utc).date()
        for offset, count in enumerate(week["days"]):
            day = first_day + timedelta(days=offset)
            if start <= day <= end:
                stars[day] = count
        if first_day <= start:
            break
    return stars


def fetch_github_daily(
    project_id: str, slug: str, start: date, end: date, client: httpx.Client
) -> list[GitHubApiDailyRow]:
    """Build one row per UTC day from start to end, including days without activity.

    A contributor is a person who committed to the default branch or opened an issue or pull request.
    """
    stars = fetch_daily_stars(slug, start, end, client)
    commits: Counter[date] = Counter()
    people: defaultdict[date, set[str]] = defaultdict(set)

    window_start = datetime.combine(start, time.min, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    window_end = datetime.combine(end, time(23, 59, 59), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    commit_params = {"since": window_start, "until": window_end, "per_page": 100}
    for item in _iter_items(client, f"{API_URL}/repos/{slug}/commits", commit_params):
        # since and until filter on the committer date, so the day must come from the same field
        day = _parse_day(item["commit"]["committer"]["date"])
        commits[day] += 1
        if item["author"]:
            person = _human_login(item["author"])
        else:
            # The commit email is not linked to a GitHub account, as in the postgres mirror
            person = item["commit"]["author"]["email"].lower()
        if person:
            people[day].add(person)

    # This endpoint returns pull requests as well. `since` filters on the update time, which is never
    # before the creation time, so it only shortens the list.
    issue_params = {
        "state": "all",
        "sort": "created",
        "direction": "desc",
        "since": window_start,
        "per_page": 100,
    }
    for item in _iter_items(client, f"{API_URL}/repos/{slug}/issues", issue_params):
        day = _parse_day(item["created_at"])
        if day < start:
            break
        person = _human_login(item["user"])
        if day <= end and person:
            people[day].add(person)

    days = [start + timedelta(days=n) for n in range((end - start).days + 1)]
    # Days outside the star history, such as before the repo existed, are left out, not stored as zero
    return [
        GitHubApiDailyRow(project_id, day, stars[day], commits[day], len(people[day])) for day in days if day in stars
    ]


def upsert_github_api_daily_metrics(conn: psycopg.Connection, rows: Iterable[GitHubApiDailyRow]) -> int:
    count = 0
    with conn.cursor() as cur:
        for r in rows:
            cur.execute(
                """
                INSERT INTO stackpulse.github_api_daily_metrics (
                    project_id, date_day, star_count, commit_count, unique_contributors, synced_at
                ) VALUES (%s, %s, %s, %s, %s, now())
                ON CONFLICT (project_id, date_day) DO UPDATE SET
                    star_count = EXCLUDED.star_count,
                    commit_count = EXCLUDED.commit_count,
                    unique_contributors = EXCLUDED.unique_contributors,
                    synced_at = now()
                """,
                (r.project_id, r.date_day, r.star_count, r.commit_count, r.unique_contributors),
            )
            count += 1
    conn.commit()
    return count
