"""Social connectors: Bluesky (CNPG replica + public fallback), Hacker News Algolia, and 90-day TTL."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

import httpx
import psycopg

from stackpulse.entity_resolver import EntityResolver

HN_ALGOLIA_SEARCH_URL = "https://hn.algolia.com/api/v1/search_by_date"
# public.api.bsky.app blocks searchPosts; api.bsky.app serves it without authentication.
BSKY_PUBLIC_SEARCH_URL = "https://api.bsky.app/xrpc/app.bsky.feed.searchPosts"


@dataclass(frozen=True)
class SocialMentionRow:
    project_id: str
    source: str  # 'bluesky' | 'hackernews'
    source_event_id: str
    event_time: datetime
    author_handle: str | None
    url: str | None
    excerpt: str | None
    match_method: str
    match_confidence: float
    topic_tags: tuple[str, ...] = ()


def extract_urls_from_bsky_record(record: dict[str, Any] | None) -> list[str]:
    """Extract embedded link URIs from Bluesky post facets and external embeds."""
    if not isinstance(record, dict):
        return []
    urls: list[str] = []
    for facet in record.get("facets") or []:
        for feat in facet.get("features") or []:
            uri = feat.get("uri")
            if isinstance(uri, str) and uri:
                urls.append(uri)
    embed = record.get("embed")
    if isinstance(embed, dict):
        ext = embed.get("external")
        if isinstance(ext, dict) and isinstance(ext.get("uri"), str):
            urls.append(ext["uri"])
    return urls


def match_bluesky_post_row(
    row: dict[str, Any],
    resolver: EntityResolver,
) -> list[SocialMentionRow]:
    """Match a single row from bluesky-stream-platform's post_events table."""
    if row.get("operation") == "delete":
        return []
    record = row.get("record") or {}
    text = str(record.get("text") or "")
    urls = extract_urls_from_bsky_record(record)
    hashtags = row.get("hashtags") or []

    matches = resolver.resolve(text=text, urls=urls, hashtags=hashtags)
    if not matches:
        return []

    uri = str(row["uri"])
    rev = str(row["rev"])
    event_id = f"{uri}#{rev}"
    event_time: datetime = row["rev_time"]
    author = str(row.get("did") or "")
    excerpt = text[:280] if text else None
    post_url = urls[0] if urls else None

    return [
        SocialMentionRow(
            project_id=m.project_id,
            source="bluesky",
            source_event_id=event_id,
            event_time=event_time,
            author_handle=author or None,
            url=post_url,
            excerpt=excerpt,
            match_method=m.match_method,
            match_confidence=m.match_confidence,
            topic_tags=m.topic_tags,
        )
        for m in matches
    ]


def fetch_bluesky_replica_window(
    replica_conn: psycopg.Connection,
    *,
    since_rev_time: datetime,
    until_rev_time: datetime,
    lookback_minutes: int = 5,
    limit: int = 50_000,
) -> list[dict[str, Any]]:
    """Read a strictly rev_time-bounded window from bluesky-stream-platform's post_events replica."""
    lower_bound = since_rev_time - timedelta(minutes=lookback_minutes)
    with replica_conn.cursor() as cur:
        cur.execute(
            """
            SELECT uri, rev, rev_time, did, operation, record, hashtags
            FROM post_events
            WHERE rev_time >= %s
              AND rev_time < %s
              AND operation IN ('create', 'update')
            ORDER BY rev_time ASC
            LIMIT %s
            """,
            (lower_bound, until_rev_time, limit),
        )
        return list(cur.fetchall())


def extract_hashtags_from_bsky_record(record: dict[str, Any] | None) -> list[str]:
    """Extract hashtag values from Bluesky richtext facets."""
    if not isinstance(record, dict):
        return []
    tags: list[str] = []
    for facet in record.get("facets") or []:
        for feat in facet.get("features") or []:
            if feat.get("$type") == "app.bsky.richtext.facet#tag":
                tag = feat.get("tag")
                if isinstance(tag, str) and tag.strip():
                    tags.append(tag.strip().lstrip("#"))
    return tags


