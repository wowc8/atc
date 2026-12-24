import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { useEffect } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AppProvider, useAppContext } from "../AppContext";
import { api, ApiError } from "../../utils/api";
import type { Leader, Project, Session } from "../../types";
import type { WsMessage } from "../../hooks/useWebSocket";
import {
  ExpandTerminalButton,
  TerminalSlot,
  TerminalWorkspaceProvider,
} from "../../components/terminal/TerminalWorkspace";

const probes = vi.hoisted(() => ({
  onMessage: (_message: WsMessage) => {},
  created: [] as string[],
  disposed: [] as string[],
  deactivate: vi.fn(),
}));
vi.mock("../../hooks/useBackendReady", () => ({
  useBackendReady: () => ({ ready: true, error: null }),
}));
vi.mock("../../hooks/useWebSocket", () => ({
  useWebSocket: ({
    onMessage,
  }: {
    onMessage: (message: WsMessage) => void;
  }) => {
    probes.onMessage = onMessage;
  },
}));
vi.mock("../../hooks/useTerminal", () => ({
  useTerminal: ({ channel }: { channel: string }) => {
    useEffect(() => {
      probes.created.push(channel);
      return () => {
        probes.disposed.push(channel);
      };
    }, [channel]);
    return {
      deactivate: probes.deactivate,
      attachRef: (node: HTMLDivElement | null) => {
        if (node) node.dataset.channel = channel;
      },
    };
  },
}));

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
const ace: Session = {
  id: "a1",
  project_id: "p1",
  session_type: "ace",
  name: "Ace",
  status: "working",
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
  session_id: "leader-old",
  status: "managing",
  context: null,
  goal: null,
  created_at: "",
  updated_at: "",
};
let context: ReturnType<typeof useAppContext>;
function Consumer() {
  context = useAppContext();
  return (
    <TerminalWorkspaceProvider>
      <TerminalSlot
        channel={
          context.state.sessions[0]
            ? `terminal:${context.state.sessions[0]?.id}`
            : undefined
        }
      />
      <ExpandTerminalButton projectId="p1" agentId="leader" label="Leader" />
    </TerminalWorkspaceProvider>
  );
}
function fixture() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <AppProvider>
        <Consumer />
      </AppProvider>
    </QueryClientProvider>,
  );
}
function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}
async function loaded() {
  await waitFor(() => expect(context.state.sessions).toEqual([ace]));
  await waitFor(() => expect(context.state.leaders.p1).toEqual(leader));
}
function ws(data: Record<string, unknown>) {
  probes.onMessage({ channel: "state", data } as WsMessage);
}

beforeEach(() => {
  vi.restoreAllMocks();
  probes.created.length = 0;
  probes.disposed.length = 0;
  vi.spyOn(api, "get").mockImplementation(async (path) => {
    if (path === "/projects") return [project] as never;
    if (path.endsWith("/aces")) return [ace] as never;
    if (path.endsWith("/manager")) return leader as never;
    return [] as never;
  });
});

