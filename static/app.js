
"use strict";

// ============ 全局错误捕获 ============
window.onerror = function (m, s, l) {
  console.error('[app.js]', 'L' + l + ':', m, s || '');
  return false;
};

// ============ API CLIENT ============
// AR03-FE-G04（批次 C-2）：``api`` 的 **唯一权威** 是
// ``static/core/api.js``（``SAL.core.api``）。本文件只保留 **纯委托** 的
// 全局名 —— classic 层、``src/index.html`` 的 inline handler 与
// ``static/modules/`` 下的各 ESM owner 都依赖这个全局名。
//
// 委托 **不得** 改变可观察行为：``core/api.js`` 的实现与迁移前逐字等价
// （同样的 headers、同样的 JSON 解析容错、同样的错误消息优先级）。
const API = '';
async function api(url, opts) {
  return SAL.core.api(API + url, opts);
}

// ============ UI HELPERS ============
// AR03-FE-G04（批次 C-2）：4 个 UI helper 的 **唯一权威** 在 ``static/core/ui/`` 目录下：
//   * ``toast``      → ``SAL.core.ui.toast``（``core/ui/toast.js``）
//   * ``showModal``  → ``SAL.core.ui.modal.show``（``core/ui/modal.js``）
//   * ``closeModal`` → ``SAL.core.ui.modal.close``（``core/ui/modal.js``）
//
// 本文件只保留 **纯委托** 的全局名（**不** 再持有第二份实现）——
// 双份实现 = 双源漂移的温床（转义与 DOM 细节都必须只有一个事实源）。
//
// ⚠️ 语义差异（**更安全**，不是回归）：权威实现在容器 / 元素缺失时
// **静默返回**（``if (!c) return;`` / ``if (el)``），而迁移前的 classic
// 实现在缺失时会 **抛 TypeError**。委托后异常 ⇒ 静默，属 **容错增强**。
function toast(msg, type) {
  return SAL.core.ui.toast.show(msg, type);
}
function showModal(id) {
  return SAL.core.ui.modal.show(id);
}
function closeModal(id) {
  return SAL.core.ui.modal.close(id);
}

// ============ 温情文案库 ============
var WARM_MESSAGES = {
  poolEmpty: '今天的你已经完成了所有挑战，明天继续加油！',
  skipped: '好的，这张牌先收起来，随时可以再抽',
  refused: '好的，已经记下来了',
  discarded: '先放一边，等状态好的时候再试试',
  completedEarly: '太棒了，比预计快这么多',
  timeout: '还在努力呢，不着急，慢慢来',
  unlock: '恭喜解锁了新任务'
};

// ============ TASK EVENT FEEDBACK (P1-5B, 简化版) ============
var TASK_FEEDBACK_PRESETS = {
  skip: {
    eventType: 'skip_task',
    question: '这次为什么跳过？',
    options: [
      { label: '精力不足', category: 'state_issue', detail: '精力不足' },
      { label: '时间不够', category: 'time_estimation_issue', detail: '时间不够' },
      { label: '太难了', category: 'ability_issue', detail: '太难了' },
      { label: '其他', category: 'other', detail: '其他' }
    ]
  },
  abandon: {
    eventType: 'abandon_task',
    question: '为什么放弃？',
    options: [
      { label: '状态不好', category: 'state_issue', detail: '状态不好' },
      { label: '被打断了', category: 'external_interrupt', detail: '被打断了' },
      { label: '太复杂了', category: 'time_estimation_issue', detail: '太复杂了' },
      { label: '其他', category: 'other', detail: '其他' }
    ]
  }
};

var _taskFeedbackResolve = null;
var _taskFeedbackContext = null;
var _taskFeedbackPresetKey = null;

function submitTaskFeedbackEvent(payload) {
  return api('/api/task-feedback', {
    method: 'POST',
    body: JSON.stringify(payload)
  }).catch(function (e) {
    toast(e.message || '反馈保存失败', 'err');
  });
}

function promptTaskFeedback(presetKey, context) {
  var preset = TASK_FEEDBACK_PRESETS[presetKey];
  if (!preset) return Promise.resolve({ saved: false });
  _taskFeedbackContext = context || {};
  _taskFeedbackPresetKey = presetKey;
  document.getElementById('taskFeedbackQuestion').textContent = preset.question;
  var html = preset.options.map(function (opt, idx) {
    return '<label class="feedback-option"><input type="radio" name="taskFbOpt" value="' + idx +
      '"> ' + opt.label + '</label>';
  }).join('');
  document.getElementById('taskFeedbackOptions').innerHTML = html;
  document.getElementById('taskFeedbackNote').value = '';
  showModal('taskFeedbackModal');
  return new Promise(function (resolve) {
    _taskFeedbackResolve = resolve;
  });
}

function confirmTaskFeedbackModal() {
  var selected = document.querySelector('input[name="taskFbOpt"]:checked');
  var ctx = _taskFeedbackContext || {};
  var preset = TASK_FEEDBACK_PRESETS[_taskFeedbackPresetKey];
  var opt = null;
  if (selected) {
    var idx = parseInt(selected.value, 10);
    opt = preset ? preset.options[idx] : null;
  }
  var note = (document.getElementById('taskFeedbackNote').value || '').trim();
  var payload = {
    task_id: ctx.taskId,
    event_type: preset ? preset.eventType : 'unknown',
    planned_minutes: ctx.plannedMinutes,
    actual_minutes: ctx.actualMinutes,
    completion_status: ctx.completionStatus,
    reason_category: opt ? opt.category : 'other',
    reason_detail: opt ? opt.detail : (note || '未选择'),
    note: note || null
  };
  closeModal('taskFeedbackModal');
  var resolve = _taskFeedbackResolve;
  _taskFeedbackResolve = null;
  _taskFeedbackContext = null;
  _taskFeedbackPresetKey = null;
  submitTaskFeedbackEvent(payload).finally(function () {
    if (resolve) resolve({ saved: true });
  });
}

function cancelTaskFeedbackModal() {
  closeModal('taskFeedbackModal');
  var resolve = _taskFeedbackResolve;
  _taskFeedbackResolve = null;
  _taskFeedbackContext = null;
  _taskFeedbackPresetKey = null;
  if (resolve) resolve({ saved: false });
}

function getTaskFeedbackContext(taskId) {
  var task = allTasks.find(function (x) { return x.id === taskId; });
  return {
    taskId: taskId,
    plannedMinutes: task ? task.estimated_time : null,
    actualMinutes: null,
    completionStatus: null
  };
}

// ============ M02-S03-G02-W03：统一抽卡行为事件上报（薄门面，FE-2 / #108）=============
// 合同（LT_M02_S03_G02）：本 W03 **只** 覆盖"抽卡 / 展示 / 帮我选 / 换卡"。
// - 复用既有 POST /api/task-feedback（后端 server/services/feedback.py 已验收）；
// - note = {schema_version:1, event_id, session_id, source:'unified_gacha', context:{...}}
// - 只记录 **真实** 发生的事：真实 task_id、真实 session/event id、真实参数；
//   绝不虚构时间、完成状态或用户文本。
// - 失败必须 **可见**（toast 提示"未送达"），绝不谎称已保存；
// - 发送是 fire-and-forget：**不 await、不阻塞**用户主操作，也不伪造成功。
//
// **唯一实现**是 `static/modules/gacha/index.js` 里 owner 的闭包（session id /
// event 序号 / card_shown 去重表 / delivery 统计全部是它的私有状态）。
// 本节只保留同名无状态门面：`showPage` 离页结束 session 等既有调用点依赖它们。

function getUnifiedGachaSessionId() {
  var owner = window.__gachaOwner;
  return owner ? owner.getUnifiedGachaSessionId() : null;
}

function beginUnifiedGachaSession() {
  var owner = window.__gachaOwner;
  return owner ? owner.beginUnifiedGachaSession() : null;
}

function endUnifiedGachaSession() {
  var owner = window.__gachaOwner;
  if (owner) owner.endUnifiedGachaSession();
}

function newUnifiedGachaEventId(prefix) {
  var owner = window.__gachaOwner;
  if (owner) return owner.newUnifiedGachaEventId(prefix);
  return String(prefix || 'evt') + '-' + Date.now().toString(36);
}

function newUnifiedGachaActionId(kind) {
  var owner = window.__gachaOwner;
  if (owner) return owner.newUnifiedGachaActionId(kind);
  return newUnifiedGachaEventId('act-' + (kind || 'draw'));
}

function unifiedGachaEventId(actionId, eventType, taskId) {
  var owner = window.__gachaOwner;
  if (owner) return owner.unifiedGachaEventId(actionId, eventType, taskId);
  var id = String(actionId) + ':' + String(eventType);
  if (taskId !== undefined && taskId !== null) id += ':' + String(taskId);
  return id;
}

function unifiedGachaTaskId(value) {
  var owner = window.__gachaOwner;
  if (owner) return owner.unifiedGachaTaskId(value);
  return null;
}

function sendUnifiedGachaEvent(eventType, taskId, context, eventId) {
  var owner = window.__gachaOwner;
  if (!owner) return Promise.resolve({ ok: false, error: '抽卡模块尚未就绪' });
  return owner.sendUnifiedGachaEvent(eventType, taskId, context, eventId);
}

function reportUnifiedGachaCardShown(taskId, context, actionId) {
  var owner = window.__gachaOwner;
  if (!owner) return Promise.resolve({ ok: false, error: '抽卡模块尚未就绪' });
  return owner.reportUnifiedGachaCardShown(taskId, context, actionId);
}

// 只读诊断快照：投递统计（sent/failed/pending/lastError）由 owner 唯一持有。
// `window.unifiedGachaEventDelivery` 保持同名，但改成**只读 getter**
// （迁移前是一个可被任意写入的全局对象）。
Object.defineProperty(window, 'unifiedGachaEventDelivery', {
  get: function () {
    var owner = window.__gachaOwner;
    if (owner && typeof owner.getDeliverySnapshot === 'function') {
      return owner.getDeliverySnapshot();
    }
    return { sent: 0, failed: 0, pending: 0, lastError: null, lastFailed: null };
  },
  configurable: true
});

// ============ 页面切换 ============
function showPage(id) {
  // 离开页面时清理抽卡动画残留（P0-3 修复）
  if (id !== 'gacha') {
    // M02-S03-G01-W04：离开抽卡页即结束本链（清空已换掉的卡、
    // 开关 A 回到默认关闭；开关 B 本就是每次表单默认不勾选）。
    if (typeof resetReplaceChain === 'function') resetReplaceChain();
    // M02-S03-G02-W03：离开抽卡页 → 结束本轮行为事件 session。
    if (typeof endUnifiedGachaSession === 'function') endUnifiedGachaSession();
    var flyLayer = document.getElementById('cardFlyLayer');
    if (flyLayer) flyLayer.innerHTML = '';
    var deck = document.getElementById('gachaDeck');
    if (deck) {
      deck.classList.remove('is-drawing');
      deck.classList.remove('is-revealing');
    }
    // P0-3: 清除抽卡结果区里残留 .drawn-card 的 is-drawing 状态
    // 双 rAF 在页面隐藏时可能被节流，导致卡片卡在 is-drawing 永不 is-revealing
    var drawnCards = document.querySelectorAll('#gachaResult .task-card.drawn-card');
    drawnCards.forEach(function (c) {
      c.classList.remove('is-drawing');
    });
    // AR03-G08：内嵌计时的句柄归 ESM timer owner 所有，离开抽卡页
    // 由 owner 停止（app.js 不再持有内嵌计时句柄副本）。
    if (_timerOwner) {
      _timerOwner.stopInlineTimer();
    }
  }
  document.querySelectorAll('.page').forEach(function (p) { p.classList.remove('active'); });
  document.getElementById('page-' + id).classList.add('active');
  document.querySelectorAll('.nav-btn').forEach(function (b) { b.classList.remove('active'); });
  document.querySelector('[data-page="' + id + '"]').classList.add('active');
  if (id === 'gacha') { refreshGachaStats(); updateTimerDock(); }
  if (id === 'tasks') { renderTasks(); loadTags(); loadTimerPanel(); }
  if (id === 'schedule') {
    renderSchedule();
    loadSleepPanel();
    loadStateAssessmentPanel();
  }
  if (id === 'knowledge') loadCategories();
  if (id === 'config') {
    loadConfigForm();
    loadPromptList();
  }
}

function taskNameById(id) {
  var t = allTasks.find(function (x) { return x.id === id; });
  return t ? t.name : ('ID=' + id);
}

function prereqHint(task) {
  if (task.is_unlocked !== false && task.is_unlocked !== 0) return '';
  var ids = task.prerequisite_ids || [];
  if (!ids.length) return '';
  return '等待前置：' + ids.map(taskNameById).join('、');
}

// ============ 导航事件 ============
document.querySelectorAll('.nav-btn').forEach(function (b) {
  b.addEventListener('click', function () {
    var p = b.dataset.page;
    showPage(p);
  });
});

// ============ 健康检查 ============
setInterval(function () {
  fetch('/api/health').then(function (r) {
    if (r.ok) {
      document.getElementById('apiDot').className = 'dot online';
      document.getElementById('apiStatus').textContent = '已连接';
    } else throw new Error();
  }).catch(function () {
    document.getElementById('apiDot').className = 'dot offline';
    document.getElementById('apiStatus').textContent = '断开';
  });
}, 5000);

document.getElementById('fbEnergy').addEventListener('input', function () {
  document.getElementById('fbEnergyVal').textContent = this.value;
});

