-- StackPulse v0.1 Serving, Entity Resolution, Trust, Data Quality & SLO Schema
-- Target: Dedicated PostgreSQL 16+ free tier (Neon / Supabase, 500 MB)

CREATE SCHEMA IF NOT EXISTS stackpulse;

-- 1. Canonical project entity
CREATE TABLE IF NOT EXISTS stackpulse.projects (
    project_id      text        PRIMARY KEY,           -- stable slug, e.g. 'duckdb', 'apache-iceberg'
    display_name    text        NOT NULL,
    category        text        NOT NULL,              -- 'olap', 'lakehouse', 'streaming', 'orchestration', 'db', 'ai-infra', 'observability'
    description     text,
    homepage_url    text,
    is_active       boolean     NOT NULL DEFAULT true,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);

-- 2. External source mappings (1 project : N repos / packages / container images)
CREATE TABLE IF NOT EXISTS stackpulse.project_sources (
    source_id       bigserial   PRIMARY KEY,
    project_id      text        NOT NULL REFERENCES stackpulse.projects(project_id) ON DELETE CASCADE,
    source_type     text        NOT NULL CHECK (source_type IN ('github', 'pypi', 'npm', 'crates', 'dockerhub')),
    external_id     text        NOT NULL,              -- GitHub numeric repo_id (preferred), package name, or Docker Hub namespace/repo
    display_key     text        NOT NULL,              -- e.g. 'duckdb/duckdb' or '@duckdb/duckdb-wasm'
    is_primary      boolean     NOT NULL DEFAULT false,
    UNIQUE (source_type, external_id)
);

-- 3. Entity resolution aliases & disambiguation rules
CREATE TABLE IF NOT EXISTS stackpulse.project_aliases (
    alias_id        bigserial   PRIMARY KEY,
    project_id      text        NOT NULL REFERENCES stackpulse.projects(project_id) ON DELETE CASCADE,
    alias           text        NOT NULL,
    match_kind      text        NOT NULL CHECK (match_kind IN ('url_prefix', 'hashtag', 'keyword')),
    requires_ctx    boolean     NOT NULL DEFAULT false, -- true for ambiguous words like 'iceberg', 'arrow', 'trino'
    confidence      numeric(3,2) NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
    UNIQUE (project_id, match_kind, alias)
);

-- 4. Daily GitHub activity synced from gh-archive-lakehouse (int_repo_daily_stats) — Permanent
CREATE TABLE IF NOT EXISTS stackpulse.github_daily_metrics (
    project_id          text    NOT NULL REFERENCES stackpulse.projects(project_id) ON DELETE CASCADE,
    repo_id             bigint  NOT NULL,
    date_day            date    NOT NULL,
    repo_name           text    NOT NULL,
    star_count          integer NOT NULL DEFAULT 0,
    fork_count          integer NOT NULL DEFAULT 0,
    code_event_count    integer NOT NULL DEFAULT 0,
    issue_count         integer NOT NULL DEFAULT 0,
    release_count       integer NOT NULL DEFAULT 0,
    unique_contributors integer,                       -- distinct actors excluding stars; null if the source cannot separate them
    total_events        integer NOT NULL DEFAULT 0,
    synced_at           timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id, repo_id, date_day)
);

ALTER TABLE stackpulse.github_daily_metrics
    ALTER COLUMN unique_contributors DROP NOT NULL,
    ALTER COLUMN unique_contributors DROP DEFAULT;

CREATE INDEX IF NOT EXISTS idx_gh_daily_date ON stackpulse.github_daily_metrics (date_day DESC);

-- 4b. Daily GitHub REST API metrics (stars, commits, contributors), read by the API since ADR-002 — Permanent
CREATE TABLE IF NOT EXISTS stackpulse.github_api_daily_metrics (
    project_id          text        NOT NULL REFERENCES stackpulse.projects(project_id) ON DELETE CASCADE,
    date_day            date        NOT NULL,
    star_count          integer     NOT NULL,
    commit_count        integer     NOT NULL,          -- default branch
    unique_contributors integer     NOT NULL,          -- people who committed or opened an issue or PR; no bots
    synced_at           timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id, date_day)
);

-- 5. Daily package & container adoption metrics (PyPI / npm / Crates.io / Docker Hub) — Permanent
CREATE TABLE IF NOT EXISTS stackpulse.package_daily_metrics (
    project_id          text        NOT NULL REFERENCES stackpulse.projects(project_id) ON DELETE CASCADE,
    registry            text        NOT NULL CHECK (registry IN ('pypi', 'npm', 'crates', 'dockerhub')),
    package_name        text        NOT NULL,
    date_day            date        NOT NULL,
    downloads_daily     bigint,                        -- null if source only reports cumulative snapshot before prior day exists
    downloads_total     bigint,                        -- cumulative count when available (Crates.io, Docker Hub)
    synced_at           timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id, registry, package_name, date_day)
);

