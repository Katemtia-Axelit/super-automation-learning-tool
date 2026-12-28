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

// ---------------------------------------------------------------------------
// 请求记录（合成计数断言用；全部在内存里，不落盘）
// ---------------------------------------------------------------------------
// `feedback` 存 POST /api/task-feedback 的解析后 body；
// `posts` 记录每一次 POST/PUT 的方法 + 路径（用于「未选理由零写入」这类断言）。
const records = {
  draws: 0,
  replaces: 0,
  cares: 0,
  timerStarts: 0,
  timerCompletes: 0,
  timerCompleteBodies: [],
  feedback: [],
  posts: [],
  taskWrites: [],
  sleepWrites: [],
  taskFeedbackCompletions: [],
  restores: [],
  discardPileGets: 0,
  legacyDiscardPileGets: 0,
  missing: [],
};

// 合成开关：`/__mode?free=1` 让下一次抽卡返回一张可派发的自由卡。
const FLAGS = { free: false, tagged: false, variant: null, delayTasksOnce: false, discarded: false, includeDrawn: false };
// PUT /api/tasks/<id> 的名称覆盖（模拟服务端已保存编辑）。
const TASK_NAME_OVERRIDES = {};
let releaseDelayedTasks = null;

function resetRecords() {
  records.draws = 0;
  records.replaces = 0;
  records.cares = 0;
  records.timerStarts = 0;
  records.timerCompletes = 0;
  records.timerCompleteBodies.length = 0;
  records.feedback.length = 0;
  records.posts.length = 0;
  records.taskWrites.length = 0;
  records.sleepWrites.length = 0;
  records.taskFeedbackCompletions.length = 0;
  records.restores.length = 0;
  records.discardPileGets = 0;
  records.legacyDiscardPileGets = 0;
  records.missing.length = 0;
}

function syntheticTask(id, overrides) {
  const base = {
    id: id, name: '合成任务 ' + id, category: 'study', task_type: 'standard',
    description: '', completed: 0, estimated_time: 25, draw_count_today: 0,
    is_unlocked: 1, prerequisite_ids: [], tags: [], created_at: '2026-01-01T00:00:00',
  };
  return Object.assign(base, overrides || {});
}

function syntheticFreeCard() {
  return syntheticTask(101, {
    name: '合成自由卡', task_type: 'free', estimated_time: 25,
    free_card_dispatchable: true, effective_minutes: 25,
  });
}

// 合成响应：只保证前端「有数据可渲染」，不触任何真实存储。
function mockApi(urlPath, method, body) {
  const isWrite = method === 'POST' || method === 'PUT' || method === 'DELETE';
  if (urlPath === '/api/tasks') {
    if (isWrite) {
      records.taskWrites.push({ method: method, body: body });
      return syntheticTask(body && body.id ? body.id : 501, body || {});
    }
    if (FLAGS.variant === 'old') return [syntheticTask(1, { name: '旧快照任务' })];
    if (FLAGS.variant === 'new') return [syntheticTask(2, { name: '新快照任务' })];
    if (FLAGS.tagged) {
      // FE-4 场景：任务 1 带标签，任务 2 不带 ⇒ 标签筛选可区分。
      return [
        syntheticTask(1, { name: TASK_NAME_OVERRIDES[1] || '合成任务 1', tags: ['合成标签'] }),
        syntheticTask(2, { name: '合成任务 2' }),
      ];
    }
    const baseTasks = [
      syntheticTask(1, { name: TASK_NAME_OVERRIDES[1] || '合成任务 1' }),
      syntheticTask(2, { name: '合成任务 2' }),
    ];
    if (FLAGS.includeDrawn) {
      baseTasks.push(syntheticTask(101, { name: '合成抽出的卡', category: 'study' }));
    }
    return baseTasks;
  }
  if (/^\/api\/tasks\/\d+$/.test(urlPath) && isWrite) {
    records.taskWrites.push({ method: method, body: body, path: urlPath });
    if (body && body.name) {
      TASK_NAME_OVERRIDES[urlPath.split('/').pop()] = body.name;
    }
    return { ok: true };
  }
  if (/^\/api\/tasks\/\d+\/(complete|move-to-discard|skip|refuse)$/.test(urlPath)) {
    return { ok: true, unlocked_tasks: [] };
  }
  if (/^\/api\/tasks\/\d+\/feedback$/.test(urlPath)) {
    if (method === 'POST') {
      records.taskFeedbackCompletions.push({ path: urlPath, body: body || {} });
    }
    return { feedback_recorded: true };
  }
  if (urlPath === '/api/state/sleep') {
    if (method === 'POST') {
      records.sleepWrites.push(body || {});
      return { bed_time: (body && body.bed_time) || '', sleep_early_streak: 3 };
    }
    // 合成一条今日记录（面板必须有可渲染内容）。
    const today = new Date().toISOString().slice(0, 10);
    return [{ date: today, bed_time: '22:45', sleep_early_streak: 2, status: 'on_time' }];
  }
  if (urlPath === '/api/timer/start') {
    records.timerStarts += 1;
    return {
      session_id: 777,
      task_id: body && body.task_id,
      started_at: new Date().toISOString(),
      planned_minutes: body && body.planned_minutes,
    };
  }
  if (urlPath === '/api/timer/complete') {
    records.timerCompletes += 1;
    records.timerCompleteBodies.push(body || {});
    return { ok: true };
  }
  if (urlPath === '/api/timer/pause' || urlPath === '/api/timer/resume') {
    return { ok: true, paused_seconds: 0 };
  }
  if (urlPath === '/api/gacha/replace') {
    records.replaces += 1;
    return { task: syntheticTask(202, { name: '合成换来的卡' }), pool: 'fragment', can_replace: true };
  }
  if (urlPath === '/api/gacha/free-card/suggestion') {
    return { suggestion: { activity: '看 20 分钟纪录片', category: 'entertainment' } };
  }
  if (urlPath === '/api/tags') {
    if (FLAGS.tagged) {
      return [
        { id: 1, name: '合成标签', task_count: 1 },
        { id: 2, name: '另一标签', task_count: 0 },
      ];
    }
    return [{ id: 1, name: '合成标签', task_count: 2 }];
  }
  if (urlPath === '/api/gacha/pools') {
    return [
      { id: 'fragment', name: '碎片卡池', description: '0-15分钟' },
      { id: 'tomato', name: '番茄卡池', description: '15-45分钟' },
      { id: 'deep', name: '深度卡池', description: '45分钟以上' },
    ];
  }
  if (urlPath === '/api/gacha/statistics') {
    return {
      total_draws: 7,
      accepted: 3,
      rejections: 1,
      acceptance_rate: 42.9,
      by_pool: [{ pool_name: 'fragment', cnt: 7 }],
      reject_reasons: [],
      outcome_stats: {
        study: { completed: 2, interrupted: 1, total: 3 },
        entertainment: { completed: 1, interrupted: 1, total: 2 },
        unclassified: { completed: 0, interrupted: 0, total: 0 },
      },
    };
  }
  if (urlPath === '/api/gacha/draw') {
    records.draws += 1;
    records.posts.push({ method: method, path: urlPath });
    if (FLAGS.free) {
      FLAGS.free = false;
      return { task: syntheticFreeCard(), pool: 'fragment', can_replace: true };
    }
    return {
      task: syntheticTask(101, { name: '合成抽出的卡' }),
      pool: 'fragment',
      can_replace: true,
    };
  }
  if (urlPath === '/api/state/questions') {
    return { questions: [{ id: 'cognitive', q: '今天脑子转得动吗？', reverse: false, weight: 1 }] };
  }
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
  if (urlPath === '/api/agent-policy/context') {
    return {
      generated_at: '2026-12-29T00:00:00',
      days: 7,
      empty: true,
      completeness: 'empty',
      sources: ['policy_status'],
      privacy_notice: 'synthetic context',
      policy: { initialized: false, version: null, status: 'missing', reason: 'latest_json_absent', history_versions: [] },
      all_time_summary: { total_draws: 0, total_accepted: 0, total_rejections: 0, m05_anomaly_count: 0, m05_feedback_count: 0 },
      recent_events: { rejections: [], anomalies: [], m05_feedback: [], task_feedback_events: [] },
      guidance: '当前尚无真实历史事件记录。请向用户询问他的目标与真实处境，不得虚构或编造历史数据。',
    };
  }
  if (urlPath === '/api/agent-policy/rollback-info') {
    return {
      ok: true,
      current: { initialized: false, version: null, status: 'missing', reason: 'latest_json_absent' },
      lock: { locked: false, age_seconds: null, detail: '无发布锁' },
      rollback_candidates: [],
      all_versions: [],
      auto_rollback: false,
    };
  }
  if (urlPath === '/api/agent-policy/preview' && method === 'POST') {
    return {
      ok: true,
      operation: 'preview',
      proposal_sha256: 'synthetic-sha256',
      proposed_version: (body && body.version) || '2026-12-29.1',
      current_version: null,
      effect_summary: (body && body.effect_summary) || '合成预览效果',
      expected_change: {},
      weight_changes: [],
      warnings: [],
      authorized: false,
    };
  }
  if (urlPath === '/api/gacha/anomalies') {
    return { days: 7, anomalies: [], statistics: { total_anomalies: 0 } };
  }
  if (urlPath === '/api/gacha/m05-feedback' && method === 'POST') {
    return { saved: true, id: 1 };
  }
  if (urlPath === '/api/discard/pile') {
    records.legacyDiscardPileGets += 1;
    return [];
  }
  if (urlPath === '/api/discard-pile') {
    records.discardPileGets += 1;
    if (FLAGS.discarded) {
      return [syntheticTask(301, { name: '合成弃牌任务', in_discard_pile: 1, repeat_type: 'daily' })];
    }
    return [];
  }
  if (/^\/api\/discard-pile\/\d+\/restore$/.test(urlPath) && method === 'POST') {
    records.restores.push(urlPath);
    FLAGS.discarded = false;
    return { restored: true, task_id: parseInt(urlPath.split('/')[3], 10) };
  }
  if (urlPath === '/api/schedule/slots') { return []; }
  if (urlPath === '/api/gacha/pools/detail') {
    return {
      fragment: { name: '碎片卡池', time_range: '0-15分钟', min: 0, max: 15, tasks: [] },
      tomato: { name: '番茄卡池', time_range: '15-45分钟', min: 15, max: 45, tasks: [] },
      deep: { name: '深度卡池', time_range: '45分钟以上', min: 45, max: 999, tasks: [] },
    };
  }
  if (urlPath === '/api/task-feedback') {
    if (method === 'POST') { records.feedback.push(body || {}); }
    return { saved: true, id: 1 };
  }
  return {};
}

