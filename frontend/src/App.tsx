import { NavLink, Navigate, Route, Routes, useMatch } from "react-router-dom";
import { api, type Project } from "./api";
import { useLoad } from "./components/ui";
import Dashboard from "./pages/Dashboard";
import EvidenceMatrix from "./pages/EvidenceMatrix";
import Export from "./pages/Export";
import LiteratureReview from "./pages/LiteratureReview";
import LiteratureSearch from "./pages/LiteratureSearch";
import NewProject from "./pages/NewProject";
import PaperProfile from "./pages/PaperProfile";
import PaperUpload from "./pages/PaperUpload";
import Pipeline from "./pages/Pipeline";
import ProjectPapers from "./pages/ProjectPapers";
import ResearchGaps from "./pages/ResearchGaps";
import ResearchQuestions from "./pages/ResearchQuestions";
import Settings from "./pages/Settings";
import SimilarityAnalysis from "./pages/SimilarityAnalysis";
import Usage from "./pages/Usage";

const PROJECT_NAV = [
  ["pipeline", "Full Pipeline"],
  ["search", "Literature Search"],
  ["upload", "Paper Upload"],
  ["papers", "Papers"],
  ["matrix", "Evidence Matrix"],
  ["gaps", "Research Gaps"],
  ["questions", "Research Questions"],
  ["review", "Literature Review"],
  ["export", "Export"],
] as const;

function navCls({ isActive }: { isActive: boolean }) {
  return `block rounded-lg px-3 py-1.5 text-sm ${isActive ? "bg-blue-50 font-medium text-blue-800" : "text-gray-700 hover:bg-gray-100"}`;
}

function ProjectNav({ projectId }: { projectId: string }) {
  const { data } = useLoad(() => api.get<Project>(`/api/projects/${projectId}`), [projectId]);
  return (
    <div className="mt-5">
      <p className="px-3 text-xs font-semibold uppercase tracking-wide text-gray-500">Project</p>
      <p className="mb-2 truncate px-3 text-sm font-medium" title={data?.name}>
        {data?.name ?? "…"}
      </p>
      {PROJECT_NAV.map(([path, label]) => (
        <NavLink key={path} to={`/projects/${projectId}/${path}`} className={navCls}>
          {label}
        </NavLink>
      ))}
    </div>
  );
}

export default function App() {
  const projectMatch = useMatch("/projects/:pid/*");
  const pid = projectMatch?.params.pid !== "new" ? projectMatch?.params.pid : undefined;
  return (
    <div className="flex min-h-screen flex-col md:flex-row">
      <aside className="border-b border-black/10 bg-white p-3 md:sticky md:top-0 md:h-screen md:w-60 md:shrink-0 md:overflow-y-auto md:border-r md:border-b-0">
        <div className="mb-4 px-3">
          <p className="text-base font-bold text-blue-800">LifeSci RA</p>
          <p className="text-xs text-gray-500">Research Assistant · MVP</p>
        </div>
        <nav>
          <NavLink to="/" end className={navCls}>Dashboard</NavLink>
          <NavLink to="/projects/new" className={navCls}>New Research Project</NavLink>
          <NavLink to="/usage" className={navCls}>AI Usage</NavLink>
          <NavLink to="/settings" className={navCls}>Settings</NavLink>
          {pid && <ProjectNav projectId={pid} />}
        </nav>
      </aside>
      <main className="min-w-0 flex-1 p-4 md:p-8">
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/projects/new" element={<NewProject />} />
          <Route path="/projects/:pid" element={<Navigate to="search" replace />} />
          <Route path="/projects/:pid/pipeline" element={<Pipeline />} />
          <Route path="/projects/:pid/search" element={<LiteratureSearch />} />
          <Route path="/projects/:pid/upload" element={<PaperUpload />} />
          <Route path="/projects/:pid/papers" element={<ProjectPapers />} />
          <Route path="/projects/:pid/matrix" element={<EvidenceMatrix />} />
          <Route path="/projects/:pid/gaps" element={<ResearchGaps />} />
          <Route path="/projects/:pid/questions" element={<ResearchQuestions />} />
          <Route path="/projects/:pid/review" element={<LiteratureReview />} />
          <Route path="/projects/:pid/export" element={<Export />} />
          <Route path="/projects/:pid/papers/:paperId" element={<PaperProfile />} />
          <Route path="/projects/:pid/papers/:paperId/similarity" element={<SimilarityAnalysis />} />
          <Route path="/usage" element={<Usage />} />
          <Route path="/settings" element={<Settings />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
        <footer className="mt-10 border-t border-black/10 pt-3 text-xs text-gray-500">
          Non-commercial research assistant. Outputs are AI-assisted and require human review; similarity scores are not
          plagiarism percentages; no claim of exhaustive literature coverage.
        </footer>
      </main>
    </div>
  );
}