describe("shared global/workspace inventory freshness", () => {
  it.each([404, 500])(
    "global refresh accepts Aces when manager returns %s",
    async (status) => {
      fixture();
      await loaded();
      vi.spyOn(api, "get").mockImplementation(async (path) => {
        if (path === "/projects") return [project] as never;
        if (path.endsWith("/aces")) return [{ ...ace, id: "new-ace" }] as never;
        if (path.endsWith("/manager"))
          throw new ApiError(status, "manager unavailable");
        return [] as never;
      });
      await act(async () => {
        await context.fetchAll();
      });
      expect(context.state.sessions.map((s) => s.id)).toEqual(["new-ace"]);
      if (status === 404) expect(context.state.leaders.p1).toBeUndefined();
      else expect(context.state.leaders.p1).toEqual(leader);
    },
  );

  it("a failed Ace read retains history but does not discard a successful manager update", async () => {
    fixture();
    await loaded();
    vi.spyOn(api, "get").mockImplementation(async (path) => {
      if (path === "/projects") return [project] as never;
      if (path.endsWith("/aces")) throw new ApiError(500, "unavailable");
      if (path.endsWith("/manager"))
        return { ...leader, session_id: "leader-new" } as never;
      return [] as never;
    });
    await act(async () => {
      await context.fetchAll();
    });
    expect(context.state.sessions).toEqual([ace]);
    expect(context.state.leaders.p1?.session_id).toBe("leader-new");
    expect(probes.disposed).not.toContain("terminal:a1");
  });

  it("rejects a pre-WebSocket response without removing newer Ace/Leader owners; fresh deletion disposes them", async () => {
    const view = fixture();
    await loaded();
    const oldAces = deferred<Session[]>();
    const oldManager = deferred<Leader | null>();
    vi.spyOn(api, "get").mockImplementation((path) => {
      if (path.endsWith("/aces")) return oldAces.promise as never;
      if (path.endsWith("/manager")) return oldManager.promise as never;
      return Promise.resolve([]) as never;
    });
    fireEvent.click(screen.getByRole("button", { name: "Expand Leader" }));
    await waitFor(() =>
      expect(api.get).toHaveBeenCalledWith("/projects/p1/manager"),
    );
    const newAce = { ...ace, id: "a-new", name: "New Ace" };
    const newLeader = { ...leader, session_id: "leader-new", status: "paused" };
    act(() => {
      ws({ session_created: true, session: newAce });
      ws({ leaders: { p1: newLeader } });
    });
    fireEvent.click(screen.getByRole("tab", { name: "New Ace · working" }));
    fireEvent.click(screen.getByRole("tab", { name: "Leader · paused" }));
    const aceHost = view.container.querySelector(
      '[data-channel="terminal:a-new"]',
    );
    const leaderHost = view.container.querySelector(
      '[data-channel="terminal:leader-new"]',
    );
    expect(aceHost).not.toBeNull();
    expect(leaderHost).not.toBeNull();
    await act(async () => {
      oldAces.resolve([]);
      oldManager.resolve(leader);
    });
    // The unchanged old Ace is deleted; only the newer live creation is protected.
    expect(context.state.sessions.map((s) => s.id)).toEqual(["a-new"]);
    expect(context.state.leaders.p1).toEqual(newLeader);
    expect(view.container.contains(aceHost)).toBe(true);
    expect(view.container.contains(leaderHost)).toBe(true);
    expect(probes.disposed).not.toContain("terminal:a-new");
    expect(probes.disposed).not.toContain("terminal:leader-new");
    expect(probes.created.filter((c) => c === "terminal:a-new")).toHaveLength(
      1,
    );
    vi.spyOn(api, "get").mockImplementation(async (path) => {
      if (path === "/projects") return [project] as never;
      if (path.endsWith("/manager")) throw new ApiError(404, "No manager");
      return [] as never;
    });
    await act(async () => {
      await context.fetchAll();
    });
    expect(context.state.sessions).toEqual([]);
    expect(context.state.leaders.p1).toBeUndefined();
    expect(probes.disposed.filter((c) => c === "terminal:a-new")).toHaveLength(
      1,
    );
    expect(
      probes.disposed.filter((c) => c === "terminal:leader-new"),
    ).toHaveLength(1);
  });

  it.each(["global", "workspace"])(
    "an older %s response cannot overwrite a later inventory request",
    async (older) => {
      fixture();
      await loaded();
      const oldAces = deferred<Session[]>();
      const oldManager = deferred<Leader | null>();
      let aceReads = 0;
      let managerReads = 0;
      vi.spyOn(api, "get").mockImplementation(async (path) => {
        if (path === "/projects") return [project] as never;
        if (path.endsWith("/aces"))
          return (
            ++aceReads === 1 ? oldAces.promise : [{ ...ace, id: "latest" }]
          ) as never;
        if (path.endsWith("/manager"))
          return (
            ++managerReads === 1
              ? oldManager.promise
              : { ...leader, session_id: "latest-leader" }
          ) as never;
        return [] as never;
      });
      let globalRead: Promise<void>;
      if (older === "global") {
        act(() => {
          globalRead = context.fetchAll();
        });
        await waitFor(() => expect(aceReads).toBe(1));
        fireEvent.click(screen.getByRole("button", { name: "Expand Leader" }));
      } else {
        fireEvent.click(screen.getByRole("button", { name: "Expand Leader" }));
        await waitFor(() => expect(aceReads).toBe(1));
        act(() => {
          globalRead = context.fetchAll();
        });
      }
      await waitFor(() => expect(context.state.sessions[0]?.id).toBe("latest"));
      await act(async () => {
        oldAces.resolve([]);
        oldManager.resolve(null);
        await globalRead!;
      });
      expect(context.state.sessions[0]?.id).toBe("latest");
      expect(context.state.leaders.p1?.session_id).toBe("latest-leader");
    },
  );
});
