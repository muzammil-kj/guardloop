import hashlib
import hmac

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.interactions.core import (
    escape_slack,
    discord_message,
    is_authorised,
    parse_discord_custom_id,
    parse_slack_action,
    slack_message,
    verify_discord,
    verify_slack,
)

SECRET = "slack-signing-secret"
BODY = b"payload=%7B%22type%22%3A%22block_actions%22%7D"
NOW = 1_800_000_000


def slack_sig(secret, timestamp, body):
    base = b"v0:" + timestamp.encode() + b":" + body
    return "v0=" + hmac.new(secret.encode(), base, hashlib.sha256).hexdigest()


# --- Slack signatures -------------------------------------------------------

def test_a_correctly_signed_slack_request_is_accepted():
    ts = str(NOW)
    assert verify_slack(SECRET, ts, BODY, slack_sig(SECRET, ts, BODY), now=NOW)


def test_a_wrong_secret_is_refused():
    ts = str(NOW)
    assert not verify_slack(SECRET, ts, BODY, slack_sig("other", ts, BODY), now=NOW)


def test_a_tampered_body_is_refused():
    ts = str(NOW)
    sig = slack_sig(SECRET, ts, BODY)
    assert not verify_slack(SECRET, ts, BODY + b"&x=1", sig, now=NOW)


def test_a_replayed_request_older_than_five_minutes_is_refused():
    old = str(NOW - 301)
    assert not verify_slack(SECRET, old, BODY, slack_sig(SECRET, old, BODY), now=NOW)


def test_a_request_from_the_future_is_refused():
    future = str(NOW + 301)
    assert not verify_slack(SECRET, future, BODY, slack_sig(SECRET, future, BODY), now=NOW)


def test_missing_headers_or_secret_are_refused():
    assert not verify_slack(SECRET, "", BODY, "v0=x", now=NOW)
    assert not verify_slack(SECRET, str(NOW), BODY, "", now=NOW)
    assert not verify_slack("", str(NOW), BODY, "v0=x", now=NOW)
    assert not verify_slack(SECRET, "not-a-number", BODY, "v0=x", now=NOW)


# --- Discord signatures -----------------------------------------------------

def discord_keys():
    private = Ed25519PrivateKey.generate()
    public_hex = private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()
    return private, public_hex


def test_a_correctly_signed_discord_request_is_accepted():
    private, public_hex = discord_keys()
    ts = "1700000000"
    sig = private.sign(ts.encode() + BODY).hex()
    assert verify_discord(public_hex, ts, BODY, sig)


def test_a_discord_request_signed_by_another_key_is_refused():
    private, _ = discord_keys()
    _, other_public = discord_keys()
    ts = "1700000000"
    sig = private.sign(ts.encode() + BODY).hex()
    assert not verify_discord(other_public, ts, BODY, sig)


def test_a_tampered_discord_body_is_refused():
    private, public_hex = discord_keys()
    ts = "1700000000"
    sig = private.sign(ts.encode() + BODY).hex()
    assert not verify_discord(public_hex, ts, BODY + b"x", sig)


def test_malformed_discord_hex_is_refused_not_raised():
    _, public_hex = discord_keys()
    assert not verify_discord(public_hex, "1", BODY, "zz")
    assert not verify_discord("abcd", "1", BODY, "00")
    assert not verify_discord("", "1", BODY, "00")


# --- parsing button clicks ----------------------------------------------------

def test_a_slack_approve_click_is_parsed():
    payload = {"actions": [{"action_id": "guardloop_approve", "value": "42"}]}
    assert parse_slack_action(payload) == ("approve", 42)


def test_a_slack_click_with_a_bad_id_or_unknown_action_is_ignored():
    assert parse_slack_action({"actions": [{"action_id": "guardloop_approve", "value": "abc"}]}) is None
    assert parse_slack_action({"actions": [{"action_id": "something_else", "value": "1"}]}) is None
    assert parse_slack_action({}) is None


def test_a_discord_reject_click_is_parsed():
    assert parse_discord_custom_id("guardloop:reject:7") == ("reject", 7)


def test_bad_discord_custom_ids_are_ignored():
    assert parse_discord_custom_id("other:approve:7") is None
    assert parse_discord_custom_id("guardloop:delete:7") is None
    assert parse_discord_custom_id("guardloop:approve:x") is None
    assert parse_discord_custom_id("guardloop:approve") is None


# --- who may click ----------------------------------------------------------

CHANNELS = [
    {"channel_type": "slack", "enabled": True, "allowed_approver_ids": ["U1", "U2"]},
    {"channel_type": "discord", "enabled": True, "allowed_approver_ids": ["111"]},
    {"channel_type": "slack", "enabled": False, "allowed_approver_ids": ["U9"]},
]


def test_an_approver_on_a_matching_enabled_channel_is_authorised():
    assert is_authorised(CHANNELS, "slack", "U1")


def test_a_user_not_on_the_list_is_refused():
    assert not is_authorised(CHANNELS, "slack", "U3")


def test_an_approver_id_from_another_platform_is_refused():
    assert not is_authorised(CHANNELS, "slack", "111")


def test_a_disabled_channel_grants_nothing():
    assert not is_authorised(CHANNELS, "slack", "U9")


def test_no_user_id_is_never_authorised():
    assert not is_authorised(CHANNELS, "slack", "")
    assert not is_authorised([{"channel_type": "slack", "allowed_approver_ids": [""]}], "slack", "")


def test_an_empty_approver_list_switches_chat_approval_off():
    assert not is_authorised([{"channel_type": "slack", "enabled": True, "allowed_approver_ids": []}], "slack", "U1")


# --- message building ---------------------------------------------------------

def test_slack_text_is_escaped_so_mentions_cannot_be_injected():
    assert escape_slack("<!channel> & <@U1>") == "&lt;!channel&gt; &amp; &lt;@U1&gt;"


def test_the_slack_message_carries_the_escalation_id_in_both_buttons():
    message = slack_message(42, "support-bot", "Refund request", "Low confidence")
    buttons = message["blocks"][1]["elements"]
    assert [b["action_id"] for b in buttons] == ["guardloop_approve", "guardloop_reject"]
    assert all(b["value"] == "42" for b in buttons)


def test_a_malicious_summary_cannot_ping_everyone_in_slack():
    message = slack_message(1, "bot", "<!channel> do it", "x")
    assert "<!channel>" not in message["blocks"][0]["text"]["text"]


def test_the_discord_message_blocks_all_mentions_and_has_both_buttons():
    message = discord_message(7, "bot", "@everyone please", "check")
    assert message["allowed_mentions"] == {"parse": []}
    buttons = message["components"][0]["components"]
    assert [b["custom_id"] for b in buttons] == ["guardloop:approve:7", "guardloop:reject:7"]


def test_long_text_is_clipped_for_discord():
    message = discord_message(1, "bot", "x" * 5000, "y")
    assert len(message["content"]) < 2000