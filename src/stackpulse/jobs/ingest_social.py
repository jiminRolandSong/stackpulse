"""Scheduled social ingestion job: HN Algolia + Bluesky CNPG replica (paged) or public search fallback."""

from __future__ import annotations

import argparse
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from stackpulse.connectors.social import (
    fetch_bluesky_public_mentions,
    fetch_bluesky_replica_window,
    fetch_hn_mentions,
    insert_social_mentions,
    match_bluesky_post_row,
)
from stackpulse.db import apply_schema, connect, get_watermark
from stackpulse.entity_resolver import EntityResolver
from stackpulse.jobs.base import JobRunner, log_event
from stackpulse.seed_loader import load_seed_catalog

REPLICA_BATCH_LIMIT = 50_000
REPLICA_MAX_BATCHES = 10


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Bluesky matcher and HN Algolia ingestion.")
    parser.add_argument("--seed", default="seed/projects.yaml")
    parser.add_argument("--lookback-hours", type=int, default=72)
    args = parser.parse_args()

    catalog = load_seed_catalog(Path(args.seed))
    resolver = EntityResolver(catalog)
    now = datetime.now(timezone.utc)

    with connect() as conn:
        apply_schema(conn)

    # 1. Hacker News Algolia (always available, $0)
    with connect() as conn, JobRunner(conn, "hn_fetcher") as state:
        wm = get_watermark(conn, "hn_fetcher")
        since = (
            wm["cursor_time"] - timedelta(minutes=10)
            if wm and wm.get("cursor_time")
            else now - timedelta(hours=args.lookback_hours)
        )
        since_epoch = int(since.timestamp())
        inserted = 0
        with httpx.Client(timeout=20.0) as client:
            for project in catalog.projects:
                try:
                    rows = fetch_hn_mentions(
                        project.display_name,
                        since_epoch=since_epoch,
                        resolver=resolver,
                        client=client,
                    )
                    inserted += insert_social_mentions(conn, rows)
                except httpx.HTTPError as exc:
                    log_event(
                        "connector_fetch_error",
                        source="hackernews",
                        project_id=project.project_id,
                        error=str(exc),
                    )
        state.rows_processed = inserted
        state.cursor_time = now

    # 2. Bluesky CNPG read-only replica matcher (paged) OR public API search fallback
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
            wm = get_watermark(conn, "bluesky_matcher")
            since = (
                wm["cursor_time"] - timedelta(minutes=5)
                if wm and wm.get("cursor_time")
                else now - timedelta(hours=args.lookback_hours)
            )
            total_inserted = 0
            with httpx.Client(timeout=20.0) as client:
                for project in catalog.projects:
                    try:
                        rows = fetch_bluesky_public_mentions(
                            project.display_name,
                            since_time=since,
                            resolver=resolver,
                            client=client,
                        )
                        total_inserted += insert_social_mentions(conn, rows)
                    except httpx.HTTPError as exc:
                        log_event(
                            "connector_fetch_error",
                            source="bluesky_public",
                            project_id=project.project_id,
                            error=str(exc),
                        )
            state.rows_processed = total_inserted
            state.cursor_time = now
            state.cursor_key = "public_api_fallback"


if __name__ == "__main__":
    main()

