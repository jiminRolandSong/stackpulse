# StackPulse

**Open-source data & AI infrastructure health radar** — separating real engineering adoption from social hype, with transparent data-quality audits and live pipeline SLOs.

> Status: **v0.1 deployed, collecting history** ([roadmap](docs/roadmap.md) lists what is still open) · Architecture: **Serverless-First (Option A, ~\$0.50–\$5.50/mo)** · Tracked Seeds: **36 projects**

## Why StackPulse?

After [OSSInsight](https://ossinsight.io/) shut down its live service and public API on December 4, 2026, teams lost an easy way to track open-source momentum. Raw GitHub stars alone also miss the two questions engineers actually ask before adopting an infrastructure tool:

1. *Are developers talking about releases and benchmarks — or reporting regressions and outages?*
2. *Is real adoption growing (package installs, Docker pulls, active contributors) — or is it just launch-week hype?*

StackPulse joins **eight decoupled signal sources** onto a single canonical `project_id` entity:

| Layer | Sources | Cadence | API Cost |
|---|---|---|---|
| **Engineering Activity** | `gh-archive-lakehouse` (`int_repo_daily_stats` via partition-bounded Athena UNLOAD) + GitHub REST API completeness audit | Daily | <\$0.50/mo |
| **Live Discourse** | `bluesky-stream-platform` (`post_events` read-only replica via `rev_time` cursor) + Hacker News Algolia API | Every 30 min | \$0 |
| **Actual Adoption** | PyPI · npm · Crates.io · Docker Hub (`pull_count` daily deltas) | Daily | \$0 |
| **Trust & Security** | OpenSSF Scorecard + Google `deps.dev` advisories *(displayed separately from Hype/Adoption)* | Weekly | \$0 |

## Non-Negotiable Engineering Principles

- **Zero upstream blast radius:** `gh-archive-lakehouse` and `bluesky-stream-platform` are never modified; StackPulse runs on a dedicated Serverless-First stack (Neon/Supabase free-tier PG + Cloudflare Pages + Fly.io/Railway FastAPI + GitHub Actions crons).
- **Honest data quality (no silent backfill):** Each project shows how many of the last 30 days have GitHub data (`ok` / `warn` / `degraded`). GH Archive lost most of its events in October 2026, so its rows are kept and audited but not scored ([ADR-002](docs/adr/002-github-api-replaces-gh-archive.md)).
- **No score without a baseline:** Growth is scored only when a source has data for both the current and the previous window. Until then the project shows as insufficient data, not as growth from zero.
- **Deterministic entity resolution:** URL boundary checks (`github_url` 1.00, `package_url` 0.95), hashtags (0.85), and context-gated ambiguous keywords (0.70, preventing self-validation on terms like `iceberg` or `redpanda`), plus topic tags (`release`, `incident`, `benchmark`).
- **Transparent `/status` SLO:** Every deployment exposes live watermark lag, rows processed, last error, and 7-day data-quality summary.

## Quickstart (Local End-to-End)

```bash
# 1. Start PostgreSQL 18
docker compose up -d --wait

# 2. Install Python package + dev/API dependencies
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"

# 3. Apply schema & sync 36 seed projects
export STACKPULSE_DATABASE_URL="postgresql://stackpulse:stackpulse_dev_password@127.0.0.1:5439/stackpulse"
.venv/bin/python -m stackpulse.jobs.seed_sync

# 4. Run full unit + PostgreSQL 18 integration test suite
.venv/bin/pytest -v

# 5. Start read-only FastAPI backend
.venv/bin/uvicorn stackpulse.api.main:app --reload --port 8000

# 6. Start React SPA (in a second terminal)
npm --prefix web install
VITE_API_BASE_URL=http://127.0.0.1:8000 npm --prefix web run dev
```

## Repository Layout

```text
stackpulse/
├── .github/workflows/       # CI (pytest + PG18 + Vite build) & scheduled ingestion crons
├── compose.yaml             # Local PostgreSQL 18 dev & integration test database
├── Dockerfile.api           # Non-root Python 3.12 container for read-only FastAPI
├── db/schema.sql            # Canonical entities, metrics, trust snapshots, DQ & watermarks
├── seed/projects.yaml       # 36 curated data & AI infrastructure projects
├── src/stackpulse/
│   ├── entity_resolver.py   # Deterministic matcher & topic tagger
│   ├── seed_loader.py       # YAML catalog validator
│   ├── db.py                # psycopg v3 helpers & watermark store
│   ├── connectors/          # gh_archive, github_api, social (Bluesky/HN), packages, trust
│   ├── jobs/                # seed_sync, dq_audit, ingest_daily, ingest_social, ingest_weekly
│   ├── metrics/scoring.py   # Hype x Adoption quadrant calculator with honest abstention
│   └── api/main.py          # FastAPI (/health, /projects, /timeseries, /compare, /status)
├── tests/                   # Unit tests + live PostgreSQL 18 integration suite
├── web/                     # Vite + React + TypeScript SPA (Quadrant, Compare, /status)
└── docs/
    ├── architecture.md
    ├── roadmap.md
    ├── runbook.md
    └── adr/                 # 001 scope and architecture, 002 GitHub API replaces GH Archive
```

## Related Projects

- [`jiminRolandSong/gh-archive-lakehouse`](https://github.com/jiminRolandSong/gh-archive-lakehouse)
- [`jiminRolandSong/bluesky-stream-platform`](https://github.com/jiminRolandSong/bluesky-stream-platform)
- [`jiminRolandSong/DIP`](https://github.com/jiminRolandSong/DIP)
