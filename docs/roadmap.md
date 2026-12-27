# StackPulse 4-Week MVP Roadmap (Option A — Serverless-First)

Each week delivers a verifiable vertical slice within the **~\$0–\$5/mo** incremental budget.

Checked items are implemented and covered by tests. Items that still need production setup or evidence stay open.

## Week 1 — Foundation & Entity Resolution *(Done)*
- [x] Finalize `ADR-001`, `docs/architecture.md`, and `db/schema.sql` (including `trust_snapshots` & Docker Hub).
- [x] Implement `seed_loader` to load/validate `seed/projects.yaml` (36 seed projects, sources, aliases).
- [x] Implement deterministic **Entity Resolver** (`github_url`, `package_url`, `hashtag`, disambiguated `keyword`, topic tags: `release` / `incident` / `benchmark`).
- [x] Verify `db/schema.sql` migration against PostgreSQL 18 (CI integration tests).
- **Pass gate:** All unit tests green covering precision, false positives, and idempotent normalization.

## Week 2 — Decoupled Ingestion & Data Quality Audit
- [x] **Athena export job (code):** Export 36 tracked `repo_id`s from `int_repo_daily_stats` to a StackPulse S3 prefix (`BytesScannedCutoffPerQuery` enforced) → `github_daily_metrics`.
- [ ] **Athena export in production:** Set `STACKPULSE_ATHENA_SOURCE_TABLE` and AWS credentials. Until then GH Archive sync is skipped and Adoption uses downloads only.
- [x] **Stream matcher:** Read bounded `rev_time` windows from `bluesky-stream-platform` replica → `social_mentions` + `ingestion_watermarks` (plus 90-day TTL cleanup job).
- [x] **External connectors:** HN Algolia, PyPI, npm, Crates.io, Docker Hub (`pull_count` delta), OpenSSF Scorecard, `deps.dev`.
- [x] **Data Quality Auditor:** Cross-check GH Archive star deltas against GitHub REST API → `data_quality_checks` (`ok` / `warn` / `degraded`, no silent backfill).
- **Pass gate:** Re-running any window twice produces zero duplicate rows and identical aggregates.

## Week 3 — FastAPI & React SPA
- [x] FastAPI read-only endpoints (cached, rate-limited):
  - `GET /api/v1/projects`
  - `GET /api/v1/projects/{project_id}/timeseries?range=30d`
  - `GET /api/v1/compare?a=duckdb&b=clickhouse&range=30d`
  - `GET /api/v1/status` (live watermark lag, DQ warnings, SLO summary)
- [x] React SPA (Cloudflare Pages):
  - Landing **Hype × Adoption quadrant** (all 36 seed projects) + **Trust badges**
  - One-click comparisons (`duckdb vs clickhouse`, `apache-iceberg vs delta-lake`)
  - Live `/status` pipeline health view
- **Pass gate:** Cached read latency < 1s; DQ warnings and `inconclusive` states render explicitly.

## Week 4 — Production Deploy & Launch
- [x] Provision the PostgreSQL database, Cloudflare Pages site, and API host.
- [ ] Enable GitHub Actions cron workflows + failure alerts (stale stream > 2h, stale batch > 36h, DQ < 85%).
- [ ] Launch post (Bluesky + Hacker News *Show HN*).
- **Pass gate:** 7 consecutive days green on `/status` with incremental cost ≤ \$5.50/mo.

## v0.2 Backlog (Post-MVP)
- Hype on the 90-day range: it needs 180 days of mentions, but the retention policy keeps 90.
- Stack Overflow (Stack Exchange API) & Hugging Face Hub API connectors.
- Lightweight local sentiment scoring (`sentiment_score`).
- Self-serve project request queue beyond the initial 36 seeds.
