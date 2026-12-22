import pytest

from backend.orchestration import agents
from backend.services import llm


@pytest.fixture(autouse=True)
def no_real_openai(monkeypatch):
    """Tests must never reach the real API with the key from .env: both AI paths fail closed unless a test stubs them."""
    def refuse(*a, **k):
        raise RuntimeError("real OpenAI client requested in a test")

    monkeypatch.setattr(agents, "_openai_client", refuse)
    monkeypatch.setattr(llm, "_get_client", lambda: None)
