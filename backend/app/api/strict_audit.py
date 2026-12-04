from pydantic import BaseModel
from fastapi import APIRouter, Depends

from app.audit import record_audit
from app.auth.actors import get_actor, require_role
from app.db.supabase_client import get_supabase

router = APIRouter(prefix="/organizations/me", tags=["compliance"])


class StrictAuditUpdate(BaseModel):
    enabled: bool


@router.get("/strict-audit")
async def get_strict_audit(actor: dict = Depends(get_actor)):
    return {"enabled": bool(actor.get("strict_audit"))}


@router.put("/strict-audit")
async def set_strict_audit(payload: StrictAuditUpdate, actor: dict = Depends(get_actor)):
    """Turns strict compliance mode on or off for the organization. Owners only."""
    require_role(actor, "owner")
    supabase = get_supabase()
    supabase.table("organizations").update({"strict_audit": payload.enabled}).eq("id", actor["id"]).execute()
    record_audit(supabase, actor, "organization.strict_audit_set", "organization", actor["id"],
                 {"enabled": payload.enabled})
    return {"enabled": payload.enabled}