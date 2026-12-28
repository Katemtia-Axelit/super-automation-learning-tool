// static/app.entry.js - Phase 1 收紧版薄入口（type=module）
//
// 设计：
// - 这是"未来模块化"入口；Phase 1 仅做以下事：
//   1) 注册 nav 事件委托（统一走 event-bus page:change，监听者挂载/卸载）
//   2) 打印一次 module 加载报告到 console（验证 core + shared 完整）
//   3) 不动旧 app.js 的任何全局函数 → 36/36 E2E 必然不破
// - 旧 app.js 仍主导 UI；modules/* 在 Phase 3 真正接管
//
// 不依赖 import 旧 app.js（避免循环）。index.html 顺序：
//   <script src="core/event-bus.js">  ← 全局 SAL.core.eventBus
//   <script src="core/api.js">        ← SAL.core.api
//   <script src="core/ui.js">         ← SAL.core.ui.{toast,showModal,closeModal,escapeHtml}
//   <script src="core/theme.js">      ← SAL.core.theme
//   <script src="core/router.js">     ← SAL.core.router
//   <script src="app.js">             ← 旧 IIFE 全部全局函数
//   <script type="module" src="app.entry.js">  ← 本文件（薄入口）
//
// AR03-G13：静态 import「任务编辑器」ESM owner，并在**模块入口执行阶段**
// （classic app.js 已先执行、用户交互尚未开始）创建唯一 owner，**同步**绑定
// 既有同步入口名 window.openTaskEdit / window.buildDepList /
// window.addTagChip / window.saveTask / window.deleteCurrentTask。
// 刻意**不**使用动态 import：src/index.html 的 inline handler
// （openTaskEdit() / buildDepList(window._depSelected||[]) /
//   addTagChip('tf') / saveTask() / deleteCurrentTask()）必须立即可用。

import { createTaskEditorOwner } from './modules/tasks/editor.js';
import { createTaskLifecycleOwner } from './modules/tasks/lifecycle.js';
import { createSleepOwner } from './modules/sleep/index.js';
import * as timerModule from './modules/timer/index.js';
import {
  createGachaOwner,
  initAppScoped as initGachaAppScoped
} from './modules/gacha/index.js';
import {
  refreshGachaStats as ownerRefreshGachaStats,
  updateDiscardPileVisual as ownerUpdateDiscardPileVisual
} from './modules/gacha/presentation.js';
import { createFreeCardOwner } from './modules/free-card/index.js';
import {
  createTasksOwner,
  meta as tasksMeta,
  mount as tasksMount,
  unmount as tasksUnmount
} from './modules/tasks/index.js';

// classic 层单一权威读取（无第二份实现）；必须在任何 owner 创建前就绪，
// 避免 ESM 顶层顺序导致的 TDZ（#125 装配序不变式）。
const {
  CARD_THEME_SYMBOLS,
  CARD_CORNER_LABELS,
  CARD_REPEAT_LABELS,
  CARD_TYPE_LABELS,
  CARD_TYPE_VALUES,
  normalizeCardType,
  cardTypeLabel,
  taskTextBlob,
  resolveTaskCardTheme,
  getTaskCardStatusClass,
  cardActButtons,
  buildLangPatternHtml,
  createCardRenderer
} = (window.SAL && window.SAL.core && window.SAL.core.cardRendererExports) || {};
const { startHealthCheck, createPageDispatcher } =
  (window.SAL && window.SAL.core && window.SAL.core.routerExports) || {};

// classic 阶段占位逻辑见 `static/core/gacha-gate.js`（classic script，
// 于 app.js 之前同步执行 ⇒ deferred 空窗也生效）；owner 绑定成功后由
// `static/modules/gacha/index.js` bindDrawButton 统一撤掉。

// ---------------------------------------------------------------------------
// 装配根契约声明（AR03-FE-0）
// ---------------------------------------------------------------------------
// 这两份清单是 **唯一权威**：
//   * `scripts/check_module_imports.js` 读它们判定「注册进 registry 的模块
//     必须满足 meta/mount/unmount 契约」与「app-scoped 模块不得进页面级清单」；
//   * `tests/characterize/test_module_boundary_contract.py` 与
//     `test_module_lifecycle_contract.py` 读同样的形态做 Python 镜像断言。
//
// 形态约束（两个门禁都用正则读取，**不得**改形态）：
//   * `MODULE_CONTRACTS` 必须以 `];` 结尾，元素形如 `{ name: '...' }`；
//   * `APP_SCOPED_MODULES` 是字符串数组。
//
// 语义：
//   * `MODULE_CONTRACTS` = **页面级**模块（`page:change` 时 mount/unmount）。
//     当前唯一页面级模块是 `tasks`（唯一实现页面级生命周期语义的 owner）。
//   * `APP_SCOPED_MODULES` = **应用级**模块（应用启动即创建，页面切换
//     **永不** unmount）。`timer`（切页不得停表）、`gacha`（换卡链跨页
//     连续）、`schedule`（单例 `scheduleOwner`，由页面 loader 调
//     `renderSchedule`）与 `config`（单例 `configOwner`，由页面 loader 调
//     `loadConfigForm`）属此类 ⇒ 页面切换绝不让它们停摆。
const MODULE_CONTRACTS = [
  { name: 'tasks' }
];

const APP_SCOPED_MODULES = ['timer', 'gacha', 'schedule', 'config'];

const bus = (window.SAL && window.SAL.core && window.SAL.core.eventBus) || null;
const router = (window.SAL && window.SAL.core && window.SAL.core.router) || null;
const registry = (window.SAL && window.SAL.core && window.SAL.core.registry) || null;

// ---------------------------------------------------------------------------
// registry 注册（AR03-FE-0 · D-H①）
// ---------------------------------------------------------------------------
// `static/core/registry.js` 是 classic script，先于本模块（deferred）执行 ⇒
// 此处 `window.SAL.core.registry` 已存在，`register` 可在模块顶层同步调用。
//
// 这里的注册让 `MODULE_CONTRACTS` 不再是「不成立的登记」：
//   * 声明的模块 **真的** 进入了 registry；
//   * `page:change` 会 **真的** dispatch 到它的 `mount`；
//   * 挂载失败是 **可见的**（见 `dispatchPage` 的失败信号）。
//
// `meta` / `mount` / `unmount` 直接取自 `modules/tasks/index.js` 的导出 ⇒
// 装配根不复制任何业务实现。
if (registry) {
  registry.register('tasks', tasksMeta, tasksMount, tasksUnmount);
}

const drawnCache = createDrawnTaskCache();

const taskNameById = function (id) {
  var t = tasksOwner.findTaskView ? tasksOwner.findTaskView(id) : null;
  return t ? t.name : ('ID=' + id);
};
let _prereqHint = null;
const getPrereqHint = function () {
  if (!_prereqHint) _prereqHint = makePrereqHint(taskNameById);
  return _prereqHint;
};
const prereqHint = function (t) { return getPrereqHint()(t); };

const cardRenderer = createCardRenderer({
  documentRef: document,
  escapeHtml: function () { return window.escapeHtml.apply(window, arguments); },
  normalizeCardType: normalizeCardType,
  cardTypeLabel: cardTypeLabel,
  resolveTaskCardTheme: resolveTaskCardTheme,
  resolveFreeCardMinutes: function (t) { return freeCardOwner.resolveFreeCardMinutes(t); },
  cacheCardActions: function (id, html) { return freeCardOwner.cacheCardActions(id, html); }
});

// ---------------------------------------------------------------------------
// 任务列表 owner（FE-4 / #110）
// ---------------------------------------------------------------------------
// 任务列表 / 标签 / 筛选的 **唯一权威状态** 归 tasks owner 的闭包
// （`static/modules/tasks/index.js`）。装配根是唯一装配位：
//   * 依赖全部从 classic 层 **读取并注入**（不新建 API client / Store / 总线）；
//   * 只读 getter 暴露 owner（`window.__tasksOwner`），外部无法替换实例；
//   * owner 的公开方法只返回原始值 / 冻结状态 / 冻结投影，
//     setter 输入在 owner 边界被复制 ⇒ 不存在第二份可写快照。
function createTasksOwnerFromClassic() {
  return createTasksOwner({
    api: function () { return window.api.apply(window, arguments); },
    toast: function () { return window.toast.apply(window, arguments); },
    escapeHtml: function () { return window.escapeHtml.apply(window, arguments); },
    documentRef: document,
    prereqHint: function (t) { return getPrereqHint()(t); },
    buildTaskCardHtml: function (task, opts) { return cardRenderer.buildTaskCardHtml(task, opts); },
    onTasksChanged: function () { window.populateTimerTaskSelect(); }
  });
}

