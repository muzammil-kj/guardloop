from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.audit import record_audit
from app.auth.actors import get_actor, require_role
from app.config import settings
from app.db.supabase_client import get_supabase
from app.judge.usage import daily_limit, usage_today

router = APIRouter(prefix="/judge", tags=["judge"])


class DailyLimitUpdate(BaseModel):
    daily_token_limit: Optional[int] = Field(default=None, ge=1, le=100_000_000)


@router.get("/usage")
async def judge_usage(actor: dict = Depends(get_actor)):
    """Today's judge usage and the daily limit. Any signed-in member can read it."""
    supabase = get_supabase()
    today = usage_today(supabase, actor["id"])
    limit = daily_limit(supabase, actor["id"])
    return {
        **today,
        "daily_token_limit": limit,
        "remaining_tokens": None if limit is None else max(limit - today["total_tokens"], 0),
        "judge_configured": bool(settings.gemini_api_key),
    }


@router.put("/daily-limit")
async def set_judge_daily_limit(payload: DailyLimitUpdate, actor: dict = Depends(get_actor)):
    """Sets the daily token limit. Send null for no limit. Owners only."""
    require_role(actor, "owner")
    supabase = get_supabase()
    supabase.table("judge_settings").upsert(
        {"organization_id": actor["id"], "daily_token_limit": payload.daily_token_limit},
        on_conflict="organization_id",
    ).execute()
    record_audit(supabase, actor, "judge.daily_limit_set", "judge", None,
                 {"daily_token_limit": payload.daily_token_limit})
    return {"daily_token_limit": payload.daily_token_limit}