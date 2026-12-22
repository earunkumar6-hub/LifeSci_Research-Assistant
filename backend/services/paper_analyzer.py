"""Paper Analysis Agent: PDF extraction (PyMuPDF), section detection, metadata and scientific-field extraction."""
import re
from collections import Counter

import pymupdf

from backend.models.database import Paper, PaperSection
from backend.rag import vector_store
from backend.services import llm
from backend.utils import text as T

SECTION_PATTERNS = [
    ("abstract", r"abstract|summary"),
    ("introduction", r"introduction|background|main"),  # Wiley titles the introduction "Main"
    ("methods", r"(materials? and |experimental )?methods?|methodology|materials|experimental( section| procedures)?|study design|patients and methods"),
    ("results", r"results?( and discussion)?|findings"),
    ("discussion", r"discussion"),
    ("conclusion", r"conclusions?|concluding remarks"),
    ("references", r"references|bibliography|literature cited"),
    ("supplementary_information", r"supplementary( information| materials?| data)?|supporting information|appendix"),
]
SCIENTIFIC_FIELDS = ["research_question", "objective", "hypothesis", "study_design", "population", "sample_size",
                     "model_organism", "cell_line", "intervention", "exposure", "control", "dataset", "methodology",
                     "assays", "outcomes", "key_findings", "limitations", "conclusion", "future_work"]
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>]+)", re.I)
MAX_CHUNK = 1500
MARGIN = 0.08  # outer page band (fraction of width/height) where running headers/footers sit


def _heading_type(line: str) -> str | None:
    clean = re.sub(r"^\s*(\d+(\.\d+)*\.?|[IVX]+\.)\s*", "", line).strip().rstrip(":").strip()
    if not clean or len(clean) > 60:
        return None
    for kind, pat in SECTION_PATTERNS:
        if re.fullmatch(pat, clean, re.I):
            return kind
    return None


def _byline_authors(lines: list[str]) -> list[str]:
    """Parse the author byline that follows the title (stops at affiliations / abstract)."""
    buf = []
    for line in lines:
        if re.match(r"^\s*[\d*†‡]*\s*(department|universit|institute|abstract|school|hospital|college|laborator|e-?mail)|.*@", line, re.I):
            break
        buf.append(line)
    text = re.sub(r"[\d*†‡§¶#]+", "", " ".join(buf))
    names = [n.strip(" .") for n in re.split(r",|;|\band\b|&", text)]
    name_re = re.compile(r"^[A-Z][\w'\-]*\.?(\s+[A-Z][\w'\-]*\.?){1,4}$")
    return [n for n in names if name_re.match(n)][:50]


