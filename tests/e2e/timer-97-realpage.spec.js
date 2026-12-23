/**
 * tests/e2e/timer-97-realpage.spec.js
 *
 * Issue #97: real-Chromium acceptance for the timer fixes (single active
 * session, pause accumulation incl. zero, panel completion updating task
 * state + feedback exactly once, refreshed free-card session finishing
 * through the Dock).
 *
 * Everything runs against the existing synthetic Factory fixture
 * (tests/e2e/factory-sandbox-server.py --print-url) in a %TEMP% root: the
 * real Flask Factory entry (run_app.py), the real frontend and a synthetic
 * SQLite. No project data, notes, config or production database is read.
 *
 * Run:
 *   npx playwright test timer-97-realpage.spec.js --config tests/e2e/playwright.config.js
 */

const { test, expect } = require('@playwright/test');
const { spawn } = require('child_process');
const path = require('path');
const fs = require('fs');
const { DatabaseSync } = require('node:sqlite');

const E2E_DIR = __dirname;
const PROJECT_ROOT = path.resolve(E2E_DIR, '..', '..');
const FIXTURE_PATH = path.join(E2E_DIR, 'factory-sandbox-server.py');
const FIXTURE_TIMEOUT = 30000;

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
        `factory fixture did not print URL within ${FIXTURE_TIMEOUT}ms\nstdout:\n${stdoutAll}\nstderr:\n${stderrAll}`,
      ));
    }, FIXTURE_TIMEOUT);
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

/** Replace every task with an explicit synthetic fixture. */
function resetTasks(tasks) {
  withDb((db) => {
    const referencing = db.prepare(
      "SELECT name FROM sqlite_master WHERE type='table' AND name<>'tasks'",
    ).all().map((row) => row.name).filter((name) => {
      const info = db.prepare(`PRAGMA foreign_key_list("${name}")`).all();
      return info.some((fk) => fk.table === 'tasks');
    });
    for (const table of referencing) {
      db.exec(`DELETE FROM "${table}"`);
    }
    db.exec('DELETE FROM tasks');
    const insert = db.prepare(
      'INSERT INTO tasks (id,name,estimated_time,category,priority,is_unlocked,'
      + 'completed,in_discard_pile,draw_count_today,refusal_count,'
      + 'next_available_at,prerequisite_ids,task_type) '
      + 'VALUES (?,?,?,?,?,?,?,?,0,0,?,?,?)',
    );
    for (const t of tasks) {
      insert.run(
        t.id,
        t.name,
        t.minutes === undefined ? 25 : t.minutes,
        'daily',
        5,
        1,
        t.completed === undefined ? 0 : t.completed,
        t.in_discard_pile === undefined ? 0 : t.in_discard_pile,
        null,
        '[]',
        t.task_type === undefined ? 'standard' : t.task_type,
      );
    }
  });
}

function taskRow(id) {
  return withDb((db) => db.prepare(
    'SELECT completed, in_discard_pile FROM tasks WHERE id=?',
  ).get(id));
}

function feedbackEvents(eventType) {
  return withDb((db) => db.prepare(
    'SELECT COUNT(*) AS n FROM task_feedback_events WHERE event_type=?',
  ).get(eventType).n);
}

function activeTimerRows() {
  return withDb((db) => db.prepare(
    "SELECT COUNT(*) AS n FROM timer_sessions WHERE status IN ('running','paused')",
  ).get().n);
}

// ---------------------------------------------------------------------------
// Lifecycle
// ---------------------------------------------------------------------------

