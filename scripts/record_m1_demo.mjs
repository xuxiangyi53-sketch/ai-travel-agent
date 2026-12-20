#!/usr/bin/env node
/**
 * M1 本地演示自动录制：Chrome + CDP 截图帧 + ffmpeg MP4。
 * 仅访问 http://127.0.0.1:5050，使用独立临时浏览器 profile。
 */
import { spawn } from "node:child_process";
import { mkdir, writeFile, rm } from "node:fs/promises";
import { existsSync } from "node:fs";
import { join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";

const BASE = process.env.DEMO_BASE || "http://127.0.0.1:5050";
const PORT = Number(process.env.DEMO_CDP_PORT || 9333);
const OUT_DIR = new URL("../docs/demo/", import.meta.url).pathname;
const STAMP = new Date().toISOString().replace(/[-:T.Z]/g, "").slice(0, 14);
const FRAME_DIR = join(OUT_DIR, `frames-${STAMP}`);
const VIDEO = join(OUT_DIR, `xiangwei-m1-demo-${STAMP}.mp4`);
const PROFILE = `/tmp/xwy-demo-chrome-${STAMP}`;
const CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";

await mkdir(FRAME_DIR, { recursive: true });

const chrome = spawn(CHROME, [
  "--headless=new",
  "--disable-gpu",
  "--no-first-run",
  "--no-default-browser-check",
  `--remote-debugging-port=${PORT}`,
  `--user-data-dir=${PROFILE}`,
  "--window-size=1440,900",
  "about:blank",
], { stdio: "ignore" });

process.on("exit", () => { try { chrome.kill("SIGKILL"); } catch {} });

async function getJson(path, options = {}) {
  const r = await fetch(`http://127.0.0.1:${PORT}${path}`, options);
  if (!r.ok) throw new Error(`CDP HTTP ${r.status} ${path}`);
  return r.json();
}

async function waitChrome() {
  for (let i = 0; i < 50; i++) {
    try { await getJson("/json/version"); return; } catch { await sleep(200); }
  }
  throw new Error("Chrome DevTools 未启动");
}
await waitChrome();

const target = await getJson("/json/new?about:blank", { method: "PUT" }).catch(() => null)
  || (await getJson("/json")).find((t) => t.type === "page");
const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((resolve, reject) => { ws.onopen = resolve; ws.onerror = reject; });

let msgId = 0;
const pending = new Map();
ws.onmessage = (event) => {
  const msg = JSON.parse(event.data);
  if (msg.method === "Runtime.exceptionThrown") {
    const d = msg.params.exceptionDetails;
    console.error("PAGE_EXCEPTION:", d.exception?.description || d.text);
  }
  if (msg.id && pending.has(msg.id)) {
    const { resolve, reject } = pending.get(msg.id);
    pending.delete(msg.id);
    if (msg.error) reject(new Error(JSON.stringify(msg.error)));
    else resolve(msg.result);
  }
};
function send(method, params = {}) {
  const id = ++msgId;
  return new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject });
    ws.send(JSON.stringify({ id, method, params }));
  });
}

await send("Page.enable");
await send("Runtime.enable");
await send("Emulation.setDeviceMetricsOverride", {
  width: 1440, height: 900, deviceScaleFactor: 1, mobile: false,
});

const frames = [];
let frameSeq = 0;
let capturing = false;
const captureTimer = setInterval(async () => {
  if (capturing) return;
  capturing = true;
  try {
    const shot = await send("Page.captureScreenshot", { format: "jpeg", quality: 72 });
    const file = join(FRAME_DIR, `frame_${String(++frameSeq).padStart(4, "0")}.jpg`);
    await writeFile(file, Buffer.from(shot.data, "base64"));
    frames.push({ file, ts: Date.now() });
  } catch { /* 导航瞬间允许丢帧 */ } finally { capturing = false; }
}, 500);

async function navigate(url) {
  await send("Page.navigate", { url });
  await sleep(1800);
}
async function evalJs(expression) {
  const result = await send("Runtime.evaluate", {
    expression, awaitPromise: true, returnByValue: true, timeout: 30000,
  });
  if (result.exceptionDetails) {
    const desc = result.exceptionDetails.exception?.description
      || result.exceptionDetails.text;
    throw new Error(desc);
  }
  return result.result?.value;
}
async function waitUntil(expr, timeout = 15000, label = expr) {
  const started = Date.now();
  while (Date.now() - started < timeout) {
    try {
      const ok = await evalJs(expr);
      if (ok) return;
    } catch { /* 导航期间执行上下文会短暂销毁 */ }
    await sleep(300);
  }
  throw new Error(`等待超时: ${label}`);
}

