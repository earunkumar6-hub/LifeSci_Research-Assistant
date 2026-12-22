import { Link } from "react-router-dom";
import { api, type Health, type Project } from "../api";
import { Empty, ErrorBox, Notice, PageHeader, Spinner, StatusBadge, useAction, useLoad } from "../components/ui";

interface DashboardData {
  project_count: number;
  uploaded_paper_count: number;
  search_result_count: number;
  potential_gap_count: number;
  research_question_count: number;
  literature_review_status: {
    count: number;
    latest: { id: string; title: string; project_id: string; verification_status: string; created_at: string } | null;
  };
  system: Health;
}

function Tile({ label, value, to }: { label: string; value: number | string; to?: string }) {
  const body = (
    <div className="card h-full">
      <p className="text-xs text-gray-600">{label}</p>
      <p className="mt-1 text-2xl font-semibold">{typeof value === "number" ? value.toLocaleString() : value}</p>
    </div>
  );
  return to ? <Link to={to} className="block hover:opacity-90">{body}</Link> : body;
}

export default function Dashboard() {
  const dash = useLoad(() => api.get<DashboardData>("/api/dashboard"), []);
  const projects = useLoad(() => api.get<Project[]>("/api/projects"), []);
  const del = useAction();

  async function remove(p: Project) {
    if (!window.confirm(`Delete project "${p.name}" with all papers, uploaded files and analyses? This cannot be undone.`)) return;
    await del.run(() => api.del(`/api/projects/${p.id}`));
    projects.reload();
    dash.reload();
  }

  const d = dash.data;
  const latest = d?.literature_review_status.latest;
  return (
    <div>
      <PageHeader title="Dashboard" actions={<Link className="btn" to="/projects/new">New research project</Link>} />
      <ErrorBox error={dash.error || projects.error || del.error} />
      {d && !d.system.llm_enabled && (
        <Notice tone="warn">
          OpenAI is not active ({d.system.disabled_reason}). Rule-based fallbacks are used for extraction, gaps and reviews; add
          OPENAI_API_KEY to the backend .env and restart for AI-generated output.
        </Notice>
      )}
      {dash.loading && !d ? (
        <Spinner label="Loading…" />
      ) : d && (
        <div className="mb-8 grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
          <Tile label="Projects" value={d.project_count} />
          <Tile label="Uploaded papers" value={d.uploaded_paper_count} />
          <Tile label="Search results" value={d.search_result_count} />
          <Tile label="Potential gaps" value={d.potential_gap_count} />
          <Tile label="Research questions" value={d.research_question_count} />
          <div className="card">
            <p className="text-xs text-gray-600">Literature reviews</p>
            <p className="mt-1 text-2xl font-semibold">{d.literature_review_status.count}</p>
            {latest && (
              <Link to={`/projects/${latest.project_id}/review`} className="mt-1 block">
                <StatusBadge value={latest.verification_status} />
              </Link>
            )}
          </div>
        </div>
      )}

      <h2 className="mb-3 text-lg font-semibold">Projects</h2>
      {projects.data && projects.data.length === 0 && (
        <Empty>
          No projects yet. <Link className="text-blue-700 underline" to="/projects/new">Create your first research project</Link>.
        </Empty>
      )}
      <div className="grid gap-3 lg:grid-cols-2">
        {projects.data?.map((p) => (
          <div key={p.id} className="card flex flex-col gap-2">
            <div className="flex items-start justify-between gap-2">
              <Link to={`/projects/${p.id}/search`} className="font-medium text-blue-800 hover:underline">{p.name}</Link>
              <button className="text-xs text-red-700 hover:underline" onClick={() => remove(p)} disabled={del.busy}>Delete</button>
            </div>
            <p className="text-sm text-gray-700">{p.research_topic || <em>No topic set</em>}</p>
            <p className="text-xs text-gray-500">
              {p.paper_count} papers ({p.uploaded_count} uploaded) · {p.gap_count} gaps · {p.question_count} questions · {p.review_count} reviews
              {p.last_search && ` · last search ${new Date(p.last_search.searched_at).toLocaleDateString()}`}
            </p>
          </div>
        ))}
      </div>
    </div>
  );
}