def extract_pdf(path: str) -> dict:
    """Validate + extract text, pages, headings, sections, references and bibliographic metadata."""
    try:
        doc = pymupdf.open(path)
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"Invalid or corrupted PDF: {e}") from e
    if doc.is_encrypted:
        raise ValueError("Encrypted PDFs are not supported")
    pages, spans = [], []
    for pno, page in enumerate(doc, start=1):
        pages.append(page.get_text())
        w, h = page.rect.width, page.rect.height
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                txt = "".join(s["text"] for s in line["spans"]).strip()
                if txt:
                    size = max(s["size"] for s in line["spans"])
                    bold = any("bold" in s["font"].lower() or s["flags"] & 16 for s in line["spans"])
                    x0, y0, x1, y1 = line["bbox"]
                    margin = y1 < h * MARGIN or y0 > h * (1 - MARGIN) or x1 < w * MARGIN or x0 > w * (1 - MARGIN)
                    spans.append({"text": txt, "size": size, "bold": bold, "page": pno, "margin": margin})
    meta = doc.metadata or {}
    # Running headers/footers (page numbers, journal line, publisher download notice): the same margin line,
    # digits ignored, on at least half of the pages
    if len(pages) >= 3:
        key = lambda s: re.sub(r"\d+", "#", s["text"].lower())  # noqa: E731
        repeats = Counter(k for k, _ in {(key(s), s["page"]) for s in spans if s["margin"]})
        spans = [s for s in spans if not (s["margin"] and repeats[key(s)] >= len(pages) / 2)]
    doc.close()
    full = "\n".join(pages)
    if len(full.strip()) < 200:
        raise ValueError("No extractable text found (scanned PDFs require OCR, which is not supported)")

    body_size = Counter(round(s["size"]) for s in spans).most_common(1)[0][0]
    # Section segmentation: a heading is a short line matching a known section name.
    sections, current, buf, page_of = [], "front_matter", [], 1
    for s in spans:
        kind = _heading_type(s["text"])
        numbered = bool(re.match(r"^\s*(\d+(\.\d+)*\.?|[IVX]+\.)\s+", s["text"]))
        starts_cap = s["text"].lstrip("0123456789.IVX ")[:1].isupper()
        is_heading = kind and starts_cap and (s["bold"] or round(s["size"]) > body_size or s["text"].isupper() or numbered)
        if is_heading:
            if buf and re.fullmatch(r"\d+(\.\d+)*\.?|[IVX]+\.", buf[-1]):
                buf.pop()  # heading number printed on its own line ("5" / "Methods")
            if buf:
                sections.append({"section_type": current, "content": " ".join(buf), "page_number": page_of})
            current, buf, page_of = kind, [], s["page"]
        else:
            buf.append(s["text"])
    if buf:
        sections.append({"section_type": current, "content": " ".join(buf), "page_number": page_of})
    for sec in sections:
        sec["content"] = re.sub(r"(\w)-\s+(\w)", r"\1\2", re.sub(r"\s+", " ", sec["content"])).strip()

    # Title: largest text on page 1 (ignoring tiny lines), falling back to PDF metadata.
    p1 = [s for s in spans if s["page"] == 1 and len(s["text"]) > 3]
    title = meta.get("title") or ""
    authors: list[str] = []
    if p1:
        top = max(s["size"] for s in p1)
        title_idx = [i for i, s in enumerate(p1) if abs(s["size"] - top) < 0.5]
        cand = " ".join(p1[i]["text"] for i in title_idx)
        if 10 < len(cand) < 300:
            title = cand
            authors = _byline_authors([s["text"] for s in p1[title_idx[-1] + 1: title_idx[-1] + 8]])
    if not authors:
        authors = [a.strip() for a in re.split(r",|;| and ", meta.get("author") or "")
                   if a.strip() and not re.search(r"administrator|admin|user|owner|microsoft|author", a, re.I)]
    first_page = pages[0] if pages else ""
    doi = DOI_RE.search(first_page) or DOI_RE.search(full)
    pmid = re.search(r"PMID:?\s*(\d{6,9})", full)
    pmcid = re.search(r"\b(PMC\d{5,9})\b", full)
    kw = re.search(r"Key\s?words?\s*[:\-â€”]\s*(.+)", full, re.I)
    year = Counter(re.findall(r"\b(19[5-9]\d|20[0-4]\d)\b", first_page)).most_common(1)
    abstract = next((s["content"] for s in sections if s["section_type"] == "abstract"), None)
    if abstract:
        # Papers without an "Introduction" heading run on past the abstract: stop at the keywords line, else cap by sentences
        kw_at = re.search(r"\bKey\s?words?\s*[:\-—]", abstract, re.I)
        if kw_at and kw_at.start() > 200:
            abstract = abstract[:kw_at.start()].strip()
        elif len(abstract) > 3000:
            kept = []
            for sent in T.sentences(abstract):
                if sum(len(k) for k in kept) + len(sent) > 2500:
                    break
                kept.append(sent)
            abstract = " ".join(kept) or abstract[:2500]
    if not abstract:
        front = next((s["content"] for s in sections if s["section_type"] == "front_matter"), "")
        abstract = front[-2000:] if front else None
    refs = next((s["content"] for s in sections if s["section_type"] == "references"), "")
    references = [r.strip() for r in re.split(r"\s(?=(?:\[\d{1,3}\]|\(\d{1,3}\)|\d{1,3}\s?\.)\s+[A-Z])", refs) if len(r.strip()) > 30][:300]

    return {
        "page_count": len(pages),
        "sections": sections,
        "references": references,
        "metadata": {
            "title": title.strip(),
            "authors": authors,
            "doi": doi.group(1).rstrip(".,;)").lower() if doi else None,
            "pmid": pmid.group(1) if pmid else None,
            "pmcid": pmcid.group(1) if pmcid else None,
            "year": int(year[0][0]) if year else None,
            "abstract": abstract[:5000] if abstract else None,
            "keywords": [k.strip() for k in re.split(r"[;,Â·â€¢]", kw.group(1))[:12] if k.strip()] if kw else [],
            "journal": meta.get("subject") or None,
        },
    }