const helper = `window.__demo = (() => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  function caption(title, sub = '') {
    let box = document.getElementById('__demoCaption');
    if (!box) {
      box = document.createElement('div');
      box.id = '__demoCaption';
      box.style.cssText = 'position:fixed;left:50%;bottom:26px;transform:translateX(-50%);z-index:2147483647;max-width:82%;background:rgba(35,25,18,.90);color:#fff;padding:14px 22px;border-radius:16px;box-shadow:0 14px 40px rgba(0,0,0,.28);font:700 20px/1.45 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;pointer-events:none;text-align:center';
      document.body.appendChild(box);
    }
    box.replaceChildren();
    const t = document.createElement('div'); t.textContent = title; box.appendChild(t);
    if (sub) {
      const s = document.createElement('div');
      s.textContent = sub;
      s.style.cssText = 'margin-top:4px;font-size:13px;font-weight:500;opacity:.78';
      box.appendChild(s);
    }
  }
  function highlight(el) {
    if (!el) return;
    el.scrollIntoView({ block: 'center', behavior: 'instant' });
    el.style.transition = 'outline-color .2s';
    el.style.outline = '4px solid #ffb020';
    el.style.outlineOffset = '3px';
    setTimeout(() => { el.style.outline = ''; }, 1300);
  }
  async function click(selector, index = 0) {
    const els = [...document.querySelectorAll(selector)].filter(e => !e.disabled && e.offsetParent !== null);
    const el = els[index];
    if (!el) throw new Error('click target missing: ' + selector + '#' + index);
    highlight(el);
    await sleep(250);
    el.click();
    await sleep(450);
  }
  async function setField(selector, value, eventName = 'change', index = 0) {
    const el = [...document.querySelectorAll(selector)][index];
    if (!el) throw new Error('field missing: ' + selector + '#' + index);
    highlight(el);
    if (el.type === 'checkbox') el.checked = Boolean(value);
    else el.value = value;
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event(eventName, { bubbles: true }));
    await sleep(350);
  }
  async function clickText(selector, text) {
    const el = [...document.querySelectorAll(selector)]
      .find(node => node.textContent.replace(/\\s+/g, '').includes(text.replace(/\\s+/g, '')));
    if (!el) throw new Error('text target missing: ' + selector + ' / ' + text);
    highlight(el);
    await sleep(250);
    el.click();
    await sleep(500);
  }
  async function clickCard(name, action = 'add-basket') {
    const card = [...document.querySelectorAll('.poi-card')]
      .find(node => node.textContent.includes(name));
    if (!card) throw new Error('card missing: ' + name);
    const el = card.querySelector('[data-action="' + action + '"]');
    if (!el || el.disabled) throw new Error('card action missing/disabled: ' + name + ' / ' + action);
    highlight(el);
    await sleep(250);
    el.click();
    await sleep(650);
  }
  return { sleep, caption, click, setField, clickText, clickCard };
})()`;

