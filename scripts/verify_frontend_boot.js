// scripts/verify_frontend_boot.js
//
// AR03-FE-P0 前端首屏冒烟门禁（P0-1 / P0-2 / P0-13）
//
// 目的：拦住「顶层同步异常导致后续全部顶层语句中止」这一类回归。
// 背景：AR03 实机验收（AR03-RT-ACC）证明服务端链路通，但主控用只读无头浏览器
//   实测发现首屏存在未捕获的顶层同步异常（static/app.js:942 引用不存在的
//   #gachaMultiBtn），导致 L942 之后的**全部**顶层语句中止 →
//   `var` 声明提升但赋值不执行 → _drawnCardActionsCache 保持 undefined →
//   renderDrawnCard 抛 TypeError → 被 drawGacha 的 try/catch 吞掉 →
//   抽卡卡片根本渲染不出来。
//
// 本脚本的判定（全部机械、无人值守）：
//   1. 打开首页后 pageerror 数 = 0
//   2. console.error 数 = 0
//   3. #taskGrid 有真实内容（长度 > 500 且不含「加载中...」）
//   4. #statDraws 文本 ≠ '0'
//   5. 点击 #gachaBtn 后 .drawn-card 数量 ≥ 1、#gachaResult 长度 > 1000
//
// 用法：
//   node scripts/verify_frontend_boot.js
//   node scripts/verify_frontend_boot.js --base-url http://127.0.0.1:5000
//
// 退出码：0 = 全部通过；1 = 有失败项（逐条打印）。
//
// 设计约束（红线）：
//   - **不**连接生产数据库：**默认**用只读静态服务器 + 全部 /api/* mock 成
//     合成响应（与主控探针同法）。只有显式传 --base-url 才打真实服务。
//   - 不写 src/notes/** / data/** / config/config.json。
//   - 不改任何仓库文件。

'use strict';

const http = require('http');
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright-core');

const ROOT = path.resolve(__dirname, '..');
const PORT = 0; // 0 = 随机空闲端口

// ---------------------------------------------------------------------------
// 参数
// ---------------------------------------------------------------------------
const argv = process.argv.slice(2);
function argValue(name) {
  const i = argv.indexOf(name);
  return (i >= 0 && argv[i + 1]) ? argv[i + 1] : null;
}
const REAL_BASE_URL = argValue('--base-url');
const USE_REAL = !!REAL_BASE_URL;

// ---------------------------------------------------------------------------
// 静态文件服务器（只读）+ /api/* 合成 mock
// ---------------------------------------------------------------------------
const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.ico': 'image/x-icon',
  '.woff2': 'font/woff2',
};

function json(res, obj, status) {
  const body = JSON.stringify(obj);
  res.writeHead(status || 200, {
    'Content-Type': 'application/json; charset=utf-8',
    'Content-Length': Buffer.byteLength(body),
  });
  res.end(body);
}

