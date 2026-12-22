# LifeSci Research Assistant (MVP)

Non-commercial AI research assistant for life-science literature: multi-source discovery, uploaded-paper analysis,
semantic similarity, evidence matrix, potential research gaps, contradiction analysis, research-question generation,
citation-backed literature reviews, citation verification, exports and an AI usage meter.

> Outputs are AI-assisted and require human review. Similarity scores are **not** plagiarism percentages.
> The tool does not guarantee originality or exhaustive literature coverage.

## Quick start (Windows / PowerShell)

```powershell
# Backend
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env        # then edit .env (API_TOKEN, OPENAI_API_KEY, NCBI_EMAIL, ...)
.venv\Scripts\python -m uvicorn backend.main:app --port 8000

# Frontend (second terminal)
cd frontend
npm install
npm run dev                   # http://localhost:5173  (proxies /api to :8000)
```

Open http://localhost:5173 → **Settings** → paste the `API_TOKEN` from `.env`.

## Configuration (`.env`)

| Variable | Purpose |
|---|---|
| `API_TOKEN` | Bearer token required by every `/api` endpoint. **Change the default.** |
| `OPENAI_API_KEY` | Enables LLM extraction/synthesis and OpenAI embeddings. Empty/invalid → rule-based fallbacks (the app still works end to end). |
| `OPENAI_MODEL_SIMPLE` / `OPENAI_MODEL_COMPLEX` | Smaller model for extraction, stronger model for gaps/contradictions/review (default `gpt-4.1-mini` / `gpt-4.1`). |
| `NCBI_EMAIL`, `NCBI_API_KEY` | Recommended by NCBI; the key raises PubMed/PMC rate limits. |
| `OPENALEX_API_KEY` | Optional; anonymous OpenAlex search is sometimes rate-limited (logged and skipped). |
| `UNPAYWALL_EMAIL` | Real email required by Unpaywall; empty disables OA lookup. |
| `MAX_UPLOAD_MB` | Upload limit (default 25). |

Budgets (monthly/project USD, daily/per-request tokens, 80 %/100 % thresholds) default from `.env` and are editable in **AI Usage → Edit limits**.
Model prices used for cost **estimates** live in `backend/config.py` (`MODEL_PRICING`) — update them when provider pricing changes.

## Workflows

**Topic → literature review:** New project → Literature Search (8 sources, filters) → Evidence Matrix (fetches PMC open-access
full text, extracts evidence, clusters themes, flags potential contradictions) → Research Gaps → Research Questions
(PICO/PECO/PICOT/SPIDER/Custom) → Literature Review (Vancouver/APA/Harvard/AMA/IEEE) → Verify citations → Export.

**Uploaded paper:** Paper Upload (PDF validated, text via PyMuPDF, sections/references/metadata, Crossref enrichment) →
Analyze → Similarity Analysis → Search related literature → continue as above.

## Architecture

```
backend/
  main.py                FastAPI app, auth on all /api routers
  config.py              settings + model pricing table
  api/                   projects.py, papers.py, misc.py (citations, dashboard, usage)
  connectors/            pubmed, pmc (+ OA full text), europe_pmc, openalex, crossref, doaj, unpaywall, preprints (bioRxiv/medRxiv)
  services/
    search_service.py    Search Agent: expansion (+MeSH via PubMed term mapping) → search → dedup → filter → rank
    paper_analyzer.py    Paper Analysis Agent: PDF extraction, sections, scientific fields, section-aware chunks
    similarity_engine.py Similarity Agent: abstract/section/RQ/methodology embeddings + lexical, explanations
    evidence_engine.py   Evidence Agent: batched extraction, evidence rows, themes, contradictions
    gap_engine.py        Research Gap Agent: coverage matrix, 15 gap types, research questions
    literature_review.py Literature Review Agent: evidence-only synthesis + guardrail validation
    citation_verifier.py Citation Verification Agent: formatting + DOI/PMID/PMCID checks, duplicates
    llm.py / usage.py    OpenAI client with metering, budget enforcement, retries logged per attempt
    exports.py           PDF / DOCX / MD / CSV / JSON / ZIP
  rag/vector_store.py    ChromaDB (OpenAI embeddings, or Chroma's local ONNX model as fallback)
  security/              bearer auth, safe file storage, audit log
frontend/                React + TypeScript + Vite + Tailwind (12 screens incl. AI Usage)
tests/test_core.py       offline unit tests      scripts/smoke_test.py  end-to-end API test
```

### Guardrails
- Reviews are written only from numbered evidence; out-of-range citations are removed, sections without citations and
  numbers not present in the evidence are flagged in "Generation Notes"; reference lists are built by code, never by the model.
- Every evidence claim is linked to a verbatim source sentence; gap wording is "potential"; contradictions require comparing
  population, design and outcome before classification.
- Only legal open-access full text is fetched (PMC OA subset); paywalled papers are analysed from abstracts.
- Token usage is recorded from the API response (incl. cached and reasoning tokens); each retry is a separate log row.

## Deliberate simplifications vs. the spec
| Spec | MVP choice | Why |
|---|---|---|
| LangGraph orchestration | Plain Python agent modules, each LLM call tagged with its agent | Fewer moving parts; per-agent usage still tracked |
| sentence-transformers | Chroma's built-in ONNX MiniLM model as the local embedding fallback | Avoids a ~2 GB torch install |
| User accounts | Single bearer token (`API_TOKEN`) | Local single-user prototype |
| bioRxiv/medRxiv search | Via Europe PMC's preprint index (bioRxiv API has no keyword search); DOI lookups use api.biorxiv.org | API limitation |

## Testing
```powershell
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest tests -q
# with the backend running:
.venv\Scripts\python scripts\smoke_test.py --token <API_TOKEN> --pdf path\to\open_access_paper.pdf
```

## Known limitations
- Heuristic (no-OpenAI) mode is rule-based: extraction fields, theme labels and study-design detection are approximate.
- Scanned (image-only) PDFs are not supported (no OCR).
- Cost figures are estimates from the configured pricing table.
- SQLite + local ChromaDB are for single-user prototyping (PostgreSQL + pgvector is the planned upgrade path).
