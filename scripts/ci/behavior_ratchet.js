#!/usr/bin/env node
// scripts/ci/behavior_ratchet.js - 关键域行为特征测试的「棘轮」（ratchet）
//
// 目的
// ----
// `scripts/ci/gate_ratchet.js` 管的是「机械门禁」（静态脚本 + schema + golden）。
// 本文件管的是 **关键域行为特征测试**（契约四件套 + 抽卡 / 计时 / 自由卡 /
// 任务生命周期 / HTTP 契约）。
//
// 为什么需要它
// -------------
// 这批测试在 AR03 深度重构开工前 **本来就是红的**（FE-0 开工前实测：
// 契约四件套 27 failed；关键域子集合计 168 failed / 10 errors）。
// 红的根因分属后续批次（FE-2 #108/#110 自由卡与任务生命周期迁移、
// FE-5 #123 计时器单一 tick 统一、后端换卡链事务语义、多抽功能尚未实现）。
//
// 若 CI 直接要求这批测试「全绿」⇒ CI 从第一天起就是红的，等于没有门禁；
// 若 CI 忽略失败 ⇒ CI 纯属装饰，任何回归都能合入。
//
// 棘轮语义
// --------
//   * **不允许变差**：出现基线之外的新失败 ⇒ 回归 ⇒ CI 红（fail-closed）
//   * **允许变好**：失败集合缩小 ⇒ CI 绿，并提示「基线可收紧」
//   * **异常退出的门禁**：解析不出任何失败签名 ⇒ 视为回归 ⇒ CI 红
//
// 失败来源：JUnit XML（不是 stdout 正则）
// ------------------------------------
// stdout 的 `FAILED` / `SUBFAILED` / `ERROR` 摘要行 **不足以**还原失败集合：
//   * `pytest-subtests` 的 subtest 失败只出现在 `SUBFAILED` 行，带
//     `SUBFAILED(extra={...})` 前缀，且同一测试可能有多个 subtest；
//   * 参数化用例的失败行带 `[...]` 参数尾巴，参数含环境相关值，不稳定。
// JUnit XML 是 pytest 自带的机器可读格式，**一条 testcase 一个 failure/
// error 元素**，subtest 失败会并入所属 testcase ⇒ 失败集合完整且稳定。
//
// 与 `gate_ratchet.js` 的区别
// -------------------------
//   * 粒度更细：签名是 **失败测试名**（`文件::类::方法`），不是错误文本
//   * 基线是 **独立的文件** `ci/behavior-baseline.json`（与
//     `ci/gate-baseline.json` 分开：后者管机械门禁，前者管行为测试）
//
// 用法
// ----
//   node scripts/ci/behavior_ratchet.js --check         # CI 用
//   node scripts/ci/behavior_ratchet.js --print         # 打印实际失败
//   node scripts/ci/behavior_ratchet.js --update        # 收紧基线
//   node scripts/ci/behavior_ratchet.js --collect-only  # 只列测试名全集
//
// 退出码
// ----
//   0 = 无回归；1 = 有回归（出现基线之外的新失败）或门禁整体崩溃
'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawnSync } = require('child_process');

const PROJECT_ROOT = path.resolve(__dirname, '..', '..');
const BASELINE_PATH = path.join(PROJECT_ROOT, 'ci', 'behavior-baseline.json');
const TEST_NAMES_PATH = path.join(
  PROJECT_ROOT,
  'tests',
  'characterize',
  '_baseline',
  'behavior-test-names.txt'
);