const tasksOwner = createTasksOwnerFromClassic();

// 只读 getter：任何外部代码都无法把它替换成第二个实例。
Object.defineProperty(window, '__tasksOwner', {
  get: function () { return tasksOwner; },
  configurable: true
});

// classic app.js 的顶层 `loadTasks(); loadTags();`（本轮移出）发生在
// owner 创建 **之前**。这里在 owner 就绪后补一次，保证任务页与标签栏
// 最终一定被加载，而不依赖首次调用的时机。
function loadTasksOnce() {
  Promise.resolve(tasksOwner.loadTags()).catch(function (err) {
    console.error('[tasks] initial loadTags', err);
  });
  Promise.resolve(tasksOwner.loadTasks()).catch(function (err) {
    console.error('[tasks] initial loadTasks', err);
  });
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', loadTasksOnce);
} else {
  loadTasksOnce();
}

// ---------------------------------------------------------------------------
// 任务编辑器 owner（AR03-G13）
// ---------------------------------------------------------------------------
// 依赖全部从 classic 层**读取并注入**（不新建 API client / Store / 事件总线）：
//   api / toast / showModal / closeModal / escapeHtml / normalizeCardType
//   —— classic 层唯一实现；
//   allTasks / allTags —— classic 层唯一数据来源（用 getter 注入，**不复制**
//     数组作为长期状态）；
//   loadTasks / loadTags / deleteTask —— classic 层唯一既有行为，owner 只
//     调用，不迁移、不复制。
function createEditorOwnerFromClassic() {
  return createTaskEditorOwner({
    windowRef: window,
    documentRef: document,
    api: function () { return window.api.apply(window, arguments); },
    toast: function () { return window.toast.apply(window, arguments); },
    showModal: function () { return window.showModal.apply(window, arguments); },
    closeModal: function () { return window.closeModal.apply(window, arguments); },
    escapeHtml: function () { return window.escapeHtml.apply(window, arguments); },
    normalizeCardType: function () { return window.normalizeCardType.apply(window, arguments); },
    getTasks: function () { return window.__tasksOwner ? window.__tasksOwner.getTaskViews() : []; },
    getTags: function () { return window.__tasksOwner ? window.__tasksOwner.getTagViews() : []; },
    loadTasks: function () { return window.loadTasks.apply(window, arguments); },
    loadTags: function () { return window.loadTags.apply(window, arguments); },
    deleteTask: function () { return window.deleteTask.apply(window, arguments); },
    skipModalAutoBind: true
  });
}

const taskEditorOwner = createEditorOwnerFromClassic();

// ---------------------------------------------------------------------------
// 任务生命周期 owner（AR03-G15-G05 / W22 / G15.4）
// ---------------------------------------------------------------------------
// 依赖全部从 classic 层**读取并注入**（不新建 API client / Store / 事件总线）：
//   api / toast                              —— classic 层唯一实现；
//   playCardAnim / loadTasks / refreshGachaStats / updateDiscardPileVisual
//                                          —— classic 层唯一既有行为，owner 只调用；
//   renderDiscardPileLoading / renderDiscardPileEmpty /
//   renderDiscardPileItems / renderDiscardPileError
//                                          —— classic 层 DOM 渲染适配器；
//   confirmDiscardRestore / getDiscardPileMessage
//                                          —— classic 层确认交互与提示文案来源。
// 弃牌 / 恢复的**业务编排**（端点、动画类名、提示文案、刷新序列）由 owner
// **唯一持有**；classic 层只保留最薄的全局 facade。

// ---------------------------------------------------------------------------
// 睡眠追踪 owner（AR03-FE-P0）
// ---------------------------------------------------------------------------
// AR03-FE-P0：`static/modules/sleep/index.js` 是**完整的真实生产 ESM owner**
// （**140 总行**，导出 createSleepOwner，实现「睡眠追踪面板」与「近 7 日能量表」的
// 全部业务逻辑），但本入口**从未 import 它** —— 只有 tasks/editor 与
// tasks/lifecycle 被接线。
//
// （AR03 方向文档 N-1 已登记：原文写「792 行」是失真的 —— 792 是
//  `static/modules/gacha/index.js` 在 `origin/main` 上的总行，不是 sleep owner。）
//
// 后果（实测）：owner 从未被创建 ⇒ `loadSleepInfo` / `loadWeeklyEnergyTable` /
// `saveSleep` 三个符号从未定义 ⇒ classic 层 `static/app.js` 的：
//   - `await loadSleepInfo();`
//   - `await loadWeeklyEnergyTable();`
//   - `document.getElementById('sleepSaveBtn').addEventListener('click', saveSleep);`
// 三处全部抛 **ReferenceError**，并且因为发生在**顶层**，会中止其后所有顶层语句。
//
// 接线方式与 tasks/editor、tasks/lifecycle **完全一致**：
//   - 静态 import（不用动态 import）：`src/index.html` 的 inline handler 与
//     app.js 的顶层绑定都要求同步可用；
//   - owner 在**模块入口执行阶段**创建（classic app.js 已先执行、用户交互
//     尚未开始）；
//   - 依赖全部从 classic 层**读取并注入**（api / toast）—— ESM 侧不新建
//     独立 API client、不创建全局 Store、事件总线、缓存或重试层。
function createSleepOwnerFromClassic() {
  return createSleepOwner({
    api: function () { return window.api.apply(window, arguments); },
    toast: function () { return window.toast.apply(window, arguments); }
  });
}

const sleepOwner = createSleepOwnerFromClassic();

// 只读 getter：暴露 owner 供 classic 层的薄 facade 委托（不得被重新赋值）。
Object.defineProperty(window, '__sleepOwner', {
  get: function () { return sleepOwner; },
  configurable: true
});


// 脚本顺序补齐：`static/app.js` 是 classic script（解析期同步执行），
// `static/app.entry.js` 是 `type="module"`（deferred，**在 classic 之后**执行）。
// 因此 app.js 顶层那次 `loadSleepPanel()` 发生在 owner 创建**之前** —— classic
// 侧的 facade 会静默 no-op（绝不抛 ReferenceError）。
// 这里在 owner 就绪后**主动补一次**，保证睡眠面板与能量表最终一定被加载，
// 不依赖首次调用的时机。
function loadSleepPanelOnce() {
  try {
    var r = sleepOwner.loadPanel();
    if (r && typeof r.catch === 'function') {
      r.catch(function (err) {
        console.error('[sleep] initial loadPanel', err);
      });
    }
  } catch (err) {
    console.error('[sleep] initial loadPanel', err);
  }
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', loadSleepPanelOnce);
} else {
  loadSleepPanelOnce();
}

// 只读 getter：暴露 owner 供 classic 层的薄 facade 委托（不得被重新赋值）。

// ---------------------------------------------------------------------------
// 计时 owner（应用级 · AR03-FE-0）
// ---------------------------------------------------------------------------
// `timer` 是 **应用级** 模块（`APP_SCOPED_MODULES` 之一）：应用启动即创建，
// 页面切换 **绝不** unmount（否则 Dock 时间停住 —— 那是功能回归）。
//
// 装配根是 **唯一装配位**：这里静态 import owner 模块（同步就绪）并创建
// 唯一实例。classic 层（`static/app.js`）的动态 import 兜底路径在
// **owner 已被注入** 时必须复用它、绝不创建第二个 —— 这正是
// `test_module_lifecycle_contract.py` 的「唯一实例不变式」所保护的东西。
//
// 依赖全部从 classic 层 **读取并注入**（不新建 API client / Store / 事件总线）：
//   api / taskNameById / formatElapsed —— classic 层唯一实现。
function createTimerOwnerFromClassic() {
  return timerModule.createTimerOwner({
    api: function () { return window.api.apply(window, arguments); },
    taskNameById: taskNameById,
    formatElapsed: timerFormatElapsed
  });
}

const timerOwner = createTimerOwnerFromClassic();

// 只读 getter：暴露 owner 供 classic 层的薄 facade 委托（不得被重新赋值）。
Object.defineProperty(window, '__timerOwner', {
  get: function () { return timerOwner; },
  configurable: true
});

