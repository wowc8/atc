import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { invoke } from "@tauri-apps/api/core";
import { api } from "../../../utils/api";
import { RestoreActivation } from "../RestoreActivation";
vi.mock("../../../utils/api", () => ({ api: { post: vi.fn() } }));
vi.mock("@tauri-apps/api/core", () => ({
  invoke: vi.fn(),
  isTauri: () => true,
}));
const identity = {
  instance_id: "11111111-1111-4111-8111-111111111111",
  generation: "22222222-2222-4222-8222-222222222222",
  mode: "review" as const,
};
const document = {
  version: 1,
  destination: "/review",
  identity,
  archive_sha256: "a".repeat(64),
  mapping_approval_sha256: "b".repeat(64),
  consent_sha256: "c".repeat(64),
  projects: [],
  chosen_local_roots: [],
  agents_paused: true,
  auto_resume: false,
  runtime_enabled: false,
};
const transaction = "33333333-3333-4333-8333-333333333333";
function mount() {
  const onBusy = vi.fn();
  const view = render(
    <QueryClientProvider client={new QueryClient()}>
      <RestoreActivation
        operation="operation"
        home="/review"
        identity={identity}
        archiveSha256={document.archive_sha256}
        mappingApprovalSha256={document.mapping_approval_sha256}
        onBusy={onBusy}
      />
    </QueryClientProvider>,
  );
  return { ...view, onBusy, user: userEvent.setup() };
}
beforeEach(() => vi.resetAllMocks());
afterEach(cleanup);
describe("ordinary activation consent", () => {
  it("cancels without reservation or native mutation", async () => {
    const { user } = mount();
    await user.click(screen.getByRole("button", { name: "Cancel activation" }));
    expect(api.post).not.toHaveBeenCalled();
    expect(invoke).not.toHaveBeenCalled();
  });
  it("uses exact prepared transaction only after consent", async () => {
    vi.mocked(api.post).mockResolvedValueOnce(document).mockResolvedValueOnce({
      version: 1,
      state: "activation_prepared",
      transaction_id: transaction,
      document,
      agents_paused: true,
      runtime_enabled: false,
    });
    vi.mocked(invoke).mockResolvedValue({
      state: "destination_activated",
      home: "/normal",
      agents_paused: true,
      auto_resume: false,
      native_generation: 2,
    });
    const { user, onBusy } = mount();
    await user.click(screen.getByRole("button", { name: "Review activation" }));
    const activate = await screen.findByRole("button", {
      name: "Activate with agents paused",
    });
    expect(activate).toBeDisabled();
    await user.click(screen.getByRole("checkbox"));
    await user.click(activate);
    await screen.findByText(/Restored home active: \/normal/);
    expect(api.post).toHaveBeenNthCalledWith(
      2,
      "/backup/recovery/activation/prepare",
      { operation_id: "operation", document, confirmed: true },
    );
    expect(invoke).toHaveBeenCalledExactlyOnceWith(
      "recovery_activate_confirmed",
      { operation: "operation", transaction, confirmed: true },
    );
    expect(onBusy.mock.calls).toEqual([[true], [false]]);
    expect(activate).toBeDisabled();
  });
  it.each(["reservation", "native"])(
    "does not replay an uncertain %s error",
    async (failure) => {
      vi.mocked(api.post).mockResolvedValueOnce(document);
      if (failure === "reservation")
        vi.mocked(api.post).mockRejectedValueOnce(new Error("connection lost"));
      else {
        vi.mocked(api.post).mockResolvedValueOnce({
          version: 1,
          state: "activation_prepared",
          transaction_id: transaction,
          document,
          agents_paused: true,
          runtime_enabled: false,
        });
        vi.mocked(invoke).mockRejectedValueOnce(new Error("ack lost"));
      }
      const { user, unmount } = mount();
      await user.click(
        screen.getByRole("button", { name: "Review activation" }),
      );
      await screen.findByRole("button", {
        name: "Activate with agents paused",
      });
      await user.click(screen.getByRole("checkbox"));
      await user.click(
        screen.getByRole("button", { name: "Activate with agents paused" }),
      );
      await screen.findByRole("alert");
      expect(
        screen.getByRole("button", { name: "Activate with agents paused" }),
      ).toBeDisabled();
      expect(
        screen.queryByRole("button", { name: "Cancel activation" }),
      ).toBeNull();
      unmount();
      mount();
      expect(api.post).toHaveBeenCalledTimes(2);
      expect(invoke).toHaveBeenCalledTimes(failure === "native" ? 1 : 0);
    },
  );
  it("rejects a substituted artifact before reservation", async () => {
    vi.mocked(api.post).mockResolvedValueOnce({
      ...document,
      archive_sha256: "d".repeat(64),
    });
    const { user } = mount();
    await user.click(screen.getByRole("button", { name: "Review activation" }));
    await screen.findByRole("alert");
    expect(api.post).toHaveBeenCalledTimes(1);
    expect(invoke).not.toHaveBeenCalled();
  });
});
