import csv
import io
import json
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from backend.connectors import unpaywall
from backend.models.database import LiteratureReview, Paper, Project, ResearchGap, ResearchQuestion, get_db
from backend.rag import vector_store
from backend.security.audit import audit
from backend.services import citation_verifier, literature_review, llm, usage

router = APIRouter(prefix="/api", tags=["misc"])


class ReferenceIn(BaseModel):
    title: str | None = None
    authors: list[str] = []
    year: int | None = None
    journal: str | None = None
    doi: str | None = None
    pmid: str | None = None
    pmcid: str | None = None


class VerifyIn(BaseModel):
    references: list[ReferenceIn] | None = None
    review_id: str | None = None


class BudgetIn(BaseModel):
    monthly_budget_usd: float | None = Field(None, ge=0)
    project_budget_usd: float | None = Field(None, ge=0)
    daily_token_limit: int | None = Field(None, ge=0)
    per_request_token_limit: int | None = Field(None, ge=0)
    warning_threshold_percent: int | None = Field(None, ge=1, le=100)
    hard_stop_threshold_percent: int | None = Field(None, ge=1, le=1000)


@router.post("/citations/verify")
async def verify_citations(body: VerifyIn, db=Depends(get_db)):
    review = None
    if body.review_id:
        review = db.get(LiteratureReview, body.review_id)
        if not review:
            raise HTTPException(404, "Review not found")
        refs = review.references
    elif body.references:
        refs = [r.model_dump() for r in body.references]
    else:
        raise HTTPException(400, "Provide references or review_id")
    if review:
        result = await literature_review.verify_review(db, review)
        audit("citations_verified", review.project_id, review_id=review.id, status=result["overall_status"])
    else:
        result = await citation_verifier.verify(refs)
    return result


@router.get("/literature-reviews/{review_id}")
def get_review(review_id: str, db=Depends(get_db)):
    r = db.get(LiteratureReview, review_id)
    if not r:
        raise HTTPException(404, "Review not found")
    return literature_review.review_dict(r)


@router.get("/dashboard")
def dashboard(db=Depends(get_db)):
    latest = db.query(LiteratureReview).order_by(LiteratureReview.created_at.desc()).first()
    return {
        "project_count": db.query(Project).count(),
        "uploaded_paper_count": db.query(Paper).filter_by(origin="upload").count(),
        "search_result_count": db.query(Paper).filter(Paper.origin != "upload").count(),
        "potential_gap_count": db.query(ResearchGap).count(),
        "research_question_count": db.query(ResearchQuestion).count(),
        "literature_review_status": {"count": db.query(LiteratureReview).count(),
                                     "latest": {"id": latest.id, "title": latest.title, "project_id": latest.project_id,
                                                "verification_status": latest.verification_status,
                                                "created_at": latest.created_at} if latest else None},
        "system": {**llm.status(), "embedding_mode": vector_store.mode(), "unpaywall_enabled": unpaywall.enabled()},
    }


# ---------- AI usage meter ----------

def _filters(start: date | None = None, end: date | None = None, project_id: str | None = None, model: str | None = None,
             operation: str | None = None, provider: str | None = None) -> dict:
    return {"start": start, "end": end, "project_id": project_id, "model": model, "operation": operation, "provider": provider}


@router.get("/usage")
def usage_summary(f: dict = Depends(_filters), db=Depends(get_db)):
    return usage.summary(db, f)


@router.get("/usage/project/{project_id}")
def usage_project(project_id: str, f: dict = Depends(_filters), db=Depends(get_db)):
    f["project_id"] = project_id
    return {**usage.summary(db, f), "by_operation": usage.grouped(db, f, "operation")}


@router.get("/usage/daily")
def usage_daily(f: dict = Depends(_filters), db=Depends(get_db)):
    return usage.grouped(db, f, "day")


@router.get("/usage/monthly")
def usage_monthly(f: dict = Depends(_filters), db=Depends(get_db)):
    return usage.grouped(db, f, "month")


@router.get("/usage/by-operation")
def usage_by_operation(f: dict = Depends(_filters), db=Depends(get_db)):
    return usage.grouped(db, f, "operation")


@router.get("/usage/by-model")
def usage_by_model(f: dict = Depends(_filters), db=Depends(get_db)):
    return usage.grouped(db, f, "model")


@router.get("/usage/budget")
def get_budget(db=Depends(get_db)):
    return usage.budget_status(db)


@router.put("/usage/budget")
def put_budget(body: BudgetIn, db=Depends(get_db)):
    b = usage.get_budget(db)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(b, k, v)
    db.commit()
    audit("budget_updated", None, **body.model_dump(exclude_none=True))
    return usage.budget_status(db)


@router.get("/usage/logs")
def usage_logs(f: dict = Depends(_filters), format: str = Query("json", pattern="^(json|csv)$"), db=Depends(get_db)):
    rows = usage.logs(db, f)
    if format == "json":
        return Response(json.dumps(rows, default=str, indent=2), media_type="application/json",
                        headers={"Content-Disposition": 'attachment; filename="ai_usage.json"'})
    buf = io.StringIO()
    if rows:
        w = csv.DictWriter(buf, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="ai_usage.csv"'})
