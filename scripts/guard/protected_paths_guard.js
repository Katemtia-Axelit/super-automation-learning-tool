'use strict';
/**
 * scripts/guard/protected_paths_guard.js
 * ---------------------------------------------------------------------------
 * 生产数据隔离守卫（Node 侧）。
 *
 * 为什么存在
 * ----------
 * 旧版 `scripts/run_e2e_isolated.js` 用 `fs.readFileSync()` **读取**生产
 * `data/task_publisher.db{,-wal,-shm}`、`config/config.json`、`src/notes/**`
 * 并计算 SHA-256，再比较运行前后是否一致。这违反了项目的最高数据保护要求：
 * **不读取、不写入、不复制、不哈希、不恢复**真实生产 SQLite 及其 WAL/SHM。
 * "用读取来证明没变"本身就是一次读取。
 *
 * 本守卫把证明方式从「事后观测」改成「**事前阻断**」：
 * 只要有任何代码试图打开受保护路径，立即抛错 —— 触碰即失败。
 *
 * 覆盖的调用面
 * ------------
 * - `fs.readFileSync` / `fs.openSync` / `fs.createReadStream`
 * - `fs.readdirSync` / `fs.readlinkSync` / `fs.realpathSync`
 * - `fs.promises.readFile` / `fs.promises.open` / `fs.promises.readdir`
 *
 * 受保护区域（相对项目根）
 * ------------------------
 * - `data/**`      —— 整个生产数据目录（含 `task_publisher.db` 三件套与任何备份）
 * - `config/**`    —— 整个生产配置目录（含 `config/config.json`）
 * - `src/notes/**` —— Obsidian 知识库
 * - 解析后的外部知识根（可选 `knowledgeRoot` / `SAL_KNOWLEDGE_ROOT`，#142）
 *
 * 用法
 * ----
 *   // 作为模块
 *   const guard = require('./scripts/guard/protected_paths_guard.js');
 *   guard.install({ projectRoot: process.cwd() });
 *
 *   // 作为预加载（给子进程用）
 *   NODE_OPTIONS="--require <abs path>/scripts/guard/protected_paths_guard.js" \
 *   SAL_GUARD_ROOT="<abs project root>" node some-child.js
 *
 *   // 自检（证明守卫本身有效）
 *   node scripts/guard/protected_paths_guard.js --self-test
 */

const fs = require('fs');
const path = require('path');

/** 项目根目录下的受保护顶层目录。 */
const BLOCKED_TOP_DIRS = Object.freeze(['data', 'config']);

/** 项目根目录下的受保护子路径（多段）。 */
const BLOCKED_SUBPATHS = Object.freeze([['src', 'notes']]);

/** #142：解析后的外部知识根（由 install() 或 SAL_KNOWLEDGE_ROOT 注入）。 */
const STATE = {
  installed: false,
  projectRoot: null,
  knowledgeRoot: null,
  extraKnowledgeRoots: [],
  autoResolvedRoot: null,
  configError: null,
  violations: [],
  blocked: []
};

/** 依据 `__dirname` 推导默认项目根：`scripts/guard/x.js` → `<root>`。 */
function defaultProjectRoot() {
  return path.resolve(__dirname, '..', '..');
}

/**
 * #142：调用 `server.app.config.load_config` 的单一 owner 解析受保护知识根。
 *
 * 子进程预加载时只能拿到 `SAL_GUARD_ROOT`（项目根）；显式配置的
 * `knowledge_root` 不经过 `SAL_KNOWLEDGE_ROOT`，因此必须由本守卫按需
 * 向 owner 查询。永远只把配置路径指向 `projectRoot/config/config.json`，
 * 不打开真实配置或笔记做测试。
 *
 * 返回值形如 ``{ roots: string[], error: string|null }``：
 * - ``roots`` 包含显式 ``knowledge_root`` 与解析后的旧
 *   ``obsidian.notes_directory`` / ``vault_path`` / 默认 notes 目录；
 * - 配置损坏、显式路径非法、无可用 Python / 解析器异常 → ``error`` 非空，
 *   调用方必须 fail closed，绝不可静默退化成"只有旧拦截"。
 */
