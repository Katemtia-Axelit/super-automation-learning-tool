/**
 * tests/e2e/gacha-96-realpage.spec.js
 *
 * Issue #96: real-Chromium acceptance for the gacha card flow.
 *
 * Everything runs against the existing synthetic Factory fixture
 * (tests/e2e/factory-sandbox-server.py --print-url) in a %TEMP% root: the
 * real Flask Factory entry (run_app.py), the real frontend (src/index.html +
 * static allowlist) and a synthetic SQLite. No project data, notes, config or
 * production database is ever read or written.
 *
 * Contract:
 *   - Real DOM controls only (#gachaBtn, #gachaTimeInput, the card's
 *     "换一张" button, #replaceReasonBar radio + "确认换牌",
 *     #discardPileOpenBtn + .discard-restore-btn). No direct API call stands
 *     in for a scenario.
 *   - Isolated DB deltas are read from the synthetic SQLite in the temp root
 *     with node:sqlite.
 *   - Scenarios: actual draw, repeated replacement while eligible
 *     alternatives remain, exhaustion (current card kept, zero side
 *     effects), and due discard restore followed by a draw.
 *
 * Run:
 *   npx playwright test gacha-96-realpage.spec.js --config tests/e2e/playwright.config.js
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

/**
 * Boot the synthetic Factory and resolve its base URL + temp root.
 * Mirrors the cleanup contract of factory-realpage-safe.spec.js: on Windows
 * the grandchild run_app.py keeps the temp dir as CWD, so it must be killed
 * explicitly before the directory can be removed.
 */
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
      reject(new Error(
        `factory fixture exited early rc=${code}\nstdout:\n${stdoutAll}\nstderr:\n${stderrAll}`,
      ));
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
      child.removeListener('exit', () => {});
      const tmpdir = tmpMatch ? tmpMatch[1].trim() : null;
      const grandchildPid = pidMatch ? parseInt(pidMatch[1], 10) : null;

      resolve({
        baseUrl: urlMatch[1],
        tmpdir,
        stop: () => new Promise((stopResolve) => {
          try {
            if (grandchildPid) process.kill(grandchildPid, 'SIGKILL');
          } catch (_e) { /* already gone */ }
          try { child.kill(); } catch (_e) { /* already gone */ }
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
      try { child.kill(); } catch (_e) { /* noop */ }
      reject(new Error(
        `factory fixture did not print URL within ${CHROMIUM_TIMEOUT}ms\nstdout:\n${stdoutAll}\nstderr:\n${stderrAll}`,
      ));
    }, CHROMIUM_TIMEOUT);
  });
}

let factoryHandle = null;

// ---------------------------------------------------------------------------
// Synthetic DB helpers (node:sqlite, temp root only)
// ---------------------------------------------------------------------------

