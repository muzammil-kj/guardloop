"""
Endpoints Slack and Discord call when someone clicks an Approve or Reject button.
Both verify the request signature before doing anything else.
"""
import json
import logging
from urllib.parse import parse_qs

from fastapi import APIRouter, HTTPException, Request

from app.config import settings
from app.db.supabase_client import get_supabase
from app.interactions.core import parse_discord_custom_id, parse_slack_action, verify_discord, verify_slack
from app.interactions.decide import decide_from_chat

router = APIRouter(prefix="/integrations", tags=["interactions"])
logger = logging.getLogger("guardloop.interactions")
FAILED = "Something went wrong recording that decision. Try the dashboard."


@router.post("/slack/interactions")
async def slack_interactions(request: Request):
    body = await request.body()
    if not verify_slack(settings.slack_signing_secret,
                        request.headers.get("X-Slack-Request-Timestamp", ""),
                        body, request.headers.get("X-Slack-Signature", "")):
        raise HTTPException(status_code=401, detail="Invalid Slack signature.")

    form = parse_qs(body.decode("utf-8", "replace"))
    try:
        payload = json.loads(form.get("payload", ["{}"])[0])
    except ValueError:
        raise HTTPException(status_code=400, detail="Malformed payload.")

    parsed = parse_slack_action(payload)
    if parsed is None:
        return {"response_type": "ephemeral", "text": "That button is not supported."}

    action, escalation_id = parsed
    user = payload.get("user") or {}
    user_id = user.get("id", "")
    actor_name = f"Slack: {user.get('username') or user_id or 'unknown'}"
    try:
        text = decide_from_chat(get_supabase(), "slack", user_id, action, escalation_id, actor_name)
    except Exception as exc:
        logger.error("Slack decision failed: %s", type(exc).__name__)
        text = FAILED
    return {"response_type": "ephemeral", "text": text}


@router.post("/discord/interactions")
async def discord_interactions(request: Request):
    body = await request.body()
    if not verify_discord(settings.discord_public_key,
                          request.headers.get("X-Signature-Timestamp", ""),
                          body, request.headers.get("X-Signature-Ed25519", "")):
        raise HTTPException(status_code=401, detail="Invalid Discord signature.")
    try:
        payload = json.loads(body)
    except ValueError:
        raise HTTPException(status_code=400, detail="Malformed payload.")

    # Discord's endpoint check sends a PING (type 1) and expects a PONG back.
    if payload.get("type") == 1:
        return {"type": 1}

    if payload.get("type") == 3:
        parsed = parse_discord_custom_id((payload.get("data") or {}).get("custom_id", ""))
        if parsed is None:
            text = "That button is not supported."
        else:
            member = payload.get("member") or {}
            user = member.get("user") or payload.get("user") or {}
            user_id = user.get("id", "")
            actor_name = f"Discord: {user.get('username') or user_id or 'unknown'}"
            try:
                text = decide_from_chat(get_supabase(), "discord", user_id, parsed[0], parsed[1], actor_name)
            except Exception as exc:
                logger.error("Discord decision failed: %s", type(exc).__name__)
                text = FAILED
        return {"type": 4, "data": {"content": text, "flags": 64, "allowed_mentions": {"parse": []}}}

    return {"type": 4, "data": {"content": "Unsupported interaction.", "flags": 64}}