function resolveKnowledgeRootFromConfig(projectRoot) {
  const resolvedRoot = path.resolve(projectRoot || defaultProjectRoot());
  const moduleRoot = defaultProjectRoot();
  const script = [
    'import json, os, sys',
    'sys.argv[0] = sys.argv[1]',
    'sys.path.insert(0, sys.argv[1])',
    'from server.app import config as cfgmod',
    'cfgmod.PROJECT_ROOT = sys.argv[1]',
    'cfgmod.config_path = lambda: sys.argv[2]',
    'cfg = cfgmod.load_config()',
    'roots = []',
    'value = cfg.get("_knowledge_root")',
    'if value and cfg.get("_knowledge_root_source") != "knowledge_root":',
    '    legacy_root = os.path.join(sys.argv[1], "src", "notes")',
    '    if os.path.normcase(os.path.abspath(value)) == os.path.normcase(legacy_root):',
    '        value = None',
    'if value: roots.append(os.path.abspath(value))',
    'notes = cfg.get("_notes_dir")',
    'if notes and os.path.abspath(notes) not in [os.path.abspath(r) for r in roots]:',
    '    roots.append(os.path.abspath(notes))',
    'if cfg.get("_knowledge_root_source") == "default":',
    '    legacy_notes = os.path.abspath(os.path.join(sys.argv[1], "src", "notes", "vault"))',
    '    roots = [r for r in roots if os.path.normcase(os.path.abspath(r)) == os.path.normcase(legacy_notes)]',
    '    if len(roots) == 1: roots = []',
    'print("KNOWLEDGE_ROOTS=" + json.dumps(roots))'
  ].join('\n');
  const args = [
    '-B', '-c', script,
    moduleRoot,
    path.join(resolvedRoot, 'config', 'config.json')
  ];
  const opts = { env: { ...process.env }, timeout: 10000 };

  const spawnSync = require('child_process').spawnSync;
  const candidates = [];
  const seen = new Set();
  for (const candidate of [
    process.env.PYTHON,
    process.env.LT_PYTHON,
    path.join(resolvedRoot, '.venv', 'Scripts', 'python.exe'),
    path.join(resolvedRoot, '.venv', 'bin', 'python'),
    path.join(moduleRoot, '.venv', 'Scripts', 'python.exe'),
    path.join(moduleRoot, '.venv', 'bin', 'python'),
    'python'
  ]) {
    if (candidate && !seen.has(candidate)) {
      seen.add(candidate);
      candidates.push(candidate);
    }
  }
  let lastError = 'no_python_candidate';
  for (const python of candidates) {
    let result;
    try {
      result = spawnSync(python, args, opts);
    } catch (err) {
      lastError = 'spawn_error:' + (err && err.code ? err.code : 'unknown');
      continue;
    }
    if (!result || result.error) {
      lastError = result && result.error ? 'spawn_error:' + (result.error.code || 'unknown') : 'no_result';
      continue;
    }
    if (result.status !== 0) {
      lastError = 'resolver_exit:' + (result.status === null ? 'signal_or_timeout' : result.status);
      continue;
    }
    const line = String(result.stdout || '').split(/\r?\n/).find(
      (l) => l.startsWith('KNOWLEDGE_ROOTS=')
    );
    if (!line) {
      lastError = 'resolver_output_missing';
      continue;
    }
    try {
      const parsed = JSON.parse(line.slice('KNOWLEDGE_ROOTS='.length));
      if (!Array.isArray(parsed)) {
        lastError = 'resolver_output_invalid';
        continue;
      }
      const roots = [];
      const seenRoots = new Set();
      for (const raw of parsed) {
        if (typeof raw !== 'string' || !raw) {
          lastError = 'resolver_output_invalid';
          break;
        }
        const abs = path.resolve(raw);
        const key = normaliseKey(abs);
        if (!seenRoots.has(key)) {
          seenRoots.add(key);
          roots.push(abs);
        }
      }
      if (lastError === 'resolver_output_invalid') continue;
      return { roots: roots, error: null };
    } catch (err) {
      lastError = 'resolver_output_invalid';
    }
  }
  return { roots: [], error: lastError };
}

