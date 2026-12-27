"""Package and container registry adoption connectors: PyPI, npm, Crates.io, Docker Hub."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Iterable
from urllib.parse import quote

import httpx
import psycopg

USER_AGENT = "stackpulse/0.1 (+https://github.com/jiminRolandSong/stackpulse)"


@dataclass(frozen=True)
class PackageDailyRow:
    project_id: str
    registry: str  # 'pypi' | 'npm' | 'crates' | 'dockerhub'
    package_name: str
    date_day: date
    downloads_daily: int | None
    downloads_total: int | None = None


def compute_cumulative_delta(current_total: int, previous_total: int | None) -> int | None:
    """Compute honest daily delta from cumulative counters; return None if prior day missing or reset."""
    if previous_total is None or current_total < previous_total:
        return None
    return current_total - previous_total


def _get_json(client: httpx.Client, url: str, **kwargs: Any) -> dict[str, Any] | None:
    """Return the JSON body, or None if the package does not exist. Raises on any other error."""
    resp = client.get(url, **kwargs)
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    return resp.json()


def fetch_pypi_range(package: str, start: date, end: date, client: httpx.Client) -> dict[date, int]:
    """Daily PyPI downloads without mirrors, keyed by the day they happened (180 days are kept)."""
    body = _get_json(
        client,
        f"https://pypistats.org/api/packages/{quote(package, safe='')}/overall",
        params={"mirrors": "false"},
    )
    daily: dict[date, int] = {}
    for entry in (body or {}).get("data") or []:
        day = date.fromisoformat(entry["date"])
        if entry.get("category") == "without_mirrors" and start <= day <= end:
            daily[day] = int(entry["downloads"])
    return daily


def fetch_npm_range(package: str, start: date, end: date, client: httpx.Client) -> dict[date, int]:
    """Daily npm downloads keyed by the day they happened.

    npm reports 0 for days it has not processed yet, so zeros are left out rather than stored.
    """
    body = _get_json(
        client,
        f"https://api.npmjs.org/downloads/range/{start.isoformat()}:{end.isoformat()}/{quote(package, safe='@/')}",
    )
    return {
        date.fromisoformat(entry["day"]): int(entry["downloads"])
        for entry in (body or {}).get("downloads") or []
        if entry.get("downloads")
    }


def fetch_crates_total(crate: str, client: httpx.Client) -> int | None:
    body = _get_json(
        client,
        f"https://crates.io/api/v1/crates/{quote(crate, safe='')}",
        headers={"User-Agent": USER_AGENT},
    )
    val = ((body or {}).get("crate") or {}).get("downloads")
    return int(val) if val is not None else None


def fetch_dockerhub_total(repo_slug: str, client: httpx.Client) -> int | None:
    """Fetch cumulative pull_count from Docker Hub (expects 'namespace/repo', e.g. 'library/postgres')."""
    if "/" not in repo_slug:
        repo_slug = f"library/{repo_slug}"
    namespace, repo = repo_slug.split("/", 1)
    body = _get_json(
        client,
        f"https://hub.docker.com/v2/repositories/{quote(namespace, safe='')}/{quote(repo, safe='')}/",
    )
    val = (body or {}).get("pull_count")
    return int(val) if val is not None else None


def get_previous_total(
    conn: psycopg.Connection,
    *,
    project_id: str,
    registry: str,
    package_name: str,
    date_day: date,
) -> int | None:
    prev_day = date_day - timedelta(days=1)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT downloads_total
            FROM stackpulse.package_daily_metrics
            WHERE project_id = %s
              AND registry = %s
              AND package_name = %s
              AND date_day = %s
            """,
            (project_id, registry, package_name, prev_day),
        )
        row = cur.fetchone()
    if row is None or row["downloads_total"] is None:
        return None
    return int(row["downloads_total"])


def upsert_package_daily_metrics(
    conn: psycopg.Connection,
    rows: Iterable[PackageDailyRow],
) -> int:
    count = 0
    with conn.cursor() as cur:
        for r in rows:
            cur.execute(
                """
                INSERT INTO stackpulse.package_daily_metrics (
                    project_id, registry, package_name, date_day,
                    downloads_daily, downloads_total, synced_at
                ) VALUES (%s, %s, %s, %s, %s, %s, now())
                ON CONFLICT (project_id, registry, package_name, date_day) DO UPDATE SET
                    downloads_daily = EXCLUDED.downloads_daily,
                    downloads_total = EXCLUDED.downloads_total,
                    synced_at = now()
                """,
                (
                    r.project_id,
                    r.registry,
                    r.package_name,
                    r.date_day,
                    r.downloads_daily,
                    r.downloads_total,
                ),
            )
            count += 1
    conn.commit()
    return count
