import { chromium } from '@playwright/test';
import fs from 'node:fs';
const out = new URL('./test-results/terminal-history/', import.meta.url).pathname;
fs.mkdirSync(out, { recursive: true });
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1200, height: 700 } });
const report = { checks: [], errors: [], requests: [], resizes: [], subscriptions: [] };
page.on('pageerror', e => report.errors.push(String(e)));
page.on('requestfailed', r => report.requests.push({ url: r.url(), error: r.failure()?.errorText }));
page.on('response', r => { if (r.status() >= 400) report.requests.push({ url: r.url(), status: r.status() }); });
let socket, end = 0, connections = 0, recovery = false, activeChannel = 'terminal:history';
const text = 'REQUEST-BEGIN\r\n' + Array.from({ length: 6500 }, (_, i) => `ANSWER ${i} — complete response ✓`).join('\r\n') + '\r\nRESPONSE-END\r\n';
function send(data) { socket.send(JSON.stringify({ channel: activeChannel, data })); }
function output(text) { const frame = { type: 'output', epoch: 'test', start: end, end: end + text.length, text }; end = frame.end; send(frame); return frame; }
await page.routeWebSocket('**/ws', ws => {
  socket = ws; connections++;
  ws.onMessage(raw => {
    const m = JSON.parse(String(raw));
    if (m.type === 'resize') report.resizes.push(m.data);
    if (m.channel === 'subscribe') {
      report.subscriptions.push(m); activeChannel = m.data[0];
      if (recovery) { recovery = false; end = 10; send({ type: 'snapshot', epoch: 'test', end, text: 'RECOVERED\r\n', gap: true }); }
      else if (!m.resume) { const content = activeChannel === 'terminal:history' ? text : 'OTHER-CHANNEL\r\n'; end = content.length; send({ type: 'snapshot', epoch: 'test', end, text: content }); }
      else output('RECONNECTED-TAIL\r\n');
    }
  });
});
const check = (name, ok) => { report.checks.push({ name, ok }); if (!ok) throw Error(name); };
const bufferText = () => page.evaluate(() => { const b = window.terminalTest.terminal.current.buffer.active; return Array.from({ length: b.length }, (_, i) => b.getLine(i).translateToString()).join('\n'); });
try {
  await page.goto('http://127.0.0.1:5198/tests/fixtures/terminal-history.html');
  await page.waitForFunction(() => window.terminalTest?.terminal.current?.buffer.active.baseY > 6400);
  check('6500-line response retained beyond old 5000 limit', (await bufferText()).includes('REQUEST-BEGIN'));
  await page.evaluate(() => window.terminalTest.terminal.current.scrollToTop());
  await page.screenshot({ path: out + 'history-top.png' });
  const before = await page.evaluate(() => window.terminalTest.terminal.current.buffer.active.viewportY);
  output('LIVE-TAIL\r\n'); await page.waitForTimeout(150);
  check('new output preserves scrolled-up viewport', await page.evaluate(() => window.terminalTest.terminal.current.buffer.active.viewportY) === before);
  await page.evaluate(() => window.terminalTest.terminal.current.scrollToBottom());
  const duplicate = output('FOLLOW-TAIL\r\n'); send(duplicate); await page.waitForTimeout(150);
  check('duplicate frames are ignored', (await bufferText()).split('FOLLOW-TAIL').length === 2);
  check('follow resumes at bottom', await page.evaluate(() => { const b = window.terminalTest.terminal.current.buffer.active; return b.baseY === b.viewportY; }));
  const cols = await page.evaluate(() => window.terminalTest.terminal.current.cols);
  await page.evaluate(() => document.querySelector('#terminal').style.width = '650px'); await page.waitForTimeout(200);
  check('container resize refits and sends dimensions', await page.evaluate(() => window.terminalTest.terminal.current.cols) < cols && report.resizes.length > 1);
  socket.close(); await page.waitForTimeout(3400);
  check('reconnect uses cursor replay without losing early history', connections === 2 && (await bufferText()).includes('REQUEST-BEGIN') && (await bufferText()).includes('RECONNECTED-TAIL'));
  await page.screenshot({ path: out + 'history-live.png' });
  recovery = true;
  send({ type: 'output', epoch: 'test', start: end + 10, end: end + 20, text: 'GAP' }); await page.waitForTimeout(200);
  check('cursor gap requests recovery with explicit replacement notice', (await bufferText()).includes('RECOVERED') && (await bufferText()).includes('replay unavailable') && !(await bufferText()).includes('REQUEST-BEGIN'));
  await page.evaluate(() => window.terminalTest.requestSnapshot()); await page.waitForTimeout(200);
  check('explicit snapshot request replaces rather than replays', !report.subscriptions.at(-1).resume && (await bufferText()).includes('REQUEST-BEGIN'));
  await page.evaluate(() => window.setTerminalChannel('terminal:other')); await page.waitForTimeout(250);
  check('channel switch clears old history and cursor', !report.subscriptions.at(-1).resume && (await bufferText()).includes('OTHER-CHANNEL') && !(await bufferText()).includes('REQUEST-BEGIN'));
  check('no page or network errors', report.errors.length === 0 && report.requests.length === 0);
} finally { fs.writeFileSync(out + 'report.json', JSON.stringify(report, null, 2)); await browser.close(); }
console.log(JSON.stringify(report, null, 2));
