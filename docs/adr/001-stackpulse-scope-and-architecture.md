# ADR-001: StackPulse Scope, Upstream Coupling, and Serving Strategy

- **Status:** Proposed
- **Date:** 2026-12-26
- **Deciders:** Jimin Song

## Context

[OSSInsight](https://ossinsight.io/) shut down its live service and public API on December 4, 2026, leaving a gap for open-source trend and comparison analytics. At the same time, two existing repositories already operate complementary halves of a hybrid data platform:

- `gh-archive-lakehouse`: Daily AWS S3 + Apache Iceberg + dbt batch analytics (including `int_repo_daily_stats`).
- `bluesky-stream-platform`: 24/7 Jetstream → Kafka 4.x → PostgreSQL 19 (CloudNativePG) streaming ingestion on k3s (`post_events`, partitioned by `rev_time`).

Additionally, community reports documented missing events and undercounted stars in GH Archive during 2025–2026, meaning blindly mirroring GH Archive counts would reduce user trust.

## Decision

1. **Narrow initial scope (Seed 36):** Start with 36 curated **data & AI infrastructure** open-source projects defined in `seed/projects.yaml`, rather than indexing all of GitHub. This matches domain expertise, keeps entity matching accurate, and fits inside a strict **\$25–\$30/month** total budget.
2. **Read-only decoupled integration:** StackPulse MUST NOT modify `gh-archive-lakehouse` or `bluesky-stream-platform` schemas, producers, or Kafka offsets.
   - Batch reads consume `int_repo_daily_stats` (not `mart_trending_repos`, which truncates to top 100).
   - Stream matching reads `post_events` from the PostgreSQL replica bounded by `rev_time`, maintaining its own cursor inside the `stackpulse` schema (`ingestion_watermarks`).
3. **Explicit match confidence:** Every social mention stores `match_method` (`github_url`, `package_url`, `hashtag`, `keyword`) and `match_confidence` (0.0–1.0). Default public charts require high-confidence matches (`>= 0.8`), preventing noisy words from polluting sentiment charts.
4. **First-class data quality checks:** Run daily cross-checks between GH Archive daily aggregates and GitHub REST API snapshots for seed repos. Persist completeness ratios and surface warnings (`ok`, `warn`, `degraded`) in the UI instead of silently showing undercounted numbers.
5. **Public `/status` page as a core feature:** Expose watermark lag, job outcomes, and 7-day/30-day SLO status directly alongside product comparison pages.

## Consequences

### Positive
- Zero blast radius on existing running pipelines.
- Demonstrates production-grade DE/PE patterns: hybrid streaming+batch joining, entity resolution with confidence scores, upstream anomaly detection, idempotent watermarking, and FinOps discipline.
- Fast path to an SEO-friendly comparison product (`duckdb vs clickhouse`, `iceberg vs delta`, etc.) without massive compute bills.

### Negative / Trade-offs
- Cannot answer arbitrary queries for untracked GitHub repositories in v0.1 (addressed later via self-serve submission / request queue).
- Reading `post_events` by `rev_time` with JSONB text/facet extraction requires disciplined batch windows and indexes/filtering so replica load stays negligible.
- Package download APIs have distinct semantics (e.g., Crates.io cumulative vs PyPI/npm daily), requiring explicit unit documentation per metric.

## Open Questions (To Confirm Before Coding Week 1)

1. Where should the `stackpulse` PostgreSQL schema live for v0.1: isolated schema on the existing CNPG instance vs. separate free-tier managed Postgres?
2. Should the frontend be Next.js / Astro (static-first SEO pages on Cloudflare Pages) or FastAPI + lightweight HTML/React?
3. What exact keyword disambiguation rules are required for ambiguous names (`iceberg`, `arrow`, `ray`, `dbt`)?
