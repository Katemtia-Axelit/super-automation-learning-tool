#!/usr/bin/env node
// scripts/check_volume_ratchet.js - 体量棘轮门禁
//
// 目的
// ----
// 锁定两个巨型文件的体量，防止「边重构边膨胀」：
//
//   * server/backend_api.py —— 后端全部路由 + SQLite 逻辑都挤在一个文件
//   * static/app.js          —— 前端全部业务逻辑都挤在一个文件
//
// 同时给「同名实现」划一条线：owner 之间不得有同名实现；app.js 与 owner
// 的同名必须是**已登记的薄门面**（登记项带归属批次，用于逐批收敛）。
//
// 口径（与 ci/volume-baseline.json 的 metrics 表一一对应）
// ---------------------------------------------------------
//   totalLines   文件物理行数（末尾换行不额外计一行）
//   nonBlank     非空行
//   codeLines    非空 **且** 行首不以该语言行注释符开头
//                （JS `//`，Python `#`）—— 主指标
//   bytes        UTF-8 字节数 —— 第三指标
//
// **不**排除 `*` 前缀行、**不**做行内块注释剥离、**不**做 docstring 剥离。
// 理由见 ci/volume-baseline.json 的 note 与 docs/PLAN_FE1_VOLUME_RATCHET_20261203.md §3.2。
//
// 「只许降不许升」
// ----------------
// 用 `git show origin/main:ci/volume-baseline.json` 取 origin/main 上的上限，
// 当前值 > origin/main 的值 ⇒ 报 `baseline-raised`。
//
// 为什么不用「文件自己校验自己」（lockedAt / history 自锁字段）：
// 同一 PR 里把 limits + 锚点一起改大即可绕过，自锁是假门禁。
// origin/main 只在 PR 合入时才变 ⇒ PR 阶段抬高基线必然被检出。
//
// 顶层声明扫描
// ------------
// 用「第 0 列正则」，**不**写 JS 词法状态机。
// 在 JS 里区分 `/` 是除法还是正则字面量是著名的词法难题；手写状态机在
// 3659 行的 app.js 上极易算错花括号深度。本仓库的顶层声明一律顶格书写，
// 「第 0 列无缩进 + 声明关键字」足以精确判定。
//
// 用法
// ----
//   node scripts/check_volume_ratchet.js                          # 人类可读报告
//   node scripts/check_volume_ratchet.js --json                   # 机器可读
//   node scripts/check_volume_ratchet.js --compare-against <ref>  # 指定基线对比源
//
// 退出码
// ----
//   0 = 通过；1 = 存在违规（逐条打印签名行）
//
// 输出契约
// --------
//   [volume] <详情>          ← 失败签名行（会被 scripts/ci/gate_ratchet.js 提取）
//   [volume-observe] <详情>  ← 观测行（**不**进入棘轮失败集合）
//   [volume-info] <详情>     ← 人类可读报告行（**不**进入棘轮失败集合）
//
// **关键**：`[volume]` 前缀只允许出现在**真正的失败**上。报告行、观测行
// 必须用别的前缀，否则会被 scripts/ci/gate_ratchet.js 当成失败签名提取。
//
// 签名只含仓库相对路径 + 指标名 + 数值 + 名字。
// 不含时间戳 / 耗时 / 绝对路径 / 端口 / 内存地址 / 行号。

'use strict';

const fs = require('fs');
const path = require('path');
const { spawnSync } = require('child_process');

const PROJECT_ROOT = path.resolve(__dirname, '..');
const BASELINE_PATH = path.join(PROJECT_ROOT, 'ci', 'volume-baseline.json');
const BASELINE_REL = 'ci/volume-baseline.json';
// 对比源链：按优先级取**第一个存在**的。
//   1. origin/main —— 政策锚点（PR 合入前不变）
//   2. HEAD       —— 本分支最后一次提交
// 全部不存在 ⇒ 跳过比对（首次引入该文件时）。
//
// 为什么要有第 2 条：某个 PR 抬高基线并提交后，HEAD 就跟着抬高了，
// 此时只有 origin/main 仍记着旧值。回退链保证「抬基线」在**未提交**与
// **已提交**两种状态下都能被检出。
const DEFAULT_COMPARE_REFS = [`origin/main:${BASELINE_REL}`, `HEAD:${BASELINE_REL}`];

// ---------------------------------------------------------------------------
// 指标计算
// ---------------------------------------------------------------------------

