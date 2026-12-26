import {
  render,
  screen,
  fireEvent,
  waitFor,
  cleanup,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { RecoveryReviewControls } from "../RecoveryActivation";
import { invoke } from "@tauri-apps/api/core";
vi.mock("@tauri-apps/api/core", () => ({
  isTauri: () => true,
  invoke: vi.fn(),
}));
const inventory = {
  schema: "supported_exact_schema",
  activation_allowed: false,
  tables: {},
  projects: [{ id: "p" }],
  context: [],
};
function mount() {
  return render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { mutations: { retry: false } } })
      }
    >
      <RecoveryReviewControls home="/disposable/review" accepted={true} />
    </QueryClientProvider>,
  );
}
beforeEach(() => vi.mocked(invoke).mockReset());
afterEach(cleanup);
describe("restricted review lifecycle (mock native transport, not packaged acceptance)", () => {
  it("opens, closes, hides stale inventory, and explicitly reopens the same home", async () => {
    vi.mocked(invoke).mockResolvedValue(inventory);
    mount();
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(
      screen.getByRole("button", { name: "Open restricted recovery review" }),
    );
    await screen.findByText("Recovery inventory");
    expect(
      screen.getByRole("button", { name: "Open restricted recovery review" }),
    ).toBeDisabled();
    fireEvent.click(
      screen.getByRole("button", { name: "Close restricted recovery review" }),
    );
    await screen.findByRole("button", {
      name: "Reopen restricted recovery review",
    });
    expect(screen.queryByText("Recovery inventory")).not.toBeInTheDocument();
    fireEvent.click(
      screen.getByRole("button", { name: "Reopen restricted recovery review" }),
    );
    await screen.findByText("Recovery inventory");
    expect(vi.mocked(invoke).mock.calls).toEqual([
      ["recovery_review_open", { home: "/disposable/review", confirmed: true }],
      ["recovery_review_close"],
      ["recovery_review_open", { home: "/disposable/review", confirmed: true }],
    ]);
  });
  it("keeps the owned review and inventory on close failure and allows retry", async () => {
    vi.mocked(invoke)
      .mockResolvedValueOnce(inventory)
      .mockRejectedValueOnce(new Error("review_close_failed"))
      .mockResolvedValueOnce(undefined);
    mount();
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(
      screen.getByRole("button", { name: "Open restricted recovery review" }),
    );
    await screen.findByText("Recovery inventory");
    fireEvent.click(
      screen.getByRole("button", { name: "Close restricted recovery review" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "review_close_failed",
    );
    expect(screen.getByText("Recovery inventory")).toBeInTheDocument();
    await waitFor(() =>
      expect(
        screen.getByRole("button", {
          name: "Close restricted recovery review",
        }),
      ).toBeEnabled(),
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Close restricted recovery review" }),
    );
    await screen.findByRole("button", {
      name: "Reopen restricted recovery review",
    });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
  it("does not offer Close or inventory after an open rejection", async () => {
    vi.mocked(invoke).mockRejectedValueOnce(new Error("review_home_invalid"));
    mount();
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(
      screen.getByRole("button", { name: "Open restricted recovery review" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "review_home_invalid",
    );
    expect(screen.queryByText("Recovery inventory")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", {
        name: "Close restricted recovery review",
      }),
    ).not.toBeInTheDocument();
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Open restricted recovery review" }),
      ).toBeEnabled(),
    );
  });
  it("serializes Close and Reopen while native close is pending", async () => {
    let finishClose!: () => void;
    vi.mocked(invoke)
      .mockResolvedValueOnce(inventory)
      .mockImplementationOnce(
        () =>
          new Promise<void>((resolve) => {
            finishClose = resolve;
          }),
      );
    mount();
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(
      screen.getByRole("button", { name: "Open restricted recovery review" }),
    );
    await screen.findByText("Recovery inventory");
    fireEvent.click(
      screen.getByRole("button", { name: "Close restricted recovery review" }),
    );
    await waitFor(() =>
      expect(
        screen.getByRole("button", {
          name: "Close restricted recovery review",
        }),
      ).toBeDisabled(),
    );
    expect(
      screen.getByRole("button", { name: "Open restricted recovery review" }),
    ).toBeDisabled();
    fireEvent.click(
      screen.getByRole("button", { name: "Close restricted recovery review" }),
    );
    expect(invoke).toHaveBeenCalledTimes(2);
    finishClose();
    await screen.findByRole("button", {
      name: "Reopen restricted recovery review",
    });
  });
});
