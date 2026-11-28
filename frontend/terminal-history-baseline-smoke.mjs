import { chromium } from '@playwright/test';
import fs from 'node:fs';
const out = new URL('./test-results/terminal-history/', import.meta.url).pathname;
fs.mkdirSync(out, { recursive: true });
const report = { scope: 'Isolated frontend baseline with deterministic REST/WebSocket fixtures; no backend or agent writes', checks: [], errors: [], requests: [] };
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
page.on('pageerror', e => report.errors.push(String(e)));
page.on('requestfailed', r => report.requests.push({ url: r.url(), error: r.failure()?.errorText }));
page.on('response', r => { if (r.status() >= 400) report.requests.push({ url: r.url(), status: r.status() }); });
const check = (name, ok) => { report.checks.push({ name, ok }); if (!ok) throw Error(name); };
await page.routeWebSocket('**/ws', () => {});
await page.route('**/api/**', route => {
  const p = new URL(route.request().url()).pathname.replace('/api', '');
  if (route.request().method() !== 'GET') throw Error('Unexpected state mutation: ' + p);
  let data = [];
  if (p === '/health') data = { status: 'ok' };
  if (p === '/tower/status') data = { state: 'idle', current_goal: null, current_project_id: null, current_session_id: null, leader_session_id: null };
  if (p === '/settings/agent-provider') data = { default: 'codex' };
  if (p === '/settings/providers') data = [{ name: 'codex', display_name: 'Codex', available: true }];
  if (p === '/usage/summary') data = { total_input_tokens: 0, total_output_tokens: 0, total_tokens: 0, total_sessions: 0, active_sessions: 0 };
  if (p === '/usage/codex-sync/status') data = { enabled: false, running: false, last_inserted_events: 0, last_discovered_files: 0 };
  return route.fulfill({ json: data });
});
try {
  await page.goto('http://127.0.0.1:5198/dashboard');
  await page.getByTestId('dashboard-page').waitFor();
  check('dashboard boots with Tower operator surface', await page.locator('body').innerText().then(t => t.includes('TOWER')));
  for (const label of ['⊞ Grid', '☰ Row', '▦ Board']) {
    const b = page.getByRole('button', { name: label }); await b.click();
    check('view toggle ' + label, await b.getAttribute('aria-pressed') === 'true');
  }
  await page.screenshot({ path: out + 'baseline-dashboard.png' });
  await page.getByRole('button', { name: '+ New Project' }).click();
  await page.getByTestId('create-project-modal').waitFor();
  check('new project defaults to Codex', await page.locator('select').inputValue() === 'codex');
  await page.getByRole('button', { name: 'Create Project', exact: true }).click();
  check('required-name validation prevents writes', await page.locator('#project-name').evaluate(e => e.matches(':invalid')));
  await page.keyboard.press('Escape');
  await page.getByTestId('create-project-modal').waitFor({ state: 'detached' });
  await page.getByRole('button', { name: 'Usage', exact: true }).click();
  await page.getByRole('heading', { name: 'Token Usage', exact: true }).waitFor();
  for (const period of ['30d', '90d', '7d']) await page.getByRole('button', { name: period, exact: true }).click();
  check('usage navigation and period controls without Tower', !(await page.locator('body').innerText()).includes('• TOWER'));
  await page.screenshot({ path: out + 'baseline-usage.png' });
  await page.getByRole('button', { name: 'Context', exact: true }).click();
  await page.waitForURL('**/context');
  check('Context utility navigation without Tower', !(await page.locator('body').innerText()).includes('• TOWER'));
  await page.getByRole('button', { name: 'Dashboard', exact: true }).click();
  await page.getByTestId('dashboard-page').waitFor();
  check('sidebar returns to dashboard', true);
  check('no page/network errors', report.errors.length === 0 && report.requests.length === 0);
} finally {
  fs.writeFileSync(out + 'baseline-report.json', JSON.stringify(report, null, 2));
  await browser.close();
}
console.log(JSON.stringify(report, null, 2));
