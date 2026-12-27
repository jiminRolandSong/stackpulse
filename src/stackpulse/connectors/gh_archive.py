"""GH Archive connector: partition-bounded Athena UNLOAD builder and idempotent upsert."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Iterable, Sequence

import psycopg

DEFAULT_SCAN_CUTOFF_BYTES = 250 * 1024 * 1024  # 250 MB hard cap per daily export


@dataclass(frozen=True)
class GitHubDailyRow:
    project_id: str
    repo_id: int
    date_day: date
    repo_name: str
    star_count: int = 0
    fork_count: int = 0
    code_event_count: int = 0
    issue_count: int = 0
    release_count: int = 0
    unique_contributors: int = 0
    total_events: int = 0


def build_athena_export_sql(
    *,
    source_table: str,
    target_s3_prefix: str,
    date_day: date,
    repo_ids: Sequence[int],
) -> str:
    """Build a partition-pruned Athena UNLOAD SQL query targeting int_repo_daily_stats.

    Never reads mart_trending_repos (which truncates to top 100) and always bounds date_day.
    """
    if not repo_ids:
        raise ValueError("repo_ids must not be empty")
    if not target_s3_prefix.startswith("s3://"):
        raise ValueError("target_s3_prefix must start with s3://")

    id_list = ", ".join(str(int(rid)) for rid in sorted(set(repo_ids)))
    day_str = date_day.isoformat()
    prefix = target_s3_prefix.rstrip("/") + f"/date_day={day_str}/"

    return (
        f"UNLOAD (\n"
        f"  SELECT repo_id, repo_name, date_day, star_count, fork_count,\n"
        f"         code_event_count, issue_count, release_count,\n"
        f"         unique_contributors, total_events\n"
        f"  FROM {source_table}\n"
        f"  WHERE date_day = DATE '{day_str}'\n"
        f"    AND repo_id IN ({id_list})\n"
        f") TO '{prefix}'\n"
        f"WITH (format = 'JSON');"
    )


def upsert_github_daily_metrics(
    conn: psycopg.Connection,
    rows: Iterable[GitHubDailyRow],
) -> int:
    """Idempotently upsert daily GitHub metrics into stackpulse.github_daily_metrics."""
    count = 0
    with conn.cursor() as cur:
        for r in rows:
            cur.execute(
                """
                INSERT INTO stackpulse.github_daily_metrics (
                    project_id, repo_id, date_day, repo_name,
                    star_count, fork_count, code_event_count,
                    issue_count, release_count, unique_contributors,
                    total_events, synced_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now())
                ON CONFLICT (project_id, repo_id, date_day) DO UPDATE SET
                    repo_name = EXCLUDED.repo_name,
                    star_count = EXCLUDED.star_count,
                    fork_count = EXCLUDED.fork_count,
                    code_event_count = EXCLUDED.code_event_count,
                    issue_count = EXCLUDED.issue_count,
                    release_count = EXCLUDED.release_count,
                    unique_contributors = EXCLUDED.unique_contributors,
                    total_events = EXCLUDED.total_events,
                    synced_at = now()
                """,
                (
                    r.project_id,
                    r.repo_id,
                    r.date_day,
                    r.repo_name,
                    r.star_count,
                    r.fork_count,
                    r.code_event_count,
                    r.issue_count,
                    r.release_count,
                    r.unique_contributors,
                    r.total_events,
                ),
            )
            count += 1
    conn.commit()
    return count