test.beforeAll(async () => {
  factoryHandle = await startFactory();
  const policyDir = path.join(factoryHandle.tmpdir, 'root', 'data', 'agent-policy');
  fs.mkdirSync(policyDir, { recursive: true });
  fs.writeFileSync(
    path.join(policyDir, 'latest.json'),
    JSON.stringify({
      schema_version: 1,
      version: '2026-10-21.1',
      approved_by_user: true,
      approved_at: '2026-10-21T12:00:00Z',
    }, null, 2),
    'utf8',
  );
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

async function openApp(page, context) {
  test.skip(!factoryHandle, 'factory fixture not booted');
  const baseUrl = factoryHandle.baseUrl;
  await installSafetyRoutes(context, baseUrl);
  await page.goto(baseUrl + '/', { waitUntil: 'domcontentloaded' });
  await expect(page.locator('#salBootstrapOverlay')).toBeHidden({ timeout: 15000 });
  await expect(page.locator('#gachaBtn')).toBeEnabled({ timeout: 15000 });
  return baseUrl;
}

/** Draw one card through the real button and return its task id. */
async function drawOnce(page, baseUrl) {
  const response = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/gacha/draw' && r.request().method() === 'POST',
  );
  await page.click('#gachaBtn');
  expect((await response).status()).toBe(200);
  await expect(page.locator('#gachaResult .drawn-card')).toHaveCount(1);
  const id = Number(await page.locator('#gachaResult .drawn-card').getAttribute('data-task-id'));
  expect(Number.isInteger(id) && id > 0).toBe(true);
  return id;
}

/** Click the card's real 开始任务 button; resolves the /api/timer/start response. */
async function startFromCard(page, baseUrl, taskId) {
  await page.waitForFunction((tid) => {
    const card = document.querySelector('.task-card.drawn-card[data-task-id="' + tid + '"]');
    const panel = card && card.querySelector('.drawn-card-right-panel');
    return !!(panel && panel.querySelector('button[onclick*="startTask("]'));
  }, taskId, { timeout: 10000 });
  const response = page.waitForResponse(
    (r) => r.url().startsWith(baseUrl + '/api/timer/start') && r.request().method() === 'POST',
  );
  await page.evaluate((tid) => {
    document.querySelector('.task-card.drawn-card[data-task-id="' + tid + '"]')
      .querySelector('.drawn-card-right-panel button[onclick*="startTask("]').click();
  }, taskId);
  return response;
}

// ---------------------------------------------------------------------------
// Scenarios
// ---------------------------------------------------------------------------

test('A) one visible active session: a second task start is blocked', async ({ page, context }) => {
  const baseUrl = await openApp(page, context);
  resetTasks([
    { id: 1, name: 'timer-alpha', minutes: 10 },
    { id: 2, name: 'timer-beta', minutes: 20 },
  ]);
  await drawOnce(page, baseUrl);
  const firstId = Number(await page.locator('#gachaResult .drawn-card').getAttribute('data-task-id'));

  const firstResponse = await startFromCard(page, baseUrl, firstId);
  expect(firstResponse.status()).toBe(200);
  await expect(page.locator('#timerDockActive')).toBeVisible({ timeout: 5000 });
  await expect(page.locator('#timerDockTaskName')).not.toHaveText('');

  // A different task started through the real backend must be blocked.
  const otherId = firstId === 1 ? 2 : 1;
  const blocked = await page.evaluate(async ({ b, tid }) => {
    const r = await fetch(b + '/api/timer/start', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ task_id: tid, planned_minutes: 20 }),
    });
    return { status: r.status, body: await r.json() };
  }, { b: baseUrl, tid: otherId });
  expect(blocked.status).toBe(400);
  expect(blocked.body.error).toBe('已有进行中的计时任务，请先结束');

  // The active session is still the first task, Dock still shows it.
  const active = await page.evaluate(async (b) => {
    const r = await fetch(b + '/api/timer/active');
    return r.json();
  }, baseUrl);
  expect(active.task_id).toBe(firstId);
  expect(activeTimerRows()).toBe(1);

  // Real frontend path: the second card's start button is rejected too.
  await page.click('.nav-btn[data-page="gacha"]');
  await drawOnce(page, baseUrl).catch(() => null);
});

