import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import SettingsPane from "../SettingsPane";
import type { AppState } from "../../../types";

vi.mock("../../settings/BackupPanel", () => ({
  BackupPanel: () => <div data-testid="backup-panel" />,
}));
vi.mock("../../settings/ResourceLimitsPanel", () => ({
  ResourceLimitsPanel: () => <div data-testid="resource-limits-panel" />,
}));
vi.mock("../../../context/AppContext", () => ({
  useAppContext: () => ({
    state: {
      projects: [],
      brainStatus: { status: "idle", message: "Idle", active_projects: 0 },
      towerDetail: { current_project_id: null, current_session_id: null },
    } as unknown as AppState,
  }),
}));

function providerConfigResponse(overrides: Record<string, unknown> = {}) {
  return new Response(
    JSON.stringify({
      default: "codex",
      opencode_url: "http://localhost:4096",
      tmux_session: "loaded-session",
      claude_command: "claude",
      codex_command: "/loaded/codex",
      ...overrides,
    }),
    { status: 200 },
  );
}

beforeEach(() => {
  vi.restoreAllMocks();
  const storage = new Map<string, string>();
  vi.stubGlobal("localStorage", {
    getItem: (key: string) => storage.get(key) ?? null,
    setItem: (key: string, value: string) => storage.set(key, value),
    removeItem: (key: string) => storage.delete(key),
  });
});

describe("SettingsPane", () => {
  it("loads usable settings without a helper section or helper network requests", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockImplementation(async (url) => {
        if (url === "/api/settings/agent-provider")
          return providerConfigResponse();
        return new Response("Removed", { status: 404 });
      });
    render(<SettingsPane onClose={onClose} />);
    await waitFor(() =>
      expect(screen.getByLabelText("Codex Command")).toHaveValue(
        "/loaded/codex",
      ),
    );
    expect(screen.getByLabelText("tmux Session")).toHaveValue("loaded-session");
    expect(
      screen.queryByTestId("provider-helper-settings"),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText("Provider Helper Subagents"),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByLabelText("Allow provider helpers"),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByLabelText("Default Helper Visibility"),
    ).not.toBeInTheDocument();
    expect(screen.getByTestId("backup-panel")).toBeInTheDocument();
    expect(screen.getByTestId("resource-limits-panel")).toBeInTheDocument();
    await user.type(
      screen.getByLabelText("Default Org / Username"),
      "test-org",
    );
    expect(localStorage.getItem("atc:github_default_org")).toBe("test-org");
    await user.click(screen.getByTestId("close-settings-pane"));
    expect(onClose).toHaveBeenCalledOnce();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
      "/api/settings/agent-provider",
    ]);
  });

  it.each(["claude_code", "opencode"])(
    "preserves legacy %s without switching or restarting sessions",
    async (legacy) => {
      const fetchMock = vi
        .spyOn(globalThis, "fetch")
        .mockImplementation(async () =>
          providerConfigResponse({ default: legacy }),
        );
      render(<SettingsPane onClose={() => undefined} />);
      await waitFor(() =>
        expect(screen.getByTestId("legacy-provider-warning")).toHaveTextContent(
          "It is preserved for compatibility, not converted to Codex.",
        ),
      );
      expect(screen.getByTestId("provider-global-status")).toHaveTextContent(
        legacy,
      );
      expect(
        screen.queryByLabelText("Global Provider"),
      ).not.toBeInTheDocument();
      expect(
        screen.queryByLabelText("Claude Code Command"),
      ).not.toBeInTheDocument();
      expect(screen.queryByLabelText("OpenCode URL")).not.toBeInTheDocument();
      expect(fetchMock).toHaveBeenCalledTimes(1);
      expect(
        fetchMock.mock.calls.every(
          ([, options]) => !options?.method || options.method === "GET",
        ),
      ).toBe(true);
    },
  );

  it.each([
    ["Codex Command", "codex_command", "/opt/bin/codex"],
    ["tmux Session", "tmux_session", "updated-session"],
  ])(
    "saves only %s without helper requests or provider changes",
    async (label, key, value) => {
      const user = userEvent.setup();
      const fetchMock = vi
        .spyOn(globalThis, "fetch")
        .mockResolvedValueOnce(providerConfigResponse())
        .mockResolvedValueOnce(providerConfigResponse({ [key]: value }));
      render(<SettingsPane onClose={() => undefined} />);
      await waitFor(() =>
        expect(screen.getByLabelText("Codex Command")).toHaveValue(
          "/loaded/codex",
        ),
      );
      const field = screen.getByLabelText(label);
      await user.clear(field);
      await user.type(field, value);
      await user.tab();
      await waitFor(() =>
        expect(screen.getByText("Codex settings saved")).toBeInTheDocument(),
      );
      expect(fetchMock).toHaveBeenCalledTimes(2);
      expect(fetchMock).toHaveBeenLastCalledWith(
        "/api/settings/agent-provider",
        expect.objectContaining({
          method: "PUT",
          body: JSON.stringify({ [key]: value }),
        }),
      );
      expect(
        fetchMock.mock.calls.every(
          ([url]) => url === "/api/settings/agent-provider",
        ),
      ).toBe(true);
    },
  );
});