function syntheticDbPath() {
  if (!factoryHandle || !factoryHandle.tmpdir) {
    throw new Error('synthetic root unknown; refuse to touch any database');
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

/**
 * Replace every task with an explicit, deterministic synthetic fixture.
 * Each entry: {id, name, minutes?, is_unlocked?, completed?,
 * in_discard_pile?, next_available_at?}.
 */
function resetTasks(tasks) {
  withDb((db) => {
    const existingTables = new Set(
      db.prepare("SELECT name FROM sqlite_master WHERE type='table'")
        .all()
        .map((row) => row.name),
    );
    // Every table with a FK to tasks must be cleared first (behaviour events
    // from earlier scenarios reference the tasks we are replacing). Discover
    // them from the live schema instead of hard-coding a list.
    const referencing = Array.from(existingTables).filter((name) => name !== 'tasks').filter((name) => {
      const info = db.prepare(`PRAGMA foreign_key_list("${name}")`).all();
      return info.some((fk) => fk.table === 'tasks');
    });
    for (const table of referencing) {
      db.exec(`DELETE FROM "${table}"`);
    }
    for (const extraTable of ['gacha_records', 'task_rejection_log', 'timer_sessions', 'task_feedback_events']) {
      if (existingTables.has(extraTable)) {
        db.exec(`DELETE FROM "${extraTable}"`);
      }
    }
    db.exec('DELETE FROM tasks');
    const insert = db.prepare(
      'INSERT INTO tasks (id,name,estimated_time,category,task_type,priority,is_unlocked,'
      + 'completed,completed_count,in_discard_pile,draw_count_today,refusal_count,'
      + 'next_available_at,prerequisite_ids) '
      + 'VALUES (?,?,?,?,?,?,?,?,?,?,0,0,?,?)',
    );
    for (const t of tasks) {
      insert.run(
        t.id,
        t.name,
        t.minutes === null ? null : (t.minutes === undefined ? 25 : t.minutes),
        t.category === undefined ? 'daily' : t.category,
        t.task_type === undefined ? 'standard' : t.task_type,
        t.priority === undefined ? 5 : t.priority,
        t.is_unlocked === undefined ? 1 : t.is_unlocked,
        t.completed === undefined ? 0 : t.completed,
        t.completed_count === undefined ? 0 : t.completed_count,
        t.in_discard_pile === undefined ? 0 : t.in_discard_pile,
        t.next_available_at === undefined ? null : t.next_available_at,
        '[]',
      );
    }
  });
}

function ledgerSnapshot() {
  return withDb((db) => ({
    drawCounters: db.prepare('SELECT COALESCE(SUM(draw_count_today),0) AS n FROM tasks').get().n,
    refusalCounters: db.prepare('SELECT COALESCE(SUM(refusal_count),0) AS n FROM tasks').get().n,
    rejectionRows: db.prepare('SELECT COUNT(*) AS n FROM task_rejection_log').get().n,
    gachaRows: db.prepare('SELECT COUNT(*) AS n FROM gacha_records').get().n,
    feedbackRows: db.prepare('SELECT COUNT(*) AS n FROM task_completion_feedback').get().n,
  }));
}

function taskRow(id) {
  return withDb((db) => db.prepare(
    'SELECT draw_count_today, refusal_count, completed, completed_count, in_discard_pile, next_available_at '
    + 'FROM tasks WHERE id=?',
  ).get(id));
}

function writeSyntheticPolicy(overrides) {
  const policyDir = path.join(factoryHandle.tmpdir, 'root', 'data', 'agent-policy');
  fs.mkdirSync(policyDir, { recursive: true });
  const doc = Object.assign({
    schema_version: 1,
    version: '2026-10-21.1',
    approved_by_user: true,
    approved_at: '2026-10-21T12:00:00Z',
    free_task_time_strategy: { options: [25, 55] },
    free_task_activity_candidates: [
      { activity: '策略学习阅读', category: 'study', minutes: 25 },
    ],
  }, overrides || {});
  fs.writeFileSync(path.join(policyDir, 'latest.json'), JSON.stringify(doc, null, 2), 'utf8');
}

// ---------------------------------------------------------------------------
// Lifecycle
// ---------------------------------------------------------------------------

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

async function installSafetyRoutes(context, baseUrl) {
  await context.route('**/*', async (route) => {
    const url = route.request().url();
    if (url.startsWith(baseUrl + '/')) return route.continue();
    if (url.startsWith('data:') || url.startsWith('blob:')) return route.continue();
    return route.abort();
  });
}

/** Load the real page and wait until the gacha controls are usable. */
async function openGacha(page, context) {
  test.skip(!factoryHandle, 'factory fixture not booted');
  const baseUrl = factoryHandle.baseUrl;
  await installSafetyRoutes(context, baseUrl);
  await page.goto(baseUrl + '/', { waitUntil: 'domcontentloaded' });
  await expect(page.locator('#salBootstrapOverlay')).toBeHidden({ timeout: 15000 });
  await expect(page.locator('#gachaBtn')).toBeEnabled({ timeout: 15000 });
  await expect(page.locator('#gachaResult .drawn-card')).toHaveCount(0);
  return baseUrl;
}

async function drawOnce(page, baseUrl) {
  const response = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/gacha/draw' && r.request().method() === 'POST',
  );
  await page.click('#gachaBtn');
  const result = await response;
  expect(result.status()).toBe(200);
  await expect(page.locator('#gachaResult .drawn-card')).toHaveCount(1);
  const card = page.locator('#gachaResult .drawn-card');
  const id = Number(await card.getAttribute('data-task-id'));
  expect(Number.isInteger(id) && id > 0).toBe(true);
  return { id, card };
}

async function replaceOnce(page, baseUrl, expectedStatus) {
  await page.getByRole('button', { name: /换一张/ }).click();
  await expect(page.locator('#replaceReasonBar')).toBeVisible();
  // The radio input itself is visually hidden; its <label> is the real control.
  await page.locator('label[for="rr_low"]').click();
  expect(await page.locator('#rr_low').isChecked()).toBe(true);
  const response = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/gacha/replace' && r.request().method() === 'POST',
  );
  await page.getByRole('button', { name: /确认换牌/ }).click();
  const result = await response;
  expect(result.status()).toBe(expectedStatus);
  return result;
}

