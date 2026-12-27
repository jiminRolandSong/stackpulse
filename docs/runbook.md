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
   - Create a separate **read-only role** (`GRANT USAGE ON SCHEMA stackpulse; GRANT SELECT ON ALL TABLES IN SCHEMA stackpulse`) for FastAPI.
2. **GitHub Actions Secrets & Variables:**
   - Secret `STACKPULSE_DATABASE_URL`: read-write DSN for ingestion jobs.
   - Secret `BLUESKY_REPLICA_DSN` (optional): read-only DSN to `bluesky-stream-platform` replica.
   - Repository variable `STACKPULSE_INGEST_ENABLED=true`: activates scheduled cron runs (`ingest-social`, `ingest-daily`, `ingest-weekly`).
3. **API Host (Railway or Fly.io):**
   - Build from `Dockerfile.api`, pass the read-only `STACKPULSE_DATABASE_URL` and `STACKPULSE_CORS_ORIGINS`.
4. **Frontend (Cloudflare Pages):**
   - Root directory: `web`, Build command: `npm run build`, Output directory: `dist`.
   - Set build env `VITE_API_BASE_URL` to your FastAPI URL.

## 3. Incident & Recovery Playbooks

### Stale Social Watermark (> 2 hours)
1. Check `GET /api/v1/status` for `bluesky_matcher` / `hn_fetcher` `last_error`.
2. Re-run `Ingest Social` via GitHub Actions `workflow_dispatch`. All inserts use `ON CONFLICT DO NOTHING` and are safe to replay.

### GH Archive Undercount (`warn` or `degraded` DQ Badge)
- **Never manually overwrite `github_daily_metrics`.**
- Verify upstream `gh-archive-lakehouse` hourly file sizes (`ingestion/check_hour_sizes.py`).
- Leave the DQ badge visible until upstream data is confirmed complete and re-exported.

### Approaching 500 MB Free-Tier DB Limit
- Run `prune_expired_social_mentions(conn, retention_days=90)` (or tighten to 60 days) and `VACUUM (ANALYZE) stackpulse.social_mentions`.
