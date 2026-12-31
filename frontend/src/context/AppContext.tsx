import {
  createContext,
  useContext,
  useReducer,
  useEffect,
  useCallback,
  type ReactNode,
} from "react";
import type {
  AppState,
  AgentInventoryState,
  Project,
  Leader,
  Session,
  SessionHeartbeat,
  Notification,
  FailureLog,
  Task,
  TaskGraph,
  UsageSummary,
  GitHubSummary,
  TowerStatus,
  TowerDetail,
  TowerProgress,
} from "../types";
import { useWebSocket, type WsMessage } from "../hooks/useWebSocket";
import { useBackendReady } from "../hooks/useBackendReady";
import { api, ApiError } from "../utils/api";

let inventoryRequestId = 0;

/** Both entry points share request ordering and independently publish successful reads. */
export async function refreshProjectAgents(
  projectId: string,
  dispatch: React.Dispatch<Action>,
): Promise<boolean> {
  const requestId = ++inventoryRequestId;
  dispatch({ type: "BEGIN_PROJECT_AGENTS", payload: { projectId, requestId } });
  const [sessions, leader] = await Promise.allSettled([
    api.get<Session[]>(`/projects/${projectId}/aces`),
    api.get<Leader | null>(`/projects/${projectId}/manager`).catch((error) => {
      if (error instanceof ApiError && error.status === 404) return null;
      throw error;
    }),
  ]);
  dispatch({
    type: "SET_PROJECT_AGENTS",
    payload: {
      projectId,
      requestId,
      ...(sessions.status === "fulfilled" ? { sessions: sessions.value } : {}),
      ...(leader.status === "fulfilled" ? { leader: leader.value } : {}),
    },
  });
  return sessions.status === "fulfilled" && leader.status === "fulfilled";
}

const isTauri =
  typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

// ---------------------------------------------------------------------------
// Initial state
// ---------------------------------------------------------------------------
export const initialState: AppState = {
  projects: [],
  leaders: {},
  sessions: [],
  tasks: {},
  taskGraphs: {},
  brainStatus: { status: "idle", message: "", active_projects: 0 },
  towerDetail: {
    state: "idle",
    current_goal: null,
    current_project_id: null,
    current_session_id: null,
    leader_session_id: null,
    leader_activity_preview: null,
  },
  towerProgress: {
    project_id: null,
    total: 0,
    done: 0,
    in_progress: 0,
    todo: 0,
    progress_pct: 0,
    all_done: false,
  },
  notifications: [],
  failureLogs: [],
  usage: { today_tokens: 0, month_tokens: 0 },
  github: {},
  heartbeats: {},
  selectedProjectId: null,
  selectedSessionId: null,
};

// ---------------------------------------------------------------------------
// Actions
// ---------------------------------------------------------------------------
type Action =
  | { type: "SET_STATE"; payload: Partial<AppState> }
  | { type: "SET_PROJECTS"; payload: Project[] }
  | { type: "SET_LEADERS"; payload: Record<string, Leader> }
  | { type: "SET_SESSIONS"; payload: Session[] }
  | { type: "SET_TASKS"; payload: Record<string, Task[]> }
  | { type: "SET_TASK_GRAPHS"; payload: Record<string, TaskGraph[]> }
  | { type: "SET_BRAIN_STATUS"; payload: TowerStatus }
  | { type: "SET_TOWER_DETAIL"; payload: Partial<TowerDetail> }
  | { type: "SET_NOTIFICATIONS"; payload: Notification[] }
  | { type: "SET_USAGE"; payload: UsageSummary }
  | { type: "SET_GITHUB"; payload: Record<string, GitHubSummary> }
  | { type: "SELECT_PROJECT"; payload: string | null }
  | { type: "SELECT_SESSION"; payload: string | null }
  | { type: "ADD_NOTIFICATION"; payload: Notification }
  | { type: "MARK_NOTIFICATION_READ"; payload: string }
  | { type: "SET_FAILURE_LOGS"; payload: FailureLog[] }
  | { type: "ADD_FAILURE_LOG"; payload: FailureLog }
  | { type: "RESOLVE_FAILURE_LOG"; payload: string }
  | { type: "SET_TOWER_PROGRESS"; payload: TowerProgress }
  | { type: "SET_HEARTBEATS"; payload: Record<string, SessionHeartbeat> }
  | { type: "UPDATE_HEARTBEAT"; payload: SessionHeartbeat }
  | {
      type: "UPDATE_SESSION_STATUS";
      payload: { session_id: string; status: string };
    }
  | { type: "ADD_PROJECT"; payload: Project }
  | { type: "UPDATE_PROJECT"; payload: Project }
  | { type: "REMOVE_PROJECT"; payload: string }
  | { type: "ADD_SESSION"; payload: Session }
  | { type: "REMOVE_SESSION"; payload: string }
  | {
      type: "BEGIN_PROJECT_AGENTS";
      payload: { projectId: string; requestId: number };
    }
  | {
      type: "SET_PROJECT_AGENTS";
      payload: {
        projectId: string;
        requestId: number;
        leader?: Leader | null;
        sessions?: Session[];
      };
    }
  | {
      type: "SET_PROJECT_TASK_GRAPHS";
      payload: { projectId: string; taskGraphs: TaskGraph[] };
    };