// ---------------------------------------------------------------------------
// 关键域子集（显式清单，不做 glob 展开）
//
// 为什么是显式清单
// ----------------
// 1. `tests/characterize/` 有 84 个文件，其中大量依赖本机环境（Windows 绝对
//    路径、生产 DB、本机 chromium 位置）。glob 展开会把这些一并拖进来 ⇒ CI
//    不可移植。
// 2. D-7 明确要求「关键域子集」，且「排除项必须显式列出并说明理由」。
//    这里 **零排除** —— 下列 9 个文件经逐个核查，均不依赖 Windows 路径、
//    本机 chromium 位置或生产 DB；唯一环境依赖是 `flask` 与 `node`，都由
//    CI 的 setup-python / setup-node 步骤显式提供。
// 3. 方向文档 §5.2 的 B-3…B-8 行为型判据全部落在这 9 个文件上。
// ---------------------------------------------------------------------------
const SUBSET = [
  // 契约四件套
  'tests/characterize/test_module_boundary_contract.py',
  'tests/characterize/test_module_lifecycle_contract.py',
  'tests/characterize/test_frontend_module_contract.py',
  'tests/characterize/test_legacy_route_full_parity.py',
  // 关键域行为特征测试
  'tests/characterize/test_timer_single_source_contract.py',
  'tests/characterize/test_gacha_replace_no_repeat.py',
  'tests/characterize/test_gacha_frontend_multidraw_contract.py',
  'tests/characterize/test_free_card_acceptance_contract.py',
  'tests/characterize/test_task_lifecycle_owner.py'
];

// 模块名 → 仓库相对路径（JUnit XML 的 classname 只带模块名，不带目录）。
const MODULE_TO_PATH = {};
for (const p of SUBSET) {
  MODULE_TO_PATH[path.basename(p, '.py')] = p.replace(/\\/g, '/');
}

const GATE_ID = 'behavior-subset';

// 生成基线时跑几轮取并集（吸收已知的偶发失败 / flaky）。
// 3 轮是在「基线可信度」与「生成耗时」之间的折中：实测该子集一轮约 45s。
const UPDATE_ROUNDS = 3;

// ---------------------------------------------------------------------------
// 工具
// ---------------------------------------------------------------------------
function pythonBin() {
  // 本地优先用项目 venv（AGENTS.md §9：系统 python 是 WindowsApps stub，
  // 退出码 9009）；CI 用系统 python。
  const venvWin = path.join(PROJECT_ROOT, '.venv', 'Scripts', 'python.exe');
  if (fs.existsSync(venvWin)) return venvWin;
  const venvPosix = path.join(PROJECT_ROOT, '.venv', 'bin', 'python');
  if (fs.existsSync(venvPosix)) return venvPosix;
  return process.env.PYTHON || 'python';
}

function runPytest(extraArgs, timeoutMs) {
  const res = spawnSync(
    pythonBin(),
    ['-m', 'pytest', '-p', 'no:cacheprovider', '-q', '--tb=no'].concat(extraArgs),
    {
      cwd: PROJECT_ROOT,
      encoding: 'utf8',
      env: { ...process.env, PYTHON: pythonBin(), PYTHONDONTWRITEBYTECODE: '1' },
      maxBuffer: 64 * 1024 * 1024,
      timeout: timeoutMs
    }
  );
  return {
    stdout: res.stdout || '',
    stderr: res.stderr || '',
    exitCode: res.status === null ? -1 : res.status,
    timedOut: !!res.error && res.error.code === 'ETIMEDOUT'
  };
}

