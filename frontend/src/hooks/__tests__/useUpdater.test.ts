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
  it.each([
    ["updater_feed_unavailable", "feed is unavailable for this channel"],
    ["updater_feed_invalid", "feed is invalid"],
    ["updater_transport_failed", "Could not fetch signed update data"],
    ["updater_platform_unavailable", "no candidate for this platform"],
    ["updater_configuration_invalid", "configuration is invalid"],
    ["updater_signature_failed", "signature verification failed"],
    ["updater_timeout", "timed out"],
    ["updater_cancelled", "was cancelled"],
    ["updater_payload_too_large", "download size limit"],
    ["https://untrusted.invalid/private-path", "preparation failed"],
    ["__proto__", "preparation failed"],
    [new Error("private diagnostic"), "preparation failed"],
  ])(
    "reports safe preparation category %s and clears prior custody",
    async (error, message) => {
      desktop();
      const { result } = renderHook(useUpdater, { wrapper });
      await waitFor(() => expect(result.current.version).not.toBeNull());
      invoke.mockResolvedValueOnce({
        state: "verified",
        version: "2.0.0",
        install_enabled: true,
        candidate_id: 42,
      });
      await act(() => result.current.prepareSignedUpdate());
      expect(result.current.canInstall).toBe(true);
      invoke.mockRejectedValueOnce(error);
      await act(() => result.current.prepareSignedUpdate());
      expect(result.current.signedState).toContain(message);
      expect(result.current.signedState).toContain("Nothing installed.");
      expect(result.current.signedState).not.toContain("private");
      expect(result.current.canInstall).toBe(false);
      expect(result.current.signedCandidateId).toBeNull();
      expect(result.current.signedBusy).toBe(false);
      await act(() => result.current.downloadAndInstall());
      expect(
        invoke.mock.calls.some(
          ([command]) => command === "updater_install_confirmed",
        ),
      ).toBe(false);
    },
  );

  it("prepares through native custody and discards without plugin install or restart", async () => {
    desktop();
    const { result } = renderHook(useUpdater, { wrapper });
    await waitFor(() => expect(result.current.version).not.toBeNull());
    invoke.mockResolvedValueOnce({
      state: "verified",
      version: "2.0.0",
      install_enabled: false,
    });
    await act(() => result.current.prepareSignedUpdate());
    expect(invoke).toHaveBeenCalledWith("updater_prepare");
    expect(result.current.signedState).toContain(
      "Signature verified for 2.0.0",
    );
    expect(result.current.canInstall).toBe(false);
    await act(() => result.current.cancelSignedUpdate());
    expect(invoke).toHaveBeenCalledWith("updater_cancel");
    expect(result.current.signedState).toContain("Cancelled");
    expect(check).not.toHaveBeenCalled();
    expect(relaunch).not.toHaveBeenCalled();
  });
  it("commits only the prepared native candidate, once, and blocks competing operations", async () => {
    desktop();
    const { result } = renderHook(useUpdater, { wrapper });
    await waitFor(() => expect(result.current.version).not.toBeNull());
    invoke.mockResolvedValueOnce({
      state: "verified",
      version: "2.0.0",
      install_enabled: true,
      candidate_id: 42,
    });
    await act(() => result.current.prepareSignedUpdate());
    expect(result.current.canInstall).toBe(true);
    let finish!: () => void;
    invoke.mockImplementationOnce(
      () =>
        new Promise<void>((resolve) => {
          finish = resolve;
        }),
    );
    let pending!: Promise<void>;
    act(() => {
      pending = result.current.downloadAndInstall();
    });
    await waitFor(() =>
      expect(invoke).toHaveBeenCalledWith("updater_install_confirmed", {
        confirmed: true,
        candidateId: 42,
      }),
    );
    const calls = invoke.mock.calls.length;
    await act(async () => {
      await result.current.downloadAndInstall();
      await result.current.cancelSignedUpdate();
      await result.current.prepareSignedUpdate();
    });
    expect(invoke).toHaveBeenCalledTimes(calls);
    expect(result.current.signedBusy).toBe(true);
    await act(async () => {
      finish();
      await pending;
    });
    expect(result.current.canInstall).toBe(false);
    expect(result.current.signedBusy).toBe(true);
    expect(result.current.signedInstalling).toBe(true);
    expect(result.current.signedState).toContain("Waiting for native relaunch");
    const handoffCalls = invoke.mock.calls.length;
    await act(async () => {
      await result.current.prepareSignedUpdate();
      await result.current.cancelSignedUpdate();
      await result.current.downloadAndInstall();
      await result.current.checkForUpdates();
    });
    expect(invoke).toHaveBeenCalledTimes(handoffCalls);
    expect(relaunch).not.toHaveBeenCalled();
  });
  it.each([
    [true, false],
    [false, false],
    [true, true],
    [false, true],
  ])(
    "holds cancellation admission until transport and discard settle (prepare first: %s, discard fails: %s)",
    async (prepareFirst, cancelFails) => {
      desktop();
      const { result } = renderHook(useUpdater, { wrapper });
      await waitFor(() => expect(result.current.version).not.toBeNull());
      let rejectPreparation!: (error: string) => void;
      invoke.mockImplementationOnce(
        () =>
          new Promise((_, reject) => {
            rejectPreparation = reject;
          }),
      );
      let preparation!: Promise<void>;
      act(() => {
        preparation = result.current.prepareSignedUpdate();
      });
      await waitFor(() =>
        expect(invoke).toHaveBeenCalledWith("updater_prepare"),
      );
      let finishCancel!: () => void;
      invoke.mockImplementationOnce(
        () =>
          new Promise<void>((resolve, reject) => {
            finishCancel = () =>
              cancelFails
                ? reject("private cancellation diagnostic")
                : resolve();
          }),
      );
      let cancellation!: Promise<void>;
      act(() => {
        cancellation = result.current.cancelSignedUpdate();
      });
      await waitFor(() =>
        expect(invoke).toHaveBeenCalledWith("updater_cancel"),
      );
      expect(result.current.signedBusy).toBe(true);
      const calls = invoke.mock.calls.length;
      await act(async () => {
        await result.current.prepareSignedUpdate();
        await result.current.cancelSignedUpdate();
      });
      expect(invoke).toHaveBeenCalledTimes(calls);
      await act(async () => {
        if (prepareFirst) {
          rejectPreparation("updater_cancelled");
          await preparation;
        } else {
          finishCancel();
          await cancellation;
        }
      });
      expect(result.current.signedBusy).toBe(true);
      await act(async () => {
        if (prepareFirst) {
          finishCancel();
          await cancellation;
        } else {
          rejectPreparation("updater_cancelled");
          await preparation;
        }
      });
      expect(result.current.signedBusy).toBe(false);
      expect(result.current.signedCandidateId).toBeNull();
      expect(result.current.signedState).toContain(
        cancelFails ? "Cancellation could not be confirmed" : "Cancelled",
      );
      expect(result.current.signedState).not.toContain("private");
      invoke.mockResolvedValueOnce({
        state: "verified",
        version: "2.0.0",
        install_enabled: true,
        candidate_id: 43,
      });
      await act(() => result.current.prepareSignedUpdate());
      expect(result.current.signedCandidateId).toBe(43);
    },
  );
  it("discards a late verified reply after cancellation instead of reviving consent", async () => {
    desktop();
    const { result } = renderHook(useUpdater, { wrapper });
    await waitFor(() => expect(result.current.version).not.toBeNull());
    let finish!: (value: unknown) => void;
    invoke.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    );
    let preparation!: Promise<void>;
    act(() => {
      preparation = result.current.prepareSignedUpdate();
    });
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("updater_prepare"));
    invoke.mockResolvedValueOnce(undefined);
    await act(() => result.current.cancelSignedUpdate());
    expect(result.current.signedBusy).toBe(true);
    await act(async () => {
      finish({
        state: "verified",
        version: "2.0.0",
        install_enabled: true,
        candidate_id: 42,
      });
      await preparation;
    });
    expect(result.current.signedState).toContain("Cancelled");
    expect(result.current.signedBusy).toBe(false);
    expect(result.current.signedCandidateId).toBeNull();
    await act(() => result.current.downloadAndInstall());
    expect(
      invoke.mock.calls.some(
        ([command]) => command === "updater_install_confirmed",
      ),
    ).toBe(false);
  });
  it("does not allow a stale confirmation to install a replacement candidate", async () => {
    desktop();
    const { result } = renderHook(useUpdater, { wrapper });
    await waitFor(() => expect(result.current.version).not.toBeNull());
    invoke.mockResolvedValueOnce({
      state: "verified",
      version: "2.0.0",
      install_enabled: true,
      candidate_id: 1,
    });
    await act(() => result.current.prepareSignedUpdate());
    const oldConfirmation = result.current.downloadAndInstall;
    invoke.mockResolvedValueOnce({
      state: "verified",
      version: "3.0.0",
      install_enabled: true,
      candidate_id: 2,
    });
    await act(() => result.current.prepareSignedUpdate());
    await act(() => oldConfirmation());
    expect(
      invoke.mock.calls.some(
        ([command]) => command === "updater_install_confirmed",
      ),
    ).toBe(false);
    expect(result.current.canInstall).toBe(true);
  });
  it("requires both native gates and a safe candidate identity, then consumes failed attempts", async () => {
    desktop();
    const { result } = renderHook(useUpdater, { wrapper });
    await waitFor(() => expect(result.current.version).not.toBeNull());
    for (const candidate of [
      {
        state: "verified",
        version: "2",
        install_enabled: false,
        candidate_id: 1,
      },
      {
        state: "up_to_date",
        version: null,
        install_enabled: true,
        candidate_id: 2,
      },
      {
        state: "verified",
        version: "2",
        install_enabled: true,
        candidate_id: Number.MAX_SAFE_INTEGER + 1,
      },
      { state: "verified", version: "2", install_enabled: true },
    ]) {
      invoke.mockResolvedValueOnce(candidate);
      await act(() => result.current.prepareSignedUpdate());
      expect(result.current.canInstall).toBe(false);
      await act(() => result.current.downloadAndInstall());
    }
    invoke.mockResolvedValueOnce({
      state: "verified",
      version: "2.0.0",
      install_enabled: true,
      candidate_id: 5,
    });
    await act(() => result.current.prepareSignedUpdate());
    invoke.mockRejectedValueOnce(new Error("checkpoint_failed"));
    await act(() => result.current.downloadAndInstall());
    expect(result.current.canInstall).toBe(false);
    expect(result.current.signedState).toContain("recovery");
    const calls = invoke.mock.calls.length;
    await act(() => result.current.downloadAndInstall());
    expect(invoke).toHaveBeenCalledTimes(calls);
  });
  it("native availability refusal wins over a prepared candidate", async () => {
    desktop();
    invoke.mockResolvedValueOnce({
      available: false,
      version: "1.0.0",
      channel: "stable",
      reason: "gated",
    });
    const { result } = renderHook(useUpdater, { wrapper });
    await waitFor(() => expect(result.current.version).not.toBeNull());
    invoke.mockResolvedValueOnce({
      state: "verified",
      version: "2.0.0",
      install_enabled: true,
      candidate_id: 1,
    });
    await act(() => result.current.prepareSignedUpdate());
    await act(() => result.current.downloadAndInstall());
    expect(result.current.canInstall).toBe(false);
    expect(
      invoke.mock.calls.some(
        ([command]) => command === "updater_install_confirmed",
      ),
    ).toBe(false);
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
    const fetch = vi.fn().mockResolvedValue({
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
    expect(invoke.mock.calls.map(([name]) => name)).toEqual([
      "updater_availability",
      "updater_prepare",
    ]);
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
