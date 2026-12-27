# ADR-001: StackPulse Scope, Serverless-First Infrastructure, and Signal Model

- **Status:** Accepted, partly changed by [ADR-002](002-github-api-replaces-gh-archive.md) (GitHub signals)
- **Date:** 2026-12-26
- **Deciders:** Jimin Song

## Context

[OSSInsight](https://ossinsight.io/) shut down its live service and public API on December 4, 2026, leaving a gap for open-source trend and comparison analytics. Existing repositories already cover complementary engineering foundations:

- `gh-archive-lakehouse`: Daily AWS S3 + Apache Iceberg + dbt batch analytics (including `int_repo_daily_stats`).
- `bluesky-stream-platform`: 24/7 Jetstream → Kafka 4.x → PostgreSQL 19 (CloudNativePG) streaming ingestion on k3s (`t4g.medium` Spot, 4 GB RAM, \$25/mo cap).
- `DIP`: Non-invasive read-only observability, explicit abstention on incomplete evidence, and FastAPI + React SPA patterns.

Sharing the existing `t4g.medium` (4 GB RAM) node for StackPulse API and jobs risked memory pressure (OOM) or forcing a 2× EC2 upgrade. Running a separate dedicated AWS cluster would double fixed compute cost.

## Decision

1. **Dedicated Serverless-First Ecosystem (Option A, ~\$0–\$5/mo incremental):**
   - **Frontend:** React SPA on **Cloudflare Pages** (\$0).
   - **API:** Read-only **FastAPI** service on a lightweight managed tier (**Fly.io / Railway / Workers**, \$0–\$5/mo) with edge caching and rate limiting.
   - **Database:** Dedicated free-tier managed PostgreSQL (**Neon / Supabase**, 500 MB free tier, \$0) — complete blast-radius isolation from `bluesky-stream-platform`.
   - **Ingestion & audit jobs:** Scheduled **GitHub Actions** workflows (\$0 on public repo).
2. **Narrow Initial Scope (Seed 36):** Track 36 curated **data & AI infrastructure** open-source projects defined in `seed/projects.yaml`.
3. **v0.1 Signal Sources (Core 8 — API cost \$0):**
   - Engineering activity: `gh-archive-lakehouse` (`int_repo_daily_stats` exported daily via separate Athena CTAS/UNLOAD to a StackPulse-owned S3 prefix, <\$0.50/mo) + **GitHub REST API** audit sampling.
   - Live discourse: **Bluesky** (`bluesky-stream-platform` `post_events` read-only replica via `rev_time` cursor, or public search fallback) + **Hacker News Algolia API**.
   - Actual adoption: **PyPI** · **npm** · **Crates.io** · **Docker Hub** (`pull_count`).
   - Trust & security: **Google `deps.dev`** (CVEs / dependencies) + **OpenSSF Scorecard** (weekly snapshot).
   - *Deferred to v0.2:* Stack Overflow (Stack Exchange API), Hugging Face Hub API, lightweight sentiment scoring.
4. **Hype × Adoption + Trust Model:**
   - Primary landing view: 36-project **Hype** (social mention growth) × **Adoption** (package/Docker pull + contributor growth) quadrant, with one-click comparisons (`duckdb vs clickhouse`, `apache-iceberg vs delta-lake`).
   - **Trust** badges (OpenSSF Scorecard, CVE count, GH Archive completeness status) are displayed **separately** rather than collapsed into an opaque single 0–100 score.
5. **Deterministic Matching & Honest Data Quality:**
   - Match via `github_url`, `package_url`, `hashtag`, and disambiguated `keyword` (`requires_ctx=true` for ambiguous terms) with explicit `match_confidence` and topic tags (`release`, `incident`, `benchmark`).
   - When GH Archive disagrees with GitHub REST API deltas, preserve raw values and surface `ok` / `warn` / `degraded` badges — **never silently backfill or overwrite**.
6. **Retention Policy:**
   - Daily aggregated metrics (`github_daily_metrics`, `package_daily_metrics`, `trust_snapshots`, `data_quality_checks`): **retained permanently**.
   - Raw `social_mentions`: **90-day rolling TTL** to stay well inside the 500 MB free-tier database limit.

## Consequences

### Positive
- Zero OOM/resource risk on `bluesky-stream-platform`'s `t4g.medium` Spot instance.
- Clear portfolio separation: `bluesky-stream-platform` showcases k3s/SRE, `gh-archive-lakehouse` showcases lakehouse/benchmarking, and `stackpulse` showcases a standalone, low-cost, user-facing data product.
- Incremental monthly cost stays near **\$0–\$5/mo** (API calls are free at 36-project scale).

### Negative / Trade-offs
- Cold-start latency is possible on free/tiny API tiers (mitigated via Cloudflare edge caching on read-only endpoints).
- External connector count (8 sources) requires strict idempotency and standardized `ingestion_watermarks` tracking.