// ---------------------------------------------------------------------------
// Scenarios
// ---------------------------------------------------------------------------

test('A) actual draw through the real button issues one card and one draw counter', async ({ page, context }) => {
  const baseUrl = await openGacha(page, context);
  resetTasks([
    { id: 1, name: 'draw-alpha', minutes: 10 },
    { id: 2, name: 'draw-beta', minutes: 20 },
    { id: 3, name: 'draw-gamma', minutes: 30 },
  ]);
  const before = ledgerSnapshot();

  const { id } = await drawOnce(page, baseUrl);

  expect([1, 2, 3]).toContain(id);
  const after = ledgerSnapshot();
  // The draw records one issuance row and bumps the drawn card's counter (no rejection/feedback/refusal writes).
  expect(after.drawCounters).toBe(before.drawCounters + 1);
  expect(after.gachaRows).toBe(before.gachaRows + 1);
  expect(after.rejectionRows).toBe(before.rejectionRows);
  expect(after.feedbackRows).toBe(before.feedbackRows);
  expect(after.refusalCounters).toBe(before.refusalCounters);
  expect(taskRow(id).draw_count_today).toBe(1);
});

test('B) repeated replacement while eligible alternatives remain', async ({ page, context }) => {
  const baseUrl = await openGacha(page, context);
  resetTasks([
    { id: 1, name: 'chain-alpha', minutes: 10 },
    { id: 2, name: 'chain-beta', minutes: 20 },
    { id: 3, name: 'chain-gamma', minutes: 30 },
  ]);

  const { id: firstId } = await drawOnce(page, baseUrl);
  const seen = [firstId];

  // Two successful replacements: 3 eligible tasks, current card excluded.
  for (let round = 0; round < 2; round += 1) {
    const previousId = seen[seen.length - 1];
    const previousRefusal = Number(taskRow(previousId).refusal_count);
    const previousRejections = ledgerSnapshot().rejectionRows;

    await replaceOnce(page, baseUrl, 200);
    await expect(page.locator('#gachaResult .drawn-card')).toHaveCount(1);
    const newId = Number(
      await page.locator('#gachaResult .drawn-card').getAttribute('data-task-id'),
    );

    expect(newId).not.toBe(previousId);
    expect(seen).not.toContain(newId);
    seen.push(newId);
    // The replaced card is recorded exactly once per replace.
    expect(Number(taskRow(previousId).refusal_count)).toBe(previousRefusal + 1);
    expect(ledgerSnapshot().rejectionRows).toBe(previousRejections + 1);
  }
  expect(new Set(seen).size).toBe(3);
});

