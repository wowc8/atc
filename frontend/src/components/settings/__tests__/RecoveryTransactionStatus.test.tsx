import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { invoke } from "@tauri-apps/api/core";
import {
  RecoveryTransactionStatus,
  readRecoveryStatus,
} from "../RecoveryTransactionStatus";
vi.mock("@tauri-apps/api/core", () => ({
  invoke: vi.fn(),
  isTauri: () => true,
}));
const blocked = {
  state: "custody_unavailable",
  recovery_required: true,
  activation_allowed: false,
  auto_resume: false,
  reason: "maintenance_owner_missing",
};
beforeEach(() => vi.resetAllMocks());
describe("native recovery status", () => {
  it("shows lost custody without exposing replay or activation", async () => {
    vi.mocked(invoke).mockResolvedValue(blocked);
    render(
      <QueryClientProvider client={new QueryClient()}>
        <RecoveryTransactionStatus />
      </QueryClientProvider>,
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "maintenance_owner_missing",
    );
    expect(screen.getByRole("button", { name: "Refresh recovery status" })).toBeEnabled();
    expect(screen.queryByRole("button", { name: "Return to source with agents paused" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Recover into a fresh paused home" })).toBeEnabled();
    expect(invoke).toHaveBeenCalledWith("recovery_transaction_status");
  });
  it("refuses an enabling or automatic-resume response", async () => {
    for (const response of [
      { ...blocked, activation_allowed: true },
      { ...blocked, auto_resume: true },
      null,
    ]) {
      vi.mocked(invoke).mockResolvedValue(response);
      await expect(readRecoveryStatus()).rejects.toThrow(
        "Unverified native recovery status",
      );
    }
  });
  it("does not retry transport failures as transactions", async () => {
    vi.mocked(invoke).mockRejectedValue(new Error("private custody lost"));
    await expect(readRecoveryStatus()).rejects.toThrow("private custody lost");
    expect(invoke).toHaveBeenCalledTimes(1);
  });
});
