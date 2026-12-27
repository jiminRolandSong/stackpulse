# StackPulse Operations Runbook

## 1. Local Development Quickstart

```bash
# 1. Start local PostgreSQL 18
docker compose up -d --wait

# 2. Apply schema and load 36 seed projects
export STACKPULSE_DATABASE_URL="postgresql://stackpulse:stackpulse_dev_password@127.0.0.1:5439/stackpulse"
.venv/bin/python -m stackpulse.jobs.seed_sync

# 3. Start read-only FastAPI server
.venv/bin/uvicorn stackpulse.api.main:app --reload --port 8000

# 4. Start React SPA (in another terminal)
VITE_API_BASE_URL=http://127.0.0.1:8000 npm --prefix web run dev
```

## 2. Production Deployment Checklist (Option A — Serverless-First)

1. **Dedicated PostgreSQL (Neon or Supabase free tier, 500 MB):**
   - Create database and run `python -m stackpulse.jobs.seed_sync --resolve-github-ids`.
   - Apply `db/readonly_role.sql` and set a strong login password out-of-band for `stackpulse_reader` (used exclusively by FastAPI).
2. **GitHub Actions Secrets & Variables:**
   - Secret `STACKPULSE_DATABASE_URL`: read-write DSN for ingestion jobs.
   - Secret `BLUESKY_REPLICA_DSN` (optional): read-only DSN to `bluesky-stream-platform` replica (paginated by `rev_time`). When unset, `ingest-social` falls back automatically to the public Bluesky search API using server-side `indexedAt`.
   - Athena GH Archive export (optional until AWS IAM credentials are attached):
     - Secrets: `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` (read-only Glue/Athena + `gh-archive` workgroup).
     - Vars: `AWS_DEFAULT_REGION=us-east-1`, `STACKPULSE_ATHENA_DATABASE=gh_archive_silver`, `STACKPULSE_ATHENA_WORKGROUP=gh-archive` (`enforce_workgroup_configuration = true` with `BytesScannedCutoffPerQuery`), `STACKPULSE_ATHENA_SOURCE_TABLE=gh_archive_silver.silver_events`.
     - Optional var `STACKPULSE_ATHENA_S3_PREFIX=s3://<bucket>/prefix`: if set, runs Athena `UNLOAD` to that prefix instead of direct `GetQueryResults`. Pre-aggregated tables count star-only accounts as contributors, so that signal is stored as null and Adoption uses downloads only.
   - Repository variable `STACKPULSE_INGEST_ENABLED=true`: activates scheduled cron runs (`ingest-social`, `ingest-daily`, `ingest-weekly`).
3. **API Host (Railway or Fly.io):**
   - Build from `Dockerfile.api`.
   - Set read-only `STACKPULSE_DATABASE_URL` (`stackpulse_reader`), `STACKPULSE_CORS_ORIGINS`, and optional `STACKPULSE_RATE_LIMIT_RPM` (default `120`; `0` disables).
4. **Frontend (Cloudflare Pages):**
   - Root directory: `web`, Build command: `npm run build`, Output directory: `dist`.
   - Set build env `VITE_API_BASE_URL` to your FastAPI URL.

## 3. Incident & Recovery Playbooks

### Stale Social Watermark (> 2 hours)
1. Check `GET /api/v1/status` for `bluesky_matcher` / `hn_fetcher` `last_error` and `cursor_key` (`cnpg_replica` vs `public_api_fallback`).
2. Re-run `Ingest Social` via GitHub Actions `workflow_dispatch`. All inserts use `ON CONFLICT DO NOTHING` and are safe to replay.
3. `bluesky_matcher` is `failed` with `HTTP 403` or `HTTP 429`: the public search blocked or rate-limited the runner. The cursor stays put and the next run searches the same window again. If it keeps failing, set `BLUESKY_REPLICA_DSN`. Each search returns at most 100 posts per project, so a long outage can still lose the oldest posts of busy projects.

### GH Archive Undercount (`warn` or `degraded` DQ Badge)
- **Never manually overwrite `github_daily_metrics`.**
- Verify upstream `gh-archive-lakehouse` hourly file sizes (`ingestion/check_hour_sizes.py`).
- Leave the DQ badge visible until upstream data is confirmed complete and re-exported.
- Internal baseline snapshots use `metric_name = 'github_api_stars_total'` and are excluded from `/api/v1/projects`, `/timeseries`, and `/status` aggregations.

### Approaching 500 MB Free-Tier DB Limit
- Run `prune_expired_social_mentions(conn, retention_days=90)` (or tighten to 60 days) and `VACUUM (ANALYZE) stackpulse.social_mentions`.
