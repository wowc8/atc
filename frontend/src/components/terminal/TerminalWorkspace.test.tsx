import { fireEvent, render, screen, act } from "@testing-library/react";
import { useEffect, useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, it, expect, vi } from "vitest";
import { initialState } from "../../context/AppContext";
import {
  TerminalWorkspaceProvider,
  TerminalSlot,
  ExpandTerminalButton,
} from "./TerminalWorkspace";

const probes = vi.hoisted(() => ({
  created: [] as string[],
  disposed: [] as string[],
  patch: {} as Record<string, unknown>,
  dispatch: vi.fn(),
  deactivate: vi.fn(),
  get: vi.fn(async () => null),
}));
vi.mock("../../utils/api", async (load) => ({
  ...(await load<object>()),
  api: { get: probes.get },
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
vi.mock("../../context/AppContext", async (load) => ({
  ...(await load<object>()),
  useAppContext: () => ({
    state: {
      ...initialState,
      projects: [
        { id: "p1", name: "Alpha" },
        { id: "p2", name: "Beta" },
      ],
      leaders: {
        p1: { session_id: "l1", status: "managing" },
        p2: { session_id: "l2", status: "paused" },
      },
      sessions: [
        {
          id: "a1",
          project_id: "p1",
          session_type: "ace",
          name: "Ace One",
          status: "working",
          tmux_pane: "%1",
        },
        {
          id: "not-ace",
          project_id: "p1",
          session_type: "tower",
          name: "Wrong role",
        },
      ],
      towerDetail: {
        ...initialState.towerDetail,
        current_session_id: "t1",
        state: "managing",
      },
      ...probes.patch,
    },
    dispatch: probes.dispatch,
  }),
}));

function Fixture() {
  const [client] = useState(() => new QueryClient());
  return (
    <QueryClientProvider client={client}>
      <TerminalWorkspaceProvider>
        <div data-testid="original-route">
          <input aria-label="Route draft" defaultValue="keep this" />
          <TerminalSlot channel="terminal:a1" />
          <ExpandTerminalButton projectId="p1" agentId="a1" label="Ace One" />
          <ExpandTerminalButton label="Tower" />
        </div>
      </TerminalWorkspaceProvider>
    </QueryClientProvider>
  );
}

describe("expanded terminal workspace", () => {
  beforeEach(() => {
    probes.patch = {};
    probes.created.length = 0;
    probes.disposed.length = 0;
    probes.get.mockClear();
    probes.dispatch.mockClear();
    probes.deactivate.mockClear();
  });
  it("moves the same terminal DOM, remembers project agent, and restores the mounted route", async () => {
    probes.created.length = 0;
    probes.disposed.length = 0;
    const view = render(<Fixture />);
    const original = view.container.querySelector(
      '[data-channel="terminal:a1"]',
    );
    const beforeMove = probes.deactivate.mock.calls.length;
    fireEvent.click(screen.getByRole("button", { name: "Expand Ace One" }));
    expect(probes.deactivate.mock.calls.length).toBeGreaterThan(beforeMove);
    const workspace = screen.getByRole("region", {
      name: "Expanded terminal workspace",
    });
    expect(workspace.contains(original)).toBe(true);
    expect(screen.getAllByRole("tab").map((t) => t.textContent)).toEqual([
      "Tower",
      "Alpha",
      "Beta",
      "Leader · managing",
      "Ace One · working",
    ]);
    fireEvent.click(screen.getByRole("tab", { name: "Beta" }));
    expect(
      screen.getByRole("tab", { name: "Leader · paused" }),
    ).toHaveAttribute("aria-selected", "true");
    fireEvent.click(screen.getByRole("tab", { name: "Alpha" }));
    expect(
      screen.getByRole("tab", { name: "Ace One · working" }),
    ).toHaveAttribute("aria-selected", "true");
    const beforeRestore = probes.deactivate.mock.calls.length;
    fireEvent.click(screen.getByRole("button", { name: "Restore view" }));
    expect(screen.getByTestId("original-route").contains(original)).toBe(true);
    expect(probes.deactivate.mock.calls.length).toBeGreaterThan(beforeRestore);
    expect(screen.getByLabelText("Route draft")).toHaveValue("keep this");
    expect(probes.created.filter((c) => c === "terminal:a1")).toHaveLength(1);
    expect(probes.disposed).toHaveLength(0);
  });

  it("Tower has no second row and tabs support keyboard navigation without lifecycle actions", async () => {
    render(<Fixture />);
    fireEvent.click(screen.getByRole("button", { name: "Expand Tower" }));
    expect(
      screen.queryByRole("tablist", { name: "Project agents" }),
    ).not.toBeInTheDocument();
    fireEvent.keyDown(screen.getByRole("tab", { name: "Tower" }), {
      key: "ArrowRight",
    });
    expect(screen.getByRole("tab", { name: "Alpha" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    fireEvent.keyDown(screen.getByRole("tab", { name: "Alpha" }), {
      key: "End",
    });
    expect(screen.getByRole("tab", { name: "Beta" })).toHaveFocus();
    await act(async () => {});
  });

  it("links both tab rows to the panel and refreshes non-current projects with GETs", async () => {
    render(<Fixture />);
    fireEvent.click(screen.getByRole("button", { name: "Expand Tower" }));
    fireEvent.click(screen.getByRole("tab", { name: "Beta" }));
    await act(async () => {});
    expect(probes.get).toHaveBeenCalledWith("/projects/p2/manager");
    expect(probes.get).toHaveBeenCalledWith("/projects/p2/aces");
    const panel = screen.getByRole("tabpanel");
    for (const tab of screen.getAllByRole("tab"))
      expect(tab).toHaveAttribute("aria-controls", panel.id);
    for (const label of panel.getAttribute("aria-labelledby")!.split(" "))
      expect(document.getElementById(label)).toHaveAttribute(
        "aria-selected",
        "true",
      );
  });

  it("retains stopped agent history, then disposes a deleted agent without starting a replacement", async () => {
    const view = render(<Fixture />);
    fireEvent.click(screen.getByRole("button", { name: "Expand Ace One" }));
    const original = view.container.querySelector(
      '[data-channel="terminal:a1"]',
    );
    probes.patch = {
      sessions: [
        {
          id: "a1",
          project_id: "p1",
          session_type: "ace",
          name: "Ace One",
          status: "disconnected",
        },
      ],
    };
    view.rerender(<Fixture />);
    expect(
      screen.getByRole("tab", { name: "Ace One · disconnected" }),
    ).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tabpanel").contains(original)).toBe(true);
    expect(probes.disposed).not.toContain("terminal:a1");
    probes.patch = { sessions: [] };
    view.rerender(<Fixture />);
    expect(screen.getByText(/No terminal session available/)).toBeVisible();
    expect(screen.getByRole("status")).toHaveTextContent("Ace: missing");
    expect(
      probes.disposed.filter((channel) => channel === "terminal:a1"),
    ).toHaveLength(1);
    expect(
      probes.created.filter((channel) => channel === "terminal:a1"),
    ).toHaveLength(1);
    await act(async () => {});
  });

  it("disposes superseded Leader sessions and deleted projects while preserving other pooled agents", () => {
    const view = render(<Fixture />);
    fireEvent.click(screen.getByRole("button", { name: "Expand Ace One" }));
    fireEvent.click(screen.getByRole("tab", { name: "Leader · managing" }));
    probes.patch = {
      leaders: { p1: { session_id: "l-new", status: "paused" } },
    };
    view.rerender(<Fixture />);
    expect(probes.disposed).toContain("terminal:l1");
    expect(probes.disposed).not.toContain("terminal:a1");
    expect(
      view.container.querySelector('[data-channel="terminal:l-new"]'),
    ).not.toBeNull();
    probes.patch = { projects: [{ id: "p2", name: "Beta" }] };
    view.rerender(<Fixture />);
    expect(screen.getByRole("status")).toHaveTextContent(
      "Project no longer available",
    );
    expect(screen.getByText(/No terminal session available/)).toBeVisible();
    expect(probes.disposed).toContain("terminal:l-new");
    expect(probes.disposed).toContain("terminal:a1");
  });

  it("shows a missing Leader without a terminal and preserves edited route drafts", () => {
    probes.patch = { leaders: {} };
    render(<Fixture />);
    fireEvent.change(screen.getByLabelText("Route draft"), {
      target: { value: "edited unsent draft" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Expand Tower" }));
    fireEvent.click(screen.getByRole("tab", { name: "Beta" }));
    expect(
      screen.getByRole("tab", { name: "Leader · missing" }),
    ).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText(/No terminal session available/)).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Restore view" }));
    expect(screen.getByLabelText("Route draft")).toHaveValue(
      "edited unsent draft",
    );
  });
});