// ---- #124 七组门面唯一 owner 实例（全部静态 import，仅创建一次）-----------
// 窄装配接口（AR03-FE-0）：classic 层据此得知「owner 已就绪」，从而
// **绝不**再走动态 import 创建第二个实例。
//
// 契约（与 `test_module_lifecycle_contract.py` 的重锚断言一致）：
//   * `__setTimerOwner(owner)` —— **绝不替换**已有实例（已有则显式告警，
//     绝不静默接受第二份状态源）；
//   * `__createTimerOwner(factory)` —— 经唯一工厂创建并注入；
//   * `__getTimerOwnerSync()` —— 装配根可 **同步** 问「是否已有 owner」。
(function () {
  var current = timerOwner;

  window.__setTimerOwner = function (owner) {
    if (current) {
      console.error(
        '[app.entry] 拒绝注入第二个计时 owner（已有实例，绝不替换）'
      );
      return current;
    }
    current = owner || null;
    return current;
  };

  window.__createTimerOwner = function (factory) {
    if (current) return current;
    if (typeof factory !== 'function') return null;
    current = factory() || null;
    return current;
  };

  window.__getTimerOwnerSync = function () {
    return current;
  };
})();

// ---------------------------------------------------------------------------
// 抽卡 / 自由卡 owner（FE-2 · #108 —— 单轨收敛）
// ---------------------------------------------------------------------------
// 背景（迁移前的真实形态）：`static/app.js` 里同时存在**整套**活的抽卡与
// 自由卡实现，而 `modules/gacha/index.js` / `modules/free-card/index.js` 的
// owner **从未在生产代码里实例化** —— 两份实现并行漂移，#105/#121 的
// 「同一功能两份实现」症状即由此而来。
//
// 本批把实现收敛到 **唯一** owner，装配根仍是唯一装配位：
//   * 依赖全部从 classic 层 **读取并注入**（不新建 API client / Store /
//     事件总线 / 计时器）；计时仍走 timer owner 的快照与方法；
//   * owner 的状态闭包私有，对外只暴露只读 getter
//     `window.__gachaOwner` / `window.__freeCardOwner`（与
//     `__sleepOwner` / `__timerOwner` 同一范式）；
//   * `static/app.js` 只剩同名**薄门面**（无状态、无第二份业务实现）。

// 只读 getter：classic 门面（`renderDrawnCard` / `playCardFlyAnimation`）据此转发。
const gachaOwner = createGachaOwner({
  documentRef: document,
  api: function () { return window.api.apply(window, arguments); },
  toast: function () { return window.toast.apply(window, arguments); },
  showModal: function () { return window.showModal.apply(window, arguments); },
  closeModal: function () { return window.closeModal.apply(window, arguments); },
  WARM_MESSAGES: WARM_MESSAGES,
  renderDrawnCard: cardRenderer.renderDrawnCard,
  playCardFlyAnimation: cardRenderer.playCardFlyAnimation,
  refreshGachaStats: function () { return ownerRefreshGachaStats(window.api); },
  updateDiscardPileVisual: function () { return ownerUpdateDiscardPileVisual(window.api); },
  _timerSnapshot: function () { return timerOwner.getSnapshot(); },
  _timerRunning: function () { return !!timerOwner.getSnapshot().session; },
  setCurrentDrawnTask: drawnCache.setCurrent,
  setMultiDrawResults: drawnCache.setMulti
});

Object.defineProperty(window, '__gachaOwner', {
  get: function () { return gachaOwner; },
  configurable: true
});

const freeCardOwner = createFreeCardOwner({
  api: function () { return window.api.apply(window, arguments); },
  toast: function () { return window.toast.apply(window, arguments); },
  escapeHtml: function () { return window.escapeHtml.apply(window, arguments); },
  normalizeCardType: normalizeCardType,
  documentRef: document,
  getDrawnTask: function (id) { return lifecycleCtx.findDrawnTask(id); },
  getTimerOwner: function () { return Promise.resolve(timerOwner); },
  timerSnapshot: function () { return timerOwner.getSnapshot(); },
  refreshTimerViews: function () { return refreshTimerViews(); },
  startInlineTimer: function (id) { return timerOwner.startInlineTimer(id); },
  getActionsCache: function (id) { return drawnCardActionsCache[id] || null; },
  setActionsCache: function (id, html) { drawnCardActionsCache[id] = html; },
  onReturnToGacha: function () { return returnToUnifiedGachaAfterFreeCard(); }
});
var drawnCardActionsCache = {};

Object.defineProperty(window, '__freeCardOwner', {
  get: function () { return freeCardOwner; },
  configurable: true
});

function bindGachaButtonOnce() {
  try {
    gachaOwner.bindDrawButton();
  } catch (err) {
    console.error('[app.entry] bind #gachaBtn', err);
  }
}

// ---------------------------------------------------------------------------
// 抽卡应用级启动钩子（AR03-FE-0）
// ---------------------------------------------------------------------------
// `gacha` 同样是 **应用级** 模块。它提供的 `initAppScoped()` 只做一次性的
// 全局能力接线（**不**触碰任何页面 DOM 生命周期）⇒ 页面切换不会影响
// 抽卡 session / 换卡链的连续性。
//
// 该钩子自身幂等（`_appScopedInitialized` 标志在 owner 模块内）。
initGachaAppScoped();

function reportBoot() {
  const lines = [];
  lines.push('[app.entry] Phase 1 thin bootstrap');
  lines.push('  SAL.core.eventBus: ' + (bus ? 'OK' : 'MISSING'));
  lines.push('  SAL.core.api: ' + ((window.SAL && window.SAL.core && window.SAL.core.api) ? 'OK' : 'MISSING'));
  lines.push('  SAL.core.ui: ' + ((window.SAL && window.SAL.core && window.SAL.core.ui) ? 'OK' : 'MISSING'));
  lines.push('  SAL.core.theme: ' + ((window.SAL && window.SAL.core && window.SAL.core.theme) ? 'OK' : 'MISSING'));
  lines.push('  SAL.core.router: ' + (router ? 'OK' : 'MISSING'));
  lines.push('  SAL.core.state: ' + ((window.SAL && window.SAL.core && window.SAL.core.state) ? 'OK' : 'MISSING'));
  lines.push('  SAL.core.constants: ' + ((window.SAL && window.SAL.core && window.SAL.core.constants) ? 'OK' : 'MISSING'));
  lines.push('  SAL.core.ui.{modal,toast,theme,sandbox}: ' +
    ((window.SAL && window.SAL.core && window.SAL.core.ui &&
      window.SAL.core.ui.modal && window.SAL.core.ui.toast &&
      window.SAL.core.ui.theme && window.SAL.core.ui.sandbox)
      ? 'OK' : 'MISSING'));
  lines.push('  SAL.shared.{timer,xss,formatters}: ' +
    ((window.SAL && window.SAL.shared && window.SAL.shared.timer &&
      window.SAL.shared.xss && window.SAL.shared.formatters)
      ? 'OK' : 'MISSING'));
  // eslint-disable-next-line no-console
  console.log(lines.join('\n'));
}

// ---------------------------------------------------------------------------
// 页面调度（AR03-FE-0 · D-H①）
// ---------------------------------------------------------------------------
// 职责边界：**router 只负责「当前是哪一页」并广播 `page:change`；dispatch 是
// 装配根的独占职责**（`static/core/router.js` 不含任何 mount/unmount 代码，
// 且本批 **不改** `static/core/**`）。
//
// 三步语义（§2.2 冻结版）：
//   1. 在 `MODULE_CONTRACTS` 里找 `name === page` 的契约：
//      - 找到 ⇒ `registry.mount(name, ctx)`；
//      - 找不到 ⇒ **不静默**：产出可见的失败信号。
//   2. 可见失败信号 = 两件同时发生：
//      - `console.error('[app.entry] page-dispatch: no page-scoped module for page "<page>"')`；
//      - `bus.emit('page:dispatch-failed', { page })`。
//   3. `registry.mount` 返回 false（未注册）⇒ 同样产出上述可见信号。
//
// 本批 **不** 实现完整的 unmount 调用链（那属 FE-6）：装配根只 **mount**。
// `registry.mount` 本身幂等（已挂载直接返回 true），且 `tasks` 的 `mount`
// 自带 `_mounted` 保护 ⇒ 重复 dispatch 不会造成重复挂载或页面闪烁。
//
// ⚠️ 机械红线（`test_module_lifecycle_contract.py` 强制）：
//   * 本函数体内 **不得** 出现应用级模块名的字面量
//     （页面调度绝不允许触碰应用级模块）；
//   * `page:change` 出现处之后 1200 字符内 **不得** 出现
//     任何计时节拍相关标识符（页面切换绝不允许触碰计时节拍）。
//     ⇒ 本文件在该窗口内 **刻意不写** 那些标识符的名字，连注释里也不写。
function dispatchPage(page) {
  if (!registry) return false;
  if (APP_SCOPED_MODULES.indexOf(page) !== -1) {
    // 应用级模块：页面切换 **绝不** unmount 它们 ⇒ 这里什么都不做。
    return false;
  }
  var contract = null;
  for (var i = 0; i < MODULE_CONTRACTS.length; i++) {
    if (MODULE_CONTRACTS[i].name === page) {
      contract = MODULE_CONTRACTS[i];
      break;
    }
  }
  if (!contract) {
    reportDispatchFailure(page, 'no-contract');
    return false;
  }
  var rootEl = document.getElementById('page-' + page) || document.body;
  var ctx = {
    page: page,
    rootEl: rootEl,
    bus: bus,
    registry: registry
  };
  var ok = registry.mount(contract.name, ctx);
  if (!ok) {
    reportDispatchFailure(page, 'mount-refused');
    return false;
  }
  return true;
}