let failure = null;
try {
  await navigate(`${BASE}/explore/`);
  await waitUntil(`document.querySelectorAll('.poi-card').length > 0`, 18000, "搜索结果卡片");
  await evalJs(helper);
  await evalJs(`__demo.caption('巷味旅行 M1：发现 → 收藏 → 本次清单 → 一键导入求解器')`);
  await sleep(2600);

  await evalJs(`__demo.caption('搜索普洱本地地点，卡片可收藏或直接加入本次行程')`);
  await evalJs(`__demo.click('[data-action="toggle-favorite"]', 0)`);
  await sleep(1300);

  await evalJs(`__demo.caption('切换到城市休闲和公园绿道，选择离起点更近的市区点')`);
  await evalJs(`__demo.clickText('#primaryChips .chip', '城市休闲')`);
  await waitUntil(`[...document.querySelectorAll('.poi-card')].some(c => c.textContent.includes('公园'))`, 12000, "城市休闲结果");
  await sleep(1200);
  await evalJs(`__demo.clickText('#secondaryChips .chip', '公园绿道')`);
  await sleep(2800);
  await evalJs(`__demo.clickCard('公园道')`);
  await sleep(1000);
  await evalJs(`__demo.clickCard('倒生根公园')`);
  await sleep(1500);

  await evalJs(`__demo.caption('景点 / 美食分类、二级分类和偏好筛选都可组合')`);
  await evalJs(`__demo.clickText('.tab', '美食')`);
  await sleep(2800);
  await evalJs(`__demo.clickText('.tab', '景点')`);
  await sleep(2200);

  await evalJs(`__demo.caption('收藏夹长期保存；取消收藏不会删除本次清单')`);
  await evalJs(`__demo.click('#favBtn')`);
  await sleep(2600);
  await evalJs(`document.querySelector('[data-close="favDrawer"]').click()`);
  await sleep(900);

  await evalJs(`__demo.caption('本次清单：停留、必去、用餐备注和当日营业时间都可编辑')`);
  await evalJs(`__demo.click('#basketBtn')`);
  await waitUntil(`document.querySelectorAll('#basketList .basket-item').length > 0`, 8000, "清单编辑项");
  await sleep(900);
  await evalJs(`__demo.setField('[data-field="stay"]', '80', 'change', 0)`);
  await evalJs(`__demo.setField('[data-field="meal"]', 'lunch', 'change', 0)`);
  await evalJs(`__demo.setField('[data-field="open-time"]', '11:00', 'change', 0)`);
  await evalJs(`__demo.setField('[data-field="close-time"]', '14:00', 'change', 0)`);
  await sleep(900);
  await evalJs(`__demo.setField('[data-field="open-time"]', '09:00', 'change', 1)`);
  await evalJs(`__demo.setField('[data-field="close-time"]', '18:00', 'change', 1)`);
  await sleep(1600);

  await evalJs(`__demo.caption('确认目标城市、日期、起点和步行/打车参数后生成草稿')`);
  await sleep(1800);
  await evalJs(`document.querySelector('#generateDraftBtn').click()`).catch(() => {});

  await waitUntil(`location.pathname.startsWith('/solver/')`, 12000, "跳转 solver");
  await sleep(1200);
  await waitUntil(`!document.querySelector('#xwyDraftBanner')?.hidden && document.querySelectorAll('#poiList .poi').length > 0`, 10000, "草稿导入横幅");
  await evalJs(helper);
  await evalJs(`__demo.caption('草稿自动导入：稳定 POI ID、停留时长和营业时间按所选日期映射')`);
  await sleep(4200);

  await evalJs(`__demo.caption('提交到现有 solver；容量不足会按未放入 POI 回填诊断')`);
  await evalJs(`__demo.click('#submit')`);
  const started = Date.now();
  let outcome = "";
  while (Date.now() - started < 90000) {
    outcome = await evalJs(`(() => {
      const root = document.querySelector('#result');
      if (root?.querySelector('.status-feasible')) return 'feasible';
      if (root?.querySelector('.status-infeasible')) return 'infeasible';
      if (root?.querySelector('.status-indeterminate')) return 'indeterminate';
      if (root?.querySelector('.status-failed')) return 'failed';
      const err = document.querySelector('#formError .error-box');
      return err ? 'error:' + err.textContent.slice(0, 160) : '';
    })()`);
    if (outcome) break;
    await sleep(700);
  }
  await sleep(1500);
  await evalJs(`document.querySelector('#result .status-banner, #result h2')?.scrollIntoView({ block: 'start', behavior: 'instant' }); window.scrollBy(0, -16);`).catch(() => {});
  await sleep(900);
  await evalJs(`__demo.caption(${JSON.stringify(outcome.startsWith("feasible")
    ? "求解完成：M1 发现、清单、草稿与 solver 主链路已打通"
    : "请求已到达 solver；演示结束后可继续查看结果或容量提示")})`);
  await sleep(5200);
  console.log("solver outcome:", outcome || "timeout");
} catch (err) {
  failure = err;
  console.error("RECORD_SCENARIO_ERROR", err);
  try {
    await evalJs(`__demo?.caption?.('演示脚本中断：${String(err.message).replace(/'/g, "").slice(0, 120)}')`);
    await sleep(1500);
  } catch {}
} finally {
  clearInterval(captureTimer);
  await sleep(900);
  ws.close();
  chrome.kill("SIGTERM");
}

if (frames.length < 4) throw new Error(`录制帧不足: ${frames.length}`);
const listPath = join(FRAME_DIR, "concat.txt");
let concat = "";
for (let i = 0; i < frames.length; i++) {
  concat += `file '${frames[i].file}'\n`;
  const nextTs = i + 1 < frames.length ? frames[i + 1].ts : frames[i].ts + 600;
  const duration = Math.min(2, Math.max(0.18, (nextTs - frames[i].ts) / 1000));
  concat += `duration ${duration.toFixed(3)}\n`;
}
concat += `file '${frames[frames.length - 1].file}'\n`;
await writeFile(listPath, concat);

console.log(JSON.stringify({ frames: frames.length, frameDir: FRAME_DIR, listPath, video: VIDEO, failure: failure?.message || null }, null, 2));
