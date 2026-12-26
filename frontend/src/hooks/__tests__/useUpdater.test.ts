import { createElement, type ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { UpdaterProvider, useUpdater } from "../useUpdater";
const { invoke, check, relaunch } = vi.hoisted(() => ({
  invoke: vi.fn(),
  check: vi.fn(),
  relaunch: vi.fn(),
}));
vi.mock("@tauri-apps/api/core", () => ({ invoke }));
vi.mock("@tauri-apps/plugin-updater", () => ({ check }));
vi.mock("@tauri-apps/plugin-process", () => ({ relaunch }));
function wrapper({ children }: { children: ReactNode }) {
  return createElement(
    QueryClientProvider,
    {
      client: new QueryClient({
        defaultOptions: { queries: { retry: false } },
      }),
    },
    createElement(UpdaterProvider, { children }),
  );
}
function desktop() {
  Object.defineProperty(window, "__TAURI_INTERNALS__", {
    value: {},
    configurable: true,
  });
  invoke.mockResolvedValue({
    available: true,
    version: "1.0.0-rc.9",
    channel: "prerelease",
    reason: "",
  });
}
afterEach(() => {
  Reflect.deleteProperty(window, "__TAURI_INTERNALS__");
  vi.resetAllMocks();
  vi.unstubAllGlobals();
});
describe("shared signed updater controller", () => {
  it("prepares through native custody and discards without plugin install or restart", async () => {
    desktop();
    const { result } = renderHook(useUpdater, { wrapper });
    await waitFor(() => expect(result.current.version).not.toBeNull());
    invoke.mockResolvedValueOnce({ state: "verified", version: "2.0.0", install_enabled: false });
    await act(() => result.current.prepareSignedUpdate());
    expect(invoke).toHaveBeenCalledWith("updater_prepare");
    expect(result.current.signedState).toContain("Signature verified for 2.0.0");
    expect(result.current.canInstall).toBe(false);
    await act(() => result.current.cancelSignedUpdate());
    expect(invoke).toHaveBeenCalledWith("updater_cancel");
    expect(result.current.signedState).toContain("Cancelled");
    expect(check).not.toHaveBeenCalled();
    expect(relaunch).not.toHaveBeenCalled();
  });
  it("does not fetch or use native plugins in browser mode", async () => {
    const fetch = vi.fn();
    vi.stubGlobal("fetch", fetch);
    const { result } = renderHook(useUpdater, { wrapper });
    await act(() => result.current.checkForUpdates());
    expect(result.current.error).toContain("desktop app");
    expect(invoke).not.toHaveBeenCalled();
    expect(fetch).not.toHaveBeenCalled();
  });
  it("checks newer GitHub releases but never trusts metadata to install", async () => {
    desktop();
    const fetch = vi
      .fn()
      .mockResolvedValue({
        ok: true,
        json: async () => [
          { tag_name: "v1.0.0-rc.10", draft: false, prerelease: true },
        ],
      });
    vi.stubGlobal("fetch", fetch);
    const { result } = renderHook(useUpdater, { wrapper });
    await waitFor(() => expect(result.current.version).toBe("1.0.0-rc.9"));
    expect(fetch).not.toHaveBeenCalled();
    await act(() => result.current.checkForUpdates());
    await waitFor(() => expect(result.current.status).toBe("available"));
    expect(result.current.updateInfo?.version).toBe("1.0.0-rc.10");
    expect(result.current.canInstall).toBe(false);
    await act(() => result.current.downloadAndInstall());
    act(() => result.current.dismissUpdate());
    expect(result.current.updateInfo?.version).toBe("1.0.0-rc.10");
    expect(result.current.bannerDismissed).toBe(true);
    expect(check).not.toHaveBeenCalled();
    expect(relaunch).not.toHaveBeenCalled();
  });
  it("reports a GitHub failure, not up-to-date, and permits retry", async () => {
    desktop();
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValueOnce({ ok: false })
        .mockResolvedValue({ ok: true, json: async () => [] }),
    );
    const { result } = renderHook(useUpdater, { wrapper });
    await waitFor(() => expect(result.current.version).not.toBeNull());
    await act(() => result.current.checkForUpdates());
    await waitFor(() => expect(result.current.status).toBe("error"));
    await act(() => result.current.checkForUpdates());
    await waitFor(() => expect(result.current.status).toBe("idle"));
  });
  it("shares one check and dismissal state across consumers", async () => {
    desktop();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({ ok: true, json: async () => [] }),
    );
    const { result } = renderHook(() => [useUpdater(), useUpdater()] as const, {
      wrapper,
    });
    await waitFor(() => expect(result.current[0].version).not.toBeNull());
    await act(() => result.current[0].checkForUpdates());
    await waitFor(() => expect(result.current[1].status).toBe("idle"));
    expect(invoke).toHaveBeenCalledTimes(1);
  });
  it("fails closed on native failure", async () => {
    desktop();
    invoke.mockRejectedValue(new Error("missing command"));
    const { result } = renderHook(useUpdater, { wrapper });
    await waitFor(() => expect(result.current.status).toBe("error"));
    expect(result.current.canInstall).toBe(false);
    expect(relaunch).not.toHaveBeenCalled();
  });
});
