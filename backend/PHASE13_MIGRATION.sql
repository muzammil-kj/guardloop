-- Phase 13 migration: interactive approvals (Slack and Discord buttons), approve with edits,
-- and decision polling for the SDK.
-- Run in Supabase's SQL Editor BEFORE merging. Safe to run more than once.

-- The reviewer's corrected output, returned to the agent on approval.
alter table escalations
  add column if not exists edited_output text;

-- Chat users who may click Approve or Reject for this channel. Empty means chat approval is off.
alter table alert_channels
  add column if not exists allowed_approver_ids text[] not null default '{}';

-- Chat decisions are recorded with actor type 'chat'.
alter table audit_log drop constraint if exists audit_log_actor_type_check;
alter table audit_log
  add constraint audit_log_actor_type_check check (actor_type in ('user', 'api_key', 'chat'));

-- Strict resolution now also stores the edited output. The old 6-argument version is replaced.
drop function if exists resolve_escalation_audited(uuid, bigint, text, text, text, text);

create or replace function resolve_escalation_audited(
  p_org uuid, p_escalation_id bigint, p_status text, p_resolved_by text,
  p_note text, p_actor_type text, p_edited_output text default null)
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
         edited_output = p_edited_output,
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
          jsonb_build_object('status', p_status, 'note', p_note,
                             'edited', p_edited_output is not null));

  return result;
end $$;

grant execute on function resolve_escalation_audited(uuid, bigint, text, text, text, text, text) to service_role;