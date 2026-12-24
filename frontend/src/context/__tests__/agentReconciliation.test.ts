import { describe, expect, it } from "vitest";
import { initialState, reducer } from "../AppContext";
import type { AppState, Leader, Project, Session } from "../../types";

const project = { id: "p1" } as Project;
const ace = {
  id: "a1",
  project_id: "p1",
  session_type: "ace",
  status: "working",
} as Session;
const leader = { id: "l1", project_id: "p1", session_id: "old" } as Leader;
const seed = (): AppState => ({
  ...initialState,
  projects: [project],
  sessions: [ace],
  leaders: { p1: leader },
});
const begin = (state: AppState, requestId: number) =>
  reducer(state, {
    type: "BEGIN_PROJECT_AGENTS",
    payload: { projectId: "p1", requestId },
  });
const complete = (
  state: AppState,
  requestId: number,
  data: { sessions?: Session[]; leader?: Leader | null },
) =>
  reducer(state, {
    type: "SET_PROJECT_AGENTS",
    payload: { projectId: "p1", requestId, ...data },
  });
const activity = (state: AppState) =>
  reducer(state, {
    type: "UPDATE_SESSION_STATUS",
    payload: { session_id: "a1", status: "idle" },
  });

describe("inventory reconciliation liveness", () => {
  it("makes progress on every completion when requests repeatedly overlap (15s polls / 16s latency)", () => {
    let state = begin(seed(), 1);
    for (let id = 1; id <= 8; id++) {
      state = begin(state, id + 1);
      state = complete(state, id, {
        sessions: [{ ...ace, name: `read-${id}` }],
        leader: { ...leader, session_id: `read-${id}` },
      });
      expect(state.sessions[0]?.name).toBe(`read-${id}`);
      expect(state.leaders.p1?.session_id).toBe(`read-${id}`);
    }
  });

  it("continuous Ace activity cannot starve Leader replacement or deletion", () => {
    let state = seed();
    for (let id = 1; id <= 6; id++) {
      state = activity(begin(state, id));
      state = complete(state, id, {
        sessions: [],
        leader: id % 2 ? { ...leader, session_id: `read-${id}` } : null,
      });
      expect(state.sessions).toHaveLength(1);
      expect(state.sessions[0]?.status).toBe("idle");
      expect(state.leaders.p1?.session_id).toBe(
        id % 2 ? `read-${id}` : undefined,
      );
    }
  });

  it("preserves changed/new entities and tombstones while merging and deleting unchanged entities", () => {
    let state = begin(
      {
        ...seed(),
        sessions: [
          ace,
          { ...ace, id: "delete-me" },
          { ...ace, id: "removed" },
          { ...ace, id: "update-me" },
        ],
      },
      1,
    );
    state = activity(state);
    state = reducer(state, {
      type: "ADD_SESSION",
      payload: { ...ace, id: "new" },
    });
    state = reducer(state, { type: "REMOVE_SESSION", payload: "removed" });
    state = reducer(state, {
      type: "SET_LEADERS",
      payload: { p1: { ...leader, session_id: "live" } },
    });
    state = complete(state, 1, {
      sessions: [
        { ...ace, status: "error" },
        { ...ace, id: "removed" },
        { ...ace, id: "update-me", name: "fresh" },
      ],
      leader: null,
    });
    expect(state.sessions.map((s) => s.id).sort()).toEqual([
      "a1",
      "new",
      "update-me",
    ]);
    expect(state.sessions.find((s) => s.id === "a1")?.status).toBe("idle");
    expect(state.sessions.find((s) => s.id === "update-me")?.name).toBe(
      "fresh",
    );
    expect(state.leaders.p1?.session_id).toBe("live");
    state = complete(begin(state, 2), 2, { sessions: [], leader: null });
    expect(state.sessions).toEqual([]);
    expect(state.leaders.p1).toBeUndefined();
  });

  it("orders successful resources independently when newer reads partially fail", () => {
    let state = begin(begin(seed(), 1), 2);
    state = complete(state, 2, { sessions: [{ ...ace, name: "newest" }] });
    state = complete(state, 1, {
      sessions: [],
      leader: { ...leader, session_id: "successful-older" },
    });
    expect(state.sessions[0]?.name).toBe("newest");
    expect(state.leaders.p1?.session_id).toBe("successful-older");
  });

  it("does not let a pre-removal request affect a recreated project", () => {
    let state = begin(seed(), 1);
    state = reducer(state, { type: "REMOVE_PROJECT", payload: "p1" });
    state = reducer(state, { type: "ADD_PROJECT", payload: project });
    state = complete(state, 1, { sessions: [], leader: null });
    expect(state.sessions).toEqual([ace]);
    expect(state.leaders.p1).toEqual(leader);
  });
});
