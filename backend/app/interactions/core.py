"""
Pure checks and message builders for interactive Slack and Discord buttons.

Nothing here touches the database or the network, so every rule can be tested directly.
"""
import hashlib
import hmac
import time
from typing import Optional

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

SLACK_TOLERANCE_SECONDS = 300
ACTIONS = ("approve", "reject")
SLACK_ACTION_IDS = {"guardloop_approve": "approve", "guardloop_reject": "reject"}


def verify_slack(signing_secret: str, timestamp: str, body: bytes, signature: str,
                 now: Optional[float] = None) -> bool:
    """Slack signs 'v0:<timestamp>:<body>' with the app's signing secret. Requests older than
    five minutes are refused, which stops a captured request being replayed later."""
    if not signing_secret or not timestamp or not signature:
        return False
    try:
        sent_at = int(timestamp)
    except ValueError:
        return False
    current = int(now if now is not None else time.time())
    if abs(current - sent_at) > SLACK_TOLERANCE_SECONDS:
        return False
    base = b"v0:" + timestamp.encode("utf-8") + b":" + body
    expected = "v0=" + hmac.new(signing_secret.encode("utf-8"), base, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def verify_discord(public_key_hex: str, timestamp: str, body: bytes, signature_hex: str) -> bool:
    """Discord signs timestamp + body with an Ed25519 key. The public key is on the app's page."""
    if not public_key_hex or not timestamp or not signature_hex:
        return False
    try:
        key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key_hex))
        key.verify(bytes.fromhex(signature_hex), timestamp.encode("utf-8") + body)
        return True
    except (ValueError, InvalidSignature):
        return False


def parse_slack_action(payload: dict):
    """(action, escalation_id) from a Slack block_actions payload, or None."""
    for action in payload.get("actions") or []:
        kind = SLACK_ACTION_IDS.get(action.get("action_id", ""))
        if kind:
            try:
                return kind, int(action.get("value", ""))
            except (TypeError, ValueError):
                return None
    return None


def parse_discord_custom_id(custom_id: str):
    """(action, escalation_id) from 'guardloop:<action>:<id>', or None."""
    parts = (custom_id or "").split(":")
    if len(parts) != 3 or parts[0] != "guardloop" or parts[1] not in ACTIONS:
        return None
    try:
        return parts[1], int(parts[2])
    except ValueError:
        return None


def is_authorised(channels: list, platform: str, user_id: str) -> bool:
    """A chat user may decide only if they are on the approver list of an enabled channel
    of the same platform. An empty list means chat approval is switched off for that channel."""
    if not user_id:
        return False
    for channel in channels:
        if channel.get("channel_type") != platform or not channel.get("enabled", True):
            continue
        if user_id in (channel.get("allowed_approver_ids") or []):
            return True
    return False


def escape_slack(text: Optional[str]) -> str:
    """Stops reviewer-visible text from creating Slack mentions such as <!channel>."""
    return (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _clip(text: Optional[str], limit: int) -> str:
    text = text or ""
    return text if len(text) <= limit else text[: limit - 1] + "…"


def slack_message(escalation_id: int, agent_name: str, input_summary: Optional[str], reason: Optional[str]) -> dict:
    header = f"*Review #{escalation_id} needs a decision* from `{escape_slack(_clip(agent_name, 100))}`"
    detail = escape_slack(_clip(input_summary, 500))
    why = escape_slack(_clip(reason, 500))
    return {
        "text": f"Review #{escalation_id} needs a decision",
        "blocks": [
            {"type": "section", "text": {"type": "mrkdwn", "text": f"{header}\n{detail}\n_{why}_"}},
            {"type": "actions", "elements": [
                {"type": "button", "text": {"type": "plain_text", "text": "Approve"}, "style": "primary",
                 "action_id": "guardloop_approve", "value": str(escalation_id)},
                {"type": "button", "text": {"type": "plain_text", "text": "Reject"}, "style": "danger",
                 "action_id": "guardloop_reject", "value": str(escalation_id)},
            ]},
        ],
    }


def discord_message(escalation_id: int, agent_name: str, input_summary: Optional[str], reason: Optional[str]) -> dict:
    agent = _clip(agent_name, 100).replace("`", "'")
    return {
        "content": (
            f"**Review #{escalation_id} needs a decision** from `{agent}`\n"
            f"{_clip(input_summary, 500)}\n> {_clip(reason, 500)}"
        ),
        # Stops text in the message from pinging @everyone or roles.
        "allowed_mentions": {"parse": []},
        "components": [{"type": 1, "components": [
            {"type": 2, "style": 3, "label": "Approve", "custom_id": f"guardloop:approve:{escalation_id}"},
            {"type": 2, "style": 4, "label": "Reject", "custom_id": f"guardloop:reject:{escalation_id}"},
        ]}],
    }