-- Phase 10C migration: daily token cap for the judge.
-- Run in Supabase's SQL Editor BEFORE merging. Safe to run more than once. Purely additive.

-- Per-organization daily token limit. NULL means no limit. Default 500,000 tokens a day.
alter table judge_settings
  add column if not exists daily_token_limit bigint default 500000
    check (daily_token_limit is null or daily_token_limit > 0);

-- Daily usage per organization. The date is the database's date (UTC on Supabase).
create table if not exists judge_usage (
  organization_id uuid not null references organizations(id) on delete cascade,
  usage_date date not null default current_date,
  prompt_tokens bigint not null default 0,
  output_tokens bigint not null default 0,
  calls int not null default 0,
  primary key (organization_id, usage_date)
);

-- Adds one judge call's tokens in a single statement, so concurrent runs can't lose updates.
create or replace function add_judge_usage(p_org uuid, p_prompt bigint, p_output bigint)
returns void
language sql
as $$
  insert into judge_usage (organization_id, usage_date, prompt_tokens, output_tokens, calls)
  values (p_org, current_date, p_prompt, p_output, 1)
  on conflict (organization_id, usage_date) do update set
    prompt_tokens = judge_usage.prompt_tokens + excluded.prompt_tokens,
    output_tokens = judge_usage.output_tokens + excluded.output_tokens,
    calls = judge_usage.calls + 1;
$$;

alter table judge_usage enable row level security;
grant select, insert, update, delete on judge_usage to service_role;
grant execute on function add_judge_usage(uuid, bigint, bigint) to service_role;