def chunk_sections(paper: Paper, sections: list[PaperSection]) -> list[dict]:
    """Section-aware chunks with metadata paper_id / section / page / chunk_id."""
    chunks = []
    if paper.abstract:
        chunks.append({"id": f"{paper.id}:abstract:0", "text": f"{paper.title}. {paper.abstract}", "paper_id": paper.id,
                       "project_id": paper.project_id, "section": "abstract", "page": 1, "kind": "abstract"})
    for sec in sections:
        if sec.section_type in ("references", "front_matter", "abstract") or not sec.content:
            continue
        buf, i = "", 0
        for sent in T.sentences(sec.content) or [sec.content]:
            if len(buf) + len(sent) > MAX_CHUNK and buf:
                chunks.append({"id": f"{paper.id}:{sec.section_type}:{sec.id[:6]}:{i}", "text": buf, "paper_id": paper.id,
                               "project_id": paper.project_id, "section": sec.section_type, "page": sec.page_number, "kind": "section"})
                buf, i = "", i + 1
            buf = f"{buf} {sent}".strip()
        if buf:
            chunks.append({"id": f"{paper.id}:{sec.section_type}:{sec.id[:6]}:{i}", "text": buf, "paper_id": paper.id,
                           "project_id": paper.project_id, "section": sec.section_type, "page": sec.page_number, "kind": "section"})
    a = paper.analysis or {}
    if a.get("research_question") or a.get("objective"):
        chunks.append({"id": f"{paper.id}:rq", "text": a.get("research_question") or a.get("objective"), "paper_id": paper.id,
                       "project_id": paper.project_id, "section": "research_question", "kind": "research_question"})
    if a.get("methodology"):
        chunks.append({"id": f"{paper.id}:methods_summary", "text": a["methodology"], "paper_id": paper.id,
                       "project_id": paper.project_id, "section": "methodology", "kind": "methodology"})
    return chunks


def index_paper(db, paper: Paper) -> None:
    sections = db.query(PaperSection).filter_by(paper_id=paper.id).all()
    chunks = chunk_sections(paper, sections)
    vector_store.add_chunks(chunks, paper.project_id)
    for sec in sections:
        sec.embedding_id = next((c["id"] for c in chunks if c["id"].startswith(f"{paper.id}:{sec.section_type}:{sec.id[:6]}")), None)
    db.commit()


# ---------- scientific-field extraction ----------

CITED_RE = re.compile(r"[a-z)]\.?\s?\d{1,3}(,\s?\d{1,3})+|[a-z]\.\d{1,3}(?=\s|$)|\[\d+(,\s?\d+)*\]|\(\d{1,3}(,\s?\d{1,3})*\)")
OWN_WORK_RE = r"\b(we|our|this study|the present study|here|in this work)\b"


def _pick(sents: list[str], pattern: str, n: int = 2, own: bool = False) -> str | None:
    """Pick sentences matching pattern; skip sentences citing other work; optionally prefer the authors' own statements."""
    hits = [s for s in sents if re.search(pattern, s, re.I) and not CITED_RE.search(s)]
    if own:
        hits = sorted(hits, key=lambda s: not re.search(OWN_WORK_RE, s, re.I))
    return " ".join(hits[:n]) or None


