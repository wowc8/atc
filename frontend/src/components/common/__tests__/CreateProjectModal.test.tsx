import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import CreateProjectModal from "../CreateProjectModal";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("Codex-only project creation", () => {
  it("does not load legacy provider choices and always submits Codex", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(
        new Response(
          JSON.stringify({ id: "new-project", agent_provider: "codex" }),
          { status: 201 },
        ),
      );
    vi.stubGlobal("localStorage", { getItem: () => "hidden-org" });
    const user = userEvent.setup();
    const onCreated = vi.fn();
    render(<CreateProjectModal open onClose={vi.fn()} onCreated={onCreated} />);
    expect(screen.queryByLabelText("Agent Provider")).not.toBeInTheDocument();
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
    await user.type(screen.getByLabelText("Name *"), "Release project");
    await user.click(screen.getByRole("button", { name: "Create Project" }));
    await waitFor(() => expect(onCreated).toHaveBeenCalled());
    expect(screen.queryByLabelText("GitHub Repo")).not.toBeInTheDocument();
    expect(
      JSON.parse(String(fetchMock.mock.calls[0]?.[1]?.body)),
    ).not.toHaveProperty("github_repo");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/projects",
      expect.objectContaining({
        method: "POST",
        body: expect.stringContaining('"agent_provider":"codex"'),
      }),
    );
  });
});
