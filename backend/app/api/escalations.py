from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.audit import record_audit
from app.audit_strict import actor_fields, is_strict, run_strict
from app.auth.actors import get_actor, require_role
from app.db.supabase_client import get_supabase
from app.models import AssignEscalation

router = APIRouter(tags=["escalations"])


class ResolutionIn(BaseModel):
    status: Literal["approved", "rejected"]
    resolved_by: Optional[str] = Field(default="reviewer", max_length=200)
    resolution_note: Optional[str] = Field(default=None, max_length=1000)
    # Approve with edits: the reviewer's corrected output, returned to the agent. Ignored on rejection.
    edited_output: Optional[str] = Field(default=None, max_length=5000)


@router.get("/escalations")
async def list_escalations(status: str = "pending", actor: dict = Depends(get_actor)):
    result = (
        get_supabase().table("escalations")
        .select("*, agent_events(*)")
        .eq("organization_id", actor["id"])
        .eq("status", status)
        .order("created_at", desc=True)
        .execute()
    )
    return result.data


@router.patch("/escalations/{escalation_id}/resolve")
async def resolve_escalation(
    escalation_id: int, resolution: ResolutionIn, actor: dict = Depends(get_actor)
):
    require_role(actor, "reviewer")
    supabase = get_supabase()
    resolved_by = actor["actor_name"] if actor["actor_type"] == "user" else resolution.resolved_by
    edited = resolution.edited_output if resolution.status == "approved" else None

    if is_strict(actor):
        _, kind = actor_fields(actor)
        return run_strict(supabase, "resolve_escalation_audited", {
            "p_org": actor["id"],
            "p_escalation_id": escalation_id,
            "p_status": resolution.status,
            "p_resolved_by": resolved_by,
            "p_note": resolution.resolution_note,
            "p_actor_type": kind,
            "p_edited_output": edited,
        })

    result = (
        supabase.table("escalations")
        .update({
            "status": resolution.status,
            "resolved_by": resolved_by,
            "resolution_note": resolution.resolution_note,
            "edited_output": edited,
            "resolved_at": "now()",
        })
        .eq("id", escalation_id)
        .eq("organization_id", actor["id"])
        .execute()
    )
    if not result.data:
        raise HTTPException(status_code=404, detail="Escalation not found")

    record_audit(
        supabase, {**actor, "actor_name": resolved_by}, f"escalation.{resolution.status}",
        "escalation", escalation_id,
        {"status": resolution.status, "note": resolution.resolution_note, "edited": edited is not None},
    )
    return result.data[0]


@router.patch("/escalations/{escalation_id}/assign")
async def assign_escalation(
    escalation_id: int, payload: AssignEscalation, actor: dict = Depends(get_actor)
):
    require_role(actor, "reviewer")
    supabase = get_supabase()

    assignee = None
    if payload.assignee_email:
        assignee = payload.assignee_email.strip().lower()
        members = (
            supabase.table("memberships").select("id")
            .eq("organization_id", actor["id"]).eq("email", assignee)
            .execute().data
        )
        if not members:
            raise HTTPException(status_code=400, detail="That person is not a member of this organization.")

    if is_strict(actor):
        name, kind = actor_fields(actor)
        return run_strict(supabase, "assign_escalation_audited", {
            "p_org": actor["id"],
            "p_escalation_id": escalation_id,
            "p_assignee": assignee,
            "p_actor_name": name,
            "p_actor_type": kind,
        })

    result = (
        supabase.table("escalations")
        .update({"assigned_to": assignee})
        .eq("id", escalation_id)
        .eq("organization_id", actor["id"])
        .execute()
    )
    if not result.data:
        raise HTTPException(status_code=404, detail="Escalation not found")

    record_audit(supabase, actor, "escalation.assigned", "escalation", escalation_id, {"assigned_to": assignee})
    return result.data[0]