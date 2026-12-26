import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { UpdaterProvider } from "../../../hooks/useUpdater";
import { UpdatePanel } from "../UpdatePanel";
import InstallUpdateButton from "../../common/InstallUpdateButton";

it("explains disabled installation concisely and handles browser checking", async () => {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <UpdaterProvider>
        <UpdatePanel />
      </UpdaterProvider>
    </QueryClientProvider>,
  );
  expect(
    screen.getByRole("button", { name: "Download and install" }),
  ).toBeDisabled();
  expect(
    screen.getByText(/no updater signing key or signed release feed/),
  ).toBeInTheDocument();
  await userEvent.click(
    screen.getByRole("button", { name: "Check for updates" }),
  );
  expect(screen.getByRole("status")).toHaveTextContent("desktop app");
  expect(
    screen.getByText("ATC will not install updates or restart automatically."),
  ).toBeInTheDocument();
});
it("requires explicit install/restart confirmation and supports cancelling", async () => {
  const install = vi.fn();
  render(<InstallUpdateButton canInstall blocker="" onInstall={install} />);
  await userEvent.click(
    screen.getByRole("button", { name: "Download and install" }),
  );
  expect(install).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(install).not.toHaveBeenCalled();
  await userEvent.click(
    screen.getByRole("button", { name: "Download and install" }),
  );
  await userEvent.click(
    screen.getByRole("button", { name: "Install and restart" }),
  );
  expect(install).toHaveBeenCalledTimes(1);
});
