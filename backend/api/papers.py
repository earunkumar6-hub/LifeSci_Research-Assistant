import asyncio

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from backend.connectors import crossref
from backend.models.database import Evidence, Paper, PaperSection, PaperSimilarity, Project, _id, get_db
from backend.rag import vector_store
from backend.security.audit import audit
from backend.security.files import paper_path, read_validated_pdf
from backend.services import paper_analyzer, search_service, similarity_engine

router = APIRouter(prefix="/api/papers", tags=["papers"])


class SimilarityIn(BaseModel):
    scope: str = Field("project", pattern="^(project|all)$")
    top_k: int = Field(10, ge=1, le=50)


class RelatedIn(BaseModel):
    sources: list[str] | None = None
    max_results: int = Field(30, ge=1, le=100)


def get_paper(db, paper_id: str) -> Paper:
    p = db.get(Paper, paper_id)
    if not p:
        raise HTTPException(404, "Paper not found")
    return p


@router.post("/upload")
async def upload(project_id: str = Form(...), file: UploadFile = File(...), db=Depends(get_db)):
    if not db.get(Project, project_id):
        raise HTTPException(404, "Project not found")
    data = await read_validated_pdf(file)
    pid = _id()
    path = paper_path(project_id, pid)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    try:
        ext = await asyncio.to_thread(paper_analyzer.extract_pdf, str(path))
    except ValueError as e:
        path.unlink(missing_ok=True)
        raise HTTPException(422, str(e)) from e
    m = ext["metadata"]
    paper = Paper(id=pid, project_id=project_id, origin="upload", source="Uploaded PDF", oa_status="uploaded",
                  full_text_path=str(path), title=m["title"] or file.filename, doi=m["doi"], pmid=m["pmid"], pmcid=m["pmcid"],
                  authors=m["authors"], year=m["year"], abstract=m["abstract"], keywords=m["keywords"], journal=m["journal"],
                  analysis={"page_count": ext["page_count"], "reference_count": len(ext["references"]), "references": ext["references"][:100]})
    # Enrich bibliographic metadata from Crossref: by DOI if printed in the PDF, else by strict title match
    try:
        rec = await crossref.lookup_doi(m["doi"]) if m["doi"] else (await crossref.match_title(paper.title) if paper.title else None)
    except Exception:  # noqa: BLE001
        rec = None
    if rec:
        paper.doi = paper.doi or rec.doi
        paper.title = rec.title or paper.title
        paper.authors = rec.authors or paper.authors
        paper.affiliations = rec.affiliations
        paper.journal = rec.journal or paper.journal
        paper.year = rec.year or paper.year
        paper.publication_type = rec.publication_type
        paper.analysis = {**paper.analysis, "metadata_verified_via": "Crossref"}
    db.add(paper)
    for s in ext["sections"]:
        db.add(PaperSection(paper_id=pid, section_type=s["section_type"], content=s["content"], page_number=s["page_number"]))
    db.commit()
    await asyncio.to_thread(paper_analyzer.index_paper, db, paper)
    audit("paper_uploaded", project_id, paper_id=pid, bytes=len(data))
    return {**paper_profile(db, paper), "sections_detected": [s["section_type"] for s in ext["sections"]]}


def paper_profile(db, p: Paper) -> dict:
    secs = db.query(PaperSection).filter_by(paper_id=p.id).all()
    sims = db.query(PaperSimilarity).filter_by(source_paper_id=p.id).order_by(PaperSimilarity.similarity_score.desc()).all()
    return {
        **search_service.paper_summary(p), "affiliations": p.affiliations or [],
        "analysis": {k: v for k, v in (p.analysis or {}).items() if k not in ("references",)},
        "references": (p.analysis or {}).get("references", []),
        "sections": [{"id": s.id, "section_type": s.section_type, "page_number": s.page_number, "chars": len(s.content or ""),
                      "preview": (s.content or "")[:300]} for s in secs],
        "evidence": [{"claim": e.claim, "evidence_text": e.evidence_text, "section": e.section, "confidence": e.confidence}
                     for e in db.query(Evidence).filter_by(paper_id=p.id).all()],
        "similar": [{"paper_id": s.target_paper_id, "similarity_score": s.similarity_score, "similarity_type": s.similarity_type,
                     "title": (db.get(Paper, s.target_paper_id) or Paper(title="")).title} for s in sims],
    }


@router.get("/{paper_id}")
def read_paper(paper_id: str, db=Depends(get_db)):
    return paper_profile(db, get_paper(db, paper_id))


@router.delete("/{paper_id}")
def delete_paper(paper_id: str, db=Depends(get_db)):
    p = get_paper(db, paper_id)
    db.query(PaperSimilarity).filter((PaperSimilarity.source_paper_id == paper_id) | (PaperSimilarity.target_paper_id == paper_id)).delete(synchronize_session=False)
    if p.origin == "upload":
        paper_path(p.project_id, p.id).unlink(missing_ok=True)
    project_id = p.project_id
    db.delete(p)
    db.commit()
    vector_store.delete({"paper_id": paper_id})
    audit("paper_deleted", project_id, paper_id=paper_id)
    return {"deleted": paper_id}


@router.post("/{paper_id}/analyze")
async def analyze(paper_id: str, db=Depends(get_db)):
    p = get_paper(db, paper_id)
    analysis = await asyncio.to_thread(paper_analyzer.analyze_paper, db, p)
    return {"paper_id": p.id, "analysis": analysis}


@router.post("/{paper_id}/similarity")
async def similarity(paper_id: str, body: SimilarityIn, db=Depends(get_db)):
    p = get_paper(db, paper_id)
    return await asyncio.to_thread(similarity_engine.find_similar, db, p, body.scope, body.top_k)


@router.post("/{paper_id}/related-search")
async def related_search(paper_id: str, body: RelatedIn, db=Depends(get_db)):
    """Uploaded-paper workflow: search related literature using the paper's own title/keywords."""
    p = get_paper(db, paper_id)
    project = db.get(Project, p.project_id)
    topic = " ".join((p.keywords or [])[:5]) or p.title
    if not topic:
        raise HTTPException(400, "Paper has no title or keywords to search with")
    result = await search_service.run_search(db, project, topic[:300], body.sources, {}, 10, body.max_results, related=True)
    return {"topic_used": topic, **result}