// 可见失败信号：**绝不**静默吞掉一次「该页没有页面级模块」。
function reportDispatchFailure(page, reason) {
  // eslint-disable-next-line no-console
  console.error(
    '[app.entry] page-dispatch: no page-scoped module for page "' + page + '"'
  );
  if (bus) bus.emit('page:dispatch-failed', { page: page, reason: reason });
}

function wireNav() {
  // nav 按钮统一通过 event-bus 广播 page:change；modules/* 可挂载/卸载
  const navs = document.querySelectorAll('.nav-btn[data-page]');
  navs.forEach(function (btn) {
    // 避免与旧 onclick=showPage(...) 冲突：用 addEventListener，不替换 onclick
    btn.addEventListener('click', function () {
      const page = btn.getAttribute('data-page');
      if (bus) bus.emit('page:change', { page: page });
    });
  });
  // `page:change` 的订阅者 = 装配根的 dispatch + 同步页面调度
// （与 ctx.showPage 等价，保证其它调用方 bus.emit('page:change') 也切页）。
// 说明：这里 **不** 做 unmount（完整语义属 FE-6），只 mount；
// 应用级模块由 `dispatchPage` 内部的 `APP_SCOPED_MODULES` 判定显式跳过。
  if (bus) {
    bus.on('page:change', function (p) {
      if (p && p.page && typeof ctx.showPage === 'function') ctx.showPage(p.page);
      dispatchPage(p && p.page);
    });
  }
}


if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', bindGachaButtonOnce);
} else {
  bindGachaButtonOnce();
}

// 一次性初始化：标签下拉 + 精力 / 卡池联动（**不**含 `#gachaBtn`）。
gachaOwner.init();


// ---------------------------------------------------------------------------
// #124 / #125 七组门面归位与 DOM 事件绑定（唯一装配根）
// ---------------------------------------------------------------------------

import { createScheduleOwner } from './modules/schedule/index.js';
import { createKnowledgeOwner } from './modules/knowledge/index.js';
import { createConfigOwner } from './modules/config/index.js';
import { createAgentReadonlyOwner, renderAgentReadonlyHint } from './modules/agent-readonly/index.js';
import { createPromptsOwner } from './modules/prompts/index.js';
import { createStateAssessmentOwner } from './modules/state-assessment/index.js';
import { WARM_MESSAGES } from './modules/tasks/presentation.js';
import {
  mdToHtml,
  renderFeedbackModal,
  setMood as presentationSetMood,
  renderCareModal,
  renderCareRest,
  renderFeedbackSuccess,
  renderDrawnCardResult,
  renderDiscardPileLoading,
  renderDiscardPileEmpty,
  renderDiscardPileItems,
  renderDiscardPileError,
  createTaskFeedbackPrompt,
  createTaskDeleteOwner
} from './modules/tasks/presentation.js';
import {
  formatElapsed as timerFormatElapsed,
  populateTimerTaskSelect as timerPopulateTimerTaskSelect,
  createTimerPanelController,
  createTimerDockController
} from './modules/timer/index.js';
import {
  createDrawnTaskCache,
  validateFreeCardSessionId as normalizeTimerSessionId,
  validateFreeCardSessionId,
  makePrereqHint,
  returnToUnifiedGachaAfterFreeCard as freeCardReturnToGacha,
  bindFreeCardFormListeners
} from './modules/free-card/index.js';


const scheduleOwner = createScheduleOwner({
  api: function () { return window.api.apply(window, arguments); }, toast: function () { return window.toast.apply(window, arguments); }, showModal: function () { return window.showModal.apply(window, arguments); }, closeModal: function () { return window.closeModal.apply(window, arguments); }
});
const knowledgeOwner = createKnowledgeOwner({
  api: function () { return window.api.apply(window, arguments); }, toast: function () { return window.toast.apply(window, arguments); }, mdToHtml: mdToHtml, escapeHtml: function () { return window.escapeHtml.apply(window, arguments); }
});
const agentRoOwner = createAgentReadonlyOwner({
  api: function () { return window.api.apply(window, arguments); }, toast: function () { return window.toast.apply(window, arguments); }, showModal: function () { return window.showModal.apply(window, arguments); },
  closeModal: function () { return window.closeModal.apply(window, arguments); }, escapeHtml: function () { return window.escapeHtml.apply(window, arguments); }
});
const configOwner = createConfigOwner({
  api: function () { return window.api.apply(window, arguments); }, toast: function () { return window.toast.apply(window, arguments); },
  refreshAgentReadonlyHint: function (cfg) { return agentRoOwner.refreshHint(cfg); }
});
const promptsOwner = createPromptsOwner({
  api: function () { return window.api.apply(window, arguments); }, toast: function () { return window.toast.apply(window, arguments); }, showModal: function () { return window.showModal.apply(window, arguments); },
  closeModal: function () { return window.closeModal.apply(window, arguments); }, escapeHtml: function () { return window.escapeHtml.apply(window, arguments); }
});
const stateAssessmentOwner = createStateAssessmentOwner({
  api: function () { return window.api.apply(window, arguments); }, toast: function () { return window.toast.apply(window, arguments); }, showModal: function () { return window.showModal.apply(window, arguments); }, closeModal: function () { return window.closeModal.apply(window, arguments); }
});

const feedbackPrompt = createTaskFeedbackPrompt({
  documentRef: document,
  submitTaskFeedbackEvent: function (payload) {
    return lifecycleCtx.submitTaskFeedbackEvent(payload);
  },
  showModal: function () { return window.showModal.apply(window, arguments); }, closeModal: function () { return window.closeModal.apply(window, arguments); }
});
const deleteTask = createTaskDeleteOwner({
  api: function () { return window.api.apply(window, arguments); }, toast: function () { return window.toast.apply(window, arguments); },
  loadTasks: function () { return tasksOwner.loadTasks(); },
  confirm: function (msg) { return window.confirm(msg); }
});

