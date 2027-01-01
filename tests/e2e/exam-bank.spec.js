/**
 * tests/e2e/exam-bank.spec.js
 *
 * Synthetic real-Chromium E2E for the authorized local Exam Bank feature
 * running against the isolated Factory sandbox (factory-sandbox-server.py).
 * Never reads or writes production DB, src/notes/**, or config/config.json.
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

function withDb(fn) {
  if (!factoryHandle || !factoryHandle.tmpdir) throw new Error('synthetic root unknown');
  const dbPath = path.join(factoryHandle.tmpdir, 'root', 'data', 'synthetic.sqlite3');
  const db = new DatabaseSync(dbPath);
  try {
    db.exec('PRAGMA busy_timeout = 5000');
    return fn(db);
  } finally {
    db.close();
  }
}

test.beforeAll(async () => {
  factoryHandle = await startFactory();
});

test.afterAll(async () => {
  if (factoryHandle) {
    await factoryHandle.stop();
    factoryHandle = null;
  }
});

async function openExamBank(page, context) {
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
  await page.click('.nav-btn[data-page="exam-bank"]');
  await expect(page.locator('#page-exam-bank')).toHaveClass(/active/);
  return baseUrl;
}

test('synthetic import -> redacted practice -> hint transition -> grade & pending -> reload -> correction linkage', async ({ page, context }) => {
  const pageErrors = [];
  page.on('pageerror', (err) => pageErrors.push(String(err)));

  const baseUrl = await openExamBank(page, context);

  const syntheticImport = {
    items: [
      {
        namespace: 'synthetic.e2e',
        external_id: 'obj-1',
        version: 1,
        chapter: 'E2E-Ch1',
        question_type: 'single',
        stem: 'Synthetic E2E <img src=x onerror=window.__xss=1> 3 + 4 = ?',
        options: [
          { key: 'A', text: '6' },
          { key: 'B', text: '7' },
        ],
        reference_answer: 'B',
        explanation: 'SECRET_EXPLANATION_SHOULD_NOT_LEAK_BEFORE_SUBMIT',
        provenance: { source_type: 'local_synthetic', source_ref: 'e2e://obj-1' },
        rights_status: 'self_authored',
        tags: ['e2e', 'math'],
      },
      {
        namespace: 'synthetic.e2e',
        external_id: 'subj-1',
        version: 1,
        chapter: 'E2E-Ch1',
        question_type: 'short_answer',
        stem: 'Synthetic short answer: why keep attempts immutable?',
        reference_answer: 'Auditability.',
        explanation: 'SECRET_SHORT_EXPLANATION',
        provenance: { source_type: 'local_synthetic', source_ref: 'e2e://subj-1' },
        rights_status: 'unknown',
        tags: ['e2e', 'audit'],
      },
    ],
  };

  await page.fill('#examBankImportInput', JSON.stringify(syntheticImport));
  const importWait = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/exam-bank/import' && r.request().method() === 'POST',
  );
  await page.click('#examBankImportBtn');
  expect((await importWait).status()).toBe(201);

  await expect(page.locator('#examBankQuestionList')).toContainText('synthetic.e2e:obj-1');
  await expect(page.locator('#examBankQuestionList')).toContainText('版权状态：未知版权');
  await expect(page.locator('#examBankQuestionList')).toContainText('可见性：私有');
  await expect(page.locator('#examBankQuestionList')).not.toContainText('·');
  // XSS guard check: payload stays text, never executes
  expect(await page.evaluate(() => Boolean(window.__xss))).toBe(false);

  // Start chapter practice session
  await page.selectOption('#examBankMode', 'chapter');
  await page.fill('#examBankSessionChapter', 'E2E-Ch1');
  const sessWait = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/exam-bank/sessions' && r.request().method() === 'POST',
  );
  await page.click('#examBankStartBtn');
  expect((await sessWait).status()).toBe(201);

  await expect(page.locator('#ebSessionHintBadge')).toContainText('独立作答');
  const preSubmitText = await page.locator('#examBankSessionPanel').innerText();
  expect(preSubmitText).not.toContain('SECRET_EXPLANATION_SHOULD_NOT_LEAK_BEFORE_SUBMIT');
  expect(preSubmitText).not.toContain('SECRET_SHORT_EXPLANATION');

  // Submit objective question wrong ('A') independently with optional metadata (0, false, XSS reason)
  const objCard = page.locator('[data-eb-session-question]').filter({ hasText: 'synthetic.e2e:obj-1' });
  await objCard.locator('input[type="radio"][value="A"]').check();
  await objCard.locator('input[id^="eb_conf_"]').fill('0');
  await objCard.locator('select[id^="eb_self_eval_"]').selectOption('false');
  await objCard.locator('input[id^="eb_err_reason_"]').fill('<img src=x onerror=window.__metaXss=1> typo');
  const att1Wait = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/exam-bank/attempts' && r.request().method() === 'POST',
  );
  await objCard.locator('[data-eb-submit]').click();
  expect((await att1Wait).status()).toBe(201);

  await expect(objCard.locator('[data-eb-original-grading]')).toContainText('原始自动判分：回答错误（0 分）');
  await expect(objCard.locator('[data-eb-original-grading] .badge.bg-red')).toContainText('回答错误（0 分）');
  await expect(objCard.locator('[data-eb-effective-correction]')).toHaveCount(0);
  await expect(objCard).toContainText('independent');
  await expect(objCard).toContainText('SECRET_EXPLANATION_SHOULD_NOT_LEAK_BEFORE_SUBMIT');
  await expect(objCard.locator('[data-eb-attempt-meta]')).toContainText('把握度：0');
  await expect(objCard.locator('[data-eb-attempt-meta]')).toContainText('自评：false（自评错误）');
  await expect(objCard.locator('[data-eb-meta-reason]')).toContainText('<img src=x onerror=window.__metaXss=1> typo');
  expect(await page.evaluate(() => Boolean(window.__metaXss))).toBe(false);
  // Second question still redacted before its submission
  expect(await page.locator('#examBankSessionPanel').innerText()).not.toContain('SECRET_SHORT_EXPLANATION');

  // Request explicit hint on subjective question -> server-side transition to hinted
  const subjCard = page.locator('[data-eb-session-question]').filter({ hasText: 'synthetic.e2e:subj-1' });
  const hintWait = page.waitForResponse(
    (r) => r.url().includes('/api/exam-bank/sessions/') && r.url().endsWith('/hint') && r.request().method() === 'POST',
  );
  await subjCard.locator('[data-eb-hint]').click();
  expect((await hintWait).status()).toBe(200);
  await expect(page.locator('#ebSessionHintBadge')).toContainText('已使用提示');
  await expect(subjCard.locator('[data-eb-hint-cue]')).toBeVisible();

  // Submit subjective answer with omitted metadata -> pending_review (unscored) + 未填写
  await subjCard.locator('textarea').fill('Preserves audit trail.');
  const att2Wait = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/exam-bank/attempts' && r.request().method() === 'POST',
  );
  await subjCard.locator('[data-eb-submit]').click();
  expect((await att2Wait).status()).toBe(201);
  await expect(subjCard.locator('[data-eb-original-grading]')).toContainText('原始自动判分：待人工复核（未计客观分）');
  await expect(subjCard.locator('[data-eb-original-grading] .badge')).toHaveCount(0);
  await expect(subjCard).toContainText('hinted');
  await expect(subjCard.locator('[data-eb-attempt-meta]')).toContainText('把握度：未填写');
  await expect(subjCard.locator('[data-eb-attempt-meta]')).toContainText('自评：未填写');
  await expect(page.locator('#examBankSessionPanel')).not.toContainText('·');

  // Reload page & verify server-backed session, metadata & M03 records survive restart/reload
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.locator('#salBootstrapOverlay')).toBeHidden({ timeout: 15000 });
  await page.click('.nav-btn[data-page="exam-bank"]');
  await expect(page.locator('#ebSessionHintBadge')).toContainText('已使用提示');
  await expect(page.locator('#examBankSessionPanel')).toContainText('SECRET_EXPLANATION_SHOULD_NOT_LEAK_BEFORE_SUBMIT');

  // Append unique correction event via UI on objective card
  const objAfterReload = page.locator('[data-eb-session-question]').filter({ hasText: 'synthetic.e2e:obj-1' });
  await expect(objAfterReload.locator('[data-eb-attempt-meta]')).toContainText('把握度：0');
  await expect(objAfterReload.locator('[data-eb-attempt-meta]')).toContainText('自评：false（自评错误）');
  await expect(objAfterReload.locator('[data-eb-meta-reason]')).toContainText('<img src=x onerror=window.__metaXss=1> typo');
  expect(await page.evaluate(() => Boolean(window.__metaXss))).toBe(false);

  await objAfterReload.locator('[data-eb-correct-toggle]').click();
  await objAfterReload.locator('select[id^="ebCorrCorrect_"]').selectOption('1');
  await objAfterReload.locator('input[id^="ebCorrReason_"]').fill('e2e manual correction');
  const corrWait = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/exam-bank/events/correct' && r.request().method() === 'POST',
  );
  await objAfterReload.locator('[data-eb-correct-submit]').click();
  expect((await corrWait).status()).toBe(201);
  await expect(objAfterReload.locator('[data-eb-original-grading]')).toContainText('原始自动判分：回答错误（0 分）');
  await expect(objAfterReload.locator('[data-eb-original-grading] .badge')).toHaveCount(0);
  await expect(objAfterReload.locator('[data-eb-effective-correction]')).toContainText('最新人工更正：标记为正确（1 分，人工更正，非确定性判分）');
  await expect(objAfterReload.locator('[data-eb-effective-correction] .badge')).toHaveCount(0);
  await expect(objAfterReload.locator('[data-eb-correction-history]')).toContainText('更正理由：e2e manual correction');
  await expect(objAfterReload.locator('[data-eb-correction-history]')).toContainText('原记录把握度：0');
  await expect(objAfterReload.locator('[data-eb-correction-history]')).toContainText('原记录自评：false（自评错误）');
  expect(await page.evaluate(() => Boolean(window.__metaXss))).toBe(false);

  // Reload after correction and verify real session API shape + separate original vs human correction rendering
  const sessionAfterCorrWait = page.waitForResponse(
    (r) => r.url().startsWith(baseUrl + '/api/exam-bank/sessions/') &&
      r.request().method() === 'GET' &&
      !r.url().endsWith('/hint'),
  );
  await page.reload({ waitUntil: 'domcontentloaded' });
  const sessionAfterCorrRes = await sessionAfterCorrWait;
  expect(sessionAfterCorrRes.status()).toBe(200);
  const sessionAfterCorr = await sessionAfterCorrRes.json();
  const objAttempt = (sessionAfterCorr.questions || [])
    .find((q) => q.question_key === 'synthetic.e2e:obj-1')?.attempt;
  expect(objAttempt).toBeTruthy();
  expect(objAttempt.original_grading_status).toBe('graded');
  expect(objAttempt.original_is_correct).toBe(0);
  expect(objAttempt.effective_grading_status).toBe('graded');
  expect(objAttempt.effective_is_correct).toBe(1);
  expect('grading_status' in objAttempt).toBe(false);
  expect('is_correct' in objAttempt).toBe(false);

  await expect(page.locator('#salBootstrapOverlay')).toBeHidden({ timeout: 15000 });
  await page.click('.nav-btn[data-page="exam-bank"]');
  const objAfterCorrReload = page.locator('[data-eb-session-question]').filter({ hasText: 'synthetic.e2e:obj-1' });
  await expect(objAfterCorrReload.locator('[data-eb-original-grading]')).toContainText('原始自动判分：回答错误（0 分）');
  await expect(objAfterCorrReload.locator('[data-eb-original-grading] .badge')).toHaveCount(0);
  await expect(objAfterCorrReload.locator('[data-eb-effective-correction]')).toContainText('最新人工更正：标记为正确（1 分，人工更正，非确定性判分）');
  await expect(objAfterCorrReload.locator('[data-eb-effective-correction] .badge')).toHaveCount(0);
  await expect(objAfterCorrReload.locator('[data-eb-correction-history]')).toContainText('更正理由：e2e manual correction');
  await expect(objAfterCorrReload.locator('[data-eb-attempt-meta]')).toContainText('把握度：0');
  await expect(objAfterCorrReload.locator('[data-eb-attempt-meta]')).toContainText('自评：false（自评错误）');
  await expect(objAfterCorrReload.locator('[data-eb-meta-reason]')).toContainText('<img src=x onerror=window.__metaXss=1> typo');
  expect(await page.evaluate(() => Boolean(window.__metaXss))).toBe(false);

  // DB invariants check: 2 attempts, 2+ M03 self_reported records, 1 correction event
  const dbCounts = withDb((db) => ({
    attempts: db.prepare('SELECT COUNT(*) AS n FROM exam_attempts').get().n,
    corrections: db.prepare("SELECT COUNT(*) AS n FROM exam_bank_events WHERE event_type='attempt_corrected'").get().n,
    confirmedM03: db.prepare("SELECT COUNT(*) AS n FROM records WHERE contribution_status='confirmed' AND provenance_source='exam_bank'").get().n,
    selfReportedM03: db.prepare("SELECT COUNT(*) AS n FROM records WHERE contribution_status='self_reported' AND provenance_source='exam_bank'").get().n,
    objMeta: db.prepare("SELECT confidence, self_evaluation, error_reason FROM exam_attempts WHERE question_key='synthetic.e2e:obj-1'").get(),
    subjMeta: db.prepare("SELECT confidence, self_evaluation, error_reason FROM exam_attempts WHERE question_key='synthetic.e2e:subj-1'").get(),
  }));
  expect(dbCounts.attempts).toBe(2);
  expect(dbCounts.corrections).toBe(1);
  expect(dbCounts.confirmedM03).toBe(0);
  expect(dbCounts.selfReportedM03).toBe(3);
  expect(dbCounts.objMeta.confidence).toBe(0);
  expect(dbCounts.objMeta.self_evaluation).toBe(0);
  expect(dbCounts.objMeta.error_reason).toBe('<img src=x onerror=window.__metaXss=1> typo');
  expect(dbCounts.subjMeta.confidence).toBeNull();
  expect(dbCounts.subjMeta.self_evaluation).toBeNull();
  expect(dbCounts.subjMeta.error_reason).toBeNull();

  // Normal (ordinary correct) state: plain theme text, no badge or error emphasis, no middle-dot separator
  const normalImport = {
    items: [
      {
        namespace: 'synthetic.e2e',
        external_id: 'obj-ok-1',
        version: 1,
        chapter: 'E2E-Ch2',
        question_type: 'single',
        stem: 'Synthetic E2E normal correct: 2 + 2 = ?',
        options: [
          { key: 'A', text: '3' },
          { key: 'B', text: '4' },
        ],
        reference_answer: 'B',
        explanation: '2 + 2 = 4',
        provenance: { source_type: 'local_synthetic', source_ref: 'e2e://obj-ok-1' },
        rights_status: 'self_authored',
        tags: ['e2e', 'normal'],
      },
    ],
  };
  await page.fill('#examBankImportInput', JSON.stringify(normalImport));
  const normalImportWait = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/exam-bank/import' && r.request().method() === 'POST',
  );
  await page.click('#examBankImportBtn');
  expect((await normalImportWait).status()).toBe(201);

  await page.selectOption('#examBankMode', 'chapter');
  await page.fill('#examBankSessionChapter', 'E2E-Ch2');
  const normalSessWait = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/exam-bank/sessions' && r.request().method() === 'POST',
  );
  await page.click('#examBankStartBtn');
  expect((await normalSessWait).status()).toBe(201);

  const normalCard = page.locator('[data-eb-session-question]').filter({ hasText: 'synthetic.e2e:obj-ok-1' });
  await normalCard.locator('input[type="radio"][value="B"]').check();
  const normalAttWait = page.waitForResponse(
    (r) => r.url() === baseUrl + '/api/exam-bank/attempts' && r.request().method() === 'POST',
  );
  await normalCard.locator('[data-eb-submit]').click();
  expect((await normalAttWait).status()).toBe(201);

  await expect(normalCard.locator('[data-eb-original-grading]')).toContainText('原始自动判分：回答正确（1 分）');
  await expect(normalCard.locator('[data-eb-original-grading] .badge')).toHaveCount(0);
  await expect(normalCard.locator('[data-eb-effective-correction]')).toHaveCount(0);
  await expect(page.locator('#examBankSessionPanel .badge')).toHaveCount(0);
  await expect(page.locator('#examBankSessionPanel')).not.toContainText('·');
  expect(pageErrors).toEqual([]);
});