test('C) exhaustion keeps the current card and writes no side effects', async ({ page, context }) => {
  const baseUrl = await openGacha(page, context);
  resetTasks([
    { id: 1, name: 'exhaust-alpha', minutes: 10 },
    { id: 2, name: 'exhaust-beta', minutes: 20 },
  ]);

  const { id: firstId } = await drawOnce(page, baseUrl);
  // 2 eligible tasks: the first replace succeeds with the only alternative.
  await replaceOnce(page, baseUrl, 200);
  const secondId = Number(
    await page.locator('#gachaResult .drawn-card').getAttribute('data-task-id'),
  );
  expect(secondId).not.toBe(firstId);

  // Chain exhausted: the only other task is already in the chain.
  const before = ledgerSnapshot();
  const cardBefore = await page.locator('#gachaResult .drawn-card').getAttribute('data-task-id');
  const refusalsBefore = taskRow(secondId).refusal_count;

  await replaceOnce(page, baseUrl, 404);

  // Same displayed card, still rendered, no ledger/counter/feedback writes.
  await expect(page.locator('#gachaResult .drawn-card')).toHaveCount(1);
  const cardAfter = await page.locator('#gachaResult .drawn-card').getAttribute('data-task-id');
  expect(cardAfter).toBe(cardBefore);
  expect(ledgerSnapshot()).toEqual(before);
  expect(taskRow(secondId).refusal_count).toBe(refusalsBefore);
});

test('D) due discarded task is restored through the modal and can then be drawn', async ({ page, context }) => {
  const baseUrl = await openGacha(page, context);
  const past = new Date(Date.now() - 3 * 24 * 3600 * 1000).toISOString();
  resetTasks([
    // Every other task is completed -> not drawable, not in the discard modal.
    { id: 1, name: 'blocked-done-a', minutes: 10, completed: 1 },
    { id: 2, name: 'blocked-done-b', minutes: 20, completed: 1 },
    // The only drawable task is hidden in the discard pile until restored.
    { id: 4, name: 'due-discarded', minutes: 20, in_discard_pile: 1, next_available_at: past },
  ]);

  // The discard pile UI lives on the tasks page; navigate there for real.
  await page.click('.nav-btn[data-page="tasks"]');
  await expect(page.locator('#page-tasks')).toHaveClass(/active/);

  // Restore via the real discard-pile modal + real restore button.
  page.on('dialog', (dialog) => { dialog.accept(); });
  await page.click('#discardPileOpenBtn');
  await expect(page.locator('#discardPileModal')).toBeVisible();
  const restoreBtn = page.locator('.discard-restore-btn[data-id="4"]');
  await expect(restoreBtn).toBeVisible({ timeout: 10000 });
  const restoreResponse = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/discard-pile/4/restore' && r.request().method() === 'POST',
  );
  await restoreBtn.click();
  expect((await restoreResponse).status()).toBe(200);
  expect(taskRow(4).in_discard_pile).toBe(0);
  // Close the modal so it cannot intercept the draw click.
  await page.click('#discardPileCloseBtn');

  // Back to the gacha page and draw with the real button.
  await page.click('.nav-btn[data-page="gacha"]');
  await expect(page.locator('#page-gacha')).toHaveClass(/active/);
  await expect(page.locator('#gachaBtn')).toBeEnabled({ timeout: 15000 });
  const { id } = await drawOnce(page, baseUrl);
  // Task 4 is the only drawable card after the restore.
  expect(id).toBe(4);
  expect(taskRow(4).draw_count_today).toBe(1);
});

test('E) visible/drawn 15/45 pool boundaries, future exclusion, and empty-pool fallback', async ({ page, context }) => {
  const future = new Date(Date.now() + 3 * 24 * 3600 * 1000).toISOString();
  resetTasks([
    { id: 1, name: 'bound-14', minutes: 14 },
    { id: 2, name: 'bound-15', minutes: 15 },
    { id: 3, name: 'bound-44', minutes: 44 },
    { id: 4, name: 'bound-45', minutes: 45 },
    { id: 5, name: 'future-5', minutes: 5, next_available_at: future },
  ]);
  const baseUrl = await openGacha(page, context);

  const detail = await page.evaluate(async () => {
    const r = await fetch('/api/gacha/pools/detail');
    return r.json();
  });
  expect(detail.fragment.tasks.map((t) => t.id)).toEqual([1]);
  expect(detail.tomato.tasks.map((t) => t.id).sort((a, b) => a - b)).toEqual([2, 3]);
  expect(detail.deep.tasks.map((t) => t.id)).toEqual([4]);

  // Empty fragment pool falls back to eligible 60-min card, never future 5-min card.
  resetTasks([
    { id: 5, name: 'future-5', minutes: 5, next_available_at: future },
    { id: 6, name: 'fallback-60', minutes: 60 },
  ]);
  const { id } = await drawOnce(page, baseUrl);
  expect(id).toBe(6);
});

