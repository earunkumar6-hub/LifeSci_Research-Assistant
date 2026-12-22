import { useState } from "react";
import { useParams } from "react-router-dom";
import { api, type PaperSummary } from "../api";
import PaperCard from "../components/PaperCard";
import { Empty, ErrorBox, PageHeader, Spinner, useLoad } from "../components/ui";

export default function ProjectPapers() {
  const { pid = "" } = useParams();
  const { data, error, loading } = useLoad(() => api.get<PaperSummary[]>(`/api/projects/${pid}/papers`), [pid]);
  const [q, setQ] = useState("");
  const [origin, setOrigin] = useState("all");
  const rows = (data ?? []).filter((p) =>
    (origin === "all" || p.origin === origin) && (!q || `${p.title} ${p.authors.join(" ")} ${p.journal}`.toLowerCase().includes(q.toLowerCase())));
  return (
    <div>
      <PageHeader title="Papers" subtitle="All searched and uploaded papers in this project." />
      <ErrorBox error={error} />
      <div className="mb-4 flex flex-wrap gap-3">
        <input className="input max-w-sm" placeholder="Filter by title, author, journal" value={q} onChange={(e) => setQ(e.target.value)} />
        <select className="input max-w-40" value={origin} onChange={(e) => setOrigin(e.target.value)}>
          <option value="all">All papers</option>
          <option value="search">Searched</option>
          <option value="upload">Uploaded</option>
        </select>
      </div>
      {loading && !data ? <Spinner /> : rows.length === 0 ? <Empty>No papers match.</Empty> : (
        <div className="space-y-3">{rows.map((p) => <PaperCard key={p.id} paper={p} projectId={pid} />)}</div>
      )}
    </div>
  );
}
