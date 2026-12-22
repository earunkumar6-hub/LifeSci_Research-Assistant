"""Offline tests for the MAF usage/budget middleware (stub OpenAI client, no network, no database writes)."""
import asyncio
from types import SimpleNamespace

import pytest
from agent_framework import Agent
from agent_framework.openai import OpenAIChatCompletionClient
from openai.types.chat import ChatCompletion

from backend.orchestration import middleware as M

COMPLETION = ChatCompletion.model_validate({
    "id": "c1", "object": "chat.completion", "created": 0, "model": "gpt-4.1-mini-2025-04-14",
    "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": '{"issues": []}'}}],
    "usage": {"prompt_tokens": 1200, "completion_tokens": 30, "total_tokens": 1230,
              "prompt_tokens_details": {"cached_tokens": 1024}, "completion_tokens_details": {"reasoning_tokens": 0}}})


@pytest.fixture
def maf(monkeypatch):
    s = SimpleNamespace(rows=[], calls=[], estimates=[], fail=False, allowed=(True, ""))

    async def create(**kw):
        s.calls.append(kw)
        if s.fail:
            raise RuntimeError("upstream 500")
        return COMPLETION

    monkeypatch.setattr(M.usage, "record", lambda **f: s.rows.append(f))
    monkeypatch.setattr(M.usage, "check_budget", lambda project_id, tokens: s.estimates.append(tokens) or s.allowed)
    monkeypatch.setattr(M, "audit", lambda *a, **k: None)
    stub = SimpleNamespace(base_url="http://stub", chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    agent = Agent(OpenAIChatCompletionClient(model="gpt-4.1-mini", async_client=stub), "I" * 400, name="Critic")

    def run(prompt="hi", **options):
        meter = M.UsageMeter("literature_review_critique", "Review Critic Agent", "gpt-4.1-mini", project_id="p1")
        return asyncio.run(agent.run(prompt, middleware=[meter], options=options or None))

    s.run = run
    return s


def test_success_records_tokens_priced_by_configured_model(maf):
    assert maf.run().text == '{"issues": []}'
    (row,) = maf.rows
    assert row["status"] == "success" and row["project_id"] == "p1" and row["agent"] == "Review Critic Agent"
    assert (row["input_tokens"], row["cached_input_tokens"], row["output_tokens"], row["total_tokens"]) == (1200, 1024, 30, 1230)
    # Logged under the returned (dated) name like llm.py, but priced with the configured name:
    # the dated name is not in MODEL_PRICING and would cost $0
    assert row["model"] == "gpt-4.1-mini-2025-04-14"
    assert row["estimated_cost_usd"] == M.usage.estimate_cost("gpt-4.1-mini", 1200, 1024, 30) > 0


def test_budget_block_raises_and_never_calls_model(maf):
    maf.allowed = (False, "Monthly AI budget reached")
    with pytest.raises(M.BudgetExceeded, match="Monthly AI budget reached"):
        maf.run()
    assert maf.calls == []
    assert [r["status"] for r in maf.rows] == ["blocked_by_budget"]


def test_api_error_is_recorded_and_reraised(maf):
    maf.fail = True
    with pytest.raises(Exception, match="upstream 500"):
        maf.run()
    assert [r["status"] for r in maf.rows] == ["error"] and "upstream 500" in maf.rows[0]["error"]


def test_budget_estimate_counts_instructions_prompt_and_max_tokens(maf):
    maf.run("P" * 800, max_tokens=500)
    # 400 chars of instructions + 800 of prompt ≈ 300 tokens, plus the 500 output tokens reserved
    (estimate,) = maf.estimates
    assert estimate >= 500 + 1200 // 4
