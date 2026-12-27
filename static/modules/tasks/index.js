// static/modules/tasks/index.js - AR03-P3-B 任务域 ESM 业务 owner
//
// 「有哪些任务」的 **唯一权威**。闭包私有持有：
//   - allTasks（任务数组）
//   - allTags（标签数组）
//   - selectedTagFilter（当前标签筛选）
//   - 渲染防重入锁（_renderLock / _renderPending）与渲染代际（generation）
//   - presentation 模块的 import promise
//
// 职责边界（与 Timer Owner 的分工，见计划 §3.2 B-2）：
//   - **Tasks Owner** = 数据权威：任务列表、标签、筛选、网格渲染、
//     批量标签提示、依赖关系图弹窗。
//   - **Timer Owner** = 计时面板 DOM 权威：任务下拉框（#timerTaskSelect）
//     由 Timer Owner 渲染，本 owner **只** 通过注入的 getTasks() 提供数据。
//     本模块 **不得** 出现任何下拉框渲染代码。
//
// 依赖注入（owner 内 **不** 偷查 window）：
//   api / toast / escapeHtml / documentRef
//   prereqHint / buildTaskCardHtml
//   onTasksChanged（任务数据变化后的下游通知，例如下拉框刷新）
//
// 语义保护（与迁移前 static/app.js 逐条一致，**不改产品行为**）：
//   - loadTasks：GET /api/tasks?unlocked_only=false；失败
//     toast('加载任务失败: ' + msg, 'err')；
//   - loadTags：GET /api/tags；标签徽章 HTML 结构、当前筛选高亮、
//     「清除」徽章；
//   - filterByTag(id)：置筛选 → 重载标签 → 重绘网格；
//   - renderTasks：**防重入 + 代际防过期**（最新过滤/标签/任务数据获胜，
//     多次请求只产生一次真实绘制）；
//   - openBatchTags / openDepGraph：文案与 DOM 结构逐字保持。

import { renderTaskGrid } from './presentation.js';

// AR03-FE-0：契约名 `meta`。
//
// 本模块是 owner 工厂（``createTasksOwner(deps)``）**同时**承担页面级
// 生命周期契约（``meta`` / ``mount`` / ``unmount``）—— 它已被注册进
// ``static/app.entry.js`` 的 ``MODULE_CONTRACTS``（唯一装配根的唯一写者），
// 因此**不再是「契约孤儿」**：``registry.register('tasks', …)`` 有真实调用方，
// ``page:change`` 会真的 dispatch 到本模块的 ``mount``。
//
// AR03-FE-G04（批次 C-5 · 方案 α）曾刻意把它改名成 **非契约名**
// （``pageMeta`` / ``onPageMount`` / ``onPageUnmount``）以避免「契约孤儿」。
// AR03-FE-0 撤销那一层顾虑（登记为「契约名回归」），但 **保留旧名别名**，
// 使任何既有引用（含仅存在于本文件内的引用）继续可用。
var meta = {
  name: 'tasks',
  version: '1.0.0-p3b',
  deps: ['timer']
};

/**
 * 创建任务域 owner 实例。
 * @param {Object} deps 注入依赖（见文件头说明）
 */
