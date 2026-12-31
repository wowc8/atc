import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { UpdaterProvider } from "../../../hooks/useUpdater";
import { UpdatePanel } from "../UpdatePanel";

const { invoke } = vi.hoisted(() => ({ invoke: vi.fn() }));
vi.mock("@tauri-apps/api/core", () => ({ invoke }));
afterEach(() => {
  Reflect.deleteProperty(window, "__TAURI_INTERNALS__");
  vi.resetAllMocks();
});
function setup(available = true) {
  Object.defineProperty(window, "__TAURI_INTERNALS__", {
    value: {},
    configurable: true,
  });
  let id = 0;
  invoke.mockImplementation((command: string) => {
    if (command === "updater_availability")
      return Promise.resolve({
        available,
        version: "1.0.0",
        channel: "stable",
        reason: "gated",
      });
    if (command === "updater_prepare")
      return Promise.resolve({
        state: "verified",
        version: `2.0.${++id}`,
        install_enabled: true,
        candidate_id: id,
      });
    if (command === "updater_install_confirmed") return Promise.resolve();
    throw new Error(`unexpected command: ${command}`);
  });
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <UpdaterProvider>
        <UpdatePanel />
      </UpdaterProvider>
    </QueryClientProvider>,
  );
}
const installCalls = () =>
  invoke.mock.calls.filter(([name]) => name === "updater_install_confirmed");
async function prepare() {
  const button = screen.getByRole("button", {
    name: "Prepare signed update (no install)",
  });
  await waitFor(() => expect(button).toBeEnabled());
  await userEvent.click(button);
  await waitFor(() => expect(button).toBeEnabled());
}
it("requires real panel consent and serializes the exact prepared ID without GitHub discovery", async () => {
  setup();
  await prepare();
  const install = screen.getByRole("button", { name: "Download and install" });
  expect(install).toBeEnabled();
  await userEvent.click(install);
  expect(
    screen.getByText(/ATC will relaunch after installation/),
  ).toBeVisible();
  expect(installCalls()).toHaveLength(0);
  await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(installCalls()).toHaveLength(0);
  await userEvent.click(install);
  let finish!: () => void;
  invoke.mockImplementationOnce(
    () =>
      new Promise<void>((resolve) => {
        finish = resolve;
      }),
  );
  await userEvent.click(
    screen.getByRole("button", { name: "Install verified update" }),
  );
  await waitFor(() =>
    expect(installCalls()).toEqual([
      ["updater_install_confirmed", { confirmed: true, candidateId: 1 }],
    ]),
  );
  expect(
    screen.getByRole("button", { name: "Discard signed candidate" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("button", { name: "Prepare signed update (no install)" }),
  ).toBeDisabled();
  await act(async () => {
    finish();
  });
  await waitFor(() =>
    expect(screen.getByText(/Waiting for native relaunch/)).toBeVisible(),
  );
  expect(
    screen.getByRole("button", { name: "Download and install" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("button", { name: "Discard signed candidate" }),
  ).toBeDisabled();
  expect(
    screen.getByRole("button", { name: "Check for updates" }),
  ).toBeDisabled();
});
it("closes an old confirmation when a new candidate is prepared", async () => {
  setup();
  await prepare();
  await userEvent.click(
    screen.getByRole("button", { name: "Download and install" }),
  );
  expect(
    screen.getByRole("button", { name: "Install verified update" }),
  ).toBeVisible();
  await prepare();
  expect(
    screen.queryByRole("button", { name: "Install verified update" }),
  ).not.toBeInTheDocument();
  expect(installCalls()).toHaveLength(0);
  await userEvent.click(
    screen.getByRole("button", { name: "Download and install" }),
  );
  await userEvent.click(
    screen.getByRole("button", { name: "Install verified update" }),
  );
  await waitFor(() =>
    expect(installCalls()).toEqual([
      ["updater_install_confirmed", { confirmed: true, candidateId: 2 }],
    ]),
  );
});
it("keeps the current unavailable production gate closed even with a verified candidate", async () => {
  setup(false);
  await prepare();
  expect(
    screen.getByRole("button", { name: "Download and install" }),
  ).toBeDisabled();
  expect(installCalls()).toHaveLength(0);
});

it("checks and downloads through the ordinary button without public release metadata", async () => {
  setup();
  await waitFor(() =>
    expect(
      screen.getByRole("button", {
        name: "Prepare signed update (no install)",
      }),
    ).toBeEnabled(),
  );
  await userEvent.click(
    screen.getByRole("button", { name: "Check for updates" }),
  );
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Download and install" }),
    ).toBeEnabled(),
  );
  expect(
    invoke.mock.calls.filter(([name]) => name === "updater_prepare"),
  ).toHaveLength(1);
  expect(screen.getByRole("status")).toHaveTextContent(
    "Signature verified update available: 2.0.1",
  );
  expect(installCalls()).toHaveLength(0);
  await userEvent.click(
    screen.getByRole("button", { name: "Download and install" }),
  );
  expect(installCalls()).toHaveLength(0);
  await userEvent.click(
    screen.getByRole("button", { name: "Install verified update" }),
  );
  await waitFor(() =>
    expect(installCalls()).toEqual([
      ["updater_install_confirmed", { confirmed: true, candidateId: 1 }],
    ]),
  );
});