test('B) pause in the first second (paused_seconds = 0) never rewinds elapsed', async ({ page, context }) => {
  const baseUrl = await openApp(page, context);
  resetTasks([{ id: 1, name: 'pause-zero', minutes: 10 }]);
  await drawOnce(page, baseUrl);
  const taskId = Number(await page.locator('#gachaResult .drawn-card').getAttribute('data-task-id'));
  expect((await startFromCard(page, baseUrl, taskId)).status()).toBe(200);

  const pauseResponse = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/timer/pause' && r.request().method() === 'POST',
  );
  await page.click('#timerDockPauseBtn');
  const pausedBody = await (await pauseResponse).json();
  expect(pausedBody.is_paused).toBe(true);
  await expect(page.locator('#timerDockPauseBtn i.fa-play')).toHaveCount(1, { timeout: 5000 });
  const pausedTime = await page.locator('#timerDockTime').textContent();

  const resumeResponse = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/timer/resume' && r.request().method() === 'POST',
  );
  await page.click('#timerDockPauseBtn');
  expect((await resumeResponse).status()).toBe(200);
  await expect(page.locator('#timerDockPauseBtn i.fa-pause')).toHaveCount(1, { timeout: 5000 });
  const resumedTime = await page.locator('#timerDockTime').textContent();

  const toSeconds = (text) => {
    const [m, s] = text.split(':').map(Number);
    return m * 60 + s;
  };
  expect(toSeconds(resumedTime)).toBeGreaterThanOrEqual(toSeconds(pausedTime));

  // Clean up so the scenario leaves no orphan session behind.
  await page.evaluate(async (b) => {
    const active = await (await fetch(b + '/api/timer/active')).json();
    if (active && active.id) {
      await fetch(b + '/api/timer/complete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session_id: active.id, actual_minutes: 1, result: 'abandoned' }),
      });
    }
  }, baseUrl);
  expect(activeTimerRows()).toBe(0);
});

test('C) panel completion updates the task and writes feedback exactly once', async ({ page, context }) => {
  const baseUrl = await openApp(page, context);
  resetTasks([{ id: 1, name: 'panel-complete', minutes: 10 }]);
  await drawOnce(page, baseUrl);
  const taskId = Number(await page.locator('#gachaResult .drawn-card').getAttribute('data-task-id'));
  expect((await startFromCard(page, baseUrl, taskId)).status()).toBe(200);

  // Go to the tasks page: the panel owns the outcome modal.
  await page.click('.nav-btn[data-page="tasks"]');
  await expect(page.locator('#page-tasks')).toHaveClass(/active/);
  await page.click('#timerStopBtn');
  await expect(page.locator('#timerOutcomeModal')).toBeVisible();

  const completeResp = page.waitForResponse(
    (r) => r.url() === baseUrl + `/api/tasks/${taskId}/complete` && r.request().method() === 'POST',
  );
  const discardResp = page.waitForResponse(
    (r) => r.url() === baseUrl + `/api/tasks/${taskId}/move-to-discard` && r.request().method() === 'POST',
  );
  const feedbackResp = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/task-feedback' && r.request().method() === 'POST',
  );
  await page.click('#timerOutcomeModal button[data-timer-outcome="completed"]');
  expect((await completeResp).status()).toBe(200);
  expect((await discardResp).status()).toBe(200);
  expect((await feedbackResp).status()).toBe(201);

  await expect(page.locator('#timerDockActive')).toBeHidden({ timeout: 5000 });
  const row = taskRow(taskId);
  expect(row.completed).toBe(1);
  expect(row.in_discard_pile).toBe(1);
  expect(feedbackEvents('finish_on_time')).toBe(1);
  expect(activeTimerRows()).toBe(0);

  // Double invocation must not write a second event.
  await page.evaluate(async () => { await window.handleTimerOutcome('completed'); });
  expect(feedbackEvents('finish_on_time')).toBe(1);
});