export function createTasksOwner(deps) {
  var d = deps || {};

  var api = typeof d.api === 'function' ? d.api : null;
  var toast = typeof d.toast === 'function' ? d.toast : function () {};
  var escapeHtml = typeof d.escapeHtml === 'function'
    ? d.escapeHtml
    : function (s) { return String(s == null ? '' : s); };
  var documentRef = d.documentRef || (typeof document !== 'undefined' ? document : null);
  var prereqHint = typeof d.prereqHint === 'function' ? d.prereqHint : function () { return ''; };
  var buildTaskCardHtml = typeof d.buildTaskCardHtml === 'function'
    ? d.buildTaskCardHtml
    : function () { return ''; };
  var onTasksChanged = typeof d.onTasksChanged === 'function'
    ? d.onTasksChanged
    : function () {};

  // ---- 唯一可变状态（闭包私有）------------------------------------------
  var allTasks = [];
  var allTags = [];
  var selectedTagFilter = null;
  var renderLock = false;
  var renderPending = false;
  var renderGeneration = 0;
  var loadGeneration = 0;
  var tagsGeneration = 0;

  function requireApi() {
    if (!api) throw new Error('任务 owner 缺少 api 依赖');
    return api;
  }

  // ---- 只读访问器（全部返回原始值或冻结投影）---------------------------
  //
  // FE-4 / #110：装配根把整个 owner 暴露为 `window.__tasksOwner` ⇒
  // **每个** 公开方法的返回值都是外部可达的。因此：
  //   * 绝不返回私有 allTasks / allTags 数组或内部任务对象；
  //   * 只返回原始值（number / null / id / boolean）或 **冻结投影**；
  //   * 投影每次都是新拷贝（调用方改它不影响权威）。

  /** 任务响应里真实存在的嵌套容器列（见 server/blueprints/tasks_bp.py）。 */
  var NESTED_TASK_FIELDS = ['tags', 'prerequisite_ids'];

  /**
   * 深一层拷贝并冻结一个任务/标签对象（只复制真实存在的嵌套容器）。
   * @param {Object} o
   * @returns {Object} 冻结副本
   */
  function frozenCopy(o) {
    var c = Object.assign({}, o);
    NESTED_TASK_FIELDS.forEach(function (k) {
      if (Array.isArray(c[k])) c[k] = Object.freeze(c[k].slice());
    });
    return Object.freeze(c);
  }

  /**
   * 输入边界的归一复制：调用方的数组/对象**不再被保留**。
   * @param {*} list
   * @returns {Array} 自有对象组成的普通数组（权威内部使用）
   */
  function normalizeInput(list) {
    var out = [];
    if (!Array.isArray(list)) return out;
    for (var i = 0; i < list.length; i += 1) {
      if (list[i] && typeof list[i] === 'object') out.push(frozenCopy(list[i]));
    }
    return out;
  }

  /**
   * 任务数量（原始值）。
   * @returns {number}
   */
  function getTaskCount() {
    return allTasks.length;
  }

  /**
   * 当前任务列表的冻结投影（每次新拷贝）。
   * @returns {Array}
   */
  function getTaskViews() {
    return Object.freeze(allTasks.map(frozenCopy));
  }

  /**
   * 当前标签列表的冻结投影（每次新拷贝）。
   * @returns {Array}
   */
  function getTagViews() {
    return Object.freeze(allTags.map(function (t) { return Object.freeze(Object.assign({}, t)); }));
  }

  /**
   * 当前标签筛选（null = 不过滤）。原始值，可安全外泄。
   * @returns {*}
   */
  function getSelectedTagFilter() {
    return selectedTagFilter;
  }

  /**
   * 按 id 取任务的冻结投影（不返回内部对象）。
   * @param {number|string} taskId
   * @returns {Object|null}
   */
  function findTaskView(taskId) {
    var numericId = (typeof taskId === 'number') ? taskId : parseInt(taskId, 10);
    if (!isFinite(numericId) || numericId <= 0) return null;
    for (var i = 0; i < allTasks.length; i += 1) {
      if (allTasks[i] && Number(allTasks[i].id) === numericId) return frozenCopy(allTasks[i]);
    }
    return null;
  }

  /**
   * 只读遍历任务（回调收到冻结投影）。
   * @param {Function} fn
   */
  function forEachTaskView(fn) {
    if (typeof fn !== 'function') return;
    for (var i = 0; i < allTasks.length; i += 1) fn(frozenCopy(allTasks[i]));
  }

  // ---- 窄 setter（计划 §3.2 B-3）--------------------------------------
  /**
   * **窄**写入入口：直接设置权威任务数组。
   *
   * 存在的唯一理由：权威数据必须 **只有一份**，而外部（合成测试台 /
   * 装配根）需要一种方式把已知的任务集合 **注入** 这份权威数据 ——
   * 而不是绕开它另建一份副本（那会产生第二状态源）。
   *
   * 因此本 setter **替换** 权威数组（而不是追加），并触发下游通知
   * （下拉框刷新）。它 **不是** 业务 API 的替代品：真实数据仍只经
   * ``loadTasks()`` 从服务端取得。
   *
   * @param {Array} list
   * @returns {Array} 设置后的权威数组
   */
  function setTasks(list) {
    allTasks = normalizeInput(list);
    onTasksChanged();
    return Object.freeze({ applied: true, count: allTasks.length });
  }

  /**
   * **窄**写入入口：设置权威标签数组（输入在边界被复制）。
   * @param {Array} list
   * @returns {Object} 冻结状态对象
   */
  function setTags(list) {
    allTags = normalizeInput(list);
    renderTagBar();
    return Object.freeze({ applied: true, count: allTags.length });
  }

  // ---- 加载 -------------------------------------------------------------
  /**
   * 加载任务列表并重绘网格。
   * @returns {Promise<Array>} 加载到的任务数组（失败时为原数组）
   */
  async function loadTasks() {
    var generation = ++loadGeneration;
    try {
      var raw = await requireApi()('/api/tasks?unlocked_only=false');
      if (generation !== loadGeneration) {
        // 迟到的旧快照：绝不覆盖更新的结果。
        return Object.freeze({ ok: false, count: allTasks.length, stale: true });
      }
      allTasks = normalizeInput(raw);
      await renderTasks();
      onTasksChanged();
    } catch (e) {
      toast('加载任务失败: ' + (e.message || ''), 'err');
      return Object.freeze({ ok: false, count: allTasks.length });
    }
    return Object.freeze({ ok: true, count: allTasks.length });
  }

  /**
   * 加载标签并重绘标签栏。
   */
  async function loadTags() {
    var generation = ++tagsGeneration;
    try {
      var raw = await requireApi()('/api/tags');
      if (generation !== tagsGeneration) {
        return Object.freeze({ ok: false, count: allTags.length, stale: true });
      }
      allTags = normalizeInput(raw);
      renderTagBar();
    } catch (e) {
      return Object.freeze({ ok: false, count: allTags.length });
    }
    return Object.freeze({ ok: true, count: allTags.length });
  }

  var tagsBarBound = false;
  var tagBarClickHandler = null;

  function bindTagBar() {
    if (tagsBarBound || !documentRef) return;
    var bar = documentRef.getElementById('tagsBar');
    if (!bar || typeof bar.addEventListener !== 'function') return;
    tagsBarBound = true;
    tagBarClickHandler = function (ev) {
      var target = ev && ev.target;
      if (!target || typeof target.closest !== 'function') return;
      var chip = target.closest('[data-tag-filter]');
      if (!chip) return;
      var raw = chip.getAttribute('data-tag-filter');
      var id = raw === 'clear' || raw === 'null' || raw == null
        ? null
        : Number(raw);
      filterByTag(id);
    };
    bar.addEventListener('click', tagBarClickHandler);
  }

  /**
   * 渲染标签栏（当前筛选高亮 + 「清除」徽章）；事件由 #tagsBar 委托监听。
   */
  function renderTagBar() {
    bindTagBar();
    if (!documentRef) return;
    var bar = documentRef.getElementById('tagsBar');
    if (!bar) return;
    bar.innerHTML = allTags.map(function (t) {
      return '<span class="badge ' + (selectedTagFilter === t.id ? 'bg-gold' : 'bg-blue') +
        '" role="button" tabindex="0" data-tag-filter="' + escapeHtml(String(t.id)) + '">' +
        escapeHtml(t.name) + ' (' + escapeHtml(String(t.task_count)) + ')</span>';
    }).join('');
    if (selectedTagFilter) {
      bar.innerHTML += '<span class="badge bg-red" role="button" tabindex="0" data-tag-filter="clear">清除</span>';
    }
  }

  /**
   * 按标签筛选：置筛选 → 重载标签 → 重绘网格。
   * @param {number|string|null} id null = 清除筛选
   */
  async function filterByTag(id) {
    selectedTagFilter = id;
    await loadTags();
    await renderTasks();
    return Object.freeze({ selected: selectedTagFilter });
  }

  // ---- 渲染（防重入 + 代际防过期）--------------------------------------
  /**
   * 重绘任务网格。
   *
   * 防重入语义（**必须完整保留**）：
   *   - 正在渲染时再来一次请求 → 记 pending，本次渲染结束后补渲染一次；
   *   - 每次请求领一个代际号；旧一代到达时 **不再写 DOM**，
   *     由最新一代负责 → 「最新过滤/标签/任务数据获胜」；
   *   - 多次请求只产生一次真实绘制（无事件洪水）。
   *
   * @returns {Promise<boolean>} 是否真的写了一屏
   */
  async function renderTasks() {
    var generation = ++renderGeneration;
    if (renderLock) { renderPending = true; return false; }
    renderLock = true;
    var rendered = false;
    try {
      if (generation === renderGeneration) {
        rendered = !!renderTaskGrid({
          getTasks: getTaskViews,
          getTags: getTagViews,
          getSelectedTagFilter: getSelectedTagFilter,
          prereqHint: prereqHint,
          buildTaskCardHtml: buildTaskCardHtml,
          escapeHtml: escapeHtml
        });
      }
    } catch (e) {
      console.error('[tasks] renderTasks', e);
    } finally {
      renderLock = false;
    }
    if (renderPending) {
      renderPending = false;
      await renderTasks();
    }
    return rendered;
  }

  // ---- 批量标签 / 依赖图 ------------------------------------------------
  /**
   * 批量标签提示（文案逐字保持）。
   */
  async function openBatchTags() {
    toast('选择任务后点击编辑，在标签栏中添加标签即可', 'inf');
  }

  /**
   * 打开依赖关系图弹窗。
   */
  async function openDepGraph() {
    try {
      var r = await requireApi()('/api/dependencies');
      var nodes = r.nodes || [];
      var edges = r.edges || [];
      var view = '<div class="g2"><div class="card"><div class="section-title"><i class="fa-solid fa-circle-nodes"></i> 节点 (' + nodes.length + ')</div>';
      nodes.slice(0, 100).forEach(function (n) {
        var cls = n.completed ? 'bg-green' : (n.is_unlocked ? 'bg-blue' : 'bg-purple');
        view += '<div class="flex gap8 ac mb8"><span class="badge ' + cls + '">' +
          (n.completed ? '完成' : (n.is_unlocked ? '解锁' : '阻塞')) + '</span> ' + n.name + ' (ID:' + n.id + ')</div>';
      });
      view += '</div><div class="card"><div class="section-title"><i class="fa-solid fa-link"></i> 依赖关系 (' + edges.length + ')</div>';
      edges.slice(0, 100).forEach(function (e) {
        var from = nodes.find(function (n) { return n.id === e.from; });
        var to = nodes.find(function (n) { return n.id === e.to; });
        view += '<div class="flex gap8 ac mb8"><span class="badge bg-blue">' + (from ? from.name : 'ID:' + e.from) +
          '</span> <i class="fa-solid fa-arrow-right"></i> <span class="badge bg-purple">' +
          (to ? to.name : 'ID:' + e.to) + '</span></div>';
      });
      view += '</div></div>';
      var m = documentRef.createElement('div');
      m.className = 'modal-overlay';
      m.innerHTML = '<div class="modal" style="max-width:800px"><h2>依赖关系图</h2>' + view +
        '<div class="modal-actions"><button class="btn" id="depGraphClose">关闭</button></div></div>';
      documentRef.body.appendChild(m);
      m.querySelector('#depGraphClose').addEventListener('click', function () { m.remove(); });
      m.addEventListener('click', function (ev) { if (ev.target === m) m.remove(); });
    } catch (e) {
      toast(e.message || '加载失败', 'err');
    }
  }

  return {
    // --- 只读数据面（原始值或冻结投影，绝不返回权威）---
    getTaskCount: getTaskCount,
    getTaskViews: getTaskViews,
    getTagViews: getTagViews,
    getSelectedTagFilter: getSelectedTagFilter,
    findTaskView: findTaskView,
    forEachTaskView: forEachTaskView,
    // --- 窄 setter（唯一权威数据的注入入口，输入在边界被复制）---
    setTasks: setTasks,
    setTags: setTags,
    // --- 加载 / 渲染 ---
    loadTasks: loadTasks,
    loadTags: loadTags,
    renderTasks: renderTasks,
    renderTagBar: renderTagBar,
    filterByTag: filterByTag,
    // --- 弹窗 ---
    openBatchTags: openBatchTags,
    openDepGraph: openDepGraph
  };
}

