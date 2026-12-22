**Writing a literature review usually takes weeks. Most of that time goes to finding papers, pulling evidence out of them and checking citations.**

So I built **LifeSci Research Assistant**. It's a non-commercial AI research assistant for life-science researchers that goes from a topic to a literature review where every claim is backed by a citation.

🔎 **Discovery across 8 scholarly sources**
PubMed, PubMed Central, Europe PMC, OpenAlex, Crossref, DOAJ, Unpaywall and bioRxiv/medRxiv. It expands queries with MeSH terms, removes duplicates, filters and ranks the results.

📄 **Upload a paper and analyse it**
It checks the PDF, extracts the text, splits it into sections and pulls out references and metadata, then runs semantic similarity against related work.

🧪 **One pipeline, six steps**
Search → Evidence Matrix → Research Gaps → Research Questions (PICO/PECO/SPIDER…) → Literature Review → Citation Verification

The pipeline is a **Microsoft Agent Framework** workflow graph. The review step is a writer–critic–reviser loop: a critic agent checks each draft, both on its own and with deterministic guardrail checks, and the reviser rewrites only the sections that were flagged.

🛡️ **Guardrails, because it's research**
• Reviews are written only from numbered evidence. Citations that point to evidence that doesn't exist are removed.
• Every evidence claim is linked to a verbatim source sentence.
• Reference lists are built by code, never by the model.
• Numbers that don't appear in the evidence are flagged for review.
• Only legal open-access full text is fetched. Paywalled papers are analysed from abstracts.
• Gaps are described as "potential", and similarity scores are explicitly **not** plagiarism percentages.

💰 **Cost control built in**
Each agent's token usage and cost is metered through middleware. There are budget limits per project, per month and per request, and if the model is unavailable or the budget runs out it falls back to rule-based logic, so the app still works end to end.

📦 Exports to PDF, DOCX, Markdown, CSV, JSON and ZIP, in Vancouver, APA, Harvard, AMA or IEEE citation style.

**Stack:** FastAPI · Microsoft Agent Framework · OpenAI · ChromaDB · SQLite · PyMuPDF · React + TypeScript + Vite + Tailwind

It's an MVP. The outputs are AI-assisted and still need human review, and that's the point: it speeds up the repetitive work so researchers can spend their time on judgment.

Next up: ClinicalTrials.gov, UniProt and NCBI Gene integrations, and PostgreSQL + pgvector.

If you work in biomedical research, I'd like to hear which part of your literature workflow you'd most want automated. 👇

#AI #LifeSciences #BiomedicalResearch #LLM #AgenticAI #MicrosoftAgentFramework #OpenScience #Python #React #ResearchTools
