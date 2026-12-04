-- Phase 12 migration: scheduled jobs run inside Supabase (pg_cron + pg_net).
-- Prerequisites:
--   1. pg_cron and pg_net enabled (Database -> Extensions).
--   2. Vault secrets 'guardloop_api_url' and 'guardloop_cron_secret' created.
-- Safe to run more than once: cron.schedule replaces a job with the same name.
-- No secrets are stored in this file.

-- One helper that calls an internal endpoint. Only the database owner may run it.
create or replace function public.run_guardloop_job(p_path text)
returns bigint
language sql
security definer
as $$
  select net.http_post(
    url := (select decrypted_secret from vault.decrypted_secrets where name = 'guardloop_api_url') || p_path,
    headers := jsonb_build_object(
      'Content-Type', 'application/json',
      'X-Internal-Secret', (select decrypted_secret from vault.decrypted_secrets where name = 'guardloop_cron_secret')
    ),
    body := '{}'::jsonb,
    timeout_milliseconds := 60000
  );
$$;

revoke all on function public.run_guardloop_job(text) from public;

-- Every 5 minutes: alert checks (queue depth, budgets, review deadlines).
select cron.schedule(
  'guardloop-run-checks',
  '*/5 * * * *',
  $$select public.run_guardloop_job('/internal/run-checks')$$
);

-- Every 5 minutes: judge pass across all organizations.
select cron.schedule(
  'guardloop-run-judge',
  '*/5 * * * *',
  $$select public.run_guardloop_job('/internal/run-judge')$$
);