import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.audit import record_audit
from app.auth.actors import get_actor, require_role
from app.db.supabase_client import get_supabase

router = APIRouter(prefix="/alert-channels", tags=["alert-channels"])
ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class ApproversUpdate(BaseModel):
    """Slack user IDs (for example U0123ABC) or Discord user IDs. Empty list turns chat approval off."""
    approver_ids: list[str] = Field(default_factory=list, max_length=50)


@router.put("/{channel_id}/approvers")
async def set_chat_approvers(channel_id: int, payload: ApproversUpdate, actor: dict = Depends(get_actor)):
    require_role(actor, "owner")
    cleaned = sorted({value.strip() for value in payload.approver_ids if value and value.strip()})
    bad = [value for value in cleaned if not ID_PATTERN.match(value)]
    if bad:
        raise HTTPException(status_code=400, detail="Approver IDs may only contain letters, numbers, - and _.")

    supabase = get_supabase()
    rows = (
        supabase.table("alert_channels").select("id,channel_type")
        .eq("id", channel_id).eq("organization_id", actor["id"])
        .execute().data
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Alert channel not found.")

    supabase.table("alert_channels").update({"allowed_approver_ids": cleaned}).eq("id", channel_id).execute()
    record_audit(supabase, actor, "alert_channel.approvers_set", "alert_channel", channel_id,
                 {"count": len(cleaned)})
    return {"channel_id": channel_id, "approver_ids": cleaned}