// ============ 卡牌主题 ============
var CARD_THEME_SYMBOLS = {
  'theme-math': '\u03A3', 'theme-lang': 'Aa', 'theme-history': '\u23F3',
  'theme-code': '{ }', 'theme-write': '\u270E', 'theme-science': '\u269B',
  'theme-review': '\u21BB', 'theme-default': '\u25C6'
};
var CARD_CORNER_LABELS = { study: '学习', exercise: '运动', work: '工作', life: '生活', other: '其他' };
var CARD_REPEAT_LABELS = { none: '单次', daily: '每日', weekly: '每周', accumulation: '积累' };

// ============ 卡类型（M02-S01-G02-W03）============
// 卡类型（tasks.task_type）与「类别」（tasks.category）**正交**：
//   category = 内容维度 —— 这张卡是关于什么的（学习／锻炼／工作／生活／其他）
//   task_type = 卡类型维度 —— 这张卡是哪一类的卡（标准／自由／微型／目标）
// 两者互不覆盖、互不猜测、互不改写。
//
// 归一规则（**纯展示侧**）：只有严格的四个小写正式值被保留，
// 其余一切（历史值 normal/other/daily/...、NULL、空串、非字符串、
// 未知未来值）**一律** 归一为 'standard'。
// 归一只影响「怎么解释它」，**绝不** 改写用户旧数据。
var CARD_TYPE_LABELS = { standard: '标准卡', free: '自由卡', micro: '微型卡', goal: '目标卡' };
var CARD_TYPE_VALUES = ['standard', 'free', 'micro', 'goal'];

// 归一：只有**严格小写**的四个正式值被保留；其余一切
// （历史值 normal/other/daily/…、NULL、空串、非字符串、未知未来值、
//  大小写变体如 'FREE'、以及 '__proto__' 之类的原型链污染串）
// **一律**归一为 'standard'。
//
// 用 Object.prototype.hasOwnProperty.call 而不是 `in`，是为了让
// '__proto__' / 'constructor' / 'toString' 这类原型链上的键
// **不会**被当成合法卡类型。
function normalizeCardType(value) {
  if (typeof value !== 'string') return 'standard';
  // Preserve the exact public card-type vocabulary; padded values are not official types.
  for (var i = 0; i < CARD_TYPE_VALUES.length; i++) {
    if (value === CARD_TYPE_VALUES[i]) return value;
  }
  return 'standard';
}

// 标签映射：结果永远来自上面那张**静态**表，绝不来自用户输入，
// 因此不可能携带 HTML 注入载荷（调用方仍应 escapeHtml 以策万全）。
function cardTypeLabel(value) {
  var v = normalizeCardType(value);
  return Object.prototype.hasOwnProperty.call(CARD_TYPE_LABELS, v)
    ? CARD_TYPE_LABELS[v]
    : '标准卡';
}

function taskTextBlob(task) {
  var tags = (task.tags || []).join(' ');
  return ((task.category || '') + ' ' + tags + ' ' + (task.name || '') + ' ' + (task.description || '')).toLowerCase();
}

function resolveTaskCardTheme(task) {
  var blob = taskTextBlob(task);
  if (/数学|高数|理工|几何|代数|math|calculus/.test(blob)) return 'theme-math';
  if (/英语|语言|单词|托福|雅思|english|language|词汇/.test(blob)) return 'theme-lang';
  if (/历史|记忆|档案|timeline|history|近代|古代/.test(blob)) return 'theme-history';
  if (/编程|程序|代码|python|java|js|技术|terminal|dev|code/.test(blob)) return 'theme-code';
  if (/写作|论文|文章|创作|write|输出|稿/.test(blob)) return 'theme-write';
  if (/科学|物理|化学|生物|实验|science/.test(blob)) return 'theme-science';
  if (task.repeat_type === 'daily' || task.repeat_type === 'weekly' || /复习|回顾|review/.test(blob)) return 'theme-review';
  return 'theme-default';
}

function getTaskCardStatusClass(task) {
  if (task.completed) return 'status-completed';
  if (task.in_discard_pile) return 'status-discarded';
  if (task.is_unlocked === false || task.is_unlocked === 0) return 'status-blocked';
  return 'status-active';
}

// ============ 动画系统 ============
function playCardAnim(taskId, animClasses, ms) {
  ms = ms || 650;
  var classes = animClasses.split(/\s+/).filter(Boolean);
  var el = document.querySelector('.task-card[data-task-id="' + taskId + '"]');
  if (!el) return Promise.resolve();
  classes.forEach(function (c) { el.classList.add(c); });
  return new Promise(function (resolve) {
    setTimeout(function () {
      classes.forEach(function (c) { el.classList.remove(c); });
      resolve();
    }, ms);
  });
}

