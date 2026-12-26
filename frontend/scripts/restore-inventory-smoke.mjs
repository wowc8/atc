// Actual React app, mocked REST/WebSocket. Offline inspector is tested separately.
import { chromium, expect } from "@playwright/test";
import fs from "node:fs";
const out =
  process.env.ATC_EVIDENCE_DIR ?? "/tmp/atc-restore-bridge-evidence/browser";
fs.mkdirSync(out, { recursive: true });
const report = {
  scope:
    "React Settings with mocked API; not native or live restore acceptance",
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
const inventory = {
  version: 1,
  state: "inventory_review",
  archive_sha256: "a".repeat(64),
  database_sha256: "b".repeat(64),
  projects: [
    {
      project_id: "example-project",
      original_repo_path: "/old/computer/repository",
    },
  ],
  context_count: 3,
  activation_allowed: false,
  staging_allowed: false,
};
await page.routeWebSocket("**/ws", () => {});
await page.route("**/api/**", async (route) => {
  const req = route.request();
  const p = new URL(req.url()).pathname.replace("/api", "");
  report.requests.push({ method: req.method(), path: p, body: req.postData() });
  if (p === "/backup/inspect") return route.fulfill({ json: inventory });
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
  await expect(panel.getByLabel("Local backup path")).not.toBeVisible();
  check("Exact concise copy and collapsed review");
  await panel.screenshot({ path: out + "/collapsed.png" });
  report.screenshots.push(out + "/collapsed.png");
  await panel.getByText("Review a backup", { exact: true }).click();
  await panel
    .getByLabel("Local backup path")
    .fill("/example/backups/example.atcb");
  await panel
    .getByRole("button", { name: "Review backup", exact: true })
    .click();
  await expect(panel.getByRole("status")).toHaveText(
    "1 project · 3 context entries",
  );
  await expect(
    panel.getByText("/old/computer/repository", { exact: true }),
  ).toBeVisible();
  await expect(panel.getByText(/No data has been restored/)).toBeVisible();
  await expect(panel.getByTestId("backup-restore-btn")).toBeDisabled();
  check("Read-only inventory result; restore remains disabled");
  await panel.screenshot({ path: out + "/inventory.png" });
  report.screenshots.push(out + "/inventory.png");
  await panel.getByLabel("Local backup path").fill("/another.atcb");
  await expect(panel.getByRole("status")).toHaveCount(0);
  check("Editing selection invalidates result");
  const posts = report.requests
    .slice(boundary)
    .filter((r) => r.method !== "GET");
  expect(posts).toHaveLength(1);
  expect(posts[0].path).toBe("/backup/inspect");
  check("Only inspection request from Settings; no restore/stage/activate");
  expect(report.errors).toEqual([]);
  expect(report.failures).toEqual([]);
  expect(report.httpErrors).toEqual([]);
  expect(report.console.filter((m) => m.type === "error")).toEqual([]);
  check("No observed page/console/network errors");
} catch (e) {
  report.failure = String(e);
  throw e;
} finally {
  fs.writeFileSync(out + "/report.json", JSON.stringify(report, null, 2));
  await browser.close();
}
