"""Idempotent loader syncing seed/projects.yaml into PostgreSQL."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

import httpx
import psycopg

from stackpulse.db import apply_schema, connect
from stackpulse.entity_resolver import CONFIDENCE_BY_METHOD
from stackpulse.seed_loader import SeedCatalog, load_seed_catalog


def fetch_github_repo_id(slug: str, client: httpx.Client) -> str | None:
    """Resolve stable numeric GitHub repo_id via REST API."""
    resp = client.get(f"https://api.github.com/repos/{slug}")
    if resp.status_code == 200:
        data = resp.json()
        if "id" in data:
            return str(data["id"])
    return None


def sync_catalog_to_db(
    conn: psycopg.Connection,
    catalog: SeedCatalog,
    *,
    resolve_github_ids: bool = False,
    http_client: httpx.Client | None = None,
) -> int:
    """Upsert projects, project_sources, and project_aliases idempotently."""
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "stackpulse/0.1"}
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"

    own_client = http_client is None and resolve_github_ids
    client = http_client or (
        httpx.Client(headers=headers, timeout=15.0, follow_redirects=True) if resolve_github_ids else None
    )

    synced = 0
    try:
        with conn.cursor() as cur:
            for project in catalog.projects:
                cur.execute(
                    """
                    INSERT INTO stackpulse.projects (project_id, display_name, category, is_active, updated_at)
                    VALUES (%s, %s, %s, true, now())
                    ON CONFLICT (project_id) DO UPDATE SET
                        display_name = EXCLUDED.display_name,
                        category = EXCLUDED.category,
                        is_active = true,
                        updated_at = now()
                    """,
                    (project.project_id, project.display_name, project.category),
                )

                # Primary GitHub source: preserve resolved numeric repo_id and avoid duplicate slug rows
                resolved_id: str | None = None
                if resolve_github_ids and client is not None:
                    resolved_id = fetch_github_repo_id(project.github, client)

                if resolved_id is not None:
                    cur.execute(
                        """
                        INSERT INTO stackpulse.project_sources (
                            project_id, source_type, external_id, display_key, is_primary
                        ) VALUES (%s, 'github', %s, %s, true)
                        ON CONFLICT (source_type, external_id) DO UPDATE SET
                            project_id = EXCLUDED.project_id,
                            display_key = EXCLUDED.display_key,
                            is_primary = true
                        """,
                        (project.project_id, resolved_id, project.github),
                    )
                    cur.execute(
                        """
                        DELETE FROM stackpulse.project_sources
                        WHERE project_id = %s
                          AND source_type = 'github'
                          AND external_id !~ '^[0-9]+$'
                        """,
                        (project.project_id,),
                    )
                else:
                    cur.execute(
                        """
                        SELECT source_id
                        FROM stackpulse.project_sources
                        WHERE project_id = %s
                          AND source_type = 'github'
                          AND external_id ~ '^[0-9]+$'
                        LIMIT 1
                        """,
                        (project.project_id,),
                    )
                    existing_numeric = cur.fetchone()
                    if existing_numeric is not None:
                        source_id = existing_numeric["source_id"] if isinstance(existing_numeric, dict) else existing_numeric[0]
                        cur.execute(
                            """
                            UPDATE stackpulse.project_sources
                            SET display_key = %s, is_primary = true
                            WHERE source_id = %s
                            """,
                            (project.github, source_id),
                        )
                    else:
                        cur.execute(
                            """
                            INSERT INTO stackpulse.project_sources (
                                project_id, source_type, external_id, display_key, is_primary
                            ) VALUES (%s, 'github', %s, %s, true)
                            ON CONFLICT (source_type, external_id) DO UPDATE SET
                                project_id = EXCLUDED.project_id,
                                display_key = EXCLUDED.display_key,
                                is_primary = true
                            """,
                            (project.project_id, project.github.lower(), project.github),
                        )

                # Package & container registry sources
                registry_map = [
                    ("pypi", project.pypi),
                    ("npm", project.npm),
                    ("crates", project.crates),
                    ("dockerhub", project.dockerhub),
                ]
                for source_type, items in registry_map:
                    for item in items:
                        cur.execute(
                            """
                            INSERT INTO stackpulse.project_sources (
                                project_id, source_type, external_id, display_key, is_primary
                            ) VALUES (%s, %s, %s, %s, false)
                            ON CONFLICT (source_type, external_id) DO UPDATE SET
                                project_id = EXCLUDED.project_id,
                                display_key = EXCLUDED.display_key
                            """,
                            (project.project_id, source_type, item.lower(), item),
                        )

                # Aliases: URL prefixes, hashtags, keywords
                for prefix in project.github_url_prefixes:
                    cur.execute(
                        """
                        INSERT INTO stackpulse.project_aliases (
                            project_id, alias, match_kind, requires_ctx, confidence
                        ) VALUES (%s, %s, 'url_prefix', false, %s)
                        ON CONFLICT (project_id, match_kind, alias) DO UPDATE SET
                            confidence = EXCLUDED.confidence
                        """,
                        (project.project_id, prefix, CONFIDENCE_BY_METHOD["github_url"]),
                    )

                for prefix in project.package_url_prefixes:
                    cur.execute(
                        """
                        INSERT INTO stackpulse.project_aliases (
                            project_id, alias, match_kind, requires_ctx, confidence
                        ) VALUES (%s, %s, 'url_prefix', false, %s)
                        ON CONFLICT (project_id, match_kind, alias) DO UPDATE SET
                            confidence = EXCLUDED.confidence
                        """,
                        (project.project_id, prefix, CONFIDENCE_BY_METHOD["package_url"]),
                    )

                for tag in project.hashtags:
                    cur.execute(
                        """
                        INSERT INTO stackpulse.project_aliases (
                            project_id, alias, match_kind, requires_ctx, confidence
                        ) VALUES (%s, %s, 'hashtag', false, %s)
                        ON CONFLICT (project_id, match_kind, alias) DO UPDATE SET
                            confidence = EXCLUDED.confidence
                        """,
                        (project.project_id, tag, CONFIDENCE_BY_METHOD["hashtag"]),
                    )

                for kw in project.keywords:
                    conf = CONFIDENCE_BY_METHOD["keyword_ctx" if kw.requires_ctx else "keyword"]
                    cur.execute(
                        """
                        INSERT INTO stackpulse.project_aliases (
                            project_id, alias, match_kind, requires_ctx, confidence
                        ) VALUES (%s, %s, 'keyword', %s, %s)
                        ON CONFLICT (project_id, match_kind, alias) DO UPDATE SET
                            requires_ctx = EXCLUDED.requires_ctx,
                            confidence = EXCLUDED.confidence
                        """,
                        (project.project_id, kw.term, kw.requires_ctx, conf),
                    )

                synced += 1
        conn.commit()
    finally:
        if own_client and client is not None:
            client.close()

    return synced


def main() -> None:
    parser = argparse.ArgumentParser(description="Apply schema and sync seed/projects.yaml into PostgreSQL.")
    parser.add_argument("--seed", default="seed/projects.yaml", help="Path to seed YAML")
    parser.add_argument("--resolve-github-ids", action="store_true", help="Resolve numeric GitHub repo_ids via API")
    args = parser.parse_args()

    catalog = load_seed_catalog(Path(args.seed))
    with connect() as conn:
        apply_schema(conn)
        count = sync_catalog_to_db(conn, catalog, resolve_github_ids=args.resolve_github_ids)
    print(f"Synced {count} projects into stackpulse schema.")


if __name__ == "__main__":
    main()
