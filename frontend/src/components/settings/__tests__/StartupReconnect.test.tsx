import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { invoke } from "@tauri-apps/api/core";
import { AppProvider } from "../../../context/AppContext";
import { StartupGate } from "../../../App";
import { initializeBackendEndpoint } from "../../../utils/backendEndpoint";

vi.hoisted(() => { Object.defineProperty(window, "__TAURI_INTERNALS__", { value: {}, configurable: true, writable: true }); });
vi.mock("@tauri-apps/api/core", () => ({ invoke: vi.fn(), isTauri: () => true }));
vi.mock("../../../hooks/useWebSocket", () => ({ useWebSocket: () => ({ connected: false, send: vi.fn() }) }));
vi.mock("../../../utils/api", () => ({ api: { get: vi.fn().mockResolvedValue([]) }, ApiError: class extends Error {} }));
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.clearAllMocks(); delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__; });

describe("same-mount startup readiness recovery", () => {
  it.each(["ok", "degraded"])("rechecks after acknowledged rollback, admits %s health without replay", async (health) => {
    (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {};
    let recovered = false;
    vi.mocked(invoke).mockImplementation(async (command) => {
      if (command === "backend_public_port") return 18427;
      if (command === "backend_startup_error") return recovered ? null : "recovery required";
      if (command === "recovery_transaction_status") return { state: "recovery_required", recovery_required: true, activation_allowed: false, auto_resume: false, reason: "Recovery required" };
      if (command === "recovery_source_rollback_confirmed") {
        recovered = true;
        return { state: "source_rollback_committed", agents_paused: true, auto_resume: false };
      }
      throw new Error(`Unexpected command ${command}`);
    });
    const fetch = vi.fn().mockImplementation(async () => new Response(JSON.stringify({ status: health })));
    vi.stubGlobal("fetch", fetch);
    await initializeBackendEndpoint();
    render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><AppProvider><StartupGate><p>Ordinary application</p></StartupGate></AppProvider></QueryClientProvider>);
    const user = userEvent.setup();
    const operation = await screen.findByLabelText("Recovery operation ID");
    await waitFor(() => expect(operation).toBeEnabled());
    expect(fetch).not.toHaveBeenCalled();
    await user.type(operation, "operation");
    await user.type(screen.getByLabelText("Recovery transaction ID"), "transaction");
    await user.click(screen.getByRole("checkbox"));
    await user.click(screen.getByRole("button", { name: "Return to source with agents paused" }));
    await screen.findByText(/Source rollback committed/);
    expect(screen.queryByText("Ordinary application")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Recheck backend connection" }));
    await screen.findByText("Ordinary application");
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(vi.mocked(invoke).mock.calls.filter(([command]) => command === "backend_startup_error")).toHaveLength(2);
    expect(vi.mocked(invoke).mock.calls.filter(([command]) => command === "recovery_source_rollback_confirmed")).toHaveLength(1);
  });
});
