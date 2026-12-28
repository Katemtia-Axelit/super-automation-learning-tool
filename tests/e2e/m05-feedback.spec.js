/**
 * tests/e2e/m05-feedback.spec.js
 *
 * M05 Phase 1 real-Chromium acceptance against the isolated synthetic Factory
 * sandbox (tests/e2e/factory-sandbox-server.py --print-url).
 *
 * Never reads or writes real notes, data/task_publisher.db*, or config/config.json.
 */

const { test, expect } = require('@playwright/test');
const { spawn } = require('child_process');
const path = require('path');
const fs = require('fs');
const { DatabaseSync } = require('node:sqlite');

const E2E_DIR = __dirname;
const PROJECT_ROOT = path.resolve(E2E_DIR, '..', '..');
const FIXTURE_PATH = path.join(E2E_DIR, 'factory-sandbox-server.py');
const CHROMIUM_TIMEOUT = 30000;

function startFactory() {
  const venvPy = path.join(PROJECT_ROOT, '.venv', 'Scripts', 'python.exe');
  const py = fs.existsSync(venvPy)
    ? venvPy
    : (process.platform === 'win32' ? 'python' : 'python3');

  const child = spawn(py, ['-B', FIXTURE_PATH, '--print-url'], {
    cwd: E2E_DIR,
    stdio: ['ignore', 'pipe', 'pipe'],
    windowsHide: true,
  });

  let stdoutAll = '';
  let stderrAll = '';
  child.stdout.on('data', (chunk) => { stdoutAll += chunk.toString(); });
  child.stderr.on('data', (chunk) => { stderrAll += chunk.toString(); });

  return new Promise((resolve, reject) => {
    let resolved = false;
    child.once('exit', (code) => {
      if (resolved) return;
      resolved = true;
      reject(new Error(`factory fixture exited early rc=${code}\n${stdoutAll}\n${stderrAll}`));
    });
    child.once('error', (err) => {
      if (resolved) return;
      resolved = true;
      reject(err);
    });

    const timer = setInterval(() => {
      if (resolved) return;
      const urlMatch = stdoutAll.match(/^URL:(http:\/\/127\.0\.0\.1:\d+)\s*$/m);
      const tmpMatch = stdoutAll.match(/^TMPDIR:(.+)$/m);
      const pidMatch = stdoutAll.match(/^CHILDPID:(\d+)\s*$/m);
      if (!urlMatch) return;

      resolved = true;
      clearInterval(timer);
      const tmpdir = tmpMatch ? tmpMatch[1].trim() : null;
      const grandchildPid = pidMatch ? parseInt(pidMatch[1], 10) : null;

      resolve({
        baseUrl: urlMatch[1],
        tmpdir,
        stop: () => new Promise((stopResolve) => {
          try { if (grandchildPid) process.kill(grandchildPid, 'SIGKILL'); } catch (_e) {}
          try { child.kill(); } catch (_e) {}
          const purge = (attempt) => {
            if (!tmpdir) return stopResolve();
            try {
              fs.rmSync(tmpdir, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
              return stopResolve();
            } catch (_err) {
              if (attempt > 12) return stopResolve();
              return setTimeout(() => purge(attempt + 1), 300);
            }
          };
          setTimeout(() => purge(0), 400);
        }),
      });
    }, 100);

    setTimeout(() => {
      if (resolved) return;
      resolved = true;
      clearInterval(timer);
      try { child.kill(); } catch (_e) {}
      reject(new Error(`factory fixture timeout\n${stdoutAll}\n${stderrAll}`));
    }, CHROMIUM_TIMEOUT);
  });
}

let factoryHandle = null;

function syntheticDbPath() {
  if (!factoryHandle || !factoryHandle.tmpdir) {
    throw new Error('synthetic root unknown');
  }
  return path.join(factoryHandle.tmpdir, 'root', 'data', 'synthetic.sqlite3');
}

function withDb(fn) {
  const db = new DatabaseSync(syntheticDbPath());
  try {
    db.exec('PRAGMA busy_timeout = 5000');
    return fn(db);
  } finally {
    db.close();
  }
}

function resetTasks(tasks) {
  withDb((db) => {
    const existingTables = new Set(
      db.prepare("SELECT name FROM sqlite_master WHERE type='table'").all().map((r) => r.name),
    );
    for (const tbl of [
      'task_dependencies',
      'task_tags',
      'gacha_records',
      'task_rejection_log',
      'timer_sessions',
      'task_feedback_events',
      'm05_anomaly_events',
      'm05_feedback_prompts',
    ]) {
      if (existingTables.has(tbl)) db.exec(`DELETE FROM "${tbl}"`);
    }
    db.exec('DELETE FROM tasks');
    const insert = db.prepare(
      'INSERT INTO tasks (id,name,estimated_time,category,task_type,priority,is_unlocked,'
      + 'completed,completed_count,in_discard_pile,draw_count_today,refusal_count,prerequisite_ids) '
      + 'VALUES (?,?,?,?,?,?,1,0,0,0,0,0,?)',
    );
    for (const t of tasks) {
      insert.run(
        t.id,
        t.name,
        t.minutes || 25,
        t.category || 'study',
        t.task_type || 'standard',
        5,
        '[]',
      );
    }
  });
}

function policyFilePath() {
  return path.join(factoryHandle.tmpdir, 'root', 'data', 'agent-policy', 'latest.json');
}

function writeSyntheticPolicy() {
  const policyPath = policyFilePath();
  fs.mkdirSync(path.dirname(policyPath), { recursive: true });
  const doc = {
    schema_version: 1,
    version: '2026-10-21.1',
    approved_by_user: true,
    approved_at: '2026-10-21T12:00:00Z',
    free_task_time_strategy: { options: [25, 55] },
    free_task_activity_candidates: [
      { activity: '阅读技术资料', category: 'study', minutes: 25 },
    ],
  };
  fs.writeFileSync(policyPath, JSON.stringify(doc, null, 2), 'utf8');
  return fs.readFileSync(policyPath, 'utf8');
}

test.beforeAll(async () => {
  factoryHandle = await startFactory();
  writeSyntheticPolicy();
});

test.afterAll(async () => {
  if (factoryHandle) {
    await factoryHandle.stop();
    factoryHandle = null;
  }
});

async function openApp(page, context) {
  test.skip(!factoryHandle, 'factory fixture not booted');
  const baseUrl = factoryHandle.baseUrl;
  await context.route('**/*', async (route) => {
    const url = route.request().url();
    if (url.startsWith(baseUrl + '/') || url.startsWith('data:') || url.startsWith('blob:')) {
      return route.continue();
    }
    return route.abort();
  });
  await page.goto(baseUrl + '/', { waitUntil: 'domcontentloaded' });
  await expect(page.locator('#salBootstrapOverlay')).toBeHidden({ timeout: 15000 });
  await expect(page.locator('#gachaBtn')).toBeEnabled({ timeout: 15000 });
  return baseUrl;
}

test('1-2) explicit #rr_dk replacement persists feedback & triggers single non-blocking repeated_replacement clue', async ({ page, context }) => {
  const baseUrl = await openApp(page, context);
  resetTasks([
    { id: 1, name: 'm05-study', minutes: 25, category: 'study' },
    { id: 2, name: 'm05-work', minutes: 25, category: 'work' },
    { id: 3, name: 'm05-exercise', minutes: 25, category: 'exercise' },
  ]);

  // Draw initial card
  const drawResp = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/gacha/draw' && r.request().method() === 'POST',
  );
  await page.click('#gachaBtn');
  expect((await drawResp).status()).toBe(200);
  await expect(page.locator('#gachaResult .drawn-card')).toHaveCount(1);

  // First replacement: select explicit #rr_dk ("不知道，我就是不想做")
  await page.getByRole('button', { name: /换一张/ }).click();
  await expect(page.locator('#replaceReasonBar')).toBeVisible();
  await page.locator('label[for="rr_dk"]').click();
  expect(await page.locator('#rr_dk').isChecked()).toBe(true);

  const rep1 = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/gacha/replace' && r.request().method() === 'POST',
  );
  await page.getByRole('button', { name: /确认换牌/ }).click();
  expect((await rep1).status()).toBe(200);

  const afterFirst = withDb((db) => ({
    rejs: db.prepare('SELECT reason FROM task_rejection_log').all().map((r) => r.reason),
    prompts: db.prepare('SELECT selected_reason, reason_category FROM m05_feedback_prompts').all(),
    anomalies: db.prepare('SELECT anomaly_type FROM m05_anomaly_events').all(),
  }));
  expect(afterFirst.rejs).toEqual(['dont_know_just_unwilling']);
  expect(afterFirst.prompts).toEqual([
    { selected_reason: 'dont_know_just_unwilling', reason_category: 'no_explicit_reason' },
  ]);

  // Second consecutive replacement -> triggers exactly 1 repeated_replacement clue + light hint banner, no blocking modal
  await page.getByRole('button', { name: /换一张/ }).click();
  await page.locator('label[for="rr_low"]').click();
  const rep2 = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/gacha/replace' && r.request().method() === 'POST',
  );
  await page.getByRole('button', { name: /确认换牌/ }).click();
  expect((await rep2).status()).toBe(200);

  const hint = page.locator('#gachaResult .m05-anomaly-hint');
  await expect(hint).toBeVisible();
  await expect(hint).toContainText('想聊聊');

  const afterSecond = withDb((db) => (
    db.prepare("SELECT anomaly_type FROM m05_anomaly_events WHERE anomaly_type='repeated_replacement'").all()
  ));
  expect(afterSecond.length).toBe(1);
});

