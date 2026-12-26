import { render, screen, fireEvent } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import { RecoveryActivation } from "../RecoveryActivation";
vi.mock("@tauri-apps/api/core", () => ({
  isTauri: () => true,
  invoke: vi.fn(),
}));
describe("Recovery activation safety gate", () => {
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
