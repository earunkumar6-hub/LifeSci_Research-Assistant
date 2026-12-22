import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from backend.config import get_settings
from backend.models.database import (Contradiction, LiteratureReview, Paper, PaperSimilarity, PipelineRun, Project,
                                     ResearchGap, ResearchQuestion, get_db)
from backend.orchestration import pipeline
from backend.rag import vector_store
from backend.security.audit import audit
from backend.services import evidence_engine, exports, gap_engine, literature_review, search_service

router = APIRouter(prefix="/api/projects", tags=["projects"])


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    research_topic: str = ""
    description: str = ""


class SearchIn(BaseModel):
    topic: str | None = None
    sources: list[str] | None = None
    year_from: int | None = None
    year_to: int | None = None
    study_type: list[str] | None = None
    journal: str | None = None
    author: str | None = None
    source_database: list[str] | None = None
    open_access_only: bool = False
    full_text_available: bool = False
    language: str | None = None
    limit_per_source: int = Field(15, ge=1, le=50)
    max_results: int = Field(60, ge=1, le=200)


class MatrixIn(BaseModel):
    paper_ids: list[str] | None = None
    limit: int = Field(30, ge=1, le=100)
    force: bool = False


class GapsIn(BaseModel):
    paper_ids: list[str] | None = None


class QuestionsIn(BaseModel):
    framework: str = Field("PICO", pattern="^(PICO|PECO|PICOT|SPIDER|Custom)$")
    gap_ids: list[str] | None = None


class ReviewIn(BaseModel):
    research_topic: str | None = None
    selected_papers: list[str] | None = None
    year_from: int | None = None
    year_to: int | None = None
    study_types: list[str] | None = None
    source_databases: list[str] | None = None
    open_access_only: bool = False
    full_text_only: bool = False
    desired_length: str = Field("medium", pattern="^(short|medium|long)$")
    citation_style: str = Field("Vancouver", pattern="^(Vancouver|APA|Harvard|AMA|IEEE)$")
    language: str = "English"


class PipelineIn(BaseModel):
    sources: list[str] | None = None
    year_from: int | None = None
    year_to: int | None = None
    framework: str = Field("PICO", pattern="^(PICO|PECO|PICOT|SPIDER|Custom)$")
    desired_length: str = Field("medium", pattern="^(short|medium|long)$")
    citation_style: str = Field("Vancouver", pattern="^(Vancouver|APA|Harvard|AMA|IEEE)$")
    language: str = "English"


def get_project(db, project_id: str) -> Project:
    p = db.get(Project, project_id)
    if not p:
        raise HTTPException(404, "Project not found")
    return p


def project_dict(db, p: Project) -> dict:
    return {"id": p.id, "name": p.name, "research_topic": p.research_topic, "description": p.description,
            "created_at": p.created_at, "updated_at": p.updated_at,
            "paper_count": db.query(Paper).filter_by(project_id=p.id).count(),
            "uploaded_count": db.query(Paper).filter_by(project_id=p.id, origin="upload").count(),
            "gap_count": db.query(ResearchGap).filter_by(project_id=p.id).count(),
            "question_count": db.query(ResearchQuestion).filter_by(project_id=p.id).count(),
            "review_count": db.query(LiteratureReview).filter_by(project_id=p.id).count(),
            "last_search": {k: (p.search_meta or {}).get(k) for k in ("searched_at", "after_filters", "sources")} if p.search_meta else None}


@router.post("")
def create_project(body: ProjectIn, db=Depends(get_db)):
    p = Project(**body.model_dump())
    db.add(p)
    db.commit()
    return project_dict(db, p)


@router.get("")
def list_projects(db=Depends(get_db)):
    return [project_dict(db, p) for p in db.query(Project).order_by(Project.created_at.desc()).all()]


@router.get("/{project_id}")
def read_project(project_id: str, db=Depends(get_db)):
    p = get_project(db, project_id)
    return {**project_dict(db, p), "search_meta": p.search_meta}


@router.delete("/{project_id}")
def delete_project(project_id: str, db=Depends(get_db)):
    p = get_project(db, project_id)
    if db.query(PipelineRun).filter_by(project_id=project_id, status="running").first():
        raise HTTPException(409, "A pipeline run is in progress for this project")
    paper_ids = [x.id for x in p.papers]
    db.query(PipelineRun).filter_by(project_id=p.id).delete()
    db.query(PaperSimilarity).filter(PaperSimilarity.source_paper_id.in_(paper_ids) | PaperSimilarity.target_paper_id.in_(paper_ids)).delete(synchronize_session=False)
    db.query(Contradiction).filter_by(project_id=p.id).delete()
    db.query(ResearchQuestion).filter_by(project_id=p.id).delete()
    db.delete(p)
    db.commit()
    vector_store.delete({"project_id": project_id})
    folder = Path(get_settings().PAPERS_DIR) / project_id
    if folder.is_dir() and folder.resolve().parent == Path(get_settings().PAPERS_DIR).resolve():
        shutil.rmtree(folder)
    audit("project_deleted", project_id, papers=len(paper_ids))
    return {"deleted": project_id}


