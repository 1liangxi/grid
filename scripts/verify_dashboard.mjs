// Headless-Chrome CDP smoke test for the dashboard: load page, click analyze,
// then read back DOM state (echarts, charts, AI card).
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

const PORT = 9333;
const URL = process.env.DASHBOARD_URL || "http://127.0.0.1:8090/";
const CHROME =
  process.env.CHROME_PATH ||
  "C:/Program Files/Google/Chrome/Application/chrome.exe";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const userData = mkdtempSync(path.join(tmpdir(), "cdp-"));
const chrome = spawn(CHROME, [
  "--headless=new",
  "--disable-gpu",
  `--remote-debugging-port=${PORT}`,
  `--user-data-dir=${userData}`,
  "about:blank",
]);

let wsUrl = null;
for (let i = 0; i < 60 && !wsUrl; i++) {
  try {
    const res = await fetch(`http://127.0.0.1:${PORT}/json/list`);
    const targets = await res.json();
    const page = targets.find((t) => t.type === "page");
    if (page) wsUrl = page.webSocketDebuggerUrl;
  } catch {}
  if (!wsUrl) await sleep(300);
}
if (!wsUrl) {
  console.error("FAIL: no CDP endpoint");
  chrome.kill();
  process.exit(1);
}

const ws = new WebSocket(wsUrl);
await new Promise((resolve, reject) => {
  ws.onopen = resolve;
  ws.onerror = reject;
});

let msgId = 0;
const pending = new Map();
ws.onmessage = (ev) => {
  const msg = JSON.parse(ev.data);
  if (msg.id && pending.has(msg.id)) {
    pending.get(msg.id)(msg);
    pending.delete(msg.id);
  }
};
const send = (method, params = {}) =>
  new Promise((resolve) => {
    const id = ++msgId;
    pending.set(id, resolve);
    ws.send(JSON.stringify({ id, method, params }));
  });
const evaluate = async (expression) => {
  const r = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
  return r.result?.result?.value;
};

await send("Page.enable");
await send("Runtime.enable");
await send("Page.navigate", { url: URL });
await sleep(4000);

const initial = await evaluate(`({
  title: document.title,
  echarts: typeof window.echarts !== 'undefined',
  tabs: [...document.querySelectorAll('.tab')].map(t => t.dataset.tab),
  modeCards: document.querySelectorAll('.mode-opt').length,
  absEnabled: !document.getElementById('lower').disabled,
  pctDisabled: document.getElementById('anchor').disabled,
  sideDefault: document.getElementById('side')?.value || '',
})`);
console.log("initial:", JSON.stringify(initial));

const geom = await evaluate(`(() => {
  const r = document.querySelector('.mode-opt input[name="mode"]').getBoundingClientRect();
  const t = document.querySelector('.mode-opt .mode-head span').getBoundingClientRect();
  const f = document.getElementById('lower').getBoundingClientRect();
  return { dotToTitlePx: Math.round(t.left - r.right), dotToFieldPx: Math.round(f.left - r.right) };
})()`);
console.log("geom:", JSON.stringify(geom));

await evaluate(`document.getElementById('btn-analyze').click()`);
await sleep(8000);

const after = await evaluate(`({
  resultLen: document.getElementById('analyze-result')?.innerText.length || 0,
  canvases: document.querySelectorAll('#analyze-result canvas').length,
  hasAI: document.getElementById('analyze-result')?.innerText.includes('AI 解读') || false,
  hasVerdict: document.getElementById('analyze-result')?.innerText.includes('市场状态') || false,
  error: document.querySelector('#analyze-result .error')?.innerText || null,
  sample: document.getElementById('analyze-result')?.innerText.slice(0, 160) || '',
})`);
console.log("after:", JSON.stringify(after));

// Switch to percent mode and analyze again.
await evaluate(`(() => {
  document.querySelector('input[name="mode"][value="percent"]').click();
  document.getElementById('anchor').value = '62000';
  document.getElementById('range_pct').value = '3';
  document.getElementById('btn-analyze').click();
})()`);
await sleep(8000);

const pct = await evaluate(`({
  resultLen: document.getElementById('analyze-result')?.innerText.length || 0,
  hasAbsFields: !!document.getElementById('lower') && document.getElementById('lower').disabled,
  canvases: document.querySelectorAll('#analyze-result canvas').length,
  sample: document.getElementById('analyze-result')?.innerText.slice(0, 120) || '',
})`);
console.log("percent:", JSON.stringify(pct));

