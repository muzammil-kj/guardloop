import logging
import time
from datetime import datetime, timedelta, timezone

from app.judge.gemini import JudgeError, JudgeRateLimited, judge_event
from app.judge.usage import daily_limit, record_usage, usage_today, within_limit

logger = logging.getLogger("guardloop.judge")

MAX_ATTEMPTS = 3
STALE_CLAIM_AFTER = timedelta(minutes=10)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _has_content(row: dict) -> bool:
    return bool(
        (row.get("input_summary") or "").strip()
        or (row.get("output_summary") or "").strip()
    )


def _release_stale_claims(supabase, organization_id) -> None:
    """A pass that died mid-review leaves events stuck in 'reviewing'.
    Put any claim older than STALE_CLAIM_AFTER back in the queue."""
    cutoff = (datetime.now(timezone.utc) - STALE_CLAIM_AFTER).isoformat()
    query = (
        supabase.table("agent_events")
        .update({"judge_status": "pending", "judge_claimed_at": None})
        .eq("judge_status", "reviewing")
        .lt("judge_claimed_at", cutoff)
    )
    if organization_id:
        query = query.eq("organization_id", organization_id)
    query.execute()


def _claim(supabase, event_id: int) -> bool:
    """Atomically move pending -> reviewing. If another pass got there first,
    the filter matches nothing and we get no row back."""
    result = (
        supabase.table("agent_events")
        .update({"judge_status": "reviewing", "judge_claimed_at": _now_iso()})
        .eq("id", event_id)
        .eq("judge_status", "pending")
        .execute()
    )
    return bool(result.data)


def _flag_for_humans(supabase, row: dict, reason: str) -> None:
    existing = (
        supabase.table("escalations").select("id").eq("event_id", row["id"]).execute()
    )
    if existing.data:
        return
    supabase.table("escalations").insert({
        "organization_id": row["organization_id"],
        "event_id": row["id"],
        "source": "judge",
        "reason": f"Judge disagreed with this auto-approved decision: {reason}",
        "status": "pending",
    }).execute()


def _budget_state(supabase, organization_id, cache: dict) -> dict:
    """Today's used tokens and the limit for one organization, read once per pass.
    If it can't be read, judging continues and the error is logged (fail open)."""
    if organization_id not in cache:
        try:
            used = usage_today(supabase, organization_id)["total_tokens"]
            limit = daily_limit(supabase, organization_id)
        except Exception as exc:
            logger.error("Judge daily cap unreadable for org %s; judging continues: %s",
                         organization_id, type(exc).__name__)
            used, limit = 0, None
        cache[organization_id] = {"used": used, "limit": limit}
    return cache[organization_id]


def review_pending(
    supabase,
    *,
    organization_id: str | None = None,
    limit: int = 5,
    time_budget_seconds: float = 25.0,
    judge=judge_event,
) -> dict:
    """
    Reviews up to `limit` sampled events (one organization, or all when
    organization_id is None). Events over an organization's daily token cap
    stay pending until the cap resets.
    """
    stats = {
        "reviewed": 0,
        "flagged": 0,
        "skipped": 0,
        "failed": 0,
        "retry_later": 0,
        "capped": 0,
        "deferred": 0,
        "rate_limited": False,
        "last_error": None,
    }
    budget_cache: dict = {}

    _release_stale_claims(supabase, organization_id)

    query = supabase.table("agent_events").select("*").eq("judge_status", "pending")
    if organization_id:
        query = query.eq("organization_id", organization_id)
    rows = query.order("created_at").limit(limit).execute().data

    started = time.monotonic()
    for index, row in enumerate(rows):
        if time.monotonic() - started >= time_budget_seconds:
            stats["deferred"] += len(rows) - index
            break

        if not _claim(supabase, row["id"]):
            continue

        attempts = (row.get("judge_attempts") or 0) + 1

        if not _has_content(row):
            supabase.table("agent_events").update({
                "judge_status": "skipped",
                "judge_reason": "No input or output summary to review.",
            }).eq("id", row["id"]).execute()
            stats["skipped"] += 1
            continue

        state = _budget_state(supabase, row["organization_id"], budget_cache)
        if not within_limit(state["used"], state["limit"]):
            supabase.table("agent_events").update({
                "judge_status": "pending",
                "judge_claimed_at": None,
            }).eq("id", row["id"]).execute()
            stats["capped"] += 1
            continue

        try:
            result = judge(row)
        except JudgeRateLimited:
            supabase.table("agent_events").update({
                "judge_status": "pending",
                "judge_claimed_at": None,
            }).eq("id", row["id"]).execute()
            stats["rate_limited"] = True
            stats["deferred"] += len(rows) - index
            break
        except Exception as exc:
            message = str(exc) if isinstance(exc, JudgeError) else type(exc).__name__
            logger.warning("Judge failed on event %s: %s", row["id"], message)
            stats["last_error"] = message
            exhausted = attempts >= MAX_ATTEMPTS
            supabase.table("agent_events").update({
                "judge_status": "failed" if exhausted else "pending",
                "judge_claimed_at": None,
                "judge_attempts": attempts,
                "judge_reason": f"Review attempt failed: {message}",
            }).eq("id", row["id"]).execute()
            stats["failed" if exhausted else "retry_later"] += 1
            continue

        if result.verdict == "disagree":
            _flag_for_humans(supabase, row, result.reason)
            stats["flagged"] += 1

        supabase.table("agent_events").update({
            "judge_status": "reviewed",
            "judge_verdict": result.verdict,
            "judge_score": result.score,
            "judge_reason": result.reason,
            "judge_reviewed_at": _now_iso(),
            "judge_claimed_at": None,
            "judge_attempts": attempts,
        }).eq("id", row["id"]).execute()
        stats["reviewed"] += 1

        tokens_in = getattr(result, "prompt_tokens", 0) or 0
        tokens_out = getattr(result, "output_tokens", 0) or 0
        state["used"] += tokens_in + tokens_out
        try:
            record_usage(supabase, row["organization_id"], tokens_in, tokens_out)
        except Exception as exc:
            logger.error("Could not record judge usage: %s", type(exc).__name__)

    return stats