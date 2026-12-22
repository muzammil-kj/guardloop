from unittest.mock import MagicMock

from app.interactions.decide import apply_resolution, decide_from_chat

ORG = {"id": "org-1", "strict_audit": False}


class Table:
    """A tiny chainable fake: select/eq return self, execute returns scripted data, writes are recorded."""

    def __init__(self, data=None):
        self.data = data if data is not None else []
        self.updates = []
        self.inserted = None

    def select(self, *a, **k):
        return self

    def eq(self, *a, **k):
        return self

    def update(self, payload):
        self.updates.append(payload)
        self._mode = "update"
        return self

    def insert(self, row):
        self.inserted = row
        self._mode = "insert"
        return self

    def execute(self):
        result = MagicMock()
        result.data = self.data if getattr(self, "_mode", None) != "update" else (self.data or [{"id": 1}])
        return result


class Supabase:
    def __init__(self, **tables):
        self.tables = tables

    def table(self, name):
        return self.tables[name]


def fake(escalation_status="pending", channels=None, org=None):
    escalations = Table(data=[{"id": 5, "status": escalation_status, "organization_id": "org-1"}])
    organizations = Table(data=[org or ORG])
    alert_channels = Table(data=channels or [])
    audit = Table()
    return Supabase(escalations=escalations, organizations=organizations,
                    alert_channels=alert_channels, audit_log=audit), escalations, audit


APPROVED_CHANNEL = [{"channel_type": "slack", "enabled": True, "allowed_approver_ids": ["U1"]}]


def test_an_authorised_click_resolves_the_escalation_as_a_chat_decision():
    supabase, escalations, audit = fake(channels=APPROVED_CHANNEL)
    message = decide_from_chat(supabase, "slack", "U1", "approve", 5, "Slack: sara")
    assert message == "Review #5 approved by Slack: sara."
    assert escalations.updates[-1]["status"] == "approved"
    assert escalations.updates[-1]["resolved_by"] == "Slack: sara"
    assert audit.inserted["actor_type"] == "chat"
    assert audit.inserted["action"] == "escalation.approved"


def test_an_unauthorised_user_changes_nothing():
    supabase, escalations, audit = fake(channels=APPROVED_CHANNEL)
    message = decide_from_chat(supabase, "slack", "U2", "approve", 5, "Slack: intruder")
    assert "not on the approver list" in message
    assert escalations.updates == []
    assert audit.inserted is None


def test_a_click_on_an_already_decided_review_says_so():
    supabase, escalations, _ = fake(escalation_status="rejected", channels=APPROVED_CHANNEL)
    assert decide_from_chat(supabase, "slack", "U1", "approve", 5, "x") == "Review #5 is already rejected."
    assert escalations.updates == []


def test_a_reject_click_records_a_rejection():
    supabase, escalations, audit = fake(channels=APPROVED_CHANNEL)
    message = decide_from_chat(supabase, "slack", "U1", "reject", 5, "Slack: sara")
    assert message == "Review #5 rejected by Slack: sara."
    assert audit.inserted["action"] == "escalation.rejected"


def test_strict_mode_uses_the_atomic_function_for_chat_decisions():
    org = {"id": "org-1", "strict_audit": True}
    supabase, escalations, _ = fake(channels=APPROVED_CHANNEL, org=org)
    supabase.rpc = MagicMock(return_value=MagicMock(execute=MagicMock(return_value=MagicMock(data={"id": 5}))))
    decide_from_chat(supabase, "slack", "U1", "approve", 5, "Slack: sara")
    assert supabase.rpc.call_args.args[0] == "resolve_escalation_audited"
    assert escalations.updates == []


def test_a_missing_review_is_reported_politely():
    supabase, _, _ = fake(channels=APPROVED_CHANNEL)
    supabase.tables["escalations"].data = []
    assert decide_from_chat(supabase, "slack", "U1", "approve", 9, "x") == "Review #9 no longer exists."


def test_apply_resolution_refuses_an_escalation_from_another_organization():
    supabase, escalations, _ = fake()
    escalations.execute = lambda: MagicMock(data=[])
    try:
        apply_resolution(supabase, ORG, 5, "approved", "x", "chat")
    except LookupError:
        return
    raise AssertionError("expected LookupError")