def fetch_bluesky_public_mentions(
    query: str,
    *,
    since_time: datetime,
    resolver: EntityResolver,
    client: httpx.Client,
    limit: int = 100,
) -> list[SocialMentionRow]:
    """Fallback public Bluesky search using server-side indexedAt timestamp.

    Raises httpx.HTTPStatusError on any non-2xx response so callers never mistake a blocked or
    rate-limited search for an empty one.
    """
    since_utc = since_time.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    resp = client.get(
        BSKY_PUBLIC_SEARCH_URL,
        params={"q": query, "since": since_utc, "sort": "latest", "limit": limit},
    )
    resp.raise_for_status()
    posts = resp.json().get("posts") or []

    rows: list[SocialMentionRow] = []
    for post in posts:
        if not isinstance(post, dict):
            continue
        uri = str(post.get("uri") or "")
        cid = str(post.get("cid") or "")
        if not uri:
            continue
        record = post.get("record") or {}
        text = str(record.get("text") or "")
        urls = extract_urls_from_bsky_record(record)
        hashtags = extract_hashtags_from_bsky_record(record)

        matches = resolver.resolve(text=text, urls=urls, hashtags=hashtags)
        if not matches:
            continue

        raw_ts = post.get("indexedAt") or record.get("createdAt")
        if not isinstance(raw_ts, str) or not raw_ts:
            continue
        try:
            event_time = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
            if event_time.tzinfo is None:
                event_time = event_time.replace(tzinfo=timezone.utc)
        except ValueError:
            continue

        author_obj = post.get("author") or {}
        author_handle = str(author_obj.get("handle") or author_obj.get("did") or "") or None
        event_id = f"{uri}#{cid or 'public'}"
        post_url = urls[0] if urls else None
        excerpt = text[:280] if text else None

        for m in matches:
            rows.append(
                SocialMentionRow(
                    project_id=m.project_id,
                    source="bluesky",
                    source_event_id=event_id,
                    event_time=event_time,
                    author_handle=author_handle,
                    url=post_url,
                    excerpt=excerpt,
                    match_method=m.match_method,
                    match_confidence=m.match_confidence,
                    topic_tags=m.topic_tags,
                )
            )
    return rows


def fetch_hn_mentions(
    query: str,
    *,
    since_epoch: int,
    until_epoch: int | None = None,
    resolver: EntityResolver,
    client: httpx.Client,
    hits_per_page: int = 1000,
) -> list[SocialMentionRow]:
    """Query Hacker News Algolia API and resolve hits into canonical SocialMentionRow entries."""
    numeric_filters = f"created_at_i>{since_epoch}"
    if until_epoch is not None:
        numeric_filters += f",created_at_i<={until_epoch}"
    resp = client.get(
        HN_ALGOLIA_SEARCH_URL,
        params={
            "query": query,
            "numericFilters": numeric_filters,
            "hitsPerPage": hits_per_page,
        },
    )
    resp.raise_for_status()
    hits = resp.json().get("hits") or []

    rows: list[SocialMentionRow] = []
    for hit in hits:
        object_id = str(hit.get("objectID") or "")
        if not object_id:
            continue
        title = str(hit.get("title") or hit.get("story_title") or "")
        comment = str(hit.get("comment_text") or "")
        text = f"{title} {comment}".strip()
        url = hit.get("url") or hit.get("story_url")
        urls = [url] if isinstance(url, str) and url else []

        matches = resolver.resolve(text=text, urls=urls)
        if not matches:
            continue

        ts = int(hit.get("created_at_i") or 0)
        event_time = datetime.fromtimestamp(ts, tz=timezone.utc)
        hn_link = f"https://news.ycombinator.com/item?id={object_id}"
        for m in matches:
            rows.append(
                SocialMentionRow(
                    project_id=m.project_id,
                    source="hackernews",
                    source_event_id=object_id,
                    event_time=event_time,
                    author_handle=hit.get("author"),
                    url=url or hn_link,
                    excerpt=(title or comment)[:280] or None,
                    match_method=m.match_method,
                    match_confidence=m.match_confidence,
                    topic_tags=m.topic_tags,
                )
            )
    return rows


def insert_social_mentions(
    conn: psycopg.Connection,
    rows: Iterable[SocialMentionRow],
) -> int:
    """Idempotently insert social mentions (ON CONFLICT DO NOTHING). Returns actually inserted count."""
    inserted = 0
    with conn.cursor() as cur:
        for r in rows:
            cur.execute(
                """
                INSERT INTO stackpulse.social_mentions (
                    project_id, source, source_event_id, event_time,
                    author_handle, url, excerpt, match_method,
                    match_confidence, topic_tags
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (project_id, source, source_event_id) DO NOTHING
                RETURNING 1
                """,
                (
                    r.project_id,
                    r.source,
                    r.source_event_id,
                    r.event_time,
                    r.author_handle,
                    r.url,
                    r.excerpt,
                    r.match_method,
                    r.match_confidence,
                    list(r.topic_tags),
                ),
            )
            if cur.fetchone() is not None:
                inserted += 1
    conn.commit()
    return inserted


def prune_expired_social_mentions(conn: psycopg.Connection, *, retention_days: int = 90) -> int:
    """Delete social_mentions older than retention_days (default 90 days per ADR-001)."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    with conn.cursor() as cur:
        cur.execute(
            "DELETE FROM stackpulse.social_mentions WHERE event_time < %s",
            (cutoff,),
        )
        deleted = cur.rowcount
    conn.commit()
    return deleted
