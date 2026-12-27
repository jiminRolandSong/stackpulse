"""Scheduled social ingestion job: HN Algolia + Bluesky CNPG replica (paged) or public search fallback."""

from __future__ import annotations

import argparse
import os
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import httpx
import psycopg

from stackpulse.connectors.social import (
    SocialMentionRow,
    fetch_bluesky_public_mentions,
    fetch_bluesky_replica_window,
    fetch_hn_mentions,
    insert_social_mentions,
    match_bluesky_post_row,
)
from stackpulse.db import apply_schema, connect, get_watermark
from stackpulse.entity_resolver import EntityResolver
from stackpulse.jobs.base import JobRunner, JobRunState, collect_failure, describe_http_error, log_event
from stackpulse.seed_loader import SeedCatalog, SeedProject, load_seed_catalog

REPLICA_BATCH_LIMIT = 50_000
REPLICA_MAX_BATCHES = 10
HN_MAX_WINDOW = timedelta(days=7)


def _search_projects(
    conn: psycopg.Connection,
    state: JobRunState,
    catalog: SeedCatalog,
    *,
    source: str,
    fetch: Callable[[SeedProject], list[SocialMentionRow]],
) -> None:
    """Search every project, keep what was found, and raise if any search failed.

    Raising inside JobRunner marks the run failed and leaves the cursor where it was, so the next
    run searches the same window again. Replayed posts are ignored by insert_social_mentions.
    """
    failures: Counter[str] = Counter()
    for project in catalog.projects:
        try:
            rows = fetch(project)
        except httpx.HTTPError as exc:
            failures[describe_http_error(exc)] += 1
            log_event("connector_fetch_error", source=source, project_id=project.project_id, error=str(exc))
            continue
        state.rows_processed += insert_social_mentions(conn, rows)

    if failures:
        reasons = ", ".join(f"{reason} x{count}" for reason, count in failures.most_common())
        raise RuntimeError(
            f"{source} search failed for {failures.total()}/{len(catalog.projects)} projects "
            f"({reasons}); cursor not advanced"
        )


def run_hn_search(
    conn: psycopg.Connection,
    state: JobRunState,
    *,
    catalog: SeedCatalog,
    resolver: EntityResolver,
    client: httpx.Client,
    now: datetime,
    lookback_hours: int,
    backfill_days: int = 0,
) -> None:
    """Search Hacker News since the cursor, or replay the last `backfill_days` days."""
    wm = get_watermark(conn, "hn_fetcher")
    if backfill_days:
        since = now - timedelta(days=backfill_days)
    elif wm and wm.get("cursor_time"):
        since = wm["cursor_time"] - timedelta(minutes=10)
    else:
        since = now - timedelta(hours=lookback_hours)

    # Algolia returns at most 1,000 hits per search, so long windows are split. Newest first: the
    # API treats the oldest stored mention as the start of coverage, so a backfill that stops
    # early must not leave a gap behind it.
    until = now
    while until > since:
        lower = max(since, until - HN_MAX_WINDOW)
        _search_projects(
            conn,
            state,
            catalog,
            source="hackernews",
            fetch=lambda project: fetch_hn_mentions(
                project.display_name,
                since_epoch=int(lower.timestamp()),
                until_epoch=int(until.timestamp()),
                resolver=resolver,
                client=client,
            ),
        )
        until = lower
    state.cursor_time = now


def run_bluesky_public_search(
    conn: psycopg.Connection,
    state: JobRunState,
    *,
    catalog: SeedCatalog,
    resolver: EntityResolver,
    client: httpx.Client,
    now: datetime,
    lookback_hours: int,
) -> None:
    wm = get_watermark(conn, "bluesky_matcher")
    since = (
        wm["cursor_time"] - timedelta(minutes=5)
        if wm and wm.get("cursor_time")
        else now - timedelta(hours=lookback_hours)
    )
    _search_projects(
        conn,
        state,
        catalog,
        source="bluesky_public",
        fetch=lambda project: fetch_bluesky_public_mentions(
            project.display_name, since_time=since, resolver=resolver, client=client
        ),
    )
    state.cursor_time = now
    state.cursor_key = "public_api_fallback"


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Bluesky matcher and HN Algolia ingestion.")
    parser.add_argument("--seed", default="seed/projects.yaml")
    parser.add_argument("--lookback-hours", type=int, default=72)
    parser.add_argument(
        "--hn-backfill-days",
        type=int,
        default=0,
        help="Replay this many days of Hacker News instead of continuing from the cursor",
    )
    args = parser.parse_args()

    catalog = load_seed_catalog(Path(args.seed))
    resolver = EntityResolver(catalog)
    now = datetime.now(timezone.utc)

    with connect() as conn:
        apply_schema(conn)

    failures: list[Exception] = []

    # 1. Hacker News Algolia (always available, $0)
    with (
        collect_failure(failures),
        connect() as conn,
        JobRunner(conn, "hn_fetcher") as state,
        httpx.Client(timeout=20.0) as client,
    ):
        run_hn_search(
            conn,
            state,
            catalog=catalog,
            resolver=resolver,
            client=client,
            now=now,
            lookback_hours=args.lookback_hours,
            backfill_days=args.hn_backfill_days,
        )

    # 2. Bluesky CNPG read-only replica matcher (paged) OR public API search fallback
    with collect_failure(failures):
        replica_dsn = os.environ.get("BLUESKY_REPLICA_DSN")
        if replica_dsn:
            with connect() as conn, JobRunner(conn, "bluesky_matcher") as state:
                wm = get_watermark(conn, "bluesky_matcher")
                cursor = (
                    wm["cursor_time"]
                    if wm and wm.get("cursor_time")
                    else now - timedelta(minutes=30)
                )
                total_inserted = 0
                completed_window = True
                with connect(replica_dsn) as replica_conn:
                    for batch_idx in range(REPLICA_MAX_BATCHES):
                        post_rows = fetch_bluesky_replica_window(
                            replica_conn,
                            since_rev_time=cursor,
                            until_rev_time=now,
                            lookback_minutes=5 if batch_idx == 0 else 0,
                            limit=REPLICA_BATCH_LIMIT,
                        )
                        matched = []
                        for pr in post_rows:
                            matched.extend(match_bluesky_post_row(pr, resolver))
                        total_inserted += insert_social_mentions(conn, matched)

                        if len(post_rows) < REPLICA_BATCH_LIMIT:
                            cursor = now
                            completed_window = True
                            break
                        cursor = post_rows[-1]["rev_time"]
                        completed_window = False
                        if cursor >= now:
                            completed_window = True
                            break

                state.rows_processed = total_inserted
                state.cursor_time = now if completed_window else cursor
                state.cursor_key = "cnpg_replica"
        else:
            with connect() as conn, JobRunner(conn, "bluesky_matcher") as state:
                with httpx.Client(timeout=20.0) as client:
                    run_bluesky_public_search(
                        conn,
                        state,
                        catalog=catalog,
                        resolver=resolver,
                        client=client,
                        now=now,
                        lookback_hours=args.lookback_hours,
                    )

    if failures:
        raise SystemExit("; ".join(str(exc) for exc in failures))


if __name__ == "__main__":
    main()

