import { afterEach, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { invoke } from "@tauri-apps/api/core";
import { OrdinaryQuit } from "../OrdinaryQuit";

vi.mock("@tauri-apps/api/core", () => ({
  invoke: vi.fn(),
  isTauri: () => true,
}));
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

function mount(choice = true, error = "quit_active_work_choice_required") {
  vi.mocked(invoke).mockImplementation(async (command) => {
    if (command === "ordinary_quit_status")
      return { choice_required: choice, busy: false, error };
    return null;
  });
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <OrdinaryQuit />
    </QueryClientProvider>,
  );
}

it("discloses retained work and defaults focus to keeping ATC open without sending consent", async () => {
  mount();
  const cancel = await screen.findByRole("button", { name: "Keep ATC open" });
  expect(cancel).toHaveFocus();
  expect(
    screen.getByText(/continued execution and reconnection are not guaranteed/),
  ).toBeInTheDocument();
  expect(
    vi
      .mocked(invoke)
      .mock.calls.every(([command]) => command === "ordinary_quit_status"),
  ).toBe(true);
  await userEvent.click(cancel);
  await waitFor(() =>
    expect(invoke).toHaveBeenCalledWith("ordinary_quit_decide", {
      decision: "cancel",
    }),
  );
});

it("sends leave-work consent only on explicit click", async () => {
  mount();
  await userEvent.click(
    await screen.findByRole("button", { name: "Quit and leave work running" }),
  );
  await waitFor(() =>
    expect(invoke).toHaveBeenCalledWith("ordinary_quit_decide", {
      decision: "leave_work_running",
    }),
  );
});

it("shows failure and retries without inventing provider-stop or transfer success", async () => {
  mount(false, "ordinary_quit_resources_unverified");
  expect(
    await screen.findByText(
      /Quit did not complete: ordinary_quit_resources_unverified/,
    ),
  ).toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "Quit and leave work running" }),
  ).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Retry Quit" }));
  await waitFor(() =>
    expect(invoke).toHaveBeenCalledWith("ordinary_quit_decide", {
      decision: "retry",
    }),
  );
});