def heuristic_fields(text_by_section: dict[str, str]) -> dict:
    allt = " ".join(text_by_section.values())
    sents = T.sentences(allt)
    abstract = text_by_section.get("abstract") or allt[:3000]
    methods = text_by_section.get("methods") or allt
    results = text_by_section.get("results") or abstract
    concl = text_by_section.get("conclusion") or text_by_section.get("discussion") or abstract
    focus = f"{abstract} {text_by_section.get('methods', '')}"  # population/model: the study's own subjects, not background
    n = re.findall(r"\b[nN]\s?=\s?(\d[\d,]*)|(\d[\d,]{1,6})\s+(?:patients|participants|subjects|mice|rats|samples|individuals|women|men|children)", allt)
    sizes = [int((a or b).replace(",", "")) for a, b in n if (a or b).replace(",", "").isdigit()]
    orgs = T.find_terms(focus, T.ORGANISMS)
    cells = sorted({m.group(0) for m in T.CELL_LINE_RE.finditer(focus)})
    methods_found = T.find_terms(methods, T.METHOD_TERMS)
    abs_sents = T.sentences(abstract)
    return {
        "research_question": _pick(abs_sents, r"\b(whether|we asked|question|we investigat|we examin|we explor)", 1),
        "objective": _pick(abs_sents + sents[:40], r"\b(aim|objective|purpose|goal)\b|this study|we (developed|designed|report|present)", 1, own=True),
        "hypothesis": _pick(sents, r"\bhypothes", 1),
        "study_design": T.study_design(methods) or T.study_design(abstract),
        "population": ", ".join(T.find_terms(focus, T.POPULATION_TERMS)) or None,
        "sample_size": str(max(sizes)) if sizes else None,
        "model_organism": ", ".join(o for o in orgs if o not in ("human", "patients", "volunteers")) or None,
        "cell_line": ", ".join(cells) or None,
        "intervention": _pick(abs_sents + T.sentences(methods)[:80], r"\b(treated with|administered|received|loaded|encapsulat|intervention|dose)", 1),
        "exposure": _pick(sents, r"\b(exposed to|exposure to)\b", 1),
        "control": _pick(sents, r"\b(control group|placebo|free drug|untreated|saline|vehicle)\b", 1),
        "dataset": _pick(sents, r"\b(dataset|database|GEO|TCGA|UK Biobank|registry|accession number)\b", 1),
        "methodology": ", ".join(methods_found) or _pick(T.sentences(methods), r"\b(method|performed|measured|assessed)\b", 1),
        "assays": ", ".join(m for m in methods_found if "assay" in m or m in ("elisa", "western blot", "qpcr", "flow cytometry", "mtt assay", "cck-8")) or None,
        "outcomes": _pick(abs_sents + T.sentences(results)[:60], r"\b(outcome|endpoint|survival|efficacy|toxicity|inhibition|reduction|response|uptake)\b", 1),
        "key_findings": _pick(abs_sents[len(abs_sents) // 3:] + T.sentences(results),
                              r"\b(significantly|increased|decreased|reduced|improved|enhanced|inhibited|showed|demonstrated|resulted in|found)\b", 2, own=True),
        "limitations": _pick(sents, r"\b(limitation|limited by|small sample|caveat|further studies are needed)\b", 2),
        "conclusion": _pick(T.sentences(concl), r"\b(conclu|suggest|indicate|demonstrate|these (results|findings))\b", 1, own=True),
        "future_work": _pick(sents, r"\b(future (work|studies|research)|further (research|investigation|studies)|warrant)\b", 1),
    }


ANALYSIS_SYSTEM = """You extract structured information from life-science papers.
Rules: use ONLY the provided text. If a field is not stated, use null. Never guess numbers.
Keep each value under 60 words; copy key numbers exactly as written.
Return JSON with exactly these keys: """ + ", ".join(SCIENTIFIC_FIELDS) + """.
key_findings and limitations may be a single string."""


def _relevant_text(text_by_section: dict[str, str], budget: int = 12000) -> str:
    """Send only the useful sections, trimmed â€” avoids sending entire papers."""
    order = ["abstract", "introduction", "methods", "results", "conclusion", "discussion", "front_matter"]
    share = {"abstract": 2500, "introduction": 1200, "methods": 3500, "results": 3000, "conclusion": 1200, "discussion": 1500, "front_matter": 1500}
    parts, used = [], 0
    for k in order:
        if text_by_section.get(k) and used < budget:
            chunk = text_by_section[k][: share[k]]
            parts.append(f"## {k.upper()}\n{chunk}")
            used += len(chunk)
    return "\n\n".join(parts)


def analyze_text(text_by_section: dict[str, str], project_id: str | None) -> tuple[dict, str]:
    heur = heuristic_fields(text_by_section)
    out = llm.llm_json("paper_analysis", "Paper Analysis Agent", ANALYSIS_SYSTEM, _relevant_text(text_by_section), project_id)
    if not out:
        return heur, "heuristic"
    fields = {}
    for f in SCIENTIFIC_FIELDS:
        v = out.get(f)
        if isinstance(v, list):
            v = "; ".join(map(str, v))
        fields[f] = (str(v).strip() or None) if v not in (None, "", "null") else heur.get(f)
    return fields, "llm"


def analyze_paper(db, paper: Paper) -> dict:
    secs = db.query(PaperSection).filter_by(paper_id=paper.id).all()
    by_section: dict[str, str] = {}
    for s in secs:
        by_section[s.section_type] = (by_section.get(s.section_type, "") + " " + (s.content or "")).strip()
    if paper.abstract and "abstract" not in by_section:
        by_section["abstract"] = paper.abstract
    fields, method = analyze_text(by_section, paper.project_id)
    # keep upload-time keys (references, reference_count, page_count)
    paper.analysis = {**(paper.analysis or {}), **fields, "extraction_method": method, "sections_used": sorted(by_section)}
    paper.study_type = fields.get("study_design") or paper.study_type
    paper.population = fields.get("population") or fields.get("model_organism") or fields.get("cell_line")
    paper.methodology = fields.get("methodology")
    paper.dataset = fields.get("dataset")
    db.commit()
    index_paper(db, paper)
    return paper.analysis
