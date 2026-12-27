import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { invoke } from "@tauri-apps/api/core";
import { StartupGate } from "../../../App";
vi.mock("@tauri-apps/api/core", () => ({
  invoke: vi.fn(),
  isTauri: () => true,
}));
vi.mock("../../../context/AppContext", () => ({
  useAppContext: () => ({
    backendReady: false,
    backendError: "restore_transaction_recovery_required",
  }),
  AppProvider: ({ children }: { children: React.ReactNode }) => children,
}));
const status = (state: string) => ({
  state,
  recovery_required: true,
  activation_allowed: false,
  auto_resume: false,
  reason: "Explicit custody reconciliation required",
});
function mount() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <StartupGate>
        <p>Ordinary application</p>
      </StartupGate>
    </QueryClientProvider>,
  );
  return userEvent.setup();
}
beforeEach(() => vi.resetAllMocks());
afterEach(cleanup);
describe("startup reachable native recovery", () => {
  it("shows recovery without mounting the ordinary app or mutating absent custody", async () => {
    vi.mocked(invoke).mockResolvedValue(status("custody_unavailable"));
    mount();
    await screen.findByText(/Retained recovery custody is unavailable/);
    expect(screen.queryByText("Ordinary application")).toBeNull();
    expect(
      screen.queryByRole("button", {
        name: "Return to source with agents paused",
      }),
    ).toBeNull();
    expect(invoke).toHaveBeenCalledExactlyOnceWith(
      "recovery_transaction_status",
    );
  });
  it.each(["success", "lost_ack", "invalid_ack"])(
    "requires exact IDs and consent, never replays %s",
    async (outcome) => {
      vi.mocked(invoke).mockImplementation(async (command) => {
        if (command === "recovery_transaction_status")
          return status("recovery_required");
        if (outcome === "lost_ack") throw new Error("ack lost");
        return {
          state: "source_rollback_committed",
          agents_paused: outcome !== "invalid_ack",
          auto_resume: false,
        };
      });
      const user = mount();
      const operation = await screen.findByLabelText("Recovery operation ID");
      await waitFor(() => expect(operation).toBeEnabled());
      await user.type(operation, "operation");
      await user.type(
        screen.getByLabelText("Recovery transaction ID"),
        "transaction",
      );
      const recover = screen.getByRole("button", {
        name: "Return to source with agents paused",
      });
      expect(recover).toBeDisabled();
      await user.click(screen.getByRole("checkbox"));
      await user.click(recover);
      if (outcome === "success")
        await screen.findByText(/Source rollback committed/);
      else await screen.findByText(/Recovery may be incomplete/);
      expect(invoke).toHaveBeenCalledWith(
        "recovery_source_rollback_confirmed",
        { operation: "operation", transaction: "transaction", confirmed: true },
      );
      expect(recover).toBeDisabled();
      expect(
        vi
          .mocked(invoke)
          .mock.calls.filter(
            ([c]) => c === "recovery_source_rollback_confirmed",
          ),
      ).toHaveLength(1);
    },
  );
});
