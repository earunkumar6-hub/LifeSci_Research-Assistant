import { useState } from "react";
import { Link } from "react-router-dom";
import type { PaperSummary } from "../api";
import { paperIds } from "./ui";

export default function PaperCard({ paper, projectId }: { paper: PaperSummary; projectId: string }) {
  const [open, setOpen] = useState(false);
  const authors = paper.authors.slice(0, 4).join(", ") + (paper.authors.length > 4 ? " et al." : "");
  return (
    <div className="card">
      <div className="flex items-start justify-between gap-3">
        <Link to={`/projects/${projectId}/papers/${paper.id}`} className="font-medium text-blue-800 hover:underline">
          {paper.title || "(untitled)"}
        </Link>
        {paper.relevance_score != null && (
          <span className="shrink-0 text-xs text-gray-500" title="Relevance score (0–1) combining semantic, keyword, recency, study type, source and full-text signals">
            relevance {paper.relevance_score.toFixed(2)}
          </span>
        )}
      </div>
      <p className="mt-1 text-xs text-gray-600">
        {authors || "Unknown authors"} · {paper.journal || "Unknown journal"} · {paper.year ?? "n.d."}
      </p>
      <div className="mt-2 flex flex-wrap items-center gap-1.5">
        {paper.origin === "upload" && <span className="badge bg-violet-100 text-violet-800">uploaded</span>}
        {paper.source.split(", ").map((s) => (
          <span key={s} className="badge bg-gray-100 text-gray-700">{s}</span>
        ))}
        {paper.oa_status === "open" && <span className="badge bg-green-100 text-green-800">open access</span>}
        {paper.full_text_available && <span className="badge bg-blue-100 text-blue-800">full text</span>}
        {paper.study_type && <span className="badge bg-amber-100 text-amber-900">{paper.study_type}</span>}
        {paper.theme && <span className="badge bg-sky-100 text-sky-900">theme: {paper.theme}</span>}
      </div>
      <div className="mt-2">{paperIds(paper)}</div>
      {paper.matched_terms && paper.matched_terms.length > 0 && (
        <p className="mt-1 text-xs text-gray-500">Matched: {paper.matched_terms.join(", ")}</p>
      )}
      {paper.abstract && (
        <div className="mt-2 text-sm text-gray-700">
          {open ? paper.abstract : `${paper.abstract.slice(0, 260)}${paper.abstract.length > 260 ? "…" : ""}`}
          {paper.abstract.length > 260 && (
            <button className="ml-1 text-xs text-blue-700 hover:underline" onClick={() => setOpen(!open)}>
              {open ? "less" : "more"}
            </button>
          )}
        </div>
      )}
      {paper.oa_url && (
        <a className="mt-2 inline-block text-xs text-blue-700 hover:underline" href={paper.oa_url} target="_blank" rel="noreferrer">
          Open-access copy ↗
        </a>
      )}
    </div>
  );
}
