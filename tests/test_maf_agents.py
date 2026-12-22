"""Offline tests for orchestration.agents.run_json (stub OpenAI client, no network, no database writes)."""
import asyncio
from types import SimpleNamespace

import pytest
from openai.types.chat import ChatCompletion

from backend.orchestration import agents as A
from backend.orchestration import middleware as M
from backend.services import llm


class AuthenticationError(Exception):  # stands in for openai.AuthenticationError (matched by class name)
    pass


def _completion(content: str) -> ChatCompletion:
    return ChatCompletion.model_validate({
        "id": "c1", "object": "chat.completion", "created": 0, "model": "gpt-4.1-2025-04-14",
        "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": content}}],
        "usage": {"prompt_tokens": 50, "completion_tokens": 5, "total_tokens": 55}})


@pytest.fixture
def maf(monkeypatch):
    s = SimpleNamespace(rows=[], calls=[], built=0, reply='{"issues": []}', errors=[], allowed=(True, ""),
                        settings=SimpleNamespace(OPENAI_API_KEY="sk-test", OPENAI_MODEL_SIMPLE="gpt-4.1-mini",
                                                 OPENAI_MODEL_COMPLEX="gpt-4.1"))

    async def create(**kw):
        s.calls.append(kw)
        if s.errors:
            raise s.errors.pop(0)
        return _completion(s.reply)

    async def close():
        pass

    def client(api_key):
        s.built += 1
        return SimpleNamespace(base_url="http://stub", close=close,
                               chat=SimpleNamespace(completions=SimpleNamespace(create=create)))

    monkeypatch.setattr(A, "_openai_client", client)
    monkeypatch.setattr(A, "get_settings", lambda: s.settings)
    monkeypatch.setattr(M.usage, "record", lambda **f: s.rows.append(f))
    monkeypatch.setattr(M.usage, "check_budget", lambda project_id, tokens: s.allowed)
    monkeypatch.setattr(M, "audit", lambda *a, **k: None)
    monkeypatch.setattr(llm, "_disabled_reason", None)  # restored after each test
    s.run = lambda: asyncio.run(A.run_json("literature_review_critique", "Review Critic Agent", "Return JSON.", "draft",
                                           project_id="p1", complex_task=True, max_output_tokens=300))
    return s


def test_success_returns_parsed_json_with_llm_py_options(maf):
    assert maf.run() == {"issues": []}
    (call,) = maf.calls
    assert call["model"] == "gpt-4.1" and call["response_format"] == {"type": "json_object"}
    assert call["temperature"] == 0.2 and 300 in (call.get("max_tokens"), call.get("max_completion_tokens"))
    assert [(r["status"], r["attempt"], r["agent"]) for r in maf.rows] == [("success", 1, "Review Critic Agent")]


def test_invalid_json_returns_none(maf):
    maf.reply = "not json"
    assert maf.run() is None


def test_budget_block_returns_none_without_calling_model(maf):
    maf.allowed = (False, "Daily token limit reached")
    assert maf.run() is None
    assert maf.calls == [] and [r["status"] for r in maf.rows] == ["blocked_by_budget"]


def test_auth_error_disables_ai_for_both_paths(maf):
    maf.errors = [AuthenticationError("invalid key")]
    assert maf.run() is None
    assert llm._disabled_reason.startswith("AuthenticationError") and llm.status()["llm_enabled"] is False
    assert maf.run() is None and len(maf.calls) == 1  # second call never reaches the model


def test_transient_error_retried_once_and_each_attempt_logged(maf):
    maf.errors = [RuntimeError("timeout")]
    assert maf.run() == {"issues": []}
    assert [(r["status"], r["attempt"]) for r in maf.rows] == [("error", 1), ("success", 2)]
    assert maf.calls[1]["messages"] == maf.calls[0]["messages"]  # the retry does not resend the failed attempt's history


def test_no_api_key_skips_without_building_a_client(maf):
    maf.settings.OPENAI_API_KEY = ""
    assert maf.run() is None and maf.built == 0