function readBody(req) {
  return new Promise((resolve) => {
    let raw = '';
    req.on('data', (chunk) => { raw += chunk; });
    req.on('end', () => {
      try { resolve(raw ? JSON.parse(raw) : null); } catch (e) { resolve(null); }
    });
    req.on('error', () => resolve(null));
  });
}

function startStaticServer() {
  const server = http.createServer(async (req, res) => {
    const urlPath = decodeURIComponent(req.url.split('?')[0]);
    const method = (req.method || 'GET').toUpperCase();

    if (urlPath === '/__mode') {
      // 合成开关：/__mode?free=1 → 下一次抽卡返回可派发的自由卡。
      const q = new URLSearchParams((req.url.split('?')[1] || ''));
      FLAGS.free = q.get('free') === '1';
      if (q.get('tagged') === '1') FLAGS.tagged = true;
      if (q.get('tagged') === '0') FLAGS.tagged = false;
      if (q.get('tasks')) FLAGS.variant = q.get('tasks');
      if (q.get('delayTasks') === '1') FLAGS.delayTasksOnce = true;
      if (q.get('discard') === '1') FLAGS.discarded = true;
      if (q.get('discard') === '0') FLAGS.discarded = false;
      if (q.get('includeDrawn') === '1') FLAGS.includeDrawn = true;
      if (q.get('includeDrawn') === '0') FLAGS.includeDrawn = false;
      json(res, { ok: true, flags: FLAGS }, 200);
      return;
    }

    if (urlPath.startsWith('/api/')) {
      const body = (method === 'POST' || method === 'PUT') ? await readBody(req) : null;
      if (method !== 'GET') {
        records.posts.push({ method: method, path: urlPath });
      }
      const isDelayedTasks = urlPath === '/api/tasks' && method === 'GET' && FLAGS.delayTasksOnce;
      if (isDelayedTasks) FLAGS.delayTasksOnce = false;
      const payload = mockApi(urlPath, method, body);
      if (isDelayedTasks) {
        // 迟到快照：旧响应先挂起，等下一次 /api/tasks 请求到达后才放行。
        await new Promise((resolve) => {
          releaseDelayedTasks = resolve;
          setTimeout(resolve, 5000);
        });
      } else if (urlPath === '/api/tasks' && releaseDelayedTasks) {
        const release = releaseDelayedTasks;
        releaseDelayedTasks = null;
        release();
      }
      json(res, payload, 200);
      return;
    }

    let rel = urlPath === '/' ? '/src/index.html' : urlPath;
    if (urlPath === '/favicon.ico') {
      // 浏览器的自动请求：合成环境里直接给空图标，避免与「应用错误」混淆。
      res.writeHead(204);
      res.end();
      return;
    }
    if (rel.startsWith('/static/')) { rel = rel.replace(/^\/static\//, '/static/'); }
    const abs = path.join(ROOT, rel);
    // 防目录穿越
    if (!abs.startsWith(ROOT)) { res.writeHead(403); res.end('forbidden'); return; }

    fs.readFile(abs, (err, buf) => {
      if (err) { records.missing.push(rel); res.writeHead(404); res.end('not found'); return; }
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
  const failed404 = [];
  page.on('pageerror', (e) => { pageErrors.push(String(e && e.message ? e.message : e)); });
  page.on('console', (m) => {
    if (m.type() === 'error') {
      const loc = m.location ? m.location() : null;
      consoleErrors.push(m.text() + (loc && loc.url ? ' @ ' + loc.url : ''));
    }
  });
  page.on('response', (r) => { if (r.status() === 404) { failed404.push(r.url()); } });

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

    // --- P0-4 今日已抽张数非 0 且统计栏准确渲染学习/娱乐/未分类 ---
    const statsBarState = await page.evaluate(() => {
      const val = (id) => {
        const el = document.getElementById(id);
        return el ? (el.textContent || '').trim() : '';
      };
      return {
        draws: val('statDraws'),
        rate: val('statRate'),
        rejects: val('statRejects'),
        study: val('statOutcomeStudy'),
        entertainment: val('statOutcomeEntertainment'),
        unclassified: val('statOutcomeUnclassified'),
      };
    });
    check('P0-4 statDraws ≠ 0 且统计栏分别展示学习/娱乐/未分类',
      statsBarState.draws !== '' && statsBarState.draws !== '0' &&
      statsBarState.rate === '43%' && statsBarState.rejects === '1' &&
      statsBarState.study.indexOf('2完成/1中断') !== -1 &&
      statsBarState.entertainment.indexOf('1完成/1中断') !== -1 &&
      statsBarState.unclassified.indexOf('0完成/0中断') !== -1,
      JSON.stringify(statsBarState));

    // --- P0-5 抽卡后卡片真的渲染出来 ---
    const btn = await page.$('#gachaBtn');
    let clickError = null;
    if (btn) {
      try {
        await btn.click({ timeout: 8000 });
      } catch (e) {
        // 按钮仍 disabled（例如 owner 未绑定）→ 不吞掉，记为 P0-5 失败证据。
        clickError = String(e && e.message ? e.message.split('\n')[0] : e);
      }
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
      clickError === null && drawState.cards >= 1 && drawState.resultLen > 1000 &&
      drawState.toasts.length === 0,
      'clickError=' + (clickError === null ? 'null' : '"' + clickError + '"') +
      ' drawn-card=' + drawState.cards + ' gachaResult.len=' + drawState.resultLen +
      ' toast=' + (drawState.toasts.length ? JSON.stringify(drawState.toasts.slice(0, 3)) : '0'));

    // P0-5 未渲染 → 后续交互判定没有意义，直接收尾（负向验证时输出仍可读）。
    if (clickError !== null) {
      throw new Error('P0-5 之后的前置条件不成立（#gachaBtn 不可点）：' + clickError);
    }

    // =====================================================================
    // §5.1 deferred 空窗：#gachaBtn 在 owner 就绪前不可点、零抽卡请求
    // =====================================================================
    // 用**独立页面**：把 `static/app.entry.js` 合成替换成空模块（合法 ESM，
    // 不产生 console.error），classic app.js 照常执行 ⇒ 精确复现「classic 已跑、
    // owner 尚未创建」的 deferred 空窗。
    resetRecords();
    const gapPage = await context.newPage();
    const gapPageErrors = [];
    const gapConsoleErrors = [];
    gapPage.on('pageerror', (e) => { gapPageErrors.push(String(e && e.message ? e.message : e)); });
    gapPage.on('console', (m) => { if (m.type() === 'error') { gapConsoleErrors.push(m.text()); } });
    try {
      await gapPage.route('**/static/app.entry.js', (route) => route.fulfill({
        status: 200,
        contentType: 'text/javascript; charset=utf-8',
        body: '// boot-smoke: 合成空模块（阻断 owner 装配，复现 deferred 空窗）\n',
      }));
      await gapPage.goto(baseUrl + '/', { waitUntil: 'domcontentloaded', timeout: 30000 });
      await gapPage.waitForTimeout(1200);

      const gapState = await gapPage.evaluate(() => {
        const btn = document.getElementById('gachaBtn');
        const hint = document.getElementById('gachaBtnLoadingHint');
        const visible = (el) => {
          if (!el) return false;
          const r = el.getBoundingClientRect();
          const cs = window.getComputedStyle(el);
          return r.width > 0 && r.height > 0 && cs.display !== 'none' && cs.visibility !== 'hidden';
        };
        return {
          disabled: !!(btn && btn.disabled),
          ariaDisabled: btn ? btn.getAttribute('aria-disabled') : null,
          hintText: hint ? (hint.textContent || '').trim() : '',
          hintVisible: visible(hint),
          hasOwner: !!window.__gachaOwner,
        };
      });
      check('P1-1 空窗：按钮 disabled + aria-disabled + loading 可见',
        gapState.disabled && gapState.ariaDisabled === 'true' &&
        gapState.hintVisible && gapState.hintText.indexOf('抽卡模块加载中') !== -1 &&
        gapState.hasOwner === false,
        'disabled=' + gapState.disabled + ' aria-disabled=' + gapState.ariaDisabled +
        ' hintVisible=' + gapState.hintVisible + ' hint="' + gapState.hintText +
        '" owner=' + gapState.hasOwner);

      // 空窗期点击：**零**请求（disabled 按钮不派发 click；即便强行 dispatchEvent
      // 也不应有 listener）。
      await gapPage.evaluate(() => {
        const btn = document.getElementById('gachaBtn');
        if (btn) {
          btn.click();
          btn.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
        }
      });
      await gapPage.waitForTimeout(600);
      check('P1-2 空窗：click 不产生 /api/gacha/draw 也不写反馈',
        records.draws === 0 && records.feedback.length === 0 && records.posts.length === 0,
        'draw=' + records.draws + ' feedback=' + records.feedback.length +
        ' posts=' + records.posts.length + ' pageerror=' + gapPageErrors.length +
        ' console.error=' + gapConsoleErrors.length);
    } finally {
      await gapPage.close();
    }

    // =====================================================================
    // §5.1 绑定后：一次真实 click → owner 调用 == 1、mock draw == 1
    // =====================================================================
    // spy 方式：在**页面加载前**包装 addEventListener，把 `#gachaBtn` 的 click
    // handler 包一层计数器 ⇒ 计数的是 owner 那个 handler 的**真实调用次数**
    // （双绑会得到 2；用 isDrawing 之类的状态位是察觉不到双绑的）。
    resetRecords();
    const spyPage = await context.newPage();
    const spyErrors = [];
    spyPage.on('pageerror', (e) => { spyErrors.push(String(e && e.message ? e.message : e)); });
    try {
      await spyPage.addInitScript(() => {
        window.__gachaBtnClickBindings = 0;
        window.__gachaDrawHandlerCalls = 0;
        const orig = EventTarget.prototype.addEventListener;
        EventTarget.prototype.addEventListener = function (type, fn, opts) {
          if (type === 'click' && this && this.id === 'gachaBtn' && typeof fn === 'function') {
            window.__gachaBtnClickBindings += 1;
            const wrapped = function (ev) {
              window.__gachaDrawHandlerCalls += 1;
              return fn.call(this, ev);
            };
            return orig.call(this, type, wrapped, opts);
          }
          return orig.call(this, type, fn, opts);
        };
      });
      await spyPage.goto(baseUrl + '/', { waitUntil: 'domcontentloaded', timeout: 30000 });
      // 等待 owner 装配完成（entry 是 deferred module）。
      await spyPage.waitForFunction(() => !!window.__gachaOwner, null, { timeout: 15000 });
      await spyPage.waitForTimeout(1200);

      const boundState = await spyPage.evaluate(() => {
        const btn = document.getElementById('gachaBtn');
        return {
          bindings: window.__gachaBtnClickBindings,
          disabled: !!(btn && btn.disabled),
          ariaDisabled: btn ? btn.getAttribute('aria-disabled') : null,
          hint: !!document.getElementById('gachaBtnLoadingHint'),
          loadingAttr: btn ? btn.getAttribute('data-loading') : null,
        };
      });
      check('P1-3 绑定后：按钮已启用、loading 已清除、绑定处 == 1',
        boundState.bindings === 1 && boundState.disabled === false &&
        boundState.ariaDisabled === null && boundState.hint === false &&
        boundState.loadingAttr === null,
        'bindings=' + boundState.bindings + ' disabled=' + boundState.disabled +
        ' aria-disabled=' + boundState.ariaDisabled + ' hint=' + boundState.hint +
        ' data-loading=' + boundState.loadingAttr);

      await spyPage.click('#gachaBtn');
      await spyPage.waitForTimeout(2500);
      const clickState = await spyPage.evaluate(() => ({
        calls: window.__gachaDrawHandlerCalls,
        cards: document.querySelectorAll('.drawn-card').length,
        resultLen: (document.getElementById('gachaResult') || {}).innerHTML
          ? document.getElementById('gachaResult').innerHTML.length : 0,
      }));
      check('P1-4 一次 click → owner handler 调用 == 1、mock draw == 1',
        clickState.calls === 1 && records.draws === 1 &&
        clickState.cards >= 1 && clickState.resultLen > 1000,
        'ownerCalls=' + clickState.calls + ' mockDraw=' + records.draws +
        ' drawn-card=' + clickState.cards + ' resultLen=' + clickState.resultLen +
        ' pageerror=' + spyErrors.length);

      // 同一次 draw 动作：card_drawn 与 card_shown 各恰 1 条，event_id 唯一。
      const drawEvents = records.feedback.filter((x) => {
        try { return JSON.parse(x.note || '{}').source === 'unified_gacha'; } catch (e) { return false; }
      });
      const byType = (t) => drawEvents.filter((x) => x.event_type === t);
      const ids = drawEvents.map((x) => {
        try { return JSON.parse(x.note || '{}').event_id; } catch (e) { return null; }
      });
      check('P1-5 单次 draw：card_drawn / card_shown 各 1 条且 event_id 唯一',
        byType('card_drawn').length === 1 && byType('card_shown').length === 1 &&
        new Set(ids).size === ids.length && ids.indexOf(null) === -1,
        'drawn=' + byType('card_drawn').length + ' shown=' + byType('card_shown').length +
        ' events=' + drawEvents.length + ' uniqueIds=' + (new Set(ids).size === ids.length));
    } finally {
      await spyPage.close();
    }

    // =====================================================================
    // §5.2 换卡理由链（运行时 DOM + 零写入 / 恰一次写入）
    // =====================================================================
    resetRecords();
    await page.evaluate(() => {
      const el = document.querySelector('.drawn-card .drawn-card-right-panel');
      if (el) el.innerHTML = '';
    });
    // 重新抽一张，确保有「换一张」入口（上一次点击后 can_replace=true）。
    await page.click('#gachaBtn');
    await page.waitForTimeout(2200);
    await page.evaluate(() => {
      const b = document.querySelector('.drawn-card button[onclick^="showReplaceReason"]');
      if (b) b.click();
    });
    await page.waitForTimeout(300);
    const replaceDom = await page.evaluate(() => ({
      bar: !!document.getElementById('replaceReasonBar'),
      allowRepeat: !!document.getElementById('rr_allow_repeat'),
      hideToday: !!document.getElementById('rr_hide_today'),
      dkOption: !!document.getElementById('rr_dk'),
      checkedRadios: document.querySelectorAll('#replaceReasonBar input[name="reason"]:checked').length,
    }));
    check('P1-6 换卡表单：replaceReasonBar / rr_dk / rr_allow_repeat / rr_hide_today 运行时存在',
      replaceDom.bar && replaceDom.dkOption && replaceDom.allowRepeat && replaceDom.hideToday &&
      replaceDom.checkedRadios === 0,
      'bar=' + replaceDom.bar + ' dk=' + replaceDom.dkOption + ' allowRepeat=' + replaceDom.allowRepeat +
      ' hideToday=' + replaceDom.hideToday + ' preChecked=' + replaceDom.checkedRadios);

    const beforeReplace = records.posts.length;
    await page.evaluate(() => { window.doReplace(); });
    await page.waitForTimeout(600);
    const afterEmptyReason = records.posts.length;
    const emptyReasonToast = await page.evaluate(() => {
      const t = document.querySelectorAll('[class*="toast"]');
      const texts = [];
      t.forEach((x) => { const v = (x.textContent || '').trim(); if (v) texts.push(v); });
      return texts.join(' | ');
    });
    check('P1-7 未选理由确认 → 零写入且有提示',
      afterEmptyReason === beforeReplace &&
      emptyReasonToast.indexOf('请先选择换牌理由') !== -1,
      'newPosts=' + (afterEmptyReason - beforeReplace) + ' toast="' +
      emptyReasonToast.slice(0, 80) + '"');

    resetRecords();
    await page.evaluate(() => {
      const r = document.getElementById('rr_low');
      if (r) { r.checked = true; }
      window.doReplace();
    });
    await page.waitForTimeout(2500);
    const replaceEvents = records.feedback.map((x) => {
      try { return JSON.parse(x.note || '{}'); } catch (e) { return {}; }
    }).filter((n) => n.source === 'unified_gacha');
    const replaceSessionIds = Array.from(new Set(replaceEvents.map((n) => n.session_id)));
    const newCardRendered = await page.evaluate(() => {
      const card = document.querySelector('.drawn-card[data-task-id="202"]');
      return !!card;
    });
    check('P1-8 选理由确认 → replace/draw/shown 各 1 条、同 session、新卡已渲染',
      records.replaces === 1 &&
      records.feedback.filter((x) => x.event_type === 'card_replaced').length === 1 &&
      replaceEvents.filter((n) => n.context && n.context.source === 'replace').length === 2 &&
      replaceSessionIds.length === 1 && newCardRendered,
      'replaceReq=' + records.replaces +
      ' card_replaced=' + records.feedback.filter((x) => x.event_type === 'card_replaced').length +
      ' sourceReplace=' + replaceEvents.filter((n) => n.context && n.context.source === 'replace').length +
      ' sessions=' + JSON.stringify(replaceSessionIds) +
      ' newCard=' + newCardRendered);

    // =====================================================================
    // §5.2 自由卡：接受（帮我选不提交 / 先启计时后写 accept_task）× 防重入
    // =====================================================================
    resetRecords();
    // 合成开关：下一次 draw 返回可派发的自由卡（effective_minutes=25）。
    await page.evaluate(() => fetch('/__mode?free=1'));
    await page.evaluate(() => fetch('/__mode?free=1'));
    await page.click('#gachaBtn');
    await page.waitForTimeout(2200);
    const freeCardState = await page.evaluate(() => {
      const card = document.querySelector('.drawn-card[data-card-type="free"]');
      const cardText = card ? (card.textContent || '') : '';
      let startBtn = null;
      if (card) {
        startBtn = card.querySelector('button[onclick^="startTask"]');
        if (startBtn) startBtn.click();
      }
      return {
        isFree: !!card,
        hasStaleCopy: cardText.indexOf('即将上线') !== -1,
        primaryLabel: startBtn ? (startBtn.textContent || '').trim() : '',
        form: !!document.querySelector('.free-card-accept-form'),
      };
    });
    await page.waitForTimeout(400);
    const acceptForm = await page.evaluate(() => {
      const activity = document.getElementById('freeCardAcceptForm_101_activity');
      const reason = document.getElementById('freeCardAcceptForm_101_reason');
      return {
        form: !!document.querySelector('.free-card-accept-form'),
        activityId: !!activity,
        reasonPrefilled: reason ? reason.value : '',
      };
    });
    check('P1-9 自由卡：主操作是「接受自由卡」，无过期文案，点开同一张卡的接受表单',
      freeCardState.isFree && !freeCardState.hasStaleCopy &&
      freeCardState.primaryLabel.indexOf('接受自由卡') !== -1 &&
      acceptForm.form && acceptForm.activityId &&
      acceptForm.reasonPrefilled.indexOf('没有什么理由') !== -1,
      'isFree=' + freeCardState.isFree + ' staleCopy=' + freeCardState.hasStaleCopy +
      ' label="' + freeCardState.primaryLabel +
      '" form=' + acceptForm.form + ' defaultReason="' + acceptForm.reasonPrefilled + '"');

    // 「帮我选」：只填活动框，不提交、不启计时。
    resetRecords();
    await page.click('#freeCardAcceptForm_101_suggest');
    await page.waitForTimeout(700);
    const suggestState = await page.evaluate(() => {
      const a = document.getElementById('freeCardAcceptForm_101_activity');
      return {
        activity: a ? a.value : '',
        formStillOpen: !!document.querySelector('.free-card-accept-form'),
      };
    });
    check('P1-10 「帮我选」只填活动、不提交、不启计时',
      suggestState.activity === '看 20 分钟纪录片' && suggestState.formStillOpen &&
      records.timerStarts === 0 && records.feedback.length === 0,
      'activity="' + suggestState.activity + '" formOpen=' + suggestState.formStillOpen +
      ' timerStart=' + records.timerStarts + ' feedback=' + records.feedback.length);

    // 空活动 → 零写入（fail closed）。
    resetRecords();
    await page.evaluate(() => {
      const a = document.getElementById('freeCardAcceptForm_101_activity');
      if (a) a.value = '';
      const btns = document.querySelectorAll('.free-card-accept-form button');
      for (const b of btns) { if ((b.textContent || '').indexOf('开始') !== -1) { b.click(); return; } }
    });
    await page.waitForTimeout(500);
    check('P1-11 空活动点开始 → 零计时、零写入',
      records.timerStarts === 0 && records.feedback.length === 0,
      'timerStart=' + records.timerStarts + ' feedback=' + records.feedback.length);

    // 正常接受：先启计时、再写 accept_task 恰 1 条。
    resetRecords();
    await page.evaluate(() => {
      const a = document.getElementById('freeCardAcceptForm_101_activity');
      if (a) a.value = '看 20 分钟纪录片';
      const btns = document.querySelectorAll('.free-card-accept-form button');
      for (const b of btns) { if ((b.textContent || '').indexOf('开始') !== -1) { b.click(); return; } }
    });
    await page.waitForTimeout(1200);
    const acceptResult = await page.evaluate(() => ({
      endBtn: !!document.querySelector('.drawn-card[data-task-id="101"] button[onclick^="openFreeCardEndForm"]'),
      panelText: (document.querySelector('.drawn-card[data-task-id="101"] .drawn-card-right-panel') || {}).textContent || '',
    }));
    check('P1-12 接受自由卡：先启计时、accept_task 恰 1 条、出现「结束并记录反馈」',
      records.timerStarts === 1 &&
      records.feedback.filter((x) => x.event_type === 'accept_task').length === 1 &&
      acceptResult.endBtn && acceptResult.panelText.indexOf('执行中') !== -1,
      'timerStart=' + records.timerStarts +
      ' acceptEvents=' + records.feedback.filter((x) => x.event_type === 'accept_task').length +
      ' endBtn=' + acceptResult.endBtn);

    // 防重入：连点两次开始不双写（表单已换成执行中面板，第二次点击无入口）。
    const beforeDouble = records.feedback.length;
    await page.evaluate(() => {
      if (window.__freeCardOwner) {
        window.__freeCardOwner.submitFreeCardAccept(101);
        window.__freeCardOwner.submitFreeCardAccept(101);
      }
    });
    await page.waitForTimeout(800);
    check('P1-13 连点接受不双写 accept_task',
      records.feedback.filter((x) => x.event_type === 'accept_task').length === 1 &&
      records.feedback.length === beforeDouble,
      'acceptEvents=' + records.feedback.filter((x) => x.event_type === 'accept_task').length +
      ' newFeedback=' + (records.feedback.length - beforeDouble));

    // =====================================================================
    // §5.2 自由卡结束：未选结论零写入 / 中断不记完成 / 顺利写入完成路径
    // =====================================================================
    await page.evaluate(() => {
      const b = document.querySelector('.drawn-card[data-task-id="101"] button[onclick^="openFreeCardEndForm"]');
      if (b) b.click();
    });
    await page.waitForTimeout(400);
    const endForm = await page.evaluate(() => ({
      form: !!document.querySelector('.free-card-end-form'),
      smooth: !!document.getElementById('freeCardEndForm_101_smooth'),
      interrupted: !!document.getElementById('freeCardEndForm_101_interrupted'),
      preChecked: document.querySelectorAll('.free-card-end-form input[type=radio]:checked').length,
      prefilledActivity: (document.getElementById('freeCardEndForm_101_activity') || {}).value || '',
    }));
    check('P1-14 结束表单：二选一都不预选、活动可编辑预填',
      endForm.form && endForm.smooth && endForm.interrupted &&
      endForm.preChecked === 0 && endForm.prefilledActivity === '看 20 分钟纪录片',
      'form=' + endForm.form + ' preChecked=' + endForm.preChecked +
      ' activity="' + endForm.prefilledActivity + '"');

    // 未选结论 → 零停止、零写入。
    resetRecords();
    await page.evaluate(() => document.getElementById('freeCardEndForm_101_save').click());
    await page.waitForTimeout(500);
    check('P1-15 未选顺利/中断 → 零计时停止、零写入',
      records.timerCompletes === 0 && records.feedback.length === 0,
      'timerComplete=' + records.timerCompletes + ' feedback=' + records.feedback.length);

    // 中断路径：保留实际活动/原因/显式分类在 timer/complete reason JSON 中，不重复 POST abandon_task，不记任务完成。
    resetRecords();
    await page.evaluate(() => {
      const r = document.getElementById('freeCardEndForm_101_interrupted');
      if (r) r.click();
      const reasonEl = document.getElementById('freeCardEndForm_101_reason');
      if (reasonEl) reasonEl.value = '临时电话';
      const catEl = document.getElementById('freeCardEndForm_101_category');
      if (catEl) catEl.value = 'entertainment';
    });
    await page.waitForTimeout(150);
    await page.evaluate(() => document.getElementById('freeCardEndForm_101_save').click());
    await page.waitForTimeout(1500);
    const interruptedFeedback = records.feedback.filter((x) => x.event_type === 'abandon_task');
    const completedCalls = records.posts.filter(
      (p) => /^\/api\/tasks\/101\/(complete|move-to-discard)$/.test(p.path));
    const timerEndBody = records.timerCompleteBodies[0] || {};
    let parsedTimerReason = null;
    try { parsedTimerReason = JSON.parse(timerEndBody.reason || ''); } catch (e) { parsedTimerReason = null; }
    check('P1-16 中断保存：timer/complete 携带版本化活动/原因/分类 JSON、不重复写 abandon_task、不记任务完成',
      records.timerCompletes === 1 &&
      timerEndBody.result === 'abandoned' &&
      parsedTimerReason && parsedTimerReason.schema_version === 1 &&
      parsedTimerReason.source === 'free_card_end' &&
      parsedTimerReason.activity === '看 20 分钟纪录片' &&
      parsedTimerReason.reason === '临时电话' &&
      parsedTimerReason.category === 'entertainment' &&
      interruptedFeedback.length === 0 &&
      completedCalls.length === 0 &&
      records.posts.filter((p) => p.path === '/api/timer/complete').length === 1,
      'timerComplete=' + records.timerCompletes +
      ' timerReason=' + JSON.stringify(parsedTimerReason) +
      ' dupAbandonFeedback=' + interruptedFeedback.length +
      ' completeCalls=' + completedCalls.length);

    // 顺利路径：完成 + 弃牌各一次，事件是完成类且携带显式分类。
    resetRecords();
    await page.evaluate(() => fetch('/__mode?free=1'));
    await page.click('#gachaBtn');
    await page.waitForTimeout(2200);
    await page.evaluate(() => {
      const startBtn = document.querySelector('.drawn-card[data-task-id="101"] button[onclick^="startTask"]');
      if (startBtn) startBtn.click();
    });
    await page.waitForTimeout(400);
    await page.evaluate(() => {
      const a = document.getElementById('freeCardAcceptForm_101_activity');
      if (a) a.value = '精读教材';
      const c = document.getElementById('freeCardAcceptForm_101_category');
      if (c) c.value = 'study';
      const btns = document.querySelectorAll('.free-card-accept-form button');
      for (const b of btns) { if ((b.textContent || '').indexOf('开始') !== -1) { b.click(); return; } }
    });
    await page.waitForTimeout(1200);
    await page.evaluate(() => {
      const b = document.querySelector('.drawn-card[data-task-id="101"] button[onclick^="openFreeCardEndForm"]');
      if (b) b.click();
    });
    await page.waitForTimeout(400);
    await page.evaluate(() => {
      const r = document.getElementById('freeCardEndForm_101_smooth');
      if (r) r.click();
    });
    await page.waitForTimeout(150);
    await page.evaluate(() => document.getElementById('freeCardEndForm_101_save').click());
    await page.waitForTimeout(1800);
    const smoothEvents = records.feedback.filter(
      (x) => x.event_type === 'finish_early' || x.event_type === 'finish_on_time');
    let smoothNote = null;
    try { smoothNote = JSON.parse((smoothEvents[0] && smoothEvents[0].note) || ''); } catch (e) { smoothNote = null; }
    const smoothComplete = records.posts.filter((p) => p.path === '/api/tasks/101/complete');
    const smoothDiscard = records.posts.filter((p) => p.path === '/api/tasks/101/move-to-discard');
    const backToGacha = await page.evaluate(() => {
      const r = document.getElementById('gachaResult');
      return r ? (r.textContent || '').indexOf('可以继续抽卡了') !== -1 : false;
    });
    check('P1-17 顺利保存：完成类事件 1 条（含显式 study 分类）+ 完成/弃牌各 1 次 + 回到抽卡',
      records.timerCompletes === 1 && smoothEvents.length === 1 &&
      smoothEvents[0].completion_status === 'completed' &&
      smoothNote && smoothNote.source === 'free_card_end' &&
      smoothNote.category === 'study' &&
      smoothComplete.length === 1 && smoothDiscard.length === 1 && backToGacha,
      'timerComplete=' + records.timerCompletes + ' finishEvents=' + smoothEvents.length +
      ' smoothNote=' + JSON.stringify(smoothNote) +
      ' complete=' + smoothComplete.length + ' discard=' + smoothDiscard.length +
      ' backToGacha=' + backToGacha);

    // 交互阶段收尾：把到此刻为止的 pageerror / console.error 汇总成一条判定
    // （负向验证时能明确看到是哪一段开始报错，而不是一个异常栈）。
    // 静态 404 单独列出：它是「引用了不存在的静态文件」，与 JS 运行时错误不同，
    // 也不能靠 mock 掩盖（缺的就是真文件）。
    const uniqueMissing = Array.from(new Set(records.missing));
    check('P1-24 交互全程 pageerror=0 / console.error=0',
      pageErrors.length === 0 && consoleErrors.length === 0 && uniqueMissing.length === 0,
      'pageerror=' + pageErrors.length +
      (pageErrors.length ? ' [' + pageErrors.slice(0, 3).join(' | ') + ']' : '') +
      ' console.error=' + consoleErrors.length +
      (consoleErrors.length ? ' [' + consoleErrors.slice(0, 3).join(' | ') + ']' : '') +
      ' 静态404=' + JSON.stringify(uniqueMissing) +
      ' 404urls=' + JSON.stringify(Array.from(new Set(failed404))));

    // =====================================================================
    // §5.3 #94 必验：睡眠面板（打开 / 读取合成记录 / 保存）真实可交互
    // =====================================================================
    resetRecords();
    await page.click('.nav-btn[data-page="schedule"]');
    await page.waitForTimeout(1500);
    const sleepPanelState = await page.evaluate(() => ({
      active: (document.getElementById('page-schedule') || {}).className || '',
      bedDisplay: (document.getElementById('sleepBedTimeDisplay') || {}).textContent || '',
      streak: (document.getElementById('sleepStreakDisplay') || {}).textContent || '',
      energyTableLen: ((document.getElementById('weeklyEnergyTable') || {}).innerHTML || '').length,
    }));
    check('P1-18 睡眠面板：切到日程页并渲染合成记录',
      sleepPanelState.active.indexOf('active') !== -1 &&
      sleepPanelState.bedDisplay === '22:45' && sleepPanelState.streak === '2',
      'bed="' + sleepPanelState.bedDisplay + '" streak="' + sleepPanelState.streak +
      '" energyLen=' + sleepPanelState.energyTableLen);

    await page.evaluate(() => {
      const inp = document.getElementById('sleepBedTimeInput');
      if (inp) inp.value = '23:15';
      document.getElementById('sleepSaveBtn').click();
    });
    await page.waitForTimeout(1000);
    const sleepSaved = await page.evaluate(() => ({
      display: (document.getElementById('sleepBedTimeDisplay') || {}).textContent || '',
      streak: (document.getElementById('sleepStreakDisplay') || {}).textContent || '',
    }));
    check('P1-19 睡眠保存：#sleepSaveBtn → POST /api/state/sleep 并更新显示',
      records.sleepWrites.length === 1 &&
      records.sleepWrites[0].bed_time === '23:15' &&
      records.sleepWrites[0].status === 'on_time' &&
      sleepSaved.display === '23:15' && sleepSaved.streak === '3',
      'writes=' + records.sleepWrites.length +
      ' body=' + JSON.stringify(records.sleepWrites[0] || null) +
      ' display="' + sleepSaved.display + '" streak="' + sleepSaved.streak + '"');

    // 非法时间 → 零写入（fail closed，保留原显示）。
    resetRecords();
    await page.evaluate(() => {
      const inp = document.getElementById('sleepBedTimeInput');
      if (inp) inp.value = '';
      document.getElementById('sleepSaveBtn').click();
    });
    await page.waitForTimeout(500);
    check('P1-20 空入睡时间保存 → 零写入',
      records.sleepWrites.length === 0,
      'writes=' + records.sleepWrites.length);

    // =====================================================================
    // §5.3 #94 必验：任务卡类型选择与保存（新建 + 编辑两路）
    // =====================================================================
    resetRecords();
    await page.click('.nav-btn[data-page="tasks"]');
    await page.waitForTimeout(1200);
    const cardTypes = ['free', 'micro', 'goal', 'standard'];
    const typeResults = [];
    for (const t of cardTypes) {
      await page.evaluate((cardType) => {
        window.openTaskEdit();
        const name = document.getElementById('tfName');
        if (name) name.value = '合成卡类型任务 ' + cardType;
        const sel = document.getElementById('tfCardType');
        if (sel) sel.value = cardType;
        window.saveTask();
      }, t);
      await page.waitForTimeout(700);
      typeResults.push(t);
    }
    const postedTypes = records.taskWrites
      .filter((w) => w.method === 'POST')
      .map((w) => w.body && w.body.task_type);
    check('P1-21 新建任务：四种卡类型选择后保存，请求体携带所选类型',
      postedTypes.length === 4 &&
      cardTypes.every((t) => postedTypes.indexOf(t) !== -1),
      'posted=' + JSON.stringify(postedTypes));

    // 编辑已存在任务并改类型 → PUT 携带新类型。
    resetRecords();
    await page.evaluate(() => {
      window.openTaskEdit(1);
      const sel = document.getElementById('tfCardType');
      if (sel) sel.value = 'micro';
      window.saveTask();
    });
    await page.waitForTimeout(700);
    const putWrite = records.taskWrites.filter((w) => w.method === 'PUT');
    check('P1-22 编辑任务改类型 → PUT /api/tasks/1 携带 micro',
      putWrite.length === 1 && putWrite[0].body && putWrite[0].body.task_type === 'micro' &&
      putWrite[0].path === '/api/tasks/1',
      'puts=' + putWrite.length + ' body.task_type=' +
      (putWrite[0] && putWrite[0].body ? putWrite[0].body.task_type : null));

    // 编辑但不改类型 → PUT 省略 task_type（绝不把旧值静默改写）。
    resetRecords();
    await page.evaluate(() => {
      window.openTaskEdit(1);
      window.saveTask();
    });
    await page.waitForTimeout(700);
    const putUnchanged = records.taskWrites.filter((w) => w.method === 'PUT');
    check('P1-23 编辑任务不改类型 → PUT 省略 task_type',
      putUnchanged.length === 1 &&
      Object.prototype.hasOwnProperty.call(putUnchanged[0].body || {}, 'task_type') === false,
      'puts=' + putUnchanged.length +
      ' hasTaskType=' + (putUnchanged[0]
        ? Object.prototype.hasOwnProperty.call(putUnchanged[0].body || {}, 'task_type')
        : null));

    // =====================================================================
    // §5.4 FE-4 / #110：任务列表、标签与筛选的唯一 owner
    // =====================================================================
    // 真实场景：选非默认标签 → 编辑并保存 → 切到别的页面再返回。
    resetRecords();
    await page.evaluate(() => fetch('/__mode?tagged=1'));
    await page.click('.nav-btn[data-page="tasks"]');
    await page.waitForTimeout(400);
    await page.evaluate(() => window.loadTasks());
    await page.waitForTimeout(600);
    await page.evaluate(() => window.filterByTag(1));
    await page.waitForTimeout(700);
    const tagState = await page.evaluate(() => {
      const bar = document.getElementById('tagsBar');
      const badges = Array.from(bar ? bar.querySelectorAll('.badge') : []);
      return {
        gold: badges.filter((b) => b.className.indexOf('bg-gold') !== -1).length,
        clear: badges.some((b) => (b.textContent || '').indexOf('清除') !== -1),
        cards: Array.from(document.querySelectorAll('#taskGrid .task-card'))
          .map((c) => (c.textContent || '').slice(0, 40)),
        selected: window.selectedTagFilter,
        ownerSelected: window.__tasksOwner.getSelectedTagFilter(),
      };
    });
    check('P2-1 选非默认标签：高亮 + 清除徽章 + 网格只剩该标签任务',
      tagState.gold === 1 && tagState.clear && tagState.cards.length === 1 &&
      tagState.selected === 1 && tagState.ownerSelected === 1,
      'gold=' + tagState.gold + ' clear=' + tagState.clear +
      ' cards=' + JSON.stringify(tagState.cards) + ' selected=' + tagState.selected);

    await page.evaluate(() => {
      window.openTaskEdit(1);
      const name = document.getElementById('tfName');
      if (name) name.value = '合成任务 1（已编辑）';
      window.saveTask();
    });
    await page.waitForTimeout(900);
    const afterSave = await page.evaluate(() => ({
      name: (window.__tasksOwner.findTaskView(1) || {}).name || '',
      cards: document.querySelectorAll('#taskGrid .task-card').length,
    }));
    check('P2-2 编辑并保存：owner 内任务名已更新且筛选列表未丢',
      afterSave.name.indexOf('已编辑') !== -1 && afterSave.cards === 1,
      'name="' + afterSave.name + '" cards=' + afterSave.cards);

    await page.click('.nav-btn[data-page="gacha"]');
    await page.waitForTimeout(400);
    await page.click('.nav-btn[data-page="tasks"]');
    await page.waitForTimeout(900);
    const backState = await page.evaluate(() => {
      const bar = document.getElementById('tagsBar');
      const badges = Array.from(bar ? bar.querySelectorAll('.badge') : []);
      return {
        gold: badges.filter((b) => b.className.indexOf('bg-gold') !== -1).length,
        cards: document.querySelectorAll('#taskGrid .task-card').length,
        selected: window.selectedTagFilter,
        ownerSelected: window.__tasksOwner.getSelectedTagFilter(),
        count: window.__tasksOwner.getTaskCount(),
      };
    });
    check('P2-3 切页返回：筛选与列表仍一致（不回退）',
      backState.gold === 1 && backState.cards === 1 &&
      backState.selected === 1 && backState.ownerSelected === 1 && backState.count === 2,
      JSON.stringify(backState));

    // --- 篡改面：任何外泄路径都不得改变 owner 或页面 -------------------
    const tamper = await page.evaluate(async () => {
      const o = window.__tasksOwner;
      const before = {
        count: o.getTaskCount(),
        name: (o.findTaskView(1) || {}).name,
        tags: JSON.stringify(o.getTagViews()),
        grid: (document.getElementById('taskGrid') || {}).innerHTML,
        bar: (document.getElementById('tagsBar') || {}).innerHTML,
      };
      const thrown = [];
      const attempt = (fn) => { try { fn(); } catch (e) { thrown.push(String(e && e.name)); } };
      const v = o.getTaskViews();
      attempt(() => v.push({ id: 99 }));
      attempt(() => v.splice(0, 1));
      attempt(() => { v[0].name = 'MUT'; });
      attempt(() => { v[0].prerequisite_ids.push(99); });
      const tg = o.getTagViews();
      attempt(() => tg.push({ id: 99 }));
      attempt(() => { tg[0].name = 'MUT'; });
      attempt(() => { tg[0].task_count = 999; });
      const f = o.findTaskView(1);
      attempt(() => { f.name = 'MUT'; });
      attempt(() => { window.allTasks = []; });
      attempt(() => { window.allTags = []; });
      attempt(() => { window.allTasks.push({ id: 99 }); });
      // setter 输入别名：调用后继续改原数组/对象
      const input = [{ id: 7, name: 'A', tags: ['t1'], prerequisite_ids: [2] }];
      const r1 = o.setTasks(input);
      attempt(() => { r1.count = 999; r1.applied = false; });
      input[0].name = 'MUT';
      input[0].tags.push('MUT');
      input[0].prerequisite_ids[0] = 99;
      input.push({ id: 8, name: 'B' });
      const alias = {
        count: o.getTaskCount(),
        name: (o.findTaskView(7) || {}).name,
        tags: JSON.stringify((o.findTaskView(7) || {}).tags),
        prereq: JSON.stringify((o.findTaskView(7) || {}).prerequisite_ids),
        status: JSON.stringify(r1),
      };
      const tagInput = [{ id: 1, name: 'T', task_count: 1 }];
      const r2 = o.setTags(tagInput);
      attempt(() => { r2.count = 999; });
      tagInput[0].name = 'MUT';
      tagInput.push({ id: 2, name: 'X' });
      const tagAlias = {
        first: o.getTagViews()[0],
        length: o.getTagViews().length,
        status: JSON.stringify(r2),
      };
      const after = {
        name: (o.findTaskView(7) || {}).name,
        tags: (o.findTaskView(7) || {}).tags,
      };
      // 恢复真实数据，避免影响后续检查
      o.setTasks([{ id: 1, name: before.name, tags: ['合成标签'] }, { id: 2, name: '合成任务 2' }]);
      o.setTags([{ id: 1, name: '合成标签', task_count: 1 }, { id: 2, name: '另一标签', task_count: 0 }]);
      await o.renderTasks();
      return {
        before, alias, tagAlias, thrown, after,
        frozen: Object.isFrozen(window.allTasks) && Object.isFrozen(window.allTasks[0]) &&
          Object.isFrozen(window.allTasks[0].prerequisite_ids),
      };
    });
    check('P2-4 外泄面全部只读：投影/全局/返回值篡改均无效',
      tamper.alias.count === 1 && tamper.alias.name === 'A' &&
      tamper.alias.tags === '["t1"]' && tamper.alias.prereq === '[2]' &&
      tamper.tagAlias.first.name === 'T' && tamper.tagAlias.length === 1 &&
      tamper.after.name === 'A' && tamper.thrown.length >= 3,
      JSON.stringify({
        alias: tamper.alias, tagAlias: tamper.tagAlias,
        after: tamper.after, thrown: tamper.thrown,
      }));
    check('P2-5 兼容 getter 返回冻结投影',
      tamper.frozen,
      'frozen=' + tamper.frozen);

    // --- owner 认可的写入必须仍更新真实页面 ---------------------------
    await page.evaluate(async () => {
      await window.__tasksOwner.filterByTag(null);
      window.__tasksOwner.setTasks([{ id: 3, name: 'owner 写入任务', tags: [] }]);
      window.__tasksOwner.setTags([{ id: 9, name: 'owner 标签', task_count: 1 }]);
      await window.__tasksOwner.renderTasks();
    });
    await page.waitForTimeout(500);
    const approved = await page.evaluate(() => ({
      grid: (document.getElementById('taskGrid') || {}).textContent || '',
      hasCard: Array.from(document.querySelectorAll('#taskGrid .task-card'))
        .some((c) => (c.textContent || '').indexOf('owner 写入任务') !== -1),
      select: Array.from(document.querySelectorAll('#timerTaskSelect option'))
        .map((o) => o.textContent),
      bar: (document.getElementById('tagsBar') || {}).textContent || '',
    }));
    check('P2-6 owner 认可的写入仍更新真实页面',
      approved.hasCard &&
      approved.select.join('|').indexOf('owner 写入任务') !== -1 &&
      approved.bar.indexOf('owner 标签') !== -1,
      'hasCard=' + approved.hasCard +
      ' select=' + JSON.stringify(approved.select.slice(0, 5)) +
      ' bar=' + approved.bar.slice(0, 40));

    // --- 反例 1：迟到旧快照不得覆盖新结果 -----------------------------
    // 服务端侧制造迟到：第一个 /api/tasks 响应挂起（旧数据），
    // 第二次请求（新数据）到达后才放行旧响应。
    await page.evaluate(() => fetch('/__mode?tasks=old&delayTasks=1'));
    const stale = await page.evaluate(async () => {
      const o = window.__tasksOwner;
      const p1 = o.loadTasks();                       // 旧的、被服务端挂起的请求
      await new Promise((r) => setTimeout(r, 300));
      await fetch('/__mode?tasks=new');
      const p2 = o.loadTasks();                       // 新请求：到达时放行旧响应
      await new Promise((r) => setTimeout(r, 300));
      const r2 = await p2;
      const r1 = await p1;
      return {
        staleFlag: r1 && r1.stale === true,
        names: o.getTaskViews().map((t) => t.name),
        grid: (document.getElementById('taskGrid') || {}).textContent || '',
        r2ok: r2 && r2.ok === true,
      };
    });
    check('P2-7 迟到旧快照：被丢弃且标记 stale',
      stale.staleFlag && stale.r2ok && stale.names.join('|') === '新快照任务' &&
      stale.grid.indexOf('旧快照任务') === -1,
      JSON.stringify(stale));
    // 恢复默认数据，避免影响后续检查
    await page.evaluate(() => fetch('/__mode?tagged=0&tasks=0'));

    // --- 反例 2：旧可写全局回写 ---------------------------------------
    const oldWrite = await page.evaluate(() => {
      window.__tasksOwner.setTasks([{ id: 1, name: '回写基准' }]);
      const before = window.__tasksOwner.getTaskCount();
      window.allTasks = [];
      window.allTags = [];
      return { before, after: window.__tasksOwner.getTaskCount() };
    });
    check('P2-8 旧可写全局回写无效',
      oldWrite.before === 1 && oldWrite.after === 1,
      JSON.stringify(oldWrite));

    // =====================================================================
    // AR05：抽卡→开始→完成/反馈→关怀、计时完成、跳过反馈、弃牌恢复、单发弹窗
    // =====================================================================
    // 1. 标准卡 startTask（renderTaskRightPanel 返回 RENDERED 且不把 HTML 写进计划分钟）
    await page.click('.nav-btn[data-page="gacha"]');
    await page.evaluate(() => fetch('/__mode?includeDrawn=1'));
    await page.evaluate(() => window.loadTasks());
    await page.waitForTimeout(400);
    await page.click('#gachaBtn');
    await page.waitForSelector('.drawn-card[data-task-id="101"]', { timeout: 5000 });
    await page.waitForTimeout(400);

    resetRecords();
    await page.click('.drawn-card[data-task-id="101"] button[onclick^="startTask"]');
    await page.waitForTimeout(800);
    const stdStartState = await page.evaluate(() => {
      const panel = document.querySelector('.drawn-card[data-task-id="101"] .drawn-card-right-panel');
      const txt = panel ? (panel.textContent || '') : '';
      const html = panel ? (panel.innerHTML || '') : '';
      return {
        txt: txt,
        hasRunning: txt.indexOf('执行中') !== -1,
        hasPlanned: txt.indexOf('计划 25 分') !== -1,
        corruptedPlanned: html.indexOf('计划 <') !== -1,
        hasCompleteBtn: !!(panel && panel.querySelector('button[onclick^="confirmComplete"]')),
      };
    });
    check('AR05-1 标准卡 startTask：启计时且右侧面板渲染执行中与计划分钟',
      records.timerStarts === 1 && stdStartState.hasRunning &&
      stdStartState.hasPlanned && !stdStartState.corruptedPlanned && stdStartState.hasCompleteBtn,
      'timerStarts=' + records.timerStarts + ' ' + JSON.stringify(stdStartState));

    // 2. 标准卡 confirmComplete → flyDrawnCardToDiscard → move-to-discard → feedbackModal → careModal
    resetRecords();
    await page.click('.drawn-card[data-task-id="101"] button[onclick^="confirmComplete"]');
    await page.waitForSelector('#feedbackModal:not(.hidden)', { timeout: 6000 });
    await page.waitForTimeout(200);
    const completePaths = records.posts.map((p) => p.path);
    const fbModalId = await page.evaluate(() => (document.getElementById('fbTaskId') || {}).value || '');

    await page.click('#feedbackSubmitBtn');
    await page.waitForSelector('#careModal:not(.hidden)', { timeout: 5000 });
    await page.waitForTimeout(200);
    const careState = await page.evaluate(() => ({
      encourage: ((document.getElementById('careEncourage') || {}).textContent || '').trim(),
      taskInfo: ((document.getElementById('careTaskInfo') || {}).textContent || '').trim(),
    }));
    check('AR05-2 标准卡完成+飞牌+弃牌+反馈→关怀弹窗',
      records.timerCompletes === 1 &&
      completePaths.indexOf('/api/tasks/101/complete') !== -1 &&
      completePaths.indexOf('/api/tasks/101/move-to-discard') !== -1 &&
      fbModalId === '101' &&
      records.taskFeedbackCompletions.length === 1 &&
      records.taskFeedbackCompletions[0].path === '/api/tasks/101/feedback' &&
      careState.encourage.length > 0 && careState.taskInfo.indexOf('学习') !== -1,
      'timerCompletes=' + records.timerCompletes +
      ' paths=' + JSON.stringify(completePaths) +
      ' fbId=' + fbModalId +
      ' fbWrites=' + records.taskFeedbackCompletions.length +
      ' care=' + JSON.stringify(careState));
    await page.click('#careRestBtn');
    await page.waitForTimeout(300);

    // 3. 计时面板完成：必须 POST /complete + /move-to-discard + JSON 反馈事件
    await page.click('.nav-btn[data-page="tasks"]');
    await page.waitForTimeout(400);
    await page.evaluate(() => window.loadTasks());
    await page.waitForTimeout(500);
    await page.selectOption('#timerTaskSelect', '1');
    await page.click('#timerStartBtn');
    await page.waitForSelector('#timerStopBtn:not(.hidden)', { timeout: 5000 });

    resetRecords();
    await page.click('#timerStopBtn');
    await page.waitForSelector('#timerOutcomeModal:not(.hidden)', { timeout: 5000 });
    await page.click('#timerOutcomeModal [data-timer-outcome="completed"]');
    await page.waitForTimeout(1000);
    const timerPaths = records.posts.map((p) => p.path);
    check('AR05-3 计时面板完成：POST /complete + /move-to-discard + finish_on_time 负载',
      records.timerCompletes === 1 &&
      timerPaths.indexOf('/api/tasks/1/complete') !== -1 &&
      timerPaths.indexOf('/api/tasks/1/move-to-discard') !== -1 &&
      records.feedback.length === 1 &&
      typeof records.feedback[0] === 'object' &&
      records.feedback[0].task_id === 1 &&
      records.feedback[0].event_type === 'finish_on_time' &&
      records.feedback[0].completion_status === 'completed',
      'timerCompletes=' + records.timerCompletes +
      ' paths=' + JSON.stringify(timerPaths) +
      ' feedback=' + JSON.stringify(records.feedback));

    // 4. 跳过流程：先弹反馈再 POST /skip，反馈事件写入且结果区显示文案
    await page.click('.nav-btn[data-page="gacha"]');
    await page.waitForTimeout(400);
    await page.click('#gachaBtn');
    await page.waitForSelector('.drawn-card[data-task-id="101"]', { timeout: 5000 });
    await page.waitForTimeout(300);

    resetRecords();
    await page.click('.drawn-card[data-task-id="101"] button[onclick^="handleSkip"]');
    await page.waitForSelector('#taskFeedbackModal:not(.hidden)', { timeout: 5000 });
    const skipBeforeConfirm = records.posts.filter((p) => p.path === '/api/tasks/101/skip').length;
    await page.click('#taskFeedbackOptions input[name="taskFbOpt"]');
    await page.click('#taskFeedbackConfirmBtn');
    await page.waitForTimeout(1200);
    const skipResult = await page.evaluate(() => {
      const r = document.getElementById('gachaResult');
      return {
        html: r ? (r.innerHTML || '') : '',
        text: r ? (r.textContent || '').trim() : '',
      };
    });
    check('AR05-4 跳过流程：先反馈再 /skip，写入 skip_task 且渲染结果文案',
      skipBeforeConfirm === 0 &&
      records.feedback.some((f) => f && f.event_type === 'skip_task' && f.task_id === 101) &&
      records.posts.some((p) => p.path === '/api/tasks/101/skip') &&
      skipResult.html.indexOf('fa-forward') !== -1 &&
      skipResult.text.indexOf('好的，这张牌先收起来') !== -1 &&
      skipResult.text.indexOf('undefined') === -1,
      'beforeConfirm=' + skipBeforeConfirm +
      ' feedback=' + JSON.stringify(records.feedback) +
      ' resultText="' + skipResult.text + '"');

    // 5. 弃牌堆读取走 /api/discard-pile（不走 /api/discard/pile），恢复按钮触发 /restore
    await page.evaluate(() => fetch('/__mode?includeDrawn=0'));
    await page.click('.nav-btn[data-page="tasks"]');
    await page.waitForTimeout(400);
    await page.evaluate(() => fetch('/__mode?discard=1'));
    resetRecords();
    await page.click('#discardPileOpenBtn');
    await page.waitForSelector('#discardPileModal:not(.hidden)', { timeout: 5000 });
    await page.waitForSelector('.discard-restore-btn[data-id="301"]', { timeout: 5000 });
    page.once('dialog', (d) => d.accept());
    await page.click('.discard-restore-btn[data-id="301"]');
    await page.waitForTimeout(700);
    check('AR05-5 弃牌堆走 /api/discard-pile 且恢复按钮触发 POST /restore',
      records.discardPileGets >= 1 &&
      records.legacyDiscardPileGets === 0 &&
      records.restores.indexOf('/api/discard-pile/301/restore') !== -1,
      'discardGets=' + records.discardPileGets +
      ' legacyGets=' + records.legacyDiscardPileGets +
      ' restores=' + JSON.stringify(records.restores));
    await page.click('#discardPileCloseBtn');
    await page.waitForTimeout(200);
    await page.evaluate(() => fetch('/__mode?discard=0'));

    // 6. 任务模态框单发绑定：连续打开两次均只触发 1 次 POST /api/tasks
    resetRecords();
    await page.click('#newTaskBtn');
    await page.waitForSelector('#taskModal:not(.hidden)', { timeout: 5000 });
    await page.fill('#tfName', '单次监听测试1');
    await page.click('#tfSave');
    await page.waitForTimeout(700);
    const firstModalPosts = records.taskWrites.filter((w) => w.method === 'POST').length;

    resetRecords();
    await page.click('#newTaskBtn');
    await page.waitForSelector('#taskModal:not(.hidden)', { timeout: 5000 });
    await page.fill('#tfName', '单次监听测试2');
    await page.click('#tfSave');
    await page.waitForTimeout(700);
    const secondModalPosts = records.taskWrites.filter((w) => w.method === 'POST').length;
    check('AR05-6 任务模态框单发绑定：每次保存仅发 1 次 POST /api/tasks',
      firstModalPosts === 1 && secondModalPosts === 1,
      'first=' + firstModalPosts + ' second=' + secondModalPosts);

    // 7. M05 Agent 工作台入口存在且可正常启动加载上下文
    await page.click('.nav-btn[data-page="config"]');
    await page.waitForSelector('#agentWorkbenchOpenBtn', { timeout: 5000 });
    await page.click('#agentWorkbenchOpenBtn');
    await page.waitForSelector('#agentWorkbenchModal:not(.hidden)', { timeout: 5000 });
    await page.waitForTimeout(500);
    const workbenchState = await page.evaluate(() => ({
      modalOpen: !(document.getElementById('agentWorkbenchModal') || { classList: { contains: () => true } }).classList.contains('hidden'),
      ctxLen: ((document.getElementById('agentWorkbenchContextView') || {}).value || '').length,
    }));
    check('M05-1 Agent 工作台入口存在且可打开并加载上下文',
      workbenchState.modalOpen && workbenchState.ctxLen > 20,
      JSON.stringify(workbenchState));
    await page.click('#agentWorkbenchCloseBtn');
    await page.waitForTimeout(200);

    // 8. 扩展交互全程无未捕获异常 / console.error / 静态 404
    const finalMissing = Array.from(new Set(records.missing));
    check('AR05-7 扩展交互全程 pageerror=0 / console.error=0 / 静态404=0',
      pageErrors.length === 0 && consoleErrors.length === 0 && finalMissing.length === 0,
      'pageerror=' + pageErrors.length + ' console.error=' + consoleErrors.length +
      ' 静态404=' + JSON.stringify(finalMissing));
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