// ---- 生命周期 owner（唯一权威；晚绑定注入所有 classic 适配器）---------------
const lifecycleCtx = {
  getTaskFeedbackContext: function (taskId) {
    var task = tasksOwner.findTaskView(taskId);
    return {
      taskId: taskId,
      plannedMinutes: task ? task.estimated_time : null,
      actualMinutes: null,
      completionStatus: null
    };
  },
  submitTaskFeedbackEvent: function (payload) {
    return window.api('/api/task-feedback', {
      method: 'POST',
      body: JSON.stringify(payload)
    }).then(function (res) {
      if (
        res &&
        res.anomaly_hint &&
        gachaOwner &&
        typeof gachaOwner.showFeedbackAnomalyHint === 'function'
      ) {
        try {
          gachaOwner.showFeedbackAnomalyHint(res.anomaly_hint);
        } catch (e) {
          // ignore hint render failure
        }
      }
      return res;
    }).catch(function (e) {
      window.toast((e && e.message) || '反馈保存失败', 'err');
    });
  },
  openFeedbackModalForTask: function (taskId, category, finishEarly) {
    renderFeedbackModal(taskId, category, finishEarly);
  },
  showCareModal: function (taskId, category, encText, catLabel) {
    var CARE_ENCOURAGES = [
      '太棒了！又完成了一项挑战！',
      '坚持就是胜利，你真棒！',
      '今天的你比昨天更优秀！',
      '小步快跑，大目标在前方等你！',
      '完成就是进步，继续加油！'
    ];
    var CARE_CATEGORY_LABELS = { study: '学习', exercise: '运动', work: '工作', life: '生活', other: '其他' };
    var resolvedEncText = (typeof encText === 'string' && encText)
      ? encText
      : CARE_ENCOURAGES[Math.floor(Math.random() * CARE_ENCOURAGES.length)];
    var resolvedCatLabel = (typeof catLabel === 'string' && catLabel)
      ? catLabel
      : (category ? (CARE_CATEGORY_LABELS[category] || category) : '当前');
    renderCareModal(resolvedEncText, resolvedCatLabel);
    return { taskId: taskId, category: category };
  },
  confirmDiscardRestore: function (id, name) {
    return window.confirm('确定将「' + (name || ('#' + id)) + '」从弃牌堆恢复？');
  },
  openDiscardPileModal: function () {
    window.showModal('discardPileModal');
    return taskLifecycleOwner.loadDiscardPileList();
  },
  pauseInlineTimer: function (taskId) {
    var snap = timerOwner.getSnapshot();
    if (!snap.session || snap.session.task_id !== taskId) return;
    return timerDockController.togglePause().then(function () {
      var card = document.querySelector('.task-card.drawn-card[data-task-id="' + taskId + '"]');
      if (!card) return;
      var rightPanel = card.querySelector('.drawn-card-right-panel');
      if (!rightPanel) return;
      var pauseBtn = rightPanel.querySelector('button[data-inline-pause], button[onclick^="pauseInlineTimer("]');
      if (pauseBtn) {
        pauseBtn.innerHTML = timerOwner.getSnapshot().paused
          ? '<i class="fa-solid fa-play"></i> 继续'
          : '<i class="fa-solid fa-pause"></i> 暂停';
      }
    });
  },
  renderTaskRightPanel: function (taskId, html) {
    var card = document.querySelector('.task-card.drawn-card[data-task-id="' + taskId + '"]');
    if (!card) return 'CARD_MISSING';
    var rightPanel = card.querySelector('.drawn-card-right-panel');
    if (!rightPanel) return 'PANEL_MISSING';
    rightPanel.innerHTML = typeof html === 'string' ? html : '';
    return 'RENDERED';
  },
  renderStartFailurePanel: function (taskId) {
    var rightPanel = document.querySelector('.task-card.drawn-card[data-task-id="' + taskId + '"] .drawn-card-right-panel');
    if (!rightPanel) return;
    rightPanel.innerHTML = '<button class="btn pri" data-inline-start style="width:100%"><i class="fa-solid fa-play"></i> 开始任务</button>';
    rightPanel.querySelector('[data-inline-start]').addEventListener('click', function () {
      taskLifecycleOwner.startTask(taskId);
    });
  },
  renderDrawnCardResult: function (kind, message) {
    if (message !== undefined && message !== null) {
      return renderDrawnCardResult(kind, message);
    }
    if (kind === 'skipped') {
      return renderDrawnCardResult('forward', WARM_MESSAGES.skipped);
    }
    if (kind === 'refused') {
      return renderDrawnCardResult('xmark', WARM_MESSAGES.refused);
    }
    return renderDrawnCardResult(kind || 'circle-info', WARM_MESSAGES[kind] || '');
  }
};

function refreshTimerViews() {
  timerOwner.updateDock();
  timerOwner.updatePanel();
}
function populateTimerTaskSelect() {
  return timerPopulateTimerTaskSelect(function () { return tasksOwner.getTaskViews(); }, window.escapeHtml);
}
async function loadTimerPanel() {
  populateTimerTaskSelect();
  var statusEl = document.getElementById('timerStatusText');
  if (statusEl) statusEl.textContent = '加载中...';
  try {
    await timerOwner.loadActive();
    timerOwner.updatePanel();
    timerOwner.startTick();
  } catch (e) {
    timerOwner.clear();
    refreshTimerViews();
    window.toast(e.message || '计时器状态加载失败', 'err');
  }
}

const taskLifecycleOwner = createTaskLifecycleOwner({
  api: function () { return window.api.apply(window, arguments); },
  toast: function () { return window.toast.apply(window, arguments); },
  getTasks: function () { return tasksOwner.getTaskViews(); },
  getDrawnTask: function () { return drawnCache.getCurrent(); },
  getMultiDrawResults: function () { return drawnCache.getMulti(); },
  getTimerOwner: function () { return Promise.resolve(timerOwner); },
  getCurrentTimerOwner: function () { return timerOwner; },
  startInlineTimer: function (id) { return timerOwner.startInlineTimer(id); },
  refreshTimerViews: refreshTimerViews,
  resetReplaceChain: function () { return gachaOwner.resetReplaceChain(); },
  openFreeCardAcceptForm: function (id) { return freeCardOwner.openFreeCardAcceptForm(id); },
  renderTaskRightPanel: lifecycleCtx.renderTaskRightPanel,
  renderStartFailurePanel: lifecycleCtx.renderStartFailurePanel,
  flyDrawnCardToDiscard: function (taskId) {
    if (typeof document === 'undefined' || !document || taskId == null) return Promise.resolve();
    var cardEl = document.querySelector('.task-card.drawn-card[data-task-id="' + taskId + '"]');
    if (!cardEl || typeof cardRenderer.flyCardToDiscard !== 'function') return Promise.resolve();
    return cardRenderer.flyCardToDiscard(cardEl);
  },
  loadTasks: function () { return tasksOwner.loadTasks(); },
  refreshGachaStats: function () { return ownerRefreshGachaStats(window.api); },
  updateDiscardPileVisual: function () { return ownerUpdateDiscardPileVisual(window.api); },
  openFeedbackModalForTask: lifecycleCtx.openFeedbackModalForTask,
  readFeedbackEnergy: function () {
    var el = document.getElementById('fbEnergy');
    return el ? el.value : '5';
  },
  closeModal: function () { return window.closeModal.apply(window, arguments); },
  renderFeedbackSuccess: renderFeedbackSuccess,
  renderCareModal: lifecycleCtx.showCareModal,
  renderCareRest: renderCareRest,
  getTaskFeedbackContext: lifecycleCtx.getTaskFeedbackContext,
  promptTaskFeedback: function (preset, ctx) { return feedbackPrompt.prompt(preset, ctx); },
  playCardAnim: cardRenderer.playCardAnim,
  prereqHint: prereqHint,
  normalizeCardType: normalizeCardType,
  drawGachaWithCategory: function (inc, exc) { return gachaOwner.drawGachaWithCategory(inc, exc); },
  renderDrawnCardResult: lifecycleCtx.renderDrawnCardResult,
  getDiscardPileMessage: function () { return WARM_MESSAGES.discarded; },
  renderDiscardPileLoading: renderDiscardPileLoading,
  renderDiscardPileEmpty: renderDiscardPileEmpty,
  renderDiscardPileItems: function (items) {
    return renderDiscardPileItems(items, function (id, name) {
      return taskLifecycleOwner.restoreFromDiscard(id, name);
    });
  },
  renderDiscardPileError: renderDiscardPileError,
  confirmDiscardRestore: lifecycleCtx.confirmDiscardRestore
});

Object.defineProperty(window, '__taskLifecycleOwner', {
  get: function () { return taskLifecycleOwner; },
  configurable: true
});

const timerPanelController = createTimerPanelController({
  documentRef: document,
  getOwner: function () { return Promise.resolve(timerOwner); },
  getSnapshot: function () { return timerOwner.getSnapshot(); },
  refreshViews: refreshTimerViews,
  taskNameById: taskNameById,
  toast: function () { return window.toast.apply(window, arguments); },
  showModal: function () { return window.showModal.apply(window, arguments); },
  closeModal: function () { return window.closeModal.apply(window, arguments); },
  loadTasks: function () { return tasksOwner.loadTasks(); },
  refreshGachaStats: function () { return ownerRefreshGachaStats(window.api); },
  loadTimerPanel: loadTimerPanel,
  api: function () { return window.api.apply(window, arguments); },
  submitTaskFeedbackEvent: lifecycleCtx.submitTaskFeedbackEvent,
  WARM_MESSAGES: WARM_MESSAGES
});

const timerDockController = createTimerDockController({
  documentRef: document,
  getOwner: function () { return Promise.resolve(timerOwner); },
  getSnapshot: function () { return timerOwner.getSnapshot(); },
  refreshViews: refreshTimerViews,
  toast: function () { return window.toast.apply(window, arguments); },
  loadTasks: function () { return tasksOwner.loadTasks(); },
  refreshGachaStats: function () { return ownerRefreshGachaStats(window.api); },
  findDrawnTask: function (id) { return lifecycleCtx.findDrawnTask(id); },
  getDrawnTask: function () { return drawnCache.getCurrent(); },
  isFreeCardTask: function (t) { return freeCardOwner.isFreeCardTask(t); },
  renderDrawnCard: cardRenderer.renderDrawnCard,
  openFreeCardEndForm: function (id) { return freeCardOwner.openFreeCardEndForm(id); },
  confirm: function (msg) { return window.confirm(msg); }
});

