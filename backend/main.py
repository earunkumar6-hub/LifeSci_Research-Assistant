import logging

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.api import misc, papers, projects
from backend.config import get_settings
from backend.connectors import unpaywall
from backend.models.database import init_db
from backend.orchestration import pipeline
from backend.rag import vector_store
from backend.security.auth import require_token
from backend.services import llm

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO lines print full URLs, including api_key params
settings = get_settings()
init_db()
pipeline.mark_interrupted()  # no resume: runs cut off by a restart are closed, not left blocking

app = FastAPI(title="LifeSci Research Assistant", version="1.0-MVP",
              description="Non-commercial AI research assistant. Outputs require human review; "
                          "similarity scores are not plagiarism percentages.")
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in settings.CORS_ORIGINS.split(",")],
                   allow_methods=["*"], allow_headers=["*"])

for r in (projects.router, papers.router, misc.router):
    app.include_router(r, dependencies=[Depends(require_token)])


@app.get("/api/health")
def health():
    return {"status": "ok", "app": settings.APP_NAME, "environment": settings.ENVIRONMENT,
            **llm.status(), "embedding_mode": vector_store.mode(), "unpaywall_enabled": unpaywall.enabled(),
            "default_api_token_in_use": settings.API_TOKEN == "change-me"}
