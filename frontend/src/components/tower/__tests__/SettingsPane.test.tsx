import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import SettingsPane from "../SettingsPane";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { UpdaterProvider } from "../../../hooks/useUpdater";

vi.mock("../../settings/BackupPanel", () => ({
  BackupPanel: () => <div data-testid="backup-panel" />,
}));
vi.mock("../../../context/AppContext", () => ({
  useAppContext: () => ({
    state: {
      projects: [],
      towerDetail: { current_project_id: null },
      brainStatus: { status: "idle", active_projects: 0 },
    },
  }),
}));
afterEach(() => vi.restoreAllMocks());

describe("simplified Settings", () => {
  it("keeps connection, backup and Tower status without hidden configuration requests", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");
    const close = vi.fn();
    render(
      <QueryClientProvider client={new QueryClient()}>
        <UpdaterProvider>
          <SettingsPane onClose={close} />
        </UpdaterProvider>
      </QueryClientProvider>,
    );
    expect(screen.getByLabelText("Backend URL")).toBeInTheDocument();
    expect(screen.getByTestId("backup-panel")).toBeInTheDocument();
    expect(screen.getByText("Tower Status")).toBeInTheDocument();
    for (const text of [
      "Codex Runtime",
      "GitHub Defaults",
      "Resource Limits",
      "Provider Helper Subagents",
    ])
      expect(screen.queryByText(text)).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Codex Command")).not.toBeInTheDocument();
    expect(
      screen.queryByLabelText("Default Org / Username"),
    ).not.toBeInTheDocument();
    await userEvent.setup().click(screen.getByTestId("close-settings-pane"));
    expect(close).toHaveBeenCalledOnce();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