test('F) micro and goal card accept, timer completion, feedback, and care modal', async ({ page, context }) => {
  resetTasks([
    { id: 7, name: 'micro-task', minutes: 10, task_type: 'micro', category: 'study' },
  ]);
  const baseUrl = await openGacha(page, context);

  const { id, card } = await drawOnce(page, baseUrl);
  expect(id).toBe(7);
  expect(await card.getAttribute('data-card-type')).toBe('micro');

  const timerStart = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/timer/start' && r.request().method() === 'POST',
  );
  await card.locator('button[onclick^="startTask"]').click();
  expect((await timerStart).status()).toBe(200);
  await expect(card.locator('button[onclick^="confirmComplete"]')).toBeVisible();

  const completeReq = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/tasks/7/complete' && r.request().method() === 'POST',
  );
  await card.locator('button[onclick^="confirmComplete"]').click();
  expect((await completeReq).status()).toBe(200);
  await expect(page.locator('#feedbackModal')).toBeVisible({ timeout: 10000 });
  await page.click('#feedbackSubmitBtn');
  await expect(page.locator('#careModal')).toBeVisible({ timeout: 10000 });
  await page.click('#careRestBtn');

  const row = taskRow(7);
  expect(row.completed).toBe(1);
  expect(row.in_discard_pile).toBe(1);

  // Verify goal card type renders cleanly too.
  resetTasks([
    { id: 8, name: 'goal-task', minutes: 12, task_type: 'goal', category: 'work' },
  ]);
  const goalDraw = await drawOnce(page, baseUrl);
  expect(goalDraw.id).toBe(8);
  expect(await goalDraw.card.getAttribute('data-card-type')).toBe('goal');
});

