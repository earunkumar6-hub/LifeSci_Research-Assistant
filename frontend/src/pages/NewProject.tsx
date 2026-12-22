import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, type Project } from "../api";
import { ErrorBox, PageHeader, useAction } from "../components/ui";

export default function NewProject() {
  const nav = useNavigate();
  const [form, setForm] = useState({ name: "", research_topic: "", description: "" });
  const { busy, error, run } = useAction();

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const p = await run(() => api.post<Project>("/api/projects", form));
    if (p) nav(`/projects/${p.id}/search`);
  }

  return (
    <div className="max-w-2xl">
      <PageHeader title="New Research Project" subtitle="A project groups your topic, searched and uploaded papers, analyses and reviews." />
      <ErrorBox error={error} />
      <form className="card space-y-4" onSubmit={submit}>
        <div>
          <label className="label" htmlFor="name">Project name</label>
          <input id="name" required className="input" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
        </div>
        <div>
          <label className="label" htmlFor="topic">Research topic</label>
          <input id="topic" className="input" placeholder="e.g. Biodegradable polymeric nanoparticles for cancer therapy"
            value={form.research_topic} onChange={(e) => setForm({ ...form, research_topic: e.target.value })} />
        </div>
        <div>
          <label className="label" htmlFor="desc">Description (optional)</label>
          <textarea id="desc" rows={3} className="input" value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
        </div>
        <button className="btn" disabled={busy || !form.name}>{busy ? "Creating…" : "Create project"}</button>
      </form>
    </div>
  );
}
