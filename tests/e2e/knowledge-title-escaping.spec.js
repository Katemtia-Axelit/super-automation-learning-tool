/**
 * tests/e2e/knowledge-title-escaping.spec.js
 *
 * Issue #99: the knowledge note title must be escaped via the injected
 * escapeHtml owner before innerHTML concatenation, while the original path
 * remains intact for API operations.
 *
 * Fully synthetic isolated browser test:
 *   - page origin pinned to http://test.local/ (never the live Flask server)
 *   - /api/knowledge/* answered with mocked JSON (no production DB / notes /
 *     config is read or written)
 *   - the real static/core/ui/xss.js supplies the escapeHtml implementation
 *   - the real static/modules/knowledge/index.js ESM owner is loaded in the
 *     browser with injected api / toast / mdToHtml / escapeHtml dependencies
 *
 * Run:
 *   npx playwright test tests/e2e/knowledge-title-escaping.spec.js --config tests/e2e/playwright.config.js --output <temp dir>
 */

const { test, expect } = require('@playwright/test');
const path = require('path');
const fs = require('fs');

const PROJECT_ROOT = path.resolve(__dirname, '..', '..');
const KNOWLEDGE_MODULE = path.join(PROJECT_ROOT, 'static', 'modules', 'knowledge', 'index.js');
const XSS_MODULE = path.join(PROJECT_ROOT, 'static', 'core', 'ui', 'xss.js');
const HARNESS_ORIGIN = 'http://test.local';
const HARNESS_URL = HARNESS_ORIGIN + '/';

const HOSTILE_TITLE = 'notes/A <img src=x onerror="window.__injected=true"> & "B" \'C\'';
const ORDINARY_TITLE = 'notes/ordinary-course.md';
const CONTENT_PREFIX = HARNESS_ORIGIN + '/api/knowledge/note-content/';

function buildHarnessHtml() {
  return '<!doctype html><html><head><meta charset="utf-8"><title>knowledge title escaping harness</title></head>'
    + '<body>'
    + '<div id="catList"></div><div id="noteList"></div>'
    + '<div id="knowTitle"></div><div id="knowActions"></div><div id="knowContent"></div>'
    + '<button id="openCurrentInObsidianBtn" type="button">open</button>'
    + '</body></html>';
}

/** Mirror the classic-layer wiring for the Obsidian button (app.entry.js:920). */
function bindHarnessButtons(page) {
  return page.evaluate(() => {
    const btn = document.getElementById('openCurrentInObsidianBtn');
    btn.addEventListener('click', function () { window.__knowledgeOwner.openCurrentInObsidian(); });
  });
}

/**
 * Serve the real ESM owner as a blob-backed module from the real source text,
 * then import it in the browser. No duplicate implementation of the module.
 */
async function installOwnerModule(page) {
  const source = fs.readFileSync(KNOWLEDGE_MODULE, 'utf8');
  await page.evaluate(async (src) => {
    const blob = new Blob([src], { type: 'text/javascript' });
    const mod = await import(URL.createObjectURL(blob));
    window.__createKnowledgeOwner = mod.createKnowledgeOwner;
  }, source);
}

