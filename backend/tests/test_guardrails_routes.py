from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.auth.actors import get_actor
from app.main import app

OWNER = {"id": "org-1", "actor_name": "Owner", "actor_type": "user", "actor_role": "owner"}
REVIEWER = {"id": "org-1", "actor_name": "Sara", "actor_type": "user", "actor_role": "reviewer"}
DROP_RULE = {"name": "no drop", "rule_type": "deny_regex",
             "params": {"pattern": "DROP TABLE"}, "action": "block"}


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


def as_actor(actor):
    app.dependency_overrides[get_actor] = lambda: actor


def test_only_owners_can_create_rules(make_fake_supabase, fake_query):
    as_actor(REVIEWER)
    fake = make_fake_supabase(guardrail_rules=fake_query(), audit_log=fake_query())
    with patch("app.api.guardrails.get_supabase", return_value=fake):
        response = TestClient(app).post("/guardrails/rules", json=DROP_RULE)
    assert response.status_code == 403


def test_an_invalid_rule_is_rejected_before_saving(make_fake_supabase, fake_query):
    as_actor(OWNER)
    table = fake_query()
    fake = make_fake_supabase(guardrail_rules=table, audit_log=fake_query())
    bad = {**DROP_RULE, "params": {"pattern": "("}}
    with patch("app.api.guardrails.get_supabase", return_value=fake):
        response = TestClient(app).post("/guardrails/rules", json=bad)
    assert response.status_code == 400
    assert table.inserted is None


def test_an_owner_creates_a_rule_and_it_is_audited(make_fake_supabase, fake_query):
    as_actor(OWNER)
    table = fake_query()
    audit = fake_query()
    fake = make_fake_supabase(guardrail_rules=table, audit_log=audit)
    with patch("app.api.guardrails.get_supabase", return_value=fake):
        response = TestClient(app).post("/guardrails/rules", json=DROP_RULE)
    assert response.status_code == 200
    assert table.inserted["rule_type"] == "deny_regex"
    assert table.inserted["organization_id"] == "org-1"
    assert audit.inserted["action"] == "guardrail.created"


def test_deleting_a_missing_rule_is_a_404(make_fake_supabase, fake_query):
    as_actor(OWNER)
    fake = make_fake_supabase(guardrail_rules=fake_query(data=[]), audit_log=fake_query())
    with patch("app.api.guardrails.get_supabase", return_value=fake):
        response = TestClient(app).delete("/guardrails/rules/99")
    assert response.status_code == 404


def test_listing_rules_requires_sign_in():
    assert TestClient(app).get("/guardrails/rules").status_code == 401