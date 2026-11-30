from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.auth.actors import get_actor
from app.judge import usage
from app.judge.gemini import JudgeResult, judge_event
from app.judge.reviewer import review_pending
from app.judge.usage import DEFAULT_LIMIT, daily_limit, estimate_cost, record_usage, within_limit
from app.main import app

OWNER = {"id": "org-1", "actor_name": "Owner", "actor_type": "user", "actor_role": "owner"}
REVIEWER = {"id": "org-1", "actor_name": "Sara", "actor_type": "user", "actor_role": "reviewer"}


@pytest.fixture(autouse=True)
def clear_overrides():
    yield
    app.dependency_overrides.clear()


def test_an_organization_with_no_settings_gets_the_default_limit(make_fake_supabase, fake_query):
    fake = make_fake_supabase(judge_settings=fake_query(data=[]))
    assert daily_limit(fake, "org-1") == DEFAULT_LIMIT


def test_a_null_limit_means_no_limit(make_fake_supabase, fake_query):
    fake = make_fake_supabase(judge_settings=fake_query(data=[{"daily_token_limit": None}]))
    assert daily_limit(fake, "org-1") is None


def test_within_limit_stops_at_the_limit():
    assert within_limit(10, 20) is True
    assert within_limit(20, 20) is False
    assert within_limit(10**9, None) is True


def test_usage_today_adds_up_and_is_zero_with_no_row(make_fake_supabase, fake_query):
    fake = make_fake_supabase(judge_usage=fake_query(data=[]))
    assert usage.usage_today(fake, "org-1")["total_tokens"] == 0
    fake = make_fake_supabase(judge_usage=fake_query(data=[
        {"prompt_tokens": 300, "output_tokens": 70, "calls": 4}]))
    today = usage.usage_today(fake, "org-1")
    assert today["total_tokens"] == 370
    assert today["calls"] == 4


def test_no_dollar_estimate_until_both_prices_are_set(monkeypatch):
    monkeypatch.delenv("JUDGE_PRICE_INPUT_PER_MILLION", raising=False)
    monkeypatch.delenv("JUDGE_PRICE_OUTPUT_PER_MILLION", raising=False)
    assert estimate_cost(1_000_000, 1_000_000) is None


def test_dollar_estimate_uses_the_prices_you_set(monkeypatch):
    monkeypatch.setenv("JUDGE_PRICE_INPUT_PER_MILLION", "0.30")
    monkeypatch.setenv("JUDGE_PRICE_OUTPUT_PER_MILLION", "1.50")
    assert estimate_cost(1_000_000, 1_000_000) == 1.8


def test_a_non_numeric_price_is_ignored(monkeypatch):
    monkeypatch.setenv("JUDGE_PRICE_INPUT_PER_MILLION", "cheap")
    monkeypatch.setenv("JUDGE_PRICE_OUTPUT_PER_MILLION", "1.5")
    assert estimate_cost(1000, 1000) is None


def test_usage_is_recorded_with_the_atomic_function():
    supabase = MagicMock()
    record_usage(supabase, "org-1", 120, 42)
    supabase.rpc.assert_called_with("add_judge_usage",
                                    {"p_org": "org-1", "p_prompt": 120, "p_output": 42})


def test_gemini_reports_tokens_including_thinking():
    payload = {
        "candidates": [{"content": {"parts": [{"text": '{"verdict":"agree","score":0.9,"reason":"ok"}'}]}}],
        "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 30, "thoughtsTokenCount": 12},
    }
    resp = MagicMock(status_code=200, ok=True)
    resp.json.return_value = payload
    with patch("app.judge.gemini.settings", SimpleNamespace(gemini_api_key="k", judge_model="m")), \
         patch("app.judge.gemini.requests.post", return_value=resp):
        result = judge_event({"agent_name": "a", "event_type": "e", "input_summary": "x", "output_summary": "y"})
    assert result.prompt_tokens == 120
    assert result.output_tokens == 42


def test_an_organization_over_its_cap_is_not_judged(make_fake_supabase, fake_query):
    row = {"id": 7, "organization_id": "org-1", "input_summary": "x", "output_summary": "y",
           "judge_attempts": 0}
    events = fake_query(data=[row])
    fake = make_fake_supabase(
        agent_events=events,
        judge_usage=fake_query(data=[{"prompt_tokens": 100, "output_tokens": 0, "calls": 1}]),
        judge_settings=fake_query(data=[{"daily_token_limit": 50}]),
    )
    judge = MagicMock()
    stats = review_pending(fake, organization_id="org-1", judge=judge)
    judge.assert_not_called()
    assert stats["capped"] == 1
    assert events.updates[-1]["judge_status"] == "pending"


def test_usage_is_recorded_after_a_successful_judgement(make_fake_supabase, fake_query):
    row = {"id": 8, "organization_id": "org-1", "input_summary": "x", "output_summary": "y",
           "judge_attempts": 0}
    fake = make_fake_supabase(
        agent_events=fake_query(data=[row]),
        escalations=fake_query(data=[]),
        judge_usage=fake_query(data=[]),
        judge_settings=fake_query(data=[]),
    )
    fake.rpc = MagicMock()
    judge = MagicMock(return_value=JudgeResult("agree", 0.9, "ok", prompt_tokens=120, output_tokens=42))
    review_pending(fake, organization_id="org-1", judge=judge)
    fake.rpc.assert_called_with("add_judge_usage", {"p_org": "org-1", "p_prompt": 120, "p_output": 42})


def test_a_missing_usage_table_fails_open_and_judging_continues(make_fake_supabase, fake_query):
    row = {"id": 9, "organization_id": "org-1", "input_summary": "x", "output_summary": "y",
           "judge_attempts": 0}
    fake = make_fake_supabase(agent_events=fake_query(data=[row]), escalations=fake_query(data=[]))
    judge = MagicMock(return_value=JudgeResult("agree", 0.9, "ok"))
    stats = review_pending(fake, organization_id="org-1", judge=judge)
    judge.assert_called_once()
    assert stats["reviewed"] == 1


def test_reviewers_can_read_usage_but_not_change_the_limit(make_fake_supabase, fake_query):
    app.dependency_overrides[get_actor] = lambda: REVIEWER
    fake = make_fake_supabase(judge_usage=fake_query(data=[]), judge_settings=fake_query(data=[]))
    with patch("app.api.judge_usage.get_supabase", return_value=fake):
        client = TestClient(app)
        assert client.get("/judge/usage").status_code == 200
        assert client.put("/judge/daily-limit", json={"daily_token_limit": 1000}).status_code == 403


def test_an_owner_sets_the_limit_and_it_is_audited(make_fake_supabase, fake_query):
    app.dependency_overrides[get_actor] = lambda: OWNER
    settings_table = fake_query()
    audit = fake_query()
    fake = make_fake_supabase(judge_settings=settings_table, audit_log=audit)
    with patch("app.api.judge_usage.get_supabase", return_value=fake):
        response = TestClient(app).put("/judge/daily-limit", json={"daily_token_limit": 1000})
    assert response.status_code == 200
    assert settings_table.upserted["daily_token_limit"] == 1000
    assert audit.inserted["action"] == "judge.daily_limit_set"


def test_a_zero_limit_is_rejected():
    app.dependency_overrides[get_actor] = lambda: OWNER
    assert TestClient(app).put("/judge/daily-limit", json={"daily_token_limit": 0}).status_code == 422