// ---------------------------------------------------------------------------
// 页面生命周期钩子（registry Feature 契约）
// ---------------------------------------------------------------------------
//
// AR03-FE-0：本模块已注册进 ``static/app.entry.js`` 的
// ``MODULE_CONTRACTS`` ⇒ ``mount`` / ``unmount`` 是 **真实的** registry 契约
// （不再是「实现了却没人注册」的契约孤儿）：``registry.register('tasks', …)``
// 有真实调用方，``page:change`` 会真的 dispatch 到本模块的 ``mount``。
//
// AR03-FE-G04（批次 C-5 · 方案 α）曾刻意把它改名成 **非契约名**
// （``pageMeta`` / ``onPageMount`` / ``onPageUnmount``）以避免「契约孤儿」。
// AR03-FE-0 撤销那一层顾虑（登记为「契约名回归」），但 **保留旧名别名**，
// 使任何既有引用（含仅存在于本文件内的引用）继续可用。
//
// FE-4 / #110：`window.__tasksOwner` 现在由唯一装配根（``app.entry.js``）
// 以只读 getter 写入 ⇒ 本探针读到的是同一个 owner 实例。
// owner 缺失时 **必须可见地报错**，绝不把空列表当成「加载成功」。
//
// 本模块的 mount 语义：任务页可见时挂载，离开时卸载。
// unmount 只释放 **本模块自己的** 监听 / 待补渲染标记，
// **绝不** 清空权威数据（任务数据在下次 load 时刷新）。

