import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api, SOURCES, type PaperSummary, type Project, type SearchMeta } from "../api";
import PaperCard from "../components/PaperCard";
import { Empty, ErrorBox, PageHeader, Spinner, useAction, useLoad } from "../components/ui";

const STUDY_TYPES = ["randomized controlled trial", "clinical trial", "cohort", "case-control", "meta-analysis",
  "systematic review", "review", "in vivo", "in vitro"];

export default function LiteratureSearch() {
  const { pid = "" } = useParams();
  const project = useLoad(() => api.get<Project>(`/api/projects/${pid}`), [pid]);
  const papers = useLoad(() => api.get<PaperSummary[]>(`/api/projects/${pid}/papers`), [pid]);
  const [topic, setTopic] = useState("");
  const [sources, setSources] = useState(["pubmed", "pmc", "europe_pmc", "openalex"]);
  const [f, setF] = useState({ year_from: "", year_to: "", journal: "", author: "", language: "", open_access_only: false,
    full_text_available: false, study_type: [] as string[], max_results: 60 });
  const [meta, setMeta] = useState<SearchMeta | null>(null);
  const { busy, error, run } = useAction();

  useEffect(() => {
    if (project.data) {
      setTopic((t) => t || project.data!.research_topic);
      if (project.data.search_meta?.searched_at) setMeta(project.data.search_meta);
    }
  }, [project.data]);

  async function search(e: React.FormEvent) {
    e.preventDefault();
    const body = {
      topic, sources, max_results: f.max_results,
      year_from: f.year_from ? +f.year_from : undefined, year_to: f.year_to ? +f.year_to : undefined,
      journal: f.journal || undefined, author: f.author || undefined, language: f.language || undefined,
      open_access_only: f.open_access_only, full_text_available: f.full_text_available,
      study_type: f.study_type.length ? f.study_type : undefined,
    };
    const res = await run(() => api.post<{ meta: SearchMeta; papers: PaperSummary[] }>(`/api/projects/${pid}/search`, body));
    if (res) {
      setMeta(res.meta);
      papers.reload();
    }
  }

  const toggle = (list: string[], v: string) => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);
  const searched = (papers.data ?? []).filter((p) => p.origin !== "upload");

  return (
    <div>
      <PageHeader title="Literature Search" subtitle="Searches free/open scholarly sources, deduplicates by DOI/PMID/title and ranks by relevance." />
      <ErrorBox error={error || project.error} />
      <form className="card mb-6 space-y-4" onSubmit={search}>
        <div>
          <label className="label" htmlFor="topic">Research topic</label>
          <input id="topic" className="input" required value={topic} onChange={(e) => setTopic(e.target.value)} />
        </div>
        <fieldset>
          <legend className="label">Sources</legend>
          <div className="flex flex-wrap gap-3">
            {SOURCES.map((s) => (
              <label key={s.id} className="flex items-center gap-1.5 text-sm">
                <input type="checkbox" checked={sources.includes(s.id)} onChange={() => setSources(toggle(sources, s.id))} />
                {s.label}
              </label>
            ))}
          </div>
        </fieldset>
        <details>
          <summary className="cursor-pointer text-sm font-medium text-gray-700">Filters</summary>
          <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div><label className="label">Year from</label><input className="input" type="number" value={f.year_from} onChange={(e) => setF({ ...f, year_from: e.target.value })} /></div>
            <div><label className="label">Year to</label><input className="input" type="number" value={f.year_to} onChange={(e) => setF({ ...f, year_to: e.target.value })} /></div>
            <div><label className="label">Journal contains</label><input className="input" value={f.journal} onChange={(e) => setF({ ...f, journal: e.target.value })} /></div>
            <div><label className="label">Author contains</label><input className="input" value={f.author} onChange={(e) => setF({ ...f, author: e.target.value })} /></div>
            <div><label className="label">Language (e.g. en)</label><input className="input" value={f.language} onChange={(e) => setF({ ...f, language: e.target.value })} /></div>
            <div><label className="label">Max results</label><input className="input" type="number" min={1} max={200} value={f.max_results} onChange={(e) => setF({ ...f, max_results: +e.target.value })} /></div>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={f.open_access_only} onChange={(e) => setF({ ...f, open_access_only: e.target.checked })} />Open access only</label>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={f.full_text_available} onChange={(e) => setF({ ...f, full_text_available: e.target.checked })} />Full text available</label>
          </div>
          <div className="mt-3">
            <p className="label">Study type</p>
            <div className="flex flex-wrap gap-3">
              {STUDY_TYPES.map((s) => (
                <label key={s} className="flex items-center gap-1.5 text-sm">
                  <input type="checkbox" checked={f.study_type.includes(s)} onChange={() => setF({ ...f, study_type: toggle(f.study_type, s) })} />
                  {s}
                </label>
              ))}
            </div>
          </div>
        </details>
        <div className="flex items-center gap-3">
          <button className="btn" disabled={busy || !sources.length}>{busy ? "Searching…" : "Search"}</button>
          {busy && <Spinner label="Querying sources — this can take 20–60 seconds" />}
        </div>
      </form>

      {meta && (
        <div className="card mb-6 text-sm">
          <div className="flex flex-wrap gap-x-6 gap-y-1">
            <span><b>{meta.raw_count}</b> records retrieved</span>
            <span><b>{meta.deduplicated_count}</b> after deduplication</span>
            <span><b>{meta.after_filters}</b> kept after filters & ranking</span>
            <span className="text-gray-500">Query expansion: {meta.expansion.method}</span>
          </div>
          <p className="mt-2 text-xs text-gray-600">Per source: {Object.entries(meta.per_source).map(([k, v]) => `${k} ${v}`).join(" · ")}</p>
          <p className="mt-1 text-xs text-gray-600">Queries: {meta.queries_used.join("  |  ")}</p>
          {meta.expansion.mesh_candidates?.length > 0 && (
            <p className="mt-1 text-xs text-gray-600">MeSH candidates: {meta.expansion.mesh_candidates.join(", ")}</p>
          )}
          {meta.errors.length > 0 && (
            <p className="mt-1 text-xs text-amber-800">
              {meta.errors.length} provider request(s) failed and were skipped: {meta.errors.map((e) => `${e.source} (${e.error.split(":")[0]})`).join(", ")}
            </p>
          )}
        </div>
      )}

      <h2 className="mb-3 text-lg font-semibold">Results {searched.length > 0 && <span className="text-sm font-normal text-gray-500">({searched.length})</span>}</h2>
      {papers.loading && !papers.data ? <Spinner /> : searched.length === 0 ? (
        <Empty>No search results yet. Run a search above.</Empty>
      ) : (
        <div className="space-y-3">{searched.map((p) => <PaperCard key={p.id} paper={p} projectId={pid} />)}</div>
      )}
    </div>
  );
}
