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
import { createCardRenderer } from './modules/gacha/card-renderer.js';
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
//     **永不** unmount）。`timer`（切页不得停表）与 `gacha`（换卡链跨页
//     连续）属此类 ⇒ 页面切换绝不让它们停摆。
const MODULE_CONTRACTS = [
  { name: 'tasks' }
];

const APP_SCOPED_MODULES = ['timer', 'gacha'];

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
    api: window.api,
    toast: window.toast,
    escapeHtml: window.escapeHtml,
    documentRef: document,
    prereqHint: window.prereqHint,
    buildTaskCardHtml: window.buildTaskCardHtml,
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
    api: window.api,
    toast: window.toast,
    showModal: window.showModal,
    closeModal: window.closeModal,
    escapeHtml: window.escapeHtml,
    normalizeCardType: window.normalizeCardType,
    getTasks: function () { return window.__tasksOwner ? window.__tasksOwner.getTaskViews() : []; },
    getTags: function () { return window.__tasksOwner ? window.__tasksOwner.getTagViews() : []; },
    loadTasks: window.loadTasks,
    loadTags: window.loadTags,
    deleteTask: window.deleteTask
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
function createLifecycleOwnerFromClassic() {
  return createTaskLifecycleOwner({
    api: window.api,
    toast: window.toast,
    playCardAnim: window.playCardAnim,
    loadTasks: window.loadTasks,
    refreshGachaStats: window.refreshGachaStats,
    updateDiscardPileVisual: window.updateDiscardPileVisual,
    renderDiscardPileLoading: window.renderDiscardPileLoading,
    renderDiscardPileEmpty: window.renderDiscardPileEmpty,
    renderDiscardPileItems: window.renderDiscardPileItems,
    renderDiscardPileError: window.renderDiscardPileError,
    confirmDiscardRestore: window.confirmDiscardRestore,
    getDiscardPileMessage: window.getDiscardPileMessage
  });
}

const taskLifecycleOwner = createLifecycleOwnerFromClassic();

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
    api: window.api,
    toast: window.toast
  });
}

const sleepOwner = createSleepOwnerFromClassic();

// 只读 getter：暴露 owner 供 classic 层的薄 facade 委托（不得被重新赋值）。
Object.defineProperty(window, '__sleepOwner', {
  get: function () { return sleepOwner; },
  configurable: true
});

// 同步绑定既有入口名（classic app.js 的顶层绑定与调用点依赖这些全局）。
window.loadSleepInfo = function () { return sleepOwner.loadSleepInfo(); };
window.loadWeeklyEnergyTable = function () { return sleepOwner.loadWeeklyEnergyTable(); };
window.saveSleep = function () { return sleepOwner.saveSleep(); };
window.loadSleepPanel = function () { return sleepOwner.loadPanel(); };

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
Object.defineProperty(window, '__taskLifecycleOwner', {
  get: function () { return taskLifecycleOwner; },
  configurable: true
});

// 同步绑定既有入口名（src/index.html 的 inline handler 依赖这些全局）。
window.openTaskEdit = function (id) { return taskEditorOwner.openTaskEdit(id); };
window.buildDepList = function (selectedIds) { return taskEditorOwner.buildDepList(selectedIds); };
window.addTagChip = function (prefix) { return taskEditorOwner.addTagChip(prefix); };
window.saveTask = function () { return taskEditorOwner.saveTask(); };
window.deleteCurrentTask = function () { return taskEditorOwner.deleteCurrentTask(); };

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
    api: window.api,
    taskNameById: window.taskNameById,
    formatElapsed: window.formatElapsed
  });
}

const timerOwner = createTimerOwnerFromClassic();

// 只读 getter：暴露 owner 供 classic 层的薄 facade 委托（不得被重新赋值）。
Object.defineProperty(window, '__timerOwner', {
  get: function () { return timerOwner; },
  configurable: true
});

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
function createCardRendererFromClassic() {
  return createCardRenderer({
    documentRef: document,
    escapeHtml: window.escapeHtml,
    normalizeCardType: window.normalizeCardType,
    cardTypeLabel: window.cardTypeLabel,
    resolveTaskCardTheme: window.resolveTaskCardTheme,
    resolveFreeCardMinutes: window.resolveFreeCardMinutes,
    cacheCardActions: window._setDrawnCardActionsCache
  });
}

