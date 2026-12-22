# Setup Instructions — LifeSci Research Assistant

## 1. Create your `.env`

In `D:\Projects\LifeSci_Research-Assistant`:

```powershell
copy .env.example .env
notepad .env
```

## 2. Fill in the keys

| Variable | Required? | What to put | Where to get it |
|---|---|---|---|
| `API_TOKEN` | **Yes** | Any long random string (not `change-me`). You paste this into the app's Settings screen. | Generate one: `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `OPENAI_API_KEY` | Recommended | Your OpenAI key (`sk-...`). Empty = rule-based fallback mode. | https://platform.openai.com/api-keys |
| `OPENAI_MODEL_SIMPLE` | Optional | Model for extraction tasks (default `gpt-4.1-mini`) | — |
| `OPENAI_MODEL_COMPLEX` | Optional | Model for gaps / contradictions / review (default `gpt-4.1`) | — |
| `OPENAI_EMBEDDING_MODEL` | Optional | Default `text-embedding-3-small` | — |
| `NCBI_EMAIL` | Recommended | Your email (NCBI asks tools to identify themselves) | — |
| `NCBI_API_KEY` | Optional | Raises PubMed/PMC rate limit from 3 to 10 req/s | https://www.ncbi.nlm.nih.gov/account/settings/ → API Key Management |
| `OPENALEX_API_KEY` | Optional | Avoids OpenAlex anonymous rate limiting (seen during testing) | https://openalex.org/ (free key) |
| `UNPAYWALL_EMAIL` | Optional | A **real** email; placeholder emails are rejected. Empty disables open-access lookup. | — |
| `MAX_UPLOAD_MB` | Optional | Upload size limit (default 25) | — |
| `CORS_ORIGINS` | Optional | Frontend URL (default `http://localhost:5173`) | — |

Example:

```ini
API_TOKEN=Xq3v...your-random-string...
OPENAI_API_KEY=sk-...
NCBI_EMAIL=you@example.com
NCBI_API_KEY=
OPENALEX_API_KEY=
UNPAYWALL_EMAIL=you@example.com
```

Notes:
- `.env` is git-ignored — never commit it.
- Restart the backend after any `.env` change.
- If the OpenAI key is wrong, the app keeps working in rule-based mode; **Settings → Backend status** and the **Dashboard** banner show why.

## 3. Install (first time only)

```powershell
cd D:\Projects\LifeSci_Research-Assistant
python -m venv .venv                          # skip if .venv already exists
.venv\Scripts\pip install -r requirements.txt

cd frontend
npm install
```

## 4. Run

Terminal 1 — backend:

```powershell
cd D:\Projects\LifeSci_Research-Assistant
.venv\Scripts\python -m uvicorn backend.main:app --port 8000
```

Terminal 2 — frontend:

```powershell
cd D:\Projects\LifeSci_Research-Assistant\frontend
npm run dev
```

Open http://localhost:5173 → **Settings** → paste your `API_TOKEN` → **Save & test**.
Check that Backend status shows `LLM: enabled (gpt-4.1-mini / gpt-4.1)` and `Embeddings: OpenAI`.

## 5. Verify (optional)

With the backend running:

```powershell
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest tests -q
.venv\Scripts\python scripts\smoke_test.py --token <your API_TOKEN>
```

The smoke test prints `llm_enabled=True` when the key works; afterwards the **AI Usage** page should show real token counts.

## 6. Before relying on cost figures

Model prices used for cost **estimates** are in `backend/config.py` → `MODEL_PRICING` (USD per 1M tokens).
Check them against current OpenAI pricing and update if needed. Budget limits can be changed in **AI Usage → Edit limits**.

## Troubleshooting

| Symptom | Fix |
|---|---|
| "Invalid API token — set it in Settings" | Token in Settings must match `API_TOKEN` in `.env`; restart backend after editing `.env`. |
| Dashboard says OpenAI not active | Check `OPENAI_API_KEY` / model names in `.env`, restart backend. |
| Search shows "provider request(s) failed" for OpenAlex | Add `OPENALEX_API_KEY`, or ignore (other sources still return results). |
| AI calls stop with "budget reached" | Raise limits in **AI Usage → Edit limits**. |
| Upload rejected | Must be a text-based PDF under `MAX_UPLOAD_MB`; scanned PDFs are not supported. |