/**
 * 语言 -> 行注释符。默认表在 ci/volume-baseline.json 的 metrics.codeLines 里，
 * 这里只做兜底（基线文件缺该字段时不至于崩）。
 */
const FALLBACK_LINE_COMMENT = { js: '//', py: '#' };

function languageOf(relPath) {
  if (relPath.endsWith('.py')) return 'py';
  if (relPath.endsWith('.js') || relPath.endsWith('.mjs') || relPath.endsWith('.cjs')) {
    return 'js';
  }
  return null;
}

/**
 * 计算一个文件的四口径指标。
 *
 * @param {string} absPath  文件绝对路径
 * @param {string} lang     'js' | 'py'
 * @param {string} lineComment 行注释符（'//' 或 '#'）
 */
function measureFile(absPath, lang, lineComment) {
  const buf = fs.readFileSync(absPath);
  const text = buf.toString('utf8');
  const lines = text.split('\n');

  let totalLines = lines.length;
  if (totalLines > 0 && lines[totalLines - 1].trim() === '') totalLines -= 1;

  let nonBlank = 0;
  let codeLines = 0;
  for (const line of lines) {
    const s = line.trim();
    if (!s) continue;
    nonBlank += 1;
    if (s.startsWith(lineComment)) continue;
    codeLines += 1;
  }

  return {
    totalLines,
    nonBlank,
    codeLines,
    bytes: buf.length
  };
}

// ---------------------------------------------------------------------------
// 顶层声明扫描（第 0 列正则，零 lexer）
// ---------------------------------------------------------------------------

const DECL_RE = /^(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:function|const|let|var|class)\b/;
const NAME_PATTERNS = [
  /^(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)/,
  /^(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)/,
  /^(?:export\s+)?(?:default\s+)?class\s+([A-Za-z_$][\w$]*)/
];

/**
 * 扫描文件顶层的 function / const / let / var / class 声明名。
 *
 * 「顶层」= 第 0 列（无缩进）的声明行。闭包内部的 helper 一定带缩进，
 * 因此不会被误判为顶层实现。
 *
 * @returns {Map<string, number>} 名字 -> 首次出现的行号
 */
function scanTopLevelDeclarations(absPath) {
  const text = fs.readFileSync(absPath, 'utf8');
  const lines = text.split('\n');
  const found = new Map();

  for (let i = 0; i < lines.length; i += 1) {
    const raw = lines[i];
    if (/^[ \t]/.test(raw)) continue; // 有缩进 → 不是顶层
    const s = raw.trim();
    if (!s) continue;
    if (!DECL_RE.test(s)) continue;

    for (const re of NAME_PATTERNS) {
      const m = re.exec(s);
      if (m) {
        if (!found.has(m[1])) found.set(m[1], i + 1);
        break;
      }
    }
  }
  return found;
}

/**
 * 扫描文件**闭包内**（带缩进）的 function 声明名。
 *
 * 为什么需要它
 * ------------
 * `scanTopLevelDeclarations` 只认第 0 列。但 owner 是 ES 模块，内部函数在
 * `createXxxOwner()` 闭包里、**必然带缩进** ⇒ 顶层扫描看不见它们。
 *
 * 后果：「owner 之间不得同名实现」这条合同此前只对第 0 列生效 ——
 * 把实现缩进一层即可绕过。
 *
 * 本函数**只用于观测**，不参与判定：
 *   * 观测范围限定 **owner × owner**（不含 app × owner）——
 *     app × owner 的缩进同名里绝大多数是合法的 facade 转发，
 *     全量观测会产生数十条噪音、淹没真正的违规。
 *   * 观测行用 `[volume-observe]` 前缀 ⇒ **不进入**棘轮失败集合。
 *
 * @returns {Map<string, number[]>} 名字 -> 出现的行号数组（升序）
 */
function scanIndentedDeclarations(absPath) {
  const text = fs.readFileSync(absPath, 'utf8');
  const lines = text.split('\n');
  const found = new Map();

  for (let i = 0; i < lines.length; i += 1) {
    const raw = lines[i];
    if (!/^[ \t]/.test(raw)) continue; // 顶格 → 不是闭包内声明
    const s = raw.trim();
    if (!s) continue;

    const re = NAME_PATTERNS[0]; // function 形态
    const m = re.exec(s);
    if (!m) continue;
    const name = m[1];
    if (!found.has(name)) found.set(name, []);
    found.get(name).push(i + 1);
  }
  return found;
}

