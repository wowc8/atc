import { afterEach, expect, it, vi } from "vitest";
const invoke = vi.fn();
vi.mock("@tauri-apps/api/core", () => ({ invoke }));
afterEach(() => { delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__; vi.resetModules(); vi.clearAllMocks(); });
it("routes REST, health and both WebSocket clients to the native selection", async () => {
  (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {};
  invoke.mockResolvedValue(18427);
  const endpoint = await import("./backendEndpoint");
  expect(() => endpoint.backendOrigin()).toThrow();
  await endpoint.initializeBackendEndpoint();
  expect(invoke).toHaveBeenCalledWith("backend_public_port");
  expect(endpoint.backendOrigin()).toBe("http://127.0.0.1:18427");
  expect(endpoint.backendWebSocketUrl()).toBe("ws://127.0.0.1:18427/ws");
  const fetcher = vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response("{}"));
  const { api } = await import("./api");
  await api.get("/health");
  expect(fetcher.mock.calls[0]?.[0]).toBe("http://127.0.0.1:18427/api/health");
  await api.postBlob("/backup");
  expect(fetcher.mock.calls[1]?.[0]).toBe("http://127.0.0.1:18427/api/backup");
  fetcher.mockRestore();
});
it.each([0, 65536, "https://example.com", null, 1.5])("fails closed on invalid native selection %s", async (port) => {
  (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {};
  invoke.mockResolvedValue(port);
  const endpoint = await import("./backendEndpoint");
  await expect(endpoint.initializeBackendEndpoint()).rejects.toThrow();
  expect(() => endpoint.backendWebSocketUrl()).toThrow();
});
it("keeps browser proxy routing", async () => {
  const endpoint = await import("./backendEndpoint");
  await endpoint.initializeBackendEndpoint();
  expect(endpoint.backendOrigin()).toBe("");
  expect(invoke).not.toHaveBeenCalled();
});
