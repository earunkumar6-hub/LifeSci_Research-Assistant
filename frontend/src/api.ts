const TOKEN_KEY = "lifesci_api_token";

export function getToken(): string {
  try {
    return localStorage.getItem(TOKEN_KEY) || "";
  } catch {
    return "";
  }
}

export function setToken(token: string) {
  try {
    localStorage.setItem(TOKEN_KEY, token);
  } catch {
    /* storage unavailable: token lives for this page only */
  }
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = { Authorization: `Bearer ${getToken()}` };
  let payload: BodyInit | undefined;
  if (body instanceof FormData) payload = body;
  else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  const res = await fetch(path, { method, headers, body: payload });
  if (!res.ok) {
    let msg = res.statusText;
    try {
      const j = await res.json();
      msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch {
      /* non-JSON error */
    }
    throw new ApiError(res.status, res.status === 401 ? "Invalid API token — set it in Settings." : msg);
  }
  return res.json() as Promise<T>;
}

export const api = {
  get: <T,>(p: string) => request<T>("GET", p),
  post: <T,>(p: string, b?: unknown) => request<T>("POST", p, b ?? {}),
  put: <T,>(p: string, b?: unknown) => request<T>("PUT", p, b ?? {}),
  del: <T,>(p: string) => request<T>("DELETE", p),
  upload: <T,>(p: string, form: FormData) => request<T>("POST", p, form),
};

/** Authenticated file download (token in header, never in a visible link). */
export async function download(path: string, filename: string) {
  const res = await fetch(path, { headers: { Authorization: `Bearer ${getToken()}` } });
  if (!res.ok) {
    let msg = res.statusText;
    try {
      msg = (await res.json()).detail;
    } catch {
      /* ignore */
    }
    throw new ApiError(res.status, msg);
  }
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

// ---------- types ----------
export interface Project {
  id: string;
  name: string;
  research_topic: string;
  description: string;
  created_at: string;
  paper_count: number;
  uploaded_count: number;
  gap_count: number;
  question_count: number;
  review_count: number;
  last_search: { searched_at: string; after_filters: number; sources: string[] } | null;
  search_meta?: SearchMeta | null;
}

export interface SearchMeta {
  topic: string;
  queries_used: string[];
  sources: string[];
  raw_count: number;
  deduplicated_count: number;
  after_filters: number;
  per_source: Record<string, number>;
  errors: { source: string; query: string; error: string }[];
  searched_at: string;
  expansion: { method: string; concepts: string[]; synonyms: Record<string, string[]>; mesh_candidates: string[] };
}

export interface PaperSummary {
  id: string;
  title: string;
  authors: string[];
  journal: string | null;
  year: number | null;
  doi: string | null;
  pmid: string | null;
  pmcid: string | null;
  source: string;
  oa_status: string | null;
  oa_url: string | null;
  url: string | null;
  abstract: string | null;
  keywords: string[];
  publication_type: string | null;
  study_type: string | null;
  relevance_score: number | null;
  ranking_signals: Record<string, number> | null;
  matched_terms: string[] | null;
  full_text_available: boolean;
  origin: string;
  theme: string | null;
  analyzed: boolean;
}

export interface PaperProfile extends PaperSummary {
  affiliations: string[];
  analysis: Record<string, unknown>;
  references: string[];
  sections: { id: string; section_type: string; page_number: number | null; chars: number; preview: string }[];
  evidence: { claim: string; evidence_text: string | null; section: string; confidence: number }[];
  similar: { paper_id: string; similarity_score: number; similarity_type: string; title: string }[];
}

export interface SimilarityResult {
  paper_id: string;
  title: string;
  authors: string[];
  year: number | null;
  doi: string | null;
  source: string;
  similarity_score: number;
  similarity_type: string;
  component_scores: Record<string, number>;
  matched_sections: string[];
  shared_topics: string[];
  shared_methods: string[];
  shared_population_or_model: string[];
  explanation: string;
}

export interface Contradiction {
  id: string;
  theme: string;
  paper_a: { id: string; title: string; year: number | null } | null;
  paper_b: { id: string; title: string; year: number | null } | null;
  finding_a: string;
  finding_b: string;
  classification: string;
  explanation: string;
  comparison: Record<string, unknown>;
}

export interface Matrix {
  columns: string[];
  rows: Record<string, string | number | null>[];
  themes: { theme: string; paper_ids: string[] }[];
  contradictions: Contradiction[];
  stats?: { papers: number; full_text_fetched: number; extraction: Record<string, number> };
}

export interface PaperRef {
  id: string;
  title: string;
  year: number | null;
  doi?: string | null;
}

export interface Gap {
  id: string;
  gap: string;
  gap_type: string;
  description: string;
  evidence: string[];
  supporting_papers: PaperRef[];
  contradicting_papers: PaperRef[];
  research_area: string;
  confidence: string;
  search_coverage: string;
  limitations: string;
}

export interface Question {
  id: string;
  gap_id: string;
  research_question: string;
  framework: string;
  status: string;
  rationale?: string;
  gap_addressed?: string;
  supporting_papers?: PaperRef[];
  possible_methodology?: string;
  expected_contribution?: string;
  limitations?: string;
  generation_method?: string;
}

export interface Review {
  id: string;
  title: string;
  content: string;
  citation_style: string;
  source_count: number;
  verification_status: string;
  verification_report: VerifyResult[];
  generation_method: string;
  methodology: { guardrail_issues: { section: string; type: string; detail: string }[] };
  created_at: string;
}

export interface VerifyResult {
  id?: string;
  title: string;
  doi: string | null;
  pmid: string | null;
  status: string;
  verified_via?: string;
  message: string;
  checks: Record<string, boolean | number>;
}

export interface Health {
  llm_enabled: boolean;
  disabled_reason: string | null;
  embedding_mode: string;
  unpaywall_enabled: boolean;
  models: { simple: string; complex: string };
}

export const SOURCES: { id: string; label: string }[] = [
  { id: "pubmed", label: "PubMed" },
  { id: "pmc", label: "PubMed Central" },
  { id: "europe_pmc", label: "Europe PMC" },
  { id: "openalex", label: "OpenAlex" },
  { id: "crossref", label: "Crossref" },
  { id: "doaj", label: "DOAJ" },
  { id: "biorxiv", label: "bioRxiv" },
  { id: "medrxiv", label: "medRxiv" },
];

export interface PipelineStep {
  name: string;
  status: "pending" | "running" | "done" | "failed";
  summary?: string;
  error?: string;
  started_at?: string;
  finished_at?: string;
}

export interface PipelineRun {
  id: string;
  project_id: string;
  status: "running" | "completed" | "failed" | "interrupted";
  current_step: string | null;
  steps: PipelineStep[];
  params: Record<string, unknown>;
  review_id: string | null;
  error: string | null;
  created_at: string | null;
  finished_at: string | null;
}