function cardActButtons(html) {
  return html.replace(/class="btn /g, 'class="btn card-act-btn ');
}

function buildLangPatternHtml() {
  var words = ['verb', 'noun', 'the', 'and', 'word', 'tense', 'phrase', 'read', 'speak'];
  return '<div class="task-card-pattern lang-pattern" aria-hidden="true">' +
    words.map(function (w) { return '<span class="lang-word">' + w + '</span>'; }).join('') +
    '</div>';
}

function buildTaskCardBodyHtml(task, opts) {
  opts = opts || {};
  var theme = resolveTaskCardTheme(task);
  var sym = CARD_THEME_SYMBOLS[theme] || '\u25C6';
  var corner = CARD_CORNER_LABELS[task.category] || '任务';
  // 独立的卡类型角标（与上面的内容类别角标并存，互不替代）。
  var cardType = cardTypeLabel(task.task_type);
  var tags = (task.tags || []).map(function (x) {
    return '<span class="badge bg-gold">' + escapeHtml(x) + '</span>';
  }).join('');
  var repeatLbl = CARD_REPEAT_LABELS[task.repeat_type] || '单次';
  var mins = task.estimated_time || '?';
  var priority = task.priority || '?';
  var patternHtml = theme === 'theme-lang'
    ? buildLangPatternHtml()
    : '<div class="task-card-pattern" aria-hidden="true"><span>' + sym + '</span></div>';
  return '<span class="task-card-ornament tl"></span><span class="task-card-ornament tr"></span>' +
    '<span class="task-card-ornament bl"></span><span class="task-card-ornament br"></span>' +
    patternHtml +
    '<div class="task-card-header">' +
    '<div class="task-card-header-main">' +
    '<span class="task-card-corner">' + corner + '</span>' +
    '<span class="task-card-corner" title="卡类型" style="color:var(--gold)">' + escapeHtml(cardType) + '</span>' +
    (opts.statusHtml || '') +
    '</div>' +
    '<span class="task-card-mark" title="优先级">P' + priority + '</span>' +
    '</div>' +
    '<div class="task-card-body-zone">' +
    '<div class="task-card-title">' + escapeHtml(task.name) + '</div>' +
    '<div class="task-card-desc">' + escapeHtml((task.description || '').substring(0, opts.descLen || 100)) + '</div>' +
    (opts.blockedNote || '') +
    '<div class="task-card-meta">' +
    '<span class="task-card-stat"><i class="fa-solid fa-clock"></i>' + mins + ' 分</span>' +
    '<span class="task-card-stat stat-priority"><i class="fa-solid fa-star"></i>优先级 ' + priority + '</span>' +
    (opts.showRepeat !== false ? '<span class="task-card-stat"><i class="fa-solid fa-repeat"></i>' + repeatLbl + '</span>' : '') +
    '</div>' +
    (tags ? '<div class="task-card-tags">' + tags + '</div>' : '') +
    '</div>' +
    (opts.actionsHtml ? '<div class="task-card-footer"><div class="task-card-actions card-actions">' +
    cardActButtons(opts.actionsHtml) + '</div></div>' : '');
}

function buildTaskCardHtml(task, opts) {
  var theme = resolveTaskCardTheme(task);
  var status = getTaskCardStatusClass(task);
  return '<div class="task-card card ' + theme + ' ' + status + '" data-task-id="' + task.id + '">' +
    buildTaskCardBodyHtml(task, opts) + '</div>';
}

// ============ 抽卡（薄门面，FE-2 / #108）============
// 抽卡域的唯一实现是 `static/modules/gacha/index.js` 的 `createGachaOwner`，
// 由 `static/app.entry.js` 创建**唯一**实例并挂到 `window.__gachaOwner`。
// 本文件只保留：① 同名的无状态转发门面（inline handler 与既有调用点依赖
// 这些名字）；② `#gachaBtn` 的 **classic 阶段占位状态**（disabled + loading，
// **不注册任何 listener** —— 绑定权唯一归 owner）。
//
// 换卡链状态（replacedTaskIds / allowRepeatReplaced / replacedTaskId）与
// energy / pool / canReplace / selectedTag 全部是 owner 的闭包私有状态，
// classic 层**不留第二份**（迁移前这里的 `gachaState` 已删除）。

// 反馈表单的当前心情：属 **反馈域** 本地状态，不属抽卡域
// （历史原因曾寄居在 _feedbackMood）。
var _feedbackMood = 3;

// 结束本链 —— 转发到唯一 owner。
function resetReplaceChain() {
  var owner = window.__gachaOwner;
  if (owner && typeof owner.resetReplaceChain === 'function') {
    return owner.resetReplaceChain();
  }
}
window.resetReplaceChain = resetReplaceChain;

// classic 阶段占位：按钮不可点 + 可见「抽卡模块加载中」+ aria-disabled。
// owner 在 deferred `app.entry.js` 里完成**唯一一次** click 绑定后才启用。
// 这里**绝不**注册 listener（否则会出现可点但无响应、或双重绑定的白点）。
//
// 可见 loading 由两件东西组成（都不进 HTML 文件，纯 classic 层运行时创建）：
//   1. 按钮内图标换成 spinner（`data-orig-icon` 记住原类名，由 owner 恢复）；
//   2. 按钮下方一行小字 `#gachaBtnLoadingHint`（owner 绑定成功后移除）。
// 为什么需要第 2 项：`.gacha-main-btn` 是 64px 圆形图标按钮，塞不下文案；
// 只换 spinner 无法让「抽卡模块加载中」**可见**，也无法被冒烟断言读到。
(function gateGachaButtonUntilOwnerReady() {
  var btn = document.getElementById('gachaBtn');
  if (!btn) return;
  btn.disabled = true;
  btn.setAttribute('aria-disabled', 'true');
  btn.setAttribute('data-loading', '1');
  btn.setAttribute('data-loading-label', '抽卡模块加载中');
  // 原 title 由 index.html 提供（「抽一张卡」）—— 记下来，owner 绑定成功后还原，
  // 而不是简单删掉（删掉会让按钮永久失去 tooltip）。
  btn.setAttribute('data-orig-title', btn.getAttribute('title') || '');
  btn.setAttribute('title', '抽卡模块加载中');
  var i = btn.querySelector('i');
  if (i) {
    btn.setAttribute('data-orig-icon', i.className || '');
    i.className = 'fa-solid fa-spinner fa-spin';
  }
  if (document.getElementById('gachaBtnLoadingHint')) return;
  var hint = document.createElement('div');
  hint.id = 'gachaBtnLoadingHint';
  hint.setAttribute('role', 'status');
  hint.setAttribute('aria-live', 'polite');
  hint.textContent = '抽卡模块加载中';
  hint.style.cssText =
    'font-size:.7rem;color:var(--text-muted);text-align:center;margin-top:4px;' +
    'font-family:var(--font-body)';
  if (btn.parentNode) btn.parentNode.insertBefore(hint, btn.nextSibling);
})();


// 初始化：加载标签到抽卡选择框（唯一实现归 owner 的 initGachaTagSelect）
// 标签 / 精力 / 卡池三处监听同样归 owner.init()；classic 层不再注册它们
// （否则每次页面加载都会多一套 listener，而 owner 的状态永远收不到它们）。
//
// 时序：classic 阶段 owner 尚未创建 ⇒ 这里只**登记意图**，由 `app.entry.js`
// 在 owner 就绪后调用 `init()` 一次性完成（标签填充 + 三处监听 + 抽卡绑定）。

// ============ 计时器Dock（主页面常驻）============
// AR03-G08：计时状态与计时生命周期的 **唯一** 所有者是 ESM timer owner
// （static/modules/timer/index.js）。本节只保留最薄 classic facade：
//   - app.js **不** 持有任何会话 / 暂停 / interval 副本；
//   - app.js **不** 直连计时接口（active/start/pause/resume/complete
//     全部集中在 owner 内，method 与 body 字段逐字保持不变）；
//   - app.js 只负责流程编排（toast、任务列表刷新、自由卡反馈分流）。
//
// 单一共享的 owner promise：并发调用与每秒 tick 不会重复加载模块；
// 加载失败时清空 promise，允许后续重试。
var _timerOwner = null;
var _timerOwnerPromise = null;

function _getTimerOwner() {
  if (_timerOwner) return Promise.resolve(_timerOwner);
  if (!_timerOwnerPromise) {
    // 动态 import 放在 Promise 链里：即便运行环境完全不支持 ESM 动态导入，
    // 失败也只是 **一个被拒绝的 promise**（绝不抛出到调用栈上、绝不中断
    // app.js 的启动流程），且下一次调用可以重试。
    _timerOwnerPromise = Promise.resolve()
      .then(function () {
        return import('/static/modules/timer/index.js');
      })
      .then(function (mod) {
        _timerOwner = mod.createTimerOwner({
          api: api,
          taskNameById: taskNameById,
          formatElapsed: formatElapsed
        });
        return _timerOwner;
      })
      .catch(function (err) {
        // 允许重试：下一次调用会重新 import。
        _timerOwnerPromise = null;
        throw err;
      });
  }
  return _timerOwnerPromise;
}

// 同步读取 owner 快照（只读）。owner 尚未就绪时返回空快照 —— 此时不可能
// 存在任何进行中的计时（计时只能由 owner 启动）。
function _timerSnapshot() {
  if (!_timerOwner) return { session: null, paused: false, pausedElapsedMs: 0 };
  return _timerOwner.getSnapshot();
}

// 是否存在"正在运行的内嵌计时"（用于多抽 / 激活卡的互斥判断）。
function _timerRunning() {
  if (!_timerOwner) return false;
  var snap = _timerOwner.getSnapshot();
  return !!(snap.session && _timerOwner.hasInlineTimer());
}

// 两处计时 UI 同步刷新（任务页只有在其可见时才需要重绘）。
function _refreshTimerViews() {
  if (!_timerOwner) return;
  _timerOwner.updateDock();
  var page = document.getElementById('page-tasks');
  if (page && page.classList.contains('active')) {
    _timerOwner.updatePanel();
  }
}

function initTimerDock() {
  // Dock 每秒刷新（句柄归 owner 所有）。
  _getTimerOwner().then(function (owner) {
    owner.startDockTick();
  }).catch(function (e) {
    console.error('[timer] initTimerDock', e);
  });
  // 读取活动计时（刷新后从服务端恢复唯一 session）。
  loadTimerDockActive();
}

async function loadTimerDockActive() {
  try {
    var owner = await _getTimerOwner();
    await owner.loadActive();
  } catch (e) {
    // 读取失败 → 视为无活动计时（与迁移前语义一致），并清空 owner，
    // 绝不让 Dock 与任务页各自保留一份副本。
    if (_timerOwner) _timerOwner.clear();
  }
  _refreshTimerViews();
}

// AR03-G08：Dock / 任务页计时 DOM 呈现已迁至
// static/modules/timer/presentation.js（真实生产 ESM owner，导出
// updateTimerDockDisplay / updateTimerDisplay），并由 ESM timer owner
// （static/modules/timer/index.js）调用。
//
// app.js 这里只保留 **最薄 classic facade**：
//   - 状态一律来自 owner 快照（getter 注入直接读 owner，不持有镜像）；
//   - 暂停 / 恢复一律经 owner 的 pauseSession / resumeSession，
//     失败时 owner 不改状态，facade 只提示错误。
async function updateTimerDockDisplay() {
  try {
    var owner = await _getTimerOwner();
    owner.updateDock();
  } catch (e) {
    console.error('[timer] updateTimerDockDisplay', e);
  }
}

async function toggleTimerDockPause() {
  try {
    var owner = await _getTimerOwner();
    var snap = owner.getSnapshot();
    if (!snap.session) return;
    if (snap.paused) {
      // P3-Bug-B: 调用后端 API 恢复（持久化）。失败 → 状态不变。
      await owner.resumeSession();
    } else {
      // P3-Bug-B: 调用后端 API 暂停（持久化）。失败 → 状态不变。
      await owner.pauseSession();
    }
  } catch (e) {
    var msg = e && e.message ? e.message : '';
    toast(msg || (_timerSnapshot().paused ? '恢复失败' : '暂停失败'), 'err');
    return;
  }
  _refreshTimerViews();
}

document.getElementById('timerDockPauseBtn').addEventListener('click', toggleTimerDockPause);
document.getElementById('timerDockStopBtn').addEventListener('click', function () {
  // AR03-G08：唯一活动 session 来自 ESM timer owner 快照。
  var snap = _timerSnapshot();
  if (!snap.session) return;
  stopTimerFromDock(snap.session.id);
});

// M02-S02-G03：识别 Dock 里正在计时的 session 是否属于
// **当前正在执行的正式自由卡**（最小、可靠；不发明新的卡型判定规则）。
//
// 判定顺序：
//   1. session 必须带合法的 task_id；
//   2. 该 task_id 对应的卡必须能被既有缓存找到（findDrawnTask：
//      _currentDrawnTask → multiDrawResults → allTasks）且是正式自由卡
//      （isFreeCardTask → normalizeCardType，沿用既有卡型词表）；
//   3. 屏幕上的卡片元素（.task-card.drawn-card[data-task-id=...]）自带
//      data-card-type="free" 时同样算自由卡（缓存尚未加载时的兜底）。
//
// 识别不出来 → 一律走既有 Dock 提前结束路径（语义逐字不变）。
function resolveDockFreeCardTaskId(session) {
  if (!session) return null;
  var numericId = parseInt(session.task_id, 10);
  if (!isFinite(numericId) || numericId <= 0) return null;
  var task = null;
  try { task = findDrawnTask(numericId); } catch (e) { task = null; }
  var freeByTask = !!(task && isFreeCardTask(task));
  var freeByCard = false;
  try {
    var card = document.querySelector('.task-card.drawn-card[data-task-id="' + numericId + '"]');
    freeByCard = !!(card && card.getAttribute && card.getAttribute('data-card-type') === 'free');
  } catch (e) { freeByCard = false; }
  if (!freeByTask && !freeByCard) return null;
  return numericId;
}

// M02-S02-G03：从 Dock 停止按钮打开 **既有** 的自由卡结束反馈表单
// （openFreeCardEndForm → submitFreeCardEnd，绝不另建表单 / 状态 / API）。
//
// 硬约束：
//   - **绝不** 先弹旧的"提前结束"确认、**绝不** 直接调用计时完成接口、
//     **绝不** 清空活动 session：计时停止与事件记录完全交给
//     submitFreeCardEnd 现有流程；
//   - 找不到这张卡的表单 → **fail closed**：保留计时与 Dock 状态并明确
//     提示用户，绝不静默退回旧的"直接中断"路径。
function openFreeCardEndFormFromDock(taskId) {
  var numericId = parseInt(taskId, 10);
  var card = null;
  var rightPanel = null;
  try {
    card = document.querySelector('.task-card.drawn-card[data-task-id="' + numericId + '"]');
    rightPanel = card ? card.querySelector('.drawn-card-right-panel') : null;
  } catch (e) { card = null; rightPanel = null; }
  if (!card || !rightPanel) {
    // Fail closed：绝不静默退回旧的"直接中断"路径（那会绕过 G03 反馈）。
    // 保留计时与 Dock 状态，并明确提示用户去哪里结束。
    // （刻意 **不** 切页：计时 Dock 就在统一抽卡页上，且切页会触发
    //   updateTimerDock() → loadTimerDockActive() 的异步重载，
    //   在网络异常时可能把 Dock 状态清空。）
    toast('找不到这张自由卡的结束反馈表单，计时仍在继续（未被中断）；请在抽卡页找到这张卡后再结束', 'err');
    return;
  }
  openFreeCardEndForm(numericId);
}

async function stopTimerFromDock(sessionId) {
  // M02-S02-G03：Dock 停止按钮属于 **当前正式自由卡** 时，
  // 必须先走自由卡结束反馈表单（是否顺利 / 是否中断 / 实际活动 / 原因），
  // 绝不直接中断计时、绝不绕过 G03 反馈。
  var owner = null;
  try {
    owner = await _getTimerOwner();
  } catch (e) {
    toast('计时模块加载失败，计时状态未改变', 'err');
    return;
  }
  var snap = owner.getSnapshot();
  var freeCardTaskId = resolveDockFreeCardTaskId(snap.session);
  if (freeCardTaskId !== null) {
    openFreeCardEndFormFromDock(freeCardTaskId);
    return;
  }
  if (!confirm('确定提前结束此任务？')) return;
  var session = snap.session;
  try {
    if (session && session.id) {
      // P3-Bug-A：实际分钟数由 owner 统一计算（考虑历史暂停时间，下限 1）。
      var actualMin = owner.getActualMinutes();
      // P0-2 (bug 3.4) 修复：提前结束 → result=abandoned，不标记任务为完成
      // 任务保持"可用/未完成"状态，可重新计时；仅 timer_sessions.result='abandoned' 留痕
      // 失败 → owner 保留活动 session（可重试），绝不谎报"已中断"。
      await owner.completeSession({
        sessionId: session.id,
        actualMinutes: actualMin,
        result: 'abandoned',
        reason: 'early_finish'
      });
    } else {
      owner.clear();
    }
    owner.stopInlineTimer();
    _refreshTimerViews();
    if (session && session.task_id) {
      // P0-2: 不调用 completeWithFeedback（它会把任务标记完成并放入弃牌堆）
      // 任务保持可用，仅刷新列表让 UI 显示最新状态
      await loadTasks();
      await refreshGachaStats();
    } else {
      loadTasks();
      refreshGachaStats();
    }
    toast('已中断任务，任务可重新计时', 'inf');
  } catch (e) {
    toast(e.message || '停止失败', 'err');
  }
}

function updateTimerDock() {
  loadTimerDockActive();
}

// ============ 抽卡主流程（薄门面，FE-2 / #108）============
// 单抽 / 关怀抽 / 换卡 / 行为事件 / 卡面渲染的唯一实现都在 ESM owner 侧
// （`static/modules/gacha/index.js` + `static/modules/gacha/card-renderer.js`）。
// 本节只保留同名无状态门面：
//   * `src/index.html` 的 inline handler 与既有关怀问询调用点依赖这些名字；
//   * 门面体内**不得**出现业务实现（无状态、无第二份 API 调用）。
//
// **`#gachaBtn` 的 click 绑定不在这里**：绑定权唯一归 owner 的
// `bindDrawButton()`，由 `static/app.entry.js` 在 owner 就绪后调用一次。

function getGachaAvailableMinutes() {
  var owner = window.__gachaOwner;
  if (owner && typeof owner.getGachaAvailableMinutes === 'function') {
    return owner.getGachaAvailableMinutes();
  }
  throw new Error('抽卡模块尚未就绪');
}

async function drawGacha() {
  var owner = window.__gachaOwner;
  if (!owner) throw new Error('抽卡模块尚未就绪');
  return owner.drawGacha();
}


// ============ 连抽 / 卡面渲染（薄门面，FE-2 / #108）============
// 连抽（multi-draw）在本仓库**从未是可用的功能**（DOM 节点、后端端点、
// owner 导出全都不存在），FE-2 一并删除了 owner 侧的退役实现。
// `multiDrawResults` 变量**保留**：`findDrawnTask` / `startTask` 把它当作
// 只读回退查找路径引用；恒为空数组，行为与迁移前逐字相同。
var multiDrawResults = [];

// 卡面渲染与飞行动画的唯一实现在 `static/modules/gacha/card-renderer.js`，
// 由 `app.entry.js` 创建并注入给 gacha owner。这里只保留同名薄门面，
// 供本文件内部（关怀抽卡回抽等）与诊断路径调用。
function playCardFlyAnimation(task) {
  var r = window.__cardRenderer;
  if (!r) return Promise.resolve();
  return r.playCardFlyAnimation(task);
}

function renderDrawnCard(task, idx, canReplace) {
  var r = window.__cardRenderer;
  if (!r) throw new Error('卡面渲染器尚未就绪');
  var allow = (canReplace !== undefined)
    ? canReplace
    : !!(window.__gachaOwner && window.__gachaOwner.getStateSnapshot().canReplace);
  return r.renderDrawnCard(task, idx, allow);
}

// ============ 自由卡接受（薄门面，M02-S02-G01-W08 / FE-2 · #108）============
// 自由卡接受 / 「帮我选」/ 结束反馈的**唯一实现**在
// `static/modules/free-card/index.js` 的 `createFreeCardOwner`，由
// `app.entry.js` 创建唯一实例并挂到 `window.__freeCardOwner`。
//
// 合同要点（由 owner 唯一持有，此处仅为签名与语义备忘）：
// - 自由卡时长 **只** 来自当前卡对象的 ``effective_minutes``，且要求
//   ``free_card_dispatchable === true`` 与严格整数 25 / 55；否则 fail closed
//   （绝不回落 ``estimated_time``，也绝不硬编码 25 / 55）。
// - 活动内容必填（最多 200 字）；理由缺省为产品约定文案。
// - 活动 / 理由一律通过 DOM ``value`` 读写，用户输入 **绝不** 进入 inline JS。
// - 计时一律经 ESM timer owner（**绝不** 建立第二套计时器）。
//
// 本节只保留**同名无状态门面**：inline handler 与既有调用点依赖这些名字。

// 每张已渲染卡片的操作栏 HTML（取消接受时原样恢复）。
// 仍是 classic 层的唯一缓存 —— owner 经注入的 get/setActionsCache 读写它。
var _drawnCardActionsCache = {};

// 窄访问器（FE-2 / #108）：缓存本体仍归 classic（渲染器与自由卡 owner 都
// 依赖「取消接受时原样恢复」的语义），owner 经注入的这对函数读写。
function _getDrawnCardActionsCache(taskId) {
  var key = String(taskId);
  return Object.prototype.hasOwnProperty.call(_drawnCardActionsCache, key)
    ? _drawnCardActionsCache[key]
    : null;
}

function _setDrawnCardActionsCache(taskId, html) {
  _drawnCardActionsCache[String(taskId)] = html;
}


// 从卡对象解析本次发行的合法自由卡时长（唯一实现归 owner 的导出函数）。
function resolveFreeCardMinutes(task) {
  var owner = window.__freeCardOwner;
  if (owner && typeof owner.resolveFreeCardMinutes === 'function') {
    return owner.resolveFreeCardMinutes(task);
  }
  return null;
}

// 校验 / 规范化用户输入的活动与理由（唯一实现归 owner 的导出函数）。
function normalizeFreeCardInputs(activity, reason) {
  var owner = window.__freeCardOwner;
  if (owner && typeof owner.normalizeFreeCardInputs === 'function') {
    return owner.normalizeFreeCardInputs(activity, reason);
  }
  return { ok: false, error: '自由卡模块尚未就绪', activity: '', reason: '' };
}

// 「帮我选」：只读建议（只填活动框，不提交、不启计时）。
function suggestFreeCardActivity(taskId) {
  var owner = window.__freeCardOwner;
  if (!owner) return Promise.resolve();
  return owner.suggestFreeCardActivity(taskId);
}

// 在同一张卡片内展开接受表单。
function openFreeCardAcceptForm(taskId, values) {
  var owner = window.__freeCardOwner;
  if (!owner) {
    toast('自由卡模块尚未就绪，请稍后重试', 'err');
    return;
  }
  return owner.openFreeCardAcceptForm(taskId, values);
}

// 取消接受 → 恢复卡片操作。
function cancelFreeCardAcceptForm(taskId) {
  var owner = window.__freeCardOwner;
  if (!owner) return;
  return owner.cancelFreeCardAcceptForm(taskId);
}

// 提交接受：先启计时，再写 accept_task 事件（失败补偿，保留输入）。
function submitFreeCardAccept(taskId) {
  var owner = window.__freeCardOwner;
  if (!owner) {
    toast('自由卡模块尚未就绪，请稍后重试', 'err');
    return Promise.resolve();
  }
  return owner.submitFreeCardAccept(taskId);
}

// 补偿：接受事件写入失败后尽力结束刚创建的计时。
function compensateFreeCardAcceptFailure(taskId, sessionId) {
  var owner = window.__freeCardOwner;
  if (!owner) return Promise.resolve();
  return owner.compensateFreeCardAcceptFailure(taskId, sessionId);
}

// 找出当前卡对象（与 startTask 使用同一套安全缓存）。
// 这是 **classic 层唯一实现**：owner 经注入的 getDrawnTask 读它。
function findDrawnTask(taskId) {
  var numericId = (typeof taskId === 'number') ? taskId : parseInt(taskId, 10);
  if (!isFinite(numericId) || numericId <= 0) return null;
  var task = null;
  if (_currentDrawnTask && Number(_currentDrawnTask.id) === numericId) {
    task = _currentDrawnTask;
  } else if (Array.isArray(multiDrawResults) && multiDrawResults.length) {
    for (var i = 0; i < multiDrawResults.length; i += 1) {
      var m = multiDrawResults[i];
      if (m && Number(m.id) === numericId) { task = m; break; }
    }
  }
  if (!task && Array.isArray(allTasks)) {
    task = allTasks.find(function (x) { return x.id === numericId; }) || null;
  }
  return task;
}

// 严格规范 timer/start 返回的 session_id（fail closed）。
// 自由卡接受路径已归 owner（owner 内部作为唯一校验点）；这里保留同名的
// 纯校验实现，供 timer 域在 FE-5（#123）收敛前继续复用。
function normalizeTimerSessionId(raw) {
  if (typeof raw === 'boolean') return null;
  if (typeof raw === 'number') {
    if (!isFinite(raw)) return null;
    if (Math.floor(raw) !== raw) return null;      // 小数
    if (raw <= 0) return null;                     // 0 / 负数
    if (typeof Number.isSafeInteger === 'function' && !Number.isSafeInteger(raw)) return null;
    return raw;
  }
  if (typeof raw === 'string') {
    if (!/^[0-9]+$/.test(raw)) return null;        // 空串 / 非数字字符 / 小数 / 负号
    var parsed = Number(raw);
    if (!isFinite(parsed)) return null;
    if (Math.floor(parsed) !== parsed) return null;
    if (parsed <= 0) return null;
    if (typeof Number.isSafeInteger === 'function' && !Number.isSafeInteger(parsed)) return null;
    return parsed;
  }
  return null;                                     // missing / null / 对象 / 数组
}

// ============ 自由卡结束反馈（薄门面，M02-S02-G03 / FE-2 · #108）============
// 结束反馈的唯一实现在 `static/modules/free-card/index.js`。
// 合同要点（owner 唯一持有）：
// - 只作用于 **正式自由卡**（`normalizeCardType(task.task_type) === 'free'`）；
//   普通 / 微型 / 目标卡的完成、关怀与计时行为 **逐字不变**。
// - 用户 **主动结束** 时先问清楚（顺利 / 中断 / 实际活动 / 可选原因），
//   确认后才停止计时并写事件；**绝不** 替用户选「顺利」，
//   **绝不** 把「打开了表单」或「计时已停止」当作反馈已保存。
// - 中断绝不记为已完成；计时停止失败 → 保留现状、绝不写反馈。
// - 保存失败 → 保留表单内容、允许重试；取消 → 绝不谎报保存成功。

// 是否是正式自由卡（沿用既有卡型判定；唯一实现归 owner）。
function isFreeCardTask(task) {
  var owner = window.__freeCardOwner;
  if (owner && typeof owner.isFreeCardTask === 'function') {
    return owner.isFreeCardTask(task);
  }
  return !!task && normalizeCardType(task.task_type) === 'free';
}

// 在同一张卡片内展开「结束反馈」表单。
function openFreeCardEndForm(taskId) {
  var owner = window.__freeCardOwner;
  if (!owner) {
    toast('自由卡模块尚未就绪，请稍后重试', 'err');
    return;
  }
  return owner.openFreeCardEndForm(taskId);
}

// 取消结束反馈：取消 = 没有保存任何反馈。
function cancelFreeCardEndForm(taskId) {
  var owner = window.__freeCardOwner;
  if (!owner) return;
  return owner.cancelFreeCardEndForm(taskId);
}

// 提交结束反馈：先按用户选择停止计时，再写既有反馈事件。
function submitFreeCardEnd(taskId) {
  var owner = window.__freeCardOwner;
  if (!owner) {
    toast('自由卡模块尚未就绪，请稍后重试', 'err');
    return Promise.resolve();
  }
  return owner.submitFreeCardEnd(taskId);
}

// 保存成功 → 回到统一抽卡（清理本次卡片，清空抽卡状态）。
function returnToUnifiedGachaAfterFreeCard() {
  var result = document.getElementById('gachaResult');
  if (result) {
    result.innerHTML =
      '<div class="empty-state"><i class="fa-solid fa-circle-check" style="color:var(--green)"></i>' +
      '<p>已记录这次自由卡的反馈，可以继续抽卡了。</p></div>';
  }
  var owner = window.__gachaOwner;
  if (owner && typeof owner.resetCurrentCard === 'function') owner.resetCurrentCard();
  _currentDrawnTask = null;
  loadTasks();
  refreshGachaStats();
  updateDiscardPileVisual();
}

// ============ 开始任务（计时器）============
// Module-level caches used by startTask() so a card rendered via the
// multi/single/care/replace paths is startable even before /api/tasks
// populates allTasks (M1.3A). Safe to write from any draw path.
var _currentDrawnTask = null;
// Idempotency guard for the timer-start POST reentrancy (M1.3A).
var _pendingStartTaskId = null;

// 窄 setter（FE-2 / #108）：抽卡结果缓存仍归 classic 层（`startTask` /
// `findDrawnTask` 与计时 Dock 都读它），但写入方是 gacha owner。owner 不
// 通过 window 偷查私有变量，而是经 `app.entry.js` 注入这两个函数。
function _setCurrentDrawnTask(task) {
  _currentDrawnTask = (task && typeof task === 'object') ? task : null;
}

function _setMultiDrawResults(list) {
  multiDrawResults = Array.isArray(list) ? list : [];
}

async function startTask(taskId) {
  // Coerce taskId to a positive integer literal. The onclick= handler
  // already emits startTask(parseInt(task.id,10)), but hostile payloads
  // or programmatic callers could pass a non-numeric; we must NOT
  // let such a value reach the allTasks.find callback. (M1.3A)
  var numericId = (typeof taskId === 'number') ? taskId : parseInt(taskId, 10);
  if (!isFinite(numericId) || numericId <= 0) {
    toast('任务不存在', 'err');
    return;
  }
  // Drop a second immediate activation while the POST is pending.
  if (_pendingStartTaskId === numericId) return;
  _pendingStartTaskId = numericId;
  try {
  // 1) Prefer the active drawn card we just rendered (handles the
  //    race where allTasks hasn't loaded yet but the card is on
  //    screen via renderMultiResults → activateMultiCard → renderDrawnCard).
  var task = null;
  if (_currentDrawnTask && Number(_currentDrawnTask.id) === numericId) {
    task = _currentDrawnTask;
  } else if (Array.isArray(multiDrawResults) && multiDrawResults.length) {
    for (var i = 0; i < multiDrawResults.length; i += 1) {
      var m = multiDrawResults[i];
      if (m && Number(m.id) === numericId) { task = m; break; }
    }
  }
  // 2) Fall back to the loaded catalog (legacy / single-draw / care-draw
  //    after /api/tasks has loaded).
  if (!task && Array.isArray(allTasks)) {
    task = allTasks.find(function (x) { return x.id === numericId; }) || null;
  }
  if (!task) {
    toast('任务不存在', 'err');
    return;
  }
  if (!task.is_unlocked && task.is_unlocked !== undefined) {
    toast(prereqHint(task) || '任务被前置依赖阻塞', 'err');
    return;
  }
  // 开始/接受当前卡 → 本链结束。
  resetReplaceChain();

  // M02-S02-G01-W08：自由卡的"开始"必须先走 **接受流程**（填写活动 + 理由），
  // 绝不允许用行内 estimated_time 直接启动计时。普通/微型/目标卡保持原样。
  if (normalizeCardType(task.task_type) === 'free') {
    _pendingStartTaskId = null;
    openFreeCardAcceptForm(numericId);
    return;
  }

  // M1.3B: coerce task.estimated_time to a finite positive integer
  // before it is concatenated into the rightPanel innerHTML string
  // AND before it is sent to the timer-start request. A hostile or stale
  // value (string, NaN, <1, >480) must NOT reach the DOM, the URL,
  // or the API. This is the only XSS path in startTask.
  var rawEstimated = Number(task.estimated_time);
  var planned = (isFinite(rawEstimated) && Math.floor(rawEstimated) === rawEstimated
                 && rawEstimated >= 1 && rawEstimated <= 480)
                ? Math.floor(rawEstimated) : 30;
  var card = document.querySelector('.task-card.drawn-card[data-task-id="' + numericId + '"]');
  if (!card) { toast('请先抽一张卡牌', 'err'); return; }

  var rightPanel = card.querySelector('.drawn-card-right-panel');
  if (!rightPanel) return;

  rightPanel.innerHTML =
    '<div style="text-align:center;margin-bottom:8px">' +
    '<div style="font-size:.78rem;color:var(--text-secondary);margin-bottom:4px">执行中...</div>' +
    '<div class="card-timer-display" style="font-family:var(--font-heading);font-size:1.3rem;color:var(--gold);margin-bottom:6px">00:00</div>' +
    '<div style="font-size:.68rem;color:var(--text-muted)">计划 ' + planned + ' 分</div>' +
    '</div>' +
    '<button class="btn" onclick="pauseInlineTimer(' + numericId + ')" style="width:100%;margin-bottom:6px"><i class="fa-solid fa-pause"></i> 暂停</button>' +
    '<button class="btn pri" onclick="confirmComplete(' + numericId + ')" style="width:100%"><i class="fa-solid fa-check"></i> 确认完成任务</button>';

  try {
    // AR03-G08：计时启动统一经 ESM timer owner（唯一生命周期所有者）。
    // 普通任务路径 **不** 启用严格 session_id 校验（沿用既有语义）。
    var owner = await _getTimerOwner();
    await owner.startSession({
      taskId: numericId,
      plannedMinutes: planned,
      taskName: task.name
    });
    _refreshTimerViews();
    startInlineTimer(numericId);
    toast('计时已开始，加油！', 'suc');
  } catch (e) {
    toast(e.message || '启动计时失败', 'err');
    if (rightPanel) {
      rightPanel.innerHTML = '<button class="btn pri" onclick="startTask(' + numericId + ')" style="width:100%"><i class="fa-solid fa-play"></i> 开始任务</button>';
    }
  }
  } finally {
    _pendingStartTaskId = null;
  }
}

// 内嵌计时器更新
// AR03-G08：内嵌计时的句柄与唯一 session 归 ESM timer owner 所有；
// 这里只是 classic facade（卡内 DOM 的既有位置与文案保持不变）。
function startInlineTimer(taskId, startedAt, planned) {
  var owner = _timerOwner;
  if (!owner) {
    // owner 尚未就绪 → 异步取到后再启动（句柄始终在 owner 手里）。
    _getTimerOwner().then(function (o) {
      o.startInlineTimer(taskId);
    }).catch(function (e) {
      console.error('[timer] startInlineTimer', e);
    });
    return;
  }
  owner.startInlineTimer(taskId);
}

// 内嵌暂停
async function pauseInlineTimer(taskId) {
  var snap = _timerSnapshot();
  if (!snap.session || snap.session.task_id !== taskId) return;
  await toggleTimerDockPause();
  var card = document.querySelector('.task-card.drawn-card[data-task-id="' + taskId + '"]');
  if (!card) return;
  var rightPanel = card.querySelector('.drawn-card-right-panel');
  if (!rightPanel) return;
  var pauseBtn = rightPanel.querySelector('button[onclick*="pauseInlineTimer"]');
  if (pauseBtn) {
    pauseBtn.innerHTML = _timerSnapshot().paused
      ? '<i class="fa-solid fa-play"></i> 继续'
      : '<i class="fa-solid fa-pause"></i> 暂停';
  }
}

// 确认完成任务（需要先停止计时器）
// 合约（M1.3C）：
//   - 计时器停API失败时：保留现有timer-active状态，不完成、不弃牌、不重置；显示错误。
//   - API成功时：才清空dock，再走原有completeWithFeedback流程。
//   - 实际时长需考虑历史paused_seconds累积（暂停段已被服务端扣除并累加）。
async function confirmComplete(taskId) {
  // 先停止计时器
  var owner = null;
  try {
    owner = await _getTimerOwner();
  } catch (e) {
    toast('计时模块加载失败，任务未完成', 'err');
    return;
  }
  var snap = owner.getSnapshot();
  if (snap.session && snap.session.id) {
    // AR03-G08：实际分钟数由 owner 统一计算（暂停时用 pausedElapsedMs，
    // 运行时用 now-started + paused_seconds*1000，下限 1）。
    var actualMin = owner.getActualMinutes();
    try {
      await owner.completeSession({
        sessionId: snap.session.id,
        actualMinutes: actualMin,
        result: 'completed'
      });
    } catch (e) {
      // M1.3C：API失败 → 不重置dock、不调用completeWithFeedback、不标记任务完成；
      // 保留现有timer-active状态让用户能重试。
      toast(e.message || '停止计时失败，任务未完成', 'err');
      return;
    }
  }
  // API成功（或无计时器）→ 清理dock状态，走原有任务完成/弃牌流程
  owner.stopInlineTimer();
  _refreshTimerViews();
  await completeWithFeedback(taskId);
}

async function checkTaskTimerStatus(taskId) {
  try {
    var owner = await _getTimerOwner();
    var r = await owner.checkTaskTimerStatus(taskId);
    if (r && r.overdue) {
      toast(WARM_MESSAGES.timeout, 'inf');
    }
  } catch (e) { /* ignore */ }
}

// 换卡（理由表单 / 开关 A / 提交）—— **唯一实现** 在 gacha owner 内。
// 本节的同名函数只是无状态门面：模块未就绪时给出可见提示，绝不静默无响应。
// 历史合同（仍生效）：理由必须用户显式选择，绝不静默回落成 other；
// 只有换卡 **成功** 才推进换卡链并写 card_replaced/card_drawn/card_shown。
function showReplaceReason(taskId) {
  var owner = window.__gachaOwner;
  if (!owner) {
    toast('抽卡模块尚未就绪，请稍后重试', 'err');
    return;
  }
  return owner.showReplaceReason(taskId);
}

function readAllowRepeatReplaced() {
  var owner = window.__gachaOwner;
  if (owner) return owner.readAllowRepeatReplaced();
  var el = document.getElementById('rr_allow_repeat');
  return !!(el && el.checked);
}

function doReplace() {
  var owner = window.__gachaOwner;
  if (!owner) {
    toast('抽卡模块尚未就绪，请稍后重试', 'err');
    return Promise.resolve();
  }
  return owner.doReplace();
}

// ============ 完成任务（自动反馈）============
// opts.finishEarly = true 表示"提前完成"（计时器未到计划时间），用 event_type=finish_early 上报
async function completeWithFeedback(id, opts) {
  opts = opts || {};
  var finishEarly = !!opts.finishEarly;
  var task = allTasks.find(function (x) { return x.id === id; });
  if (task && !task.is_unlocked) {
    toast(prereqHint(task) || '任务被前置依赖阻塞', 'err');
    return;
  }

  var drawnCard = document.querySelector('.task-card.drawn-card[data-task-id="' + id + '"]');

  try {
    var r = await api('/api/tasks/' + id + '/complete', { method: 'POST' });
    if (r.unlocked_tasks && r.unlocked_tasks.length) {
      toast(WARM_MESSAGES.unlock + ': ' + r.unlocked_tasks.join('、'), 'suc');
    }

    if (drawnCard) {
      await flyCardToDiscard(drawnCard);
    }

    // 先将任务放入弃牌堆，再标记完成
    await api('/api/tasks/' + id + '/move-to-discard', { method: 'POST' });

    // M1.3D: 任务完成链路的最终环节改为询问用户真实感受。
    // 不再隐式 POST 硬编码的 energy/mood 值；改由 submitFeedback/cancelFeedback
    // 在用户明确操作后再调用 /api/tasks/<id>/feedback。完成清理
    // （loadTasks/refreshGachaStats/updateDiscardPileVisual/dock 重置）
    // 在 feedback 关闭后再做，保证与原有"任务已完成+弃牌"语义一致。
    loadTasks();
    refreshGachaStats();
    updateDiscardPileVisual();
    // AR03-G08：清空唯一计时状态（owner 持有），并同步两处计时 UI。
    if (_timerOwner) {
      _timerOwner.clear();
      _timerOwner.stopInlineTimer();
    }
    _refreshTimerViews();

    // 把后续切换交给 focus 关怀；用户取消/提交后再走 care modal。
    openFeedbackModalForTask(id, task ? task.category : null, finishEarly);
  } catch (e) {
    toast(e.message || '完成失败', 'err');
  }
}

// ============ 反馈表单（modal）============
// 仅当用户主动 确认 才会 POST /api/tasks/<id>/feedback；取消则零网络。
// 提交失败时停留在 modal 上、允许重试；不静默关闭。
var _pendingFeedbackSubmit = null;  // reentrancy guard: 当前正在 POST 的 taskId
function openFeedbackModalForTask(taskId, category, finishEarly) {
  // 把上下文记下，供 submitFeedback / cancelFeedback 后续恢复 care modal
  _feedbackContext = {
    taskId: taskId,
    category: category || null,
    finishEarly: !!finishEarly
  };
  // 预填表字段
  var idEl = document.getElementById('fbTaskId');
  if (idEl) idEl.value = String(taskId);
  var energyEl = document.getElementById('fbEnergy');
  if (energyEl) energyEl.value = '5';
  var energyVal = document.getElementById('fbEnergyVal');
  if (energyVal) energyVal.textContent = '5';
  // 默认心情复位为 3（"满意"），并清除旧 .sel 标记
  _feedbackMood = 3;
  document.querySelectorAll('.feedback-emoji button').forEach(function (b) {
    b.classList.remove('sel');
    if (b.getAttribute('data-mood') === '3') b.classList.add('sel');
  });
  // 完成早退时不强制改值；保留用户原输入。无需清理额外字段。
  _pendingFeedbackSubmit = null;  // 进入模态时清掉旧锁
  showModal('feedbackModal');
}

var _feedbackContext = null;

function transitionToCareModal() {
  var ctx = _feedbackContext;
  _feedbackContext = null;
  _pendingFeedbackSubmit = null;
  if (!ctx) return;
  showCareModal(ctx.taskId, ctx.category);
}

function submitFeedback() {
  var ctx = _feedbackContext;
  if (!ctx) {
    closeModal('feedbackModal');
    return;
  }
  var taskId = ctx.taskId;
  // reentrancy: 阻止快速重复点击造成并发 POST
  if (_pendingFeedbackSubmit === taskId) return;
  var energyEl = document.getElementById('fbEnergy');
  var energy = parseInt(energyEl ? energyEl.value : '5', 10);
  if (!isFinite(energy) || energy < 1 || energy > 10) energy = 5;
  var mood = _feedbackMood;
  if (!isFinite(mood) || mood < 1 || mood > 5) mood = 3;
  var body = { energy_after: energy, mood_after: mood };
  if (ctx.finishEarly) body.event_type = 'finish_early';

  _pendingFeedbackSubmit = taskId;
  // 不先关闭 modal —— 失败时要停留以供重试
  api('/api/tasks/' + taskId + '/feedback', {
    method: 'POST',
    body: JSON.stringify(body)
  }).then(function () {
    closeModal('feedbackModal');
    document.getElementById('gachaResult').innerHTML =
      '<div class="empty-state"><i class="fa-solid fa-circle-check" style="color:var(--green)"></i><p>太棒了，继续加油！</p></div>';
    refreshGachaStats();
    transitionToCareModal();
  }).catch(function (e) {
    _pendingFeedbackSubmit = null;  // 解锁，允许用户重新点确认
    toast((e && e.message) || '反馈提交失败，请重试', 'err');
    // 模态保持打开，不清空用户输入
  });
}

function cancelFeedback() {
  closeModal('feedbackModal');
  // 取消 = 不上报；直接走 care modal 以保持原"任务完成关怀"语义
  transitionToCareModal();
}

// ============ 任务完成关怀问询 ============
var _careContext = null;

var CARE_ENCOURAGES = [
  '太棒了！又完成了一项挑战！',
  '坚持就是胜利，你真棒！',
  '今天的你比昨天更优秀！',
  '小步快跑，大目标在前方等你！',
  '完成就是进步，继续加油！'
];

var CARE_CATEGORY_LABELS = { study: '学习', exercise: '运动', work: '工作', life: '生活', other: '其他' };

function showCareModal(taskId, category) {
  _careContext = { taskId: taskId, category: category };
  var encText = CARE_ENCOURAGES[Math.floor(Math.random() * CARE_ENCOURAGES.length)];
  document.getElementById('careEncourage').textContent = encText;
  var catLabel = category ? (CARE_CATEGORY_LABELS[category] || category) : '当前';
  document.getElementById('careTaskInfo').textContent = '当前科目：' + catLabel;
  document.getElementById('gachaResult').innerHTML = '';
  showModal('careModal');
}

function careSameCategory() {
  var cat = _careContext ? _careContext.category : null;
  closeModal('careModal');
  _careContext = null;
  if (!cat) {
    toast('无科目信息，将继续抽卡', 'inf');
  }
  drawGachaWithCategory(cat, null);
}

function careSwitchCategory() {
  var cat = _careContext ? _careContext.category : null;
  closeModal('careModal');
  _careContext = null;
  drawGachaWithCategory(null, cat);
}

function careRest() {
  closeModal('careModal');
  _careContext = null;
  document.getElementById('gachaResult').innerHTML =
    '<div class="empty-state"><i class="fa-solid fa-circle-check" style="color:var(--gold)"></i><p>休息也是一种进步，好好放松！</p></div>';
}

// 关怀抽卡（同科 / 换口味）—— **唯一实现** 在 gacha owner 内。
function drawGachaWithCategory(includeCategory, excludeCategory) {
  var owner = window.__gachaOwner;
  if (!owner) {
    toast('抽卡模块尚未就绪，请稍后重试', 'err');
    return Promise.resolve();
  }
  return owner.drawGachaWithCategory(includeCategory, excludeCategory);
}

// 将卡牌飞向弃牌堆
async function flyCardToDiscard(cardEl) {
  if (!cardEl) return;
  var pile = document.getElementById('discardPile');
  var flyLayer = document.getElementById('cardFlyLayer');
  if (!pile || !flyLayer) return;

  var cardRect = cardEl.getBoundingClientRect();
  var pileRect = pile.getBoundingClientRect();

  var flying = document.createElement('div');
  flying.className = 'flying-card';
  flying.style.left = cardRect.left + 'px';
  flying.style.top = cardRect.top + 'px';
  flying.style.width = cardRect.width + 'px';
  flying.style.height = cardRect.height + 'px';
  flying.style.opacity = '1';
  flying.style.transition = 'none';
  flyLayer.appendChild(flying);

  cardEl.style.opacity = '0';

  await new Promise(function (resolve) { requestAnimationFrame(resolve); });

  var tx = pileRect.left + pileRect.width / 2 - cardRect.width / 2;
  var ty = pileRect.top + pileRect.height / 2 - cardRect.height / 2;

  flying.style.transition = 'all 0.7s cubic-bezier(0.4, 0, 0.2, 1)';
  flying.style.left = tx + 'px';
  flying.style.top = ty + 'px';
  flying.style.transform = 'scale(0.6) rotate(8deg)';
  flying.style.opacity = '0.35';
  flying.style.filter = 'grayscale(0.6) brightness(0.7)';

  await new Promise(function (resolve) { setTimeout(resolve, 720); });
  flying.remove();
}

function setMood(v, el) {
  _feedbackMood = v;
  document.querySelectorAll('.feedback-emoji button').forEach(function (b) { b.classList.remove('sel'); });
  el.classList.add('sel');
}

// submitFeedback / cancelFeedback 由 openFeedbackModalForTask 上方
// （M1.3D 区域）的版本提供；这里不再重复定义以免覆盖重入守卫。

async function handleSkip(id) {
  resetReplaceChain();
  var ctx = getTaskFeedbackContext(id);
  ctx.completionStatus = 'skipped';
  await promptTaskFeedback('skip', ctx);
  try {
    var r = await api('/api/tasks/' + id + '/skip', { method: 'POST' });
    await playCardAnim(id, 'is-skipping');
    document.getElementById('gachaResult').innerHTML =
      '<div class="empty-state"><i class="fa-solid fa-forward"></i><p>' + WARM_MESSAGES.skipped + '</p></div>';
    if (r.unlocked_tasks && r.unlocked_tasks.length) toast(WARM_MESSAGES.unlock + ': ' + r.unlocked_tasks.join('、'), 'suc');
    refreshGachaStats();
    loadTasks();
  } catch (e) {
    toast(e.message || '跳过失败', 'err');
  }
}

async function handleRefuse(id) {
  resetReplaceChain();
  var ctx = getTaskFeedbackContext(id);
  ctx.completionStatus = 'refused';
  await promptTaskFeedback('skip', ctx);
  try {
    await api('/api/tasks/' + id + '/refuse', { method: 'POST' });
    await playCardAnim(id, 'is-refusing');
    document.getElementById('gachaResult').innerHTML =
      '<div class="empty-state"><i class="fa-solid fa-xmark"></i><p>' + WARM_MESSAGES.refused + '</p></div>';
    refreshGachaStats();
  } catch (e) {
    toast(e.message || '拒绝失败', 'err');
  }
}

async function refreshGachaStats() {
  try {
    var m = await import('/static/modules/gacha/presentation.js');
    await m.refreshGachaStats(api);
  } catch (e) { /* 统计失败不阻塞 */ }
}

// ============ 弃牌堆视觉 ============
async function updateDiscardPileVisual() {
  try {
    var m = await import('/static/modules/gacha/presentation.js');
    await m.updateDiscardPileVisual(api);
  } catch (e) { /* ignore */ }
}

// ============ 卡牌大小滑块 ============
(function () {
  var saved = localStorage.getItem('cardScale');
  if (saved) {
    document.documentElement.style.setProperty('--card-scale', saved / 100);
    var slider = document.getElementById('cardSizeRange');
    if (slider) slider.value = saved;
  }
})();
document.getElementById('cardSizeRange').addEventListener('input', function () {
  var v = this.value / 100;
  document.documentElement.style.setProperty('--card-scale', v);
  localStorage.setItem('cardScale', this.value);
});

// ============ TASKS ============
var allTasks = [], allTags = [], selectedTagFilter = null;

async function loadTasks() {
  try {
    allTasks = await api('/api/tasks?unlocked_only=false');
    renderTasks();
    populateTimerTaskSelect();
  } catch (e) {
    toast('加载任务失败: ' + (e.message || ''), 'err');
  }
}

async function loadTags() {
  try {
    allTags = await api('/api/tags');
    var bar = document.getElementById('tagsBar');
    bar.innerHTML = allTags.map(function (t) {
      return '<span class="badge ' + (selectedTagFilter === t.id ? 'bg-gold' : 'bg-blue') +
        '" onclick="filterByTag(' + escapeHtml(String(t.id)) + ')">' + escapeHtml(t.name) + ' (' + escapeHtml(String(t.task_count)) + ')</span>';
    }).join('');
    if (selectedTagFilter) {
      bar.innerHTML += '<span class="badge bg-red" onclick="filterByTag(null)">清除</span>';
    }
  } catch (e) { /* ignore */ }
}

function filterByTag(id) {
  selectedTagFilter = id;
  loadTags();
  renderTasks();
}

function renderTasks() {
  if (window._renderLock) { window._renderPending = true; return; }
  window._renderLock = true;
  if (!allTasks) { window._renderLock = false; return; }
  var search = document.getElementById('taskSearch').value.toLowerCase();
  var filter = document.getElementById('taskFilter').value;
  var tasks = allTasks;
  if (search) tasks = tasks.filter(function (t) { return (t.name || '').toLowerCase().indexOf(search) >= 0; });
  if (filter === 'unlocked') tasks = tasks.filter(function (t) { return !t.completed && t.is_unlocked !== false; });
  if (filter === 'all') { /* no extra filter */ }
  if (filter === 'daily') tasks = tasks.filter(function (t) { return t.repeat_type === 'daily'; });
  if (filter === 'weekly') tasks = tasks.filter(function (t) { return t.repeat_type === 'weekly'; });
  if (filter === 'urgent') {
    tasks = tasks.filter(function (t) {
      return t.deadline && (new Date(t.deadline) - new Date()) / 86400000 < 3;
    });
  }
  if (selectedTagFilter) {
    tasks = tasks.filter(function (t) {
      return t.tags && allTags.find(function (at) {
        return at.id === selectedTagFilter && t.tags.indexOf(at.name) >= 0;
      });
    });
  }
  var grid = document.getElementById('taskGrid');
  if (tasks.length === 0) {
    grid.innerHTML = '<div class="empty-state"><i class="fa-solid fa-inbox"></i><p>没有匹配的任务</p></div>';
    window._renderLock = false;
    return;
  }
  var html = '', batch = '';
  for (var i = 0; i < tasks.length; i++) {
    var t = tasks[i];
    var statusIcons = [];
    if (t.completed) statusIcons.push('<span class="badge bg-green">已完成</span>');
    if (t.in_discard_pile) statusIcons.push('<span class="badge bg-red">弃牌堆</span>');
    if (!t.is_unlocked) statusIcons.push('<span class="badge bg-purple">阻塞</span>');
    var hint = prereqHint(t);
    var blockedNote = hint ? '<div class="card-meta mt8" style="color:var(--purple)">' + hint + '</div>' : '';
    var canAct = t.is_unlocked !== false && !t.completed;
    var actions =
      '<button class="btn sm" onclick="openTaskEdit(' + t.id + ')"><i class="fa-solid fa-pen"></i> 编辑</button>' +
      (canAct ? '<button class="btn pri sm" onclick="completeWithFeedback(' + t.id + ')"><i class="fa-solid fa-check"></i> 完成</button>' : '') +
      (canAct ? '<button class="btn sm" onclick="taskSkip(' + t.id + ')"><i class="fa-solid fa-forward"></i> 跳过</button>' : '') +
      (canAct ? '<button class="btn sm" onclick="taskRefuse(' + t.id + ')"><i class="fa-solid fa-xmark"></i> 拒绝</button>' : '') +
      (!t.in_discard_pile && !t.completed ? '<button class="btn sm" onclick="moveToDiscard(' + t.id + ')"><i class="fa-solid fa-box-archive"></i> 弃牌</button>' : '') +
      '<button class="btn danger sm" onclick="deleteTask(' + t.id + ')"><i class="fa-solid fa-trash"></i> 删除</button>';
    batch += buildTaskCardHtml(t, {
      statusHtml: statusIcons.join(''),
      blockedNote: blockedNote,
      actionsHtml: actions
    });
    if (batch.length > 8000) { html += batch; batch = ''; }
  }
  grid.innerHTML = html + batch;
  window._renderLock = false;
  if (window._renderPending) { window._renderPending = false; renderTasks(); }
}

async function taskSkip(id) {
  var ctx = getTaskFeedbackContext(id);
  ctx.completionStatus = 'skipped';
  await promptTaskFeedback('skip', ctx);
  try {
    var r = await api('/api/tasks/' + id + '/skip', { method: 'POST' });
    await playCardAnim(id, 'is-skipping');
    toast('已跳过', 'suc');
    if (r.unlocked_tasks && r.unlocked_tasks.length) toast(WARM_MESSAGES.unlock + ': ' + r.unlocked_tasks.join('、'), 'suc');
    loadTasks();
  } catch (e) {
    toast(e.message || '跳过失败', 'err');
  }
}

async function taskRefuse(id) {
  var ctx = getTaskFeedbackContext(id);
  ctx.completionStatus = 'refused';
  await promptTaskFeedback('skip', ctx);
  try {
    await api('/api/tasks/' + id + '/refuse', { method: 'POST' });
    await playCardAnim(id, 'is-refusing');
    toast('已记录', 'inf');
    loadTasks();
  } catch (e) {
    toast(e.message || '拒绝失败', 'err');
  }
}

// AR03-G15-G05（W22 / G15.4）：手动弃牌的全局 facade ——
// 业务编排的**唯一权威**是 Task Lifecycle Owner
// （static/modules/tasks/lifecycle.js）。
// 本文件**不再**持有弃牌的端点、动画类名、提示文案或刷新序列。
async function moveToDiscard(id) {
  var owner = window.__taskLifecycleOwner;
  if (!owner) {
    toast('任务模块未就绪，请稍后重试', 'err');
    return;
  }
  return owner.moveToDiscard(id);
}

var REPEAT_LABELS = { none: '单次', daily: '每日', weekly: '每周', accumulation: '积累' };

function formatDiscardTime(iso) {
  if (!iso) return '-';
  try {
    var d = new Date(iso);
    if (isNaN(d.getTime())) return iso.slice(0, 16).replace('T', ' ');
    return d.toLocaleString('zh-CN', { hour12: false });
  } catch (e) {
    return iso.slice(0, 16);
  }
}

function discardTaskStatus(t) {
  if (t.completed) return '已完成';
  if (t.in_discard_pile) return '弃牌堆';
  if (t.is_unlocked === false) return '阻塞';
  return '可用';
}

async function openDiscardPileModal() {
  showModal('discardPileModal');
  loadDiscardPileList();
}

// AR03-G15-G05（W22 / G15.4）：弃牌列表的 **DOM 渲染适配器** ——
// owner 只负责「取数据 + 判空 + 处理错误」，DOM 一律经这四个适配器呈现。
// 四个适配器都是 **必要依赖**：任一缺失 → owner 在 GET **之前** fail closed
// （零 GET、零渲染）。

// 加载态：返回 false 表示容器不存在 → owner 同样不发请求。
function renderDiscardPileLoading() {
  var wrap = document.getElementById('discardPileList');
  if (!wrap) return false;
  wrap.innerHTML = '<p style="color:var(--text-muted);font-size:.85rem">加载中...</p>';
  return true;
}

// 空态。
function renderDiscardPileEmpty() {
  var wrap = document.getElementById('discardPileList');
  if (!wrap) return;
  wrap.innerHTML = '<div class="empty-state" style="padding:16px"><i class="fa-solid fa-inbox"></i><p>暂无弃牌任务</p></div>';
}

// 列表态。
function renderDiscardPileItems(items) {
  var wrap = document.getElementById('discardPileList');
  if (!wrap) return;
  wrap.innerHTML = items.map(function (t) {
    var tags = (t.tags || []).map(function (x) {
      return '<span class="badge bg-gold">' + String(x).replace(/</g, '&lt;') + '</span>';
    }).join(' ');
    var repeat = REPEAT_LABELS[t.repeat_type] || t.repeat_type || '-';
    var safeName = String(t.name || '').replace(/</g, '&lt;').replace(/"/g, '&quot;');
    return '<div class="activity-row discard-row" data-id="' + t.id + '">' +
      '<div style="flex:1;min-width:0">' +
      '<div><strong>#' + t.id + '</strong> ' + safeName +
      ' <span class="badge bg-red" style="font-size:.75rem">' + discardTaskStatus(t) + '</span></div>' +
      '<div style="color:var(--text-muted);font-size:.8rem;margin-top:4px">' +
      repeat + ' · ' + formatDiscardTime(t.last_completed_at || t.updated_at) + '</div>' +
      (tags ? '<div class="flex gap8 wrap mt4">' + tags + '</div>' : '') +
      '</div>' +
      '<button type="button" class="btn pri sm discard-restore-btn" data-id="' + t.id + '" data-name="' + safeName + '">' +
      '<i class="fa-solid fa-rotate-left"></i> 恢复</button></div>';
  }).join('');
  wrap.querySelectorAll('.discard-restore-btn').forEach(function (btn) {
    btn.addEventListener('click', function () {
      restoreFromDiscard(parseInt(btn.getAttribute('data-id'), 10), btn.getAttribute('data-name'));
    });
  });
}

// 错误态。
function renderDiscardPileError() {
  var wrap = document.getElementById('discardPileList');
  if (!wrap) return;
  wrap.innerHTML = '<p style="color:var(--text-muted)">弃牌堆加载失败</p>';
}

// 恢复确认适配器：classic 层持有确认框文案与 confirm 交互。
function confirmDiscardRestore(id, name) {
  return confirm('确定将「' + (name || ('#' + id)) + '」从弃牌堆恢复？');
}

// 弃牌提示文案（WARM_MESSAGES.discarded 的唯一来源）。
function getDiscardPileMessage() {
  return WARM_MESSAGES.discarded;
}

// AR03-G15-G05（W22 / G15.4）：弃牌列表的全局 facade ——
// 业务编排的**唯一权威**是 Task Lifecycle Owner。
async function loadDiscardPileList() {
  var owner = window.__taskLifecycleOwner;
  if (!owner) {
    toast('任务模块未就绪，请稍后重试', 'err');
    return;
  }
  return owner.loadDiscardPileList();
}

// AR03-G15-G05（W22 / G15.4）：手动恢复的全局 facade ——
// 业务编排的**唯一权威**是 Task Lifecycle Owner。
async function restoreFromDiscard(id, name) {
  var owner = window.__taskLifecycleOwner;
  if (!owner) {
    toast('任务模块未就绪，请稍后重试', 'err');
    return;
  }
  return owner.restoreFromDiscard(id, name);
}

function closeDiscardPileModal() {
  closeModal('discardPileModal');
}

// ============ TASK EDITOR (AR03-G13) ============
// 任务编辑器模态框（#taskModal）的**全部业务实现**与**唯一状态**
// （原始卡类型 / 当前标签数组 / 当前依赖选择数组）已迁至
// static/modules/tasks/editor.js（真实生产 ESM owner）。
// 此处**不再**保留任何影子实现；既有同步入口名
// （openTaskEdit / buildDepList / addTagChip / saveTask /
//   deleteCurrentTask）由 static/app.entry.js 在模块入口阶段**同步**
// 绑定到 window，src/index.html 的 inline handler 无需改动。
//
// 仍由 classic 层持有（owner **注入调用**，不复制）：
//   normalizeCardType —— 唯一实现（展示侧归一）；
//   allTasks / allTags —— 唯一任务 / 标签数据来源；
//   loadTasks / loadTags —— 唯一任务数据加载；
//   deleteTask —— 唯一任务删除（含 dependents 确认）。

async function deleteTask(id) {
  var msg = '确认删除该任务？';
  try {
    var info = await api('/api/tasks/' + id + '/dependents');
    if (info.count > 0) {
      var names = info.dependents.map(function (d) { return d.name; }).join('、');
      msg = '该任务被 ' + info.count + ' 个任务依赖（' + names + '）。删除后将自动清理依赖，是否继续？';
    }
  } catch (e) { /* 继续默认确认 */ }
  if (!confirm(msg)) return;
  try {
    var r = await api('/api/tasks/' + id, { method: 'DELETE' });
    if (r.dependents_cleaned && r.dependents_cleaned.length) {
      toast('已清理 ' + r.dependents_cleaned.length + ' 个下游依赖', 'inf');
    }
    loadTasks();
    toast('已删除', 'suc');
  } catch (e) {
    toast(e.message || '删除失败', 'err');
  }
}

// deleteCurrentTask 已迁至 static/modules/tasks/editor.js（ESM owner）。

async function openBatchTags() {
  toast('选择任务后点击编辑，在标签栏中添加标签即可', 'inf');
}

async function openDepGraph() {
  try {
    var r = await api('/api/dependencies');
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
    var m = document.createElement('div');
    m.className = 'modal-overlay';
    m.innerHTML = '<div class="modal" style="max-width:800px"><h2>依赖关系图</h2>' + view +
      '<div class="modal-actions"><button class="btn" id="depGraphClose">关闭</button></div></div>';
    document.body.appendChild(m);
    m.querySelector('#depGraphClose').addEventListener('click', function () { m.remove(); });
    m.addEventListener('click', function (ev) { if (ev.target === m) m.remove(); });
  } catch (e) {
    toast(e.message || '加载失败', 'err');
  }
}

// ============ SCHEDULE ============
// AR03-G12:「日程」页的**全部日程业务实现与唯一业务状态**
// （schedDate / slots / weeklyData / dailyData）已迁至
// static/modules/schedule/index.js（真实生产 ESM owner）。
// 此处**只**保留最薄 classic facade：
//   - 唯一共享的 ESM import promise（并发调用不会重复加载；加载失败清缓存重试）；
//   - 依赖注入 api / toast / showModal / closeModal：ESM 侧不新建独立
//     client、不引入全局 Store 或事件总线、不新建缓存 / 重试层；
//   - 旧函数名全部保留（renderSchedule / shiftDate / openActivityMgr /
//     closeActivityMgr / addActivity），src/index.html 的 inline onclick
//     （shiftDate / openActivityMgr）、app.js 内的 addEventListener 调用点
//     与导航 / INIT 调用点无需改动；
//   - classic 层**不再**持有第二份日程业务实现，也不直连日程接口。
var _scheduleOwnerPromise = null;
var _scheduleOwner = null;

function _loadScheduleOwner() {
  if (!_scheduleOwnerPromise) {
    _scheduleOwnerPromise = import('/static/modules/schedule/index.js')
      .then(function (m) {
        _scheduleOwner = m.createScheduleOwner({
          api: api,
          toast: toast,
          showModal: showModal,
          closeModal: closeModal
        });
        return _scheduleOwner;
      })
      .catch(function (err) {
        _scheduleOwnerPromise = null;
        throw err;
      });
  }
  return _scheduleOwnerPromise;
}

function _scheduleCall(method, args) {
  return _loadScheduleOwner().then(function (owner) {
    return owner[method].apply(owner, args || []);
  }).catch(function (err) {
    console.error('[schedule] ' + method, err);
  });
}

function renderSchedule() {
  return _scheduleCall('renderSchedule');
}

function shiftDate(d) {
  return _scheduleCall('shiftDate', [d]);
}

function openActivityMgr() {
  return _scheduleCall('openActivityMgr');
}

function closeActivityMgr() {
  return _scheduleCall('closeActivityMgr');
}

function addActivity() {
  return _scheduleCall('addActivity');
}

// ============ KNOWLEDGE ============
// AR03-G06:「知识库」页的真实知识浏览业务实现与**唯一会话状态**
// （currentNotePath / 分类笔记缓存 / 当前分类）已迁至
// static/modules/knowledge/index.js（真实生产 ESM owner）。
// 此处**只**保留最薄 classic facade：
//   - 唯一共享的 ESM import promise（并发调用不会重复加载；加载失败清缓存重试）；
//   - 依赖注入 api / toast / mdToHtml / escapeHtml：ESM 侧不新建独立
//     client、不读真实 filesystem、不引入全局 Store 或事件总线；
//   - 旧函数名全部保留，src/index.html 的 inline onclick
//     （openCurrentInObsidian）与 app.js 内的调用点无需改动。
// mdToHtml 仍是 classic 层唯一的**同步** Markdown 呈现 helper（依赖页面既有
// marked 全局与其正则 fallback），仅作为依赖注入交给 ESM owner 使用，
// 本模块不复制实现、也不改成 async facade。
var _knowledgeOwnerPromise = null;
var _knowledgeOwner = null;

function _loadKnowledgeOwner() {
  if (!_knowledgeOwnerPromise) {
    _knowledgeOwnerPromise = import('/static/modules/knowledge/index.js')
      .then(function (m) {
        _knowledgeOwner = m.createKnowledgeOwner({
          api: api,
          toast: toast,
          mdToHtml: mdToHtml,
          escapeHtml: escapeHtml
        });
        return _knowledgeOwner;
      })
      .catch(function (err) {
        _knowledgeOwnerPromise = null;
        throw err;
      });
  }
  return _knowledgeOwnerPromise;
}

function _knowledgeCall(method, args) {
  return _loadKnowledgeOwner().then(function (owner) {
    return owner[method].apply(owner, args || []);
  }).catch(function (err) {
    console.error('[knowledge] ' + method, err);
  });
}

async function loadCategories() {
  await _knowledgeCall('loadCategories');
}

async function loadCategoryNotes(catId, catName) {
  await _knowledgeCall('loadCategoryNotes', [catId, catName]);
}

async function loadNote(path) {
  await _knowledgeCall('loadNote', [path]);
}

// P3-Bug-C: 使用 marked.js 解析 Markdown（支持代码块、表格、删除线等）
function mdToHtml(md) {
  if (!md) return '';
  // 配置 marked 选项
  if (typeof marked !== 'undefined') {
    marked.setOptions({
      breaks: true,      // GFM 换行符
      gfm: true,        // 启用 GFM（表格、删除线等）
      headerIds: false, // 不生成 header id（避免冲突）
      mangle: false     // 不转义内容
    });
    try {
      return marked.parse(md);
    } catch (e) {
      console.warn('marked.js 解析失败，回退到正则:', e);
    }
  }
  // 备用正则解析（仅基础功能）
  var h = md.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/^### (.+)$/gm, '<h3>$1</h3>')
    .replace(/^## (.+)$/gm, '<h2>$1</h2>')
    .replace(/^# (.+)$/gm, '<h1>$1</h1>')
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/\*(.+?)\*/g, '<em>$1</em>')
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\[([^\]]+)\]\(([^)]+)\)/g, '<a href="$2" target="_blank">$1</a>')
    .replace(/^\- (.+)$/gm, '<li>$1</li>')
    .replace(/(<li>.*<\/li>\n?)+/g, function (m) { return '<ul>' + m + '</ul>'; })
    .replace(/\n{2,}/g, '</p><p>');
  return '<p>' + h + '</p>';
}