const emptyInventory = (): AgentInventoryState => ({
  projectRevision: 0,
  leaderRevision: 0,
  sessionRevisions: {},
  appliedSessions: 0,
  appliedLeader: 0,
  requests: {},
});

export function reducer(state: AppState, action: Action): AppState {
  const next = reduceState(state, action);
  if (
    next === state ||
    action.type === "BEGIN_PROJECT_AGENTS" ||
    action.type === "SET_PROJECT_AGENTS" ||
    (next.projects === state.projects &&
      next.leaders === state.leaders &&
      next.sessions === state.sessions)
  )
    return next;
  // Only live/non-inventory changes advance revisions. Inventory completions use
  // applied watermarks instead, so an earlier completion cannot starve a later one.
  const ids = new Set([
    ...state.projects.map((p) => p.id),
    ...next.projects.map((p) => p.id),
    ...Object.keys(state.leaders),
    ...Object.keys(next.leaders),
    ...state.sessions.map((s) => s.project_id),
    ...next.sessions.map((s) => s.project_id),
  ]);
  const agentInventory = { ...state.agentInventory };
  for (const id of ids) {
    const previous = agentInventory[id] ?? emptyInventory();
    const sessionRevisions = { ...previous.sessionRevisions };
    const before = new Map(
      state.sessions.filter((s) => s.project_id === id).map((s) => [s.id, s]),
    );
    const after = new Map(
      next.sessions.filter((s) => s.project_id === id).map((s) => [s.id, s]),
    );
    for (const sessionId of new Set([...before.keys(), ...after.keys()])) {
      if (before.get(sessionId) !== after.get(sessionId))
        sessionRevisions[sessionId] = (sessionRevisions[sessionId] ?? 0) + 1;
    }
    agentInventory[id] = {
      ...previous,
      projectRevision:
        previous.projectRevision +
        Number(
          state.projects.some((p) => p.id === id) !==
            next.projects.some((p) => p.id === id),
        ),
      leaderRevision:
        previous.leaderRevision +
        Number(state.leaders[id] !== next.leaders[id]),
      sessionRevisions,
    };
  }
  return { ...next, agentInventory };
}

