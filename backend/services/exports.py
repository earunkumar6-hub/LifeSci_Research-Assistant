"""Export: literature_review.{pdf,docx,md}, references.json, evidence_matrix.csv, research_gaps.json, paper_analysis.json, bundle.zip."""
import csv
import io
import json
import re
import zipfile

from docx import Document
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from backend.models.database import LiteratureReview, Paper, Project, ResearchGap
from backend.services.evidence_engine import MATRIX_COLUMNS, matrix_rows
from backend.services.gap_engine import gap_dict

FILES = {
    "literature_review.pdf": "application/pdf",
    "literature_review.docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "literature_review.md": "text/markdown",
    "references.json": "application/json",
    "evidence_matrix.csv": "text/csv",
    "research_gaps.json": "application/json",
    "paper_analysis.json": "application/json",
    "bundle.zip": "application/zip",
}


def latest_review(db, project: Project) -> LiteratureReview | None:
    return db.query(LiteratureReview).filter_by(project_id=project.id).order_by(LiteratureReview.created_at.desc()).first()


_FONT_CANDIDATES = [  # regular, bold — TTFs with Greek/symbol coverage (core Helvetica is Latin-1 only)
    ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ("/Library/Fonts/Arial Unicode.ttf", "/Library/Fonts/Arial Unicode.ttf"),
]


def _unicode_font() -> tuple[str, str] | None:
    from pathlib import Path

    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.lib.fonts import addMapping
    if "UniSans" in pdfmetrics.getRegisteredFontNames():
        return "UniSans", "UniSans-Bold"
    for regular, bold in _FONT_CANDIDATES:
        if Path(regular).exists() and Path(bold).exists():
            pdfmetrics.registerFont(TTFont("UniSans", regular))
            pdfmetrics.registerFont(TTFont("UniSans-Bold", bold))
            addMapping("UniSans", 0, 0, "UniSans")
            addMapping("UniSans", 1, 0, "UniSans-Bold")
            addMapping("UniSans", 0, 1, "UniSans")  # no italic file needed; <i> falls back to regular
            addMapping("UniSans", 1, 1, "UniSans-Bold")
            return "UniSans", "UniSans-Bold"
    return None


def _inline_md_to_html(text: str) -> str:
    text = re.sub("[\u2010\u2011]", "-", text)  # hyphen variants missing from many fonts
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    return re.sub(r"\*(.+?)\*", r"<i>\1</i>", text)


def review_pdf(review: LiteratureReview) -> bytes:
    buf = io.BytesIO()
    styles = getSampleStyleSheet()
    fonts = _unicode_font()
    if fonts:
        for name in ("Title", "Heading1", "Heading2", "Heading3", "BodyText"):
            styles[name].fontName = fonts[1] if name != "BodyText" else fonts[0]
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=2 * cm, bottomMargin=2 * cm,
                            title=review.title)
    story = []
    level = {"# ": "Title", "## ": "Heading1", "### ": "Heading2", "#### ": "Heading3"}
    for line in review.content.splitlines():
        if not line.strip():
            story.append(Spacer(1, 4))
            continue
        for prefix, style in level.items():
            if line.startswith(prefix):
                story.append(Paragraph(_inline_md_to_html(line[len(prefix):]), styles[style]))
                break
        else:
            if line.startswith("- "):
                story.append(Paragraph(_inline_md_to_html(line[2:]), styles["BodyText"], bulletText="•"))
            else:
                story.append(Paragraph(_inline_md_to_html(line), styles["BodyText"]))
    doc.build(story)
    return buf.getvalue()


def _add_runs(par, text: str) -> None:
    for part in re.split(r"(\*\*.+?\*\*|\*.+?\*)", text):
        if part.startswith("**") and part.endswith("**"):
            par.add_run(part[2:-2]).bold = True
        elif part.startswith("*") and part.endswith("*") and len(part) > 1:
            par.add_run(part[1:-1]).italic = True
        elif part:
            par.add_run(part)


def review_docx(review: LiteratureReview) -> bytes:
    d = Document()
    for line in review.content.splitlines():
        if not line.strip():
            continue
        m = re.match(r"^(#{1,4}) (.*)", line)
        if m:
            d.add_heading(m.group(2), level=len(m.group(1)) - 1)
        elif line.startswith("- "):
            _add_runs(d.add_paragraph(style="List Bullet"), line[2:])
        else:
            _add_runs(d.add_paragraph(), line)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def evidence_csv(db, project: Project) -> bytes:
    papers = [p for p in db.query(Paper).filter_by(project_id=project.id).all() if (p.analysis or {}).get("extraction_method")]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=MATRIX_COLUMNS, extrasaction="ignore")
    w.writeheader()
    w.writerows(matrix_rows(db, papers))
    return buf.getvalue().encode("utf-8-sig")  # BOM so Excel opens UTF-8 correctly


def paper_analysis(db, project: Project) -> list[dict]:
    out = []
    for p in db.query(Paper).filter_by(project_id=project.id).all():
        if not (p.analysis or {}).get("extraction_method"):
            continue
        out.append({"id": p.id, "title": p.title, "authors": p.authors, "year": p.year, "journal": p.journal, "doi": p.doi,
                    "pmid": p.pmid, "pmcid": p.pmcid, "source": p.source, "origin": p.origin, "theme": p.theme,
                    "analysis": {k: v for k, v in (p.analysis or {}).items() if k not in ("ranking_signals",)}})
    return out


def build(db, project: Project, name: str) -> bytes:
    if name not in FILES:
        raise ValueError(f"Unknown export '{name}'. Options: {', '.join(FILES)}")
    review = latest_review(db, project)
    if name.startswith("literature_review") or name == "references.json":
        if not review:
            raise ValueError("Generate a literature review first.")
    if name == "literature_review.md":
        return review.content.encode()
    if name == "literature_review.pdf":
        return review_pdf(review)
    if name == "literature_review.docx":
        return review_docx(review)
    if name == "references.json":
        return json.dumps({"citation_style": review.citation_style, "verification_status": review.verification_status,
                           "references": review.references, "verification": review.verification_report}, indent=2, default=str).encode()
    if name == "evidence_matrix.csv":
        return evidence_csv(db, project)
    if name == "research_gaps.json":
        gaps = db.query(ResearchGap).filter_by(project_id=project.id).all()
        return json.dumps([gap_dict(db, g) for g in gaps], indent=2, default=str).encode()
    if name == "paper_analysis.json":
        return json.dumps(paper_analysis(db, project), indent=2, default=str).encode()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in FILES:
            if f == "bundle.zip":
                continue
            try:
                z.writestr(f, build(db, project, f))
            except ValueError:
                continue  # skip artefacts not generated yet
    return buf.getvalue()