test('3-4) Agent workbench context export, clipboard fallback, valid preview + pending approval summary (no write), invalid rejection', async ({ page, context }) => {
  const baselinePolicyContent = fs.readFileSync(policyFilePath(), 'utf8');
  const baseUrl = await openApp(page, context);

  resetTasks([
    { id: 1, name: 'wb-alpha', minutes: 25, category: 'study' },
    { id: 2, name: 'wb-beta', minutes: 25, category: 'work' },
  ]);
  // Generate 1 replacement event so context has recent events.
  const drawWait = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/gacha/draw' && r.request().method() === 'POST',
  );
  await page.click('#gachaBtn');
  expect((await drawWait).status()).toBe(200);
  await expect(page.locator('#gachaResult .drawn-card')).toHaveCount(1);
  await page.getByRole('button', { name: /换一张/ }).click();
  await page.locator('label[for="rr_dk"]').click();
  const repWait = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/gacha/replace' && r.request().method() === 'POST',
  );
  await page.getByRole('button', { name: /确认换牌/ }).click();
  expect((await repWait).status()).toBe(200);
  await expect(page.locator('#gachaResult .drawn-card')).toHaveCount(1);

  // Force clipboard rejection in browser context to verify manual fallback works.
  await page.evaluate(() => {
    try {
      Object.defineProperty(navigator, 'clipboard', {
        configurable: true,
        value: {
          writeText: () => Promise.reject(new Error('clipboard denied')),
        },
      });
    } catch (_e) {}
  });

  await page.click('.nav-btn[data-page="config"]');
  await expect(page.locator('#agentWorkbenchOpenBtn')).toBeVisible();
  const ctxResp = page.waitForResponse(
    (r) => r.url().startsWith(baseUrl + '/api/agent-policy/context') && r.request().method() === 'GET',
  );
  await page.click('#agentWorkbenchOpenBtn');
  expect((await ctxResp).status()).toBe(200);
  await expect(page.locator('#agentWorkbenchModal')).toBeVisible();
  await expect(page.locator('#agentWorkbenchContextView')).toHaveValue(/dont_know_just_unwilling/);

  await page.click('#agentWorkbenchCopyFullBtn');
  await expect(page.locator('#agentWorkbenchCopyFallback')).toBeVisible();
  await expect(page.locator('#agentWorkbenchCopyFallbackText')).toHaveValue(/dont_know_just_unwilling/);

  // 4) Invalid proposal -> 400 error message, approval section stays hidden, latest.json untouched
  await page.fill(
    '#agentWorkbenchProposalInput',
    JSON.stringify({
      schema_version: 1,
      version: '2026-12-29.9',
      effect_summary: '非法权重测试，必须被拒绝',
      weights: { 'card_type:free': 2.0 },
    }),
  );
  const badPrev = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/agent-policy/preview' && r.request().method() === 'POST',
  );
  await page.click('#agentWorkbenchPreviewBtn');
  expect((await badPrev).status()).toBe(400);
  await expect(page.locator('#agentWorkbenchPreviewResult')).toContainText('校验未通过');
  await expect(page.locator('#agentWorkbenchApprovalSection')).toBeHidden();
  expect(fs.readFileSync(policyFilePath(), 'utf8')).toBe(baselinePolicyContent);

  // 3) Valid V1 proposal -> preview summary shown -> check confirmation -> pending summary only (latest.json untouched)
  await page.fill(
    '#agentWorkbenchProposalInput',
    JSON.stringify({
      schema_version: 1,
      version: '2026-12-29.2',
      effect_summary: '保持自由卡基准并降低工作类卡相对比例',
      weights: { 'card_type:free': 1.0, 'category:work': 0.5 },
    }),
  );
  const okPrev = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/agent-policy/preview' && r.request().method() === 'POST',
  );
  await page.click('#agentWorkbenchPreviewBtn');
  expect((await okPrev).status()).toBe(200);
  await expect(page.locator('#agentWorkbenchPreviewResult')).toContainText('保持自由卡基准并降低工作类卡相对比例');
  await expect(page.locator('#agentWorkbenchApprovalSection')).toBeVisible();

  await page.check('#agentWorkbenchApproveConfirm');
  await page.click('#agentWorkbenchApproveBtn');
  await expect(page.locator('#agentWorkbenchApprovalReceipt')).toContainText('pending_controller_publish_approval');
  await expect(page.locator('#agentWorkbenchApprovalReceipt')).toContainText('受控发布器');
  await expect(page.locator('#agentWorkbenchRollbackSection')).toBeVisible();

  expect(fs.readFileSync(policyFilePath(), 'utf8')).toBe(baselinePolicyContent);
});