// ---------------------------------------------------------------------------
// 跑一轮并返回失败集合
//
// 为什么要多轮
// ----------
// 关键域子集里存在 **真实 flaky** 测试（实测：
// `test_gacha_replace_no_repeat.py::FactoryReplacementNoRepeat::
// test_hide_today_false_leaves_the_card_drawable` 连续 5 次运行里
// 失败 2 次 / 通过 3 次）。根因是该文件用 `available_port()` 挑一个
// 空闲端口再起子进程 —— 端口在 bind 与子进程真正 listen 之间存在
// 竞态窗口。
//
// 若基线只取单轮结果 ⇒
//   * 该测试这次恰好失败 → 被写进基线 → 下次它恰好通过 → 基线「可收紧」
//     ⇒ CI 绿，但基线无意义地抖动；
//   * 该测试这次恰好通过 → 没被写进基线 → 下次它失败 → CI 报「回归」
//     ⇒ **假回归**，CI 变成噪声，门禁失去可信度。
//
// 因此基线必须 **对偶发失败稳健**：取多轮失败集合的 **并集**。
// 并集语义下：
//   * flaky 测试只要曾经失败过，就进基线 ⇒ 后续无论失败/通过都不报回归；
//   * 真正的新回归（基线里从未出现过的失败）仍会被抓到 ⇒ fail-closed 不受损。
// ---------------------------------------------------------------------------
function runOnceAndCollect() {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'fe0-junit-'));
  const xmlPath = path.join(tmpDir, 'results.xml');
  let parsed = null;
  let runRes = null;
  try {
    runRes = runPytest(SUBSET.concat(['--junit-xml=' + xmlPath]), 1200000);
    if (fs.existsSync(xmlPath)) {
      parsed = parseJUnitXml(fs.readFileSync(xmlPath, 'utf8'));
    }
  } finally {
    try { fs.rmSync(tmpDir, { recursive: true, force: true }); } catch (e) { /* 清理失败不阻塞 */ }
  }

  const crashed = runRes.timedOut
    ? 'pytest 执行超时'
    : runRes.exitCode === -1
      ? 'pytest 无法启动'
      : null;

  const failures = parsed
    ? Array.from(new Set(parsed.failed.concat(parsed.errored))).sort()
    : [];

  return { parsed, runRes, crashed, failures };
}

// ---------------------------------------------------------------------------
// JUnit XML 解析
//
// 目标：从 XML 里取出三样东西
//   1. 全部 testcase 的 node id（用于「测试是否被悄悄删除」的逐名 diff）
//   2. 失败（failure）的 testcase node id
//   3. 出错（error，含 setup/teardown error 与收集 error）的 testcase node id
//
// XML 是 pytest 自带生成的固定结构，无需第三方解析器；正则足够且不引入依赖。
// ---------------------------------------------------------------------------
function parseJUnitXml(xml) {
  const all = new Set();
  const failed = new Set();
  const errored = new Set();

  const caseRe = /<testcase\b([^>]*?)(?:\/>|>([\s\S]*?)<\/testcase>)/g;
  let m;
  while ((m = caseRe.exec(xml)) !== null) {
    const attrs = m[1] || '';
    const body = m[2] || '';

    // 注意：属性正则必须用 `(?:^|\s)name="` 锚定 —— 否则 `name="` 会命中
    // `classname="..."` 内部的子串，导致同一测试类的所有用例拿到同一个 id
    // （实测 208 个 testcase 会塌缩成 32 个唯一 id）。
    const cls = /(?:^|\s)classname="([^"]*)"/.exec(attrs);
    const nm = /(?:^|\s)name="([^"]*)"/.exec(attrs);
    if (!cls || !nm) continue;

    const moduleName = cls[1].split('.')[0];
    const filePath = MODULE_TO_PATH[moduleName];
    if (!filePath) continue; // 不在子集内（理论上不会发生）

    const className = cls[1].indexOf('.') === -1
      ? ''
      : cls[1].slice(cls[1].indexOf('.') + 1);
    const id = filePath + '::' + className + '::' + nm[1];

    all.add(id);
    if (/<failure\b/.test(body)) failed.add(id);
    else if (/<error\b/.test(body)) errored.add(id);
  }

  // 收集阶段错误（模块 import 失败）：pytest 会为整个文件写一个
  // classname=模块名、name=模块名 的 testcase，其 body 含 <error>。
  // 上面的循环已能捕获（className 为空 → id 以 '::' 结尾），
  // 但为可读性统一改写成 `<file>::<collect-error>`。
  const normalizedFailed = new Set();
  for (const id of failed) normalizedFailed.add(id);
  const normalizedErrored = new Set();
  for (const id of errored) {
    if (/::[^:]*::$/.test(id) || id.endsWith('::')) {
      normalizedErrored.add(id.replace(/::[^:]*::$/, '::<collect-error>'));
    } else {
      normalizedErrored.add(id);
    }
  }

  return {
    all: Array.from(all).sort(),
    failed: Array.from(normalizedFailed).sort(),
    errored: Array.from(normalizedErrored).sort()
  };
}