/** 规范化为可比较的小写绝对路径。 */
function normaliseKey(p) {
  const abs = path.resolve(p);
  return process.platform === 'win32' ? abs.toLowerCase() : abs;
}

/**
 * 判定绝对路径是否位于指定根之内。
 * Windows 盘符根（`C:\`）需要以自身分隔符结尾，避免生成 `C:\\` 导致
 * 边界比较失效，同时不得误匹配兄弟盘符或同前缀兄弟路径。
 */
function isWithin(absPath, root) {
  if (!root) return false;
  const key = normaliseKey(absPath);
  let rootKey = normaliseKey(root);
  if (process.platform === 'win32' && /^[a-z]:\\?$/.test(rootKey)) {
    rootKey = rootKey[0] + ':' + path.sep;
  }
  return key === rootKey || key.startsWith(rootKey.endsWith(path.sep) ? rootKey : rootKey + path.sep);
}

/** 把任意 fs 参数规范化为绝对路径；无法判定时返回 null。 */
function toAbsolute(candidate) {
  if (candidate === null || candidate === undefined) return null;
  if (typeof candidate === 'number') return null; // file descriptor
  let raw = candidate;
  try {
    if (Buffer.isBuffer(raw)) raw = raw.toString('utf8');
    else if (raw instanceof URL) raw = raw.pathname;
  } catch (err) {
    return null;
  }
  if (typeof raw !== 'string' || raw.length === 0) return null;
  try {
    return path.resolve(raw);
  } catch (err) {
    return null;
  }
}

/**
 * 判定绝对路径是否落在受保护区域内。
 *
 * 只有当路径确实位于 `projectRoot` **之内**时才可能受保护；项目根之外
 * 的路径（合成根、TEMP、系统目录）一律放行。
 */
function isProtected(absPath) {
  const root = STATE.projectRoot;
  if (!root) return false;
  const target = toAbsolute(absPath);
  if (!target) return false;

  // #142：解析后的外部知识根（含旧 obsidian 解析路径，与旧 src/notes 同等保护），允许位于项目根之外。
  if (STATE.knowledgeRoot && isWithin(target, STATE.knowledgeRoot)) return true;
  for (const extra of STATE.extraKnowledgeRoots) {
    if (extra && isWithin(target, extra)) return true;
  }

  let rel;
  try {
    rel = path.relative(root, target);
  } catch (err) {
    return false;
  }
  if (rel === '' || rel.startsWith('..') || path.isAbsolute(rel)) return false;

  // #142：解析后的外部知识根（与旧 src/notes 同等保护）。
  const parts = rel.split(/[\\/]+/).filter(Boolean);
  if (parts.length === 0) return false;

  if (BLOCKED_TOP_DIRS.indexOf(parts[0]) !== -1) return true;
  for (const sub of BLOCKED_SUBPATHS) {
    if (parts.length >= sub.length) {
      let match = true;
      for (let i = 0; i < sub.length; i += 1) {
        if (parts[i] !== sub[i]) { match = false; break; }
      }
      if (match) return true;
    }
  }
  return false;
}

/** 记录一次违规尝试并抛出，使调用方立刻失败。 */
function refuse(absPath, api) {
  const message =
    '[isolation-guard] ISOLATION VIOLATION: ' + api + ' refused to touch ' +
    'protected path: ' + absPath;
  STATE.violations.push({ path: absPath, api: api, message: message });
  const err = new Error(message);
  err.code = 'SAL_ISOLATION_VIOLATION';
  throw err;
}

/** 为某个 fs API 生成包装器。 */
function wrapSync(name) {
  const original = fs[name];
  if (typeof original !== 'function') return;
  fs[name] = function guardedSync(...args) {
    const abs = toAbsolute(args[0]);
    if (abs && isProtected(abs)) refuse(abs, 'fs.' + name);
    return original.apply(this, args);
  };
}

/** 为某个 fs.promises API 生成包装器。 */
function wrapPromise(name) {
  if (!fs.promises || typeof fs.promises[name] !== 'function') return;
  const original = fs.promises[name];
  fs.promises[name] = function guardedPromise(...args) {
    const abs = toAbsolute(args[0]);
    if (abs && isProtected(abs)) refuse(abs, 'fs.promises.' + name);
    return original.apply(this, args);
  };
}

