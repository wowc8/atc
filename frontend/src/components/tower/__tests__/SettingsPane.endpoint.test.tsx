import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import SettingsPane from "../SettingsPane";
import { initializeBackendEndpoint } from "../../../utils/backendEndpoint";

const { invoke } = vi.hoisted(() => ({ invoke: vi.fn() }));
vi.mock("@tauri-apps/api/core", () => ({ invoke }));
vi.mock("../../settings/BackupPanel", () => ({ BackupPanel: () => null }));
vi.mock("../../settings/UpdatePanel", () => ({ UpdatePanel: () => null }));
vi.mock("../../../context/AppContext", () => ({
  useAppContext: () => ({
    state: { brainStatus: { status: "idle", active_projects: 0 } },
  }),
}));

afterEach(() => {
  cleanup();
  delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__;
  vi.clearAllMocks();
});

function expectAddress(address: string) {
  render(<SettingsPane onClose={() => {}} />);
  const field = screen.getByRole("textbox", { name: "Backend URL" });
  expect(field).toHaveValue(address);
  expect(field).toHaveAttribute("readonly");
  expect(
    screen.queryByText("Connected", { exact: true }),
  ).not.toBeInTheDocument();
  expect(document.querySelector(".settings-pane__dot--connected")).toBeNull();
}

describe("Settings backend address", () => {
  it.each([18439, 8420])(
    "displays initialized native selection %s without claiming connectivity",
    async (port) => {
      (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {};
      invoke.mockResolvedValue(port);
      await initializeBackendEndpoint();
      expectAddress(`http://127.0.0.1:${port}`);
      expect(invoke).toHaveBeenCalledExactlyOnceWith("backend_public_port");
    },
  );

  it("displays the browser origin for same-origin proxy routing", async () => {
    await initializeBackendEndpoint();
    expectAddress(window.location.origin);
    expect(invoke).not.toHaveBeenCalled();
  });
});
