from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT_DIR / ".env", extra="ignore")

    APP_NAME: str = "LifeSciResearchAssistant"
    ENVIRONMENT: str = "development"

    NCBI_EMAIL: str = ""
    NCBI_TOOL: str = "LifeSciResearchAssistant"
    NCBI_API_KEY: str = ""
    OPENALEX_API_KEY: str = ""
    UNPAYWALL_EMAIL: str = ""

    OPENAI_API_KEY: str = ""
    OPENAI_MODEL_SIMPLE: str = "gpt-4.1-mini"
    OPENAI_MODEL_COMPLEX: str = "gpt-4.1"
    OPENAI_EMBEDDING_MODEL: str = "text-embedding-3-small"

    API_TOKEN: str = "change-me"
    CORS_ORIGINS: str = "http://localhost:5173"

    DATABASE_URL: str = f"sqlite:///{(ROOT_DIR / 'lifesci.db').as_posix()}"
    CHROMA_PERSIST_DIRECTORY: str = str(ROOT_DIR / "data" / "embeddings")
    PAPERS_DIR: str = str(ROOT_DIR / "data" / "papers")
    EXPORTS_DIR: str = str(ROOT_DIR / "exports")
    MAX_UPLOAD_MB: int = 25

    # Default budget values; editable at runtime via PUT /api/usage/budget
    MONTHLY_BUDGET_USD: float = 20
    PROJECT_BUDGET_USD: float = 5
    DAILY_TOKEN_LIMIT: int = 100000
    PER_REQUEST_TOKEN_LIMIT: int = 20000
    WARNING_THRESHOLD_PERCENT: int = 80
    HARD_STOP_THRESHOLD_PERCENT: int = 100


# USD per 1M tokens. Estimates only — update when provider pricing changes.
MODEL_PRICING = {
    "gpt-4.1": {"input": 2.00, "cached_input": 0.50, "output": 8.00},
    "gpt-4.1-mini": {"input": 0.40, "cached_input": 0.10, "output": 1.60},
    "gpt-4.1-nano": {"input": 0.10, "cached_input": 0.025, "output": 0.40},
    "gpt-4o": {"input": 2.50, "cached_input": 1.25, "output": 10.00},
    "gpt-4o-mini": {"input": 0.15, "cached_input": 0.075, "output": 0.60},
    "text-embedding-3-small": {"input": 0.02, "cached_input": 0.02, "output": 0.0},
    "text-embedding-3-large": {"input": 0.13, "cached_input": 0.13, "output": 0.0},
}


@lru_cache
def get_settings() -> Settings:
    return Settings()
