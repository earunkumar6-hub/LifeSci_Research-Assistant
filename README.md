# LifeSci Research Assistant

**A helper that reads scientific papers for you and turns them into an organized, fully cited literature review.**

Imagine you're researching a medical or biology topic. Normally you'd spend weeks searching websites, reading dozens
of papers, taking notes, and checking that every reference is correct. This tool does the heavy lifting:

1. **Finds papers** on your topic from 8 free scientific databases (PubMed, Europe PMC, OpenAlex and more).
2. **Reads them** and pulls out the key facts: who was studied, what was tested, what was found.
3. **Compares them** in a table, so you can see where studies agree and where they disagree.
4. **Spots gaps** - questions nobody seems to have answered yet - and suggests research questions you could explore.
5. **Writes a draft literature review** where every claim points back to a real source.
6. **Checks the references** (DOIs, PubMed IDs, duplicates) and exports everything to PDF, Word, and more.

You can also **upload your own paper (PDF)** and the tool will analyze it and show how similar it is to existing
research.

> **Please note:** The results are AI-assisted drafts, so a human should always review them. The "similarity" score is
> *not* a plagiarism checker. The tool can't promise it found every relevant paper or that your idea is original.
> It's meant for learning and research support, not commercial use.

---

## What do I need?

- A Windows computer (Mac/Linux work too, with slightly different commands)
- [Python](https://www.python.org/downloads/) (to run the "brain" of the app)
- [Node.js](https://nodejs.org/) (to run the web page you click around in)
- *Optional but recommended:* an [OpenAI API key](https://platform.openai.com/api-keys). This powers the smart reading and
  writing. Without it, the app still works, but uses simpler rule-based methods, so results are rougher.

## Getting started (about 10 minutes)

Open PowerShell in the project folder, then:

**Step 1 - Install the "brain" (backend)**
```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env
```

**Step 2 - Fill in your settings.** Open the new `.env` file in Notepad and set at least:
- `API_TOKEN` - make up a long random password. You'll type it into the app once.
- `OPENAI_API_KEY` - your OpenAI key (optional, see above).
- `NCBI_EMAIL` - your email (PubMed asks apps to say who's using them).

(Full list of settings is in the table below, and [SETUP_INSTRUCTIONS.md](SETUP_INSTRUCTIONS.md) has more detail.)

**Step 3 - Start the backend**
```powershell
.venv\Scripts\python -m uvicorn backend.main:app --port 8000
```

**Step 4 - Start the web page** (open a *second* PowerShell window)
```powershell
cd frontend
npm install
npm run dev
```

**Step 5 - Use it.** Go to http://localhost:5173, open **Settings**, paste your `API_TOKEN`, and click save.
You're ready to create your first project.

> Your `.env` file holds private keys. It is deliberately kept out of GitHub - never share or upload it.

---

## How to use it

**Starting from a topic**
New project -> Literature Search -> Evidence Matrix -> Research Gaps -> Research Questions -> Literature Review ->
Verify Citations -> Export

**Starting from your own paper**
Paper Upload -> Analyze -> Similarity Analysis -> Search related papers -> continue as above

## Settings explained (`.env`)

| Setting | What it does in plain English |
|---|---|
| `API_TOKEN` | The password the web page uses to talk to the backend. Change it from the default. |
| `OPENAI_API_KEY` | Turns on the AI features. Leave empty to use the simpler built-in methods. |
| `OPENAI_MODEL_SIMPLE` / `OPENAI_MODEL_COMPLEX` | Which AI model handles easy jobs (cheaper) vs. hard jobs (smarter). |
| `NCBI_EMAIL`, `NCBI_API_KEY` | Identifies you to PubMed. The key lets the app search faster. |
| `OPENALEX_API_KEY` | Optional. Avoids occasional slowdowns when searching OpenAlex. |
| `UNPAYWALL_EMAIL` | A real email, used to look up free versions of papers. Leave empty to skip. |
| `MAX_UPLOAD_MB` | Biggest PDF you can upload (default 25 MB). |

**Spending control:** AI costs money per use. The **AI Usage** page shows what you've used and lets you set monthly and
daily limits, so there are no surprise bills. Cost numbers are estimates.

## Built-in safety checks

- The review is written **only from the evidence found**. Citations that don't match a real source are removed, and the
  reference list is built by code, never invented by the AI.
- Every extracted fact is linked to the exact sentence in the paper it came from.
- Gaps are labelled "potential" because the tool can't be certain nobody has studied them.
- Only **legally free** full-text papers are downloaded. Paywalled papers are analyzed from their abstracts.

## Known limitations

- Without an OpenAI key, results are approximate.
- Scanned PDFs (images of pages) can't be read - the PDF needs real, selectable text.
- It's built for one person on one computer, not for a team or a public website.

---

## For developers

**Tech:** Python (FastAPI) backend, React + TypeScript + Vite + Tailwind frontend, SQLite database, ChromaDB for
semantic search.

```
backend/
  main.py          App entry point and login check
  api/             Web endpoints (projects, papers, citations, dashboard, usage)
  connectors/      One file per data source (PubMed, PMC, Europe PMC, OpenAlex, Crossref, DOAJ, Unpaywall, preprints)
  services/        The "agents": search, paper analysis, similarity, evidence, gaps, review, citation checks, exports
  rag/             Vector store for semantic search
  security/        Auth, safe file handling, audit log
frontend/          The web interface (12 screens)
tests/             Automated tests
scripts/           End-to-end smoke test
```

**Run the tests**
```powershell
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest tests -q
# With the backend running:
.venv\Scripts\python scripts\smoke_test.py --token <API_TOKEN> --pdf path\to\open_access_paper.pdf
```

**Deliberate simplifications (MVP)**

| Original plan | What we did instead | Why |
|---|---|---|
| LangGraph orchestration | Plain Python modules per agent | Fewer moving parts; usage still tracked per agent |
| sentence-transformers | Chroma's built-in lightweight model as fallback | Avoids a ~2 GB install |
| User accounts | One shared `API_TOKEN` | Single-user prototype |
| bioRxiv/medRxiv keyword search | Via Europe PMC's preprint index | bioRxiv's API has no keyword search |

Model prices used for cost estimates live in `backend/config.py` (`MODEL_PRICING`) - update them when OpenAI changes
its pricing. The planned upgrade path from SQLite + local ChromaDB is PostgreSQL + pgvector.