function openNoteFromCard(filePath) {
  return _knowledgeCall('openNoteFromCard', [filePath]);
}

function openCurrentInObsidian() {
  return _knowledgeCall('openCurrentInObsidian');
}

// ============ CONFIG ============
// AR03-G11：「设置」页「系统配置」表单的**全部业务实现**已迁至
// static/modules/config/index.js（真实生产 ESM owner）。
// 此处**只**保留最薄 classic facade：
//   - 唯一共享的 ESM import promise（并发调用不会重复加载；加载失败清缓存重试）；
//   - 依赖注入 api / toast / refreshAgentReadonlyHint：ESM 侧不新建独立
//     client、不引入全局 Store 或事件总线、不新建缓存 / 重试层；
//   - refreshAgentReadonlyHint 仍是 Agent 只读 owner 的既有 facade（唯一实现
//     在 static/modules/agent-readonly/index.js），config owner **只调用**它，
//     不复制第二份提示逻辑；
//   - 旧函数名 loadConfigForm / saveConfigForm 全部保留，src/index.html 的经典
//     inline onclick 与 app.js 内的导航调用点无需改动。
var _configOwnerPromise = null;
var _configOwner = null;

function _loadConfigOwner() {
  if (!_configOwnerPromise) {
    _configOwnerPromise = import('/static/modules/config/index.js')
      .then(function (m) {
        _configOwner = m.createConfigOwner({
          api: api,
          toast: toast,
          refreshAgentReadonlyHint: refreshAgentReadonlyHint
        });
        return _configOwner;
      })
      .catch(function (err) {
        _configOwnerPromise = null;
        throw err;
      });
  }
  return _configOwnerPromise;
}