// 合成响应：只保证前端「有数据可渲染」，不触任何真实存储。
function mockApi(urlPath) {
  if (urlPath === '/api/tasks') {
    return [{
      id: 1, name: '合成任务 A', category: 'study', task_type: 'normal',
      description: '', completed: 0, estimated_time: 25, draw_count_today: 0,
      is_unlocked: 1, prerequisite_ids: [], tags: [], created_at: '2026-01-01T00:00:00',
    }, {
      id: 2, name: '合成任务 B', category: 'study', task_type: 'normal',
      description: '', completed: 0, estimated_time: 30, draw_count_today: 0,
      is_unlocked: 1, prerequisite_ids: [], tags: [], created_at: '2026-01-01T00:00:00',
    }];
  }
  if (urlPath === '/api/tags') {
    return [{ id: 1, name: '合成标签', task_count: 2 }];
  }
  if (urlPath === '/api/gacha/pools') {
    return [
      { id: 'fragment', name: '碎片卡池', description: '0-15分钟' },
      { id: 'tomato', name: '番茄卡池', description: '15-45分钟' },
      { id: 'marathon', name: '马拉松卡池', description: '45+分钟' },
    ];
  }
  if (urlPath === '/api/gacha/statistics') {
    return {
      total_draws: 7, accepted: 3, rejected: 1, acceptance_rate: 0.42,
      by_pool: [{ pool_name: 'fragment', cnt: 7 }], reject_reasons: [],
    };
  }
  if (urlPath === '/api/gacha/draw') {
    return {
      task: {
        id: 101, name: '合成抽出的卡', category: 'study', task_type: 'normal',
        description: '', estimated_time: 25, draw_count_today: 0,
        is_unlocked: 1, prerequisite_ids: [], tags: [],
      },
      pool: 'fragment',
    };
  }
  if (urlPath === '/api/state/questions') {
    return { questions: [{ id: 'cognitive', q: '今天脑子转得动吗？', reverse: false, weight: 1 }] };
  }
  if (urlPath === '/api/state/sleep') { return []; }
  if (urlPath === '/api/state/weekly-energy') { return []; }
  if (urlPath === '/api/timer/active') { return null; }
  if (urlPath === '/api/config') {
    return {
      port: 5000, host: '127.0.0.1', model: 'gpt-4o-mini',
      notes_directory: 'src/notes/vault', has_openai_key: false, has_claude_key: false,
      api_base: 'https://api.openai.com/v1', vault_enabled: true,
    };
  }
  if (urlPath === '/api/knowledge/notes') { return []; }
  if (urlPath === '/api/agent-policy/status') {
    return { initialized: false, reason: 'latest_json_absent', status: 'missing', version: null };
  }
  if (urlPath === '/api/discard/pile') { return []; }
  if (urlPath === '/api/schedule/slots') { return []; }
  if (urlPath === '/api/gacha/pools/detail') { return { fragment: { name: '碎片卡池', tasks: [] } }; }
  if (urlPath === '/api/task-feedback') { return { saved: true, id: 1 }; }
  if (urlPath === '/api/tasks/1/feedback') { return { feedback_recorded: true }; }
  return {};
}

