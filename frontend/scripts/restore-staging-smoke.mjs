// Actual Settings + real preparation router. Remaining REST/WebSocket are fixtures.
import { chromium, expect } from "@playwright/test";
import fs from "node:fs";
const out = process.env.ATC_EVIDENCE_DIR;
if (!out)
  throw new Error("Set ATC_EVIDENCE_DIR to the fixture evidence directory");
const fixture = JSON.parse(fs.readFileSync(out + "/fixture.json", "utf8"));
const backend = process.env.ATC_FIXTURE_URL ?? "http://127.0.0.1:8497";
const report = {
  scope:
    "Actual React Settings + real recovery router, disposable HOME/archive. Other REST and WebSocket mocked. Not native/activation acceptance.",
  checks: [],
  requests: [],
  errors: [],
  console: [],
  failures: [],
  httpErrors: [],
  screenshots: [],
};
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1280, height: 1000 } });
page.on("pageerror", (e) => report.errors.push(String(e)));
page.on("console", (m) =>
  report.console.push({ type: m.type(), text: m.text() }),
);
page.on("requestfailed", (r) =>
  report.failures.push({ url: r.url(), error: r.failure()?.errorText }),
);
page.on("response", (r) => {
  if (r.status() >= 400)
    report.httpErrors.push({ url: r.url(), status: r.status() });
});
await page.routeWebSocket("**/ws", () => {});
await page.route("**/api/**", async (route) => {
  const req = route.request();
  const p = new URL(req.url()).pathname.replace("/api", "");
  report.requests.push({ method: req.method(), path: p, body: req.postData() });
  if (p === "/backup/inspect" || p.startsWith("/backup/recovery/")) {
    const response = await route.fetch({ url: backend + "/api" + p });
    if (p === "/backup/recovery/stage") report.stage = await response.json();
    return route.fulfill({ response });
  }
  let data = [];
  if (p === "/health") data = { status: "ok" };
  if (p === "/tower/status")
    data = {
      state: "idle",
      current_session_id: null,
      current_project_id: null,
      current_goal: null,
      leader_session_id: null,
    };
  if (p === "/usage/summary")
    data = {
      today_tokens: 0,
      month_tokens: 0,
      total_tokens: 0,
      total_sessions: 0,
      active_sessions: 0,
    };
  if (p === "/backup/status")
    data = {
      auto_backup_enabled: false,
      auto_backup_interval_hours: 24,
      local_backup_dir: "/example/backups",
      keep_last_n: 7,
      dropbox_enabled: false,
      dropbox_connected: false,
      gdrive_enabled: false,
      gdrive_connected: false,
      last_backup_at: null,
      last_backup_size_bytes: null,
    };
  if (p === "/settings/updates") data = { available: false };
  return route.fulfill({ json: data });
});
const check = (name) => report.checks.push(name);
const shot = async (locator, name) => {
  const path = out + "/" + name + ".png";
  await locator.screenshot({ path });
  report.screenshots.push(path);
};
try {
  await page.goto(
    process.env.ATC_SMOKE_URL ?? "http://127.0.0.1:5197/dashboard",
  );
  await expect(
    page.getByRole("button", { name: "+ New Project", exact: true }),
  ).toBeVisible();
  check("Dashboard baseline");
  const boundary = report.requests.length;
  await page.getByTestId("settings-button").click();
  const panel = page.getByTestId("backup-section");
  await expect(panel.getByTestId("backup-description")).toHaveText(
    "Backs up your data and context.",
  );
  await expect(panel.getByTestId("backup-restore-description")).toHaveText(
    "Restores your data and context from a backup.",
  );
  await expect(panel.getByTestId("backup-restore-btn")).toBeDisabled();
  await shot(panel, "collapsed");
  check("Concise copy; active restore disabled");
  await panel
    .getByRole("button", { name: "Prepare review-only restore" })
    .click();
  const wizard = page.getByTestId("restore-wizard");
  await wizard.getByLabel("Backup file path").fill(fixture.archive);
  await wizard
    .getByRole("button", { name: "Inspect backup", exact: true })
    .click();
  await expect(wizard.getByLabel("Decision for p")).toBeVisible();
  await expect(
    wizard.getByRole("button", { name: "Review restore plan" }),
  ).toBeDisabled();
  await wizard.getByLabel("Decision for p").selectOption("map");
  await wizard
    .getByLabel("Local roots", { exact: true })
    .fill(fixture.home + "/repositories");
  await wizard
    .getByLabel("Destination for p")
    .fill(fixture.home + "/repositories/project-p");
  await expect(
    wizard.getByRole("button", { name: "Review restore plan" }),
  ).toBeDisabled();
  await wizard.getByLabel("Decision for q").selectOption("detach");
  await shot(wizard, "mapping");
  check(
    "Every project requires explicit decision including null repo; root and mapped destination entered",
  );
  await wizard.getByRole("button", { name: "Review restore plan" }).click();
  const create = wizard.getByRole("button", { name: "Create review home" });
  await expect(create).toBeVisible();
  await expect(create).toBeDisabled();
  await expect(wizard.getByText(/New review home:/)).toContainText(
    fixture.home + "/.atc-restore-homes/review-",
  );
  await expect(
    wizard.getByLabel("Local roots", { exact: true }),
  ).toBeDisabled();
  await wizard.getByText("Context path review", { exact: true }).click();
  await expect(wizard.getByText(/c: mapped/)).toBeVisible();
  await shot(wizard, "approval");
  check(
    "Real artifact-bound plan; explicit destination/roots and context review; frozen inputs; confirmation required",
  );
  await wizard.getByRole("checkbox").check();
  await create.click();
  await expect(wizard.getByText(/Review home created:/)).toBeVisible();
  await expect(wizard.getByText(/Activation is not available/)).toBeVisible();
  expect(report.stage.state).toBe("paused_review");
  expect(
    report.stage.home.startsWith(fixture.home + "/.atc-restore-homes/review-"),
  ).toBe(true);
  expect(report.stage.activation_allowed).toBe(false);
  expect(report.stage.identity.mode).toBe("review");
  expect(report.stage.project_count).toBe(2);
  await expect(create).toBeDisabled();
  await expect(panel.getByTestId("backup-restore-btn")).toBeDisabled();
  const result = wizard.getByTestId("restore-preparation-result");
  await result.scrollIntoViewIfNeeded();
  const geometry = await wizard.evaluate((element) => ({
    width: element.clientWidth,
    scrollWidth: element.scrollWidth,
    fields: [...element.querySelectorAll("fieldset")].map((field) => ({
      width: field.clientWidth,
      scrollWidth: field.scrollWidth,
    })),
  }));
  expect(geometry.scrollWidth).toBeLessThanOrEqual(geometry.width + 1);
  for (const field of geometry.fields)
    expect(field.scrollWidth).toBeLessThanOrEqual(field.width + 1);
  report.geometry = geometry;
  await shot(result, "staged-result");
  await page.screenshot({ path: out + "/staged-visible.png" });
  report.screenshots.push(out + "/staged-visible.png");
  check(
    "Completion readable in Settings; long paths and fieldsets do not overflow",
  );
  check(
    "Real new-home publication verified, current home not replaced, activation stays unavailable",
  );
  const posts = report.requests
    .slice(boundary)
    .filter((r) => r.method !== "GET");
  expect(posts.map((r) => r.path)).toEqual([
    "/backup/inspect",
    "/backup/recovery/plan",
    "/backup/recovery/stage",
  ]);
  check(
    "Exactly inspect/plan/stage from Settings; no lifecycle/activate/restore writes",
  );
  await wizard.getByRole("button", { name: "Close preparation" }).click();
  await panel
    .getByRole("button", { name: "Prepare review-only restore" })
    .click();
  await expect(
    page
      .getByTestId("restore-wizard")
      .getByRole("button", { name: "Create review home" }),
  ).toHaveCount(0);
  check("Reopen clears approval and completion");
  expect(report.errors).toEqual([]);
  expect(report.failures).toEqual([]);
  expect(report.httpErrors).toEqual([]);
  expect(report.console.filter((m) => m.type === "error")).toEqual([]);
  check("No observed page, console or network errors");
} catch (e) {
  report.failure = String(e);
  throw e;
} finally {
  fs.writeFileSync(out + "/report.json", JSON.stringify(report, null, 2));
  await browser.close();
}
