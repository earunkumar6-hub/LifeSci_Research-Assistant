"""OpenAI access with usage metering. Every function returns None on any failure so callers fall back to heuristics."""
import json
import logging
import time
import uuid

from backend.config import get_settings
from backend.security.audit import audit
from backend.services import usage

log = logging.getLogger(__name__)
_client = None
_disabled_reason: str | None = None


def _get_client():
    global _client
    key = get_settings().OPENAI_API_KEY
    if not key or _disabled_reason:
        return None
    if _client is None:
        from openai import OpenAI
        _client = OpenAI(api_key=key, max_retries=0, timeout=90)
    return _client


def status() -> dict:
    s = get_settings()
    enabled = bool(s.OPENAI_API_KEY) and _disabled_reason is None
    return {"llm_enabled": enabled,
            "disabled_reason": None if enabled else (_disabled_reason or "OPENAI_API_KEY not set"),
            "models": {"simple": s.OPENAI_MODEL_SIMPLE, "complex": s.OPENAI_MODEL_COMPLEX}}


def _approx_tokens(text: str) -> int:
    # Pre-flight budget guard only; recorded usage always comes from the API response.
    return len(text) // 4


def llm_json(operation: str, agent: str, system: str, user: str, project_id: str | None = None,
             complex_task: bool = False, max_output_tokens: int = 2000) -> dict | None:
    """Stable instructions go in `system` (first) so repeated calls benefit from prompt caching."""
    global _disabled_reason
    client = _get_client()
    if client is None:
        return None
    settings = get_settings()
    model = settings.OPENAI_MODEL_COMPLEX if complex_task else settings.OPENAI_MODEL_SIMPLE
    allowed, reason = usage.check_budget(project_id, _approx_tokens(system + user) + max_output_tokens)
    if not allowed:
        log.warning("AI call %s skipped: %s", operation, reason)
        usage.record(request_id=uuid.uuid4().hex, project_id=project_id, operation=operation, agent=agent,
                     provider="openai", model=model, status="blocked_by_budget", error=reason)
        return None

    request_id = uuid.uuid4().hex
    for attempt in (1, 2):
        start = time.perf_counter()
        try:
            resp = client.chat.completions.create(
                model=model,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                response_format={"type": "json_object"},
                max_completion_tokens=max_output_tokens,
                temperature=0.2,
            )
            ms = int((time.perf_counter() - start) * 1000)
            u = resp.usage
            cached = getattr(getattr(u, "prompt_tokens_details", None), "cached_tokens", 0) or 0
            reasoning = getattr(getattr(u, "completion_tokens_details", None), "reasoning_tokens", 0) or 0
            usage.record(request_id=request_id, project_id=project_id, operation=operation, agent=agent,
                         provider="openai", model=resp.model or model, input_tokens=u.prompt_tokens,
                         cached_input_tokens=cached, output_tokens=u.completion_tokens, reasoning_tokens=reasoning,
                         total_tokens=u.total_tokens,
                         estimated_cost_usd=usage.estimate_cost(model, u.prompt_tokens, cached, u.completion_tokens),
                         request_duration_ms=ms, attempt=attempt, status="success")
            audit("ai_call", project_id, operation=operation, agent=agent, model=model, tokens=u.total_tokens)
            _disabled_reason = None
            return json.loads(resp.choices[0].message.content or "{}")
        except Exception as e:  # noqa: BLE001 - any failure means heuristic fallback
            ms = int((time.perf_counter() - start) * 1000)
            usage.record(request_id=request_id, project_id=project_id, operation=operation, agent=agent,
                         provider="openai", model=model, request_duration_ms=ms, attempt=attempt,
                         status="error", error=str(e)[:500])
            log.warning("AI call %s failed (attempt %s): %s", operation, attempt, e)
            name = type(e).__name__
            if name in ("AuthenticationError", "PermissionDeniedError", "NotFoundError"):
                # Bad key/model: stop calling until restart. Error class only — /api/health is public and the
                # provider message can echo part of the key; the full error is in the usage log.
                _disabled_reason = f"{name} — check OPENAI_API_KEY / model names, then restart"
                return None
            if name == "BadRequestError":
                return None
    return None


def embed(texts: list[str], operation: str = "embedding", project_id: str | None = None) -> list[list[float]] | None:
    client = _get_client()
    if client is None or not texts:
        return None
    model = get_settings().OPENAI_EMBEDDING_MODEL
    texts = [t[:8000] for t in texts]
    allowed, _ = usage.check_budget(project_id, sum(_approx_tokens(t) for t in texts) // max(len(texts), 1))
    if not allowed:
        return None
    start = time.perf_counter()
    try:
        resp = client.embeddings.create(model=model, input=texts)
        tokens = resp.usage.total_tokens
        usage.record(request_id=uuid.uuid4().hex, project_id=project_id, operation=operation, agent="Similarity Agent",
                     provider="openai", model=model, input_tokens=tokens, total_tokens=tokens,
                     estimated_cost_usd=usage.estimate_cost(model, tokens, 0, 0),
                     request_duration_ms=int((time.perf_counter() - start) * 1000), status="success")
        return [d.embedding for d in resp.data]
    except Exception as e:  # noqa: BLE001
        usage.record(request_id=uuid.uuid4().hex, project_id=project_id, operation=operation, agent="Similarity Agent",
                     provider="openai", model=model, status="error", error=str(e)[:500],
                     request_duration_ms=int((time.perf_counter() - start) * 1000))
        log.warning("Embedding failed: %s", e)
        return None
