"""
Posts an actionable review message to every enabled Slack or Discord channel that has
approvers configured. Runs after the ingest response is sent, so a slow chat service
can never delay an agent. Failures are logged and never raised.
"""
import logging

import requests

from app.interactions.core import discord_message, slack_message

logger = logging.getLogger("guardloop.interactions")
TIMEOUT_SECONDS = 5


def notify_escalation(supabase, organization_id: str, escalation_id: int) -> None:
    rows = (
        supabase.table("escalations")
        .select("id,reason,status,agent_events(agent_name,input_summary)")
        .eq("id", escalation_id)
        .eq("organization_id", organization_id)
        .execute().data
    )
    if not rows or rows[0].get("status") != "pending":
        return
    event = rows[0].get("agent_events") or {}
    if isinstance(event, list):
        event = event[0] if event else {}
    agent = event.get("agent_name") or "agent"
    summary = event.get("input_summary")
    reason = rows[0].get("reason")

    channels = (
        supabase.table("alert_channels").select("*")
        .eq("organization_id", organization_id).eq("enabled", True)
        .execute().data
    )
    for channel in channels:
        if not channel.get("allowed_approver_ids"):
            continue  # chat approval is off for this channel
        if channel.get("channel_type") == "slack":
            body = slack_message(escalation_id, agent, summary, reason)
        elif channel.get("channel_type") == "discord":
            body = discord_message(escalation_id, agent, summary, reason)
        else:
            continue
        try:
            response = requests.post(channel["webhook_url"], json=body,
                                     timeout=TIMEOUT_SECONDS, allow_redirects=False)
            if not response.ok:
                logger.warning("Interactive review message refused: HTTP %s", response.status_code)
        except requests.RequestException as exc:
            logger.warning("Interactive review message failed: %s", type(exc).__name__)