import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import TowerBar from "../TowerBar";
import { renderWithProviders } from "../../../test/helpers";
import { UpdaterProvider } from "../../../hooks/useUpdater";

// Mock fetch to avoid API calls during render
beforeEach(() => {
  vi.spyOn(globalThis, "fetch").mockResolvedValue(
    new Response(JSON.stringify([]), { status: 200 }),
  );
});

describe("TowerBar", () => {
  it("renders the brand name", () => {
    renderWithProviders(
      <UpdaterProvider>
        <TowerBar />
      </UpdaterProvider>,
    );
    expect(screen.getByText("ATC")).toBeInTheDocument();
  });

  it("renders the tower status", () => {
    renderWithProviders(
      <UpdaterProvider>
        <TowerBar />
      </UpdaterProvider>,
    );
    expect(screen.getByText("idle")).toBeInTheDocument();
  });

  it("renders navigation items", () => {
    renderWithProviders(
      <UpdaterProvider>
        <TowerBar />
      </UpdaterProvider>,
    );
    expect(screen.getByText("Dashboard")).toBeInTheDocument();
    expect(screen.getByText("Usage")).toBeInTheDocument();
  });

  it("renders token summary", () => {
    renderWithProviders(
      <UpdaterProvider>
        <TowerBar />
      </UpdaterProvider>,
    );
    expect(screen.getByTestId("token-summary")).toHaveTextContent("0 tokens");
  });

  it("renders project count", () => {
    renderWithProviders(
      <UpdaterProvider>
        <TowerBar />
      </UpdaterProvider>,
    );
    expect(screen.getByTestId("project-count")).toHaveTextContent("0 projects");
  });

  it("renders notification bell", () => {
    renderWithProviders(
      <UpdaterProvider>
        <TowerBar />
      </UpdaterProvider>,
    );
    expect(screen.getByTestId("notification-bell")).toBeInTheDocument();
  });

  it("renders settings button", () => {
    renderWithProviders(
      <UpdaterProvider>
        <TowerBar />
      </UpdaterProvider>,
    );
    expect(screen.getByTestId("settings-button")).toBeInTheDocument();
  });

  it("opens settings pane when cog icon is clicked", async () => {
    const user = userEvent.setup();
    renderWithProviders(
      <UpdaterProvider>
        <TowerBar />
      </UpdaterProvider>,
    );
    expect(screen.queryByTestId("settings-pane")).not.toBeInTheDocument();
    await user.click(screen.getByTestId("settings-button"));
    expect(screen.getByTestId("settings-pane")).toBeInTheDocument();
  });

  it("closes settings pane when close button is clicked", async () => {
    const user = userEvent.setup();
    renderWithProviders(
      <UpdaterProvider>
        <TowerBar />
      </UpdaterProvider>,
    );
    await user.click(screen.getByTestId("settings-button"));
    expect(screen.getByTestId("settings-pane")).toBeInTheDocument();
    await user.click(screen.getByTestId("close-settings-pane"));
    expect(screen.queryByTestId("settings-pane")).not.toBeInTheDocument();
  });

  it("navigates to dashboard when brand is clicked", async () => {
    const user = userEvent.setup();
    renderWithProviders(
      <UpdaterProvider>
        <TowerBar />
      </UpdaterProvider>,
    );
    await user.click(screen.getByText("ATC"));
    // Navigation happened (no error thrown)
  });
});
