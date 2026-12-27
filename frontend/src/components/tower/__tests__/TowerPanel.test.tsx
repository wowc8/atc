import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import TowerPanel from "../TowerPanel";
import { renderWithProviders } from "../../../test/helpers";

// Mock useTerminal since it requires WebSocket/xterm
vi.mock("../../../hooks/useTerminal", () => ({
  useTerminal: () => ({
    attachRef: vi.fn(),
    fit: vi.fn(),
    sendInput: vi.fn(),
  }),
}));

beforeEach(() => {
  vi.spyOn(globalThis, "fetch").mockResolvedValue(
    new Response(JSON.stringify([]), { status: 200 }),
  );
});

describe("TowerPanel", () => {
  it("renders the tower panel", () => {
    renderWithProviders(<TowerPanel />);
    expect(screen.getByTestId("tower-panel")).toBeInTheDocument();
  });

  it("shows Tower label in the bar", () => {
    renderWithProviders(<TowerPanel />);
    expect(screen.getByText("Tower")).toBeInTheDocument();
  });

  it("starts minimized", () => {
    renderWithProviders(<TowerPanel />);
    expect(screen.getByTestId("tower-panel-content")).not.toBeVisible();
  });

  it("expands when toggle is clicked", async () => {
    const user = userEvent.setup();
    renderWithProviders(<TowerPanel />);

    await user.click(screen.getByTestId("tower-panel-toggle"));
    await waitFor(() => {
      expect(screen.getByTestId("tower-panel-content")).toBeVisible();
    });
  });

  it("shows Start button in the bar when idle", () => {
    renderWithProviders(<TowerPanel />);
    expect(screen.getByTestId("tower-panel-start")).toBeInTheDocument();
  });

  it("does not show a project dropdown", async () => {
    const user = userEvent.setup();
    renderWithProviders(<TowerPanel />);

    await user.click(screen.getByTestId("tower-panel-toggle"));
    expect(screen.queryByTestId("tower-panel-project")).not.toBeInTheDocument();
  });

  it("shows context label in the bar", () => {
    renderWithProviders(<TowerPanel />);
    expect(screen.getByTestId("tower-panel-context")).toBeInTheDocument();
  });

  it("shows Idle in ticker when no goal is set", () => {
    renderWithProviders(<TowerPanel />);
    expect(screen.getByText("Idle")).toBeInTheDocument();
  });

  it("keeps Start button enabled when no project is active", () => {
    renderWithProviders(<TowerPanel />);
    const startBtn = screen.getByTestId("tower-panel-start");
    expect(startBtn).toBeEnabled();
  });

  it("posts to tower start without a project id when no project is active", async () => {
    const user = userEvent.setup();
    const fetchMock = vi.spyOn(globalThis, "fetch");
    fetchMock.mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/tower/start") {
        return new Response(JSON.stringify({ status: "started", session_id: "tower-1" }), { status: 200 });
      }
      if (url === "/api/projects" || url === "/api/heartbeat") {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      return new Response(JSON.stringify({}), { status: 200 });
    });

    renderWithProviders(<TowerPanel />);
    await user.click(screen.getByTestId("tower-panel-start"));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/tower/start",
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({}),
        }),
      );
    });
  });

  it.each([false, true])("honors authoritative automatic permission %s from enabled-config status", async (allowed) => {
    // Backend regression supplies this contract with enabled=true/auto_start=true:
    // paused -> false; ordinary unpaused -> true. Do not recompute config in UI.
    const user = userEvent.setup();
    const fetchMock = vi.spyOn(globalThis, "fetch");
    let statusReads = 0;
    fetchMock.mockClear();
    fetchMock.mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/tower/status") {
        statusReads += 1;
        return new Response(JSON.stringify({
          state: "idle", auto_start_allowed: allowed,
          current_goal: null, current_project_id: null,
          current_session_id: null, leader_session_id: null,
        }), { status: 200 });
      }
      if (url === "/api/projects") {
        return new Response(JSON.stringify([
          { id: "retained", name: "Recovered project", status: "active" },
        ]), { status: 200 });
      }
      if (url === "/api/tower/start") {
        return new Response(JSON.stringify({ session_id: "synthetic" }), { status: 200 });
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });
    const startCalls = () => fetchMock.mock.calls.filter(([url]) => String(url) === "/api/tower/start");
    const first = renderWithProviders(<TowerPanel />, { initialRoute: "/projects/retained" });
    await waitFor(() => expect(statusReads).toBeGreaterThan(0));
    await waitFor(() => expect(screen.getByTestId("tower-panel-context")).toHaveTextContent("Recovered project"));
    if (allowed) {
      await waitFor(() => expect(startCalls()).toHaveLength(1));
    } else {
      expect(startCalls()).toHaveLength(0);
      // Provider-switch reset and a fresh mount must not resume paused agents.
      window.dispatchEvent(new Event("atc:provider-switched"));
      first.unmount();
      const readsBefore = statusReads;
      renderWithProviders(<TowerPanel />, { initialRoute: "/projects/retained" });
      await waitFor(() => expect(statusReads).toBeGreaterThan(readsBefore));
      await waitFor(() => expect(screen.getByTestId("tower-panel-context")).toHaveTextContent("Recovered project"));
      expect(startCalls()).toHaveLength(0);
      await user.click(screen.getByTestId("tower-panel-start"));
      await waitFor(() => expect(startCalls()).toHaveLength(1));
    }
    expect(startCalls()[0]).toEqual([
      "/api/tower/start",
      expect.objectContaining({ method: "POST", body: JSON.stringify({ project_id: "retained" }) }),
    ]);
  });

  it("collapses when toggle is clicked again", async () => {
    const user = userEvent.setup();
    renderWithProviders(<TowerPanel />);

    // Expand
    await user.click(screen.getByTestId("tower-panel-toggle"));
    await waitFor(() => {
      expect(screen.getByTestId("tower-panel-content")).toBeVisible();
    });

    // Collapse — content stays in DOM but is hidden
    await user.click(screen.getByTestId("tower-panel-toggle"));
    await waitFor(() => {
      expect(screen.getByTestId("tower-panel-content")).not.toBeVisible();
    });
  });
});