function startStaticServer() {
  const server = http.createServer((req, res) => {
    const urlPath = decodeURIComponent(req.url.split('?')[0]);

    if (urlPath.startsWith('/api/')) {
      // task-feedback 接受任意 POST（不校验 body），其余按 GET 语义
      json(res, mockApi(urlPath), 200);
      return;
    }

    let rel = urlPath === '/' ? '/src/index.html' : urlPath;
    if (rel.startsWith('/static/')) { rel = rel.replace(/^\/static\//, '/static/'); }
    const abs = path.join(ROOT, rel);
    // 防目录穿越
    if (!abs.startsWith(ROOT)) { res.writeHead(403); res.end('forbidden'); return; }

    fs.readFile(abs, (err, buf) => {
      if (err) { res.writeHead(404); res.end('not found'); return; }
      const ext = path.extname(abs).toLowerCase();
      res.writeHead(200, {
        'Content-Type': MIME[ext] || 'application/octet-stream',
        'Content-Length': buf.length,
        'Cache-Control': 'no-store',
      });
      res.end(buf);
    });
  });
  return new Promise((resolve) => {
    server.listen(PORT, '127.0.0.1', () => resolve(server));
  });
}

// ---------------------------------------------------------------------------
// 判定
// ---------------------------------------------------------------------------
const results = [];
function check(id, ok, detail) {
  results.push({ id, ok, detail });
  console.log((ok ? '  PASS  ' : '  FAIL  ') + id + ' — ' + detail);
}

function findChromium() {
  const envPath = process.env.SAL_E2E_CHROMIUM || process.env.PLAYWRIGHT_CHROMIUM;
  const candidates = [];
  if (envPath) { candidates.push(envPath); }
  const base = path.join(process.env.LOCALAPPDATA || '', 'ms-playwright');
  try {
    fs.readdirSync(base).filter((d) => d.startsWith('chromium')).forEach((d) => {
      candidates.push(path.join(base, d, 'chrome-win64', 'chrome.exe'));
      candidates.push(path.join(base, d, 'chrome-win', 'chrome.exe'));
      candidates.push(path.join(base, d, 'chrome-linux', 'chrome'));
    });
  } catch (e) { /* 目录不存在则走内置解析 */ }
  for (const c of candidates) { if (c && fs.existsSync(c)) { return c; } }
  return null;
}

async function main() {
  let server = null;
  let baseUrl = REAL_BASE_URL;
  if (!USE_REAL) {
    server = await startStaticServer();
    const addr = server.address();
    baseUrl = 'http://127.0.0.1:' + addr.port;
    console.log('[boot-smoke] 只读静态服务器 + /api/* 合成 mock：' + baseUrl);
  } else {
    console.log('[boot-smoke] 真实服务：' + baseUrl);
  }

  const exec = findChromium();
  const launchOptions = { headless: true, args: ['--no-sandbox', '--disable-dev-shm-usage'] };
  if (exec) { launchOptions.executablePath = exec; console.log('[boot-smoke] chromium: ' + exec); }
  else { console.log('[boot-smoke] 未找到本地 chromium，使用 playwright 内置解析'); }

  const browser = await chromium.launch(launchOptions);
  const context = await browser.newContext();
  const page = await context.newPage();

  const pageErrors = [];
  const consoleErrors = [];
  page.on('pageerror', (e) => { pageErrors.push(String(e && e.message ? e.message : e)); });
  page.on('console', (m) => { if (m.type() === 'error') { consoleErrors.push(m.text()); } });

  try {
    await page.goto(baseUrl + '/', { waitUntil: 'domcontentloaded', timeout: 30000 });
    // 给顶层脚本 + 首屏异步加载留时间
    await page.waitForTimeout(3000);

    // --- P0-1 / P0-2 ---
    check('P0-1 pageerror=0', pageErrors.length === 0,
      pageErrors.length === 0 ? '0 个未捕获异常'
        : pageErrors.length + ' 个: ' + pageErrors.slice(0, 3).join(' | '));
    check('P0-2 console.error=0', consoleErrors.length === 0,
      consoleErrors.length === 0 ? '0 条 console.error'
        : consoleErrors.length + ' 条: ' + consoleErrors.slice(0, 3).join(' | '));

    // --- P0-3 任务列表有真实内容 ---
    const taskGrid = await page.evaluate(() => {
      const el = document.getElementById('taskGrid');
      return el ? (el.innerHTML || '') : '';
    });
    check('P0-3 taskGrid 有真实内容',
      taskGrid.length > 500 && taskGrid.indexOf('加载中') === -1,
      'len=' + taskGrid.length + ' 含「加载中...」=' + (taskGrid.indexOf('加载中') !== -1));

    // --- P0-4 今日已抽张数非 0 ---
    const statDraws = await page.evaluate(() => {
      const el = document.getElementById('statDraws');
      return el ? (el.textContent || '').trim() : '';
    });
    check('P0-4 statDraws ≠ 0', statDraws !== '' && statDraws !== '0',
      'statDraws="' + statDraws + '"');

    // --- P0-5 抽卡后卡片真的渲染出来 ---
    const btn = await page.$('#gachaBtn');
    if (btn) {
      await btn.click();
      await page.waitForTimeout(2500);
    }
    const drawState = await page.evaluate(() => {
      const cards = document.querySelectorAll('.drawn-card').length;
      const result = document.getElementById('gachaResult');
      const toastEls = document.querySelectorAll('.toast, .toast-container .toast, [class*="toast"]');
      const toasts = [];
      toastEls.forEach((t) => {
        const txt = (t.textContent || '').trim();
        if (txt) { toasts.push(txt); }
      });
      return { cards, resultLen: result ? (result.innerHTML || '').length : 0, toasts };
    });
    check('P0-5 抽卡后卡片渲染出来',
      drawState.cards >= 1 && drawState.resultLen > 1000 && drawState.toasts.length === 0,
      'drawn-card=' + drawState.cards + ' gachaResult.len=' + drawState.resultLen +
      ' toast=' + (drawState.toasts.length ? JSON.stringify(drawState.toasts.slice(0, 3)) : '0'));
  } finally {
    await context.close();
    await browser.close();
    if (server) { await new Promise((r) => server.close(r)); }
  }

  console.log('');
  const failed = results.filter((r) => !r.ok);
  if (failed.length === 0) {
    console.log('[boot-smoke] 全部通过（' + results.length + '/' + results.length + '）');
    process.exit(0);
  }
  console.log('[boot-smoke] 失败 ' + failed.length + '/' + results.length + ' 项：' +
    failed.map((f) => f.id).join(', '));
  process.exit(1);
}

main().catch((e) => {
  console.error('[boot-smoke] 门禁自身异常：' + (e && e.stack ? e.stack : e));
  process.exit(1);
});