var _mounted = false;

function mount(rootEl, ctx) {
  if (_mounted) return;
  _mounted = true;
  var owner = (typeof window !== 'undefined' && window.__tasksOwner) ? window.__tasksOwner : null;
  if (!owner) {
    console.error('[tasks] owner 未就绪：tasks owner 尚未装配，跳过初始加载');
  } else {
    try {
      owner.loadTags();
      owner.loadTasks();
    } catch (e) { console.error('[tasks] mount', e); }
  }
  var bus = (typeof window !== 'undefined' && window.SAL && window.SAL.core && window.SAL.core.eventBus) || null;
  if (bus) bus.emit('module:mounted', { name: meta.name });
}

function unmount(rootEl) {
  if (!_mounted) return;
  _mounted = false;
  var bus = (typeof window !== 'undefined' && window.SAL && window.SAL.core && window.SAL.core.eventBus) || null;
  if (bus) bus.emit('module:unmounted', { name: meta.name });
}

// AR03-FE-0：旧名保留为 **别名**（行为逐字等价），零外部引用被破坏。
var pageMeta = meta;
var onPageMount = mount;
var onPageUnmount = unmount;

export { meta, mount, unmount, pageMeta, onPageMount, onPageUnmount };
export default {
  meta: meta,
  mount: mount,
  unmount: unmount
};