function _configCall(method, args) {
  return _loadConfigOwner().then(function (owner) {
    return owner[method].apply(owner, args || []);
  }).catch(function (err) {
    console.error('[config] ' + method, err);
  });
}

function loadConfigForm() {
  return _configCall('loadConfigForm');
}

function saveConfigForm() {
  return _configCall('saveConfigForm');
}

// ============ AGENT READONLY (P1-6) ============
// AR03-G07：「设置」页 Agent 只读浏览面板的**全部业务实现与唯一会话状态**
// （agentRoList / agentRawSubdir / agentVaultSubject）已迁至
// static/modules/agent-readonly/index.js（真实生产 ESM owner）。
// 此处**只**保留最薄 classic facade：
//   - 唯一共享的 ESM import promise（并发调用不会重复加载；加载失败清缓存重试）；
//   - 依赖注入 api / toast / showModal / closeModal / escapeHtml：ESM 侧不新建
//     独立 client、不读真实 filesystem、不引入全局 Store 或事件总线；
//   - refreshAgentReadonlyHint 是**唯一实现**（CONFIG 表单提示与面板横幅共用
//     同一份 ESM 实现），classic 层不复制第二份文案逻辑；
//   - 旧函数名全部保留，app.js 内的 addEventListener 调用点无需改动。
var _agentRoOwnerPromise = null;
var _agentRoOwner = null;

