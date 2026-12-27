"""Scheduled social ingestion job: Bluesky CNPG replica matcher (if configured) + Hacker News Algolia."""

from __future__ import annotations

import argparse
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from stackpulse.connectors.social import (
    fetch_bluesky_replica_window,
    fetch_hn_mentions,
    insert_social_mentions,
    match_bluesky_post_row,
)
from stackpulse.db import apply_schema, connect, get_watermark
from stackpulse.entity_resolver import EntityResolver
from stackpulse.jobs.base import JobRunner, log_event
from stackpulse.seed_loader import load_seed_catalog


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Bluesky replica matcher and HN Algolia ingestion.")
    parser.add_argument("--seed", default="seed/projects.yaml")
    parser.add_argument("--lookback-hours", type=int, default=2)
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
                rows = fetch_hn_mentions(
                    project.display_name,
                    since_epoch=since_epoch,
                    resolver=resolver,
                    client=client,
                )
                inserted += insert_social_mentions(conn, rows)
        state.rows_processed = inserted
        state.cursor_time = now

    # 2. Bluesky CNPG read-only replica matcher (when BLUESKY_REPLICA_DSN is configured)
    replica_dsn = os.environ.get("BLUESKY_REPLICA_DSN")
    if replica_dsn:
        with connect() as conn, JobRunner(conn, "bluesky_matcher") as state:
            wm = get_watermark(conn, "bluesky_matcher")
            since = (
                wm["cursor_time"]
                if wm and wm.get("cursor_time")
                else now - timedelta(minutes=30)
            )
            with connect(replica_dsn) as replica_conn:
                post_rows = fetch_bluesky_replica_window(
                    replica_conn, since_rev_time=since, until_rev_time=now
                )
            matched = []
            for pr in post_rows:
                matched.extend(match_bluesky_post_row(pr, resolver))
            inserted = insert_social_mentions(conn, matched)
            state.rows_processed = inserted
            state.cursor_time = now
    else:
        log_event("bluesky_matcher_skipped", reason="BLUESKY_REPLICA_DSN not configured")


if __name__ == "__main__":
    main()