const aiBtn = await evaluate(`!!document.getElementById('btn-ai')`);
console.log("aiBtnVisible:", aiBtn);
if (aiBtn) {
  await evaluate(`document.getElementById('btn-ai').click()`);
  await sleep(9000);
  const ai = await evaluate(`({
    provider: document.getElementById('ai-provider')?.innerText || '',
    textLen: document.getElementById('ai-text')?.innerText.length || 0,
    hasFallbackNote: document.getElementById('ai-action')?.innerText.includes('回退本地解读') || false,
  })`);
console.log("ai:", JSON.stringify(ai));

await evaluate(`document.getElementById('btn-cfg').click()`);
await sleep(2000);
const cfg = await evaluate(`({
  hasText: !!document.getElementById('cfg-text'),
  hasCopy: !!document.getElementById('btn-copy'),
  hasApply: !!document.getElementById('btn-apply'),
  hasSelect: !!document.getElementById('cfg-n-source'),
  hasModeSelect: !!document.getElementById('cfg-mode'),
  aiSourceUsed: (document.getElementById('cfg-text')?.innerText || '').includes('AI 建议'),
  sample: (document.getElementById('cfg-text')?.innerText || '').slice(0, 180),
})`);
console.log("cfg:", JSON.stringify(cfg));

await evaluate(`document.querySelector('.tab[data-tab="live"]').click()`);
await sleep(6000);
const live = await evaluate(`({
  hasOfficial: document.getElementById('live-box')?.innerText.includes('官方今日') || false,
  hasMid: document.getElementById('live-box')?.innerText.includes('最新价') || false,
  hasTicker: document.getElementById('live-box')?.innerText.includes('实时价') || false,
  hasVolume: document.getElementById('live-box')?.innerText.includes('今日成交量') || false,
  hasEvents: document.getElementById('live-box')?.innerText.includes('上一页') || false,
  hasFilters: document.getElementById('live-box')?.innerText.includes('全部') || false,
  hasError: document.getElementById('live-box')?.innerText.includes('不可用') || false,
  htmlSample: (document.getElementById('live-box')?.innerHTML || '').slice(0, 500),
})`);
console.log("live:", JSON.stringify(live));

// Tab persistence: reload should keep the active tab.
await evaluate(`localStorage.setItem('dashboardTab', 'live')`);
await send("Page.reload");
await sleep(4000);
const afterReload = await evaluate(`document.querySelector('.tab.active')?.dataset.tab || ''`);
console.log("afterReloadTab:", afterReload);

// Events filter behavior: click 部署 then 全部, check which button is highlighted.
await evaluate(`(() => {
  const btns = [...document.querySelectorAll('#events-box .filter')];
  const d = btns.find(b => b.dataset.k === 'deploy');
  if (d) d.click();
  return !!d;
})()`);
await sleep(1500);
const onDeploy = await evaluate(`[...document.querySelectorAll('#events-box .filter')].filter(b => b.classList.contains('on')).map(b => b.dataset.k || 'all')`);
console.log("onDeploy:", JSON.stringify(onDeploy));
await evaluate(`(() => {
  const all = [...document.querySelectorAll('#events-box .filter')].find(b => b.dataset.k === '');
  if (all) all.click();
  return !!all;
})()`);
await sleep(1500);
const onAll = await evaluate(`({
  active: [...document.querySelectorAll('#events-box .filter')].filter(b => b.classList.contains('on')).map(b => b.dataset.k || 'all'),
  eventsKind: typeof eventsKind !== 'undefined' ? eventsKind : '?',
  eventsSide: typeof eventsSide !== 'undefined' ? eventsSide : '?',
  btnClasses: [...document.querySelectorAll('#events-box .filter')].map(b => (b.dataset.k || 'all') + ':' + b.className).slice(0, 6),
})`);
console.log("onAll:", JSON.stringify(onAll));
const fillSubs = await evaluate(`[...document.querySelectorAll('#events-box .filter')].filter(b => b.dataset.side).map(b => b.dataset.side)`);
console.log("fillSubButtons:", JSON.stringify(fillSubs));
await evaluate(`(() => {
  const f = [...document.querySelectorAll('#events-box .filter')].find(b => b.dataset.k === 'fills');
  if (f) f.click();
  return !!f;
})()`);
await sleep(1500);
const fillsState = await evaluate(`({
  sideButtons: [...document.querySelectorAll('#events-box .filter')].filter(b => b.dataset.side).map(b => b.dataset.side + ':' + (b.classList.contains('on') ? 'on' : '')),
  rows: document.querySelectorAll('#events-box tbody tr, #events-box table tr').length,
})`);
console.log("fillsState:", JSON.stringify(fillsState));
await evaluate(`[...document.querySelectorAll('#events-box .filter')].find(b => b.dataset.side === 'buy').click()`);
await sleep(1500);
const buyOnly = await evaluate(`({
  activeSide: [...document.querySelectorAll('#events-box .filter')].filter(b => b.dataset.side && b.classList.contains('on')).map(b => b.dataset.side),
  kinds: [...document.querySelectorAll('#events-box .tag')].map(t => t.textContent),
})`);
console.log("buyOnly:", JSON.stringify(buyOnly));

const clickHighlightMs = await evaluate(`(async () => {
  const start = performance.now();
  const f = [...document.querySelectorAll('#events-box .filter')].find(b => b.dataset.k === 'orders');
  if (!f) return -1;
  f.click();
  return new Promise(res => {
    const iv = setInterval(() => {
      const on = [...document.querySelectorAll('#events-box .filter')].some(b => b.dataset.k === 'orders' && b.classList.contains('on'));
      if (on || performance.now() - start > 3000) { clearInterval(iv); res(Math.round(performance.now() - start)); }
    }, 16);
  });
})()`);
console.log("clickHighlightMs:", clickHighlightMs);

await evaluate(`document.querySelector('.tab[data-tab="review"]').click()`);
await sleep(2000);
const rev = await evaluate(`document.getElementById('review-box')?.innerText.slice(0, 150) || ''`);
console.log("review:", JSON.stringify(rev));
}

const shot = await send("Page.captureScreenshot", { format: "png" });
if (shot.result?.data) {
  const out = process.env.SCREENSHOT_PATH || "output/dashboard_analysis.png";
  writeFileSync(out, Buffer.from(shot.result.data, "base64"));
  console.log("screenshot:", out);
}

ws.close();
chrome.kill();
try {
  rmSync(userData, { recursive: true, force: true, maxRetries: 3, retryDelay: 500 });
} catch {
  /* temp dir cleanup is best-effort */
}
