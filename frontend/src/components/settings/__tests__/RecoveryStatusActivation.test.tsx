import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { act, cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { invoke } from "@tauri-apps/api/core";
import { api } from "../../../utils/api";
import { RestoreActivation } from "../RestoreActivation";
import { RecoveryTransactionStatus } from "../RecoveryTransactionStatus";
vi.mock("@tauri-apps/api/core", () => ({
  invoke: vi.fn(),
  isTauri: () => true,
}));
vi.mock("../../../utils/api", () => ({ api: { post: vi.fn() } }));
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
const prepared = {
  version: 1,
  state: "activation_prepared",
  transaction_id: "33333333-3333-4333-8333-333333333333",
  document,
  agents_paused: true,
  runtime_enabled: false,
};
const activated = {
  state: "destination_activated",
  home: "/normal",
  agents_paused: true,
  auto_resume: false,
  native_generation: 2,
};
const status = (reason: string) => ({
  state: "ordinary",
  recovery_required: false,
  activation_allowed: false,
  auto_resume: false,
  reason,
});
function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<T>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}
const clients: QueryClient[] = [];
function mount() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  clients.push(client);
  render(
    <QueryClientProvider client={client}>
      <RecoveryTransactionStatus />
      <RestoreActivation
        operation="operation"
        home="/review"
        identity={identity}
        archiveSha256={document.archive_sha256}
        mappingApprovalSha256={document.mapping_approval_sha256}
        onBusy={vi.fn()}
      />
    </QueryClientProvider>,
  );
  return { user: userEvent.setup(), client };
}
async function consent(user: ReturnType<typeof userEvent.setup>) {
  await screen.findByText("Old source status");
  await user.click(screen.getByRole("button", { name: "Review activation" }));
  await screen.findByRole("checkbox");
  await user.click(screen.getByRole("checkbox"));
}
function statusSurface() {
  return within(screen.getByRole("region", { name: "Native recovery status" }));
}
beforeEach(() => vi.resetAllMocks());
afterEach(() => {
  cleanup();
  clients.splice(0).forEach((client) => client.clear());
});
it("hides source status during preparation, native handoff and success reconciliation", async () => {
  const reservation = deferred<typeof prepared>();
  const handoff = deferred<typeof activated>();
  const refresh = deferred<ReturnType<typeof status>>();
  let reads = 0;
  vi.mocked(invoke).mockImplementation((command) => {
    if (command === "recovery_transaction_status")
      return (
        ++reads === 1
          ? Promise.resolve(status("Old source status"))
          : refresh.promise
      ) as ReturnType<typeof invoke>;
    return handoff.promise as ReturnType<typeof invoke>;
  });
  vi.mocked(api.post)
    .mockResolvedValueOnce(document)
    .mockReturnValueOnce(reservation.promise);
  const { user } = mount();
  await consent(user);
  await user.click(
    screen.getByRole("button", { name: "Activate with agents paused" }),
  );
  expect(
    statusSurface().queryByText("Old source status"),
  ).not.toBeInTheDocument();
  expect(
    statusSurface().getByRole("button", { name: "Refresh recovery status" }),
  ).toBeDisabled();
  await act(async () => reservation.resolve(prepared));
  expect(
    statusSurface().queryByText("Old source status"),
  ).not.toBeInTheDocument();
  await act(async () => handoff.resolve(activated));
  expect(
    statusSurface().queryByText("Old source status"),
  ).not.toBeInTheDocument();
  await act(async () => refresh.resolve(status("Destination status")));
  expect(await screen.findByText("Destination status")).toBeVisible();
  expect(
    await screen.findByText(/Restored home active: \/normal/),
  ).toBeVisible();
  expect(reads).toBe(2);
});
it.each(["prepare", "native"])(
  "reconciles after %s failure without replaying activation",
  async (phase) => {
    const failure = deferred<never>();
    let reads = 0;
    vi.mocked(invoke).mockImplementation((command) =>
      command === "recovery_transaction_status"
        ? (Promise.resolve(
            status(
              ++reads === 1 ? "Old source status" : "Reconciled failure status",
            ),
          ) as ReturnType<typeof invoke>)
        : failure.promise,
    );
    vi.mocked(api.post).mockResolvedValueOnce(document);
    if (phase === "prepare")
      vi.mocked(api.post).mockReturnValueOnce(failure.promise);
    else vi.mocked(api.post).mockResolvedValueOnce(prepared);
    const { user } = mount();
    await consent(user);
    await user.click(
      screen.getByRole("button", { name: "Activate with agents paused" }),
    );
    expect(
      statusSurface().queryByText("Old source status"),
    ).not.toBeInTheDocument();
    await act(async () => failure.reject(new Error("Connection lost")));
    expect(await screen.findByText("Reconciled failure status")).toBeVisible();
    expect(screen.getByText(/Connection lost/)).toBeVisible();
    expect(
      screen.getByRole("button", { name: "Activate with agents paused" }),
    ).toBeDisabled();
    expect(reads).toBe(2);
    expect(api.post).toHaveBeenCalledTimes(2);
    expect(
      vi
        .mocked(invoke)
        .mock.calls.filter(
          ([command]) => command === "recovery_activate_confirmed",
        ),
    ).toHaveLength(phase === "native" ? 1 : 0);
  },
);
it("does not expose cached source status when reconciliation fails, and allows read-only refresh", async () => {
  let reads = 0;
  vi.mocked(invoke).mockImplementation((command) => {
    if (command !== "recovery_transaction_status")
      return Promise.resolve(activated) as ReturnType<typeof invoke>;
    reads++;
    if (reads === 2)
      return Promise.reject(new Error("Native status disconnected"));
    return Promise.resolve(
      status(reads === 1 ? "Old source status" : "Reconnected status"),
    ) as ReturnType<typeof invoke>;
  });
  vi.mocked(api.post)
    .mockResolvedValueOnce(document)
    .mockResolvedValueOnce(prepared);
  const { user } = mount();
  await consent(user);
  await user.click(
    screen.getByRole("button", { name: "Activate with agents paused" }),
  );
  expect(await screen.findByText(/Native status disconnected/)).toBeVisible();
  expect(
    statusSurface().queryByText("Old source status"),
  ).not.toBeInTheDocument();
  await user.click(
    screen.getByRole("button", { name: "Refresh recovery status" }),
  );
  expect(await screen.findByText("Reconnected status")).toBeVisible();
  expect(reads).toBe(3);
});
it("cancel after consent does not mutate or invalidate native status", async () => {
  vi.mocked(invoke).mockResolvedValue(status("Old source status"));
  vi.mocked(api.post).mockResolvedValue(document);
  const { user, client } = mount();
  await consent(user);
  const before = client.getQueryState(["native-recovery-transaction"]);
  await user.click(screen.getByRole("button", { name: "Cancel activation" }));
  expect(
    screen.getByText(/Activation cancelled before reservation/),
  ).toBeVisible();
  expect(screen.getByText("Old source status")).toBeVisible();
  expect(client.getQueryState(["native-recovery-transaction"])).toEqual(before);
  expect(api.post).toHaveBeenCalledExactlyOnceWith(
    "/backup/recovery/activation/plan",
    { operation_id: "operation" },
  );
  expect(invoke).toHaveBeenCalledExactlyOnceWith("recovery_transaction_status");
});