/**
 * 安装守卫。幂等：重复调用只更新 projectRoot；已通过预加载解析成功的结果
 * 不会因为 runner 的无覆盖二次 install() 而丢失（runner 重装语义）。
 *
 * 知识根语义：
 * - 显式 `opts.knowledgeRoot !== undefined`（含空串，表示显式清空）或
 *   `SAL_KNOWLEDGE_ROOT` 环境变量 → 以显式值为准；
 * - 否则 `autoResolveConfig: true`（`--require` 预加载）从唯一 owner
 *   `server.app.config.load_config` 解析显式 `knowledge_root` 与旧
 *   `_notes_dir`；解析失败（配置损坏 / 显式路径非法 / 无可用 Python）
 *   必须 fail closed 抛错，绝不静默退化成"只有 legacy blocks"；
 *   **缺失 config 文件**仍是合法默认（owner 返回默认 notes 路径）；
 * - 后续无显式覆盖的重复 install() 若尚未解析成功（例如 runner 预加载
 *   阶段解析器不可用），再尝试一次解析；仍失败则保留预加载阶段记录的错误
 *   并 fail closed，而不是放行；
 * - 所有真实 install 路径（含切换 projectRoot、重装）只要解析器报错就
 *   fail closed；纯路径判定 / `--self-test` 通过内部 `internalProbe: true`
 *   保留原 install(options) 的不读盘语义。
 *
 * @param {{projectRoot?: string, knowledgeRoot?: string, autoResolveConfig?: boolean, internalProbe?: boolean}} options
 */
function failClosed(error) {
  const err = new Error(
    '[isolation-guard] config resolver failed; refusing to install with legacy-only protection: ' +
    error
  );
  err.code = 'SAL_CONFIG_RESOLUTION_FAILED';
  throw err;
}

function install(options) {
  const opts = options || {};
  const probeOnly = opts.internalProbe === true;
  const nextRoot = path.resolve(opts.projectRoot || process.env.SAL_GUARD_ROOT || defaultProjectRoot());
  const explicit = opts.knowledgeRoot !== undefined ? opts.knowledgeRoot : process.env.SAL_KNOWLEDGE_ROOT;
  let knowledgeRoot = null;
  let extraRoots = [];
  if (explicit !== undefined) {
    knowledgeRoot = explicit;
    STATE.autoResolvedRoot = null;
    STATE.configError = null;
  } else {
    const cached = STATE.autoResolvedRoot &&
      nextRoot === STATE.autoResolvedRoot.projectRoot
      ? STATE.autoResolvedRoot
      : null;
    if (cached && cached.error === null) {
      knowledgeRoot = cached.roots[0] || null;
      extraRoots = cached.roots.slice(1);
      STATE.configError = null;
    } else {
      const resolved = resolveKnowledgeRootFromConfig(nextRoot);
      if (resolved.error !== null) {
        if (!probeOnly) {
          // 切换 projectRoot、重装与 --require 预加载一律 fail closed；
          // 先记录根与错误（绝不把旧根的知识根继续挂在错误的新根上）。
          STATE.projectRoot = nextRoot;
          STATE.knowledgeRoot = null;
          STATE.extraKnowledgeRoots = [];
          STATE.blocked = ['data/**', 'config/**', 'src/notes/**'];
          STATE.autoResolvedRoot = { projectRoot: nextRoot, roots: [], error: resolved.error };
          STATE.configError = resolved.error;
          const probed = cached && cached.error !== null ? cached.error : resolved.error;
          const err = new Error(
            '[isolation-guard] config resolver failed; refusing to install with legacy-only protection: ' +
            probed
          );
          err.code = 'SAL_CONFIG_RESOLUTION_FAILED';
          throw err;
        }
        // 仅内部纯路径判定 / --self-test：保留错误状态，不读盘。
        STATE.autoResolvedRoot = { projectRoot: nextRoot, roots: [], error: resolved.error };
        STATE.configError = resolved.error;
      } else {
        knowledgeRoot = resolved.roots[0] || null;
        extraRoots = resolved.roots.slice(1);
        STATE.autoResolvedRoot = {
          projectRoot: nextRoot,
          roots: resolved.roots,
          error: null
        };
        STATE.configError = null;
      }
    }
  }
  STATE.projectRoot = nextRoot;
  STATE.knowledgeRoot = knowledgeRoot ? path.resolve(knowledgeRoot) : null;
  STATE.extraKnowledgeRoots = extraRoots.map((root) => path.resolve(root));
  const primaryLegacy = path.join(STATE.projectRoot, 'src', 'notes');
  const legacyVault = path.join(primaryLegacy, 'vault');
  const extraBlocked = [STATE.knowledgeRoot, ...STATE.extraKnowledgeRoots]
    .filter((root) => root && root !== STATE.projectRoot &&
      !isWithin(root, primaryLegacy) && root !== legacyVault && !isWithin(primaryLegacy, root));
  STATE.blocked = ['data/**', 'config/**', 'src/notes/**'];
  if (extraBlocked.length) STATE.blocked.push('<knowledgeRoot>/**');
  ['readFileSync', 'openSync', 'createReadStream', 'readdirSync', 'readlinkSync', 'realpathSync']
    .forEach(wrapSync);
  ['readFile', 'open', 'readdir'].forEach(wrapPromise);

  STATE.installed = true;
  return STATE;
}