test('G) free card explicit study/entertainment categories, interruption persistence across reload, no duplicate abandon_task, and separate stats', async ({ page, context }) => {
  writeSyntheticPolicy();
  resetTasks([
    { id: 9, name: 'free-main-loop', minutes: 10, task_type: 'free', category: 'other' },
  ]);
  const baseUrl = await openGacha(page, context);

  // 1. Draw free card: verify policy dispatchability & updated copy
  const drawRespPromise = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/gacha/draw' && r.request().method() === 'POST',
  );
  await page.click('#gachaBtn');
  const drawResp = await drawRespPromise;
  expect(drawResp.status()).toBe(200);
  const drawnJson = await drawResp.json();
  expect(drawnJson.task.free_card_dispatchable).toBe(true);
  expect([25, 55]).toContain(drawnJson.task.effective_minutes);

  const card = page.locator('#gachaResult .drawn-card');
  await expect(card).toHaveCount(1);
  expect(await card.getAttribute('data-card-type')).toBe('free');
  expect(await card.textContent()).not.toContain('即将上线');

  // 2. Open accept form -> "帮我选" -> explicit category populated without auto-starting
  await card.locator('button[onclick^="startTask"]').click();
  await expect(page.locator('#freeCardAcceptForm_9_activity')).toBeVisible();
  const suggestResp = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/gacha/free-card/suggestion' && r.request().method() === 'GET',
  );
  await page.click('#freeCardAcceptForm_9_suggest');
  expect((await suggestResp).status()).toBe(200);
  await expect(page.locator('#freeCardAcceptForm_9_activity')).toHaveValue('策略学习阅读');
  await expect(page.locator('#freeCardAcceptForm_9_category')).toHaveValue('study');

  // Switch to explicit entertainment + custom activity and start timer
  await page.fill('#freeCardAcceptForm_9_activity', '看一集纪录片');
  await page.selectOption('#freeCardAcceptForm_9_category', 'entertainment');
  const acceptStart = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/timer/start' && r.request().method() === 'POST',
  );
  const acceptEvt = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/task-feedback' && r.request().method() === 'POST',
  );
  await card.locator('.free-card-accept-form button.pri').click();
  expect((await acceptStart).status()).toBe(200);
  expect((await acceptEvt).status()).toBe(201);

  // 3. Reload while running -> recover dock -> open end form -> interrupt with reason -> verify NO duplicate abandon_task & NO completion
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.locator('#gachaBtn')).toBeEnabled({ timeout: 15000 });
  await expect(page.locator('#timerDockActive')).toBeVisible({ timeout: 15000 });
  await page.click('#timerDockStopBtn');
  await expect(page.locator('#freeCardEndForm_9_interrupted')).toBeVisible({ timeout: 10000 });
  await expect(page.locator('#freeCardEndForm_9_activity')).toHaveValue('看一集纪录片');
  await expect(page.locator('#freeCardEndForm_9_category')).toHaveValue('entertainment');
  await page.fill('#freeCardEndForm_9_reason', '临时快递');
  await page.locator('label[for="freeCardEndForm_9_interrupted"]').click();

  let extraFeedbackPosts = 0;
  const onReq = (req) => {
    if (req.url() === baseUrl + '/api/task-feedback' && req.method() === 'POST') {
      extraFeedbackPosts += 1;
    }
  };
  page.on('request', onReq);
  const timerComplete = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/timer/complete' && r.request().method() === 'POST',
  );
  await page.click('#freeCardEndForm_9_save');
  expect((await timerComplete).status()).toBe(200);
  await page.waitForTimeout(500);
  page.off('request', onReq);
  expect(extraFeedbackPosts).toBe(0);

  // Reload again and verify persisted DB state + separated stats display
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.locator('#gachaBtn')).toBeEnabled({ timeout: 15000 });
  await expect(page.locator('#statOutcomeEntertainment')).toContainText('0完成/1中断', { timeout: 10000 });
  await expect(page.locator('#statOutcomeStudy')).toContainText('0完成/0中断');

  const afterInterruptDb = withDb((db) => ({
    abandonCount: db.prepare("SELECT COUNT(*) AS n FROM task_feedback_events WHERE task_id=9 AND event_type='abandon_task'").get().n,
    sessionRow: db.prepare('SELECT status, result, reason FROM timer_sessions ORDER BY id DESC LIMIT 1').get(),
  }));
  expect(afterInterruptDb.abandonCount).toBe(1);
  expect(afterInterruptDb.sessionRow.status).toBe('ended');
  expect(afterInterruptDb.sessionRow.result).toBe('abandoned');
  const parsedReason = JSON.parse(afterInterruptDb.sessionRow.reason);
  expect(parsedReason.activity).toBe('看一集纪录片');
  expect(parsedReason.reason).toBe('临时快递');
  expect(parsedReason.category).toBe('entertainment');
  const rowAfterInterrupt = taskRow(9);
  expect(rowAfterInterrupt.completed).toBe(0);
  expect(rowAfterInterrupt.in_discard_pile).toBe(0);
  expect(rowAfterInterrupt.completed_count).toBe(0);

  // 4. Redraw same free card (not discarded/completed), accept & finish smoothly with explicit study category
  const redraw = await drawOnce(page, baseUrl);
  expect(redraw.id).toBe(9);
  await redraw.card.locator('button[onclick^="startTask"]').click();
  await page.fill('#freeCardAcceptForm_9_activity', '高数习题');
  await page.selectOption('#freeCardAcceptForm_9_category', 'study');
  const start2 = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/timer/start' && r.request().method() === 'POST',
  );
  await redraw.card.locator('.free-card-accept-form button.pri').click();
  expect((await start2).status()).toBe(200);

  await redraw.card.locator('button[onclick^="openFreeCardEndForm"]').click();
  await page.locator('label[for="freeCardEndForm_9_smooth"]').click();
  const smoothComplete = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/tasks/9/complete' && r.request().method() === 'POST',
  );
  await page.click('#freeCardEndForm_9_save');
  expect((await smoothComplete).status()).toBe(200);

  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.locator('#statOutcomeStudy')).toContainText('1完成/0中断', { timeout: 10000 });
  await expect(page.locator('#statOutcomeEntertainment')).toContainText('0完成/1中断');
  const rowAfterSmooth = taskRow(9);
  expect(rowAfterSmooth.completed).toBe(1);
  expect(rowAfterSmooth.in_discard_pile).toBe(1);
});