const cardRenderer = createCardRendererFromClassic();

// 只读 getter：classic 门面（`renderDrawnCard` / `playCardFlyAnimation`）据此转发。
Object.defineProperty(window, '__cardRenderer', {
  get: function () { return cardRenderer; },
  configurable: true
});

function createGachaOwnerFromClassic() {
  return createGachaOwner({
    documentRef: document,
    api: window.api,
    toast: window.toast,
    showModal: window.showModal,
    closeModal: window.closeModal,
    WARM_MESSAGES: window.WARM_MESSAGES,
    renderDrawnCard: cardRenderer.renderDrawnCard,
    playCardFlyAnimation: cardRenderer.playCardFlyAnimation,
    // presentation 的两条真实 DOM 更新：owner 内注入 api 后直接调用
    // （不经过 classic 的同名门面，避免多一层动态 import）。
    refreshGachaStats: function () { return ownerRefreshGachaStats(window.api); },
    updateDiscardPileVisual: function () { return ownerUpdateDiscardPileVisual(window.api); },
    // 计时只读快照 / 运行判定 —— 唯一实现仍在 classic 层（计时收敛属 FE-5）。
    _timerSnapshot: window._timerSnapshot,
    _timerRunning: window._timerRunning,
    // 写回 classic 的抽卡结果缓存（`startTask` / `findDrawnTask` 的唯一来源）。
    setCurrentDrawnTask: window._setCurrentDrawnTask,
    setMultiDrawResults: window._setMultiDrawResults
  });
}

const gachaOwner = createGachaOwnerFromClassic();

// 只读 getter：classic 门面与 `src/index.html` 的 inline handler 据此转发。
Object.defineProperty(window, '__gachaOwner', {
  get: function () { return gachaOwner; },
  configurable: true
});

function createFreeCardOwnerFromClassic() {
  return createFreeCardOwner({
    api: window.api,
    toast: window.toast,
    escapeHtml: window.escapeHtml,
    normalizeCardType: window.normalizeCardType,
    documentRef: document,
    getDrawnTask: window.findDrawnTask,
    // 唯一计时事实源：classic 的 `_getTimerOwner()` 返回同一个 timer owner。
    getTimerOwner: window._getTimerOwner,
    timerSnapshot: window._timerSnapshot,
    refreshTimerViews: window._refreshTimerViews,
    startInlineTimer: window.startInlineTimer,
    getActionsCache: window._getDrawnCardActionsCache,
    setActionsCache: window._setDrawnCardActionsCache,
    onReturnToGacha: window.returnToUnifiedGachaAfterFreeCard
  });
}

const freeCardOwner = createFreeCardOwnerFromClassic();

Object.defineProperty(window, '__freeCardOwner', {
  get: function () { return freeCardOwner; },
  configurable: true
});

// `#gachaBtn` 的**唯一**一次 click 绑定（Plan 契约 A）。
//
// classic 阶段（`static/app.js` 顶层）已把按钮置为 `disabled` +
// `aria-disabled="true"` + 可见「抽卡模块加载中」，且**不注册任何 listener**
// ⇒ 空窗期按钮不可点、也不会产生任何 `/api/gacha/draw`。
//
// 这里在 owner 就绪后完成唯一一次绑定，**绑定成功后**才启用按钮并清除
// loading 状态；绑不上（元素缺失 / 抛错）时按钮保持 disabled + loading，
// 绝不静默变成「可点但无响应」的白点。
function bindGachaButtonOnce() {
  try {
    gachaOwner.bindDrawButton();
  } catch (err) {
    console.error('[app.entry] bind #gachaBtn', err);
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
  // `page:change` 的 **唯一** 订阅者 = 装配根的 dispatch（AR03-FE-0）。
  //
  // 说明：这里 **不** 做 unmount（完整语义属 FE-6），只 mount；
  // 应用级模块由 `dispatchPage` 内部的 `APP_SCOPED_MODULES` 判定显式跳过。
  if (bus) {
    bus.on('page:change', function (p) {
      dispatchPage(p && p.page);
    });
  }
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', function () {
    reportBoot();
    wireNav();
  });
} else {
  reportBoot();
  wireNav();
}
