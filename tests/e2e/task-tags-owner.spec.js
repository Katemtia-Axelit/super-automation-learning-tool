/**
 * tests/e2e/task-tags-owner.spec.js
 *
 * #110 / FE-4 浏览器验收：标签的 **唯一可写 owner** 是 `window.__tasksOwner`。
 *
 * Server fixture: tests/e2e/factory-sandbox-server.py
 *   - 100% %TEMP% 合成根 + 127.0.0.1:<random> 端口
 *   - 生产 DB / notes / config 永远不会被触碰
 *
 * 覆盖的用户路径：
 *  1. 选择一个 **非默认** 标签（不是初始 null），列表被该标签筛选；
 *  2. 离开任务页再回来，筛选与同一批任务数据仍然一致；
 *  3. 编辑并保存一个任务（PUT /api/tasks/<id> 带 tags），
 *     重新加载后该任务的标签不丢失；
 *  4. 全程只有一个可写 owner：`window.__tasksOwner`，没有第二份可写快照。
 */

const { test, expect } = require('@playwright/test');
const { spawn } = require('child_process');
const path = require('path');
const fs = require('fs');

const E2E_DIR = __dirname;
const FIXTURE_PATH = path.join(E2E_DIR, 'factory-sandbox-server.py');

function startFactory() {
  const py = process.platform === 'win32' ? 'python' : 'python3';
  const venvPy = path.join(
    path.resolve(E2E_DIR, '..', '..'), '.venv', 'Scripts', 'python.exe',
  );
  const candidate = fs.existsSync(venvPy) ? venvPy : py;

  const child = spawn(
    candidate,
    ['-B', FIXTURE_PATH, '--print-url'],
    { cwd: E2E_DIR, stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true },
  );

  let stdoutAll = '';
  let stderrAll = '';
  child.stdout.on('data', (c) => { stdoutAll += c.toString(); });
  child.stderr.on('data', (c) => { stderrAll += c.toString(); });

  return new Promise((resolve, reject) => {
    let resolved = false;
    const onExit = (code) => {
      if (resolved) return;
      resolved = true;
      reject(new Error(`factory fixture exited early rc=${code}\n${stdoutAll}\n${stderrAll}`));
    };
    child.once('exit', onExit);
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
      child.removeListener('exit', onExit);
      const tmpdir = tmpMatch ? tmpMatch[1].trim() : null;
      const grandchildPid = pidMatch ? parseInt(pidMatch[1], 10) : null;
      resolve({
        baseUrl: urlMatch[1],
        tmpdir,
        stop: () => new Promise((done) => {
          if (grandchildPid) {
            try { process.kill(grandchildPid, 'SIGKILL'); } catch (_e) { /* noop */ }
          }
          setTimeout(() => { try { child.kill(); } catch (_e) { /* noop */ } }, 200);
          const purge = () => {
            if (!tmpdir) return;
            try {
              fs.rmSync(tmpdir, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
            } catch (_e) { /* noop */ }
          };
          setTimeout(purge, 400);
          setTimeout(() => { purge(); done(); }, 4000);
        }),
      });
    }, 100);
    setTimeout(() => {
      if (resolved) return;
      resolved = true;
      clearInterval(timer);
      child.kill();
      reject(new Error(`fixture did not print URL\n${stdoutAll}\n${stderrAll}`));
    }, 30000);
  });
}

let handle = null;

test.beforeAll(async () => {
  handle = await startFactory();
});

test.afterAll(async () => {
  if (handle) {
    await handle.stop();
    handle = null;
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

async function seedTaggedTask(baseUrl) {
  // 两个标签 + 一个带非默认标签的任务，全部经真实 HTTP 写入合成库。
  const tagIds = [];
  for (const name of ['owner-tag-a', 'owner-tag-b']) {
    const resp = await fetch(baseUrl + '/api/tags', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name }),
    });
    expect(resp.status, 'POST /api/tags ' + name).toBeLessThan(300);
  }
  const taskResp = await fetch(baseUrl + '/api/tasks', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      name: 'OWNER-E2E',
      category: 'study',
      estimated_time: 20,
      tags: ['owner-tag-a'],
    }),
  });
  expect(taskResp.status).toBe(201);
  const task = await taskResp.json();
  const tags = await (await fetch(baseUrl + '/api/tags')).json();
  for (const t of tags) tagIds.push(t.id);
  return { taskId: task.id, tagId: tags.find((t) => t.name === 'owner-tag-a').id };
}