function _loadAgentRoOwner() {
  if (!_agentRoOwnerPromise) {
    _agentRoOwnerPromise = import('/static/modules/agent-readonly/index.js')
      .then(function (m) {
        _agentRoOwner = m.createAgentReadonlyOwner({
          api: api,
          toast: toast,
          showModal: showModal,
          closeModal: closeModal,
          escapeHtml: escapeHtml
        });
        return _agentRoOwner;
      })
      .catch(function (err) {
        _agentRoOwnerPromise = null;
        throw err;
      });
  }
  return _agentRoOwnerPromise;
}

function _agentRoCall(method, args) {
  return _loadAgentRoOwner().then(function (owner) {
    return owner[method].apply(owner, args || []);
  }).catch(function (err) {
    console.error('[agent-readonly] ' + method, err);
  });
}

// CONFIG 表单提示与 Agent 面板横幅共用 ESM owner 的**唯一**实现。
function refreshAgentReadonlyHint(cfg) {
  return _agentRoCall('refreshHint', [cfg]);
}

async function openAgentReadonlyModal() {
  return _agentRoCall('openModal');
}

function closeAgentReadonlyModal() {
  return _agentRoCall('closeModal');
}

function switchAgentTab(tab) {
  return _agentRoCall('switchTab', [tab]);
}

