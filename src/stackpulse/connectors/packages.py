"""Package and container registry adoption connectors: PyPI, npm, Crates.io, Docker Hub."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Iterable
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


def fetch_pypi_daily(package: str, client: httpx.Client) -> int | None:
    resp = client.get(f"https://pypistats.org/api/packages/{quote(package, safe='')}/recent")
    if resp.status_code != 200:
        return None
    data = resp.json().get("data") or {}
    val = data.get("last_day")
    return int(val) if val is not None else None


def fetch_npm_daily(package: str, client: httpx.Client) -> int | None:
    resp = client.get(f"https://api.npmjs.org/downloads/point/last-day/{quote(package, safe='@/')}")
    if resp.status_code != 200:
        return None
    val = resp.json().get("downloads")
    return int(val) if val is not None else None


def fetch_crates_total(crate: str, client: httpx.Client) -> int | None:
    resp = client.get(
        f"https://crates.io/api/v1/crates/{quote(crate, safe='')}",
        headers={"User-Agent": USER_AGENT},
    )
    if resp.status_code != 200:
        return None
    crate_obj = resp.json().get("crate") or {}
    val = crate_obj.get("downloads")
    return int(val) if val is not None else None


def fetch_dockerhub_total(repo_slug: str, client: httpx.Client) -> int | None:
    """Fetch cumulative pull_count from Docker Hub (expects 'namespace/repo', e.g. 'library/postgres')."""
    if "/" not in repo_slug:
        repo_slug = f"library/{repo_slug}"
    namespace, repo = repo_slug.split("/", 1)
    resp = client.get(
        f"https://hub.docker.com/v2/repositories/{quote(namespace, safe='')}/{quote(repo, safe='')}/"
    )
    if resp.status_code != 200:
        return None
    val = resp.json().get("pull_count")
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