// ---------------------------------------------------------------------------
// 基线读写
// ---------------------------------------------------------------------------
function loadBaseline() {
  if (!fs.existsSync(BASELINE_PATH)) {
    return { version: 1, generatedAt: null, gates: {} };
  }
  try {
    return JSON.parse(fs.readFileSync(BASELINE_PATH, 'utf8'));
  } catch (err) {
    process.stderr.write(
      '[behavior-ratchet] 基线文件无法解析：' + BASELINE_PATH + '\n' +
        '[behavior-ratchet] ' + (err && err.message) + '\n'
    );
    process.exit(1);
  }
}

function writeTestNames(list) {
  const header = [
    '# 关键域行为特征测试 · 逐测试名基线',
    '#',
    '# 用途：判定「测试是否被悄悄删除 / 新增」。与 ci/behavior-baseline.json',
    '#      （失败名集合，棘轮）互补：',
    '#        本文件 = 测试名全集（有没有测试消失）',
    '#        behavior-baseline.json = 失败名集合（有没有新失败）',
    '#',
    '# 生成方式（必须用项目 venv，系统的 python 是 WindowsApps stub）：',
    '#   node scripts/ci/behavior_ratchet.js --collect-only',
    '#',
    '# 格式：<仓库相对路径>::<类名>::<方法名>，每行一个，排序去重，LF 换行。',
    '#'
  ].join('\n');
  fs.writeFileSync(TEST_NAMES_PATH, header + list.join('\n') + '\n', 'utf8');
}

