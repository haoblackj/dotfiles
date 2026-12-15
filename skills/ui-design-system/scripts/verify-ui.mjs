#!/usr/bin/env node
/**
 * 決定論的 UI チェッカー（ゼロ依存・ヘッドレス Chromium CDP 検証）
 *
 * 使い方:
 *   node docs/ui-system/verify-ui.mjs <check.json> [--shots-dir <dir>]
 *
 * 終了コード:
 *   0: 全ビューポートで全ルール合格
 *   1: 1件以上のルール違反あり
 *   2: 引数不正または実行基盤エラー
 *
 * LLM の感想や主観評価は一切使わず、同じ HTML + check.json に対して
 * 常に同じ合否を返す判定可能な条件だけを検証する。
 */
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const CHROME_BIN =
  process.env.CHROME_BIN ||
  '/home/yagu001/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome';

function parseArgs(argv) {
  const args = argv.slice(2);
  let specPath = null;
  let shotsDir = null;
  for (let i = 0; i < args.length; i++) {
    if (args[i] === '--shots-dir' && args[i + 1]) {
      shotsDir = path.resolve(args[++i]);
    } else if (!args[i].startsWith('--') && !specPath) {
      specPath = path.resolve(args[i]);
    }
  }
  if (!specPath) {
    console.error('Usage: node verify-ui.mjs <check.json> [--shots-dir <dir>]');
    process.exit(2);
  }
  return { specPath, shotsDir };
}

const { specPath, shotsDir } = parseArgs(process.argv);

let spec;
try {
  spec = JSON.parse(fs.readFileSync(specPath, 'utf8'));
} catch (err) {
  console.error(`Failed to read spec JSON: ${specPath} (${err.message})`);
  process.exit(2);
}

const specDir = path.dirname(specPath);
const htmlPath = path.resolve(specDir, spec.html || './index.html');
if (!fs.existsSync(htmlPath)) {
  console.error(`Target HTML not found: ${htmlPath}`);
  process.exit(2);
}

const mode = spec.mode === 'work' ? 'work' : 'glance';
const defaultRules = {
  maxBodyLuminance: 0.06,
  maxLightSurfaceLuminance: 0.65,
  maxTextLuminance: 0.85,
  minContrastRatio: 4.5,
  maxAccentAreaRatio: 0.08,
  maxPanelRadiusPx: 6,
  numericAxisTolerancePx: 2,
  minHeroToBodyScale: mode === 'glance' ? 2.0 : 1.35,
  wideMinWidth: 1024,
};
const rules = { ...defaultRules, ...(spec.rules || {}) };
const viewports = Array.isArray(spec.viewports) && spec.viewports.length > 0
  ? spec.viewports
  : (mode === 'glance'
      ? [{ name: 'top-tabs', width: 1080, height: 1760 }, { name: 'side-tabs', width: 800, height: 1800 }]
      : [{ name: 'desktop', width: 1440, height: 900 }, { name: 'narrow-desktop', width: 1120, height: 840 }]);

// 相対 CSS パス（../../tokens.css 等）を解決できるよう、指定 serveRoot または tokens.css がある祖先ディレクトリから配信
function resolveServeRoot(targetHtml, explicitRoot) {
  if (explicitRoot) return path.resolve(specDir, explicitRoot);
  if (targetHtml.startsWith(__dirname)) return __dirname;
  let cur = path.dirname(targetHtml);
  for (let i = 0; i < 4; i++) {
    if (fs.existsSync(path.join(cur, 'tokens.css'))) return cur;
    const parent = path.dirname(cur);
    if (parent === cur) break;
    cur = parent;
  }
  return path.dirname(targetHtml);
}
const serveRoot = resolveServeRoot(htmlPath, spec.serveRoot);
const entryRel = path.relative(serveRoot, htmlPath).split(path.sep).join('/');

if (shotsDir) {
  fs.mkdirSync(shotsDir, { recursive: true });
}

const mimeTypes = {
  '.html': 'text/html; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
};

const server = http.createServer((req, res) => {
  const reqPath = decodeURIComponent((req.url || '/').split('?')[0]).replace(/^\/+/, '');
  if (reqPath === 'favicon.ico') {
    res.writeHead(204);
    res.end();
    return;
  }
  const full = path.resolve(serveRoot, reqPath || entryRel);
  if (!full.startsWith(serveRoot) || !fs.existsSync(full) || !fs.statSync(full).isFile()) {
    res.writeHead(404);
    res.end('Not Found');
    return;
  }
  const ext = path.extname(full);
  res.writeHead(200, { 'Content-Type': mimeTypes[ext] || 'application/octet-stream' });
  fs.createReadStream(full).pipe(res);
});

