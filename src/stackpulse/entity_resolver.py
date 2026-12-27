"""Deterministic entity resolver and topic tagger for Bluesky & Hacker News mentions."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable
from urllib.parse import urlparse

from stackpulse.seed_loader import SeedCatalog, SeedProject

CONFIDENCE_BY_METHOD: dict[str, float] = {
    "github_url": 1.00,
    "package_url": 0.95,
    "hashtag": 0.85,
    "keyword": 0.80,
    "keyword_ctx": 0.70,
}

# Lowest confidence counted as a mention. Context-gated keywords already require a second
# technical term, so they count; projects such as Trino have no other keyword rule.
MIN_COUNTED_CONFIDENCE = CONFIDENCE_BY_METHOD["keyword_ctx"]

TOPIC_PATTERNS: dict[str, re.Pattern[str]] = {
    "release": re.compile(
        r"\b(release[sd]?|v?\d+\.\d+(?:\.\d+)?|changelog|announc(?:e|ing|ed)|ga\b|preview\b|beta\b|upgrade[sd]?)\b",
        re.IGNORECASE,
    ),
    "incident": re.compile(
        r"\b(outage|incident|crash(?:ed|ing)?|oom|regression|bug\b|broken|downtime|corrupt(?:ion|ed)?|cve-\d{4}-\d+)\b",
        re.IGNORECASE,
    ),
    "benchmark": re.compile(
        r"\b(benchmark(?:s|ed|ing)?|tpc-?h|tpc-?ds|throughput|latency|p95|p99|faster than|slower than|\d+(?:\.\d+)?x\s+(?:faster|slower|cheaper))\b",
        re.IGNORECASE,
    ),
}


@dataclass(frozen=True)
class MentionMatch:
    project_id: str
    match_method: str
    match_confidence: float
    matched_token: str
    topic_tags: tuple[str, ...] = ()


def normalize_url(raw_url: str) -> str:
    """Normalize a URL into lowercase host + path without trailing slash or query string."""
    cleaned = raw_url.strip()
    if not cleaned:
        return ""
    if "://" not in cleaned:
        cleaned = f"https://{cleaned}"
    parsed = urlparse(cleaned)
    host = parsed.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    path = parsed.path.rstrip("/").lower()
    return f"{host}{path}"


def _matches_url_prefix(normalized_url: str, prefix: str) -> bool:
    """Match exact repo/package URL or subpaths without colliding with longer names (e.g. duckdb vs duckdb-foo)."""
    if normalized_url == prefix:
        return True
    return normalized_url.startswith(f"{prefix}/")


def extract_topic_tags(text: str) -> tuple[str, ...]:
    """Extract deterministic topic tags from post text."""
    if not text:
        return ()
    tags = [name for name, pattern in TOPIC_PATTERNS.items() if pattern.search(text)]
    return tuple(sorted(tags))


class EntityResolver:
    """Resolve social posts to canonical StackPulse project_ids with explicit confidence scores."""

    def __init__(self, catalog: SeedCatalog) -> None:
        self._catalog = catalog
        self._projects = catalog.projects
        self._ctx_pattern = self._compile_term_union(catalog.context_terms)

        # Precompile regexes per project
        self._kw_patterns: dict[str, list[tuple[str, bool, re.Pattern[str]]]] = {}
        for project in self._projects:
            rules: list[tuple[str, bool, re.Pattern[str]]] = []
            for kw in project.keywords:
                pattern = re.compile(rf"(?<![a-z0-9_]){re.escape(kw.term)}(?![a-z0-9_])", re.IGNORECASE)
                rules.append((kw.term, kw.requires_ctx, pattern))
            self._kw_patterns[project.project_id] = rules

    @staticmethod
    def _compile_term_union(terms: Iterable[str]) -> re.Pattern[str] | None:
        cleaned = sorted({t.strip().lower() for t in terms if t.strip()}, key=len, reverse=True)
        if not cleaned:
            return None
        joined = "|".join(re.escape(t) for t in cleaned)
        return re.compile(rf"(?<![a-z0-9_])(?:{joined})(?![a-z0-9_])", re.IGNORECASE)

    def _has_context(self, text: str) -> bool:
        if self._ctx_pattern is None:
            return False
        return bool(self._ctx_pattern.search(text))

    def _resolve_project(
        self,
        project: SeedProject,
        normalized_urls: list[str],
        hashtag_set: set[str],
        text: str,
        has_ctx: bool,
        topic_tags: tuple[str, ...],
    ) -> MentionMatch | None:
        # 1. Exact GitHub URL (highest confidence)
        for url in normalized_urls:
            for prefix in project.github_url_prefixes:
                if _matches_url_prefix(url, prefix):
                    return MentionMatch(
                        project_id=project.project_id,
                        match_method="github_url",
                        match_confidence=CONFIDENCE_BY_METHOD["github_url"],
                        matched_token=prefix,
                        topic_tags=topic_tags,
                    )

        # 2. Exact Package / Docker Hub URL
        for url in normalized_urls:
            for prefix in project.package_url_prefixes:
                if _matches_url_prefix(url, prefix):
                    return MentionMatch(
                        project_id=project.project_id,
                        match_method="package_url",
                        match_confidence=CONFIDENCE_BY_METHOD["package_url"],
                        matched_token=prefix,
                        topic_tags=topic_tags,
                    )

        # 3. Hashtags
        for tag in project.hashtags:
            if tag in hashtag_set:
                return MentionMatch(
                    project_id=project.project_id,
                    match_method="hashtag",
                    match_confidence=CONFIDENCE_BY_METHOD["hashtag"],
                    matched_token=f"#{tag}",
                    topic_tags=topic_tags,
                )

        # 4. Keywords (unambiguous first, then context-gated)
        for term, requires_ctx, pattern in self._kw_patterns[project.project_id]:
            if pattern.search(text):
                if requires_ctx:
                    if not has_ctx:
                        continue
                    # Ensure a DIFFERENT context term exists (prevent self-validation)
                    stripped = pattern.sub(" ", text)
                    if not self._has_context(stripped):
                        continue
                conf_key = "keyword_ctx" if requires_ctx else "keyword"
                return MentionMatch(
                    project_id=project.project_id,
                    match_method="keyword",
                    match_confidence=CONFIDENCE_BY_METHOD[conf_key],
                    matched_token=term,
                    topic_tags=topic_tags,
                )

        return None

    def resolve(
        self,
        text: str,
        urls: Iterable[str] = (),
        hashtags: Iterable[str] = (),
    ) -> list[MentionMatch]:
        """Return deduplicated matches (at most one highest-confidence match per project)."""
        normalized_urls = [u for u in (normalize_url(x) for x in urls) if u]
        hashtag_set = {str(h).strip().lstrip("#").lower() for h in hashtags if str(h).strip()}
        has_ctx = self._has_context(text)
        topic_tags = extract_topic_tags(text)

        matches: list[MentionMatch] = []
        for project in self._projects:
            match = self._resolve_project(project, normalized_urls, hashtag_set, text, has_ctx, topic_tags)
            if match is not None:
                matches.append(match)
        return matches
