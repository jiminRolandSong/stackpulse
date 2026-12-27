# StackPulse Architecture (v0.1 Draft)

## 1. Design Goal

Combine two independently operating pipelines into a single product serving layer **without coupling failures or modifying upstream repositories**.

```mermaid
flowchart LR
    subgraph Upstream_Batch ["gh-archive-lakehouse (read-only)"]
        GH["S3 + Apache Iceberg\nint_repo_daily_stats"]
    end

    subgraph Upstream_Stream ["bluesky-stream-platform (read-only replica)"]
        BS["PostgreSQL 19 CNPG\npost_events (PARTITION BY rev_time)"]
    end

    subgraph External_APIs ["Lightweight Connectors"]
        HN["Hacker News API\n(Algolia / Firebase)"]
        PKG["PyPI / npm / Crates.io\nDownload APIs"]
        GHA["GitHub REST API\n(Completeness Audit Sample)"]
    end

    subgraph StackPulse ["StackPulse (This Repo)"]
        ER["Entity Resolver\n(seed/projects.yaml + aliases)"]
        ING_B["Batch Sync\n(daily watermark)"]
        ING_S["Stream Matcher\n(15m rev_time cursor)"]
        DQ["Data Quality Auditor\n(GH Archive vs GitHub API)"]
        DB["Serving Store\n(PostgreSQL schema: stackpulse)"]
        API["FastAPI Read Layer\n+ /status SLO endpoint"]
        WEB["Static/Edge Web UI\n(Compare Pages + /status)"]
    end

    GH --> ING_B
    BS --> ING_S
    HN --> ING_S
    PKG --> ING_B
    GHA --> DQ

    ER --> ING_B
    ER --> ING_S
    ING_B --> DB
    ING_S --> DB
    DQ --> DB
    DB --> API --> WEB
```

## 2. Exact Upstream Integration Contracts

### A. From `gh-archive-lakehouse` (Batch)
- **Source table:** `int_repo_daily_stats` — **NOT** `mart_trending_repos`.
  - *Why:* `mart_trending_repos` filters to `where trending_rank <= 100`, which drops smaller or newly rising seed projects.
- **Columns consumed:**
  - `repo_id` (stable numeric GitHub ID — primary join key across renames/transfers)
  - `repo_name` (`max_by(repo_name, created_at)` — display alias)
  - `date_day` (UTC partition date)
  - `star_count`, `fork_count`, `code_event_count`, `issue_count`, `release_count`, `unique_contributors`, `total_events`
- **Access pattern:** Daily read-only Iceberg/Parquet snapshot filtered to tracked `repo_id`s in `project_sources`. Idempotent upsert into `github_daily_metrics`.

### B. From `bluesky-stream-platform` (Near Real-Time)
- **Source table:** `post_events` on the **read replica** (never write to upstream tables or offsets).
- **Important schema properties (verified from `002_events.sql`):**
  - Partitioned by `RANGE (rev_time)` with PK `(uri, rev, rev_time)`.
  - `created_at` is client-supplied and untrusted; **always advance cursor on `(rev_time, uri, rev)`**.
  - `record` (`jsonb`) contains post text, `facets` (embedded URLs), and optional `embed`.
- **Matcher behavior:**
  - Runs every 15 minutes with a small lookback window (e.g., 5 minutes) to tolerate delayed arrivals.
  - Inserts into `social_mentions` with `ON CONFLICT (source, source_event_id) DO NOTHING` (idempotent).
  - Never executes unbounded full-table scans on `post_events`; always bounds `rev_time >= :last_watermark AND rev_time < :upper_bound`.

### C. External Connectors (Standalone in StackPulse)
- **Hacker News:** Algolia HN Search API (`search_by_date`) for tracked repo URLs and exact project names. Hourly/15m cursor.
- **Package registries:**
  - PyPI stats (daily downloads)
  - npm downloads API (`api.npmjs.org/downloads/point/last-day/...`)
  - Crates.io downloads API (cumulative delta computed daily)
- **GitHub API Audit Sampler:** Once per day, compare `stargazers_count` delta and latest release tag for tracked seed repos against `github_daily_metrics`. Record completeness ratio & flag anomalies in `data_quality_checks`.

## 3. Why Entity Resolution Comes First

A single project can appear under multiple names:
- GitHub repo rename/transfer (`repo_id` stays constant even when `owner/name` changes)
- Multiple packages (`duckdb` on PyPI, `@duckdb/duckdb-wasm` on npm, `duckdb` on Crates.io)
- Social aliases (exact GitHub URL = high confidence `1.0`, package URL = `0.95`, ambiguous keyword like `"arrow"` or `"iceberg"` = requires context token or lower confidence `0.6`)

Every mention stores `match_method` and `match_confidence` so noisy keyword matches can be filtered or audited without re-ingesting raw upstream data.

## 4. Cost Envelope (Target: ≤ $30/month incremental)

| Component | Approach | Incremental Cost |
|---|---|---|
| Raw Bluesky & GH Archive storage | Reused from existing repos | **$0** |
| StackPulse serving DB | Dedicated `stackpulse` schema on existing PostgreSQL 19 (CNPG) or free-tier managed PG | **$0–$5/mo** |
| Ingestion jobs (sync, matcher, audit) | CronJobs on existing k3s node / GitHub Actions scheduled workflows | **$0–$2/mo** |
| Web frontend & edge cache | Cloudflare Pages / Workers static + cached JSON endpoints | **$0** |
| Reserve / observability | Grafana Cloud free tier + safety buffer | **$0–$5/mo** |

*Estimated incremental spend: **\$0–\$12/mo**, keeping total combined infrastructure well under the \$25–\$30/mo target.*