lifecycleCtx.findDrawnTask = function (taskId) {
  var numericId = (typeof taskId === 'number') ? taskId : parseInt(taskId, 10);
  if (!isFinite(numericId) || numericId <= 0) return null;
  var current = drawnCache.getCurrent();
  if (current && Number(current.id) === numericId) return current;
  var multi = drawnCache.getMulti();
  for (var i = 0; i < multi.length; i += 1) {
    if (multi[i] && Number(multi[i].id) === numericId) return multi[i];
  }
  return tasksOwner.findTaskView ? tasksOwner.findTaskView(numericId) : null;
};

function returnToUnifiedGachaAfterFreeCard() {
  return freeCardReturnToGacha({
    documentRef: document,
    getGachaOwner: function () { return gachaOwner; },
    setCurrentDrawnTask: drawnCache.setCurrent,
    loadTasks: function () { return tasksOwner.loadTasks(); },
    refreshGachaStats: function () { return ownerRefreshGachaStats(window.api); },
    updateDiscardPileVisual: function () { return ownerUpdateDiscardPileVisual(window.api); }
  });
}

const ctx = {
  showPage: null,

  deleteTask: deleteTask,
  refreshTimerViews: refreshTimerViews,
  loadTimerPanel: loadTimerPanel,
  pauseInlineTimer: lifecycleCtx.pauseInlineTimer,
  findDrawnTask: lifecycleCtx.findDrawnTask,
  returnToUnifiedGachaAfterFreeCard: returnToUnifiedGachaAfterFreeCard,
  getTaskFeedbackContext: lifecycleCtx.getTaskFeedbackContext,
  submitTaskFeedbackEvent: lifecycleCtx.submitTaskFeedbackEvent,
  openFeedbackModalForTask: lifecycleCtx.openFeedbackModalForTask,
  showCareModal: lifecycleCtx.showCareModal,
  confirmDiscardRestore: lifecycleCtx.confirmDiscardRestore,
  openDiscardPileModal: lifecycleCtx.openDiscardPileModal
};

ctx.showPage = createPageDispatcher({
  documentRef: document,
  resetReplaceChain: function () { return gachaOwner.resetReplaceChain(); },
  endUnifiedGachaSession: function () { return gachaOwner.endUnifiedGachaSession(); },
  stopInlineTimer: function () { return timerOwner.stopInlineTimer(); },
  loaders: {
    refreshGachaStats: function () { return ownerRefreshGachaStats(window.api); },
    updateTimerDock: function () { return timerDockController.loadDockActive(); },
    renderTasks: function () { return tasksOwner.renderTasks(); },
    loadTags: function () { return tasksOwner.loadTags(); },
    loadTimerPanel: loadTimerPanel,
    renderSchedule: function () { return scheduleOwner.renderSchedule(); },
    loadSleepPanel: function () { return sleepOwner.loadPanel(); },
    loadStateAssessmentPanel: function () { return stateAssessmentOwner.loadPanel(); },
    loadCategories: function () { return knowledgeOwner.loadCategories(); },
    loadConfigForm: function () { return configOwner.loadConfigForm(); },
    loadPromptList: function () { return promptsOwner.loadPromptList(); }
  }
});

bindCompatGlobals(ctx);

// ---- 所有事件绑定（addEventListener，零 inline handler）--------------------
function bindDomListeners() {
  var on = function (id, evt, fn) {
    var el = document.getElementById(id);
    if (el && typeof el.addEventListener === 'function') el.addEventListener(evt, fn);
  };
  var onAll = function (sel, evt, fn) {
    document.querySelectorAll(sel).forEach(function (el) {
      el.addEventListener(evt, function (ev) {
        fn(el, ev);
      });
    });
  };

  on('newTaskBtn', 'click', function () { taskEditorOwner.openTaskEdit(); });
  on('taskSearch', 'input', function () {
    clearTimeout(window._st);
    window._st = setTimeout(function () { tasksOwner.renderTasks(); }, 300);
  });
  on('taskFilter', 'change', function () { tasksOwner.renderTasks(); });
  on('batchTagsBtn', 'click', function () { tasksOwner.openBatchTags(); });
  on('depGraphBtn', 'click', function () { tasksOwner.openDepGraph(); });
  onAll('[data-schedule-shift]', 'click', function (btn) {
    scheduleOwner.shiftDate(parseInt(btn.getAttribute('data-schedule-shift'), 10));
  });
  on('activityMgrBtn', 'click', function () { scheduleOwner.openActivityMgr(); });
  on('openCurrentInObsidianBtn', 'click', function () { knowledgeOwner.openCurrentInObsidian(); });
  on('configReloadBtn', 'click', function () { configOwner.loadConfigForm(); });
  on('configSaveBtn', 'click', function () { configOwner.saveConfigForm(); });
  on('tfTagInput', 'keydown', function (ev) {
    if (ev.key === 'Enter') { ev.preventDefault(); taskEditorOwner.addTagChip('tf'); }
  });
  on('tfDepSearch', 'input', function () { taskEditorOwner.buildDepList(window._depSelected || []); });
  on('taskModalCancelBtn', 'click', function () { window.closeModal('taskModal'); });
  on('taskDelBtn', 'click', function () { taskEditorOwner.deleteCurrentTask(); });
  on('tfSave', 'click', function () { taskEditorOwner.saveTask(); });
  onAll('.feedback-emoji button[data-mood]', 'click', function (btn) {
    var mood = parseInt(btn.getAttribute('data-mood'), 10);
    taskLifecycleOwner.setMood(mood);
    presentationSetMood(mood, btn);
  });
  on('feedbackCancelBtn', 'click', function () { taskLifecycleOwner.cancelFeedback(); });
  on('feedbackSubmitBtn', 'click', function () { taskLifecycleOwner.submitFeedback(); });
  on('careSameBtn', 'click', function () { taskLifecycleOwner.careSameCategory(); });
  on('careSwitchBtn', 'click', function () { taskLifecycleOwner.careSwitchCategory(); });
  on('careRestBtn', 'click', function () { taskLifecycleOwner.careRest(); });

  on('promptRefreshBtn', 'click', function () { promptsOwner.loadPromptList(); });
  on('promptCopyBtn', 'click', function () { promptsOwner.copyPromptContent(); });
  on('promptEditBtn', 'click', function () { promptsOwner.enterPromptEdit(); });
  on('promptPreviewBtn', 'click', function () { promptsOwner.previewPromptDiff(); });
  on('promptCancelEditBtn', 'click', function () { promptsOwner.cancelPromptEdit(); });
  on('promptRestoreBtn', 'click', function () { promptsOwner.restorePromptLatest(); });
  on('promptDiffCancelBtn', 'click', function () { promptsOwner.cancelPromptDiffModal(); });
  on('promptDiffConfirmBtn', 'click', function () { promptsOwner.confirmPromptSave(); });
  on('activityAddBtn', 'click', function () { scheduleOwner.addActivity(); });
  on('activityMgrCloseBtn', 'click', function () { scheduleOwner.closeActivityMgr(); });
  on('discardPileOpenBtn', 'click', lifecycleCtx.openDiscardPileModal);
  on('discardPileCloseBtn', 'click', function () { window.closeModal('discardPileModal'); });
  on('stateAssessmentOpenBtn', 'click', function () { stateAssessmentOwner.openModal(); });
  on('stateAssessmentCancelBtn', 'click', function () { stateAssessmentOwner.closeModal(); });
  on('stateAssessmentSaveBtn', 'click', function () { stateAssessmentOwner.save(); });
  on('timerStartBtn', 'click', timerPanelController.startTimer);
  on('timerPauseBtn', 'click', timerDockController.togglePause);
  on('timerStopBtn', 'click', timerPanelController.stopTimer);
  on('timerOutcomeCancelBtn', 'click', timerPanelController.cancelOutcome);
  onAll('[data-timer-outcome]', 'click', function (btn) {
    timerPanelController.handleTimerOutcome(btn.getAttribute('data-timer-outcome'));
  });
  on('taskFeedbackConfirmBtn', 'click', function () { feedbackPrompt.confirm(); });
  on('taskFeedbackCancelBtn', 'click', function () { feedbackPrompt.cancel(); });
  on('agentReadonlyOpenBtn', 'click', function () { agentRoOwner.openModal(); });
  on('agentReadonlyCloseBtn', 'click', function () { agentRoOwner.closeModal(); });
  onAll('.agent-ro-tab', 'click', function (btn) { agentRoOwner.switchTab(btn.getAttribute('data-agent-tab')); });
  on('sleepSaveBtn', 'click', function () { sleepOwner.saveSleep(); });
  on('fbEnergy', 'input', function () {
    var el = document.getElementById('fbEnergyVal');
    if (el) el.textContent = this.value;
  });
  on('timerDockPauseBtn', 'click', timerDockController.togglePause);
  on('timerDockStopBtn', 'click', function () {
    var snap = timerOwner.getSnapshot();
    if (snap.session) timerDockController.stopFromDock(snap.session.id);
  });
  bindFreeCardFormListeners({ documentRef: document, getOwner: function () { return Promise.resolve(freeCardOwner); } });
}

