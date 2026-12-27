# StackPulse Architecture (v0.1 — Serverless-First)

## 1. Design Goal

Deliver a **completely isolated**, low-cost (**~\$0–\$5/month incremental**) open-source stack radar that consumes existing pipelines read-only without risking OOM or blast radius on `bluesky-stream-platform` or modifying `gh-archive-lakehouse`.

```mermaid
flowchart LR
    subgraph Sources ["Upstream & Public Sources (Read-Only)"]
        GH["gh-archive-lakehouse\nS3 Iceberg: int_repo_daily_stats"]
        BS["bluesky-stream-platform\nCNPG Replica: post_events (rev_time)"]
        HN["HN Algolia API ($0)"]
        PKG["PyPI / npm / Crates.io ($0)"]
        DH["Docker Hub API ($0)"]
        TRUST["GitHub REST + deps.dev\n+ OpenSSF Scorecard ($0)"]
    end

    subgraph Jobs ["GitHub Actions Scheduled Jobs ($0)"]
        EXP["Athena CTAS/UNLOAD\n(daily S3 export)"]
        MAT["Stream Matcher (15m)\nDeterministic + topic tags"]
        SYNC["Package & Trust Sync\n(daily / weekly)"]
        DQ["Data Quality Auditor\n(no silent backfill)"]
    end

    subgraph DB ["Dedicated PG Free Tier (Neon / Supabase · $0)"]
        SP[("Schema: stackpulse\n(500 MB limit)\nDaily: permanent\nMentions: 90d TTL")]
    end

    subgraph Serving ["Serving & Edge"]
        API["FastAPI Read-Only\n(Fly.io / Railway / Workers)\n$0–$5/mo"]
        WEB["React SPA\nCloudflare Pages ($0)\nEdge Cache + Rate Limit"]
    end

    GH --> EXP --> SP
    BS --> MAT --> SP
    HN --> MAT
    PKG --> SYNC --> SP
    DH --> SYNC
    TRUST --> SYNC
    TRUST --> DQ --> SP
    SP --> API --> WEB
```

## 2. Hosting & Cost Breakdown (Option A — Dedicated)

| Component | Service | Estimated Monthly Cost |
|---|---|---|
| **Frontend (`React SPA`)** | Cloudflare Pages (global edge CDN) | **\$0** |
| **API (`FastAPI`, read-only)** | Fly.io / Railway / Cloudflare Workers minimal tier | **\$0–\$5** |
| **Serving DB (`PostgreSQL`)** | Neon or Supabase free tier (500 MB) | **\$0** |
| **Scheduled Ingestion Jobs** | GitHub Actions workflows (public repo), started by Supabase `pg_cron` | **\$0** |
| **Athena Daily Export** | Separate StackPulse S3 prefix (`date_day` bounded + scan cutoff) | **<\$0.50** |
| **External Public APIs** | GitHub REST, HN Algolia, PyPI, npm, Crates.io, Docker Hub, `deps.dev`, OpenSSF Scorecard | **\$0** |
| **Total Incremental Spend** | | **~\$0.50–\$5.50 / mo** |

## 3. Exact Upstream Contracts

### A. `gh-archive-lakehouse` (Daily Batch)
- Consume **`int_repo_daily_stats`** — **not** `mart_trending_repos` (which filters to `trending_rank <= 100`).
- StackPulse runs its own partitioned Athena CTAS/UNLOAD query into a dedicated S3 prefix with `BytesScannedCutoffPerQuery` configured.
- Primary join key: stable numeric `repo_id`.

### B. `bluesky-stream-platform` (15m Read-Only Polling)
- Read `post_events` from the **read replica** bounded by `rev_time` (never `created_at`, which is client-supplied and untrusted).
- Maintain cursor exclusively inside StackPulse's `stackpulse.ingestion_watermarks` table.
- Idempotent insert via `ON CONFLICT (project_id, source, source_event_id) DO NOTHING`.

### C. v0.1 External Connectors (All Free Public APIs)
- **Hacker News (Algolia API):** Discourse & release threads.
- **Package registries:** PyPI (`pypistats.org`), npm downloads API, Crates.io (daily delta computed from cumulative count).
- **Docker Hub API:** `pull_count` delta for infrastructure tools (`clickhouse`, `redpanda`, `cnpg`, `prometheus`, `openobserve`, etc.).
- **Trust & Security:** GitHub REST API (daily stars, commits, contributors, and the GH Archive audit), Google `deps.dev` (CVE/advisories), OpenSSF Scorecard (weekly snapshot).
- *v0.2 backlog:* Stack Overflow (Stack Exchange API), Hugging Face Hub API, lightweight sentiment scoring.

## 4. Product & Signal Model

- **Hype Axis:** Growth rate of social mentions with match confidence `>= 0.70` (Bluesky + Hacker News), which includes context-gated ambiguous keywords.
- **Adoption Axis:** Growth rate of package/Docker pulls + GitHub contributors: people who committed or opened an issue or pull request that day, without bots ([ADR-002](adr/002-github-api-replaces-gh-archive.md)).
- **Insufficient data:** A score needs data in both the current and the previous window (60 days for `30d`). Mentions count per source, once that source has been collected since the previous window began. Downloads count per package and contributors per project, once at least 70% of days in each window have data.
- **Trust Badges (separate, never averaged into Hype/Adoption):**
  - Data Quality (`ok` / `warn` / `degraded` / `inconclusive`)
  - OpenSSF Scorecard score (0–10)
  - Open CVE / advisory count (`deps.dev`)

## 5. Retention & Guardrails

- **Permanent:** `github_daily_metrics`, `github_api_daily_metrics`, `package_daily_metrics`, `trust_snapshots`, `data_quality_checks`.
- **90-day rolling TTL:** `social_mentions` (keeps DB usage comfortably under the 500 MB free tier).
- **Live `/status` endpoint:** Reports watermark age, last job status, rows processed, and active DQ warnings for every tracked source.