test('5) three real skip_task feedbacks persist same_day_refusal_spike without replacement and surface low-interruption hint', async ({ page, context }) => {
  const baseUrl = await openApp(page, context);
  resetTasks([
    { id: 1, name: 'skip-study', minutes: 25, category: 'study' },
    { id: 2, name: 'skip-work', minutes: 25, category: 'work' },
    { id: 3, name: 'skip-exercise', minutes: 25, category: 'exercise' },
  ]);

  // First two real skip_task posts across distinct tasks/categories -> 201, zero anomalies yet.
  const firstTwo = await page.evaluate(async () => {
    const r1 = await fetch('/api/task-feedback', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        task_id: 1,
        event_type: 'skip_task',
        reason_category: 'other',
        reason_detail: 'dont_know_just_unwilling',
      }),
    });
    const r2 = await fetch('/api/task-feedback', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        task_id: 2,
        event_type: 'skip_task',
        reason_category: 'other',
        reason_detail: 'dont_know_just_unwilling',
      }),
    });
    const anom = await fetch('/api/gacha/anomalies?days=7').then((r) => r.json());
    return {
      s1: r1.status,
      b1: await r1.json(),
      s2: r2.status,
      b2: await r2.json(),
      anom,
    };
  });
  expect(firstTwo.s1).toBe(201);
  expect(firstTwo.s2).toBe(201);
  expect(firstTwo.b1.anomaly_hint).toBeUndefined();
  expect(firstTwo.b2.anomaly_hint).toBeUndefined();
  expect(firstTwo.anom.statistics.total_anomalies).toBe(0);
  expect(firstTwo.anom.statistics.total_rejections).toBe(0);
  expect(firstTwo.anom.statistics.total_refusal_feedbacks).toBe(2);

  // Third skip happens through the real browser UI (draw -> skip -> explicit #taskFbOpt_dk -> confirm)
  const drawResp = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/gacha/draw' && r.request().method() === 'POST',
  );
  await page.click('#gachaBtn');
  expect((await drawResp).status()).toBe(200);
  await expect(page.locator('#gachaResult .drawn-card')).toHaveCount(1);

  await page.locator('#gachaResult button', { hasText: '跳过' }).click();
  await expect(page.locator('#taskFeedbackModal')).toBeVisible();
  await expect(page.locator('#taskFbOpt_dk')).toBeVisible();
  await page.locator('#taskFbOpt_dk').check();

  const thirdFbWait = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/task-feedback' && r.request().method() === 'POST',
  );
  await page.click('#taskFeedbackConfirmBtn');
  const thirdFbResp = await thirdFbWait;
  expect(thirdFbResp.status()).toBe(201);
  const thirdFbBody = await thirdFbResp.json();
  expect(thirdFbBody.saved).toBe(true);
  expect(thirdFbBody.anomaly_hint).toBeTruthy();
  expect(thirdFbBody.anomaly_hint.anomaly_type).toBe('same_day_refusal_spike');

  // Hint remains visible even after renderDrawnCardResult('skipped') updates #gachaResult.
  const hint = page.locator('#gachaResult .m05-anomaly-hint');
  await expect(hint).toBeVisible();
  await expect(hint).toContainText('想聊聊');

  // Verify persisted anomaly with zero replacements in DB.
  const anomAfter = await page.evaluate(() => fetch('/api/gacha/anomalies?days=7').then((r) => r.json()));
  expect(anomAfter.statistics.total_rejections).toBe(0);
  expect(anomAfter.statistics.total_refusal_feedbacks).toBe(3);
  expect(
    anomAfter.anomalies.some((a) => a.anomaly_type === 'same_day_refusal_spike' && a.anomaly_key.endsWith('|total')),
  ).toBe(true);

  const rejectionCount = withDb((db) => db.prepare('SELECT COUNT(*) AS n FROM task_rejection_log').get().n);
  expect(rejectionCount).toBe(0);

  // Dismiss works cleanly without re-appearing.
  await hint.locator('[data-m05-dismiss-hint="1"]').click();
  await expect(hint).toHaveCount(0);
});

