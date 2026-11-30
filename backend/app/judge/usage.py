"""
Daily token cap for the judge.

Counts tokens, not dollars, because Google's prices change and differ by region.
Dollar estimates appear only when you set JUDGE_PRICE_INPUT_PER_MILLION and
JUDGE_PRICE_OUTPUT_PER_MILLION yourself, from Google's current pricing page.
"""
import os
from datetime import date

DEFAULT_LIMIT = 500_000


def _today() -> str:
    return str(date.today())


def usage_today(supabase, organization_id: str) -> dict:
    rows = (
        supabase.table("judge_usage")
        .select("prompt_tokens,output_tokens,calls")
        .eq("organization_id", organization_id)
        .eq("usage_date", _today())
        .execute().data
    )
    prompt = int(rows[0]["prompt_tokens"]) if rows else 0
    output = int(rows[0]["output_tokens"]) if rows else 0
    calls = int(rows[0]["calls"]) if rows else 0
    return {
        "prompt_tokens": prompt,
        "output_tokens": output,
        "total_tokens": prompt + output,
        "calls": calls,
        "estimated_cost_usd": estimate_cost(prompt, output),
    }


def daily_limit(supabase, organization_id: str):
    """The organization's daily token limit. None means no limit."""
    rows = (
        supabase.table("judge_settings")
        .select("daily_token_limit")
        .eq("organization_id", organization_id)
        .execute().data
    )
    if rows:
        value = rows[0].get("daily_token_limit")
        return None if value is None else int(value)
    return DEFAULT_LIMIT


def within_limit(used_tokens: int, limit) -> bool:
    return limit is None or used_tokens < limit


def estimate_cost(prompt_tokens: int, output_tokens: int):
    """Returns None until you set both prices. Prices are USD per million tokens."""
    try:
        price_in = float(os.getenv("JUDGE_PRICE_INPUT_PER_MILLION", "") or 0)
        price_out = float(os.getenv("JUDGE_PRICE_OUTPUT_PER_MILLION", "") or 0)
    except ValueError:
        return None
    if price_in <= 0 or price_out <= 0:
        return None
    return round((prompt_tokens * price_in + output_tokens * price_out) / 1_000_000, 6)


def record_usage(supabase, organization_id: str, prompt_tokens: int, output_tokens: int) -> None:
    supabase.rpc("add_judge_usage", {
        "p_org": organization_id,
        "p_prompt": int(prompt_tokens),
        "p_output": int(output_tokens),
    }).execute()