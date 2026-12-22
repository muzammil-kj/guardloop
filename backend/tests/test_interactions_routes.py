import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from app.auth.actors import get_actor
from app.main import app


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


def test_a_slack_click_with_a_bad_signature_is_refused():
    with patch("app.api.interactions.settings", SimpleNamespace(slack_signing_secret="s", discord_public_key="")):
        response = TestClient(app).post(
            "/integrations/slack/interactions",
            content=b"payload=%7B%7D",
            headers={"X-Slack-Request-Timestamp": "1", "X-Slack-Signature": "v0=wrong"},
        )
    assert response.status_code == 401


def test_a_discord_endpoint_check_gets_a_pong_when_correctly_signed():
    private = Ed25519PrivateKey.generate()
    public_hex = private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()
    body = json.dumps({"type": 1}).encode()
    ts = "1700000000"
    signature = private.sign(ts.encode() + body).hex()
    with patch("app.api.interactions.settings", SimpleNamespace(slack_signing_secret="", discord_public_key=public_hex)):
        response = TestClient(app).post(
            "/integrations/discord/interactions",
            content=body,
            headers={"X-Signature-Timestamp": ts, "X-Signature-Ed25519": signature,
                     "Content-Type": "application/json"},
        )
    assert response.status_code == 200
    assert response.json() == {"type": 1}


def test_only_owners_can_set_chat_approvers():
    app.dependency_overrides[get_actor] = lambda: {
        "id": "org-1", "actor_name": "Sara", "actor_type": "user", "actor_role": "reviewer"}
    response = TestClient(app).put("/alert-channels/3/approvers", json={"approver_ids": ["U1"]})
    assert response.status_code == 403