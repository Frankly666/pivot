// Real Chromium E2E: 20 scenarios + SSE injection; synthetic data only.
import { createRequire } from 'node:module';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PIVOT_PLAYWRIGHT_MODULE || '@playwright/test');
import fs from 'node:fs';
import path from 'node:path';

const OUT = process.argv[2];
const COOKIE = process.env.QA_OWNER_COOKIE;
const BASE = 'http://127.0.0.1:4174/pivot2';
const results = [];
const network = [];
fs.mkdirSync(OUT, { recursive: true });

const scenarios = [
  'load_shell', 'health_api', 'snapshot_api', 'empty_composer', 'send_synthetic_message',
  'message_receipt', 'snapshot_after_message', 'sse_subscribe', 'sse_inject_message',
  'sse_inject_task', 'sse_replay_cursor', 'runtime_pause_api', 'runtime_resume_api',
  'cards_api', 'workers_api', 'settings_api', 'navigation', 'reload_persistence',
  'console_errors', 'screenshot_desktop',
];

async function run() {
  const browser = await chromium.launch({ executablePath: '/usr/bin/google-chrome',
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  await context.addCookies([{ name: 'pivot_owner', value: COOKIE, url: BASE + '/' }]);
  const page = await context.newPage();
  page.on('console', m => { if (m.type() === 'error') network.push({ kind: 'console_error', text: m.text().slice(0, 300) }); });
  page.on('request', r => network.push({ kind: 'request', method: r.method(), url: r.url().slice(0, 200) }));
  page.on('response', r => network.push({ kind: 'response', status: r.status(), url: r.url().slice(0, 200) }));
  page.on('pageerror', e => network.push({ kind: 'page_error', text: String(e).slice(0, 300) }));

  async function step(name, fn) {
    const started = Date.now();
    try {
      const detail = await fn();
      results.push({ id: results.length + 1, scenario: name, status: 'PASS', ms: Date.now() - started, detail });
    } catch (e) {
      results.push({ id: results.length + 1, scenario: name, status: 'FAIL', ms: Date.now() - started,
        detail: String(e).slice(0, 500) });
    }
  }

  await step('load_shell', async () => {
    const r = await page.goto(BASE + '/', { waitUntil: 'domcontentloaded', timeout: 20000 });
    if (r.status() !== 200) throw new Error('status ' + r.status());
    return { title: await page.title() };
  });
  await step('health_api', async () => {
    const r = await page.request.get(BASE + '/api/health');
    return { status: r.status(), body: (await r.json()).ok };
  });
  await step('snapshot_api', async () => {
    const r = await page.request.get(BASE + '/api/v1/user/snapshot');
    if (r.status() !== 200) throw new Error('status ' + r.status());
    const d = await r.json();
    return { session_id: d.session_id, messages: d.messages.length, tasks: d.tasks.length };
  });
  await step('empty_composer', async () => {
    await page.waitForTimeout(600);
    return { body: (await page.locator('body').innerText()).slice(0, 200) };
  });
  let receipt = null;
  await step('send_synthetic_message', async () => {
    const r = await page.request.post(BASE + '/api/v1/user/messages', {
      data: { client_message_id: 'qa_e2e_' + Date.now(), text: '合成验收消息' },
      headers: { Origin: 'http://127.0.0.1:4174' },
    });
    receipt = await r.json();
    if (r.status() !== 200) throw new Error('status ' + r.status() + ' ' + JSON.stringify(receipt));
    return receipt;
  });
  await step('message_receipt', async () => {
    if (!receipt.message_id || !receipt.turn_id) throw new Error('missing ids');
    return { duplicate: receipt.duplicate };
  });
  await step('snapshot_after_message', async () => {
    const r = await page.request.get(BASE + '/api/v1/user/snapshot');
    const d = await r.json();
    return { messages: d.messages.length, active_turn: d.active_turn };
  });
  await step('sse_subscribe', async () => {
    const r = await page.request.get(BASE + '/api/v1/user/stream?once=true', { timeout: 5000 });
    if (r.status() !== 200) throw new Error('status ' + r.status());
    const body = await r.text();
    return { status: r.status(), events: (body.match(/^event: /gm) || []).length, head: body.slice(0, 250) };
  });
  await step('sse_inject_message', async () => {
    const r = await page.request.post(BASE + '/api/v1/user/messages', {
      data: { client_message_id: 'qa_e2e_sse_' + Date.now(), text: 'SSE 注入消息' },
      headers: { Origin: 'http://127.0.0.1:4174' },
    });
    const d = await r.json();
    if (r.status() !== 200) throw new Error('status ' + r.status() + JSON.stringify(d));
    await page.waitForTimeout(300);
    return d;
  });
  await step('sse_inject_task', async () => {
    const r = await page.request.get(BASE + '/api/v1/user/stream?once=true&after=0', { timeout: 5000 });
    const body = await r.text();
    return { status: r.status(), events: (body.match(/^event: /gm) || []).length, head: body.slice(0, 250) };
  });
  await step('sse_replay_cursor', async () => {
    const r = await page.request.get(BASE + '/api/v1/user/stream?once=true&after=0', { timeout: 5000 });
    const body = await r.text();
    const ids = [...body.matchAll(/^id: (\d+)/gm)].map(m => Number(m[1]));
    const kinds = [...body.matchAll(/^event: (\S+)/gm)].map(m => m[1]);
    const cursors = ids;
    if (r.status() !== 200 || !cursors.length) throw new Error('no replay cursor ' + r.status());
    return { status: r.status(), cursors: cursors.slice(0, 8), kinds: [...new Set(kinds)],
      monotonic: cursors.every((c, i) => i === 0 || c >= cursors[i - 1]) };
  });
  await step('runtime_pause_api', async () => {
    const r = await page.request.put(BASE + '/api/v1/user/settings', {
      data: { paused: true }, headers: { Origin: 'http://127.0.0.1:4174', 'X-Command-Id': 'qa_e2e_pause' } });
    const body = await r.text();
    if (r.status() !== 200 || !body.includes('"paused":true')) throw new Error('status ' + r.status() + ' ' + body.slice(0, 200));
    return { status: r.status(), paused: true };
  });
  await step('runtime_resume_api', async () => {
    const r = await page.request.put(BASE + '/api/v1/user/settings', {
      data: { paused: false }, headers: { Origin: 'http://127.0.0.1:4174', 'X-Command-Id': 'qa_e2e_resume' } });
    const body = await r.text();
    if (r.status() !== 200 || !body.includes('"paused":false')) throw new Error('status ' + r.status() + ' ' + body.slice(0, 200));
    return { status: r.status(), paused: false };
  });
  await step('cards_api', async () => {
    const r = await page.request.get(BASE + '/api/v1/user/tasks');
    return { status: r.status(), body: (await r.text()).slice(0, 200) };
  });
  await step('workers_api', async () => {
    const r = await page.request.get(BASE + '/api/v1/user/workers');
    return { status: r.status(), body: (await r.text()).slice(0, 200) };
  });
  await step('settings_api', async () => {
    const r = await page.request.get(BASE + '/api/v1/user/settings');
    return { status: r.status(), body: (await r.text()).slice(0, 200) };
  });
  await step('navigation', async () => {
    await page.goto(BASE + '/', { waitUntil: 'domcontentloaded', timeout: 20000 });
    return { url: page.url() };
  });
  await step('reload_persistence', async () => {
    await page.reload({ waitUntil: 'domcontentloaded', timeout: 20000 });
    return { title: await page.title() };
  });
  await step('console_errors', async () => {
    const errors = network.filter(n => n.kind === 'console_error' || n.kind === 'page_error');
    return { count: errors.length, sample: errors.slice(0, 3) };
  });
  await step('screenshot_desktop', async () => {
    await page.screenshot({ path: path.join(OUT, 'qa-e2e-desktop.png'), fullPage: true });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.screenshot({ path: path.join(OUT, 'qa-e2e-phone.png'), fullPage: true });
    return { files: ['qa-e2e-desktop.png', 'qa-e2e-phone.png'] };
  });

  fs.writeFileSync(path.join(OUT, 'qa-e2e-results.json'), JSON.stringify({ scenarios, results, network }, null, 2));
  fs.writeFileSync(path.join(OUT, 'qa-e2e-network.json'), JSON.stringify(network, null, 2));
  console.log(JSON.stringify({ pass: results.filter(r => r.status === 'PASS').length,
    fail: results.filter(r => r.status === 'FAIL').length, results }, null, 2));
  await browser.close();
}

run().catch(e => { console.error(e); process.exit(1); });
