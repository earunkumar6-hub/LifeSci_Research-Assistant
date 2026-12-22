import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, Column, DateTime, Float, ForeignKey, Integer, String, Text, create_engine
from sqlalchemy.orm import declarative_base, relationship, sessionmaker

from backend.config import get_settings

settings = get_settings()
engine = create_engine(settings.DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
Base = declarative_base()


def _id() -> str:
    return uuid.uuid4().hex


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Project(Base):
    __tablename__ = "projects"
    id = Column(String, primary_key=True, default=_id)
    name = Column(String, nullable=False)
    research_topic = Column(Text, default="")
    description = Column(Text, default="")
    search_meta = Column(JSON, default=dict)  # last search: queries, sources, filters, counts
    created_at = Column(DateTime, default=_now)
    updated_at = Column(DateTime, default=_now, onupdate=_now)

    papers = relationship("Paper", back_populates="project", cascade="all, delete-orphan")
    gaps = relationship("ResearchGap", cascade="all, delete-orphan")
    reviews = relationship("LiteratureReview", cascade="all, delete-orphan")


class Paper(Base):
    __tablename__ = "papers"
    id = Column(String, primary_key=True, default=_id)
    project_id = Column(String, ForeignKey("projects.id"), index=True)
    title = Column(Text, default="")
    doi = Column(String, index=True)
    pmid = Column(String, index=True)
    pmcid = Column(String)
    authors = Column(JSON, default=list)
    affiliations = Column(JSON, default=list)
    journal = Column(String)
    year = Column(Integer)
    abstract = Column(Text)
    keywords = Column(JSON, default=list)
    publication_type = Column(String)
    study_type = Column(String)
    population = Column(Text)
    methodology = Column(Text)
    dataset = Column(Text)
    full_text_path = Column(String)
    source = Column(String)  # comma-joined when merged across providers
    oa_status = Column(String)
    oa_url = Column(String)
    url = Column(String)
    origin = Column(String, default="search")  # search | upload
    relevance_score = Column(Float)
    analysis = Column(JSON, default=dict)  # scientific_fields + extraction method
    theme = Column(String)
    created_at = Column(DateTime, default=_now)
    updated_at = Column(DateTime, default=_now, onupdate=_now)

    project = relationship("Project", back_populates="papers")
    sections = relationship("PaperSection", cascade="all, delete-orphan")
    evidence = relationship("Evidence", cascade="all, delete-orphan")


class PaperSection(Base):
    __tablename__ = "paper_sections"
    id = Column(String, primary_key=True, default=_id)
    paper_id = Column(String, ForeignKey("papers.id"), index=True)
    section_type = Column(String)
    content = Column(Text)
    page_number = Column(Integer)
    embedding_id = Column(String)


class PaperSimilarity(Base):
    __tablename__ = "paper_similarity"
    id = Column(String, primary_key=True, default=_id)
    source_paper_id = Column(String, ForeignKey("papers.id", ondelete="CASCADE"), index=True)
    target_paper_id = Column(String, ForeignKey("papers.id", ondelete="CASCADE"))
    similarity_score = Column(Float)
    similarity_type = Column(String)
    matched_sections = Column(JSON, default=list)
    shared_topics = Column(JSON, default=list)
    shared_methods = Column(JSON, default=list)
    explanation = Column(Text)
    created_at = Column(DateTime, default=_now)


class Evidence(Base):
    __tablename__ = "evidence"
    id = Column(String, primary_key=True, default=_id)
    paper_id = Column(String, ForeignKey("papers.id"), index=True)
    claim = Column(Text)
    evidence_text = Column(Text)
    section = Column(String)
    source = Column(String)
    citation_id = Column(String)
    confidence = Column(Float)


class ResearchGap(Base):
    __tablename__ = "research_gaps"
    id = Column(String, primary_key=True, default=_id)
    project_id = Column(String, ForeignKey("projects.id"), index=True)
    gap = Column(Text)
    gap_type = Column(String)
    description = Column(Text)
    evidence = Column(JSON, default=list)
    supporting_papers = Column(JSON, default=list)
    contradicting_papers = Column(JSON, default=list)
    confidence = Column(String)
    research_area = Column(String)
    search_coverage = Column(Text)
    limitations = Column(Text)
    created_at = Column(DateTime, default=_now)

    questions = relationship("ResearchQuestion", cascade="all, delete-orphan")


class ResearchQuestion(Base):
    __tablename__ = "research_questions"
    id = Column(String, primary_key=True, default=_id)
    gap_id = Column(String, ForeignKey("research_gaps.id"), index=True)
    project_id = Column(String, index=True)
    question = Column(Text)
    framework = Column(String)
    supporting_evidence = Column(JSON, default=dict)  # rationale, supporting_papers, methodology, ...
    status = Column(String, default="draft")
    created_at = Column(DateTime, default=_now)


class Contradiction(Base):
    __tablename__ = "contradictions"
    id = Column(String, primary_key=True, default=_id)
    project_id = Column(String, ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    paper_a_id = Column(String)
    paper_b_id = Column(String)
    topic = Column(Text)
    finding_a = Column(Text)
    finding_b = Column(Text)
    comparison = Column(JSON, default=dict)  # population/methods/outcome match flags
    classification = Column(String)  # potential_contradiction | context_difference
    explanation = Column(Text)
    created_at = Column(DateTime, default=_now)


class LiteratureReview(Base):
    __tablename__ = "literature_reviews"
    id = Column(String, primary_key=True, default=_id)
    project_id = Column(String, ForeignKey("projects.id"), index=True)
    title = Column(Text)
    topic = Column(Text)
    methodology = Column(JSON, default=dict)
    content = Column(Text)  # markdown
    references = Column(JSON, default=list)
    citation_style = Column(String)
    source_count = Column(Integer)
    verification_status = Column(String, default="unverified")
    verification_report = Column(JSON, default=list)
    generation_method = Column(String)
    created_at = Column(DateTime, default=_now)


class AIUsageLog(Base):
    __tablename__ = "ai_usage_logs"
    id = Column(String, primary_key=True, default=_id)
    request_id = Column(String, index=True)
    project_id = Column(String, index=True)
    user_id = Column(String, default="local")
    operation = Column(String, index=True)
    agent = Column(String)
    provider = Column(String)
    model = Column(String)
    input_tokens = Column(Integer, default=0)
    cached_input_tokens = Column(Integer, default=0)
    output_tokens = Column(Integer, default=0)
    reasoning_tokens = Column(Integer, default=0)
    total_tokens = Column(Integer, default=0)
    estimated_cost_usd = Column(Float, default=0.0)
    request_duration_ms = Column(Integer)
    attempt = Column(Integer, default=1)
    status = Column(String)
    error = Column(Text)
    created_at = Column(DateTime, default=_now, index=True)


class Budget(Base):
    __tablename__ = "budget"
    id = Column(Integer, primary_key=True, default=1)
    monthly_budget_usd = Column(Float)
    project_budget_usd = Column(Float)
    daily_token_limit = Column(Integer)
    per_request_token_limit = Column(Integer)
    warning_threshold_percent = Column(Integer)
    hard_stop_threshold_percent = Column(Integer)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id = Column(String, primary_key=True, default=_id)
    action = Column(String)
    project_id = Column(String)
    detail = Column(JSON, default=dict)
    created_at = Column(DateTime, default=_now)


class PipelineRun(Base):
    __tablename__ = "pipeline_runs"
    id = Column(String, primary_key=True, default=_id)
    project_id = Column(String, ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    status = Column(String, default="running")  # running | completed | failed | interrupted
    current_step = Column(String)
    steps = Column(JSON, default=list)  # [{name, status, summary, error, started_at, finished_at}]
    params = Column(JSON, default=dict)
    review_id = Column(String)
    error = Column(Text)
    created_at = Column(DateTime, default=_now)
    finished_at = Column(DateTime)


def init_db() -> None:
    Base.metadata.create_all(engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