// ---------------------------------------------------------------------------
// 仓库辅助
// ---------------------------------------------------------------------------

function relPath(abs) {
  return path.relative(PROJECT_ROOT, abs).split(path.sep).join('/');
}

function listOwnerFiles() {
  const root = path.join(PROJECT_ROOT, 'static', 'modules');
  const out = [];
  const walk = (dir) => {
    let entries;
    try {
      entries = fs.readdirSync(dir, { withFileTypes: true });
    } catch (err) {
      return;
    }
    for (const e of entries.sort((a, b) => a.name.localeCompare(b.name))) {
      const full = path.join(dir, e.name);
      if (e.isDirectory()) walk(full);
      else if (e.name.endsWith('.js')) out.push(full);
    }
  };
  walk(root);
  return out;
}

/**
 * 读取一个对比源。可以是：
 *   - git 对象引用（含 ':'，如 `origin/main:ci/volume-baseline.json`）
 *   - 工作区文件路径
 *
 * @returns {object|null} 解析后的 JSON；不存在或不可解析时返回 null
 */
function readCompareSource(ref) {
  if (ref.includes(':')) {
    const res = spawnSync('git', ['show', ref], {
      cwd: PROJECT_ROOT,
      encoding: 'utf8',
      maxBuffer: 16 * 1024 * 1024
    });
    if (res.status !== 0 || !res.stdout) return null;
    try {
      return JSON.parse(res.stdout);
    } catch (err) {
      return null;
    }
  }
  const abs = path.isAbsolute(ref) ? ref : path.resolve(PROJECT_ROOT, ref);
  if (!fs.existsSync(abs)) return null;
  try {
    return JSON.parse(fs.readFileSync(abs, 'utf8'));
  } catch (err) {
    return null;
  }
}

// ---------------------------------------------------------------------------
// 主流程
// ---------------------------------------------------------------------------

