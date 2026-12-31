import { beforeEach, afterEach, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { invoke } from "@tauri-apps/api/core";
import { RecoveryTransactionStatus } from "../RecoveryTransactionStatus";
vi.mock("@tauri-apps/api/core", () => ({
  invoke: vi.fn(),
  isTauri: () => true,
}));
const status = {
  state: "custody_unavailable",
  recovery_required: true,
  activation_allowed: false,
  auto_resume: false,
  reason: "Original startup blocked",
};
const selected = {
  state: "fresh_home_selected",
  home: "/private/fresh",
  agents_paused: true,
  auto_resume: false,
  restart_required: true,
};
let client: QueryClient;
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(invoke).mockImplementation(async (command) =>
    command === "recovery_transaction_status" ? status : selected,
  );
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
});
afterEach(() => {
  cleanup();
  client.clear();
});
async function mount() {
  render(
    <QueryClientProvider client={client}>
      <RecoveryTransactionStatus />
    </QueryClientProvider>,
  );
  await screen.findByText("Original startup blocked");
  const user = userEvent.setup();
  await user.click(
    screen.getByRole("button", { name: "Recover into a fresh paused home" }),
  );
  await user.type(screen.getByLabelText("Preserved source home"), "/source");
  await user.type(
    screen.getByLabelText("Fresh recovery operation ID"),
    "operation",
  );
  await user.type(
    screen.getByLabelText("Fresh recovery transaction ID"),
    "transaction",
  );
  return user;
}
it("discloses the durable external-store layout without claiming populated-runtime recovery", async () => {
  await mount();
  expect(screen.getByText(/ATC_FRESH_RECOVERY_STORE/)).toHaveTextContent(
    /existing private, canonical directory outside both originals on durable storage/,
  );
  expect(screen.getByText(/ATC_FRESH_RECOVERY_STORE/)).toHaveTextContent(
    /Finder launches reuse it without/,
  );
  expect(screen.getByText(/ATC_FRESH_RECOVERY_STORE/)).toHaveTextContent(
    /not full non-empty-runtime crash recovery/,
  );
  expect(invoke).toHaveBeenCalledExactlyOnceWith("recovery_transaction_status");
});
it("saves only explicitly through native IPC, without preparing or relaunching", async () => {
  const user = await mount();
  vi.mocked(invoke).mockResolvedValue("/private/durable");
  await user.type(
    screen.getByLabelText("Durable recovery store"),
    "/private/durable",
  );
  const save = screen.getByRole("button", {
    name: "Save durable store for future launches",
  });
  await user.click(save);
  expect(await screen.findByText(/Saved durable store:/)).toBeVisible();
  expect(invoke).toHaveBeenLastCalledWith(
    "recovery_fresh_store_configure_confirmed",
    { store: "/private/durable", confirmed: true },
  );
  expect(invoke).toHaveBeenCalledTimes(2);
  expect(save).toBeDisabled();
});

it("does not replay an uncertain store save or permit recovery afterwards", async () => {
  const user = await mount();
  vi.mocked(invoke).mockRejectedValue(new Error("publish_uncertain"));
  await user.type(
    screen.getByLabelText("Durable recovery store"),
    "/private/durable",
  );
  const save = screen.getByRole("button", {
    name: "Save durable store for future launches",
  });
  await user.click(save);
  expect(await screen.findByText(/Configuration uncertain/)).toBeVisible();
  expect(save).toBeDisabled();
  expect(
    screen.getByRole("button", {
      name: "Prepare and select fresh paused home",
    }),
  ).toBeDisabled();
  expect(invoke).toHaveBeenCalledTimes(2);
});

it("invokes preparation from the shared startup/Settings surface only after consent, and separately consents to relaunch", async () => {
  const user = await mount();
  const button = screen.getByRole("button", {
    name: "Prepare and select fresh paused home",
  });
  expect(button).toBeDisabled();
  expect(invoke).toHaveBeenCalledTimes(1);
  await user.click(
    screen.getByRole("checkbox", { name: /discard destination changes/ }),
  );
  await user.click(button);
  expect(
    await screen.findByText(/Fresh home selected: \/private\/fresh/),
  ).toBeVisible();
  expect(invoke).toHaveBeenCalledWith("recovery_fresh_prepare_confirmed", {
    source: "/source",
    operation: "operation",
    transaction: "transaction",
    confirmed: true,
  });
  expect(button).toBeDisabled();
  const launch = screen.getByRole("button", {
    name: "Relaunch into fresh paused home",
  });
  expect(launch).toBeDisabled();
  await user.click(
    screen.getByRole("checkbox", { name: /relaunch this desktop/ }),
  );
  await user.click(launch);
  expect(invoke).toHaveBeenCalledWith("recovery_fresh_launch_confirmed", {
    confirmed: true,
  });
  expect(launch).toBeDisabled();
});
it("cancels before preparation without mutation or stale consent", async () => {
  const user = await mount();
  await user.click(screen.getByRole("checkbox"));
  await user.click(
    screen.getByRole("button", { name: "Cancel fresh recovery" }),
  );
  expect(invoke).toHaveBeenCalledExactlyOnceWith("recovery_transaction_status");
  await user.click(
    screen.getByRole("button", { name: "Recover into a fresh paused home" }),
  );
  expect(screen.getByRole("checkbox")).not.toBeChecked();
});
it.each(["refusal", "malformed"])(
  "preserves an uncertain %s without replay or launch",
  async (mode) => {
    const user = await mount();
    vi.mocked(invoke).mockImplementation(async (command) => {
      if (command === "recovery_transaction_status") return status;
      if (mode === "refusal") throw new Error("fresh_recovery_refused");
      return { ...selected, auto_resume: true };
    });
    await user.click(screen.getByRole("checkbox"));
    await user.click(
      screen.getByRole("button", {
        name: "Prepare and select fresh paused home",
      }),
    );
    expect(await screen.findByText(/Recovery may be incomplete/)).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Relaunch into fresh paused home" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", {
        name: "Prepare and select fresh paused home",
      }),
    ).toBeDisabled();
  },
);
it("does not offer fresh launch when a desktop owner is retained", async () => {
  vi.mocked(invoke).mockResolvedValue({
    ...status,
    state: "recovery_required",
  });
  render(
    <QueryClientProvider client={client}>
      <RecoveryTransactionStatus />
    </QueryClientProvider>,
  );
  await screen.findByText("Original startup blocked");
  expect(
    screen.getByRole("button", { name: "Recover into a fresh paused home" }),
  ).toBeDisabled();
});
