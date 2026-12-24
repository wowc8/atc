// Deterministic mocked REST/PTY data. No production backend or agent is contacted.
import { chromium, expect } from "@playwright/test";
import fs from "node:fs";
const base = process.env.ATC_SMOKE_URL ?? "http://127.0.0.1:5198";
const out = new URL("./test-results/expanded-terminal/", import.meta.url)
  .pathname;
fs.mkdirSync(out, { recursive: true });
const report = {
  scope:
    "Actual app + pooled xterm, mocked REST/WebSocket; no live provider/tmux acceptance",
  checks: [],
  errors: [],
  failures: [],
  mutations: [],
  subscriptions: [],
  resizes: [],
  inputs: [],
};
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
page.on("pageerror", (e) => report.errors.push(String(e)));
page.on("requestfailed", (r) =>
  report.failures.push({ url: r.url(), error: r.failure()?.errorText }),
);
page.on("response", (r) => {
  if (r.status() >= 400)
    report.failures.push({ url: r.url(), status: r.status() });
});
const check = (name, ok) => {
  report.checks.push({ name, ok });
  if (!ok) throw Error(name);
};
const projects = [
  "alpha",
  "beta",
  ...Array.from({ length: 18 }, (_, i) => `overflow-${i}-long-project-name`),
].map((id) => ({
  id,
  name: `Mock ${id}`,
  description: "Deterministic workspace fixture — no live agents",
  agent_provider: "codex",
  status: "active",
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
}));
const ace = (id) => ({
  id: `ace-${id}`,
  project_id: id,
  session_type: "ace",
  name: `Ace ${id}`,
  status: "working",
  tmux_pane: "%mock",
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
});
const leader = (id) => ({
  id: `leader-${id}`,
  project_id: id,
  session_id: `leader-session-${id}`,
  status: "managing",
});
const tower = {
  state: "managing",
  current_session_id: "tower-session",
  current_project_id: "alpha",
  current_goal: "Mock workspace validation",
  leader_session_id: null,
};
let stateSocket;
let betaBrowsed = false;
report.reads = [];
const sockets = new Map();
await page.routeWebSocket("**/ws", (ws) => {
  ws.onMessage((raw) => {
    const m = JSON.parse(String(raw));
    if (m.type === "resize")
      report.resizes.push({ channel: m.channel, ...m.data });
    else if (m.channel === "subscribe") {
      if (m.data.includes("state")) stateSocket = ws;
      for (const channel of m.data.filter((c) => c.startsWith("terminal:"))) {
        report.subscriptions.push(channel);
        sockets.set(channel, ws);
        ws.send(
          JSON.stringify({
            channel,
            data: `${channel} MOCK-BEGIN\r\n${Array.from({ length: 850 }, (_, i) => `${channel} history ${i}`).join("\r\n")}\r\nMOCK-END\r\n`,
          }),
        );
      }
    } else if (m.channel.startsWith("terminal:")) {
      report.inputs.push(m);
      // Mock a PTY echo; the draft remains in this session, never submitted.
      ws.send(JSON.stringify({ channel: m.channel, data: m.data }));
    }
  });
});
await page.route("**/api/**", (route) => {
  const request = route.request();
  const p = new URL(request.url()).pathname.replace("/api", "");
  if (request.method() === "GET") report.reads.push(p);
  if (request.method() !== "GET") {
    report.mutations.push(p);
    const leaderStart = p.match(/^\/projects\/([^/]+)\/leader\/start$/);
    return route.fulfill({
      json: {
        session_id: leaderStart
          ? `leader-session-${leaderStart[1]}`
          : "tower-session",
      },
    });
  }
  let data = [];
  if (p === "/health") data = { status: "ok" };
  if (p === "/projects") data = projects;
  if (p.endsWith("/aces")) {
    const id = p.split("/")[2];
    data = id === "beta" && !betaBrowsed ? [] : [ace(id)];
    if (id === "alpha")
      data.push(
        ...Array.from({ length: 18 }, (_, i) => ({
          ...ace(id),
          id: `retained-${i}`,
          name: `Retained Ace ${i}`,
          status: "disconnected",
          tmux_pane: null,
        })),
      );
  }
  if (p.endsWith("/manager"))
    data =
      p === "/projects/beta/manager" && !betaBrowsed
        ? null
        : leader(p.split("/")[2]);
  if (p === "/tower/status") data = tower;
  if (p === "/settings/agent-provider") data = { default: "codex" };
  if (p === "/settings/providers")
    data = [{ name: "codex", display_name: "Codex", available: true }];
  if (p === "/usage/summary")
    data = {
      today_tokens: 1000,
      month_tokens: 5000,
      total_tokens: 5000,
      total_sessions: 4,
      active_sessions: 4,
    };
  if (p === "/usage/codex-sync/status")
    data = { enabled: false, running: false };
  return route.fulfill({ json: data });
});
const region = () =>
  page.getByRole("region", { name: "Expanded terminal workspace" });
