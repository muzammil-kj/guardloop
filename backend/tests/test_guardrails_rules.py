import pytest

from app.guardrails.rules import (
    MAX_MATCH_CHARS,
    RuleError,
    check_loop_rule,
    check_text_rule,
    decide,
    evaluate,
    loop_hash,
    validate_rule,
)


def rule(**overrides):
    base = {"id": 1, "name": "rule", "rule_type": "deny_regex", "params": {}, "action": "escalate"}
    base.update(overrides)
    return base


# --- validation -------------------------------------------------------------

def test_an_invalid_regex_is_rejected():
    with pytest.raises(RuleError):
        validate_rule("deny_regex", {"pattern": "("}, "block")


def test_an_empty_or_overlong_pattern_is_rejected():
    with pytest.raises(RuleError):
        validate_rule("deny_regex", {"pattern": ""}, "block")
    with pytest.raises(RuleError):
        validate_rule("deny_regex", {"pattern": "a" * 201}, "block")


def test_unknown_type_or_action_is_rejected():
    with pytest.raises(RuleError):
        validate_rule("sql_magic", {}, "block")
    with pytest.raises(RuleError):
        validate_rule("deny_regex", {"pattern": "x"}, "delete_everything")


def test_max_length_rejects_zero_and_booleans():
    with pytest.raises(RuleError):
        validate_rule("max_length", {"max_chars": 0}, "escalate")
    with pytest.raises(RuleError):
        validate_rule("max_length", {"max_chars": True}, "escalate")
    assert validate_rule("max_length", {"max_chars": 5}, "escalate")["params"] == {"max_chars": 5}


def test_json_keys_needs_at_least_one_rule_inside():
    with pytest.raises(RuleError):
        validate_rule("json_keys", {}, "escalate")


def test_loop_bounds_are_enforced():
    with pytest.raises(RuleError):
        validate_rule("loop", {"max_repeats": 1, "window_minutes": 10}, "block")
    with pytest.raises(RuleError):
        validate_rule("loop", {"max_repeats": 5, "window_minutes": 0}, "block")
    validate_rule("loop", {"max_repeats": 5, "window_minutes": 10}, "block")


# --- text rules -------------------------------------------------------------

def test_deny_regex_catches_a_forbidden_pattern():
    r = rule(rule_type="deny_regex", params={"pattern": r"DROP\s+TABLE"})
    assert check_text_rule(r, "please DROP TABLE users") is not None
    assert check_text_rule(r, "a normal answer") is None


def test_require_regex_catches_a_missing_pattern():
    r = rule(rule_type="require_regex", params={"pattern": r"^Hello"})
    assert check_text_rule(r, "hi there") is not None
    assert check_text_rule(r, "Hello there") is None


def test_max_length_catches_long_output():
    r = rule(rule_type="max_length", params={"max_chars": 10})
    assert check_text_rule(r, "x" * 11) is not None
    assert check_text_rule(r, "x" * 10) is None
    assert check_text_rule(r, None) is None


def test_json_keys_checks_structure_and_values():
    r = rule(rule_type="json_keys", params={"required": ["amount"], "allowed_values": {"status": ["ok"]}})
    assert "missing required keys" in check_text_rule(r, '{"x": 1}')
    assert "must be a JSON object" in check_text_rule(r, "[1, 2]")
    assert "not valid JSON" in check_text_rule(r, "nope")
    assert "not allowed" in check_text_rule(r, '{"amount": 5, "status": "bad"}')
    assert check_text_rule(r, '{"amount": 5, "status": "ok"}') is None


def test_regex_only_scans_the_match_window():
    """Documented limit: text past MAX_MATCH_CHARS is not scanned by regex rules."""
    r = rule(rule_type="deny_regex", params={"pattern": "FORBIDDEN"})
    text = "a" * MAX_MATCH_CHARS + "FORBIDDEN"
    assert check_text_rule(r, text) is None


# --- loop detection ---------------------------------------------------------

def test_loop_hash_ignores_case_and_spacing():
    assert loop_hash("answer", "Reset  my PASSWORD") == loop_hash("answer", "reset my password")


def test_loop_hash_separates_event_types():
    assert loop_hash("answer", "same input") != loop_hash("classification", "same input")


def test_loop_rule_triggers_once_the_limit_is_passed():
    r = rule(rule_type="loop", params={"max_repeats": 3, "window_minutes": 10}, action="block")
    assert check_loop_rule(r, 2) is None
    reason = check_loop_rule(r, 3)
    assert "4 times in 10 minutes" in reason


# --- combining ------------------------------------------------------------

def test_no_violations_means_no_status():
    assert decide([]) == {"status": None, "reasons": []}


def test_an_escalation_alone_escalates():
    r = rule(action="escalate")
    assert decide([(r, "bad")])["status"] == "escalated"


def test_a_block_overrides_an_escalation_in_either_order():
    escalate = rule(name="a", action="escalate")
    block = rule(name="b", action="block")
    assert decide([(escalate, "x"), (block, "y")])["status"] == "blocked"
    assert decide([(block, "y"), (escalate, "x")])["status"] == "blocked"


def test_evaluate_runs_text_and_loop_rules_together():
    rules = [
        rule(name="no drop", rule_type="deny_regex", params={"pattern": "DROP"}, action="block"),
        rule(name="loops", rule_type="loop", params={"max_repeats": 2, "window_minutes": 5}, action="escalate"),
    ]
    calls = []

    def count(window):
        calls.append(window)
        return 2

    result = evaluate(rules, "all clear", "input", "answer", count)
    assert calls == [5]
    assert result["status"] == "escalated"
    assert "loops" in result["reasons"][0]


def test_loop_rules_are_skipped_without_an_input():
    rules = [rule(rule_type="loop", params={"max_repeats": 2, "window_minutes": 5}, action="block")]

    def count(window):
        raise AssertionError("should not count without an input")

    assert evaluate(rules, "out", None, "answer", count)["status"] is None


# --- loading rules fails open -------------------------------------------------

class _Query:
    def __init__(self, rows):
        self._rows = rows

    def select(self, *args, **kwargs):
        return self

    def eq(self, *args, **kwargs):
        return self

    def execute(self):
        class Result:
            data = None
        result = Result()
        result.data = self._rows
        return result


class _Supabase:
    def __init__(self, rows=None, missing=False):
        self._rows = rows or []
        self._missing = missing

    def table(self, name):
        if self._missing:
            raise RuntimeError("relation guardrail_rules does not exist")
        return _Query(self._rows)


def test_a_missing_rules_table_fails_open():
    from app.guardrails.rules import load_rules
    assert load_rules(_Supabase(missing=True), "org-1", "bot") == []


def test_rules_for_other_agents_are_filtered_out():
    from app.guardrails.rules import load_rules
    rows = [
        {"id": 1, "agent_name": None, "rule_type": "deny_regex"},
        {"id": 2, "agent_name": "bot", "rule_type": "deny_regex"},
        {"id": 3, "agent_name": "someone-else", "rule_type": "deny_regex"},
    ]
    assert [r["id"] for r in load_rules(_Supabase(rows), "org-1", "bot")] == [1, 2]