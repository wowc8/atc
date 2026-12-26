import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { UpdatePanel } from "../UpdatePanel";

it("offers an honest availability check but no installation or restart", async () => {
  render(<UpdatePanel />);
  expect(screen.getByRole("status")).toHaveTextContent(
    "Signed update delivery is not configured",
  );
  expect(
    screen.getByRole("button", { name: "Download and install" }),
  ).toBeDisabled();
  await userEvent.click(
    screen.getByRole("button", { name: "Check update availability" }),
  );
  expect(screen.getByRole("status")).toHaveTextContent("desktop app");
  expect(
    screen.getByText("No updates will be installed and ATC will not restart."),
  ).toBeInTheDocument();
});
