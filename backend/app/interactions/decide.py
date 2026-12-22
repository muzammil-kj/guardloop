"""
Applies a decision made from a chat button, and the shared resolution rules.

The same audit rules as the dashboard apply: strict compliance mode is honoured, and every
decision is recorded with who made it. Chat decisions use actor type 'chat'.
"""
import logging

from fastapi import HTTPException

from app.audit import record_audit
from app.audit_strict import run_strict
from app.interactions.core import is_authorised

logger = logging.getLogger("guardloop.interactions")


def apply_resolution(supabase, organization: dict, escalation_id: int, status: str,
                     actor_name: str, actor_type: str, note=None, edited_output=None):
    """Resolves one escalation. Raises LookupError if it isn't in this organization."""
    if organization.get("strict_audit"):
        return run_strict(supabase, "resolve_escalation_audited", {
            "p_org": organization["id"],
            "p_escalation_id": escalation_id,
            "p_status": status,
            "p_resolved_by": actor_name,
            "p_note": note,
            "p_actor_type": actor_type,
            "p_edited_output": edited_output,
        })

    result = (
        supabase.table("escalations")
        .update({
            "status": status,
            "resolved_by": actor_name,
            "resolution_note": note,
            "edited_output": edited_output,
            "resolved_at": "now()",
        })
        .eq("id", escalation_id)
        .eq("organization_id", organization["id"])
        .execute()
    )
    if not result.data:
        raise LookupError("escalation not found")

    record_audit(
        supabase,
        {"id": organization["id"], "actor_name": actor_name, "actor_type": actor_type},
        f"escalation.{status}", "escalation", escalation_id,
        {"status": status, "note": note, "edited": edited_output is not None},
    )
    return result.data[0]


def decide_from_chat(supabase, platform: str, user_id: str, action: str,
                     escalation_id: int, actor_name: str) -> str:
    """Returns the message shown to the person who clicked."""
    rows = supabase.table("escalations").select("id,status,organization_id").eq("id", escalation_id).execute().data
    if not rows:
        return f"Review #{escalation_id} no longer exists."
    escalation = rows[0]
    if escalation["status"] != "pending":
        return f"Review #{escalation_id} is already {escalation['status']}."

    organizations = supabase.table("organizations").select("*").eq("id", escalation["organization_id"]).execute().data
    if not organizations:
        return f"Review #{escalation_id} no longer exists."
    organization = organizations[0]

    channels = (
        supabase.table("alert_channels").select("channel_type,enabled,allowed_approver_ids")
        .eq("organization_id", organization["id"])
        .execute().data
    )
    if not is_authorised(channels, platform, user_id):
        return "You are not on the approver list for this organization's channel."

    status = "approved" if action == "approve" else "rejected"
    try:
        apply_resolution(supabase, organization, escalation_id, status, actor_name, "chat")
    except HTTPException as exc:
        return str(exc.detail)
    except LookupError:
        return f"Review #{escalation_id} no longer exists."
    return f"Review #{escalation_id} {status} by {actor_name}."