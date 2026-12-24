import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  useId,
  type ReactNode,
  type KeyboardEvent,
} from "react";
import { createPortal } from "react-dom";
import { useQuery } from "@tanstack/react-query";
import { api, ApiError } from "../../utils/api";
import type { Leader, Session } from "../../types";
import { useAppContext } from "../../context/AppContext";
import { useTerminal } from "../../hooks/useTerminal";
import "./TerminalWorkspace.css";

/** Mount per selection so even a previously cached project is refreshed on return. */
function ProjectAgentsRefresh({ projectId }: { projectId: string }) {
  const { dispatch } = useAppContext();
  const { data, isError, isFetching } = useQuery({
    queryKey: ["terminal-workspace-agents", projectId],
    queryFn: async () => {
      const [leader, sessions] = await Promise.all([
        api
          .get<Leader | null>(`/projects/${projectId}/manager`)
          .catch((error) => {
            if (error instanceof ApiError && error.status === 404) return null;
            throw error;
          }),
        api.get<Session[]>(`/projects/${projectId}/aces`),
      ]);
      return { projectId, leader, sessions };
    },
    staleTime: 0,
    refetchOnMount: "always",
    refetchInterval: 15000,
    retry: false,
  });
  useEffect(() => {
    // Never republish an older cached identity while its fresh read is pending.
    if (data && !isFetching && !isError)
      dispatch({ type: "SET_PROJECT_AGENTS", payload: data });
  }, [data, isFetching, isError, dispatch]);
  return isError ? (
    <p role="alert">
      Could not refresh project agents. Retained data may be stale; restore view
      to manage this project.
    </p>
  ) : null;
}

type Selection = { projectId?: string; agentId?: string };
type Target = { element: HTMLDivElement; priority: number };
interface WorkspaceContext {
  open: (selection: Selection) => void;
  register: (channel: string, target: Target) => () => void;
}
const Context = createContext<WorkspaceContext | null>(null);

/** One owner per retained channel, at most for the app shell lifetime. Moving its DOM host
 * never reopens xterm, reconnects the socket, or requests replacement history. */
function PooledTerminal({
  channel,
  targets,
}: {
  channel: string;
  targets: Target[];
}) {
  const [host] = useState(() => document.createElement("div"));
  const parking = useRef<HTMLDivElement>(null);
  const { attachRef } = useTerminal({ channel });
  useLayoutEffect(() => {
    host.className = "terminal-workspace__host";
    const target = [...targets].sort((a, b) => b.priority - a.priority)[0];
    if (target) {
      host.style.width = "100%";
      host.style.height = "100%";
      target.element.appendChild(host);
    } else {
      const bounds = host.getBoundingClientRect();
      host.style.width = `${bounds.width || 800}px`;
      host.style.height = `${bounds.height || 400}px`;
      parking.current?.appendChild(host);
    }
  }, [host, targets]);
  useEffect(() => () => host.remove(), [host]);
  return (
    <>
      <div
        className="terminal-workspace__parking"
        ref={parking}
        aria-hidden="true"
        inert
      />
      {createPortal(
        <div className="terminal-workspace__xterm" ref={attachRef} />,
        host,
      )}
    </>
  );
}

/** A destination, not a terminal owner. Higher-priority expanded slots win. */
export function TerminalSlot({
  channel,
  className = "",
  priority = 0,
}: {
  channel?: string;
  className?: string;
  priority?: number;
}) {
  const context = useContext(Context);
  const ref = useRef<HTMLDivElement>(null);
  const register = context?.register;
  useLayoutEffect(() => {
    if (channel && ref.current && register)
      return register(channel, { element: ref.current, priority });
  }, [channel, priority, register]);
  return <div className={`terminal-slot ${className}`} ref={ref} />;
}

export function ExpandTerminalButton({
  projectId,
  agentId,
  label,
}: Selection & { label: string }) {
  const context = useContext(Context);
  return (
    <button
      type="button"
      className="terminal-expand"
      aria-label={`Expand ${label}`}
      title={`Expand ${label} terminal`}
      onClick={() => context?.open({ projectId, agentId })}
    >
      {label} <span aria-hidden="true">⤢</span>
    </button>
  );
}

