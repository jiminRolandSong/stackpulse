"""Weekly trust snapshot job: OpenSSF Scorecard + Google deps.dev advisories."""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

import httpx

from stackpulse.connectors.trust import (
    TrustSnapshotRow,
    fetch_deps_dev_advisories,
    fetch_openssf_scorecard,
    upsert_trust_snapshots,
)
from stackpulse.db import apply_schema, connect
from stackpulse.jobs.base import JobRunner, log_event
from stackpulse.seed_loader import load_seed_catalog


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync weekly OpenSSF Scorecard and deps.dev trust snapshots.")
    parser.add_argument("--seed", default="seed/projects.yaml")
    parser.add_argument("--date", default=date.today().isoformat())
    args = parser.parse_args()

    snapshot_date = date.fromisoformat(args.date)
    catalog = load_seed_catalog(Path(args.seed))

    with connect() as conn:
        apply_schema(conn)
        with JobRunner(conn, "trust_sync") as state:
            rows: list[TrustSnapshotRow] = []
            with httpx.Client(timeout=20.0) as client:
                for p in catalog.projects:
                    try:
                        sc = fetch_openssf_scorecard(p.project_id, p.github, snapshot_date, client)
                        if sc is not None:
                            rows.append(sc)
                    except httpx.HTTPError as exc:
                        log_event("connector_fetch_error", source="openssf_scorecard", project_id=p.project_id, error=str(exc))

                    try:
                        # Check primary package on deps.dev (PyPI -> npm -> Cargo priority)
                        dep_row: TrustSnapshotRow | None = None
                        if p.pypi:
                            dep_row = fetch_deps_dev_advisories(
                                p.project_id, system="PYPI", package_name=p.pypi[0], snapshot_date=snapshot_date, client=client
                            )
                        elif p.npm:
                            dep_row = fetch_deps_dev_advisories(
                                p.project_id, system="NPM", package_name=p.npm[0], snapshot_date=snapshot_date, client=client
                            )
                        elif p.crates:
                            dep_row = fetch_deps_dev_advisories(
                                p.project_id, system="CARGO", package_name=p.crates[0], snapshot_date=snapshot_date, client=client
                            )
                        if dep_row is not None:
                            rows.append(dep_row)
                    except httpx.HTTPError as exc:
                        log_event("connector_fetch_error", source="deps_dev", project_id=p.project_id, error=str(exc))

            written = upsert_trust_snapshots(conn, rows)
            state.rows_processed = written
            state.cursor_key = snapshot_date.isoformat()


if __name__ == "__main__":
    main()
