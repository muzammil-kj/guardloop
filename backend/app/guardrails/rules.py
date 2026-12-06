"""
Deterministic guardrails: exact checks that run before the LLM judge.

Rules are stored per organization (or per agent). Each rule either escalates the
decision to a human or blocks it. A block follows the same contract as a budget
block: the response status is "blocked", meaning the agent must stop.

Limits, on purpose:
- Regex checks read only the first MAX_MATCH_CHARS characters of an output.
- Python's regex engine has no timeout, so patterns must stay simple.
- These rules catch known patterns. They don't understand meaning.
"""
import hashlib
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

RULE_TYPES = ("deny_regex", "require_regex", "max_length", "json_keys", "loop")
ACTIONS = ("escalate", "block")
MAX_PATTERN_CHARS = 200
MAX_MATCH_CHARS = 4000
MAX_CHARS_LIMIT = 100_000
MAX_LOOP_REPEATS = 1000
MAX_WINDOW_MINUTES = 1440

logger = logging.getLogger("guardloop.guardrails")


class RuleError(ValueError):
    """A rule definition is invalid. The message is safe to show to the person who wrote it."""


def _is_int(value, low: int, high: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def validate_rule(rule_type, params, action) -> dict:
    if rule_type not in RULE_TYPES:
        raise RuleError(f"rule_type must be one of: {', '.join(RULE_TYPES)}.")
    if action not in ACTIONS:
        raise RuleError("action must be 'escalate' or 'block'.")
    if not isinstance(params, dict):
        raise RuleError("params must be a JSON object.")

    if rule_type in ("deny_regex", "require_regex"):
        pattern = params.get("pattern")
        if not isinstance(pattern, str) or not pattern or len(pattern) > MAX_PATTERN_CHARS:
            raise RuleError(f"pattern must be 1 to {MAX_PATTERN_CHARS} characters.")
        try:
            re.compile(pattern)
        except re.error:
            raise RuleError("pattern is not a valid regular expression.")

    elif rule_type == "max_length":
        if not _is_int(params.get("max_chars"), 1, MAX_CHARS_LIMIT):
            raise RuleError(f"max_chars must be a whole number from 1 to {MAX_CHARS_LIMIT}.")

    elif rule_type == "json_keys":
        required = params.get("required", [])
        allowed = params.get("allowed_values", {})
        if not isinstance(required, list) or not all(isinstance(k, str) for k in required):
            raise RuleError("required must be a list of key names.")
        if not isinstance(allowed, dict) or not all(
            isinstance(k, str) and isinstance(v, list) for k, v in allowed.items()
        ):
            raise RuleError("allowed_values must map key names to lists of values.")
        if not required and not allowed:
            raise RuleError("Give at least one required key or one allowed value.")

    elif rule_type == "loop":
        if not _is_int(params.get("max_repeats"), 2, MAX_LOOP_REPEATS):
            raise RuleError(f"max_repeats must be a whole number from 2 to {MAX_LOOP_REPEATS}.")
        if not _is_int(params.get("window_minutes"), 1, MAX_WINDOW_MINUTES):
            raise RuleError(f"window_minutes must be a whole number from 1 to {MAX_WINDOW_MINUTES}.")

    return {"rule_type": rule_type, "params": params, "action": action}


def check_text_rule(rule: dict, output_text: Optional[str]) -> Optional[str]:
    """The reason the output breaks this rule, or None if it passes."""
    kind = rule["rule_type"]
    params = rule.get("params") or {}
    full = output_text or ""
    sample = full[:MAX_MATCH_CHARS]

    if kind == "deny_regex":
        if re.search(params["pattern"], sample):
            return "Output matched a forbidden pattern."

    elif kind == "require_regex":
        if not re.search(params["pattern"], sample):
            return "Output did not match the required pattern."

    elif kind == "max_length":
        if len(full) > params["max_chars"]:
            return f"Output is longer than {params['max_chars']} characters."

    elif kind == "json_keys":
        try:
            data = json.loads(full)
        except ValueError:
            return "Output is not valid JSON."
        if not isinstance(data, dict):
            return "Output must be a JSON object."
        missing = [key for key in params.get("required", []) if key not in data]
        if missing:
            return f"Output is missing required keys: {', '.join(missing)}."
        for key, allowed in (params.get("allowed_values") or {}).items():
            if key in data and data[key] not in allowed:
                return f"Key '{key}' has a value that is not allowed."

    return None


def loop_hash(event_type: str, input_text: str) -> str:
    """Same event type and the same input (ignoring case and spacing) give the same hash."""
    normalised = " ".join((input_text or "").lower().split())
    return hashlib.sha256(f"{event_type}\n{normalised}".encode("utf-8")).hexdigest()


def check_loop_rule(rule: dict, previous_identical: int) -> Optional[str]:
    """previous_identical counts earlier identical inputs in the window, not including this one."""
    limit = rule["params"]["max_repeats"]
    if previous_identical >= limit:
        window = rule["params"]["window_minutes"]
        return f"The same input has been reported {previous_identical + 1} times in {window} minutes."
    return None


def decide(violations: list) -> dict:
    """Combines violations. Any block wins over any escalation."""
    status = None
    reasons = []
    for rule, reason in violations:
        reasons.append(f"{rule['name']}: {reason}")
        if rule["action"] == "block":
            status = "blocked"
        elif status is None:
            status = "escalated"
    return {"status": status, "reasons": reasons}


def evaluate(rules: list, output_text: Optional[str], input_text: Optional[str],
             event_type: str, count_previous: Callable[[int], int]) -> dict:
    """Runs every rule. count_previous(window_minutes) is only called for loop rules with an input."""
    violations = []
    for rule in rules:
        if rule["rule_type"] == "loop":
            if not input_text:
                continue
            reason = check_loop_rule(rule, count_previous(rule["params"]["window_minutes"]))
        else:
            reason = check_text_rule(rule, output_text)
        if reason:
            violations.append((rule, reason))
    return decide(violations)


def load_rules(supabase, organization_id: str, agent_name: str) -> list:
    """Enabled rules that apply to this agent: its own, plus organization-wide ones.
    If the rules can't be read, ingest carries on without them and the error is logged (fail open),
    so a missing table never stops agents from being recorded."""
    try:
        rows = (
            supabase.table("guardrail_rules").select("*")
            .eq("organization_id", organization_id)
            .eq("enabled", True)
            .execute().data
        )
    except Exception as exc:
        logger.error("Guardrail rules unreadable; continuing without them: %s", type(exc).__name__)
        return []
    return [row for row in rows if row.get("agent_name") in (None, agent_name)]


def count_previous_identical(supabase, organization_id: str, agent_name: str,
                             input_hash: str, window_minutes: int) -> int:
    since = (datetime.now(timezone.utc) - timedelta(minutes=window_minutes)).isoformat()
    rows = (
        supabase.table("agent_events").select("id")
        .eq("organization_id", organization_id)
        .eq("agent_name", agent_name)
        .eq("input_hash", input_hash)
        .gte("created_at", since)
        .execute().data
    )
    return len(rows)