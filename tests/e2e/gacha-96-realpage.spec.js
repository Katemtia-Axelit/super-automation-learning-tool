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
    // Every table with a FK to tasks must be cleared first (behaviour events
    // from earlier scenarios reference the tasks we are replacing). Discover
    // them from the live schema instead of hard-coding a list.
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
      + 'next_available_at,prerequisite_ids) '
      + 'VALUES (?,?,?,?,?,?,?,?,0,0,?,?)',
    );
    for (const t of tasks) {
      insert.run(
        t.id,
        t.name,
        t.minutes === null ? null : (t.minutes === undefined ? 25 : t.minutes),
        'daily',
        5,
        t.is_unlocked === undefined ? 1 : t.is_unlocked,
        t.completed === undefined ? 0 : t.completed,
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
    'SELECT draw_count_today, refusal_count, in_discard_pile, next_available_at '
    + 'FROM tasks WHERE id=?',
  ).get(id));
}

// ---------------------------------------------------------------------------
// Lifecycle
// ---------------------------------------------------------------------------

test.beforeAll(async () => {
  factoryHandle = await startFactory();
  // Same synthetic approved-policy unlock as factory-realpage-safe.spec.js.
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
  // The draw itself only bumps the drawn card's counter (no ledger rows).
  expect(after.drawCounters).toBe(before.drawCounters + 1);
  expect(after.rejectionRows).toBe(before.rejectionRows);
  expect(after.gachaRows).toBe(before.gachaRows);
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
