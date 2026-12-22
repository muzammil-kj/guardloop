from unittest.mock import MagicMock, patch

import pytest

from guardloop_sdk.client import GuardloopError
from guardloop_sdk.decisions import DecisionTimeout, fetch_decision, wait_for_decision


class FakeClient:
    base_url = "https://api.example.com"
    timeout = 10.0

    def _headers(self):
        return {"Authorization": "Bearer gl_live_test"}


def response(status, body=None):
    resp = MagicMock()
    resp.status_code = status
    resp.ok = 200 <= status < 300
    resp.json.return_value = body or {}
    return resp


def pending(id=7):
    return response(200, {"escalation_id": id, "status": "pending", "edited_output": None, "resolved_by": None})


def decided(status, edited=None, id=7):
    return response(200, {"escalation_id": id, "status": status, "edited_output": edited, "resolved_by": "Sara"})


class Clock:
    """A fake clock that moves forward only when we say so, so the tests never really wait."""

    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_a_pending_then_approved_decision_is_returned():
    sleeps = []
    with patch("guardloop_sdk.decisions.requests.get", side_effect=[pending(), pending(), decided("approved")]):
        decision = wait_for_decision(FakeClient(), 7, sleep=sleeps.append, clock=Clock())
    assert decision.approved and decision.done
    assert sleeps == [2.0, 2.0]


def test_an_approval_with_edits_carries_the_edited_output():
    with patch("guardloop_sdk.decisions.requests.get", return_value=decided("approved", edited="Refund $40")):
        decision = wait_for_decision(FakeClient(), 7, sleep=lambda s: None, clock=Clock())
    assert decision.edited_output == "Refund $40"


def test_a_rejection_is_done_but_not_approved():
    with patch("guardloop_sdk.decisions.requests.get", return_value=decided("rejected")):
        decision = wait_for_decision(FakeClient(), 7, sleep=lambda s: None, clock=Clock())
    assert decision.done and not decision.approved


def test_no_decision_within_the_timeout_raises_a_clear_error():
    clock = Clock()

    def sleep(seconds):
        clock.now += seconds

    with patch("guardloop_sdk.decisions.requests.get", return_value=pending()):
        with pytest.raises(DecisionTimeout) as exc:
            wait_for_decision(FakeClient(), 7, timeout=10, poll_interval=3, sleep=sleep, clock=clock)
    assert "within 10 seconds" in str(exc.value)
    assert issubclass(DecisionTimeout, GuardloopError)


def test_an_unknown_escalation_is_a_clear_error():
    with patch("guardloop_sdk.decisions.requests.get", return_value=response(404)):
        with pytest.raises(GuardloopError) as exc:
            fetch_decision(FakeClient(), 99)
    assert "not found" in str(exc.value)


def test_a_bad_key_is_a_clear_error():
    with patch("guardloop_sdk.decisions.requests.get", return_value=response(401)):
        with pytest.raises(GuardloopError):
            fetch_decision(FakeClient(), 7)


def test_a_network_failure_does_not_leak_the_host():
    import requests
    with patch("guardloop_sdk.decisions.requests.get", side_effect=requests.ConnectionError("secret-host down")):
        with pytest.raises(GuardloopError) as exc:
            fetch_decision(FakeClient(), 7)
    assert "secret-host" not in str(exc.value)


def test_the_escalation_id_is_put_in_the_path():
    with patch("guardloop_sdk.decisions.requests.get", return_value=decided("approved", id=12)) as get:
        fetch_decision(FakeClient(), 12)
    assert get.call_args.args[0] == "https://api.example.com/escalations/12/decision"