-- 6. Social mentions matched from Bluesky & Hacker News — 90-day rolling TTL
CREATE TABLE IF NOT EXISTS stackpulse.social_mentions (
    project_id          text        NOT NULL REFERENCES stackpulse.projects(project_id) ON DELETE CASCADE,
    source              text        NOT NULL CHECK (source IN ('bluesky', 'hackernews')),
    source_event_id     text        NOT NULL,          -- Bluesky: uri || '#' || rev ; HN: objectID
    event_time          timestamptz NOT NULL,          -- Bluesky: rev_time (TID) ; HN: created_at
    author_handle       text,
    url                 text,
    excerpt             text,
    match_method        text        NOT NULL CHECK (match_method IN ('github_url', 'package_url', 'hashtag', 'keyword')),
    match_confidence    numeric(3,2) NOT NULL CHECK (match_confidence >= 0 AND match_confidence <= 1),
    topic_tags          text[]      NOT NULL DEFAULT '{}', -- e.g. {'release', 'incident', 'benchmark'}
    sentiment_score     numeric(3,2),                  -- reserved for v0.2
    inserted_at         timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id, source, source_event_id)
);

CREATE INDEX IF NOT EXISTS idx_social_mentions_time ON stackpulse.social_mentions (project_id, event_time DESC);
DROP INDEX IF EXISTS stackpulse.idx_social_mentions_conf; -- covered only >= 0.80; the API now counts >= 0.70

-- 7. Trust & security snapshots (OpenSSF Scorecard + deps.dev advisories) — Permanent
CREATE TABLE IF NOT EXISTS stackpulse.trust_snapshots (
    project_id          text        NOT NULL REFERENCES stackpulse.projects(project_id) ON DELETE CASCADE,
    source              text        NOT NULL CHECK (source IN ('openssf_scorecard', 'deps_dev')),
    snapshot_date       date        NOT NULL,
    score               numeric(4,2),                  -- e.g. OpenSSF Scorecard 0.00..10.00
    open_advisories     integer,                       -- count of known CVE/advisory entries when available
    details             jsonb       NOT NULL DEFAULT '{}'::jsonb,
    synced_at           timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id, source, snapshot_date)
);

-- 8. Data quality audit log (GH Archive vs GitHub REST API deltas) — Permanent
CREATE TABLE IF NOT EXISTS stackpulse.data_quality_checks (
    check_id            bigserial   PRIMARY KEY,
    project_id          text        NOT NULL REFERENCES stackpulse.projects(project_id) ON DELETE CASCADE,
    source              text        NOT NULL CHECK (source IN ('gh_archive', 'github_api', 'bluesky', 'hackernews', 'pypi', 'npm', 'crates', 'dockerhub')),
    window_date         date        NOT NULL,
    metric_name         text        NOT NULL,          -- e.g. 'daily_star_delta', 'upstream_lag_seconds'
    observed_value      numeric,
    reference_value     numeric,                       -- e.g. GitHub API stargazers_count delta
    completeness_ratio  numeric(6,4),                  -- observed / reference when reference > 0
    status              text        NOT NULL CHECK (status IN ('ok', 'warn', 'degraded', 'inconclusive')),
    notes               text,
    checked_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (project_id, source, window_date, metric_name)
);

-- Databases created before ADR-002 do not allow 'github_api' yet
ALTER TABLE stackpulse.data_quality_checks
    DROP CONSTRAINT IF EXISTS data_quality_checks_source_check,
    ADD CONSTRAINT data_quality_checks_source_check
        CHECK (source IN ('gh_archive', 'github_api', 'bluesky', 'hackernews', 'pypi', 'npm', 'crates', 'dockerhub'));

-- 9. Pipeline watermarks & /status SLO telemetry
CREATE TABLE IF NOT EXISTS stackpulse.ingestion_watermarks (
    job_name            text        PRIMARY KEY,       -- e.g. 'bluesky_matcher', 'gh_archive_sync', 'hn_fetcher', 'trust_sync'
    cursor_time         timestamptz,
    cursor_key          text,
    last_run_started_at timestamptz,
    last_run_ended_at   timestamptz,
    last_status         text        CHECK (last_status IN ('running', 'ok', 'failed')),
    rows_processed      bigint      NOT NULL DEFAULT 0,
    last_error          text,
    updated_at          timestamptz NOT NULL DEFAULT now()
);
