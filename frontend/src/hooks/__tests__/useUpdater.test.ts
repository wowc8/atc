import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useUpdater } from "../useUpdater";

const { invoke, check, relaunch } = vi.hoisted(() => ({
  invoke: vi.fn(),
  check: vi.fn(),
  relaunch: vi.fn(),
}));
vi.mock("@tauri-apps/api/core", () => ({ invoke }));
vi.mock("@tauri-apps/plugin-updater", () => ({ check }));
vi.mock("@tauri-apps/plugin-process", () => ({ relaunch }));

afterEach(() => {
  Reflect.deleteProperty(window, "__TAURI_INTERNALS__");
  vi.clearAllMocks();
});

describe("unprovisioned signed updater", () => {
  it("starts unavailable without polling or loading the updater", async () => {
    const { result } = renderHook(useUpdater);
    expect(result.current.status).toBe("unavailable");
    await act(() => result.current.checkForUpdates());
    expect(result.current.error).toContain("desktop app");
    expect(invoke).not.toHaveBeenCalled();
    expect(check).not.toHaveBeenCalled();
  });

  it("checks native availability and reports the installed prerelease", async () => {
    Object.defineProperty(window, "__TAURI_INTERNALS__", {
      value: {},
      configurable: true,
    });
    invoke.mockResolvedValue({
      available: false,
      reason: "Signed delivery unavailable",
      version: "1.0.0-rc.28",
      channel: "prerelease",
    });
    const { result } = renderHook(useUpdater);
    await act(() => result.current.checkForUpdates());
    expect(invoke).toHaveBeenCalledWith("updater_availability");
    expect(result.current.status).toBe("unavailable");
    expect(result.current.version).toBe("1.0.0-rc.28");
    expect(result.current.channel).toBe("prerelease");
    expect(result.current.error).toBe("Signed delivery unavailable");
  });

  it("does not authorize installation even if a native flag says available", async () => {
    Object.defineProperty(window, "__TAURI_INTERNALS__", {
      value: {},
      configurable: true,
    });
    invoke.mockResolvedValue({
      available: true,
      reason: "",
      version: "1.0.0",
      channel: "stable",
    });
    const { result } = renderHook(useUpdater);
    await act(() => result.current.checkForUpdates());
    await act(() => result.current.downloadAndInstall());
    act(() => result.current.dismissUpdate());
    expect(result.current.status).toBe("unavailable");
    expect(result.current.updateInfo).toBeNull();
    expect(check).not.toHaveBeenCalled();
    expect(relaunch).not.toHaveBeenCalled();
  });

  it("reports native failure rather than claiming up to date", async () => {
    Object.defineProperty(window, "__TAURI_INTERNALS__", {
      value: {},
      configurable: true,
    });
    invoke.mockRejectedValue(new Error("unsupported command"));
    const { result } = renderHook(useUpdater);
    await act(() => result.current.checkForUpdates());
    expect(result.current.status).toBe("error");
    expect(result.current.error).toContain(
      "No update was downloaded or installed",
    );
    expect(relaunch).not.toHaveBeenCalled();
  });
});