async function installHarness(page) {
  const pageErrors = [];
  const apiCalls = [];
  const contentRequests = [];
  const obsidianBodies = [];
  page.on('pageerror', (e) => pageErrors.push(e.message));

  await page.route('**/*', async (route) => {
    const url = route.request().url();
    if (url === HARNESS_URL || url === HARNESS_ORIGIN) {
      return route.fulfill({
        status: 200,
        contentType: 'text/html; charset=utf-8',
        body: buildHarnessHtml(),
      });
    }
    if (url.startsWith(CONTENT_PREFIX)) {
      contentRequests.push(decodeURIComponent(url.slice(CONTENT_PREFIX.length)));
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ content: '**synthetic**' }),
      });
    }
    if (url === HARNESS_ORIGIN + '/api/knowledge/open-in-obsidian') {
      obsidianBodies.push(JSON.parse(route.request().postData()));
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ ok: true }),
      });
    }
    return route.abort();
  });

  await page.goto(HARNESS_URL, { waitUntil: 'domcontentloaded', timeout: 10000 });
  // Real single-source escapeHtml implementation (static/core/ui/xss.js).
  await page.addScriptTag({ path: XSS_MODULE });
  await installOwnerModule(page);

  await page.evaluate((titles) => {
    window.__injected = false;
    window.__apiCalls = [];
    window.escapeHtml = window.SAL.core.ui.xss.escapeHtml;
    window.__knowledgeOwner = window.__createKnowledgeOwner({
      api: async function (url, opts) {
        window.__apiCalls.push(url);
        if (url === '/api/knowledge/categories') {
          return [{ id: 'c1', name: 'synthetic', count: 2 }];
        }
        if (url === '/api/knowledge/notes') {
          return [
            { name: 'hostile', category: 'synthetic', path: titles.hostile },
            { name: 'ordinary', category: 'synthetic', path: titles.ordinary },
          ];
        }
        if (url.indexOf('/api/knowledge/note-content/') === 0) {
          const r = await fetch(url);
          return await r.json();
        }
        if (url === '/api/knowledge/open-in-obsidian') {
          const r = await fetch(url, Object.assign({}, opts, {
            headers: { 'Content-Type': 'application/json' },
          }));
          return await r.json();
        }
        throw new Error('unexpected API call: ' + url);
      },
      toast: function () {},
      mdToHtml: function (md) { return '<p>' + md + '</p>'; },
      escapeHtml: window.SAL.core.ui.xss.escapeHtml,
    });
  }, { hostile: HOSTILE_TITLE, ordinary: ORDINARY_TITLE });
  await bindHarnessButtons(page);

  return { pageErrors, contentRequests, obsidianBodies };
}

test('issue #99: hostile knowledge title renders as text; icon, raw path and ordinary titles preserved', async ({ page }) => {
  const { pageErrors, contentRequests, obsidianBodies } = await installHarness(page);

  // Drive the real UI path: loadCategories -> loadCategoryNotes -> note click -> loadNote.
  await page.evaluate(() => window.__knowledgeOwner.loadCategories());
  await expect(page.locator('#noteList .note-item')).toHaveCount(2, { timeout: 10000 });
  await page.click('#noteList .note-item:has-text("hostile")');

  await expect(page.locator('#knowTitle i.fa-solid.fa-file-lines')).toHaveCount(1);
  await expect(page.locator('#knowTitle img')).toHaveCount(0);
  await expect(page.locator('#knowTitle [onerror]')).toHaveCount(0);
  expect(await page.evaluate(() => window.__injected)).toBe(false);

  // Icon markup stays intact; the raw title (including HTML metacharacters)
  // is displayed verbatim as text, not interpreted as markup.
  const hostileText = await page.locator('#knowTitle').textContent();
  expect(hostileText).toBe(' ' + HOSTILE_TITLE);
  expect(await page.locator('#knowTitle').innerHTML()).toContain('&lt;img src=x onerror=');

  // API operations still use the original, unescaped path.
  expect(await page.evaluate(() => window.__knowledgeOwner.getState().currentNotePath))
    .toBe(HOSTILE_TITLE);
  expect(await page.evaluate(() => window.__apiCalls))
    .toContain('/api/knowledge/note-content/' + encodeURIComponent(HOSTILE_TITLE));
  expect(contentRequests).toContain(HOSTILE_TITLE);
  await page.click('#openCurrentInObsidianBtn');
  await expect.poll(() => obsidianBodies.length).toBe(1);
  expect(obsidianBodies[0]).toEqual({ file_path: HOSTILE_TITLE });

  // Ordinary titles still render with the icon and no injected element.
  await page.click('#noteList .note-item:has-text("ordinary")');
  await expect(page.locator('#knowTitle')).toHaveText(' ' + ORDINARY_TITLE);
  expect(await page.locator('#knowTitle').textContent()).toBe(' ' + ORDINARY_TITLE);
  await expect(page.locator('#knowTitle i.fa-solid.fa-file-lines')).toHaveCount(1);
  await expect(page.locator('#knowTitle img')).toHaveCount(0);
  expect(contentRequests).toContain(ORDINARY_TITLE);
  expect(await page.evaluate(() => window.__injected)).toBe(false);

  expect(pageErrors).toEqual([]);
});
