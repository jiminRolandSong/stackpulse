-- Idempotent read-only PostgreSQL role setup for StackPulse FastAPI serving layer.
-- Run as database owner on Neon / Supabase / PostgreSQL 16+ after applying db/schema.sql.
--
-- After creating the role, assign a login password out-of-band (never commit secrets):
--   ALTER ROLE stackpulse_reader WITH LOGIN PASSWORD '<STRONG_RANDOM_PASSWORD>';

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'stackpulse_reader') THEN
        CREATE ROLE stackpulse_reader NOLOGIN;
    END IF;
END
$$;

GRANT USAGE ON SCHEMA stackpulse TO stackpulse_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA stackpulse TO stackpulse_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA stackpulse GRANT SELECT ON TABLES TO stackpulse_reader;