const screenshot = (name) => page.screenshot({ path: out + name + ".png" });
try {
  await page.goto(base + "/projects/alpha");
  await page
    .getByRole("button", { name: "Expand Leader", exact: true })
    .waitFor();
  const home = page.getByTestId("leader-console").locator(".xterm");
  await expect(home).toHaveCount(1);
  await page.waitForTimeout(200);
  for (const [role, selector, channel] of [
    ["Tower", ".tower-panel__terminal", "terminal:tower-session"],
    ["Leader", ".leader-console__terminal", "terminal:leader-session-alpha"],
    ["Ace", ".ace-terminal", "terminal:ace-alpha"],
  ]) {
    const pane = page.locator(selector).first();
    await expect(pane.locator(".xterm")).toBeVisible();
    const before = report.inputs.length;
    await pane.locator("textarea").fill("BLOCKED-REGULAR");
    check(`${role} regular view blocks input before click`, report.inputs.length === before);
    await pane.locator(".terminal-workspace__xterm").click({ position: { x: 80, y: 70 } });
    await pane.locator("textarea").fill(`REGULAR-${role}`);
    await expect.poll(() => report.inputs.length).toBe(before + 1);
    check(`${role} regular click routes only to selected channel`, report.inputs.at(-1).channel === channel);
    // Exercise the window-blur handler without claiming native desktop focus coverage.
    await page.evaluate(() => window.dispatchEvent(new Event("blur")));
    await pane.locator("textarea").fill("BLOCKED-WINDOW-BLUR");
    await page.waitForTimeout(60);
    check(`${role} regular window blur revokes input`, report.inputs.length === before + 1 &&
      await pane.locator(".terminal-workspace__xterm").getAttribute("data-terminal-active") === "false");
    await pane.locator(".terminal-workspace__xterm").click({ position: { x: 80, y: 70 } });
    await page.mouse.click(5, 5);
    await pane.locator("textarea").fill("BLOCKED-OUTSIDE");
    check(`${role} regular outside click revokes input`, report.inputs.length === before + 1);
  }
  report.regularInputs = [...report.inputs];
  report.inputs.length = 0;
  await home.evaluate((e) => {
    window.originalLeader = e;
  });
  const initialMutations = report.mutations.length; // Existing route auto-start is outside workspace browsing scope.
  report.initialRouteMutations = [...report.mutations];
  const homeBounds = await home.boundingBox();
  const projectScroll = page.locator(".project-view__left");
  await projectScroll.evaluate((e) => {
    e.scrollTop = 70;
  });
  await page
    .getByRole("button", { name: "Expand Leader", exact: true })
    .scrollIntoViewIfNeeded();
  const routeScrollBefore = await projectScroll.evaluate((e) => e.scrollTop);
  const leaderViewport = home.locator(".xterm-viewport");
  await leaderViewport.evaluate((e) => { e.scrollTop = 1000; });
  await page.waitForTimeout(150);
  const manualAnchor = await leaderViewport.evaluate((e) => e.scrollTop);
  const anchorText = await home.locator(".xterm-rows > div").first().textContent();
  await page
    .getByRole("button", { name: "Expand Leader", exact: true })
    .click();
  await expect(region().getByRole("tabpanel")).toBeVisible();
  await page.waitForTimeout(150);
  report.manualAnchor = {
    before: manualAnchor,
    expanded: await region().locator(".xterm-viewport").evaluate(e => e.scrollTop),
    beforeText: anchorText,
    expandedText: await region().locator(".xterm-rows > div").first().textContent(),
  };
  check("manual history anchor survives expansion", Math.abs(report.manualAnchor.expanded - manualAnchor) < 20 && report.manualAnchor.expandedText === anchorText);
  await page.getByRole("button", { name: "Restore view" }).click();
  await page.waitForTimeout(150);
  report.manualAnchor.restored = await leaderViewport.evaluate(e => e.scrollTop);
  report.manualAnchor.restoredText = await home.locator(".xterm-rows > div").first().textContent();
  check("manual history anchor survives restore", Math.abs(report.manualAnchor.restored - manualAnchor) < 20 && report.manualAnchor.restoredText === anchorText);
  await page.getByRole("button", { name: "Expand Leader", exact: true }).click();
  await expect(region().getByRole("tabpanel")).toBeVisible();
  check(
    "Leader directly selected, original route unchanged",
    (await page
      .getByRole("tab", { name: "Leader · managing" })
      .getAttribute("aria-selected")) === "true" &&
      page.url().endsWith("/projects/alpha"),
  );
  check(
    "same Leader DOM, no remount",
    await region()
      .locator(".xterm")
      .evaluate((e) => e === window.originalLeader),
  );
  const box = await region().boundingBox();
  check(
    "workspace fills content, not OS fullscreen",
    box.width === 1440 && box.height > 850 && box.y > 0,
  );
  await screenshot("leader-expanded");
  for (const name of ["Tower and projects", "Project agents"]) {
    const tabs = page.getByRole("tablist", { name });
    check(
      `${name} overflows horizontally without widening workspace`,
      await tabs.evaluate(
        (e) =>
          getComputedStyle(e).overflowX === "auto" &&
          e.scrollWidth > e.clientWidth &&
          e.getBoundingClientRect().right <= innerWidth,
      ),
    );
    await tabs.evaluate((e) => {
      e.scrollLeft = e.scrollWidth;
    });
    check(
      `${name} overflow is scrollable`,
      await tabs.evaluate((e) => e.scrollLeft > 0),
    );
    await tabs.evaluate((e) => {
      e.scrollLeft = 0;
    });
  }
  await page.getByRole("tab", { name: "Ace alpha · working" }).click();
  const viewport = region().locator(".xterm-viewport");
  await expect(viewport).toBeVisible();
  await page.waitForTimeout(250);
  await region()
    .locator(".xterm")
    .evaluate((e) => {
      window.originalAce = e;
    });
  check(
    "history has scrollable range",
    await viewport.evaluate((e) => e.scrollHeight > e.clientHeight * 2),
  );
  await viewport.evaluate((e) => {
    e.scrollTop = 0;
  });
  await page.waitForTimeout(100);
  const before = await viewport.evaluate((e) => e.scrollTop);
  sockets.get("terminal:ace-alpha").send(
    JSON.stringify({
      channel: "terminal:ace-alpha",
      data: "STREAM-WHILE-SCROLLED\r\n",
    }),
  );
  await page.waitForTimeout(100);
  check(
    "streaming preserves scrolled-up viewport",
    (await viewport.evaluate((e) => e.scrollTop)) === before,
  );
  await screenshot("ace-history-top");
  await viewport.evaluate((e) => {
    e.scrollTop = e.scrollHeight;
  });
  await page.waitForTimeout(100);
  sockets.get("terminal:ace-alpha").send(
    JSON.stringify({
      channel: "terminal:ace-alpha",
      data: "FOLLOW-AT-BOTTOM\r\n",
    }),
  );
  await page.waitForTimeout(100);
  check(
    "bottom follow resumes",
    await viewport.evaluate(
      (e) => Math.abs(e.scrollHeight - e.clientHeight - e.scrollTop) < 20,
    ),
  );
  const inputBeforeActivation = report.inputs.length;
  await region().locator("textarea").fill("BLOCKED-BEFORE-CLICK");
  check("expanded programmatic input blocked before click", report.inputs.length === inputBeforeActivation);
  await region().locator(".terminal-workspace__xterm").click({ position: { x: 100, y: 80 } });
  await region().locator("textarea").fill("UNSENT-DRAFT");
  const readsBeforeBeta = report.reads.length;
  betaBrowsed = true;
  await page.getByRole("tab", { name: "Mock beta", exact: true }).click();
  await page.getByRole("tab", { name: "Ace beta · working" }).click();
  check(
    "non-current project agents fetched on selection, not preloaded fixture state",
    report.reads.slice(readsBeforeBeta).includes("/projects/beta/aces") &&
      report.reads.slice(readsBeforeBeta).includes("/projects/beta/manager"),
  );
  await screenshot("beta-ace-expanded");
  await page.getByRole("tab", { name: "Mock alpha", exact: true }).click();
  check(
    "last agent remembered per project",
    (await page
      .getByRole("tab", { name: "Ace alpha · working" })
      .getAttribute("aria-selected")) === "true",
  );
  check(
    "Ace DOM retained across projects",
    await region()
      .locator(".xterm")
      .evaluate((e) => e === window.originalAce),
  );
  const inputBeforeRestoreClick = report.inputs.length;
  await page.keyboard.type("BLOCKED-AFTER-SWITCH");
  check("switching projects does not focus or authorize restored terminal", report.inputs.length === inputBeforeRestoreClick &&
    await region().locator(".terminal-workspace__xterm").getAttribute("data-terminal-active") === "false");
  check("parked terminal has no keyboard focus", await page.locator(".terminal-workspace__parking textarea:focus").count() === 0);
  check("parked terminals have no input authorization", await page.locator('.terminal-workspace__parking [data-terminal-active="true"]').count() === 0);
  await region().locator(".terminal-workspace__xterm").click({ position: { x: 100, y: 80 } });
  await region().locator("textarea").pressSequentially("-CONTINUED");
  await page.waitForTimeout(100);
  await screenshot("ace-draft-restored");
  check(
    "draft input routed without submit",
    report.inputs.some(
      (m) => m.channel === "terminal:ace-alpha" && m.data === "UNSENT-DRAFT",
    ) && !report.inputs.some((m) => m.data.includes("\r")),
  );
  check(
    "draft continuation returns to same session",
    report.inputs
      .filter((m) => m.channel === "terminal:ace-alpha")
      .map((m) => m.data)
      .join("") === "UNSENT-DRAFT-CONTINUED",
  );
  await page.getByRole("tab", { name: "Tower", exact: true }).click();
  await expect(region().locator(".xterm")).toHaveCount(1);
  check(
    "Tower hides agent row",
    (await page.getByRole("tablist", { name: "Project agents" }).count()) === 0,
  );
  await screenshot("tower-expanded");
  await page.getByRole("button", { name: "Restore view" }).click();
  check(
    "restored original route and Leader DOM",
    page.url().endsWith("/projects/alpha") &&
      (await home.evaluate((e) => e === window.originalLeader)),
  );
  await page.waitForTimeout(150);
  const restoredBounds = await home.boundingBox();
  check(
    "restore preserves route layout and scroll",
    Math.abs(restoredBounds.height - homeBounds.height) < 2 &&
      Math.abs(restoredBounds.width - homeBounds.width) < 2 &&
      (await projectScroll.evaluate((e) => e.scrollTop)) === routeScrollBefore,
  );
  check(
    "restore sends original terminal dimensions",
    report.resizes
      .filter((r) => r.channel === "terminal:leader-session-alpha")
      .at(-1).rows < 30,
  );
  await screenshot("restored-project");
  await page
    .getByRole("button", { name: "Expand Ace alpha", exact: true })
    .click();
  check(
    "Ace name directly opens correct agent",
    (await page
      .getByRole("tab", { name: "Ace alpha · working" })
      .getAttribute("aria-selected")) === "true",
  );
  await page.getByRole("button", { name: "Restore view" }).click();
  await page.getByRole("button", { name: "Expand Tower", exact: true }).click();
  check(
    "Tower name directly opens Tower",
    (await page
      .getByRole("tab", { name: "Tower", exact: true })
      .getAttribute("aria-selected")) === "true",
  );
  check(
    "one subscription per terminal despite expand/tab/restore",
    new Set(report.subscriptions).size === report.subscriptions.length,
  );
  check(
    "expanded sizes delivered to backend transport",
    report.resizes.some(
      (r) => r.channel === "terminal:ace-alpha" && r.cols > 130 && r.rows > 35,
    ),
  );
  check(
    "browsing performs no lifecycle writes",
    report.mutations.length === initialMutations,
  );
  await page.getByRole("button", { name: "Usage", exact: true }).click();
  await page
    .getByRole("heading", { name: "Token Usage", exact: true })
    .waitFor();
  check(
    "utility route closes workspace and omits Tower",
    (await region().count()) === 0 &&
      (await page.getByTestId("tower-panel").count()) === 0,
  );
  await screenshot("baseline-usage");
  await page.getByRole("button", { name: "Context", exact: true }).click();
  await page
    .getByRole("heading", { name: "Context", level: 1, exact: true })
    .waitFor();
  check(
    "Context omits Tower",
    (await page.getByTestId("tower-panel").count()) === 0,
  );
  await page.getByRole("button", { name: "Dashboard", exact: true }).click();
  await page.getByTestId("dashboard-page").waitFor();
  check(
    "dashboard baseline returns with Tower",
    (await page.getByTestId("tower-panel").count()) === 1,
  );
  await screenshot("baseline-dashboard");
  check(
    "no page or network errors",
    report.errors.length === 0 && report.failures.length === 0,
  );
} catch (error) {
  report.failure = String(error);
  report.dom = await page.locator("body").innerText();
  report.poolDom = await page.locator("body").evaluate((e) => ({
    hosts: e.querySelectorAll(".terminal-workspace__host").length,
    xterms: e.querySelectorAll(".xterm").length,
  }));
  await screenshot("failure");
  throw error;
} finally {
  fs.writeFileSync(out + "report.json", JSON.stringify(report, null, 2));
  await browser.close();
}
console.log(JSON.stringify(report, null, 2));