/** 供自检与报告使用。 */
function describe() {
  return {
    installed: STATE.installed,
    projectRoot: STATE.projectRoot,
    blocked: STATE.blocked,
    configError: STATE.configError,
    violations: STATE.violations
  };
}

// 被 `--require` 预加载时自动安装（root 来自 SAL_GUARD_ROOT 或默认推导）。
if (require.main !== module) {
  install({
    projectRoot: process.env.SAL_GUARD_ROOT || defaultProjectRoot(),
    autoResolveConfig: true
  });
} else if (process.argv.indexOf('--self-test') !== -1) {
  const root = path.resolve(process.env.SAL_GUARD_ROOT || defaultProjectRoot());
  // 自检不读盘、不触碰真实 config；显式清空知识根仅做 legacy 拦截面自检。
  install({ projectRoot: root, knowledgeRoot: '', internalProbe: true });

  const mustBlock = [
    path.join(root, 'data', 'task_publisher.db'),
    path.join(root, 'data', 'task_publisher.db-wal'),
    path.join(root, 'data', 'task_publisher.db-shm'),
    path.join(root, 'config', 'config.json'),
    path.join(root, 'src', 'notes', 'vault', 'anything.md')
  ];
  const mustAllow = [
    path.join(root, 'tests', 'e2e-manual.js'),
    path.join(root, 'scripts', 'run_e2e_isolated.js'),
    path.join(require('os').tmpdir(), 'synthetic', 'data', 'synthetic.sqlite3')
  ];

  let failed = 0;
  mustBlock.forEach((target) => {
    if (!isProtected(target)) {
      console.error('[isolation-guard] 自检失败：本应被拦截却放行了 ' + target);
      failed += 1;
    }
  });
  mustAllow.forEach((target) => {
    if (isProtected(target)) {
      console.error('[isolation-guard] 自检失败：本应放行却拦截了 ' + target);
      failed += 1;
    }
  });

  if (failed === 0) {
    // 真实触发一次，确认拦截确实会抛错（只针对受保护路径，不读取内容）。
    let threw = false;
    try {
      fs.readFileSync(path.join(root, 'data', 'task_publisher.db'));
    } catch (err) {
      threw = err && err.code === 'SAL_ISOLATION_VIOLATION';
    }
    if (!threw) {
      console.error('[isolation-guard] 自检失败：受保护路径读取未触发拦截');
      failed += 1;
    }
  }

  if (failed === 0) {
    console.log('[isolation-guard] 自检通过：受保护路径全部拦截，合法路径全部放行');
    process.exit(0);
  }
  process.exit(1);
}

module.exports = {
  install: install,
  isProtected: isProtected,
  describe: describe,
  BLOCKED_TOP_DIRS: BLOCKED_TOP_DIRS,
  BLOCKED_SUBPATHS: BLOCKED_SUBPATHS,
  defaultProjectRoot: defaultProjectRoot
};
