import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import ContextHub from "../components/context/ContextHub";
import { useAppContext } from "../context/AppContext";
import type { ContextScope } from "../types";
import { api } from "../utils/api";
import "./ContextPage.css";

interface SavedMemoryEntry {
  id: string;
  key: string;
  value: string;
  project_id: string | null;
}

function SavedTowerMemory() {
  const { state } = useAppContext();
  const {
    data = [],
    isLoading,
    error,
  } = useQuery({
    queryKey: ["saved-tower-memory"],
    queryFn: () => api.get<SavedMemoryEntry[]>("/tower/memory"),
    refetchInterval: 5000,
  });
  return (
    <section
      className="panel context-page__sources"
      aria-label="Saved Tower memory"
    >
      <h2>Saved Tower memory</h2>
      <p>
        Read-only saved memory from tower_memory, separate from Global context
        entries.
      </p>
      {isLoading ? (
        <p>Loading saved memory...</p>
      ) : error ? (
        <p role="alert">Failed to load saved memory: {error.message}</p>
      ) : data.length === 0 ? (
        <p>No saved Tower memory.</p>
      ) : (
        data.map((entry) => (
          <details key={entry.id}>
            <summary>
              {entry.key} —{" "}
              {entry.project_id
                ? (state.projects.find((p) => p.id === entry.project_id)
                    ?.name ?? entry.project_id)
                : "Global"}
            </summary>
            <pre>{entry.value}</pre>
          </details>
        ))
      )}
    </section>
  );
}

export default function ContextPage() {
  const { state } = useAppContext();
  const [scope, setScope] = useState<ContextScope>("global");
  const [selectedProject, setSelectedProject] = useState("");
  const [selectedAce, setSelectedAce] = useState("");
  // Do not fall back to the Tower's project or a different session owner.
  const projectId = state.projects.some((p) => p.id === selectedProject)
    ? selectedProject
    : undefined;
  const aces = state.sessions.filter(
    (s) => s.project_id === projectId && s.session_type === "ace",
  );
  const sessionId =
    scope === "tower"
      ? (state.towerDetail.current_session_id ?? undefined)
      : scope === "leader" && projectId
        ? (state.leaders[projectId]?.session_id ?? undefined)
        : scope === "ace"
          ? aces.find((s) => s.id === selectedAce)?.id
          : undefined;
  const needsProject =
    scope === "project" || scope === "leader" || scope === "ace";

  return (
    <div className="context-page" data-testid="context-page">
      <h1>Context</h1>
      <p>
        Browse saved entries by owner. These are not a filesystem scan or a live
        view of an agent's prompt.
      </p>
      <div className="panel">
        <div className="context-page__owners">
          <label htmlFor="context-scope">Context scope</label>
          <select
            id="context-scope"
            value={scope}
            onChange={(e) => setScope(e.target.value as ContextScope)}
          >
            <option value="global">Global</option>
            <option value="project">Project</option>
            <option value="tower">Tower</option>
            <option value="leader">Leader</option>
            <option value="ace">Ace</option>
          </select>
          {needsProject && (
            <>
              <label htmlFor="context-project-owner">Project owner</label>
              <select
                id="context-project-owner"
                value={projectId ?? ""}
                onChange={(e) => {
                  setSelectedProject(e.target.value);
                  setSelectedAce("");
                }}
              >
                <option value="">Select a project</option>
                {state.projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                    {p.status === "archived" ? " (archived)" : ""}
                  </option>
                ))}
              </select>
            </>
          )}
          {scope === "ace" && (
            <>
              <label htmlFor="context-ace-owner">Ace owner</label>
              <select
                id="context-ace-owner"
                value={sessionId ?? ""}
                onChange={(e) => setSelectedAce(e.target.value)}
                disabled={!projectId}
              >
                <option value="">Select an Ace</option>
                {aces.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name} ({s.id})
                  </option>
                ))}
              </select>
            </>
          )}
        </div>
        <p data-testid="context-owner">
          Owner:{" "}
          {scope === "global"
            ? "Global"
            : scope === "project"
              ? (projectId ?? "No project selected")
              : (sessionId ?? "No session selected or available")}
        </p>
        <ContextHub
          key={`${scope}:${projectId ?? ""}:${sessionId ?? ""}`}
          scope={scope}
          projectId={projectId}
          sessionId={sessionId}
        />
      </div>
      {scope === "global" && <SavedTowerMemory />}
      <section className="panel context-page__sources">
        <h2>File-based context</h2>
        <p>
          ATC deploys managed instruction files (AGENTS.md / CLAUDE.md), but the
          current API does not expose their saved contents or manifests.
          Repository files and arbitrary local paths are not discovered here.
        </p>
      </section>
    </div>
  );
}
