import { createElement, type ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { UpdaterProvider, useUpdater } from "../useUpdater";
const { invoke } = vi.hoisted(() => ({ invoke: vi.fn() }));
vi.mock("@tauri-apps/api/core", () => ({ invoke }));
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
function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((a, b) => {
    resolve = a;
    reject = b;
  });
  return { promise, resolve, reject };
}
function setup() {
  Object.defineProperty(window, "__TAURI_INTERNALS__", {
    value: {},
    configurable: true,
  });
  invoke.mockImplementation((command: string) =>
    command === "updater_availability"
      ? Promise.resolve({
          available: false,
          version: "1.0.0",
          channel: "stable",
          reason: "gated",
        })
      : Promise.reject(new Error("unexpected")),
  );
  return renderHook(useUpdater, { wrapper });
}
afterEach(() => {
  Reflect.deleteProperty(window, "__TAURI_INTERNALS__");
  vi.resetAllMocks();
});
it("cancellation blocks new preparation and stale replies until discard settles", async () => {
  const { result } = setup();
  await waitFor(() => expect(result.current.version).not.toBeNull());
  const cancel = deferred<void>();
  const stale = deferred<{
    state: string;
    version: string;
    install_enabled: boolean;
    candidate_id: number;
  }>();
  let prepareCalls = 0;
  invoke.mockImplementation((command: string) =>
    command === "updater_cancel"
      ? cancel.promise
      : ++prepareCalls === 1
        ? stale.promise
        : Promise.resolve({
            state: "verified",
            version: "2.0.0",
            install_enabled: false,
          }),
  );
  let preparing!: Promise<void>;
  act(() => {
    preparing = result.current.prepareSignedUpdate();
  });
  await waitFor(() => expect(prepareCalls).toBe(1));
  let pending!: Promise<void>;
  act(() => {
    pending = result.current.cancelSignedUpdate();
  });
  await waitFor(() => expect(invoke).toHaveBeenCalledWith("updater_cancel"));
  await act(() => result.current.prepareSignedUpdate());
  expect(prepareCalls).toBe(1);
  await act(async () => {
    stale.resolve({
      state: "verified",
      version: "1.5.0",
      install_enabled: true,
      candidate_id: 1,
    });
    await preparing;
  });
  expect(result.current.signedState).not.toContain("Signature verified");
  expect(result.current.signedVersion).toBeNull();
  await act(() => result.current.prepareSignedUpdate());
  expect(prepareCalls).toBe(1);
  expect(result.current.signedBusy).toBe(true);
  await act(async () => {
    cancel.resolve();
    await pending;
  });
  expect(result.current.signedBusy).toBe(false);
  await act(() => result.current.prepareSignedUpdate());
  expect(prepareCalls).toBe(2);
  expect(result.current.signedState).toContain("Signature verified for 2.0.0");
});
it("a busy second prepare must not suppress the successful in-flight result", async () => {
  const { result } = setup();
  await waitFor(() => expect(result.current.version).not.toBeNull());
  const first = deferred<{ state: string; version: string }>();
  let calls = 0;
  invoke.mockImplementation(() =>
    ++calls === 1 ? first.promise : Promise.reject(new Error("updater_busy")),
  );
  let pending!: Promise<void>;
  act(() => {
    pending = result.current.prepareSignedUpdate();
  });
  await waitFor(() => expect(calls).toBe(1));
  await act(() => result.current.prepareSignedUpdate());
  await act(async () => {
    first.resolve({ state: "verified", version: "2.0.0" });
    await pending;
  });
  expect(result.current.signedState).toContain("Signature verified for 2.0.0");
});