@router.get("/{project_id}/papers")
def list_papers(project_id: str, db=Depends(get_db)):
    get_project(db, project_id)
    papers = db.query(Paper).filter_by(project_id=project_id).all()
    papers.sort(key=lambda p: (p.origin == "upload", p.relevance_score or 0), reverse=True)
    return [search_service.paper_summary(p) for p in papers]


@router.post("/{project_id}/search")
async def search(project_id: str, body: SearchIn, db=Depends(get_db)):
    p = get_project(db, project_id)
    topic = body.topic or p.research_topic
    if not topic:
        raise HTTPException(400, "A research topic is required")
    filters = body.model_dump(exclude={"topic", "sources", "limit_per_source", "max_results"}, exclude_none=True)
    return await search_service.run_search(db, p, topic, body.sources, filters, body.limit_per_source, body.max_results)


@router.post("/{project_id}/evidence-matrix")
async def evidence_matrix(project_id: str, body: MatrixIn, db=Depends(get_db)):
    p = get_project(db, project_id)
    if not db.query(Paper).filter_by(project_id=project_id).count():
        raise HTTPException(400, "No papers in project. Run a search or upload a paper first.")
    return await evidence_engine.build_matrix(db, p, body.paper_ids, body.limit, body.force)


@router.get("/{project_id}/evidence-matrix")
def get_matrix(project_id: str, db=Depends(get_db)):
    p = get_project(db, project_id)
    papers = [x for x in p.papers if (x.analysis or {}).get("extraction_method")]
    themes: dict[str, list[str]] = {}
    for x in papers:
        themes.setdefault(x.theme or "General", []).append(x.id)
    return {"columns": evidence_engine.MATRIX_COLUMNS, "rows": evidence_engine.matrix_rows(db, papers),
            "themes": [{"theme": t, "paper_ids": ids} for t, ids in themes.items()],
            "contradictions": [evidence_engine.contradiction_dict(db, c) for c in db.query(Contradiction).filter_by(project_id=project_id).all()]}


@router.get("/{project_id}/contradictions")
def contradictions(project_id: str, db=Depends(get_db)):
    get_project(db, project_id)
    return [evidence_engine.contradiction_dict(db, c) for c in db.query(Contradiction).filter_by(project_id=project_id).all()]


@router.post("/{project_id}/research-gaps")
def research_gaps(project_id: str, body: GapsIn, db=Depends(get_db)):
    p = get_project(db, project_id)
    try:
        return gap_engine.identify_gaps(db, p, body.paper_ids)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.get("/{project_id}/research-gaps")
def get_gaps(project_id: str, db=Depends(get_db)):
    get_project(db, project_id)
    return {"gaps": [gap_engine.gap_dict(db, g) for g in db.query(ResearchGap).filter_by(project_id=project_id).all()]}


@router.post("/{project_id}/research-questions")
def research_questions(project_id: str, body: QuestionsIn, db=Depends(get_db)):
    p = get_project(db, project_id)
    try:
        return gap_engine.generate_questions(db, p, body.framework, body.gap_ids)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.get("/{project_id}/research-questions")
def get_questions(project_id: str, db=Depends(get_db)):
    get_project(db, project_id)
    return [gap_engine.question_dict(q) for q in db.query(ResearchQuestion).filter_by(project_id=project_id).all()]


@router.post("/{project_id}/literature-review")
def generate_review(project_id: str, body: ReviewIn, db=Depends(get_db)):
    p = get_project(db, project_id)
    if body.research_topic:
        p.research_topic = body.research_topic
    try:
        r = literature_review.generate(db, p, body.model_dump(exclude_none=True))
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    audit("literature_review_generated", project_id, review_id=r.id, method=r.generation_method, sources=r.source_count)
    return literature_review.review_dict(r)


@router.get("/{project_id}/literature-reviews")
def list_reviews(project_id: str, db=Depends(get_db)):
    get_project(db, project_id)
    rows = db.query(LiteratureReview).filter_by(project_id=project_id).order_by(LiteratureReview.created_at.desc()).all()
    return [literature_review.review_dict(r) for r in rows]


@router.get("/{project_id}/export")
def export(project_id: str, file: str = "bundle.zip", db=Depends(get_db)):
    p = get_project(db, project_id)
    try:
        data = exports.build(db, p, file)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    audit("export", project_id, file=file)
    return Response(data, media_type=exports.FILES[file], headers={"Content-Disposition": f'attachment; filename="{file}"'})


@router.post("/{project_id}/pipeline")
def start_pipeline(project_id: str, body: PipelineIn, db=Depends(get_db)):
    p = get_project(db, project_id)
    if not p.research_topic:
        raise HTTPException(400, "Set a research topic for the project first")
    try:
        run = pipeline.start(project_id, body.model_dump(exclude_none=True))
    except pipeline.PipelineBusy as e:
        raise HTTPException(409, str(e)) from e
    return pipeline.run_dict(run)


@router.get("/{project_id}/pipeline")
def latest_pipeline(project_id: str, db=Depends(get_db)):
    get_project(db, project_id)
    run = db.query(PipelineRun).filter_by(project_id=project_id).order_by(PipelineRun.created_at.desc()).first()
    return pipeline.run_dict(run) if run else None
