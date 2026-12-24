import { describe, expect, it } from "vitest";
import { initialState, reducer } from "../AppContext";
import type { Project, Session, Leader } from "../../types";

const project: Project = {
  id: "p1",
  name: "Alpha",
  description: null,
  repo_path: null,
  github_repo: null,
  agent_provider: "codex",
  status: "active",
  created_at: "",
  updated_at: "",
};
const session: Session = {
  id: "a1",
  project_id: "p1",
  session_type: "ace",
  name: "Ace",
  status: "disconnected",
  task_id: null,
  host: null,
  tmux_session: null,
  tmux_pane: null,
  alternate_on: false,
  auto_accept: false,
  created_at: "",
  updated_at: "",
};
const leader: Leader = {
  id: "l1",
  project_id: "p1",
  session_id: "s1",
  status: "paused",
  context: null,
  goal: null,
  created_at: "",
  updated_at: "",
};

describe("project agent refresh", () => {
  it("replaces only selected-project Aces and Leader, preserving other projects and roles", () => {
    const other = { ...session, id: "other", project_id: "p2" };
    const tower = { ...session, id: "tower", session_type: "tower" as const };
    const state = {
      ...initialState,
      projects: [project],
      sessions: [session, other, tower],
      leaders: { p1: leader, p2: { ...leader, project_id: "p2" } },
    };
    const pending = reducer(state, {
      type: "BEGIN_PROJECT_AGENTS",
      payload: { projectId: "p1", requestId: 1 },
    });
    const next = reducer(pending, {
      type: "SET_PROJECT_AGENTS",
      payload: {
        requestId: 1,
        projectId: "p1",
        leader: null,
        sessions: [{ ...session, id: "new" }, tower, other],
      },
    });
    expect(next.sessions.map((s) => s.id)).toEqual(["other", "tower", "new"]);
    expect(next.leaders.p1).toBeUndefined();
    expect(next.leaders.p2).toBe(state.leaders.p2);
  });
  it("does not resurrect deleted projects from in-flight requests", () => {
    expect(
      reducer(initialState, {
        type: "SET_PROJECT_AGENTS",
        payload: { projectId: "p1", requestId: 1, leader, sessions: [session] },
      }),
    ).toBe(initialState);
  });

  it("accepts a completion while a newer request is pending, then accepts the newer completion", () => {
    let state = reducer(
      {
        ...initialState,
        projects: [project],
        sessions: [session],
        leaders: { p1: leader },
      },
      {
        type: "BEGIN_PROJECT_AGENTS",
        payload: { projectId: "p1", requestId: 1 },
      },
    );
    state = reducer(state, {
      type: "BEGIN_PROJECT_AGENTS",
      payload: { projectId: "p1", requestId: 2 },
    });
    state = reducer(state, {
      type: "SET_PROJECT_AGENTS",
      payload: { projectId: "p1", requestId: 1, sessions: [], leader: null },
    });
    expect(state.sessions).toEqual([]);
    expect(state.leaders.p1).toBeUndefined();
    const fresh = reducer(state, {
      type: "SET_PROJECT_AGENTS",
      payload: { projectId: "p1", requestId: 2, sessions: [session], leader },
    });
    expect(fresh.sessions).toEqual([session]);
    expect(fresh.leaders.p1).toEqual(leader);
  });

  it("preserves live status changes without invalidating unrelated project updates", () => {
    let state = reducer(
      { ...initialState, projects: [project], sessions: [session] },
      {
        type: "BEGIN_PROJECT_AGENTS",
        payload: { projectId: "p1", requestId: 1 },
      },
    );
    state = reducer(state, {
      type: "ADD_SESSION",
      payload: { ...session, id: "other", project_id: "p2" },
    });
    const fresh = reducer(state, {
      type: "SET_PROJECT_AGENTS",
      payload: {
        projectId: "p1",
        requestId: 1,
        sessions: [{ ...session, status: "working" }],
      },
    });
    expect(fresh.sessions.find((s) => s.id === "a1")?.status).toBe("working");
    state = reducer(state, {
      type: "UPDATE_SESSION_STATUS",
      payload: { session_id: "a1", status: "error" },
    });
    const reconciled = reducer(state, {
      type: "SET_PROJECT_AGENTS",
      payload: { projectId: "p1", requestId: 1, sessions: [] },
    });
    expect(reconciled.sessions).toEqual(state.sessions);
    expect(reconciled.agentInventory?.p1?.requests).toEqual({});
  });
});
