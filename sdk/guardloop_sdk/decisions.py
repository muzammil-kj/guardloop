"""
Waits for a human decision on an escalation, so an agent can pause until someone
approves or rejects it in Slack, Discord or the dashboard.

    from guardloop_sdk import GuardloopClient
    from guardloop_sdk.decisions import wait_for_decision

    client = GuardloopClient(api_key="gl_live_...")
    result = client.report(...)                       # or any call that returns escalation_id
    if result.escalation_id:
        decision = wait_for_decision(client, result.escalation_id, timeout=600)
        if decision.approved:
            output = decision.edited_output or original_output   # reviewer may have edited it
"""
import time
from dataclasses import dataclass
from typing import Callable, Optional

import requests

from guardloop_sdk.client import GuardloopError


class DecisionTimeout(GuardloopError):
    """No decision arrived before the timeout. The escalation is still pending on the server."""


@dataclass
class Decision:
    escalation_id: int
    status: str                      # "pending", "approved" or "rejected"
    edited_output: Optional[str] = None
    resolved_by: Optional[str] = None

    @property
    def done(self) -> bool:
        return self.status != "pending"

    @property
    def approved(self) -> bool:
        return self.status == "approved"


def fetch_decision(client, escalation_id: int) -> Decision:
    try:
        response = requests.get(
            f"{client.base_url}/escalations/{escalation_id}/decision",
            headers=client._headers(),
            timeout=client.timeout,
        )
    except requests.RequestException as exc:
        raise GuardloopError(f"Could not reach Guardloop: {type(exc).__name__}") from None
    if response.status_code == 401:
        raise GuardloopError("Guardloop rejected this API key (missing, invalid, or revoked).")
    if response.status_code == 404:
        raise GuardloopError(f"Escalation {escalation_id} was not found in this organization.")
    if not response.ok:
        raise GuardloopError(f"Guardloop returned an error: {response.status_code}")
    data = response.json()
    return Decision(
        escalation_id=data["escalation_id"],
        status=data["status"],
        edited_output=data.get("edited_output"),
        resolved_by=data.get("resolved_by"),
    )


def wait_for_decision(client, escalation_id: int, timeout: float = 300.0, poll_interval: float = 2.0,
                      sleep: Callable[[float], None] = time.sleep,
                      clock: Callable[[], float] = time.monotonic) -> Decision:
    """Polls until the escalation is approved or rejected, or raises DecisionTimeout."""
    deadline = clock() + timeout
    while True:
        decision = fetch_decision(client, escalation_id)
        if decision.done:
            return decision
        if clock() >= deadline:
            raise DecisionTimeout(f"No decision on escalation {escalation_id} within {timeout:g} seconds.")
        sleep(poll_interval)