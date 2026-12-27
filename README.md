# StackPulse

**Open-source data & AI infrastructure health radar** — separating real engineering momentum from social hype.

> Status: **Phase 0 (Architecture & Scaffold)** · Target MVP: 4 weeks · Budget cap: **\$25–\$30/month**

## Why StackPulse?

After [OSSInsight](https://ossinsight.io/) shut down its live service and public API on December 4, 2026, teams lost a go-to way to inspect open-source momentum. Raw GitHub stars alone also fail to answer the two questions engineers actually ask before adopting a stack:

1. *Are developers talking about it for good reasons — or reporting outages and regressions?*
2. *Is real adoption growing — or is it just a viral launch week?*

StackPulse joins **three independent signal layers** onto a single canonical `project_id` entity:

| Layer | Source | Signal | Cadence |
|---|---|---|---|
| **Engineering Activity** | [`gh-archive-lakehouse`](https://github.com/jiminRolandSong/gh-archive-lakehouse) (`int_repo_daily_stats`) + GitHub API audit sampling | Stars, forks, code events, issues, releases, unique contributors + completeness badges | Daily (batch) |
| **Live Discourse** | [`bluesky-stream-platform`](https://github.com/jiminRolandSong/bluesky-stream-platform) (`post_events` read-only replica) + Hacker News API | Release buzz, incident mentions, thread volume, sentiment | Near real-time (15 min) |
| **Actual Adoption** | PyPI / npm / Crates.io download APIs | Package installs to verify hype vs. production usage | Daily (batch) |

## Non-Negotiable Engineering Principles

- **Do not modify upstream repos:** Both `gh-archive-lakehouse` and `bluesky-stream-platform` stay untouched and serve as read-only upstream data producers.
- **Data quality is a first-class feature:** Community reports in 2025–2026 documented missing events and undercounted stars in GH Archive. StackPulse continuously cross-checks tracked repos against the GitHub API and exposes completeness status in the UI.
- **Transparent operations (`/status`):** Every public comparison page links to a live `/status` view showing ingestion lag, watermark freshness, idempotency checks, and monthly SLO error budget.
- **Cost discipline:** Designed to run within a strict **\$25–\$30/month** envelope by reusing existing S3/Iceberg batch storage and CloudNativePG/k3s streaming infrastructure.

## Repository Layout

```text
stackpulse/
├── README.md
├── docs/
│   ├── architecture.md                                # Hybrid streaming + batch integration design
│   ├── roadmap.md                                     # 4-week MVP plan and acceptance gates
│   └── adr/
│       └── 001-stackpulse-scope-and-architecture.md   # Initial architecture decision record
├── db/
│   └── schema.sql                                     # PostgreSQL entity, rollups, quality & SLO schema
└── seed/
    └── projects.yaml                                  # Initial 36 data & AI infra seed projects
```

## Related Projects

- [`jiminRolandSong/gh-archive-lakehouse`](https://github.com/jiminRolandSong/gh-archive-lakehouse) — AWS S3, Apache Iceberg, Athena, dbt batch lakehouse & engine benchmark suite.
- [`jiminRolandSong/bluesky-stream-platform`](https://github.com/jiminRolandSong/bluesky-stream-platform) — Jetstream → Kafka 4.x KRaft → PostgreSQL 19 (CloudNativePG) on k3s with SLOs and fault injection.
- [`jiminRolandSong/DIP`](https://github.com/jiminRolandSong/DIP) — Non-invasive database observability platform (read-only collector & honest-abstention design reference).