function reduceState(state: AppState, action: Action): AppState {
  switch (action.type) {
    case "BEGIN_PROJECT_AGENTS": {
      const { projectId, requestId } = action.payload;
      const previous = state.agentInventory?.[projectId] ?? emptyInventory();
      return {
        ...state,
        agentInventory: {
          ...state.agentInventory,
          [projectId]: {
            ...previous,
            requests: {
              ...previous.requests,
              [requestId]: {
                projectRevision: previous.projectRevision,
                leaderRevision: previous.leaderRevision,
                sessionRevisions: previous.sessionRevisions,
              },
            },
          },
        },
      };
    }
    case "SET_PROJECT_AGENTS": {
      const { projectId, requestId, leader, sessions } = action.payload;
      const inventory = state.agentInventory?.[projectId];
      const request = inventory?.requests[requestId];
      if (!inventory || !request) return state;
      const requests = { ...inventory.requests };
      delete requests[requestId];
      const nextInventory = { ...inventory, requests };
      const result = {
        ...state,
        agentInventory: { ...state.agentInventory, [projectId]: nextInventory },
      };
      if (
        !state.projects.some((project) => project.id === projectId) ||
        request.projectRevision !== inventory.projectRevision
      )
        return result;

      // Starting another read is not evidence of freshness. Only successful
      // applied inventories supersede older reads, independently per resource.
      if (leader !== undefined && requestId > inventory.appliedLeader) {
        nextInventory.appliedLeader = requestId;
        if (request.leaderRevision === inventory.leaderRevision) {
          result.leaders = { ...state.leaders };
          if (leader) result.leaders[projectId] = leader;
          else delete result.leaders[projectId];
        }
      }
      if (sessions !== undefined && requestId > inventory.appliedSessions) {
        nextInventory.appliedSessions = requestId;
        const unchanged = (id: string) =>
          (request.sessionRevisions[id] ?? 0) ===
          (inventory.sessionRevisions[id] ?? 0);
        // Preserve only entities changed since BEGIN (including deletion
        // tombstones). Unchanged entities can be refreshed/deleted immediately.
        result.sessions = [
          ...state.sessions.filter(
            (session) =>
              session.project_id !== projectId ||
              session.session_type !== "ace" ||
              !unchanged(session.id),
          ),
          ...sessions.filter(
            (session) =>
              session.project_id === projectId &&
              session.session_type === "ace" &&
              unchanged(session.id),
          ),
        ];
      }
      return result;
    }
    case "SET_STATE":
      return { ...state, ...action.payload };
    case "SET_PROJECTS":
      return { ...state, projects: action.payload };
    case "SET_LEADERS":
      return { ...state, leaders: action.payload };
    case "SET_SESSIONS":
      return { ...state, sessions: action.payload };
    case "SET_TASKS":
      return { ...state, tasks: action.payload };
    case "SET_TASK_GRAPHS":
      return { ...state, taskGraphs: action.payload };
    case "SET_BRAIN_STATUS":
      return { ...state, brainStatus: action.payload };
    case "SET_TOWER_DETAIL":
      return {
        ...state,
        towerDetail: { ...state.towerDetail, ...action.payload },
      };
    case "SET_NOTIFICATIONS":
      return { ...state, notifications: action.payload };
    case "SET_USAGE":
      return { ...state, usage: action.payload };
    case "SET_GITHUB":
      return { ...state, github: action.payload };
    case "SELECT_PROJECT":
      return { ...state, selectedProjectId: action.payload };
    case "SELECT_SESSION":
      return { ...state, selectedSessionId: action.payload };
    case "ADD_NOTIFICATION":
      return {
        ...state,
        notifications: [action.payload, ...state.notifications],
      };
    case "MARK_NOTIFICATION_READ":
      return {
        ...state,
        notifications: state.notifications.map((n) =>
          n.id === action.payload ? { ...n, read: true } : n,
        ),
      };
    case "SET_FAILURE_LOGS":
      return { ...state, failureLogs: action.payload };
    case "ADD_FAILURE_LOG":
      return {
        ...state,
        failureLogs: [action.payload, ...state.failureLogs],
      };
    case "RESOLVE_FAILURE_LOG":
      return {
        ...state,
        failureLogs: state.failureLogs.map((f) =>
          f.id === action.payload ? { ...f, resolved: true } : f,
        ),
      };
    case "SET_TOWER_PROGRESS":
      return { ...state, towerProgress: action.payload };
    case "SET_HEARTBEATS":
      return { ...state, heartbeats: action.payload };
    case "UPDATE_HEARTBEAT":
      return {
        ...state,
        heartbeats: {
          ...state.heartbeats,
          [action.payload.session_id]: action.payload,
        },
      };
    case "UPDATE_SESSION_STATUS":
      return {
        ...state,
        sessions: state.sessions.map((s) =>
          s.id === action.payload.session_id
            ? { ...s, status: action.payload.status as Session["status"] }
            : s,
        ),
      };
    case "ADD_PROJECT":
      // Avoid duplicates — if project already exists, update it instead
      if (state.projects.some((p) => p.id === action.payload.id)) {
        return {
          ...state,
          projects: state.projects.map((p) =>
            p.id === action.payload.id ? action.payload : p,
          ),
        };
      }
      return { ...state, projects: [...state.projects, action.payload] };
    case "UPDATE_PROJECT":
      return {
        ...state,
        projects: state.projects.map((p) =>
          p.id === action.payload.id ? action.payload : p,
        ),
      };
    case "REMOVE_PROJECT":
      return {
        ...state,
        projects: state.projects.filter((p) => p.id !== action.payload),
      };
    case "ADD_SESSION":
      // Avoid duplicates
      if (state.sessions.some((s) => s.id === action.payload.id)) {
        return {
          ...state,
          sessions: state.sessions.map((s) =>
            s.id === action.payload.id ? action.payload : s,
          ),
        };
      }
      return { ...state, sessions: [...state.sessions, action.payload] };
    case "REMOVE_SESSION":
      return {
        ...state,
        sessions: state.sessions.filter((s) => s.id !== action.payload),
      };
    case "SET_PROJECT_TASK_GRAPHS":
      return {
        ...state,
        taskGraphs: {
          ...state.taskGraphs,
          [action.payload.projectId]: action.payload.taskGraphs,
        },
      };
  }
}