function tabKeys(event: KeyboardEvent<HTMLDivElement>) {
  const tabs = Array.from(
    event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]'),
  );
  const current = tabs.indexOf(document.activeElement as HTMLButtonElement);
  let next: number;
  switch (event.key) {
    case "ArrowRight":
      next = (current + 1) % tabs.length;
      break;
    case "ArrowLeft":
      next = (current - 1 + tabs.length) % tabs.length;
      break;
    case "Home":
      next = 0;
      break;
    case "End":
      next = tabs.length - 1;
      break;
    default:
      return;
  }
  event.preventDefault();
  tabs[next]?.focus();
  tabs[next]?.click();
}

export function TerminalWorkspaceProvider({
  children,
  routeKey = "",
}: {
  children: ReactNode;
  routeKey?: string;
}) {
  const { state } = useAppContext();
  const id = useId();
  const panelId = `${id}-panel`;
  const projectTabId = (projectId?: string) =>
    `${id}-project-${projectId ?? "tower"}`;
  const agentTabId = (agentId: string) => `${id}-agent-${agentId}`;
  const [selection, setSelection] = useState<Selection | null>(null);
  const [pool, setPool] = useState<Record<string, Target[]>>({});
  const lastAgent = useRef<Record<string, string>>({});
  const restoreFocus = useRef<HTMLElement | null>(null);
  const workspaceRef = useRef<HTMLElement>(null);
  useEffect(() => {
    setSelection(null);
  }, [routeKey]);
  const expanded = selection !== null;
  useEffect(() => {
    if (expanded)
      workspaceRef.current
        ?.querySelector<HTMLButtonElement>('[role="tab"][aria-selected="true"]')
        ?.focus({ preventScroll: true });
  }, [expanded]);
  const register = useCallback((channel: string, target: Target) => {
    setPool((previous) => ({
      ...previous,
      [channel]: [...(previous[channel] ?? []), target],
    }));
    return () =>
      setPool((previous) =>
        previous[channel]
          ? {
              ...previous,
              [channel]: previous[channel].filter((t) => t !== target),
            }
          : previous,
      );
  }, []);
  // Keep history for retained records (including stopped/error Aces), not for
  // deleted agents/projects or superseded Tower/Leader session identities.
  useEffect(() => {
    const projects = new Set(state.projects.map((project) => project.id));
    const retained = new Set(
      [
        state.towerDetail.current_session_id,
        ...Object.entries(state.leaders)
          .filter(([projectId]) => projects.has(projectId))
          .map(([, leader]) => leader?.session_id),
        ...state.sessions
          .filter(
            (session) =>
              session.session_type === "ace" &&
              projects.has(session.project_id),
          )
          .map((session) => session.id),
      ]
        .filter(Boolean)
        .map((sessionId) => `terminal:${sessionId}`),
    );
    setPool((previous) => {
      const entries = Object.entries(previous).filter(([channel]) =>
        retained.has(channel),
      );
      return entries.length === Object.keys(previous).length
        ? previous
        : Object.fromEntries(entries);
    });
    for (const projectId of Object.keys(lastAgent.current)) {
      if (!projects.has(projectId)) delete lastAgent.current[projectId];
    }
  }, [
    state.projects,
    state.leaders,
    state.sessions,
    state.towerDetail.current_session_id,
  ]);
  const open = useCallback((next: Selection) => {
    restoreFocus.current = document.activeElement as HTMLElement;
    if (next.projectId && next.agentId)
      lastAgent.current[next.projectId] = next.agentId;
    setSelection(next);
  }, []);
  const restore = useCallback(() => {
    setSelection(null);
    requestAnimationFrame(() =>
      restoreFocus.current?.focus({ preventScroll: true }),
    );
  }, []);
  const project = state.projects.find((p) => p.id === selection?.projectId);
  const leader = project ? state.leaders[project.id] : undefined;
  const aces = state.sessions.filter(
    (s) => s.project_id === project?.id && s.session_type === "ace",
  );
  const agentId =
    selection?.agentId ??
    (project ? lastAgent.current[project.id] : undefined) ??
    "leader";
  const ace = aces.find((s) => s.id === agentId);
  const sessionId = selection?.projectId
    ? agentId === "leader"
      ? leader?.session_id
      : ace?.id
    : state.towerDetail.current_session_id;
  const status = selection?.projectId
    ? agentId === "leader"
      ? leader?.status
      : ace?.status
    : state.towerDetail.state;
  const missing = selection?.projectId && !project;
  const selectProject = (projectId?: string) =>
    setSelection(
      projectId
        ? { projectId, agentId: lastAgent.current[projectId] ?? "leader" }
        : {},
    );
  const selectAgent = (id: string) => {
    if (project) lastAgent.current[project.id] = id;
    setSelection({ projectId: project?.id, agentId: id });
  };
  return (
    <Context.Provider value={{ open, register }}>
      <div className="terminal-workspace-shell">
        <div
          className="terminal-workspace-original"
          style={{ visibility: selection ? "hidden" : undefined }}
          inert={selection ? true : undefined}
          aria-hidden={selection ? true : undefined}
        >
          {children}
        </div>
        {selection && (
          <section
            ref={workspaceRef}
            className="terminal-workspace"
            role="region"
            aria-label="Expanded terminal workspace"
            onKeyDown={(e) => {
              if (e.key === "Escape" && e.target === e.currentTarget) restore();
            }}
          >
            <header>
              <div
                role="tablist"
                aria-label="Tower and projects"
                onKeyDown={tabKeys}
              >
                <button
                  role="tab"
                  id={projectTabId()}
                  aria-controls={panelId}
                  aria-selected={!selection.projectId}
                  tabIndex={!project ? 0 : -1}
                  onClick={() => selectProject()}
                >
                  Tower
                </button>
                {state.projects.map((p) => (
                  <button
                    role="tab"
                    id={projectTabId(p.id)}
                    aria-controls={panelId}
                    key={p.id}
                    aria-selected={selection.projectId === p.id}
                    tabIndex={selection.projectId === p.id ? 0 : -1}
                    onClick={() => selectProject(p.id)}
                    title={p.name}
                  >
                    {p.name}
                  </button>
                ))}
              </div>
              <button className="btn btn-secondary btn-sm" onClick={restore}>
                Restore view
              </button>
            </header>
            {project && (
              <div
                role="tablist"
                aria-label="Project agents"
                onKeyDown={tabKeys}
              >
                <button
                  role="tab"
                  id={agentTabId("leader")}
                  aria-controls={panelId}
                  aria-selected={agentId === "leader"}
                  tabIndex={agentId === "leader" ? 0 : -1}
                  onClick={() => selectAgent("leader")}
                >
                  Leader · {leader?.status ?? "missing"}
                </button>
                {aces.map((s) => (
                  <button
                    role="tab"
                    id={agentTabId(s.id)}
                    aria-controls={panelId}
                    key={s.id}
                    aria-selected={agentId === s.id}
                    tabIndex={agentId === s.id ? 0 : -1}
                    onClick={() => selectAgent(s.id)}
                  >
                    {s.name} · {s.status}
                  </button>
                ))}
              </div>
            )}
            {project && (
              <ProjectAgentsRefresh key={project.id} projectId={project.id} />
            )}
            <div
              id={`${id}-status`}
              className="terminal-workspace__status"
              role="status"
            >
              {missing
                ? "Project no longer available"
                : `${project ? (agentId === "leader" ? "Leader" : `Ace: ${ace?.name ?? "missing"}`) : "Tower"} · ${status ?? "missing"}`}
              . Browsing does not start or stop agents.
            </div>
            <div
              id={panelId}
              className="terminal-workspace__panel"
              role="tabpanel"
              aria-labelledby={
                missing
                  ? `${id}-status`
                  : `${projectTabId(selection.projectId)}${project && (agentId === "leader" || ace) ? ` ${agentTabId(agentId)}` : ""}`
              }
              tabIndex={0}
            >
              {sessionId && !missing ? (
                <TerminalSlot channel={`terminal:${sessionId}`} priority={10} />
              ) : (
                <p>
                  No terminal session available. Restore view to manage this
                  agent.
                </p>
              )}
            </div>
          </section>
        )}
        {Object.entries(pool).map(([channel, targets]) => (
          <PooledTerminal key={channel} channel={channel} targets={targets} />
        ))}
      </div>
    </Context.Provider>
  );
}
