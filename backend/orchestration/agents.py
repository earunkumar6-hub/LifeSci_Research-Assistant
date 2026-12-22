"""Microsoft Agent Framework agents. `run_json` is a drop-in for llm.llm_json — same arguments, returns a dict or None
and never raises — so callers keep their heuristic fallbacks. Prompts and guardrails stay in the service modules."""
import json
import logging

from agent_framework import Agent
from agent_framework.openai import OpenAIChatCompletionClient
from openai import AsyncOpenAI

from backend.config import get_settings
from backend.orchestration.middleware import BudgetExceeded, UsageMeter
from backend.services import llm

log = logging.getLogger(__name__)
_DISABLING_ERRORS = {"AuthenticationError", "PermissionDeniedError", "NotFoundError"}


def _openai_client(api_key: str) -> AsyncOpenAI:
    # Same policy as llm.py: no hidden SDK retries (each attempt is metered separately), 90 s timeout
    return AsyncOpenAI(api_key=api_key, max_retries=0, timeout=90)


def _error_names(e: BaseException | None) -> list[str]:
    """MAF wraps provider errors in ChatClientException; the OpenAI error class sits further down the chain."""
    names = []
    while e is not None and len(names) < 10:
        names.append(type(e).__name__)
        e = e.__cause__ or e.__context__
    return names


async def run_json(operation: str, agent: str, system: str, user: str, project_id: str | None = None,
                   complex_task: bool = False, max_output_tokens: int = 2000) -> dict | None:
    settings = get_settings()
    if not settings.OPENAI_API_KEY or llm._disabled_reason:  # one shared "bad key" switch with llm.py
        return None
    model = settings.OPENAI_MODEL_COMPLEX if complex_task else settings.OPENAI_MODEL_SIMPLE
    options = {"response_format": {"type": "json_object"}, "max_tokens": max_output_tokens, "temperature": 0.2}
    # A fresh client per call: an AsyncOpenAI reused across separate event loops fails with "Event loop is closed"
    openai_client = _openai_client(settings.OPENAI_API_KEY)
    try:
        maf_agent = Agent(OpenAIChatCompletionClient(model=model, async_client=openai_client), system, name=agent)
        for attempt in (1, 2):
            try:
                response = await maf_agent.run(user, options=options,
                                               middleware=[UsageMeter(operation, agent, model, project_id, attempt)])
            except BudgetExceeded as e:
                log.warning("AI call %s skipped: %s", operation, e)
                return None
            except Exception as e:  # noqa: BLE001 - any failure means heuristic fallback
                names = _error_names(e)
                log.warning("AI call %s failed (attempt %s): %s", operation, attempt, " <- ".join(names))
                disabling = _DISABLING_ERRORS.intersection(names)
                if disabling:
                    # Error class only — /api/health is public; the full error is in the usage log
                    llm._disabled_reason = f"{disabling.pop()} — check OPENAI_API_KEY / model names, then restart"
                    return None
                if "BadRequestError" in names:
                    return None
                continue
            try:
                out = json.loads(response.text or "")
            except ValueError:
                log.warning("AI call %s returned invalid JSON", operation)
                return None
            return out if isinstance(out, dict) else None
        return None
    finally:
        await openai_client.close()