test('6) workbench full prompt and clipboard fallback export policy history, task feedback breakdown/events, and handle empty input', async ({ page, context }) => {
  const histDir = path.join(path.dirname(policyFilePath()), 'history');
  const histEntryPath = path.join(histDir, '000001-2026-10-21.1-abcdef123456.json');

  try {
    fs.mkdirSync(histDir, { recursive: true });
    fs.writeFileSync(
      histEntryPath,
      JSON.stringify({
        sequence: 1,
        new_version: '2026-10-21.1',
        previous_version: '2026-10-20.1',
        published_at: '2026-10-21T12:00:00Z',
        effect_summary: '初始化合成策略：维持自由卡中性并略降工作类比例',
      }, null, 2),
      'utf8',
    );

    const baseUrl = await openApp(page, context);
    resetTasks([
      { id: 1, name: 'ctx-study', minutes: 25, category: 'study' },
      { id: 2, name: 'ctx-work', minutes: 25, category: 'work' },
    ]);

    const fbPost = await page.evaluate(async () => {
      const r1 = await fetch('/api/task-feedback', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          task_id: 1,
          event_type: 'skip_task',
          reason_category: 'state_issue',
          reason_detail: 'tired_today',
          completion_status: 'skipped',
        }),
      });
      const r2 = await fetch('/api/task-feedback', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          task_id: 2,
          event_type: 'finish_on_time',
          reason_category: 'other',
        }),
      });
      return { s1: r1.status, s2: r2.status };
    });
    expect(fbPost).toEqual({ s1: 201, s2: 201 });

    // Force clipboard rejection to verify fallback receives identical full prompt.
    await page.evaluate(() => {
      try {
        Object.defineProperty(navigator, 'clipboard', {
          configurable: true,
          value: {
            writeText: () => Promise.reject(new Error('clipboard denied')),
          },
        });
      } catch (_e) {}
    });

    await page.click('.nav-btn[data-page="config"]');
    await expect(page.locator('#agentWorkbenchOpenBtn')).toBeVisible();
    const ctxResp = page.waitForResponse(
      (r) => r.url().startsWith(baseUrl + '/api/agent-policy/context') && r.request().method() === 'GET',
    );
    await page.click('#agentWorkbenchOpenBtn');
    expect((await ctxResp).status()).toBe(200);
    await expect(page.locator('#agentWorkbenchModal')).toBeVisible();

    const fullPrompt = await page.locator('#agentWorkbenchContextView').inputValue();
    expect(fullPrompt).toContain('## 策略历史版本');
    expect(fullPrompt).toContain('版本 2026-10-21.1（前序：2026-10-20.1）');
    expect(fullPrompt).toContain('初始化合成策略：维持自由卡中性并略降工作类比例');
    expect(fullPrompt).toContain('2026-10-21T12:00:00Z');
    expect(fullPrompt).toContain('任务反馈事件总计：2（分类分布：finish_on_time=1，skip_task=1）');
    expect(fullPrompt).toContain('### 近期任务反馈事件');
    expect(fullPrompt).toContain('task#1 [study] 事件=skip_task 状态=skipped 原因=state_issue / tired_today @ ');
    expect(fullPrompt).toContain('task#2 [work] 事件=finish_on_time 状态=- 原因=other @ ');
    expect(fullPrompt).toContain('schema_version=1');
    expect(fullPrompt).toContain('effect_summary');
    expect(fullPrompt).toContain('[0, 1]');
    expect(fullPrompt).toContain('policy');
    expect(fullPrompt).toContain('受控发布器');
    expect(fullPrompt).toContain('禁止自动发布');

    await page.click('#agentWorkbenchCopyFullBtn');
    await expect(page.locator('#agentWorkbenchCopyFallback')).toBeVisible();
    expect(await page.locator('#agentWorkbenchCopyFallbackText').inputValue()).toBe(fullPrompt);

    // Empty input / empty history safe rendering
    fs.rmSync(histDir, { recursive: true, force: true });
    resetTasks([]);
    const emptyCtxResp = page.waitForResponse(
      (r) => r.url().startsWith(baseUrl + '/api/agent-policy/context') && r.request().method() === 'GET',
    );
    await page.click('#agentWorkbenchRefreshCtxBtn');
    expect((await emptyCtxResp).status()).toBe(200);

    const emptyPrompt = await page.locator('#agentWorkbenchContextView').inputValue();
    expect(emptyPrompt).toContain('## 策略历史版本');
    expect(emptyPrompt).toContain('暂无历史版本');
    expect(emptyPrompt).toContain('任务反馈事件总计：0（分类分布：暂无）');
    expect(emptyPrompt).toContain('不得虚构');
    expect(emptyPrompt).toContain('schema_version=1');
    expect(emptyPrompt).toContain('受控发布器');
    expect(emptyPrompt).toContain('禁止自动发布');
    expect(emptyPrompt).not.toContain('undefined');
    expect(emptyPrompt).not.toContain('null');
    expect(emptyPrompt).not.toContain('NaN');

    await page.click('#agentWorkbenchCopyFullBtn');
    await expect(page.locator('#agentWorkbenchCopyFallback')).toBeVisible();
    expect(await page.locator('#agentWorkbenchCopyFallbackText').inputValue()).toBe(emptyPrompt);
  } finally {
    fs.rmSync(histDir, { recursive: true, force: true });
  }
});