async function loadAgentRoList() {
  return _agentRoCall('loadAgentList');
}

async function selectAgentReadonly(id, el) {
  return _agentRoCall('selectAgent', [id, el]);
}

async function loadAgentRawList(subdir) {
  return _agentRoCall('loadRawList', [subdir]);
}

async function loadAgentRawContent(path) {
  return _agentRoCall('loadRawContent', [path]);
}

async function loadAgentVaultList(subject) {
  return _agentRoCall('loadVaultList', [subject]);
}

async function loadAgentVaultContent(path) {
  return _agentRoCall('loadVaultContent', [path]);
}

// ============ PROMPTS ============
// AR03-G05:「设置」页提示词文件浏览器（#promptPanel）的**全部业务实现与唯一
// 会话状态**已迁至 static/modules/prompts/index.js（真实生产 ESM owner）。
// 此处**只**保留最薄 classic facade：
//   - 唯一共享的 ESM import promise（并发调用不会重复加载；加载失败清缓存重试）；
//   - 依赖注入 api / toast / showModal / closeModal / escapeHtml：ESM 侧不新建
//     独立 client、不读真实 filesystem、不引入全局事件总线；
//   - 最小代际（generation）防过期：列表与正文请求各领一个号，旧一代响应到达后
//     不再写 DOM（较新的用户选择获胜）；
//   - 旧函数名全部保留，src/index.html 的经典 onclick 与 app.js 内的
//     addEventListener 调用点无需改动。
// promptFiles / promptCurrentContent / promptOriginalContent / promptSelectedName /
// promptEditMode / 待保存内容由 ESM owner 持有**唯一一份**，classic 层不镜像。
var _promptsOwnerPromise = null;
var _promptsOwner = null;
var _promptsListGeneration = 0;
var _promptsContentGeneration = 0;

function _loadPromptsOwner() {
  if (!_promptsOwnerPromise) {
    _promptsOwnerPromise = import('/static/modules/prompts/index.js')
      .then(function (m) {
        _promptsOwner = m.createPromptsOwner({
          api: api,
          toast: toast,
          showModal: showModal,
          closeModal: closeModal,
          escapeHtml: escapeHtml
        });
        return _promptsOwner;
      })
      .catch(function (err) {
        _promptsOwnerPromise = null;
        throw err;
      });
  }
  return _promptsOwnerPromise;
}

function _promptsCall(method, args) {
  return _loadPromptsOwner().then(function (owner) {
    return owner[method].apply(owner, args || []);
  }).catch(function (err) {
    console.error('[prompts] ' + method, err);
  });
}

async function loadPromptList() {
  var generation = ++_promptsListGeneration;
  try {
    var owner = await _loadPromptsOwner();
    if (generation !== _promptsListGeneration) return;
    await owner.loadPromptList();
  } catch (e) {
    console.error('[prompts] loadPromptList', e);
  }
}

async function loadPromptContent(name, el) {
  var generation = ++_promptsContentGeneration;
  try {
    var owner = await _loadPromptsOwner();
    if (generation !== _promptsContentGeneration) return;
    await owner.loadPromptContent(name, el);
  } catch (e) {
    console.error('[prompts] loadPromptContent', e);
  }
}

function setPromptEditMode(on) { _promptsCall('setPromptEditMode', [on]); }
async function computePromptDiff(oldText, newText) {
  try {
    var owner = await _loadPromptsOwner();
    return owner.computePromptDiff(oldText, newText);
  } catch (e) {
    console.error('[prompts] computePromptDiff', e);
    return { added: 0, removed: 0, changed: 0, lines: [] };
  }
}
function enterPromptEdit() { _promptsCall('enterPromptEdit'); }
function cancelPromptEdit() { _promptsCall('cancelPromptEdit'); }
function previewPromptDiff() { _promptsCall('previewPromptDiff'); }
function cancelPromptDiffModal() { _promptsCall('cancelPromptDiffModal'); }
async function confirmPromptSave() { await _promptsCall('confirmPromptSave'); }
async function restorePromptLatest() { await _promptsCall('restorePromptLatest'); }
async function refreshPromptBackupStatus() { await _promptsCall('refreshPromptBackupStatus'); }
function copyPromptContent() { _promptsCall('copyPromptContent'); }

