-- Phase 11 migration: strict compliance mode.
-- Run in Supabase's SQL Editor BEFORE merging. Safe to run more than once. Purely additive.

alter table organizations
  add column if not exists strict_audit boolean not null default false;

-- Each function changes the data AND writes its audit entry in ONE transaction.
-- If the audit insert fails, the change is rolled back automatically.

create or replace function resolve_escalation_audited(
  p_org uuid, p_escalation_id bigint, p_status text, p_resolved_by text,
  p_note text, p_actor_type text)
returns jsonb
language plpgsql
as $$
declare
  result jsonb;
begin
  update escalations e
     set status = p_status,
         resolved_by = p_resolved_by,
         resolution_note = p_note,
         resolved_at = now()
   where e.id = p_escalation_id and e.organization_id = p_org
  returning to_jsonb(e) into result;

  if result is null then
    raise exception 'escalation_not_found';
  end if;

  insert into audit_log (organization_id, actor_name, actor_type, action,
                         target_type, target_id, detail)
  values (p_org, p_resolved_by, p_actor_type, 'escalation.' || p_status,
          'escalation', p_escalation_id::text,
          jsonb_build_object('status', p_status, 'note', p_note));

  return result;
end $$;

create or replace function assign_escalation_audited(
  p_org uuid, p_escalation_id bigint, p_assignee text,
  p_actor_name text, p_actor_type text)
returns jsonb
language plpgsql
as $$
declare
  result jsonb;
begin
  update escalations e
     set assigned_to = p_assignee
   where e.id = p_escalation_id and e.organization_id = p_org
  returning to_jsonb(e) into result;

  if result is null then
    raise exception 'escalation_not_found';
  end if;

  insert into audit_log (organization_id, actor_name, actor_type, action,
                         target_type, target_id, detail)
  values (p_org, p_actor_name, p_actor_type, 'escalation.assigned',
          'escalation', p_escalation_id::text,
          jsonb_build_object('assigned_to', p_assignee));

  return result;
end $$;

create or replace function set_kill_switch_audited(
  p_org uuid, p_agent text, p_killed boolean, p_reason text,
  p_actor_name text, p_actor_type text)
returns jsonb
language plpgsql
as $$
declare
  result jsonb;
begin
  insert into agent_kill_switches (organization_id, agent_name, killed, reason, updated_by, updated_at)
  values (p_org, p_agent, p_killed, p_reason, p_actor_name, now())
  on conflict (organization_id, agent_name) do update
    set killed = excluded.killed,
        reason = excluded.reason,
        updated_by = excluded.updated_by,
        updated_at = excluded.updated_at
  returning to_jsonb(agent_kill_switches) into result;

  insert into audit_log (organization_id, actor_name, actor_type, action,
                         target_type, target_id, detail)
  values (p_org, p_actor_name, p_actor_type,
          case when p_killed then 'agent.kill_switch_on' else 'agent.kill_switch_off' end,
          'agent', p_agent, jsonb_build_object('reason', p_reason));

  return result;
end $$;

create or replace function add_membership_audited(
  p_org uuid, p_email text, p_role text, p_display_name text,
  p_actor_name text, p_actor_type text)
returns jsonb
language plpgsql
as $$
declare
  result jsonb;
begin
  insert into memberships (organization_id, email, role, display_name)
  values (p_org, lower(p_email), p_role, p_display_name)
  returning to_jsonb(memberships) into result;

  insert into audit_log (organization_id, actor_name, actor_type, action,
                         target_type, target_id, detail)
  values (p_org, p_actor_name, p_actor_type, 'member.added',
          'membership', result->>'id',
          jsonb_build_object('email', lower(p_email), 'role', p_role));

  return result;
end $$;

create or replace function remove_membership_audited(
  p_org uuid, p_membership_id bigint, p_actor_name text, p_actor_type text)
returns jsonb
language plpgsql
as $$
declare
  result jsonb;
begin
  delete from memberships m
   where m.id = p_membership_id and m.organization_id = p_org
  returning to_jsonb(m) into result;

  if result is null then
    raise exception 'membership_not_found';
  end if;

  insert into audit_log (organization_id, actor_name, actor_type, action,
                         target_type, target_id, detail)
  values (p_org, p_actor_name, p_actor_type, 'member.removed',
          'membership', p_membership_id::text,
          jsonb_build_object('email', result->>'email'));

  return result;
end $$;

grant execute on function resolve_escalation_audited(uuid, bigint, text, text, text, text) to service_role;
grant execute on function assign_escalation_audited(uuid, bigint, text, text, text) to service_role;
grant execute on function set_kill_switch_audited(uuid, text, boolean, text, text, text) to service_role;
grant execute on function add_membership_audited(uuid, text, text, text, text, text) to service_role;
grant execute on function remove_membership_audited(uuid, bigint, text, text) to service_role;