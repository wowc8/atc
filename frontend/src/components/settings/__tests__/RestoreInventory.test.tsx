import { beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RestoreInventory } from "../RestoreInventory";
import { api } from "../../../utils/api";

vi.mock("../../../utils/api", () => ({ api: { post: vi.fn() } }));
const inventory = {
  version: 1,
  state: "inventory_review",
  archive_sha256: "a".repeat(64),
  database_sha256: "b".repeat(64),
  projects: [{ project_id: "p", original_repo_path: "/old/repo" }],
  context_count: 3,
  staging_allowed: false,
  activation_allowed: false,
};
function mount() {
  return render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { mutations: { retry: false } } })
      }
    >
      <RestoreInventory />
    </QueryClientProvider>,
  );
}
beforeEach(() => {
  cleanup();
  vi.resetAllMocks();
});

describe("read-only restore selection", () => {
  it("validates a chosen path, reviews inventory and clears stale results on edit", async () => {
    vi.mocked(api.post).mockResolvedValue(inventory);
    const user = userEvent.setup();
    mount();
    await user.click(screen.getByText("Review a backup"));
    const path = screen.getByLabelText("Local backup path");
    expect(
      screen.getByRole("button", { name: "Review backup" }),
    ).toBeDisabled();
    await user.type(path, "/backups/example.atcb");
    await user.click(screen.getByRole("button", { name: "Review backup" }));
    expect(await screen.findByRole("status")).toHaveTextContent(
      "1 project · 3 context entries",
    );
    expect(screen.getByText("/old/repo")).toBeVisible();
    expect(screen.getByText(/No data has been restored/)).toBeVisible();
    expect(api.post).toHaveBeenCalledExactlyOnceWith("/backup/inspect", {
      path: "/backups/example.atcb",
    });
    await user.type(path, "x");
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });
  it("disables input during inspection and reports errors without a stale inventory", async () => {
    let reject!: (error: Error) => void;
    vi.mocked(api.post).mockImplementation(
      () =>
        new Promise((_resolve, rejectPromise) => {
          reject = rejectPromise;
        }),
    );
    const user = userEvent.setup();
    mount();
    await user.click(screen.getByText("Review a backup"));
    const path = screen.getByLabelText("Local backup path");
    await user.type(path, "/bad.atcb");
    await user.click(screen.getByRole("button", { name: "Review backup" }));
    expect(path).toBeDisabled();
    reject(new Error("Unsupported staging artifact schema or manifest"));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Unsupported staging artifact",
    );
    expect(path).toBeEnabled();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });
  it("fails closed if an incompatible server claims activation or staging is allowed", async () => {
    vi.mocked(api.post).mockResolvedValue({
      ...inventory,
      activation_allowed: true,
    });
    const user = userEvent.setup();
    mount();
    await user.click(screen.getByText("Review a backup"));
    await user.type(screen.getByLabelText("Local backup path"), "/backup.atcb");
    await user.click(screen.getByRole("button", { name: "Review backup" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Unsupported backup review response",
    );
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });
});
