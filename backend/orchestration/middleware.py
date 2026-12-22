"""Microsoft Agent Framework chat middleware: the same budget enforcement and usage metering that services/llm.py
applies to direct OpenAI calls, applied to every model call an MAF agent makes. Non-streaming runs only."""
import time
import uuid

from agent_framework import ChatContext, ChatMiddleware

from backend.security.audit import audit
from backend.services import usage


class BudgetExceeded(Exception):
    """Raised instead of calling the model when a budget or token limit would be exceeded.
    Callers must treat it as "no AI result" and fall back to heuristics — never as an empty/approving answer."""


def _approx_tokens(context: ChatContext) -> int:
    # Pre-flight budget guard only; recorded usage always comes from the API response.
    opts = dict(context.options or {})  # agent instructions travel here, not in context.messages
    text = " ".join([opts.get("instructions") or "", *(m.text or "" for m in context.messages)])
    return len(text) // 4 + int(opts.get("max_tokens") or 0)


class UsageMeter(ChatMiddleware):
    """Run-level middleware, one instance per agent run:
    `await agent.run(prompt, middleware=[UsageMeter("literature_review_critique", "Review Critic Agent", model, project_id)])`

    `model` must be the configured model name (e.g. settings.OPENAI_MODEL_COMPLEX): MODEL_PRICING is keyed by it,
    while the API returns a dated name (gpt-4.1-mini-2025-04-14) that would price every call at $0.

    The agent's client must be built with `async_client=AsyncOpenAI(api_key=..., max_retries=0, timeout=90)` like llm.py:
    MAF's default client retries twice inside one metered call (unlogged attempts) and waits up to 600 s.
    """

    def __init__(self, operation: str, agent: str, model: str, project_id: str | None = None, attempt: int = 1):
        self.operation, self.agent, self.model, self.project_id, self.attempt = operation, agent, model, project_id, attempt

    def _record(self, request_id: str, **fields) -> None:
        usage.record(request_id=request_id, project_id=self.project_id, operation=self.operation, agent=self.agent,
                     provider="openai", attempt=self.attempt, **{"model": self.model, **fields})

    async def process(self, context: ChatContext, call_next) -> None:
        request_id = uuid.uuid4().hex
        allowed, reason = usage.check_budget(self.project_id, _approx_tokens(context))
        if not allowed:
            self._record(request_id, status="blocked_by_budget", error=reason)
            raise BudgetExceeded(reason)

        start = time.perf_counter()
        try:
            await call_next()
        except Exception as e:
            self._record(request_id, request_duration_ms=int((time.perf_counter() - start) * 1000),
                         status="error", error=str(e)[:500])
            raise
        ms = int((time.perf_counter() - start) * 1000)
        u = (context.result.usage_details if context.result else None) or {}
        inp, out = u.get("input_token_count") or 0, u.get("output_token_count") or 0
        cached, reasoning = u.get("cache_read_input_token_count") or 0, u.get("reasoning_output_token_count") or 0
        total = u.get("total_token_count") or inp + out
        self._record(request_id, model=getattr(context.result, "model", None) or self.model, input_tokens=inp,
                     cached_input_tokens=cached, output_tokens=out, reasoning_tokens=reasoning, total_tokens=total,
                     estimated_cost_usd=usage.estimate_cost(self.model, inp, cached, out),
                     request_duration_ms=ms, status="success")
        audit("ai_call", self.project_id, operation=self.operation, agent=self.agent, model=self.model, tokens=total)
