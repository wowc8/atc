// Mock-only UI acceptance: all REST and WebSocket traffic is intercepted.
// No production backend, filesystem discovery, provider or tmux acceptance.
import { chromium, expect } from "@playwright/test";
import fs from "node:fs";
const base = process.env.ATC_SMOKE_URL ?? "http://127.0.0.1:5198";
const out = new URL("./test-results/settings-context/", import.meta.url)
  .pathname;
fs.mkdirSync(out, { recursive: true });
const report = {
  scope:
    "Actual React app + xterm; mocked REST/WebSocket only. No production mutation.",
  checks: [],
  reads: [],
  writes: [],
  errors: [],
  console: [],
  httpErrors: [],
  failures: [],
  screenshots: [],
};
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 1100 } });
page.on("pageerror", (e) => report.errors.push(String(e)));
page.on("console", (m) =>
  report.console.push({ type: m.type(), text: m.text() }),
);
page.on("response", (r) => {
  if (r.status() >= 400)
    report.httpErrors.push({ url: r.url(), status: r.status() });
});
page.on("requestfailed", (r) =>
  report.failures.push({ url: r.url(), error: r.failure()?.errorText }),
);
const check = (name, ok) => {
  report.checks.push({ name, ok });
  if (!ok) throw Error(name);
};
const shot = async (name) => {
  const path = out + name + ".png";
  await page.screenshot({ path, fullPage: true });
  report.screenshots.push(path);
};
const projects = ["alpha", "beta"].map((id) => ({
  id,
  name: `Mock ${id}`,
  description: "Mock-only acceptance fixture",
  github_repo: "saved-org/saved-repo",
  repo_path: "/mock/repo",
  agent_provider: "codex",
  status: "active",
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
}));
const leader = (id) => ({
  id: `leader-record-${id}`,
  project_id: id,
  session_id: `leader-session-${id}`,
  status: "managing",
  context: null,
});
const ace = (id) => ({
  id: `ace-${id}`,
  name: `Ace ${id}`,
  project_id: id,
  session_type: "ace",
  status: "working",
  tmux_pane: "%mock",
});
const tower = {
  state: "managing",
  current_session_id: "tower-session",
  current_project_id: "alpha",
  current_goal: "Mock acceptance",
  leader_session_id: null,
};
const entries = new Map();
let serial = 0;
function saved(path) {
  if (!entries.has(path))
    entries.set(path, [
      {
        id: `entry-${++serial}`,
        key:
          path === "/context" ? "Global instructions" : `Saved owner ${path}`,
        value: `Saved mock context for ${path}`,
        entry_type: "text",
        restricted: false,
        scope: path === "/context" ? "global" : "project",
      },
    ]);
  return entries.get(path);
}
await page.addInitScript(() =>
  localStorage.setItem("atc:github_default_org", "hidden-legacy-org"),
);
await page.routeWebSocket("**/ws", (ws) => {
  ws.onMessage((raw) => {
    const m = JSON.parse(String(raw));
    if (m.channel === "subscribe") {
      if (m.data.includes("state"))
        ws.send(
          JSON.stringify({
            channel: "state",
            data: {
              type: "state",
              projects,
              sessions: [ace("alpha"), ace("beta")],
              leaders: { alpha: leader("alpha"), beta: leader("beta") },
              github: { alpha: { ci_pass_rate: 0, open_prs: 3 } },
            },
          }),
        );
      for (const channel of m.data.filter((c) => c.startsWith("terminal:")))
        ws.send(
          JSON.stringify({
            channel,
            data: `MOCK TERMINAL ${channel}\r\nReady — no live agent\r\n`,
          }),
        );
    }
  });
});
await page.route("**/api/**", async (route) => {
  const req = route.request();
  const url = new URL(req.url());
  const p = url.pathname.replace("/api", "");
  const full = p + url.search;
  if (req.method() !== "GET") {
    const body = req.postDataJSON();
    report.writes.push({ method: req.method(), path: full, body });
    if (p === "/projects")
      return route.fulfill({
        json: { ...projects[0], ...body, id: "created-mock" },
        status: 201,
      });
    if (/context$/.test(p)) {
      const e = { ...body, id: `entry-${++serial}` };
      saved(p).push(e);
      return route.fulfill({ json: e, status: 201 });
    }
    if (p.startsWith("/context/")) {
      const id = p.split("/").at(-1);
      for (const [key, list] of entries)
        entries.set(
          key,
          req.method() === "DELETE"
            ? list.filter((e) => e.id !== id)
            : list.map((e) => (e.id === id ? { ...e, ...body } : e)),
        );
      return route.fulfill({ json: {} });
    }
    return route.fulfill({
      json: {
        session_id: p.includes("leader")
          ? "leader-session-alpha"
          : "tower-session",
        delivery_state: "submitted",
      },
    });
  }
  report.reads.push(full);
  let data = [];
  if (p === "/health") data = { status: "ok" };
  else if (p === "/projects") data = projects;
  else if (p.endsWith("/aces")) data = [ace(p.split("/")[2])];
  else if (p.endsWith("/manager")) data = leader(p.split("/")[2]);
  else if (p === "/tower/status") data = tower;
  else if (p === "/tower/memory")
    data = [
      {
        id: "saved-memory",
        key: "Saved Tower decision",
        value: "Actual saved mock memory content",
        project_id: null,
      },
    ];
  else if (p.endsWith("/context-files")) {
    const owner = p.split("/")[2];
    data = {
      status: "available",
      source: p.startsWith("/projects/") ? "repository" : "deployment",
      message: "Read-only saved mock files",
      files: [
        {
          name: "AGENTS.md",
          status: "available",
          content: `# Saved ${owner} instructions\nMock file content — not a live prompt.`,
        },
        { name: "CLAUDE.md", status: "missing", content: null },
      ],
    };
  } else if (/context$/.test(p)) data = saved(p);
  else if (p === "/backup/status")
    data = {
      auto_backup_enabled: true,
      auto_backup_interval_hours: 24,
      local_backup_dir: "/mock/backups",
      keep_last_n: 10,
      dropbox_enabled: false,
      dropbox_connected: false,
      gdrive_enabled: false,
      gdrive_connected: false,
      last_backup_at: null,
      last_backup_size_bytes: null,
    };
  else if (p === "/usage/summary")
    data = {
      today_tokens: 1200,
      month_tokens: 7000,
      total_tokens: 7000,
      total_sessions: 5,
      active_sessions: 5,
    };
  else if (p.includes("sync") && p.endsWith("status"))
    data = { enabled: false, running: false };
  return route.fulfill({ json: data });
});
try {
  await page.goto(base + "/dashboard");
  await page.getByTestId("settings-button").click();
  await expect(page.getByTestId("settings-pane")).toBeVisible();
  await expect(page.getByTestId("backup-section")).toBeVisible();
  for (const name of [
    "Codex Runtime",
    "GitHub Defaults",
    "Resource Limits",
    "Provider Helper Subagents",
  ])
    await expect(page.getByText(name, { exact: true })).toHaveCount(0);
  check(
    "Settings has no hidden runtime/resource/GitHub reads or writes",
    ![...report.reads, ...report.writes.map((w) => w.path)].some((p) =>
      /agent-provider|resource-limits|github/.test(p),
    ),
  );
  await shot("settings-simplified");

  await page.goto(base + "/dashboard");
  await page
    .getByRole("button", { name: "+ New Project", exact: true })
    .click();
  await expect(page.getByLabel("GitHub Repo", { exact: true })).toHaveCount(0);
  await page
    .getByLabel("Name *", { exact: true })
    .fill("Mock creation without integration");
  await page
    .getByLabel("Repository Path", { exact: true })
    .fill("/mock/local-repo");
  await shot("create-project-no-github");
  await page
    .getByRole("button", { name: "Create Project", exact: true })
    .click();
  await expect(page.getByTestId("create-project-modal")).toHaveCount(0);
  const creation = report.writes.find((w) => w.path === "/projects");
  check(
    "Hidden legacy org is not submitted; Codex and local repo remain",
    !!creation &&
      !("github_repo" in creation.body) &&
      creation.body.agent_provider === "codex" &&
      creation.body.repo_path === "/mock/local-repo",
  );
  for (const view of ["Grid", "Row", "Board"]) {
    await page.getByTitle(`${view} view`, { exact: true }).click();
    await expect(page.locator(".ci-badge")).toHaveCount(0);
    await shot(`dashboard-${view.toLowerCase()}-no-ci`);
  }
  check("All dashboard views omit GitHub badges", true);

  await page.goto(base + "/projects/alpha");
  await expect(
    page.getByTestId("leader-console").locator(".xterm"),
  ).toHaveCount(1);
  await expect(
    page.getByRole("button", { name: "GitHub", exact: true }),
  ).toHaveCount(0);
  await expect(page.getByTestId("leader-health-guidance")).toHaveCount(0);
  await expect(
    page
      .getByTestId("leader-console")
      .getByRole("button", { name: "Stop", exact: true }),
  ).toBeVisible();
  await shot("leader-terminal-no-panels");
  check(
    "Leader keeps terminal and Stop without PR/health reads",
    !report.reads.some((p) => /github|leader\/health/.test(p)),
  );

  await page.goto(base + "/context");
  await expect(
    page.getByText("Global instructions", { exact: true }),
  ).toBeVisible();
  await page
    .getByText("Saved Tower decision — Global", { exact: true })
    .click();
  await expect(
    page.getByText("Actual saved mock memory content", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText(/Global context is saved in the app/),
  ).toBeVisible();
  await shot("context-global-and-saved-memory");
  await page
    .getByLabel("Context scope", { exact: true })
    .selectOption("project");
  await expect(page.getByTestId("context-hub-create-btn")).toBeDisabled();
  await expect(page.getByText(/Select a project owner/)).toBeVisible();
  await shot("context-project-requires-owner");
  await page.getByLabel("Project owner", { exact: true }).selectOption("alpha");
  await expect(
    page.getByText("Saved owner /projects/alpha/context", { exact: true }),
  ).toBeVisible();
  await page.getByText("AGENTS.md", { exact: true }).click();
  await expect(
    page.getByLabel("AGENTS.md content", { exact: true }),
  ).toContainText("Saved alpha instructions");
  await page.getByText("CLAUDE.md — unavailable", { exact: true }).click();
  await expect(
    page.getByText("Not found in this folder.", { exact: true }),
  ).toBeVisible();
  const fileWritesBefore = report.writes.length;
  await page
    .getByRole("button", { name: "Refresh files", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Refresh files", exact: true }),
  ).toBeEnabled();
  check(
    "File preview and refresh are read-only",
    report.writes.length === fileWritesBefore,
  );
  await shot("context-project-alpha-files-readonly");
  await page.getByTestId("context-hub-create-btn").click();
  await page
    .getByPlaceholder("Key", { exact: true })
    .fill("Browser saved note");
  await page
    .getByPlaceholder("Value", { exact: true })
    .fill("Mock-only new note");
  await page.getByRole("button", { name: "Create", exact: true }).click();
  await expect(
    page.getByText("Browser saved note", { exact: true }),
  ).toBeVisible();
  await shot("context-project-alpha-created");
  check(
    "Project context create uses explicitly selected owner",
    report.writes.some(
      (w) =>
        w.path === "/projects/alpha/context" &&
        w.body.key === "Browser saved note",
    ),
  );
  await page.getByLabel("Project owner", { exact: true }).selectOption("beta");
  await expect(
    page.getByText("Saved owner /projects/beta/context", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("Browser saved note", { exact: true }),
  ).toHaveCount(0);
  await page.getByText("AGENTS.md", { exact: true }).click();
  await expect(
    page.getByLabel("AGENTS.md content", { exact: true }),
  ).toContainText("Saved beta instructions");
  await expect(page.getByText(/Saved alpha instructions/)).toHaveCount(0);
  await shot("context-project-beta-isolated");
  check("Switching project never displays the previous owner's entries", true);
  await page
    .getByLabel("Context scope", { exact: true })
    .selectOption("leader");
  await expect(
    page.getByText("Saved owner /sessions/leader-session-beta/context", {
      exact: true,
    }),
  ).toBeVisible();
  await page.getByText("AGENTS.md", { exact: true }).click();
  await expect(
    page.getByLabel("AGENTS.md content", { exact: true }),
  ).toContainText("Saved leader-session-beta instructions");
  await shot("context-leader-session-owner");
  await page.getByLabel("Context scope", { exact: true }).selectOption("ace");
  await expect(page.getByTestId("context-hub-create-btn")).toBeDisabled();
  await page.getByLabel("Ace owner", { exact: true }).selectOption("ace-beta");
  await expect(
    page.getByText("Saved owner /sessions/ace-beta/context", { exact: true }),
  ).toBeVisible();
  await shot("context-ace-session-owner");
  await page.getByLabel("Context scope", { exact: true }).selectOption("tower");
  await expect(
    page.getByText("Saved owner /sessions/tower-session/context", {
      exact: true,
    }),
  ).toBeVisible();
  await shot("context-tower-session-owner");
  check(
    "Session context uses real session owners and scope filters",
    [
      "/sessions/leader-session-beta/context?scope=leader",
      "/sessions/ace-beta/context?scope=ace",
      "/sessions/tower-session/context?scope=tower",
    ].every((p) => report.reads.includes(p)),
  );
  await page
    .getByLabel("Context scope", { exact: true })
    .selectOption("global");
  await expect(
    page.getByText("Global instructions", { exact: true }),
  ).toBeVisible();
  check("Global entries remain independent of project/session selection", true);
  check(
    "No runtime/resource config mutations",
    !report.writes.some((w) => /settings|resource-limits|github/.test(w.path)),
  );
  check(
    "No page or network failures",
    report.errors.length === 0 &&
      report.failures.length === 0 &&
      report.httpErrors.length === 0 &&
      !report.console.some((m) => m.type === "error"),
  );
} catch (err) {
  report.error = String(err);
  await shot("failure");
  process.exitCode = 1;
} finally {
  fs.writeFileSync(out + "report.json", JSON.stringify(report, null, 2));
  console.log(
    JSON.stringify(
      {
        report: out + "report.json",
        checks: report.checks,
        error: report.error,
      },
      null,
      2,
    ),
  );
  await browser.close();
}
