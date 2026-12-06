-- Phase 15 migration: deterministic guardrail rules and loop detection.
-- Run in Supabase's SQL Editor BEFORE merging. Safe to run more than once. Purely additive.

-- Hash of the (masked) input, so loop detection can count repeats without storing text again.
alter table agent_events
  add column if not exists input_hash text;

create index if not exists agent_events_loop_idx
  on agent_events (organization_id, agent_name, input_hash, created_at desc);

create table if not exists guardrail_rules (
  id bigserial primary key,
  organization_id uuid not null references organizations(id) on delete cascade,
  agent_name text,
  name text not null check (char_length(name) between 1 and 120),
  rule_type text not null check (rule_type in ('deny_regex', 'require_regex', 'max_length', 'json_keys', 'loop')),
  params jsonb not null default '{}'::jsonb,
  action text not null check (action in ('escalate', 'block')),
  enabled boolean not null default true,
  created_by text,
  created_at timestamptz not null default now()
);

create index if not exists guardrail_rules_org_idx
  on guardrail_rules (organization_id, enabled);

alter table guardrail_rules enable row level security;
grant select, insert, update, delete on guardrail_rules to service_role;
grant usage, select on sequence guardrail_rules_id_seq to service_role;