await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
const { port } = server.address();
const pageUrl = `http://127.0.0.1:${port}/${entryRel}`;

const debugPort = 9300 + Math.floor(Math.random() * 1200);
const userDataDir = `/tmp/chrome-uisys-${process.pid}-${Date.now()}`;
const chrome = spawn(
  CHROME_BIN,
  [
    '--headless=new',
    '--no-sandbox',
    '--disable-gpu',
    '--disable-dev-shm-usage',
    '--hide-scrollbars',
    `--remote-debugging-port=${debugPort}`,
    `--user-data-dir=${userDataDir}`,
    'about:blank',
  ],
  { stdio: ['ignore', 'pipe', 'pipe'] }
);

async function waitForCdp(timeoutMs = 15000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    try {
      const res = await fetch(`http://127.0.0.1:${debugPort}/json/list`);
      if (res.ok) {
        const list = await res.json();
        const page = list.find((t) => t.type === 'page' && t.webSocketDebuggerUrl);
        if (page) return page.webSocketDebuggerUrl;
      }
    } catch {}
    await new Promise((r) => setTimeout(r, 120));
  }
  throw new Error('Timed out waiting for headless Chromium CDP');
}

let ws;
const consoleErrors = [];
const viewportReports = [];
let allPassed = true;

try {
  const wsUrl = await waitForCdp();
  ws = new WebSocket(wsUrl);
  await new Promise((resolve, reject) => {
    ws.addEventListener('open', resolve, { once: true });
    ws.addEventListener('error', reject, { once: true });
  });

  let msgId = 0;
  const pending = new Map();
  ws.addEventListener('message', (ev) => {
    const msg = JSON.parse(ev.data.toString());
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) reject(new Error(msg.error.message));
      else resolve(msg.result);
    } else if (msg.method === 'Runtime.exceptionThrown') {
      consoleErrors.push(msg.params.exceptionDetails?.text || 'Runtime exception');
    } else if (msg.method === 'Log.entryAdded' && msg.params.entry?.level === 'error') {
      consoleErrors.push(msg.params.entry.text);
    }
  });

  const send = (method, params = {}) => {
    const id = ++msgId;
    ws.send(JSON.stringify({ id, method, params }));
    return new Promise((resolve, reject) => pending.set(id, { resolve, reject }));
  };

  const evalJs = async (expression) => {
    const res = await send('Runtime.evaluate', {
      expression,
      returnByValue: true,
      awaitPromise: true,
    });
    if (res.exceptionDetails) {
      throw new Error(res.exceptionDetails.text || 'JS eval error');
    }
    return res.result?.value;
  };

  await send('Page.enable');
  await send('Runtime.enable');
  await send('Log.enable');

  const auditExpression = `((cfg) => {
    function parseRgba(str) {
      if (!str || str === 'transparent') return { r: 0, g: 0, b: 0, a: 0 };
      const m = str.match(/rgba?\\((\\d+(?:\\.\\d+)?),\\s*(\\d+(?:\\.\\d+)?),\\s*(\\d+(?:\\.\\d+)?)(?:,\\s*(\\d+(?:\\.\\d+)?))?\\)/);
      if (!m) return { r: 0, g: 0, b: 0, a: 0 };
      return { r: +m[1], g: +m[2], b: +m[3], a: m[4] === undefined ? 1 : +m[4] };
    }

    function relLum(c) {
      const ch = [c.r, c.g, c.b].map(v => {
        const s = v / 255;
        return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
      });
      return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2];
    }

    function contrast(c1, c2) {
      const l1 = relLum(c1);
      const l2 = relLum(c2);
      return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
    }

    function rgbToHsl(c) {
      const r = c.r / 255, g = c.g / 255, b = c.b / 255;
      const max = Math.max(r, g, b), min = Math.min(r, g, b);
      const l = (max + min) / 2;
      if (max === min) return { h: 0, s: 0, l };
      const d = max - min;
      const s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
      return { h: 0, s, l };
    }

    function effectiveBg(el) {
      let cur = el;
      while (cur && cur.nodeType === 1) {
        const bg = parseRgba(getComputedStyle(cur).backgroundColor);
        if (bg.a >= 0.85) return bg;
        cur = cur.parentElement;
      }
      return parseRgba(getComputedStyle(document.body).backgroundColor);
    }

    function isVisible(el) {
      const cs = getComputedStyle(el);
      if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) return false;
      const r = el.getBoundingClientRect();
      return r.width > 0 && r.height > 0;
    }

    const checks = [];
    const addCheck = (id, pass, detail) => checks.push({ id, pass, detail });

    // 1. 横スクロール禁止
    const sw = document.documentElement.scrollWidth;
    const cw = document.documentElement.clientWidth;
    addCheck('no_horizontal_overflow', sw <= cw, { scrollWidth: sw, clientWidth: cw });

    // 2. 要素見切れ禁止
    const clipped = [];
    document.querySelectorAll('button, input, textarea, a, [data-ui-role], .ui-panel, .ui-panel-row, .ui-choice, .ui-seg-meter').forEach(el => {
      if (!isVisible(el)) return;
      const r = el.getBoundingClientRect();
      if (r.right > window.innerWidth + 0.5 || r.left < -0.5) {
        clipped.push({ tag: el.tagName, role: el.dataset.uiRole || '', cls: String(el.className || '').slice(0, 40), left: Math.round(r.left), right: Math.round(r.right), vw: window.innerWidth });
      }
    });
    addCheck('no_clipped_elements', clipped.length === 0, { clippedCount: clipped.length, sample: clipped.slice(0, 5) });

    // 3. 夜間低輝度（地の輝度）
    const bodyBg = parseRgba(getComputedStyle(document.body).backgroundColor);
    const bodyLum = Number(relLum(bodyBg).toFixed(4));
    addCheck('dark_ground_luminance', bodyLum <= cfg.rules.maxBodyLuminance, { bodyBg: getComputedStyle(document.body).backgroundColor, luminance: bodyLum, maxAllowed: cfg.rules.maxBodyLuminance });

    // 4. 眩しい純白面・純白文字・過剰差し色・ガラス/過度丸角の検査
    const lightSurfaces = [];
    const glareText = [];
    const glassOrRound = [];
    const lowContrast = [];
    let accentArea = 0;
    const viewportArea = window.innerWidth * window.innerHeight;

    document.querySelectorAll('body *').forEach(el => {
      if (!isVisible(el)) return;
      const cs = getComputedStyle(el);
      const r = el.getBoundingClientRect();
      const area = r.width * r.height;
      const bg = parseRgba(cs.backgroundColor);

      if (bg.a >= 0.5 && area >= 2000) {
        const bgLum = relLum(bg);
        if (bgLum > cfg.rules.maxLightSurfaceLuminance) {
          lightSurfaces.push({ tag: el.tagName, cls: String(el.className || '').slice(0, 40), bg: cs.backgroundColor, lum: Number(bgLum.toFixed(3)), area: Math.round(area) });
        }
        const hsl = rgbToHsl(bg);
        if (hsl.s > 0.35 && hsl.l > 0.35) {
          accentArea += area;
        }
      }

      const bf = cs.backdropFilter || cs.webkitBackdropFilter || 'none';
      if (bf && bf !== 'none' && bf.includes('blur')) {
        glassOrRound.push({ tag: el.tagName, cls: String(el.className || '').slice(0, 40), reason: 'backdrop-filter: ' + bf });
      }

      const rad = parseFloat(cs.borderTopLeftRadius) || 0;
      if (area >= 4000 && rad > cfg.rules.maxPanelRadiusPx) {
        glassOrRound.push({ tag: el.tagName, cls: String(el.className || '').slice(0, 40), reason: 'border-radius: ' + rad + 'px' });
      }

      // 直接テキストを持つ要素の文字輝度とコントラスト
      const hasDirectText = Array.from(el.childNodes).some(n => n.nodeType === 3 && n.textContent.trim().length > 0);
      if (hasDirectText) {
        const fg = parseRgba(cs.color);
        const fgLum = relLum(fg);
        if (fgLum > cfg.rules.maxTextLuminance) {
          glareText.push({ tag: el.tagName, color: cs.color, lum: Number(fgLum.toFixed(3)), text: el.textContent.trim().slice(0, 24) });
        }
        // 主要テキストのコントラスト検査（14px以上、または主情報・選択肢・ボタン）
        const fsPx = parseFloat(cs.fontSize) || 0;
        const isImportant = fsPx >= 14 || el.matches('button, [data-ui-role], .ui-choice__label, .ui-prose p');
        if (isImportant) {
          const eff = effectiveBg(el);
          const cr = contrast(fg, eff);
          if (cr < cfg.rules.minContrastRatio) {
            lowContrast.push({ tag: el.tagName, ratio: Number(cr.toFixed(2)), fg: cs.color, bg: 'rgb(' + eff.r + ',' + eff.g + ',' + eff.b + ')', text: el.textContent.trim().slice(0, 24) });
          }
        }
      }
    });

    addCheck('no_glaring_pure_white_surface', lightSurfaces.length === 0, { count: lightSurfaces.length, sample: lightSurfaces.slice(0, 4) });
    addCheck('no_glaring_pure_white_text', glareText.length === 0, { count: glareText.length, sample: glareText.slice(0, 4) });
    addCheck('readable_contrast', lowContrast.length === 0, { minRequired: cfg.rules.minContrastRatio, count: lowContrast.length, sample: lowContrast.slice(0, 4) });
    const accentRatio = Number((accentArea / viewportArea).toFixed(4));
    addCheck('accent_restraint', accentRatio <= cfg.rules.maxAccentAreaRatio, { accentAreaRatio: accentRatio, maxAllowed: cfg.rules.maxAccentAreaRatio });
    addCheck('flat_matte_geometry', glassOrRound.length === 0, { count: glassOrRound.length, sample: glassOrRound.slice(0, 4) });

    // 5. 主情報のサイズ階層
    const bodyFontPx = parseFloat(getComputedStyle(document.body).fontSize) || 16;
    const primaryEls = Array.from(document.querySelectorAll('[data-ui-role="primary"]')).filter(isVisible);
    let maxPrimaryFont = 0;
    primaryEls.forEach(el => {
      const f = parseFloat(getComputedStyle(el).fontSize) || 0;
      if (f > maxPrimaryFont) maxPrimaryFont = f;
      el.querySelectorAll('*').forEach(child => {
        if (!isVisible(child)) return;
        const cf = parseFloat(getComputedStyle(child).fontSize) || 0;
        if (cf > maxPrimaryFont) maxPrimaryFont = cf;
      });
    });
    const scaleRatio = Number((maxPrimaryFont / bodyFontPx).toFixed(2));
    addCheck(
      'primary_visual_hierarchy',
      primaryEls.length > 0 && scaleRatio >= cfg.rules.minHeroToBodyScale,
      { primaryCount: primaryEls.length, maxPrimaryFontPx: maxPrimaryFont, bodyFontPx, ratio: scaleRatio, minRequired: cfg.rules.minHeroToBodyScale }
    );

    // 6. 比較数値の軸揃えと tabular-nums
    const axisGroups = Array.from(document.querySelectorAll('[data-ui-axis-group]')).filter(isVisible);
    const axisIssues = [];
    axisGroups.forEach(group => {
      const items = Array.from(group.querySelectorAll('[data-ui-align="numeric-axis"]')).filter(isVisible);
      if (items.length < 2) return;
      const rights = [];
      items.forEach(item => {
        const cs = getComputedStyle(item);
        const fvn = cs.fontVariantNumeric || '';
        if (!fvn.includes('tabular-nums')) {
          axisIssues.push({ group: group.dataset.uiAxisGroup, reason: 'missing tabular-nums', text: item.textContent.trim().slice(0, 20) });
        }
        rights.push(item.getBoundingClientRect().right);
      });
      const spread = Math.max(...rights) - Math.min(...rights);
      if (spread > cfg.rules.numericAxisTolerancePx) {
        axisIssues.push({ group: group.dataset.uiAxisGroup, reason: 'right-edge misalignment', spreadPx: Number(spread.toFixed(1)), maxAllowedPx: cfg.rules.numericAxisTolerancePx });
      }
    });
    addCheck('tabular_numerals_aligned', axisIssues.length === 0, { groupCount: axisGroups.length, issues: axisIssues });

    // 7. モード別レイアウト検証
    if (cfg.mode === 'glance') {
      const foldTargets = Array.from(document.querySelectorAll('[data-ui-role="primary"], [data-ui-role="above-fold"]')).filter(isVisible);
      const belowFold = foldTargets.map(el => {
        const r = el.getBoundingClientRect();
        return { role: el.dataset.uiRole, bottom: Math.round(r.bottom), viewportHeight: window.innerHeight };
      }).filter(x => x.bottom > window.innerHeight + 1);
      addCheck('glance_primary_above_fold', foldTargets.length > 0 && belowFold.length === 0, { checkedCount: foldTargets.length, belowFold });
    } else if (cfg.mode === 'work') {
      const wp = document.querySelector('[data-ui-role="work-primary"]');
      const wr = document.querySelector('[data-ui-role="work-reference"]');
      const isWide = window.innerWidth >= cfg.rules.wideMinWidth;
      if (isWide) {
        if (!wp || !wr || !isVisible(wp) || !isVisible(wr)) {
          addCheck('work_side_by_side', false, { reason: 'work-primary or work-reference missing/hidden' });
        } else {
          const rp = wp.getBoundingClientRect();
          const rr = wr.getBoundingClientRect();
          const leftPane = rp.left <= rr.left ? rp : rr;
          const rightPane = rp.left <= rr.left ? rr : rp;
          const nonOverlapping = leftPane.right <= rightPane.left + 1;
          const bothInInitialView = rp.top < window.innerHeight && rr.top < window.innerHeight;
          const bothWideEnough = (rp.width / window.innerWidth) >= 0.28 && (rr.width / window.innerWidth) >= 0.28;
          const verticallyAlignedRow = Math.abs(rp.top - rr.top) < 120;
          addCheck('work_side_by_side', nonOverlapping && bothInInitialView && bothWideEnough && verticallyAlignedRow, {
            primaryRect: { left: Math.round(rp.left), right: Math.round(rp.right), top: Math.round(rp.top), width: Math.round(rp.width) },
            referenceRect: { left: Math.round(rr.left), right: Math.round(rr.right), top: Math.round(rr.top), width: Math.round(rr.width) },
            nonOverlapping, bothInInitialView, bothWideEnough, verticallyAlignedRow
          });
        }
      }
      const actions = Array.from(document.querySelectorAll('[data-ui-role="primary-action"]')).filter(isVisible);
      const actionsOk = actions.length > 0 && actions.every(el => {
        const r = el.getBoundingClientRect();
        return r.left >= 0 && r.right <= window.innerWidth + 0.5 && r.top < window.innerHeight;
      });
      addCheck('work_primary_action_visible', actionsOk, { count: actions.length });
    }

    return {
      viewport: { width: window.innerWidth, height: window.innerHeight },
      scrollHeight: document.documentElement.scrollHeight,
      checks,
      passed: checks.every(c => c.pass),
      failedIds: checks.filter(c => !c.pass).map(c => c.id),
    };
  })(${JSON.stringify({ mode, rules })})`;

  for (const vp of viewports) {
    const startErrCount = consoleErrors.length;
    await send('Emulation.setDeviceMetricsOverride', {
      width: vp.width,
      height: vp.height,
      deviceScaleFactor: 1,
      mobile: vp.width <= 500,
    });
    await send('Page.navigate', { url: pageUrl });
    await new Promise((r) => setTimeout(r, 550));
    await evalJs('document.fonts ? document.fonts.ready.then(() => true) : true');
    await new Promise((r) => setTimeout(r, 150));

    const report = await evalJs(auditExpression);
    const vpErrors = consoleErrors.slice(startErrCount);
    report.checks.unshift({
      id: 'no_console_errors',
      pass: vpErrors.length === 0,
      detail: { errors: vpErrors },
    });
    if (vpErrors.length > 0) {
      report.passed = false;
      report.failedIds.unshift('no_console_errors');
    }

    let shotPath = null;
    if (shotsDir) {
      const shot = await send('Page.captureScreenshot', { format: 'png' });
      const safeName = `${spec.name || 'ui'}-${vp.name}-${vp.width}x${vp.height}.png`.replace(/[^a-zA-Z0-9._-]/g, '_');
      shotPath = path.join(shotsDir, safeName);
      fs.writeFileSync(shotPath, Buffer.from(shot.data, 'base64'));
    }

    if (!report.passed) allPassed = false;
    viewportReports.push({ name: vp.name, shotPath, ...report });
  }
} finally {
  if (ws) ws.close();
  chrome.kill('SIGTERM');
  server.close();
  await new Promise((r) => setTimeout(r, 250));
  try { fs.rmSync(userDataDir, { recursive: true, force: true }); } catch {}
}

const summary = {
  spec: spec.name || path.basename(specPath),
  mode,
  html: htmlPath,
  passed: allPassed,
  failedRules: [...new Set(viewportReports.flatMap((v) => v.failedIds))],
  viewports: viewportReports,
};

console.log(JSON.stringify(summary, null, 2));
process.exit(allPassed ? 0 : 1);
