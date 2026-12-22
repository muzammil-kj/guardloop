from fastapi import APIRouter, Depends, HTTPException

from app.auth.dependencies import get_current_org
from app.db.supabase_client import get_supabase

router = APIRouter(tags=["decisions"])


@router.get("/escalations/{escalation_id}/decision")
async def get_decision(escalation_id: int, org: dict = Depends(get_current_org)):
    """What the SDK's wait_for_decision polls. Scoped to the caller's organization."""
    rows = (
        get_supabase().table("escalations")
        .select("id,status,edited_output,resolved_by")
        .eq("id", escalation_id)
        .eq("organization_id", org["id"])
        .execute().data
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Escalation not found.")
    row = rows[0]
    return {
        "escalation_id": row["id"],
        "status": row["status"],
        "edited_output": row.get("edited_output"),
        "resolved_by": row.get("resolved_by"),
    }