test.describe('#110 标签唯一 owner 浏览器路径', () => {
  test('选择非默认标签 → 离开再回来 → 编辑保存后标签仍在', async ({ page, context }) => {
    const baseUrl = handle.baseUrl;
    await installSafetyRoutes(context, baseUrl);
    const { taskId, tagId } = await seedTaggedTask(baseUrl);

    const pageErrors = [];
    page.on('pageerror', (e) => pageErrors.push(e.message));

    // 只允许读取策略状态，写入合成目录内的合法策略以解锁正常页面。
    fs.mkdirSync(path.join(handle.tmpdir, 'root', 'data', 'agent-policy'), { recursive: true });
    fs.writeFileSync(
      path.join(handle.tmpdir, 'root', 'data', 'agent-policy', 'latest.json'),
      JSON.stringify({
        schema_version: 1,
        version: '2026-10-21.1',
        approved_by_user: true,
        approved_at: '2026-10-21T12:00:00Z',
      }, null, 2),
      'utf8',
    );

    await page.goto(baseUrl + '/', { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(() => !!window.__tasksOwner, null, { timeout: 20000 });

    // 直接进入任务页并加载数据（真实点击导航；仅在数据加载上等待 owner）。
    await page.click('.nav-btn[data-page="tasks"]');
    await page.waitForFunction(() => window.__tasksOwner && window.__tasksOwner.getTaskCount() > 0, null, { timeout: 20000 });
    await page.waitForFunction(() => window.__tasksOwner.getTagViews().length >= 2, null, { timeout: 20000 });

    // 1) 真实点击 #tagsBar 里的 **非默认** 标签 chip（不是 page.evaluate 调函数）。
    expect(tagId).toBeTruthy();
    await page.click('#tagsBar [data-tag-filter="' + tagId + '"]');
    await page.waitForFunction(
      (id) => window.__tasksOwner.getSelectedTagFilter() === id,
      tagId,
      { timeout: 10000 },
    );
    await expect(page.locator('#tagsBar [data-tag-filter="' + tagId + '"]')).toHaveClass(/bg-gold/);
    expect(
      await page.evaluate(() => window.__tasksOwner.getTaskViews().map((t) => t.id)),
    ).toContain(taskId);
    await expect(page.locator('#taskGrid .task-card[data-task-id="' + taskId + '"]')).toBeVisible();

    // 2) 离开任务页（真实点击 gacha nav）再回来（真实点击 tasks nav）：筛选保持。
    await page.click('.nav-btn[data-page="gacha"]');
    await page.click('.nav-btn[data-page="tasks"]');
    await expect(page.locator('#tagsBar [data-tag-filter="' + tagId + '"]')).toHaveClass(/bg-gold/);
    expect(
      await page.evaluate(() => window.__tasksOwner.getSelectedTagFilter()),
    ).toBe(tagId);
    await expect(page.locator('#taskGrid .task-card[data-task-id="' + taskId + '"]')).toBeVisible();

    // 3) 真实点击任务卡「编辑」→ 在 #tfTagInput 输入新标签并回车 → 点击弹窗保存。
    await page.click('#taskGrid .task-card[data-task-id="' + taskId + '"] button:has-text("编辑")');
    await expect(page.locator('#taskModal')).toBeVisible();
    await page.fill('#tfTagInput', 'owner-tag-b');
    await page.press('#tfTagInput', 'Enter');
    await expect(page.locator('#tfTagChips')).toContainText('owner-tag-b');
    const putResponse = page.waitForResponse(
      (res) => res.url().includes('/api/tasks/' + taskId) && res.request().method() === 'PUT',
    );
    await page.click('#taskModal .modal-actions button.btn.pri:has-text("保存")');
    const put = await putResponse;
    expect(put.status()).toBe(200);
    const detail = await (await fetch(baseUrl + '/api/tasks/' + taskId)).json();
    expect(detail.tags).toContain('owner-tag-b');
    expect(detail.tags).toContain('owner-tag-a');
    const putBody = await put.request().postDataJSON();
    expect(putBody.tags).toEqual(expect.arrayContaining(['owner-tag-a', 'owner-tag-b']));

    // 4) 再次真实导航 gacha → tasks：筛选与新增标签仍然保持（同一 SPA 会话）。
    await page.click('.nav-btn[data-page="gacha"]');
    await page.click('.nav-btn[data-page="tasks"]');
    await expect(page.locator('#tagsBar [data-tag-filter="' + tagId + '"]')).toHaveClass(/bg-gold/);
    expect(
      await page.evaluate(() => window.__tasksOwner.getSelectedTagFilter()),
    ).toBe(tagId);
    await expect(page.locator('#taskGrid .task-card[data-task-id="' + taskId + '"]')).toBeVisible();

    // 4) 唯一可写 owner：没有第二份可写快照。
    await page.waitForFunction(
      () => !!Object.getOwnPropertyDescriptor(window, 'allTasks'),
      null,
      { timeout: 20000 },
    );
    const owners = await page.evaluate(() => ({
      hasOwner: !!window.__tasksOwner,
      // 兼容全局必须是只读 getter（有 get 无 set），定义在 app.js 内。
      descriptor: (() => {
        const d = Object.getOwnPropertyDescriptor(window, 'allTasks');
        return d ? { get: typeof d.get, set: d.set ? 'present' : 'absent' } : null;
      })(),
    }));
    expect(owners.hasOwner).toBe(true);
    expect(owners.descriptor).not.toBeNull();
    if (owners.descriptor) {
      expect(owners.descriptor.get).toBe('function');
      expect(owners.descriptor.set).toBe('absent');
    }

    expect(pageErrors).toEqual([]);
  });
});
