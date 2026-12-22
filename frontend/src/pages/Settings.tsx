import { useState } from "react";
import { api, getToken, setToken, type Health } from "../api";
import { ErrorBox, PageHeader } from "../components/ui";

export default function Settings() {
  const [token, setLocal] = useState(getToken());
  const [status, setStatus] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [health, setHealth] = useState<Health | null>(null);

  async function save() {
    setToken(token.trim());
    setError(null);
    try {
      await api.get("/api/projects");
      setHealth(await (await fetch("/api/health")).json());
      setStatus("Token saved and accepted by the backend.");
    } catch (e) {
      setStatus(null);
      setError((e as Error).message);
    }
  }

  return (
    <div className="max-w-xl">
      <PageHeader title="Settings" subtitle="The API token is stored only in this browser and sent as a bearer header." />
      <ErrorBox error={error} />
      <div className="card space-y-3">
        <div>
          <label className="label" htmlFor="token">API token (API_TOKEN from the backend .env)</label>
          <input id="token" type="password" className="input" value={token} onChange={(e) => setLocal(e.target.value)} />
        </div>
        <button className="btn" onClick={save}>Save & test</button>
        {status && <p className="text-sm text-green-700">✓ {status}</p>}
      </div>
      {health && (
        <div className="card mt-4 text-sm">
          <p className="mb-2 font-medium">Backend status</p>
          <ul className="space-y-1 text-gray-700">
            <li>LLM: {health.llm_enabled ? `enabled (${health.models.simple} / ${health.models.complex})` : `disabled — ${health.disabled_reason}`}</li>
            <li>Embeddings: {health.embedding_mode === "openai" ? "OpenAI" : "local (ChromaDB ONNX model)"}</li>
            <li>Unpaywall OA lookup: {health.unpaywall_enabled ? "enabled" : "disabled (set UNPAYWALL_EMAIL)"}</li>
          </ul>
        </div>
      )}
    </div>
  );
}