// 共享的严格 HTML 转义（app.js 其它模块与 ESM owner 共用同一实现）。
// AR03-FE-G04（批次 C-2）：**唯一权威** 是
// ``static/core/ui/xss.js``（``SAL.core.ui.escapeHtml``）——
// 转义属于 **安全边界**，必须有且只有一个实现点。
// 本文件只保留 **纯委托** 的全局名。
function escapeHtml(s) {
  return SAL.core.ui.escapeHtml(s);
}
// ============ SLEEP TRACKING ============
// AR03-FE-P0：「睡眠追踪面板」与「近 7 日能量表」的**全部业务实现与唯一
// 业务状态**已迁至 static/modules/sleep/index.js（真实生产 ESM owner，
// 792 行，导出 createSleepOwner）。
//
// 此前本节**只**剩一个空壳 `loadSleepPanel()`，它调用三个**从未定义**的符号：
//   - `await loadSleepInfo();`        ← loadSleepInfo 全文无声明
//   - `await loadWeeklyEnergyTable();` ← loadWeeklyEnergyTable 全文无声明
//   - `saveSleep`（L3609 的 addEventListener 回调）← saveSleep 全文无声明
// 这三处抛 **ReferenceError**，且都发生在**顶层** ⇒ 中止其后所有顶层语句。
//
// 现在：classic 层只保留**最薄 facade** —— 通过 window.__sleepOwner 委托给
// ESM owner（与 window.__taskLifecycleOwner 同一模式）。owner 由
// static/app.entry.js 在模块入口阶段创建并注入 api / toast。
//
// 关于**脚本顺序**：`static/app.js` 是 classic script（解析期同步执行），
// `static/app.entry.js` 是 `type="module"`（**deferred**，在 classic 之后
// 执行）。因此 app.js 的顶层调用发生在 owner 创建**之前**。处理方式：
//   - owner 尚未就绪时，facade **静默跳过**（返回一个已 resolve 的 promise），
//     绝不抛 ReferenceError、绝不中止顶层语句；
//   - owner 就绪后，`app.entry.js` 会**主动补一次** `loadPanel()`，
//     保证睡眠面板与能量表最终一定被加载（不依赖首次调用的时机）。
function _sleepOwner() {
  return (typeof window !== 'undefined' && window.__sleepOwner) || null;
}

// 委托执行：owner 未就绪 → 静默 no-op（不是错误）。
function _sleepCall(method) {
  var owner = _sleepOwner();
  if (!owner || typeof owner[method] !== 'function') {
    return Promise.resolve();
  }
  try {
    return Promise.resolve(owner[method]()).catch(function (err) {
      console.error('[sleep] ' + method, err);
    });
  } catch (err) {
    console.error('[sleep] ' + method, err);
    return Promise.resolve();
  }
}

function loadSleepInfo() {
  return _sleepCall('loadSleepInfo');
}

function loadWeeklyEnergyTable() {
  return _sleepCall('loadWeeklyEnergyTable');
}

function saveSleep() {
  return _sleepCall('saveSleep');
}

function loadSleepPanel() {
  return _sleepCall('loadPanel');
}

// ============ STATE ASSESSMENT ============
// AR03-G09：「日程」页「今日状态评估」面板与模态的**全部业务实现与唯一
// 业务状态**（assessmentQuestions / assessmentAnswers / TONE_LABELS /
// formatAssessmentScore）已迁至 static/modules/state-assessment/index.js
// （真实生产 ESM owner）。
// 此处**只**保留最薄 classic facade：
//   - 唯一共享的 ESM import promise（并发调用不会重复加载；加载失败清缓存重试）；
//   - 依赖注入 api / toast / showModal / closeModal：ESM 侧不新建独立
//     client、不创建全局 Store 或事件总线；
//   - 旧函数名全部保留（loadStateAssessmentPanel / openStateAssessmentModal /
//     saveStateAssessment / closeStateAssessmentModal），app.js 内的
//     addEventListener 调用点与启动调用无需改动；
//   - classic 层**不再**持有第二份题目 / 答案状态，也不直连状态评估接口。
var _stateAssessmentOwnerPromise = null;
var _stateAssessmentOwner = null;

function _loadStateAssessmentOwner() {
  if (!_stateAssessmentOwnerPromise) {
    _stateAssessmentOwnerPromise = import('/static/modules/state-assessment/index.js')
      .then(function (m) {
        _stateAssessmentOwner = m.createStateAssessmentOwner({
          api: api,
          toast: toast,
          showModal: showModal,
          closeModal: closeModal
        });
        return _stateAssessmentOwner;
      })
      .catch(function (err) {
        _stateAssessmentOwnerPromise = null;
        throw err;
      });
  }
  return _stateAssessmentOwnerPromise;
}

function _stateAssessmentCall(method, args) {
  return _loadStateAssessmentOwner().then(function (owner) {
    return owner[method].apply(owner, args || []);
  }).catch(function (err) {
    console.error('[state-assessment] ' + method, err);
  });
}

function loadStateAssessmentPanel() {
  return _stateAssessmentCall('loadPanel');
}

function openStateAssessmentModal() {
  return _stateAssessmentCall('openModal');
}

function saveStateAssessment() {
  return _stateAssessmentCall('save');
}

function closeStateAssessmentModal() {
  return _stateAssessmentCall('closeModal');
}

// ============ TIMER ============
// AR03-G08：计时状态与计时生命周期的唯一所有者是 ESM timer owner
// （static/modules/timer/index.js）。这里 **不再** 声明任何会话 / 暂停 /
// interval 副本，也不直连计时接口。

function formatElapsed(ms) {
  var sec = Math.max(0, Math.floor(ms / 1000));
  var m = Math.floor(sec / 60);
  var s = sec % 60;
  return (m < 10 ? '0' : '') + m + ':' + (s < 10 ? '0' : '') + s;
}

function populateTimerTaskSelect() {
  var sel = document.getElementById('timerTaskSelect');
  if (!sel) return;
  var current = sel.value;
  var opts = '<option value="">选择任务...</option>';
  (allTasks || []).forEach(function (t) {
    if (t.completed || t.in_discard_pile) return;
    opts += '<option value="' + t.id + '">' + escapeHtml(t.name) + '</option>';
  });
  sel.innerHTML = opts;
  if (current) sel.value = current;
}

// AR03-G04 / AR03-G08：任务页计时 DOM 呈现委托 ESM timer owner
// （owner 内部再调用 static/modules/timer/presentation.js）。
// app.js 只保留最薄 classic facade：状态一律来自 owner 快照。
async function updateTimerDisplay() {
  try {
    var owner = await _getTimerOwner();
    owner.updatePanel();
  } catch (e) {
    console.error('[timer] updateTimerDisplay', e);
  }
}

async function loadTimerPanel() {
  populateTimerTaskSelect();
  var statusEl = document.getElementById('timerStatusText');
  if (statusEl) statusEl.textContent = '加载中...';
  try {
    var owner = await _getTimerOwner();
    // AR03-G08：任务页与 Dock 共享 **同一** 活动 session（唯一状态源）。
    await owner.loadActive();
    owner.updatePanel();
    owner.startPanelTick();
  } catch (e) {
    if (_timerOwner) _timerOwner.clear();
    _refreshTimerViews();
    toast(e.message || '计时器状态加载失败', 'err');
  }
}

async function startTimer() {
  var snap = _timerSnapshot();
  if (snap.session) {
    toast('已有进行中的计时', 'err');
    return;
  }
  var sel = document.getElementById('timerTaskSelect');
  var planned = document.getElementById('timerPlannedMin');
  var taskId = sel ? parseInt(sel.value, 10) : 0;
  if (!taskId) {
    toast('请选择任务', 'err');
    return;
  }
  var minutes = planned ? parseInt(planned.value, 10) : 30;
  if (!minutes || minutes < 1) minutes = 30;
  try {
    // AR03-G08：启动计时统一经 ESM timer owner（唯一生命周期所有者）。
    var owner = await _getTimerOwner();
    await owner.startSession({
      taskId: taskId,
      plannedMinutes: minutes,
      taskName: function (id) { return taskNameById(id); }
    });
    _refreshTimerViews();
    toast('计时已开始', 'suc');
  } catch (e) {
    toast(e.message || '开始计时失败', 'err');
  }
}

async function stopTimer() {
  var snap = _timerSnapshot();
  if (!snap.session || !snap.session.id) {
    toast('当前无进行中的计时', 'err');
    return;
  }
  showModal('timerOutcomeModal');
}

async function handleTimerOutcome(outcome) {
  closeModal('timerOutcomeModal');
  var owner = null;
  try {
    owner = await _getTimerOwner();
  } catch (e) {
    toast('计时模块加载失败，停止计时失败', 'err');
    return;
  }
  var snap = owner.getSnapshot();
  if (!snap.session || !snap.session.id) return;

  var session = snap.session;
  // P3-Bug-A：实际分钟数由 owner 统一计算（考虑暂停时间，下限 1）。
  var actualMinutes = owner.getActualMinutes();
  var planned = session.planned_minutes || 30;
  var timerResult = outcome === 'completed' ? 'completed' : 'abandoned';

  try {
    await owner.completeSession({
      sessionId: session.id,
      actualMinutes: actualMinutes,
      result: timerResult,
      reason: outcome
    });
    owner.stopInlineTimer();
    _refreshTimerViews();
    toast('计时已结束（' + actualMinutes + ' 分钟）', 'suc');

    var fbCtx = {
      taskId: session.task_id,
      plannedMinutes: planned,
      actualMinutes: actualMinutes,
      completionStatus: outcome
    };
    if (outcome === 'completed') {
      if (actualMinutes <= planned * 0.5) {
        toast(WARM_MESSAGES.completedEarly, 'inf');
      }
      await submitTaskFeedbackEvent({
        task_id: session.task_id,
        event_type: 'finish_on_time',
        planned_minutes: planned,
        actual_minutes: actualMinutes,
        completion_status: 'completed',
        reason_category: 'other',
        reason_detail: '按时完成',
        note: null
      });
    } else if (outcome === 'unfinished') {
      toast(WARM_MESSAGES.timeout, 'inf');
    } else if (outcome === 'abandoned') {
      toast(WARM_MESSAGES.timeout, 'inf');
    }
    loadTasks();
    refreshGachaStats();
  } catch (e) {
    toast(e.message || '停止计时失败', 'err');
    await loadTimerPanel();
  }
}

// classic 层不再保留第二份实现，也不再直连睡眠状态类接口。

// ============ INIT ============
document.getElementById('promptRefreshBtn').addEventListener('click', loadPromptList);
document.getElementById('promptCopyBtn').addEventListener('click', copyPromptContent);
document.getElementById('promptEditBtn').addEventListener('click', enterPromptEdit);
document.getElementById('promptPreviewBtn').addEventListener('click', previewPromptDiff);
document.getElementById('promptCancelEditBtn').addEventListener('click', cancelPromptEdit);
document.getElementById('promptRestoreBtn').addEventListener('click', restorePromptLatest);
document.getElementById('promptDiffCancelBtn').addEventListener('click', cancelPromptDiffModal);
document.getElementById('promptDiffConfirmBtn').addEventListener('click', confirmPromptSave);
document.getElementById('activityAddBtn').addEventListener('click', addActivity);
document.getElementById('activityMgrCloseBtn').addEventListener('click', closeActivityMgr);
document.getElementById('discardPileOpenBtn').addEventListener('click', openDiscardPileModal);
document.getElementById('discardPileCloseBtn').addEventListener('click', closeDiscardPileModal);
document.getElementById('stateAssessmentOpenBtn').addEventListener('click', openStateAssessmentModal);
document.getElementById('stateAssessmentCancelBtn').addEventListener('click', closeStateAssessmentModal);
document.getElementById('stateAssessmentSaveBtn').addEventListener('click', saveStateAssessment);
document.getElementById('timerStartBtn').addEventListener('click', startTimer);
document.getElementById('timerPauseBtn').addEventListener('click', toggleTimerDockPause);
document.getElementById('timerStopBtn').addEventListener('click', stopTimer);
document.getElementById('timerOutcomeCancelBtn').addEventListener('click', function () {
  closeModal('timerOutcomeModal');
});
document.querySelectorAll('[data-timer-outcome]').forEach(function (btn) {
  btn.addEventListener('click', function () {
    handleTimerOutcome(btn.getAttribute('data-timer-outcome'));
  });
});
document.getElementById('taskFeedbackConfirmBtn').addEventListener('click', confirmTaskFeedbackModal);
document.getElementById('taskFeedbackCancelBtn').addEventListener('click', cancelTaskFeedbackModal);
document.getElementById('agentReadonlyOpenBtn').addEventListener('click', openAgentReadonlyModal);
document.getElementById('agentReadonlyCloseBtn').addEventListener('click', closeAgentReadonlyModal);
document.querySelectorAll('.agent-ro-tab').forEach(function (btn) {
  btn.addEventListener('click', function () {
    switchAgentTab(btn.getAttribute('data-agent-tab'));
  });
});
document.getElementById('sleepSaveBtn').addEventListener('click', saveSleep);

// ============ 启动加载 ============
loadTasks();
loadTags();
refreshGachaStats();
renderSchedule();
loadSleepPanel();
loadStateAssessmentPanel();
loadTimerPanel();
initTimerDock();
updateDiscardPileVisual();
