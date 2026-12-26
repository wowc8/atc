import { render, screen, fireEvent } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import {
  RecoveryActivation,
  openRecoveryInventory,
} from "../RecoveryActivation";
import { invoke } from "@tauri-apps/api/core";
vi.mock("@tauri-apps/api/core", () => ({
  isTauri: () => true,
  invoke: vi.fn(),
}));
describe("Recovery activation safety gate", () => {
  it("consumes native decoded inventory, refuses old raw HTTP contract", async () => {
    const inventory = {
      schema: "supported_exact_schema",
      tables: {},
      projects: [{ id: "p" }],
      context: [],
      activation_allowed: false,
    };
    vi.mocked(invoke).mockResolvedValueOnce(inventory);
    await expect(
      openRecoveryInventory("/prepared/review", true),
    ).resolves.toEqual(inventory);
    expect(invoke).toHaveBeenCalledWith("recovery_review_open", {
      home: "/prepared/review",
      confirmed: true,
    });
    vi.mocked(invoke).mockResolvedValueOnce(
      "HTTP/1.1 200 OK\r\n\r\n" + JSON.stringify(inventory),
    );
    await expect(
      openRecoveryInventory("/prepared/review", true),
    ).rejects.toThrow("Invalid restricted inventory");
  });
  it("binds confirmation to prepared home but remains disabled before packaged acceptance", () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <RecoveryActivation home="/prepared/review" />
      </QueryClientProvider>,
    );
    const button = screen.getByRole("button", {
      name: "Open restricted recovery review",
    });
    expect(button).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox"));
    expect(button).toBeDisabled();
    expect(screen.getByRole("status")).toHaveTextContent(
      "gated pending native sidecar acceptance",
    );
  });
});