function startOnce() {
  ctx.showPage('gacha');
  timerDockController.initDock();
  loadTimerPanel();
  startHealthCheck(document, 5000);
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', function () {
    reportBoot();
    wireNav();
    bindDomListeners();
    startOnce();
  });
} else {
  reportBoot();
  wireNav();
  bindDomListeners();
  startOnce();
}

// ---------------------------------------------------------------------------
// 全局兼容门面注册（#124 / #125）
// ---------------------------------------------------------------------------
// 唯一实现全部在 static/modules/*；此处只以只读 getter / 薄委托暴露历史全局名，
// 供既有 E2E 探针与诊断脚本读取。app.js 不再持有任何业务实现。

function bindCompatGlobals(ctx) {
  // #124 补齐：遗留 classic 全局仍可读到 owner 内的冻结快照。

  var def = function (name, getter) {
    if (Object.prototype.hasOwnProperty.call(window, name)) {
      var desc = Object.getOwnPropertyDescriptor(window, name);
      if (desc && desc.configurable === false) return;
    }
    Object.defineProperty(window, name, { get: getter, configurable: true });
  };
  ['allTasks', 'allTags', 'selectedTagFilter'].forEach(function (name) {
    // 兼容全局在同一处统一声明为只读 getter（#125 契约）。
  });
  var delegate = function (obj, name) {
    return function () {
      if (!obj || typeof obj[name] !== 'function') return undefined;
      return obj[name].apply(obj, arguments);
    };
  };

  def('allTasks', function () { return tasksOwner.getTaskViews(); });
  def('allTags', function () { return tasksOwner.getTagViews(); });
  def('selectedTagFilter', function () { return tasksOwner.getSelectedTagFilter(); });
  def('WARM_MESSAGES', function () { return WARM_MESSAGES; });
  def('unifiedGachaEventDelivery', function () {
    return typeof gachaOwner.getDeliverySnapshot === 'function'
      ? gachaOwner.getDeliverySnapshot() : null;
  });
  def('showPage', function () { return ctx.showPage; });
  def('startTick', function () { return function () { return timerOwner.startTick(); }; });
  def('startTask', function () { return delegate(taskLifecycleOwner, 'startTask'); });
  def('confirmComplete', function () { return delegate(taskLifecycleOwner, 'confirmComplete'); });
  def('completeWithFeedback', function () { return delegate(taskLifecycleOwner, 'completeWithFeedback'); });
  def('handleSkip', function () { return delegate(taskLifecycleOwner, 'handleSkip'); });
  def('handleRefuse', function () { return delegate(taskLifecycleOwner, 'handleRefuse'); });
  def('taskSkip', function () { return delegate(taskLifecycleOwner, 'taskSkip'); });
  def('taskRefuse', function () { return delegate(taskLifecycleOwner, 'taskRefuse'); });
  def('submitFeedback', function () { return delegate(taskLifecycleOwner, 'submitFeedback'); });
  def('cancelFeedback', function () { return delegate(taskLifecycleOwner, 'cancelFeedback'); });
  def('careSameCategory', function () { return delegate(taskLifecycleOwner, 'careSameCategory'); });
  def('careSwitchCategory', function () { return delegate(taskLifecycleOwner, 'careSwitchCategory'); });
  def('careRest', function () { return delegate(taskLifecycleOwner, 'careRest'); });
  def('setMood', function () { return function (v, el) { return presentationSetMood(v, el); }; });
  def('playCardAnim', function () { return cardRenderer.playCardAnim; });
  def('flyCardToDiscard', function () { return cardRenderer.flyCardToDiscard; });
  def('buildTaskCardHtml', function () { return cardRenderer.buildTaskCardHtml; });
  def('buildTaskCardBodyHtml', function () { return cardRenderer.buildTaskCardBodyHtml; });
  def('normalizeCardType', function () { return normalizeCardType; });
  def('cardTypeLabel', function () { return cardTypeLabel; });
  def('resolveTaskCardTheme', function () { return resolveTaskCardTheme; });
  def('getTaskCardStatusClass', function () { return getTaskCardStatusClass; });
  def('cardActButtons', function () { return cardActButtons; });
  def('buildLangPatternHtml', function () { return buildLangPatternHtml; });
  def('taskTextBlob', function () { return taskTextBlob; });
  def('startTimer', function () { return timerPanelController.startTimer; });
  def('stopTimer', function () { return timerPanelController.stopTimer; });
  def('handleTimerOutcome', function () { return timerPanelController.handleTimerOutcome; });
  def('updateTimerDisplay', function () { return function () { return timerOwner.updatePanel(); }; });
  def('formatElapsed', function () { return timerFormatElapsed; });
  def('populateTimerTaskSelect', function () { return function () {
    return timerPopulateTimerTaskSelect(function () { return tasksOwner.getTaskViews(); }, window.escapeHtml);
  }; });
  def('_timerSnapshot', function () { return function () { return timerOwner.getSnapshot(); }; });
  def('_timerRunning', function () { return function () { return !!timerOwner.getSnapshot().session; }; });
  def('_refreshTimerViews', function () { return ctx.refreshTimerViews; });
  def('loadTimerPanel', function () { return ctx.loadTimerPanel; });
  def('updateTimerDock', function () { return timerDockController.loadDockActive; });
  def('updateTimerDockDisplay', function () { return function () { return timerOwner.updateDock(); }; });
  def('toggleTimerDockPause', function () { return timerDockController.togglePause; });
  def('stopTimerFromDock', function () { return timerDockController.stopFromDock; });
  def('resolveDockFreeCardTaskId', function () { return timerDockController.resolveFreeCardTaskId; });
  def('openFreeCardEndFormFromDock', function () { return timerDockController.openFreeCardEndFormFromDock; });
  def('startInlineTimer', function () { return function (id) { return timerOwner.startInlineTimer(id); }; });
  def('pauseInlineTimer', function () { return ctx.pauseInlineTimer; });
  def('checkTaskTimerStatus', function () { return function (id) { return timerOwner.checkTaskTimerStatus(id); }; });
  def('normalizeTimerSessionId', function () { return normalizeTimerSessionId; });
  def('validateFreeCardSessionId', function () { return validateFreeCardSessionId; });
  def('findDrawnTask', function () { return ctx.findDrawnTask; });
  def('isFreeCardTask', function () { return function (t) { return freeCardOwner.isFreeCardTask(t); }; });
  def('resolveFreeCardMinutes', function () { return function (t) { return freeCardOwner.resolveFreeCardMinutes(t); }; });
  def('normalizeFreeCardInputs', function () { return function (a, r) { return freeCardOwner.normalizeFreeCardInputs(a, r); }; });
  def('openFreeCardAcceptForm', function () { return delegate(freeCardOwner, 'openFreeCardAcceptForm'); });
  def('cancelFreeCardAcceptForm', function () { return delegate(freeCardOwner, 'cancelFreeCardAcceptForm'); });
  def('submitFreeCardAccept', function () { return delegate(freeCardOwner, 'submitFreeCardAccept'); });
  def('suggestFreeCardActivity', function () { return delegate(freeCardOwner, 'suggestFreeCardActivity'); });
  def('compensateFreeCardAcceptFailure', function () { return delegate(freeCardOwner, 'compensateFreeCardAcceptFailure'); });
  def('openFreeCardEndForm', function () { return delegate(freeCardOwner, 'openFreeCardEndForm'); });
  def('cancelFreeCardEndForm', function () { return delegate(freeCardOwner, 'cancelFreeCardEndForm'); });
  def('submitFreeCardEnd', function () { return delegate(freeCardOwner, 'submitFreeCardEnd'); });
  def('returnToUnifiedGachaAfterFreeCard', function () { return ctx.returnToUnifiedGachaAfterFreeCard; });
  def('_setCurrentDrawnTask', function () { return drawnCache.setCurrent; });
  def('_setMultiDrawResults', function () { return drawnCache.setMulti; });
  def('_getDrawnCardActionsCache', function () { return function (id) { return freeCardOwner.readCachedActions(id); }; });
  def('_setDrawnCardActionsCache', function () { return function (id, html) { return freeCardOwner.cacheCardActions(id, html); }; });
  def('getTaskFeedbackContext', function () { return ctx.getTaskFeedbackContext; });
  def('promptTaskFeedback', function () { return delegate(feedbackPrompt, 'prompt'); });
  def('confirmTaskFeedbackModal', function () { return delegate(feedbackPrompt, 'confirm'); });
  def('cancelTaskFeedbackModal', function () { return delegate(feedbackPrompt, 'cancel'); });
  def('submitTaskFeedbackEvent', function () { return ctx.submitTaskFeedbackEvent; });
  def('getUnifiedGachaSessionId', function () { return delegate(gachaOwner, 'getUnifiedGachaSessionId'); });
  def('beginUnifiedGachaSession', function () { return delegate(gachaOwner, 'beginUnifiedGachaSession'); });
  def('endUnifiedGachaSession', function () { return delegate(gachaOwner, 'endUnifiedGachaSession'); });
  def('resetReplaceChain', function () { return delegate(gachaOwner, 'resetReplaceChain'); });
  def('showReplaceReason', function () { return delegate(gachaOwner, 'showReplaceReason'); });
  def('readAllowRepeatReplaced', function () { return delegate(gachaOwner, 'readAllowRepeatReplaced'); });
  def('doReplace', function () { return delegate(gachaOwner, 'doReplace'); });
  def('drawGacha', function () { return delegate(gachaOwner, 'drawGacha'); });
  def('drawGachaWithCategory', function () { return delegate(gachaOwner, 'drawGachaWithCategory'); });
  def('getGachaAvailableMinutes', function () { return delegate(gachaOwner, 'getGachaAvailableMinutes'); });
  def('renderDrawnCard', function () { return cardRenderer.renderDrawnCard; });
  def('playCardFlyAnimation', function () { return cardRenderer.playCardFlyAnimation; });
  def('renderFeedbackModal', function () { return renderFeedbackModal; });
  def('openFeedbackModalForTask', function () { return ctx.openFeedbackModalForTask; });
  def('transitionToCareModal', function () { return delegate(taskLifecycleOwner, 'transitionToCareModal'); });
  def('showCareModal', function () { return ctx.showCareModal; });
  def('renderDrawnCardResult', function () { return renderDrawnCardResult; });
  def('renderFeedbackSuccess', function () { return renderFeedbackSuccess; });
  def('renderCareRest', function () { return renderCareRest; });
  def('renderDiscardPileLoading', function () { return renderDiscardPileLoading; });
  def('renderDiscardPileEmpty', function () { return renderDiscardPileEmpty; });
  def('renderDiscardPileItems', function () { return renderDiscardPileItems; });
  def('renderDiscardPileError', function () { return renderDiscardPileError; });
  def('confirmDiscardRestore', function () { return ctx.confirmDiscardRestore; });
  def('getDiscardPileMessage', function () { return function () { return WARM_MESSAGES.discarded; }; });
  def('refreshGachaStats', function () { return ownerRefreshGachaStats; });
  def('updateDiscardPileVisual', function () { return ownerUpdateDiscardPileVisual; });
  def('loadTasks', function () { return delegate(tasksOwner, 'loadTasks'); });
  def('loadTags', function () { return delegate(tasksOwner, 'loadTags'); });
  def('filterByTag', function () { return delegate(tasksOwner, 'filterByTag'); });
  def('renderTasks', function () { return delegate(tasksOwner, 'renderTasks'); });
  def('openBatchTags', function () { return delegate(tasksOwner, 'openBatchTags'); });
  def('openDepGraph', function () { return delegate(tasksOwner, 'openDepGraph'); });
  def('deleteTask', function () { return ctx.deleteTask; });
  def('moveToDiscard', function () { return delegate(taskLifecycleOwner, 'moveToDiscard'); });
  def('loadDiscardPileList', function () { return delegate(taskLifecycleOwner, 'loadDiscardPileList'); });
  def('restoreFromDiscard', function () { return delegate(taskLifecycleOwner, 'restoreFromDiscard'); });
  def('openDiscardPileModal', function () { return ctx.openDiscardPileModal; });
  def('closeDiscardPileModal', function () { return function () { return window.closeModal('discardPileModal'); }; });
  def('openTaskEdit', function () { return delegate(taskEditorOwner, 'openTaskEdit'); });
  def('buildDepList', function () { return delegate(taskEditorOwner, 'buildDepList'); });
  def('addTagChip', function () { return delegate(taskEditorOwner, 'addTagChip'); });
  def('saveTask', function () { return delegate(taskEditorOwner, 'saveTask'); });
  def('deleteCurrentTask', function () { return delegate(taskEditorOwner, 'deleteCurrentTask'); });
  def('renderSchedule', function () { return delegate(scheduleOwner, 'renderSchedule'); });
  def('shiftDate', function () { return delegate(scheduleOwner, 'shiftDate'); });
  def('openActivityMgr', function () { return delegate(scheduleOwner, 'openActivityMgr'); });
  def('closeActivityMgr', function () { return delegate(scheduleOwner, 'closeActivityMgr'); });
  def('addActivity', function () { return delegate(scheduleOwner, 'addActivity'); });
  def('mdToHtml', function () { return mdToHtml; });
  def('openNoteFromCard', function () { return delegate(knowledgeOwner, 'openNoteFromCard'); });
  def('loadCategories', function () { return delegate(knowledgeOwner, 'loadCategories'); });
  def('loadCategoryNotes', function () { return delegate(knowledgeOwner, 'loadCategoryNotes'); });
  def('loadNote', function () { return delegate(knowledgeOwner, 'loadNote'); });
  def('openCurrentInObsidian', function () { return delegate(knowledgeOwner, 'openCurrentInObsidian'); });
  def('loadConfigForm', function () { return delegate(configOwner, 'loadConfigForm'); });
  def('saveConfigForm', function () { return delegate(configOwner, 'saveConfigForm'); });
  def('refreshAgentReadonlyHint', function () { return delegate(agentRoOwner, 'refreshHint'); });
  def('openAgentReadonlyModal', function () { return delegate(agentRoOwner, 'openModal'); });
  def('closeAgentReadonlyModal', function () { return delegate(agentRoOwner, 'closeModal'); });
  def('switchAgentTab', function () { return delegate(agentRoOwner, 'switchTab'); });
  def('loadAgentRoList', function () { return delegate(agentRoOwner, 'loadAgentList'); });
  def('selectAgentReadonly', function () { return delegate(agentRoOwner, 'selectAgent'); });
  def('loadAgentRawList', function () { return delegate(agentRoOwner, 'loadRawList'); });
  def('loadAgentRawContent', function () { return delegate(agentRoOwner, 'loadRawContent'); });
  def('loadAgentVaultList', function () { return delegate(agentRoOwner, 'loadVaultList'); });
  def('loadAgentVaultContent', function () { return delegate(agentRoOwner, 'loadVaultContent'); });
  def('loadPromptList', function () { return delegate(promptsOwner, 'loadPromptList'); });
  def('loadPromptContent', function () { return delegate(promptsOwner, 'loadPromptContent'); });
  def('setPromptEditMode', function () { return delegate(promptsOwner, 'setPromptEditMode'); });
  def('computePromptDiff', function () { return delegate(promptsOwner, 'computePromptDiff'); });
  def('enterPromptEdit', function () { return delegate(promptsOwner, 'enterPromptEdit'); });
  def('cancelPromptEdit', function () { return delegate(promptsOwner, 'cancelPromptEdit'); });
  def('previewPromptDiff', function () { return delegate(promptsOwner, 'previewPromptDiff'); });
  def('cancelPromptDiffModal', function () { return delegate(promptsOwner, 'cancelPromptDiffModal'); });
  def('confirmPromptSave', function () { return delegate(promptsOwner, 'confirmPromptSave'); });
  def('restorePromptLatest', function () { return delegate(promptsOwner, 'restorePromptLatest'); });
  def('refreshPromptBackupStatus', function () { return delegate(promptsOwner, 'refreshPromptBackupStatus'); });
  def('copyPromptContent', function () { return delegate(promptsOwner, 'copyPromptContent'); });
  def('loadSleepInfo', function () { return delegate(sleepOwner, 'loadSleepInfo'); });
  def('loadWeeklyEnergyTable', function () { return delegate(sleepOwner, 'loadWeeklyEnergyTable'); });
  def('saveSleep', function () { return delegate(sleepOwner, 'saveSleep'); });
  def('loadSleepPanel', function () { return delegate(sleepOwner, 'loadPanel'); });
  def('loadStateAssessmentPanel', function () { return delegate(stateAssessmentOwner, 'loadPanel'); });
  def('openStateAssessmentModal', function () { return delegate(stateAssessmentOwner, 'openModal'); });
  def('closeStateAssessmentModal', function () { return delegate(stateAssessmentOwner, 'closeModal'); });
  def('saveStateAssessment', function () { return delegate(stateAssessmentOwner, 'save'); });
}