function main() {
  const args = process.argv.slice(2);
  const asJson = args.includes('--json');
  const ciIdx = args.indexOf('--compare-against');
  const compareRefs =
    ciIdx >= 0 && args[ciIdx + 1] ? [args[ciIdx + 1]] : DEFAULT_COMPARE_REFS;

  if (!fs.existsSync(BASELINE_PATH)) {
    process.stderr.write(`[volume] 基线文件不存在：${relPath(BASELINE_PATH)}\n`);
    process.exit(1);
  }

  let baseline;
  try {
    baseline = JSON.parse(fs.readFileSync(BASELINE_PATH, 'utf8'));
  } catch (err) {
    process.stderr.write(`[volume] 基线文件无法解析：${err && err.message}\n`);
    process.exit(1);
  }

  const failures = [];
  const observations = [];
  const report = [];

  const metricComment = Object.assign(
    {},
    FALLBACK_LINE_COMMENT,
    (baseline.metrics && baseline.metrics.codeLines) || {}
  );

  // --- 1) 三指标体量判定 ---
  const limits = baseline.limits || {};
  for (const rel of Object.keys(limits).sort()) {
    const limit = limits[rel] || {};
    const abs = path.join(PROJECT_ROOT, rel);
    if (!fs.existsSync(abs)) {
      failures.push(`missing-file :: ${rel}`);
      continue;
    }
    const lang = languageOf(rel);
    const actual = measureFile(abs, lang, metricComment[lang] || FALLBACK_LINE_COMMENT[lang]);

    for (const metric of ['codeLines', 'totalLines', 'bytes']) {
      const cap = limit[metric];
      if (typeof cap !== 'number') continue; // 该指标上限暂缺 → 不参与判定
      if (actual[metric] > cap) {
        failures.push(`${rel} :: ${metric} ${actual[metric]} > ${cap} (limit)`);
      }
    }

    report.push({
      file: rel,
      totalLines: actual.totalLines,
      nonBlank: actual.nonBlank,
      codeLines: actual.codeLines,
      bytes: actual.bytes,
      limits: {
        codeLines: limit.codeLines,
        totalLines: limit.totalLines,
        bytes: limit.bytes
      }
    });
  }

  // --- 2) 同名实现判定 ---
  const appRel = 'static/app.js';
  const ownerFiles = listOwnerFiles();
  const ownerRels = ownerFiles.map(relPath).sort();

  const appDecls = fs.existsSync(path.join(PROJECT_ROOT, appRel))
    ? scanTopLevelDeclarations(path.join(PROJECT_ROOT, appRel))
    : new Map();
  const ownerDecls = new Map();
  for (const rel of ownerRels) {
    ownerDecls.set(rel, scanTopLevelDeclarations(path.join(PROJECT_ROOT, rel)));
  }

  // 白名单：按「名字 + 文件对」登记，不是按名字登记。
  const allowlist = Array.isArray(baseline.sameNameAllowlist) ? baseline.sameNameAllowlist : [];
  const allowKeys = new Set();
  const allowByName = new Map();
  for (const entry of allowlist) {
    if (!entry || typeof entry.name !== 'string') {
      failures.push('allowlist-invalid :: 缺少 name 字段');
      continue;
    }
    if (typeof entry.reason !== 'string' || !entry.reason.trim()) {
      failures.push(`allowlist-missing-reason :: ${entry.name}`);
    }
    if (!entry.app || !entry.owner) {
      failures.push(`allowlist-invalid :: ${entry.name} 缺少 app/owner 字段`);
      continue;
    }
    if (entry.owner === entry.app) {
      failures.push(`allowlist-invalid :: ${entry.name} app 与 owner 相同`);
    }
    // owner 之间同名一律失败，不进白名单。
    const ownerSet = new Set(ownerRels);
    if (ownerSet.has(entry.app) && ownerSet.has(entry.owner)) {
      failures.push(`allowlist-owner-conflict :: ${entry.name} :: ${entry.app} / ${entry.owner}`);
      continue;
    }
    const key = allowKey(entry.name, entry.app, entry.owner);
    allowKeys.add(key);
    if (!allowByName.has(entry.name)) allowByName.set(entry.name, []);
    allowByName.get(entry.name).push(key);
  }

  // app.js × owner
  const seenAppOwner = new Set();
  for (const ownerRel of ownerRels) {
    const decls = ownerDecls.get(ownerRel);
    for (const name of decls.keys()) {
      if (!appDecls.has(name)) continue;
      const key = allowKey(name, appRel, ownerRel);
      seenAppOwner.add(key);
      if (!allowKeys.has(key)) {
        failures.push(`duplicate-name :: ${name} :: ${appRel} / ${ownerRel}`);
      }
    }
  }

  // owner × owner —— 一律失败，无白名单可登记。
  for (let i = 0; i < ownerRels.length; i += 1) {
    for (let j = i + 1; j < ownerRels.length; j += 1) {
      const a = ownerRels[i];
      const b = ownerRels[j];
      const da = ownerDecls.get(a);
      const db = ownerDecls.get(b);
      for (const name of da.keys()) {
        if (db.has(name)) {
          failures.push(`duplicate-name :: ${name} :: ${a} / ${b}`);
        }
      }
    }
  }

  // 白名单陈旧检测：登记了但代码里已不存在 ⇒ 提示清理。
  for (const entry of allowlist) {
    if (!entry || typeof entry.name !== 'string' || !entry.app || !entry.owner) continue;
    const key = allowKey(entry.name, entry.app, entry.owner);
    if (seenAppOwner.has(key)) continue;
    // owner×owner 的条目已在上面报 allowlist-owner-conflict，不重复报 stale。
    const ownerSet = new Set(ownerRels);
    if (ownerSet.has(entry.app) && ownerSet.has(entry.owner)) continue;
    failures.push(`allowlist-stale :: ${entry.name} :: ${entry.app} / ${entry.owner}`);
  }

  // --- 3) owner 单文件观测（只报告不拦）---
  const obs = baseline.ownerObservation || {};
  const threshold = typeof obs.threshold === 'number' ? obs.threshold : 500;
  const ownerReport = [];
  for (const rel of ownerRels) {
    const abs = path.join(PROJECT_ROOT, rel);
    const actual = measureFile(abs, 'js', metricComment.js || '//');
    ownerReport.push({ file: rel, codeLines: actual.codeLines, totalLines: actual.totalLines });
    if (actual.codeLines > threshold) {
      observations.push(
        `owner-oversize :: ${rel} :: ${actual.codeLines} > ${threshold} (observation only)`
      );
    }
  }

  // --- 3b) owner × owner **缩进**同名观测（只报告不拦）---
  //
  // 为什么要单独一档：owner 是 ES 模块，内部函数必然带缩进 ⇒ 第 0 列扫描
  // 看不见它们 ⇒ 「owner 之间不得同名实现」此前可被「缩进一层」绕过。
  //
  // 范围限定 **owner × owner**（不含 app × owner）：app × owner 的缩进同名
  // 绝大多数是合法的 facade 转发，全量观测会产生数十条噪音。
  //
  // 观测行用 `[volume-observe]` 前缀 ⇒ **不进入**棘轮失败集合
  // ⇒ ci/gate-baseline.json 无需改动。
  const indentObs = baseline.indentDuplicateObservation || {};
  const indentReport = [];
  const ownerIndentedDecls = new Map();
  for (const rel of ownerRels) {
    ownerIndentedDecls.set(rel, scanIndentedDeclarations(path.join(PROJECT_ROOT, rel)));
  }
  const indentGroups = new Map();
  for (let i = 0; i < ownerRels.length; i += 1) {
    for (let j = i + 1; j < ownerRels.length; j += 1) {
      const a = ownerRels[i];
      const b = ownerRels[j];
      const da = ownerIndentedDecls.get(a);
      const db = ownerIndentedDecls.get(b);
      for (const name of da.keys()) {
        if (!db.has(name)) continue;
        const key = `${name}::${[a, b].sort().join('|')}`;
        if (!indentGroups.has(key)) {
          indentGroups.set(key, { name, files: [a, b], occurrences: 0 });
          observations.push(
            `indented-duplicate-name :: ${name} :: ${a} / ${b} (observation only)`
          );
        }
        indentGroups.get(key).occurrences += 1;
      }
    }
  }
  for (const entry of indentGroups.values()) {
    indentReport.push(entry);
  }

  // --- 4) 只许降不许升：与对比源比对 ---
  let compareSource = null;
  let usedRef = null;
  for (const ref of compareRefs) {
    const src = readCompareSource(ref);
    if (src) {
      compareSource = src;
      usedRef = ref;
      break;
    }
  }
  if (!compareSource) {
    observations.push(
      `baseline-compare :: skipped (no baseline at ${compareRefs.join(' or ')})`
    );
  } else {
    const otherLimits = compareSource.limits || {};
    for (const rel of Object.keys(limits).sort()) {
      const mine = limits[rel] || {};
      const theirs = otherLimits[rel];
      if (!theirs) continue;
      for (const metric of ['codeLines', 'totalLines', 'bytes']) {
        const myVal = mine[metric];
        const theirVal = theirs[metric];
        if (typeof myVal !== 'number' || typeof theirVal !== 'number') continue;
        if (myVal > theirVal) {
          failures.push(
            `baseline-raised :: ${rel} :: ${metric} ${theirVal} -> ${myVal} (origin/main ${theirVal})`
          );
        }
      }
    }
  }

  // --- 输出 ---
  failures.sort();
  observations.sort();

  if (asJson) {
    process.stdout.write(
      JSON.stringify(
        {
          ok: failures.length === 0,
          failures,
          observations,
          report,
          owners: ownerReport,
          indentedDuplicates: indentReport
        },
        null,
        2
      ) + '\n'
    );
  } else {
    process.stdout.write('[volume-info] 体量棘轮检查\n');
    for (const r of report) {
      process.stdout.write(
        `[volume-info] ${r.file} :: codeLines ${r.codeLines}/${r.limits.codeLines} ` +
          `:: totalLines ${r.totalLines}/${r.limits.totalLines} ` +
          `:: bytes ${r.bytes}/${r.limits.bytes}\n`
      );
    }
    process.stdout.write(
      `[volume-info] 同名白名单 ${allowlist.length} 条；owner 文件 ${ownerRels.length} 个\n`
    );
    for (const o of observations) {
      process.stdout.write(`[volume-observe] ${o}\n`);
    }
    if (failures.length === 0) {
      process.stdout.write('[volume-info] ✓ 无违规\n');
    } else {
      for (const f of failures) {
        process.stdout.write(`[volume] ${f}\n`);
      }
      process.stdout.write(`[volume-info] ✗ ${failures.length} 条违规\n`);
    }
  }

  process.exit(failures.length === 0 ? 0 : 1);
}

/**
 * 白名单键：名字 + 文件对。文件对**无序**（owner×owner 场景下顺序不应有影响）。
 */
function allowKey(name, fileA, fileB) {
  const pair = [fileA, fileB].sort().join('|');
  return `${name}::${pair}`;
}

main();
