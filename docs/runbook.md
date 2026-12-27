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
     - Optional var `STACKPULSE_ATHENA_S3_PREFIX=s3://<bucket>/prefix`: if set, runs Athena `UNLOAD` to that prefix instead of direct `GetQueryResults`. Pre-aggregated tables count star-only accounts as contributors, so that signal is stored as null.
   - Repository variable `STACKPULSE_INGEST_ENABLED=true`: activates scheduled cron runs (`ingest-social`, `ingest-daily`, `ingest-weekly`).
   - Ingest scheduler (Supabase only): GitHub's `schedule` trigger has not fired for this repository, so `db/scheduler.sql` uses `pg_cron` to start the three ingest workflows through `workflow_dispatch`. It needs a Vault secret `stackpulse_github_token` (fine-grained token, this repository only, Actions read and write).
3. **API Host (Railway or Fly.io):**
   - Build from `Dockerfile.api`.
   - Set read-only `STACKPULSE_DATABASE_URL` (`stackpulse_reader`), `STACKPULSE_CORS_ORIGINS`, and optional `STACKPULSE_RATE_LIMIT_RPM` (default `120`; `0` disables).
4. **Frontend (Cloudflare Pages):**
   - Root directory: `web`, Build command: `npm run build`, Output directory: `dist`.
   - Set build env `VITE_API_BASE_URL` to your FastAPI URL.

## 3. Incident & Recovery Playbooks

### Failed Job
A job is `failed` if any request to its source failed; `last_error` lists the reasons. Rows that were fetched are kept and the remaining jobs still run, but the workflow ends red. Social cursors stay put, and each daily run refetches 7 days of PyPI and npm data, so the next run normally catches up.

### Stale Social Watermark (> 2 hours)
1. Check `GET /api/v1/status` for `bluesky_matcher` / `hn_fetcher` `last_error` and `cursor_key` (`cnpg_replica` vs `public_api_fallback`).
2. Re-run `Ingest Social` via GitHub Actions `workflow_dispatch`. All inserts use `ON CONFLICT DO NOTHING` and are safe to replay.
3. `bluesky_matcher` is `failed` with `HTTP 403` or `HTTP 429`: the public search blocked or rate-limited the runner. The cursor stays put and the next run searches the same window again. If it keeps failing, set `BLUESKY_REPLICA_DSN`. Each search returns at most 100 posts per project, so a long outage can still lose the oldest posts of busy projects.

### Ingest Workflows Stopped Starting
1. `SELECT status, return_message, start_time FROM cron.job_run_details ORDER BY start_time DESC LIMIT 10;` shows whether `pg_cron` ran and whether the Vault secret is missing.
2. `SELECT status_code, content, created FROM net._http_response ORDER BY created DESC LIMIT 10;` shows GitHub's answer (kept for about 6 hours). A 2xx means the workflow was started; `401` means the token expired or was revoked.
3. Put a new token in the Vault secret `stackpulse_github_token`. No other change is needed.

### Filling In Past Data
- **Downloads:** Run `Ingest Daily` with `package_days` (up to 180). PyPI and npm values are stored under the day they happened. Crates.io and Docker Hub only expose the current total, so their history cannot be filled in.
- **Hacker News:** Run `Ingest Social` with `hn_backfill_days` (up to 90, the retention limit).
- **GitHub stars, commits, contributors:** Run `Ingest Daily` with `github_days` (60 for the 30-day view, 180 for the 90-day view). If it fails with a rate limit, run it again with the same value after an hour and it continues.
- **GH Archive:** Run `Ingest Daily` once per missing day with `date`. A past date never stores today's Crates.io, Docker Hub, or GitHub star totals.

### GitHub Data Badge Is `warn` or `degraded`
Days are missing from `github_api_daily_metrics`. Check `github_api_sync` in `/api/v1/status`, then run `Ingest Daily` with `github_days` set to 30.

### GH Archive Undercount (`gh_archive` rows in `data_quality_checks`)
- Expected since October 2026, and not shown on the site (ADR-002).
- **Never manually overwrite `github_daily_metrics`.**
- Verify upstream `gh-archive-lakehouse` hourly file sizes (`ingestion/check_hour_sizes.py`).
- All `gh_archive` rows, including the internal `github_api_stars_total` snapshots, are excluded from `/api/v1/projects`, `/timeseries`, and `/status`.

### Approaching 500 MB Free-Tier DB Limit
- Run `prune_expired_social_mentions(conn, retention_days=90)` (or tighten to 60 days) and `VACUUM (ANALYZE) stackpulse.social_mentions`.
