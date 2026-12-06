from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.audit import record_audit
from app.auth.actors import get_actor, require_role
from app.db.supabase_client import get_supabase
from app.guardrails.rules import RuleError, validate_rule

router = APIRouter(prefix="/guardrails", tags=["guardrails"])


class RuleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    agent_name: Optional[str] = Field(default=None, max_length=200)
    rule_type: str
    params: dict = Field(default_factory=dict)
    action: str


class RuleToggle(BaseModel):
    enabled: bool


@router.get("/rules")
async def list_rules(actor: dict = Depends(get_actor)):
    return (
        get_supabase().table("guardrail_rules").select("*")
        .eq("organization_id", actor["id"])
        .order("created_at")
        .execute().data
    )


@router.post("/rules")
async def create_rule(payload: RuleCreate, actor: dict = Depends(get_actor)):
    """Creates a rule. Owners only. The definition is checked before it is saved."""
    require_role(actor, "owner")
    try:
        checked = validate_rule(payload.rule_type, payload.params, payload.action)
    except RuleError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    supabase = get_supabase()
    row = supabase.table("guardrail_rules").insert({
        "organization_id": actor["id"],
        "agent_name": payload.agent_name or None,
        "name": payload.name.strip(),
        "rule_type": checked["rule_type"],
        "params": checked["params"],
        "action": checked["action"],
        "enabled": True,
        "created_by": str(actor.get("actor_name") or "API key")[:200],
    }).execute().data[0]

    record_audit(supabase, actor, "guardrail.created", "guardrail_rule", row["id"],
                 {"name": row["name"], "rule_type": row["rule_type"], "action": row["action"]})
    return row


@router.patch("/rules/{rule_id}")
async def set_rule_enabled(rule_id: int, payload: RuleToggle, actor: dict = Depends(get_actor)):
    """Turns a rule on or off without deleting it. Owners only."""
    require_role(actor, "owner")
    supabase = get_supabase()
    result = (
        supabase.table("guardrail_rules")
        .update({"enabled": payload.enabled})
        .eq("id", rule_id)
        .eq("organization_id", actor["id"])
        .execute()
    )
    if not result.data:
        raise HTTPException(status_code=404, detail="Rule not found.")
    record_audit(supabase, actor, "guardrail.enabled_set", "guardrail_rule", rule_id,
                 {"enabled": payload.enabled})
    return result.data[0]


@router.delete("/rules/{rule_id}")
async def delete_rule(rule_id: int, actor: dict = Depends(get_actor)):
    require_role(actor, "owner")
    supabase = get_supabase()
    result = (
        supabase.table("guardrail_rules").delete()
        .eq("id", rule_id)
        .eq("organization_id", actor["id"])
        .execute()
    )
    if not result.data:
        raise HTTPException(status_code=404, detail="Rule not found.")
    record_audit(supabase, actor, "guardrail.deleted", "guardrail_rule", rule_id)
    return {"status": "deleted"}