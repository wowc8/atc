import { beforeEach, afterEach, describe, it, expect, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import ContextPage from "../ContextPage";

const fixture = {
  projects: [
    { id: "alpha", name: "Alpha", status: "active" },
    { id: "beta", name: "Beta", status: "archived" },
  ],
  sessions: [
    {
      id: "ace-alpha",
      project_id: "alpha",
      session_type: "ace",
      name: "Ace Alpha",
    },
    {
      id: "ace-beta",
      project_id: "beta",
      session_type: "ace",
      name: "Ace Beta",
    },
  ],
  leaders: {
    alpha: { session_id: "leader-alpha" },
    beta: { session_id: "leader-beta" },
  },
  towerDetail: {
    current_session_id: "tower-session",
    current_project_id: "alpha",
  },
};
vi.mock("../../context/AppContext", () => ({
  useAppContext: () => ({ state: fixture }),
}));
let reads: string[];
let writes: { path: string; body: unknown }[];
let lateAlpha: ((r: Response) => void) | undefined;
const entry = (key: string) => ({
  id: key,
  key,
  value: `Saved ${key}`,
  scope: "project",
  entry_type: "text",
  restricted: false,
});
function mount() {
  return render(
    <QueryClientProvider
      client={
        new QueryClient({
          defaultOptions: { queries: { retry: false, gcTime: 0 } },
        })
      }
    >
      <ContextPage />
    </QueryClientProvider>,
  );
}
beforeEach(() => {
  reads = [];
  writes = [];
  lateAlpha = undefined;
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, options) => {
    const path = String(input);
    if (options?.method && options.method !== "GET") {
      writes.push({ path, body: JSON.parse(String(options.body ?? "{}")) });
      return new Response(JSON.stringify(entry("created")), { status: 201 });
    }
    reads.push(path);
    if (path.endsWith("/context-files"))
      return new Response(
        JSON.stringify({
          status: "available",
          source: "repository",
          message: "Read-only",
          files: [
            {
              name: "AGENTS.md",
              status: "available",
              content: `Instructions for ${path}`,
            },
            { name: "CLAUDE.md", status: "missing", content: null },
          ],
        }),
        { status: 200 },
      );
    if (path === "/api/projects/alpha/context" && lateAlpha)
      return new Promise<Response>((resolve) => {
        lateAlpha = resolve;
      });
    return new Response(
      JSON.stringify(
        path === "/api/tower/memory"
          ? [
              {
                id: "memory",
                key: "Saved memory",
                value: "Durable memory",
                project_id: null,
              },
            ]
          : [entry(path)],
      ),
      { status: 200 },
    );
  });
});
afterEach(() => vi.restoreAllMocks());

describe("central Context ownership", () => {
  it("separates global context from saved Tower memory and requires a project before reading or creating", async () => {
    mount();
    const user = userEvent.setup();
    await screen.findByText("/api/context");
    expect(screen.getByText(/Saved memory — Global/)).toBeInTheDocument();
    expect(
      screen.getByText(/Global context is saved in the app/),
    ).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Context scope"), "project");
    expect(screen.getByTestId("context-hub-create-btn")).toBeDisabled();
    expect(screen.getByText(/Select a project owner/)).toBeInTheDocument();
    expect(reads).toEqual(["/api/context", "/api/tower/memory"]);
    await user.selectOptions(screen.getByLabelText("Project owner"), "beta");
    await screen.findByText("/api/projects/beta/context");
    await user.click(screen.getByTestId("context-hub-create-btn"));
    await user.type(screen.getByPlaceholderText("Key"), "plan");
    await user.type(screen.getByPlaceholderText("Value"), "Saved plan");
    await user.click(screen.getByRole("button", { name: "Create" }));
    await waitFor(() =>
      expect(writes).toEqual([
        {
          path: "/api/projects/beta/context",
          body: {
            key: "plan",
            value: "Saved plan",
            entry_type: "text",
            restricted: false,
          },
        },
      ]),
    );
    await user.selectOptions(screen.getByLabelText("Context scope"), "global");
    await screen.findByText("/api/context");
    expect(
      screen.queryByText("/api/projects/beta/context"),
    ).not.toBeInTheDocument();
  });

  it("uses Tower session id, Leader session_id (not record id), and an explicitly selected project Ace", async () => {
    mount();
    const user = userEvent.setup();
    await user.selectOptions(screen.getByLabelText("Context scope"), "tower");
    await screen.findByText("/api/sessions/tower-session/context?scope=tower");
    await user.selectOptions(screen.getByLabelText("Context scope"), "leader");
    expect(screen.getByTestId("context-hub-create-btn")).toBeDisabled();
    await user.selectOptions(screen.getByLabelText("Project owner"), "alpha");
    await screen.findByText("/api/sessions/leader-alpha/context?scope=leader");
    await user.selectOptions(screen.getByLabelText("Context scope"), "ace");
    expect(screen.getByTestId("context-hub-create-btn")).toBeDisabled();
    await user.selectOptions(screen.getByLabelText("Ace owner"), "ace-alpha");
    await screen.findByText("/api/sessions/ace-alpha/context?scope=ace");
    await user.selectOptions(screen.getByLabelText("Project owner"), "beta");
    expect(screen.getByTestId("context-hub-create-btn")).toBeDisabled();
    expect(
      screen.queryByText("/api/sessions/ace-alpha/context?scope=ace"),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("option", { name: /Ace Alpha/ }),
    ).not.toBeInTheDocument();
  });

  it("does not expose a late response from the previous project owner", async () => {
    lateAlpha = () => undefined;
    mount();
    const user = userEvent.setup();
    await user.selectOptions(screen.getByLabelText("Context scope"), "project");
    await user.selectOptions(screen.getByLabelText("Project owner"), "alpha");
    await waitFor(() => expect(reads).toContain("/api/projects/alpha/context"));
    await user.selectOptions(screen.getByLabelText("Project owner"), "beta");
    await screen.findByText("/api/projects/beta/context");
    lateAlpha!(
      new Response(JSON.stringify([entry("Wrong owner")]), { status: 200 }),
    );
    await waitFor(() =>
      expect(screen.queryByText("Wrong owner")).not.toBeInTheDocument(),
    );
    expect(screen.getByText("/api/projects/beta/context")).toBeInTheDocument();
  });
});
