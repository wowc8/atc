import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useBackendReady } from "../useBackendReady";
import { initializeBackendEndpoint } from "../../utils/backendEndpoint";

const invoke = vi.hoisted(() => vi.fn());
vi.mock("@tauri-apps/api/core", () => ({ invoke }));

afterEach(() => {
  vi.unstubAllGlobals();
  delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__;
  vi.clearAllMocks();
});

describe("desktop backend readiness", () => {
  it("surfaces a persisted spawn/exit error without waiting for the health timeout", async () => {
    Object.assign(window, { __TAURI_INTERNALS__: {} });
    invoke.mockResolvedValue("Backend exited (code 3). See ~/.atc/logs/desktop-backend.log");
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useBackendReady(true));
    await waitFor(() => expect(result.current.error).toContain("Backend exited"));
    expect(result.current.ready).toBe(false);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("still requires real health readiness when the sidecar has no failure", async () => {
    Object.assign(window, { __TAURI_INTERNALS__: {} });
    invoke.mockResolvedValue(null);
    invoke.mockResolvedValueOnce(18427);
    await initializeBackendEndpoint();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, json: async () => ({ status: "ok" }) }));
    const { result } = renderHook(() => useBackendReady(true));
    await waitFor(() => expect(result.current.ready).toBe(true));
    expect(fetch).toHaveBeenCalledWith("http://127.0.0.1:18427/api/health", expect.anything());
    expect(result.current.error).toBeNull();
  });

  it("recheck cannot clear a native startup refusal or replay recovery", async () => {
    Object.assign(window, { __TAURI_INTERNALS__: {} });
    invoke.mockResolvedValue("custody unavailable");
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useBackendReady(true));
    await waitFor(() => expect(result.current.error).toBe("custody unavailable"));
    act(() => result.current.recheck());
    await waitFor(() => expect(invoke).toHaveBeenCalledTimes(2));
    expect(result.current.ready).toBe(false);
    expect(result.current.error).toBe("custody unavailable");
    expect(fetchMock).not.toHaveBeenCalled();
    expect(invoke.mock.calls.every(([command]) => command === "backend_startup_error")).toBe(true);
  });

  it("ignores a stale in-flight response after an explicit recheck", async () => {
    Object.assign(window, { __TAURI_INTERNALS__: {} });
    let finishOld!: (value: string | null) => void;
    invoke.mockImplementationOnce(() => new Promise((resolve) => { finishOld = resolve; }));
    invoke.mockResolvedValue("new epoch refusal");
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useBackendReady(true));
    await waitFor(() => expect(invoke).toHaveBeenCalledTimes(1));
    act(() => result.current.recheck());
    await waitFor(() => expect(result.current.error).toBe("new epoch refusal"));
    await act(async () => finishOld(null));
    expect(result.current.error).toBe("new epoch refusal");
    expect(result.current.ready).toBe(false);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("does not invoke desktop commands when readiness is disabled", async () => {
    const { result } = renderHook(() => useBackendReady(false));
    await act(async () => {});
    expect(result.current.ready).toBe(true);
    expect(invoke).not.toHaveBeenCalled();
  });
});