// ---------------------------------------------------------------------------
// Context
// ---------------------------------------------------------------------------
interface AppContextValue {
  state: AppState;
  dispatch: React.Dispatch<Action>;
  fetchAll: () => Promise<void>;
  backendReady: boolean;
  backendError: string | null;
  recheckBackend: () => void;
}

export const AppContext = createContext<AppContextValue | null>(null);

export function useAppContext(): AppContextValue {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error("useAppContext must be used within AppProvider");
  return ctx;
}

// ---------------------------------------------------------------------------
// Provider
// ---------------------------------------------------------------------------
interface AppProviderProps {
  children: ReactNode;
}

export function AppProvider({ children }: AppProviderProps) {
  const [state, dispatch] = useReducer(reducer, initialState);
  const { ready: backendReady, error: backendError, recheck: recheckBackend } = useBackendReady(isTauri);

  const fetchAll = useCallback(async () => {
    try {
      const projects = await api.get<Project[]>("/projects");
      dispatch({ type: "SET_PROJECTS", payload: projects });

      // Global polling and workspace queries use the same freshness protocol.
      await Promise.all(
        projects.map((project) => refreshProjectAgents(project.id, dispatch)),
      );

      const taskGraphResults = await Promise.allSettled(
        projects.map((p) =>
          api.get<TaskGraph[]>(`/projects/${p.id}/task-graphs`),
        ),
      );
      const taskGraphs: Record<string, TaskGraph[]> = {};
      for (let i = 0; i < projects.length; i++) {
        const r = taskGraphResults[i]!;
        if (r.status === "fulfilled") taskGraphs[projects[i]!.id] = r.value;
      }
      dispatch({ type: "SET_TASK_GRAPHS", payload: taskGraphs });

      // Fetch heartbeats
      const heartbeatList = await api.get<SessionHeartbeat[]>("/heartbeat");
      const heartbeats: Record<string, SessionHeartbeat> = {};
      for (const hb of heartbeatList) {
        heartbeats[hb.session_id] = hb;
      }
      dispatch({ type: "SET_HEARTBEATS", payload: heartbeats });

      // Fetch failure logs
      const failureLogs = await api.get<FailureLog[]>(
        "/failure-logs?limit=200",
      );
      dispatch({ type: "SET_FAILURE_LOGS", payload: failureLogs });

      // Fetch aggregate usage totals used by dashboard/usage summary cards.
      // Daily chart data is fetched by UsagePage, but the top-line counters must
      // come from the canonical aggregate endpoint so they do not remain at the
      // initial zero state while the chart already has token rows.
      const usage = await api.get<UsageSummary>("/usage/summary");
      dispatch({ type: "SET_USAGE", payload: usage });

      // Fetch tower status for panel state
      const towerStatus = await api.get<{
        state: string;
        current_goal: string | null;
        current_project_id: string | null;
        current_session_id: string | null;
        leader_session_id: string | null;
        auto_start_allowed: boolean;
      }>("/tower/status");
      dispatch({
        type: "SET_TOWER_DETAIL",
        payload: {
          state: towerStatus.state,
          current_goal: towerStatus.current_goal,
          current_project_id: towerStatus.current_project_id,
          current_session_id: towerStatus.current_session_id,
          auto_start_allowed: towerStatus.auto_start_allowed,
          leader_session_id: towerStatus.leader_session_id ?? null,
          leader_activity_preview: null,
        },
      });
    } catch {
      /* backend may not be running yet — silent fail */
    }
  }, []);

  const handleWsMessage = useCallback(
    (msg: WsMessage) => {
      if (msg.channel === "state") {
        const data = msg.data as Record<string, unknown>;
        // Handle individual session status updates from the backend
        if (data.session_destroyed && typeof data.session_id === "string") {
          dispatch({ type: "REMOVE_SESSION", payload: data.session_id });
          void fetchAll();
        } else if (
          data.sessions_updated &&
          typeof data.session_id === "string" &&
          typeof data.new_status === "string"
        ) {
          dispatch({
            type: "UPDATE_SESSION_STATUS",
            payload: { session_id: data.session_id, status: data.new_status },
          });
          if (["disconnected", "error"].includes(data.new_status)) {
            void fetchAll();
          }
        } else if (data.project_created && data.project) {
          dispatch({ type: "ADD_PROJECT", payload: data.project as Project });
        } else if (data.project_updated && data.project) {
          dispatch({
            type: "UPDATE_PROJECT",
            payload: data.project as Project,
          });
        } else if (
          data.project_deleted &&
          typeof data.project_id === "string"
        ) {
          dispatch({ type: "REMOVE_PROJECT", payload: data.project_id });
        } else if (data.session_created && data.session) {
          dispatch({ type: "ADD_SESSION", payload: data.session as Session });
        } else if (
          data.task_graphs_updated &&
          data.project_id &&
          Array.isArray(data.task_graphs)
        ) {
          dispatch({
            type: "SET_PROJECT_TASK_GRAPHS",
            payload: {
              projectId: data.project_id as string,
              taskGraphs: data.task_graphs as TaskGraph[],
            },
          });
        } else {
          dispatch({ type: "SET_STATE", payload: data as Partial<AppState> });
        }
      } else if (msg.channel === "tower") {
        const data = msg.data as Record<string, unknown>;
        if (data.type === "state_changed") {
          dispatch({
            type: "SET_TOWER_DETAIL",
            payload: {
              state: data.new_state as string,
              current_goal: (data.goal as string) ?? null,
              current_project_id: (data.project_id as string) ?? null,
            },
          });
        } else if (data.type === "tower_session") {
          dispatch({
            type: "SET_TOWER_DETAIL",
            payload: {
              current_session_id: (data.session_id as string) ?? null,
              current_project_id: (data.project_id as string) ?? null,
            },
          });
        } else if (data.type === "leader_status") {
          dispatch({
            type: "SET_TOWER_DETAIL",
            payload: {
              leader_session_id: (data.session_id as string) ?? null,
            },
          });
        } else if (data.type === "progress") {
          dispatch({
            type: "SET_TOWER_PROGRESS",
            payload: {
              project_id: (data.project_id as string) ?? null,
              total: (data.total as number) ?? 0,
              done: (data.done as number) ?? 0,
              in_progress: (data.in_progress as number) ?? 0,
              todo: (data.todo as number) ?? 0,
              progress_pct: (data.progress_pct as number) ?? 0,
              all_done: (data.all_done as boolean) ?? false,
              task_states: (data.task_states as Record<string, number>) ?? {},
              runtime_states:
                (data.runtime_states as Record<string, number>) ?? {},
              delivery_states:
                (data.delivery_states as Record<string, number>) ?? {},
              blocked: (data.blocked as number) ?? 0,
              dispatch_unverified: (data.dispatch_unverified as number) ?? 0,
            },
          });
        } else if (data.type === "leader_activity") {
          dispatch({
            type: "SET_TOWER_DETAIL",
            payload: {
              leader_activity_preview: (data.preview as string) ?? null,
            },
          });
        }
      } else if (msg.channel === "heartbeat") {
        const data = msg.data as {
          session_id: string;
          health: "alive" | "stale" | "stopped";
          last_heartbeat_at?: string;
        };
        if (data.session_id) {
          dispatch({
            type: "UPDATE_HEARTBEAT",
            payload: {
              session_id: data.session_id,
              health: data.health,
              last_heartbeat_at:
                data.last_heartbeat_at ?? new Date().toISOString(),
              registered_at: "",
              updated_at: new Date().toISOString(),
            },
          });
        }
      } else if (msg.channel === "failure_logs") {
        const data = msg.data as Record<string, unknown>;
        if (data.new) {
          dispatch({
            type: "ADD_FAILURE_LOG",
            payload: data.new as FailureLog,
          });
        }
        if (typeof data.resolved === "string") {
          dispatch({ type: "RESOLVE_FAILURE_LOG", payload: data.resolved });
        }
      }
    },
    [fetchAll],
  );

  useWebSocket({
    channels: ["state", "failure_logs", "tower", "heartbeat"],
    onMessage: handleWsMessage,
  });

  useEffect(() => {
    if (backendReady) {
      void fetchAll();
    }
  }, [fetchAll, backendReady]);

  useEffect(() => {
    if (!backendReady) return;
    const refresh = window.setInterval(() => {
      void fetchAll();
    }, 15000);
    return () => window.clearInterval(refresh);
  }, [fetchAll, backendReady]);

  return (
    <AppContext.Provider
      value={{ state, dispatch, fetchAll, backendReady, backendError, recheckBackend }}
    >
      {children}
    </AppContext.Provider>
  );
}