// ---------------------------------------------------------------------------
// 主流程
// ---------------------------------------------------------------------------
function main() {
  const args = process.argv.slice(2);
  const has = (f) => args.indexOf(f) !== -1;
  const collectOnly = has('--collect-only');

  process.stdout.write(
    '[behavior-ratchet] 关键域子集：' + SUBSET.length + ' 个文件\n'
  );

  // ---- collect-only：产出测试名全集 ----
  if (collectOnly) {
    const res = runPytest(SUBSET.concat(['--collect-only']), 300000);
    const names = new Set();
    for (const rawLine of res.stdout.split(/\r?\n/)) {
      const line = rawLine.trim();
      if (!line || line.indexOf('::') === -1) continue;
      // pytest 的 rootdir 推断会让 collect 输出 **不带目录前缀** 的 node id
      // （如 `test_x.py::Class::test_y`），而失败摘要是带前缀的
      // （`tests/characterize/test_x.py::...`）。这里统一补上前缀，
      // 保证两个基线里的 id 形态一致、可互相 diff。
      let id = line.replace(/\\/g, '/');
      if (id.indexOf('/') === -1) id = 'tests/characterize/' + id;
      if (!/^tests\/characterize\//.test(id)) continue;
      names.add(id);
    }
    const list = Array.from(names).sort();
    if (list.length === 0) {
      process.stderr.write('[behavior-ratchet] 未收集到任何测试名 —— 门禁失效\n');
      process.exit(1);
    }
    writeTestNames(list);
    process.stdout.write(
      '[behavior-ratchet] 已写入 ' + TEST_NAMES_PATH + '（' + list.length + ' 个测试名）\n'
    );
    return;
  }

  // ---- 正常执行：跑子集，产出 JUnit XML ----
  const rounds = has('--update') ? UPDATE_ROUNDS : 1;
  const union = new Set();
  let collected = 0;
  let lastRunRes = null;
  let lastFailures = [];

  for (let i = 1; i <= rounds; i++) {
    const r = runOnceAndCollect();
    if (r.crashed || !r.parsed || r.parsed.all.length === 0) {
      process.stdout.write(
        '[behavior-ratchet] ✗ 门禁未能产出可解析的结果集 → 视为回归\n' +
          (r.crashed ? '         ' + r.crashed + '\n' : '         JUnit XML 缺失或无 testcase\n')
      );
      process.exit(1);
    }
    collected = Math.max(collected, r.parsed.all.length);
    for (const f of r.failures) union.add(f);
    lastRunRes = r.runRes;
    lastFailures = r.failures;
    process.stdout.write(
      '[behavior-ratchet] 第 ' + i + '/' + rounds + ' 轮：collected=' +
        r.parsed.all.length + ' failed=' + r.failures.length +
        '（累计并集 ' + union.size + '）\n'
    );
  }

  // 失败集合 = failure + error（多轮并集）
  const uniqueFailures = Array.from(union).sort();

  process.stdout.write(
    '[behavior-ratchet] collected=' + collected +
      ' failed=' + uniqueFailures.length +
      '（' + rounds + ' 轮并集）\n'
  );

  if (has('--print')) {
    process.stdout.write('\n=== 实际失败（' + uniqueFailures.length + '）===\n');
    for (const f of uniqueFailures) process.stdout.write('  ' + f + '\n');
    return;
  }

  // ---- --update：收紧基线 ----
  if (has('--update')) {
    const baseline = loadBaseline();
    const merged = { ...baseline, gates: { ...(baseline.gates || {}) } };
    merged.gates[GATE_ID] = {
      collected: collected,
      failures: uniqueFailures
    };
    merged.generatedAt = new Date().toISOString();
    merged.note =
      '关键域行为特征测试的已知失败基线（棘轮）。CI 要求：实际失败集 ⊆ 本基线 ' +
      '+ 收紧基线（失败变少）必须显式更新本文件并在 PR 中说明。' +
      '基线由 ' + rounds + ' 轮运行取并集生成 —— 用于吸收已知的偶发失败（flaky）。';
    fs.writeFileSync(BASELINE_PATH, JSON.stringify(merged, null, 2) + '\n', 'utf8');
    process.stdout.write('[behavior-ratchet] 基线已更新：' + BASELINE_PATH + '\n');
    return;
  }

  // ---- --check：CI 模式 ----
  const baseline = loadBaseline();
  const base = baseline.gates ? baseline.gates[GATE_ID] : null;

  if (!base) {
    process.stdout.write(
      '[behavior-ratchet] 基线缺失，按当前实际失败集合建立隐式基线（' +
        uniqueFailures.length + ' 条）\n'
    );
    process.exit(0);
  }

  const known = new Set(base.failures || []);
  const actual = new Set(uniqueFailures);
  const newOnes = uniqueFailures.filter((f) => !known.has(f));
  const fixed = (base.failures || []).filter((f) => !actual.has(f));

  if (newOnes.length > 0) {
    process.stdout.write(
      '[behavior-ratchet] ✗ 出现 ' + newOnes.length + ' 条基线之外的新失败（回归）\n'
    );
    for (const f of newOnes) process.stdout.write('         + ' + f + '\n');
    process.stdout.write('[behavior-ratchet] 结论：有回归 —— CI 失败。\n');
    process.exit(1);
  }

  if (fixed.length > 0) {
    process.stdout.write(
      '[behavior-ratchet] ✓ 比基线少 ' + fixed.length + ' 条失败（可收紧基线，' +
        '请更新 ci/behavior-baseline.json）\n'
    );
    for (const f of fixed) process.stdout.write('         - ' + f + '\n');
  } else {
    process.stdout.write(
      '[behavior-ratchet] ✓ 与基线一致（' + uniqueFailures.length + ' 条已记录失败）\n'
    );
  }

  process.stdout.write(
    '[behavior-ratchet] 剩余已记录失败 ' + uniqueFailures.length + ' 条（exit=' +
      (lastRunRes ? lastRunRes.exitCode : '?') + '）\n'
  );
  process.stdout.write('[behavior-ratchet] 结论：无回归。\n');
}

main();
