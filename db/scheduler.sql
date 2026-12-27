-- Production only (Supabase): starts the GitHub Actions ingest workflows on time.
-- GitHub's own `schedule` trigger never fired for this repository, while workflow_dispatch works.
-- Not part of schema.sql because pg_cron and pg_net are unavailable in local and CI Postgres.
--
-- Needs a Vault secret named stackpulse_github_token: a fine-grained GitHub token limited to this
-- repository with "Actions: Read and write". Until it exists, every job fails with a clear error in
-- cron.job_run_details. Safe to re-run: cron.schedule replaces a job that has the same name.

CREATE EXTENSION IF NOT EXISTS pg_cron;
CREATE EXTENSION IF NOT EXISTS pg_net;

CREATE SCHEMA IF NOT EXISTS stackpulse_ops;
REVOKE ALL ON SCHEMA stackpulse_ops FROM PUBLIC;

CREATE OR REPLACE FUNCTION stackpulse_ops.dispatch_workflow(workflow_file text)
RETURNS bigint
LANGUAGE plpgsql
SET search_path = ''
AS $$
DECLARE
    token text;
BEGIN
    SELECT decrypted_secret INTO token
    FROM vault.decrypted_secrets
    WHERE name = 'stackpulse_github_token';

    IF coalesce(token, '') = '' THEN
        RAISE EXCEPTION 'Vault secret stackpulse_github_token is not set';
    END IF;

    RETURN net.http_post(
        url := 'https://api.github.com/repos/jiminRolandSong/stackpulse/actions/workflows/'
               || workflow_file || '/dispatches',
        body := '{"ref": "main"}'::jsonb,
        headers := jsonb_build_object(
            'Authorization', 'Bearer ' || trim(token),
            'Accept', 'application/vnd.github+json',
            'Content-Type', 'application/json',
            'User-Agent', 'stackpulse-scheduler'
        ),
        timeout_milliseconds := 10000
    );
END;
$$;

REVOKE ALL ON FUNCTION stackpulse_ops.dispatch_workflow(text) FROM PUBLIC;

-- Times are UTC. This is the only schedule; the workflows themselves have none.
SELECT cron.schedule('stackpulse-ingest-social', '13,43 * * * *',
    $$SELECT stackpulse_ops.dispatch_workflow('ingest-social.yml')$$);
SELECT cron.schedule('stackpulse-ingest-daily', '23 2 * * *',
    $$SELECT stackpulse_ops.dispatch_workflow('ingest-daily.yml')$$);
SELECT cron.schedule('stackpulse-ingest-weekly', '23 4 * * 1',
    $$SELECT stackpulse_ops.dispatch_workflow('ingest-weekly.yml')$$);