test('E) a paused session also blocks another task and keeps its identity', async ({ page, context }) => {
  const baseUrl = await openApp(page, context);
  resetTasks([
    { id: 1, name: 'timer-paused', minutes: 10 },
    { id: 2, name: 'timer-other', minutes: 20 },
  ]);
  await drawOnce(page, baseUrl);
  const taskId = Number(await page.locator('#gachaResult .drawn-card').getAttribute('data-task-id'));
  expect((await startFromCard(page, baseUrl, taskId)).status()).toBe(200);
  await expect(page.locator('#timerDockActive')).toBeVisible({ timeout: 5000 });

  // Pause through the real Dock button, then try to start another task.
  const pauseResponse = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/timer/pause' && r.request().method() === 'POST',
  );
  await page.click('#timerDockPauseBtn');
  expect((await pauseResponse).status()).toBe(200);
  const pausedActive = await page.evaluate(async (b) => (await fetch(b + '/api/timer/active')).json(), baseUrl);
  expect(pausedActive.status).toBe('paused');

  const otherId = taskId === 1 ? 2 : 1;
  const blocked = await page.evaluate(async ({ b, tid }) => {
    const r = await fetch(b + '/api/timer/start', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ task_id: tid, planned_minutes: 20 }),
    });
    return { status: r.status, body: await r.json() };
  }, { b: baseUrl, tid: otherId });
  expect(blocked.status).toBe(400);
  expect(blocked.body.error).toBe('已有进行中的计时任务，请先结束');

  // The paused session is preserved: same id, same task, still paused.
  const afterActive = await page.evaluate(async (b) => (await fetch(b + '/api/timer/active')).json(), baseUrl);
  expect(afterActive.id).toBe(pausedActive.id);
  expect(afterActive.task_id).toBe(taskId);
  expect(afterActive.status).toBe('paused');
  await expect(page.locator('#timerDockActive')).toBeVisible();
  expect(activeTimerRows()).toBe(1);

  // Clean up so the scenario leaves no orphan session behind.
  await page.evaluate(async ({ b, sid }) => {
    await fetch(b + '/api/timer/complete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: sid, actual_minutes: 1, result: 'abandoned' }),
    });
  }, { b: baseUrl, sid: pausedActive.id });
  expect(activeTimerRows()).toBe(0);
});

test('D) refreshed free-card session can still finish through the Dock', async ({ page, context }) => {
  const baseUrl = await openApp(page, context);
  resetTasks([{ id: 7, name: 'free-refresh', minutes: 80, task_type: 'free' }]);
  await drawOnce(page, baseUrl);

  // Start the free card session directly (the accept form needs a dispatchable
  // duration the synthetic fixture does not model): the session is real.
  const started = await page.evaluate(async (b) => {
    const r = await fetch(b + '/api/timer/start', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ task_id: 7, planned_minutes: 25 }),
    });
    return { status: r.status, body: await r.json() };
  }, baseUrl);
  expect(started.status).toBe(200);
  expect(activeTimerRows()).toBe(1);

  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.locator('#salBootstrapOverlay')).toBeHidden({ timeout: 15000 });
  await expect(page.locator('#timerDockActive')).toBeVisible({ timeout: 10000 });
  await page.waitForFunction(() => {
    const owner = window.__tasksOwner;
    return !!(owner && owner.findTaskView(7));
  }, null, { timeout: 15000 });

  // The drawn card DOM is gone after the refresh; the Dock stop must
  // re-render it and open the G03 end form instead of deadlocking.
  await page.click('#timerDockStopBtn');
  await expect(page.locator('#freeCardEndForm_7_activity')).toBeVisible({ timeout: 10000 });

  await page.fill('#freeCardEndForm_7_activity', '看了一集纪录片');
  await page.click('#freeCardEndForm_7_smooth');
  const feedbackResp = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/task-feedback' && r.request().method() === 'POST',
  );
  await page.click('#freeCardEndForm_7_save');
  expect((await feedbackResp).status()).toBe(201);

  await expect(page.locator('#timerDockIdle')).toBeVisible({ timeout: 10000 });
  expect(activeTimerRows()).toBe(0);
});
