from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.auth.actors import get_actor
from app.main import app

STRICT_REVIEWER = {"id": "org-1", "actor_name": "Sara", "actor_type": "user",
                   "actor_role": "reviewer", "strict_audit": True}
NORMAL_REVIEWER = {**STRICT_REVIEWER, "strict_audit": False}
STRICT_OWNER = {**STRICT_REVIEWER, "actor_role": "owner"}
NORMAL_OWNER = {**STRICT_OWNER, "strict_audit": False}


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


def as_actor(actor):
    app.dependency_overrides[get_actor] = lambda: actor


def rpc_returning(data):
    rpc = MagicMock()
    rpc.return_value.execute.return_value = MagicMock(data=data)
    return rpc


# --- escalations ------------------------------------------------------------

def test_strict_resolve_uses_the_atomic_function(make_fake_supabase, fake_query):
    as_actor(STRICT_REVIEWER)
    table = fake_query(data=[{"id": 4}])
    fake = make_fake_supabase(escalations=table)
    fake.rpc = rpc_returning({"id": 4, "status": "approved"})
    with patch("app.api.escalations.get_supabase", return_value=fake):
        response = TestClient(app).patch("/escalations/4/resolve",
                                         json={"status": "approved", "resolved_by": "ignored"})
    assert response.status_code == 200
    assert fake.rpc.call_args.args[0] == "resolve_escalation_audited"
    assert fake.rpc.call_args.args[1]["p_resolved_by"] == "Sara"
    assert table.updates == []


def test_strict_resolve_cancels_the_change_when_the_audit_write_fails(make_fake_supabase, fake_query):
    as_actor(STRICT_REVIEWER)
    table = fake_query(data=[{"id": 4}])
    fake = make_fake_supabase(escalations=table)
    fake.rpc = MagicMock(side_effect=RuntimeError("audit insert failed"))
    with patch("app.api.escalations.get_supabase", return_value=fake):
        response = TestClient(app).patch("/escalations/4/resolve",
                                         json={"status": "approved", "resolved_by": "x"})
    assert response.status_code == 500
    assert "not applied" in response.json()["detail"]
    assert table.updates == []


def test_strict_resolve_of_a_missing_escalation_is_a_404(make_fake_supabase, fake_query):
    as_actor(STRICT_REVIEWER)
    fake = make_fake_supabase(escalations=fake_query(data=[]))
    fake.rpc = MagicMock(side_effect=RuntimeError("escalation_not_found"))
    with patch("app.api.escalations.get_supabase", return_value=fake):
        response = TestClient(app).patch("/escalations/99/resolve",
                                         json={"status": "approved", "resolved_by": "x"})
    assert response.status_code == 404


def test_normal_mode_resolve_is_unchanged(make_fake_supabase, fake_query):
    as_actor(NORMAL_REVIEWER)
    table = fake_query(data=[{"id": 4}])
    fake = make_fake_supabase(escalations=table, audit_log=fake_query())
    fake.rpc = MagicMock()
    with patch("app.api.escalations.get_supabase", return_value=fake):
        TestClient(app).patch("/escalations/4/resolve", json={"status": "approved", "resolved_by": "x"})
    fake.rpc.assert_not_called()
    assert table.updates[-1]["resolved_by"] == "Sara"


def test_strict_assign_uses_the_atomic_function(make_fake_supabase, fake_query):
    as_actor(STRICT_REVIEWER)
    fake = make_fake_supabase(memberships=fake_query(data=[{"id": 2}]), escalations=fake_query(data=[]))
    fake.rpc = rpc_returning({"id": 4, "assigned_to": "ali@example.com"})
    with patch("app.api.escalations.get_supabase", return_value=fake):
        response = TestClient(app).patch("/escalations/4/assign", json={"assignee_email": "Ali@Example.com"})
    assert response.status_code == 200
    assert fake.rpc.call_args.args[0] == "assign_escalation_audited"
    assert fake.rpc.call_args.args[1]["p_assignee"] == "ali@example.com"


# --- kill switch ------------------------------------------------------------

def test_strict_kill_switch_uses_the_atomic_function(make_fake_supabase, fake_query):
    as_actor(STRICT_OWNER)
    fake = make_fake_supabase(agent_kill_switches=fake_query())
    fake.rpc = rpc_returning({})
    with patch("app.api.killswitch.get_supabase", return_value=fake):
        response = TestClient(app).put("/agents/bot/kill-switch", json={"killed": True, "reason": "loop"})
    assert response.status_code == 200
    assert fake.rpc.call_args.args[0] == "set_kill_switch_audited"


def test_strict_kill_switch_cancels_when_the_audit_write_fails(make_fake_supabase, fake_query):
    as_actor(STRICT_OWNER)
    table = fake_query()
    fake = make_fake_supabase(agent_kill_switches=table)
    fake.rpc = MagicMock(side_effect=RuntimeError("down"))
    with patch("app.api.killswitch.get_supabase", return_value=fake):
        response = TestClient(app).put("/agents/bot/kill-switch", json={"killed": True, "reason": "x"})
    assert response.status_code == 500
    assert table.upserted is None


# --- members ----------------------------------------------------------------

def test_strict_add_member_uses_the_atomic_function(make_fake_supabase, fake_query):
    as_actor(STRICT_OWNER)
    table = fake_query(data=[])
    fake = make_fake_supabase(memberships=table)
    fake.rpc = rpc_returning({"id": 5, "email": "ali@example.com", "role": "reviewer",
                              "display_name": None, "user_id": None, "created_at": "2026-11-30T00:00:00Z"})
    with patch("app.api.members.get_supabase", return_value=fake):
        response = TestClient(app).post("/members", json={"email": "Ali@Example.com", "role": "reviewer"})
    assert response.status_code == 200
    assert fake.rpc.call_args.args[0] == "add_membership_audited"
    assert table.inserted is None


def test_strict_remove_member_uses_the_atomic_function(make_fake_supabase, fake_query):
    as_actor(STRICT_OWNER)
    fake = make_fake_supabase(memberships=fake_query(data=[{"id": 2, "role": "reviewer", "email": "a@x.com"}]))
    fake.rpc = rpc_returning({"id": 2})
    with patch("app.api.members.get_supabase", return_value=fake):
        response = TestClient(app).delete("/members/2")
    assert response.status_code == 200
    assert fake.rpc.call_args.args[0] == "remove_membership_audited"


# --- the owner's switch -----------------------------------------------------

def test_a_reviewer_cannot_change_strict_mode():
    as_actor(STRICT_REVIEWER)
    assert TestClient(app).put("/organizations/me/strict-audit", json={"enabled": False}).status_code == 403


def test_an_owner_turns_strict_mode_on_and_it_is_audited(make_fake_supabase, fake_query):
    as_actor(NORMAL_OWNER)
    orgs = fake_query()
    audit = fake_query()
    fake = make_fake_supabase(organizations=orgs, audit_log=audit)
    with patch("app.api.strict_audit.get_supabase", return_value=fake):
        response = TestClient(app).put("/organizations/me/strict-audit", json={"enabled": True})
    assert response.status_code == 200
    assert orgs.updates[-1] == {"strict_audit": True}
    assert audit.inserted["action"] == "organization.strict_audit_set"


def test_the_status_reflects_the_organization_setting():
    as_actor(STRICT_REVIEWER)
    assert TestClient(app).get("/organizations/me/strict-audit").json() == {"enabled": True}
    as_actor(NORMAL_REVIEWER)
    assert TestClient(app).get("/organizations/me/strict-audit").json() == {"enabled": False}