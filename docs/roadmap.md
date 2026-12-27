# StackPulse 4-Week MVP Roadmap

Each week delivers a verifiable vertical slice with clear acceptance gates.

## Week 1 — Foundation & Entity Resolution
- [ ] Apply `db/schema.sql` to local PostgreSQL 18/19 (Docker Compose) and verify constraints/idempotency.
- [ ] Build `seed_loader` to sync `seed/projects.yaml` → `projects` + `project_sources` + `project_aliases`.
- [ ] Implement deterministic **Entity Resolver** (`github_url`, `package_url`, `hashtag`, disambiguated `keyword`) with unit tests covering false positives (e.g., *"iceberg lettuce"*, *"broken arrow"*).
- **Pass gate:** 100% pass on curated precision/recall test fixtures.

## Week 2 — Decoupled Ingestion & Data Quality Audit
- [ ] **Batch connector:** Sync `int_repo_daily_stats` (or local fixture Parquet mirroring exact schema) → `github_daily_metrics`.
- [ ] **Stream matcher:** Read bounded `rev_time` windows from `post_events` replica (with lookback) → `social_mentions` + `ingestion_watermarks`.
- [ ] **HN & Package connectors:** Hacker News Algolia API + PyPI / npm / Crates.io daily metrics.
- [ ] **Data Quality Auditor:** Cross-check GH Archive star deltas against GitHub API snapshots → `data_quality_checks`.
- **Pass gate:** Re-running any window twice produces zero duplicate rows and identical rollups.

## Week 3 — Serving API & Comparison Web UI
- [ ] FastAPI read-only endpoints:
  - `GET /api/v1/projects`
  - `GET /api/v1/projects/{project_id}/timeseries?range=30d`
  - `GET /api/v1/compare?a=duckdb&b=clickhouse&range=30d`
  - `GET /api/v1/status` (live watermark lag, DQ flags, SLO summary)
- [ ] Static-first SEO comparison pages (`duckdb vs clickhouse`, `apache-iceberg vs delta-lake`, `kafka vs redpanda`, etc.) with **Data Quality Badge** and **Hype vs. Adoption** chart.
- **Pass gate:** Public comparison page loads in < 1s from cached API/static bundle; `/status` reflects real watermark age.

## Week 4 — Production Deploy, `/status` SLOs & Launch
- [ ] Deploy scheduled jobs (k3s CronJobs or GitHub Actions) + Cloudflare Pages frontend within budget cap.
- [ ] Configure failure alerts (stale watermark > 2h for stream, > 36h for batch, DQ completeness < 85%).
- [ ] Write launch post (Bluesky + Hacker News *Show HN*): *"OSSInsight shut down — here's a \$25/mo hybrid data-stack radar that also catches GH Archive data gaps."*
- **Pass gate:** 7 consecutive days of automated runs with green `/status` SLOs and total incremental spend ≤ \$15/mo.
