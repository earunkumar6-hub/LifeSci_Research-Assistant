import pymupdf

from backend.services.paper_analyzer import extract_pdf

BODY = "Body text sentence about stealth polymer nanocarriers for drug delivery."


def _wiley_style_pdf(path):
    """Heading numbers on their own line, introduction titled "Main", references numbered "1 . "."""
    doc = pymupdf.open()
    page = doc.new_page()
    y = 50
    def line(text, bold=False):
        nonlocal y
        page.insert_text((50, y), text, fontname="hebo" if bold else "helv", fontsize=10 if bold else 9)
        y += 14
    line("ABSTRACT", bold=True)
    line("Short abstract of the study.")
    line("1", bold=True)
    line("Main", bold=True)
    for _ in range(6):
        line(BODY)
    line("5", bold=True)
    line("Methods", bold=True)
    line("5.1", bold=True)
    line("Materials", bold=True)
    for _ in range(4):
        line(BODY)
    line("References", bold=True)
    line("1 . L. Zhang and A. Eisenberg, Multiple Morphologies of Crew-Cut Aggregates, Science 268 (1995).")
    line("2 . S. Jain and F. S. Bates, On the Origins of Morphological Complexity, Science 300 (2003).")
    line("3 . J. S. Suk, Q. Xu and N. Kim, PEGylation as a Strategy for Drug Delivery, ADDR 99 (2016).")
    doc.save(path)


def test_wiley_layout_sections_and_references(tmp_path):
    pdf = tmp_path / "wiley.pdf"
    _wiley_style_pdf(str(pdf))
    ext = extract_pdf(str(pdf))
    kinds = [s["section_type"] for s in ext["sections"]]
    assert kinds == ["abstract", "introduction", "methods", "references"]  # no stray 3-char methods section
    assert ext["metadata"]["abstract"] == "Short abstract of the study."  # stops at "Main", no trailing "1"
    assert len(ext["references"]) == 3
    assert ext["references"][1].startswith("2 . S. Jain")


def test_analyze_keeps_upload_references(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from backend.models.database import Base, Paper, Project
    from backend.services import paper_analyzer as PA

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine, expire_on_commit=False)()
    db.add(Project(id="p1", name="P", research_topic="t"))
    paper = Paper(id="u1", project_id="p1", title="T", origin="upload", source="Uploaded PDF", abstract="A.",
                  analysis={"page_count": 15, "reference_count": 2, "references": ["1 . A", "2 . B"]})
    db.add(paper)
    db.commit()
    monkeypatch.setattr(PA, "analyze_text", lambda *a: ({"objective": "x"}, "heuristic"))
    monkeypatch.setattr(PA, "index_paper", lambda *a: None)
    PA.analyze_paper(db, paper)
    assert paper.analysis["references"] == ["1 . A", "2 . B"] and paper.analysis["page_count"] == 15
    assert paper.analysis["objective"] == "x"


def test_running_headers_and_footers_removed(tmp_path):
    doc = pymupdf.open()
    for n in range(1, 5):
        page = doc.new_page()  # 595 x 842
        page.insert_text((50, 60), "Results", fontname="hebo", fontsize=10)
        for i in range(8):
            page.insert_text((50, 100 + 14 * i), BODY, fontname="helv", fontsize=9)
        page.insert_text((50, 300), "TABLE 1", fontname="helv", fontsize=9)  # repeats, but in the body: kept
        page.insert_text((450, 820), f"Journal X, 2026 {n} of 4", fontname="helv", fontsize=8)  # footer
        page.insert_text((585, 100), f"2198{n}, Downloaded from https://example.org", fontname="helv", fontsize=6, rotate=90)
    pdf = tmp_path / "footers.pdf"
    doc.save(str(pdf))
    text = " ".join(s["content"] for s in extract_pdf(str(pdf))["sections"])
    assert "Journal X" not in text and "Downloaded from" not in text
    assert text.count("TABLE 1") == 4 and text.count(BODY) == 32
