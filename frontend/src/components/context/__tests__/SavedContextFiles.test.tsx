import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import SavedContextFiles from "../SavedContextFiles";

function mount(props: Parameters<typeof SavedContextFiles>[0]) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  const view = (p: typeof props) => (
    <QueryClientProvider client={client}>
      <SavedContextFiles {...p} />
    </QueryClientProvider>
  );
  const result = render(view(props));
  return { ...result, change: (p: typeof props) => result.rerender(view(p)) };
}
const snapshot = (content = "<script>not executed</script>") => ({
  status: "available",
  source: "repository",
  message: "Read-only",
  files: [
    { name: "AGENTS.md", status: "available", content },
    { name: "CLAUDE.md", status: "missing", content: null },
  ],
});
afterEach(() => vi.restoreAllMocks());

describe("saved instruction files", () => {
  it("makes no request for Global or missing owners", () => {
    const fetch = vi.spyOn(globalThis, "fetch");
    const { change } = mount({ scope: "global" });
    expect(
      screen.getByText(/Global context is saved in the app/),
    ).toBeInTheDocument();
    change({ scope: "project" });
    expect(screen.getByText(/Select a project to browse/)).toBeInTheDocument();
    change({ scope: "ace", projectId: "alpha" });
    expect(
      screen.getByText(/Select an available session owner/),
    ).toBeInTheDocument();
    expect(fetch).not.toHaveBeenCalled();
  });

  it("shows literal read-only text, missing files and refreshes only the saved owner", async () => {
    const fetch = vi
      .spyOn(globalThis, "fetch")
      .mockImplementation(async () => new Response(JSON.stringify(snapshot())));
    mount({ scope: "project", projectId: "alpha" });
    const user = userEvent.setup();
    await user.click(await screen.findByText("AGENTS.md"));
    expect(screen.getByLabelText("AGENTS.md content")).toHaveTextContent(
      "<script>not executed</script>",
    );
    expect(document.querySelector("script")).toBeNull();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    await user.click(screen.getByText("CLAUDE.md — unavailable"));
    expect(screen.getByText("Not found in this folder.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Refresh files" }));
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
    expect(
      fetch.mock.calls.every(
        ([path, options]) =>
          path === "/api/projects/alpha/context-files" && !options?.method,
      ),
    ).toBe(true);
  });

  it("isolates late file responses when owner changes", async () => {
    let resolve!: (r: Response) => void;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (path) =>
      String(path).includes("alpha")
        ? new Promise<Response>((r) => {
            resolve = r;
          })
        : new Response(JSON.stringify(snapshot("Beta instructions"))),
    );
    const { change } = mount({ scope: "project", projectId: "alpha" });
    expect(screen.getByRole("status")).toHaveTextContent("Loading saved files");
    change({ scope: "project", projectId: "beta" });
    await screen.findByText("Beta instructions");
    resolve(new Response(JSON.stringify(snapshot("Wrong owner"))));
    await waitFor(() =>
      expect(screen.queryByText("Wrong owner")).not.toBeInTheDocument(),
    );
    expect(screen.getByText("Beta instructions")).toBeInTheDocument();
  });

  it("shows unavailable deployment and server errors distinctly", async () => {
    const fetch = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            status: "unavailable",
            source: "deployment",
            message: "Saved local instructions cannot be verified.",
            files: [],
          }),
        ),
      )
      .mockResolvedValue(
        new Response(JSON.stringify({ detail: "Unavailable" }), {
          status: 503,
        }),
      );
    const { change } = mount({ scope: "leader", sessionId: "leader-session" });
    await screen.findByText("Saved local instructions cannot be verified.");
    expect(fetch.mock.calls[0]?.[0]).toBe(
      "/api/sessions/leader-session/context-files",
    );
    change({ scope: "tower", sessionId: "tower-session" });
    await screen.findByRole("alert");
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Could not load saved files",
    );
  });

  it("explains empty, oversized, unsupported and unreadable files", async () => {
    const fetch = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          ...snapshot(""),
          files: [
            { name: "AGENTS.md", status: "available", content: "" },
            { name: "CLAUDE.md", status: "too_large", content: null },
          ],
        }),
      ),
    );
    const { change } = mount({ scope: "project", projectId: "alpha" });
    await screen.findByText("This file is empty.");
    expect(screen.getByText(/64 KB limit/)).toBeInTheDocument();
    fetch.mockResolvedValue(
      new Response(
        JSON.stringify({
          ...snapshot(),
          files: [
            { name: "AGENTS.md", status: "unsupported", content: null },
            { name: "CLAUDE.md", status: "unavailable", content: null },
          ],
        }),
      ),
    );
    change({ scope: "ace", sessionId: "ace-alpha" });
    await screen.findByText(/Only regular UTF-8/);
    expect(
      screen.getByText(/Cannot read this file safely/),
    ).toBeInTheDocument();
  });
});
