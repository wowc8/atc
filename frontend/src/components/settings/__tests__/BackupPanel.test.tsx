import { beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BackupPanel } from "../BackupPanel";
function renderPanel() {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <BackupPanel />
    </QueryClientProvider>,
  );
}
import { api } from "../../../utils/api";

vi.mock("../../../utils/api", () => ({
  api: { get: vi.fn(), post: vi.fn() },
}));

const status = {
  auto_backup_enabled: false,
  auto_backup_interval_hours: 24,
  local_backup_dir: "/backups",
  keep_last_n: 7,
  dropbox_enabled: false,
  dropbox_connected: false,
  gdrive_enabled: false,
  gdrive_connected: false,
  last_backup_at: null,
  last_backup_size_bytes: null,
};
const entry = {
  id: "backup-1",
  backup_type: "local",
  status: "success",
  path: "/backups/test.atcb",
  size_bytes: 1200,
  error: null,
  created_at: "2026-12-25T12:00:00Z",
};

beforeEach(() => {
  cleanup();
  vi.resetAllMocks();
  vi.mocked(api.get).mockImplementation(async (path) => {
    if (path === "/backup/status") return status;
    if (path === "/backup/list") return [entry];
    throw new Error(`Unexpected GET ${path}`);
  });
});

describe("BackupPanel safety contract", () => {
  it("uses brief descriptions and keeps technical limitations in optional details", async () => {
    const user = userEvent.setup();
    renderPanel();
    await screen.findByTestId("backup-log-entry");
    expect(screen.getByTestId("backup-description").textContent).toBe(
      "Backs up your data and context.",
    );
    expect(screen.getByTestId("backup-restore-description").textContent).toBe(
      "Restores your data and context from a backup.",
    );
    expect(screen.getByTestId("backup-coverage")).not.toBeVisible();
    expect(screen.getByTestId("backup-security-warning")).not.toBeVisible();
    expect(screen.getByTestId("backup-restore-details")).not.toBeVisible();
    await user.click(screen.getByText("Backup details"));
    expect(screen.getByTestId("backup-coverage")).toBeVisible();
    expect(screen.getByTestId("backup-security-warning")).toBeVisible();
    await user.click(screen.getByText("Restore details"));
    expect(screen.getByTestId("backup-restore-details")).toBeVisible();
    const details = screen.getByTestId("backup-restore-details");
    expect(details).toHaveTextContent("never overwrite a running database");
    expect(details).toHaveTextContent("Agents remain paused after activation");
    expect(details).toHaveTextContent(
      "General lost-custody crash recovery is not available",
    );
    expect(details).toHaveTextContent(
      "Backups do not recreate external files or running sessions on another computer",
    );
    expect(details).toHaveTextContent("desktop recovery controls or operator CLI");
    expect(details).toHaveTextContent("whole-user-home source is refused");
    expect(details).toHaveTextContent("Launch requires separate consent");
    expect(details).not.toHaveTextContent("not a Settings recovery action");
    expect(details).not.toHaveTextContent(
      "Safe portable restore is not available",
    );
    expect(details).not.toHaveTextContent(
      "until coordinated shutdown/restart is implemented",
    );
    expect(screen.getByTestId("backup-coverage")).toHaveTextContent(
      "complete SQLite database snapshot",
    );
    expect(screen.getByTestId("backup-coverage")).toHaveTextContent(
      "Repositories, context-referenced files, and other external files are not included",
    );
    expect(screen.getByTestId("backup-security-warning")).toHaveTextContent(
      "not encrypted and may contain secrets",
    );
    expect(screen.getByTestId("backup-security-warning")).toHaveTextContent(
      "config.local.yaml is excluded",
    );
    expect(screen.getByTestId("backup-security-warning")).toHaveTextContent(
      "not guaranteed to remove all secrets",
    );
    expect(
      screen.queryByText(/full-system|secrets excluded/i),
    ).not.toBeInTheDocument();
  });

  it("disables restore with an accessible explanation and never posts a restore", async () => {
    const user = userEvent.setup();
    renderPanel();
    await screen.findByTestId("backup-log-entry");
    const restore = screen.getByRole("button", {
      name: "In-place restore unavailable",
    });
    expect(restore).toBeDisabled();
    expect(restore).toHaveAccessibleDescription(
      "In-place restore is disabled. Use the staged restore workflow below; desktop activation requires explicit consent and native ownership checks.",
    );
    expect(screen.queryByTestId("backup-restore-path")).not.toBeInTheDocument();
    await user.click(restore);
    expect(api.post).not.toHaveBeenCalled();
  });

  it("keeps creation working and refreshes status and the recent backup list", async () => {
    const user = userEvent.setup();
    vi.mocked(api.post).mockImplementation(async () => {
      vi.mocked(api.get).mockImplementation(async (path) =>
        path === "/backup/status"
          ? {
              ...status,
              last_backup_at: entry.created_at,
              last_backup_size_bytes: 1200,
            }
          : [entry, { ...entry, id: "older", path: "/backups/older.atcb" }],
      );
      return {
        ok: true,
        path: entry.path,
        size_bytes: 1200,
        created_at: entry.created_at,
        entry_counts: { projects: 2 },
      };
    });
    renderPanel();
    await screen.findByTestId("backup-log-entry");
    expect(screen.getByText("test.atcb")).toHaveAttribute("title", entry.path);
    await user.click(screen.getByRole("button", { name: "Create Backup Now" }));
    expect(api.post).toHaveBeenCalledExactlyOnceWith("/backup/create", {
      destination: "local",
    });
    expect(await screen.findByTestId("backup-create-result")).toHaveTextContent(
      "Backup saved: /backups/test.atcb (1 KB)",
    );
    await waitFor(() =>
      expect(screen.getAllByTestId("backup-log-entry")).toHaveLength(2),
    );
    expect(api.get).toHaveBeenCalledTimes(4);
    expect(
      screen.getByRole("button", { name: "Create Backup Now" }),
    ).toBeEnabled();
  });

  it("reports creation failure without claiming success or enabling restore", async () => {
    const user = userEvent.setup();
    vi.mocked(api.post).mockRejectedValue(new Error("Disk full"));
    renderPanel();
    await screen.findByTestId("backup-log-entry");
    await user.click(screen.getByRole("button", { name: "Create Backup Now" }));
    expect(await screen.findByTestId("backup-create-error")).toHaveTextContent(
      "Disk full",
    );
    expect(
      screen.queryByTestId("backup-create-result"),
    ).not.toBeInTheDocument();
    expect(screen.getByTestId("backup-restore-btn")).toBeDisabled();
    expect(screen.getByTestId("backup-create-btn")).toBeEnabled();
    expect(screen.getByTestId("backup-log-entry")).toBeInTheDocument();
  });

  it("keeps the restore safety explanation visible when loading status fails", async () => {
    vi.mocked(api.get).mockRejectedValue(new Error("Service unavailable"));
    renderPanel();
    expect(await screen.findByTestId("backup-load-error")).toHaveTextContent(
      "Service unavailable",
    );
    expect(screen.getByTestId("backup-restore-btn")).toBeDisabled();
    expect(screen.getByTestId("backup-restore-unavailable")).toHaveTextContent(
      "In-place restore is disabled. Use the staged restore workflow below; desktop activation requires explicit consent and native ownership checks.",
    );
  });
});
