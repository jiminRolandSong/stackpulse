"""Trust & security connectors: OpenSSF Scorecard and Google deps.dev."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Iterable
from urllib.parse import quote

import httpx
import psycopg


@dataclass(frozen=True)
class TrustSnapshotRow:
    project_id: str
    source: str  # 'openssf_scorecard' | 'deps_dev'
    snapshot_date: date
    score: float | None = None
    open_advisories: int | None = None
    details: dict[str, Any] = field(default_factory=dict)


def fetch_openssf_scorecard(
    project_id: str,
    github_slug: str,
    snapshot_date: date,
    client: httpx.Client,
) -> TrustSnapshotRow | None:
    """Fetch weekly OpenSSF Scorecard summary for github.com/{owner}/{repo}."""
    resp = client.get(f"https://api.securityscorecards.dev/projects/github.com/{github_slug}")
    if resp.status_code != 200:
        return None
    data = resp.json()
    score = data.get("score")
    checks = {c["name"]: c.get("score") for c in (data.get("checks") or []) if "name" in c}
    return TrustSnapshotRow(
        project_id=project_id,
        source="openssf_scorecard",
        snapshot_date=snapshot_date,
        score=float(score) if score is not None else None,
        open_advisories=None,
        details={"scorecard_date": data.get("date"), "checks": checks},
    )


def fetch_deps_dev_advisories(
    project_id: str,
    *,
    system: str,  # 'PYPI' | 'NPM' | 'CARGO'
    package_name: str,
    snapshot_date: date,
    client: httpx.Client,
) -> TrustSnapshotRow | None:
    """Fetch latest version advisory count from Google deps.dev v3 API."""
    pkg_url = f"https://api.deps.dev/v3/systems/{system.upper()}/packages/{quote(package_name, safe='')}"
    resp = client.get(pkg_url)
    if resp.status_code != 200:
        return None
    versions = resp.json().get("versions") or []
    default_ver = next((v for v in versions if v.get("isDefault")), versions[-1] if versions else None)
    if not default_ver:
        return None

    version_str = default_ver["versionKey"]["version"]
    ver_url = f"{pkg_url}/versions/{quote(version_str, safe='')}"
    vresp = client.get(ver_url)
    if vresp.status_code != 200:
        return None
    vdata = vresp.json()
    advisories = vdata.get("advisoryKeys") or []
    return TrustSnapshotRow(
        project_id=project_id,
        source="deps_dev",
        snapshot_date=snapshot_date,
        score=None,
        open_advisories=len(advisories),
        details={
            "system": system.upper(),
            "package": package_name,
            "version": version_str,
            "advisory_ids": [a.get("id") for a in advisories if isinstance(a, dict)],
        },
    )


def upsert_trust_snapshots(
    conn: psycopg.Connection,
    rows: Iterable[TrustSnapshotRow],
) -> int:
    count = 0
    with conn.cursor() as cur:
        for r in rows:
            cur.execute(
                """
                INSERT INTO stackpulse.trust_snapshots (
                    project_id, source, snapshot_date, score,
                    open_advisories, details, synced_at
                ) VALUES (%s, %s, %s, %s, %s, %s::jsonb, now())
                ON CONFLICT (project_id, source, snapshot_date) DO UPDATE SET
                    score = EXCLUDED.score,
                    open_advisories = EXCLUDED.open_advisories,
                    details = EXCLUDED.details,
                    synced_at = now()
                """,
                (
                    r.project_id,
                    r.source,
                    r.snapshot_date,
                    r.score,
                    r.open_advisories,
                    json.dumps(r.details),
                ),
            )
            count += 1
    conn.commit()
    return count
