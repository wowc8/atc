import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RestoreWizard, validatePlan, validateStage } from "../RestoreWizard";
import { validateInventory } from "../RestoreInventory";
import { api } from "../../../utils/api";
import { invoke } from "@tauri-apps/api/core";
vi.mock("@tauri-apps/api/core", () => ({
  invoke: vi.fn(),
  isTauri: () => true,
}));
const activationCalls = () =>
  vi
    .mocked(invoke)
    .mock.calls.filter(
      ([command]) => command === "recovery_activate_confirmed",
    );

vi.mock("../../../utils/api", () => ({ api: { post: vi.fn() } }));
const inventory = {
  version: 1,
  state: "inventory_review",
  archive_sha256: "a".repeat(64),
  database_sha256: "b".repeat(64),
  projects: [
    { project_id: "p", original_repo_path: "/old/repo" },
    { project_id: "q", original_repo_path: null },
  ],
  context_count: 1,
  activation_allowed: false,
  staging_allowed: false,
};
const request = {
  projects: { p: "/local/repo", q: null },
  roots: ["/local"],
  root_mappings: [] as string[][],
};
const prepared = {
  version: 1,
  state: "staging_plan",
  destination: "/isolated/review-id",
  activation_allowed: false,
  document: {
    version: 1,
    request,
    approval: {
      approval_sha256: "c".repeat(64),
      artifact: {
        archive_sha256: inventory.archive_sha256,
        database_sha256: inventory.database_sha256,
      },
      plan: {
        activation_allowed: false,
        projects: [
          { project_id: "p", action: "map", destination: "/local/repo" },
          { project_id: "q", action: "detach", destination: null },
        ],
        contexts: [
          {
            reference: { record_id: "global" },
            status: "unresolved",
            destination: null,
          },
        ],
      },
    },
  },
};
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(invoke).mockImplementation(async (command) => {
    if (command === "recovery_transaction_status")
      return {
        state: "ordinary",
        recovery_required: false,
        activation_allowed: false,
        auto_resume: false,
        reason: "No retained recovery transaction",
      };
    throw new Error(`Unexpected command: ${command}`);
  });
});
afterEach(cleanup);
function mount() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <RestoreWizard />
    </QueryClientProvider>,
  );
  return userEvent.setup();
}
async function inspect(user: ReturnType<typeof userEvent.setup>) {
  await user.click(
    screen.getByRole("button", { name: "Prepare review-only restore" }),
  );
  await user.type(screen.getByLabelText("Backup file path"), "/backup.atcb");
  await user.click(screen.getByRole("button", { name: "Inspect backup" }));
  await screen.findByLabelText("Decision for p");
}
async function choose(user: ReturnType<typeof userEvent.setup>) {
  await user.selectOptions(screen.getByLabelText("Decision for p"), "map");
  await user.type(screen.getByLabelText("Local roots"), "/local");
  await user.type(screen.getByLabelText("Destination for p"), "/local/repo");
  expect(
    screen.getByRole("button", { name: "Review restore plan" }),
  ).toBeDisabled();
  await user.selectOptions(screen.getByLabelText("Decision for q"), "detach");
  await user.click(screen.getByRole("button", { name: "Review restore plan" }));
  await screen.findByRole("button", { name: "Create review home" });
}
describe("RestoreWizard", () => {
  it.each(["cancel", "activate", "lost_ack"])(
    "mounted staged Settings %s path",
    async (action) => {
      const identity = {
        instance_id: "11111111-1111-4111-8111-111111111111",
        generation: "22222222-2222-4222-8222-222222222222",
        mode: "review",
      };
      const document = {
        version: 1,
        destination: prepared.destination,
        identity,
        archive_sha256: inventory.archive_sha256,
        mapping_approval_sha256: prepared.document.approval.approval_sha256,
        consent_sha256: "d".repeat(64),
        projects: prepared.document.approval.plan.projects,
        chosen_local_roots: request.roots,
        agents_paused: true,
        auto_resume: false,
        runtime_enabled: false,
      };
      const transaction = "33333333-3333-4333-8333-333333333333";
      vi.mocked(api.post)
        .mockResolvedValueOnce(inventory)
        .mockResolvedValueOnce(prepared)
        .mockResolvedValueOnce({
          version: 1,
          home: prepared.destination,
          state: "paused_review",
          activation_allowed: false,
          identity,
          project_count: 2,
        })
        .mockResolvedValueOnce(document)
        .mockResolvedValueOnce({
          version: 1,
          state: "activation_prepared",
          transaction_id: transaction,
          document,
          agents_paused: true,
          runtime_enabled: false,
        });
      vi.mocked(invoke).mockImplementation(async (command) => {
        if (command === "recovery_transaction_status")
          return {
            state: "ordinary",
            recovery_required: false,
            activation_allowed: false,
            auto_resume: false,
            reason: "No retained recovery transaction",
          };
        if (command !== "recovery_activate_confirmed")
          throw new Error(`Unexpected command: ${command}`);
        if (action === "lost_ack") throw new Error("ack lost");
        return {
          state: "destination_activated",
          home: "/isolated/normal",
          agents_paused: true,
          auto_resume: false,
          native_generation: 2,
        };
      });
      const user = mount();
      await inspect(user);
      await choose(user);
      await user.click(
        screen.getByLabelText(/I approve these project choices/),
      );
      await user.click(
        screen.getByRole("button", { name: "Create review home" }),
      );
      await user.click(
        await screen.findByRole("button", { name: "Review activation" }),
      );
      const activate = await screen.findByRole("button", {
        name: "Activate with agents paused",
      });
      expect(activate).toBeDisabled();
      if (action === "cancel") {
        await user.click(
          screen.getByRole("button", { name: "Cancel activation" }),
        );
        expect(api.post).toHaveBeenCalledTimes(4);
        expect(activationCalls()).toEqual([]);
      } else {
        await user.click(screen.getByLabelText(/I consent to stop/));
        await user.click(activate);
        if (action === "lost_ack") await screen.findByRole("alert");
        else await screen.findByText(/Restored home active/);
        expect(activationCalls()).toEqual([
          [
            "recovery_activate_confirmed",
            { operation: expect.any(String), transaction, confirmed: true },
          ],
        ]);
        expect(activate).toBeDisabled();
      }
    },
  );
  it("requires every decision including null repos, confirms exact roots/destination, stages once and never activates", async () => {
    vi.mocked(api.post)
      .mockResolvedValueOnce(inventory)
      .mockResolvedValueOnce(prepared)
      .mockResolvedValueOnce({
        version: 1,
        home: prepared.destination,
        state: "paused_review",
        activation_allowed: false,
        identity: {
          generation: "22222222-2222-4222-8222-222222222222",
          instance_id: "11111111-1111-4111-8111-111111111111",
          mode: "review",
        },
        project_count: 2,
      });
    const user = mount();
    await inspect(user);
    expect(
      screen.getByRole("button", { name: "Review restore plan" }),
    ).toBeDisabled();
    await choose(user);
    expect(screen.getByText(prepared.destination)).toBeVisible();
    expect(screen.getByText(/Approved local roots: \/local/)).toBeVisible();
    expect(
      screen.getByRole("button", { name: "Create review home" }),
    ).toBeDisabled();
    expect(api.post).toHaveBeenNthCalledWith(2, "/backup/recovery/plan", {
      path: "/backup.atcb",
      archive_sha256: inventory.archive_sha256,
      operation_id: expect.any(String),
      ...request,
    });
    await user.click(screen.getByRole("checkbox"));
    await user.click(
      screen.getByRole("button", { name: "Create review home" }),
    );
    expect(
      await screen.findByRole("button", { name: "Review activation" }),
    ).toBeVisible();
    expect(api.post).toHaveBeenNthCalledWith(3, "/backup/recovery/stage", {
      path: "/backup.atcb",
      document: prepared.document,
      destination: prepared.destination,
      operation_id: expect.any(String),
      confirmed: true,
    });
    expect(api.post).toHaveBeenCalledTimes(3);
    await user.click(screen.getByRole("button", { name: "Close preparation" }));
    await user.click(
      screen.getByRole("button", { name: "Prepare review-only restore" }),
    );
    expect(
      screen.queryByRole("button", { name: "Create review home" }),
    ).not.toBeInTheDocument();
  });
  it("does not retry ambiguous staging failure or permit editing an approved plan", async () => {
    vi.mocked(api.post)
      .mockResolvedValueOnce(inventory)
      .mockResolvedValueOnce(prepared)
      .mockRejectedValueOnce(new Error("Connection lost"));
    const user = mount();
    await inspect(user);
    await choose(user);
    expect(screen.getByLabelText("Local roots")).toBeDisabled();
    expect(screen.getByLabelText("Backup file path")).toBeDisabled();
    await user.click(screen.getByRole("checkbox"));
    await user.click(
      screen.getByRole("button", { name: "Create review home" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Connection lost",
    );
    expect(
      screen.getByRole("button", { name: "Create review home" }),
    ).toBeDisabled();
    expect(screen.getByText(/never remove its safety markers/)).toBeVisible();
    expect(api.post).toHaveBeenCalledTimes(3);
  });
  it("fails closed on unsupported inspection", async () => {
    vi.mocked(api.post).mockRejectedValue(new Error("Unsupported schema"));
    const user = mount();
    await user.click(
      screen.getByRole("button", { name: "Prepare review-only restore" }),
    );
    await user.type(screen.getByLabelText("Backup file path"), "/backup.atcb");
    await user.click(screen.getByRole("button", { name: "Inspect backup" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Unsupported schema",
    );
    expect(api.post).toHaveBeenCalledTimes(1);
  });
  it("validates every rendered plan row and exact artifact/request binding", () => {
    const validInventory = validateInventory(inventory);
    const valid = validatePlan(prepared, validInventory, request);
    expect(valid).toBe(prepared);
    const invalid: unknown[] = [null, {}, { ...prepared, document: null }];
    for (const mutate of [
      (p: typeof prepared) => {
        p.document.approval.artifact.database_sha256 = "d".repeat(64);
      },
      (p: typeof prepared) => {
        p.document.request.root_mappings = [["/old", "/local"]];
      },
      (p: typeof prepared) => {
        p.document.approval.plan.projects = [];
      },
      (p: typeof prepared) => {
        p.document.approval.plan.projects[0]!.action = "activate";
      },
      (p: typeof prepared) => {
        p.document.approval.plan.contexts[0]!.reference.record_id = "";
      },
      (p: typeof prepared) => {
        p.document.approval.plan.contexts = [];
      },
    ]) {
      const copy = structuredClone(prepared);
      mutate(copy);
      invalid.push(copy);
    }
    for (const value of invalid)
      expect(() => validatePlan(value, validInventory, request)).toThrow(
        "Unsupported restore plan response",
      );
    const staged = {
      version: 1,
      home: prepared.destination,
      state: "paused_review",
      activation_allowed: false,
      identity: {
        mode: "review",
        instance_id: "11111111-1111-4111-8111-111111111111",
        generation: "22222222-2222-4222-8222-222222222222",
      },
      project_count: 2,
    };
    expect(validateStage(staged, valid)).toBe(staged);
    for (const value of [
      null,
      {},
      { ...staged, home: "/other" },
      { ...staged, project_count: 1 },
      { ...staged, activation_allowed: true },
      { ...staged, identity: { mode: "review", generation: "bad" } },
    ]) {
      expect(() => validateStage(value, valid)).toThrow(
        "Unverified staging response",
      );
    }
  });
  it.each([
    null,
    {},
    { ...inventory, projects: null },
    { ...inventory, projects: [null] },
    { ...inventory, projects: [{ project_id: 42, original_repo_path: null }] },
    { ...inventory, projects: [{ project_id: "p", original_repo_path: {} }] },
    { ...inventory, projects: [inventory.projects[0], inventory.projects[0]] },
    { ...inventory, archive_sha256: "bad" },
    { ...inventory, database_sha256: null },
    { ...inventory, context_count: -1 },
    { ...inventory, context_count: 1.5 },
    { ...inventory, activation_allowed: true },
    { ...inventory, staging_allowed: true },
  ])("rejects malformed projected inventory %#", (value) => {
    expect(() => validateInventory(value)).toThrow(
      "Unsupported backup review response",
    );
  });
});
