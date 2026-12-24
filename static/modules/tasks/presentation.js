// static/modules/tasks/presentation.js - AR03-G03 真实生产 ESM owner
//
// 拥有「任务」页 #taskGrid 的真实筛选 + DOM 绘制：
//   - 搜索（#taskSearch）与筛选（#taskFilter: unlocked/all/daily/weekly/urgent）
//   - 标签筛选（selectedTagFilter + allTags 命中）
//   - 空态、按状态分组的徽章（已完成 / 弃牌堆 / 阻塞）
//   - 前置依赖阻塞提示（prereqHint）
//   - 任务卡操作按钮（编辑 / 完成 / 跳过 / 拒绝 / 弃牌 / 删除）
//   - 8000 字符批量拼接后一次性写入 #taskGrid
//
// 语义与迁移前 static/app.js 里的 renderTasks() 逐条一致；旧 app.js 现在只
// 保留最薄 classic facade（唯一共享 import promise + 旧 _renderLock /
// _renderPending 语义），**不再有任何第二份实现**。
//
// 依赖注入约定（本模块 **不通过 window 查找任何私有 helper**）：
//   getTasks()                    -> 冻结任务投影（tasks owner 提供）
//   getTags()                     -> 冻结标签投影（tasks owner 提供）
//   getSelectedTagFilter()        -> 当前标签筛选（原始值）
//   prereqHint(task)              -> classic 层的前置阻塞提示
//   buildTaskCardHtml(task, opts) -> classic 层的任务卡 HTML
//   escapeHtml(s)                 -> classic 层的严格转义
//
// 本模块 **不持有** 任何任务数组 / 标签数组 / 用户可见状态：所有筛选条件都在
// 真正写 DOM 的那一刻从注入的 getter 读取，因此渲染出来的永远是最新状态。

/**
 * 按「搜索词 + 筛选器 + 标签」筛选任务。
 *
 * 与迁移前 app.js renderTasks() 内的筛选链完全一致（顺序、判定式、边界
 * 行为都不变）。纯函数：不读 DOM、不写 DOM。
 *
 * @param {Array} allTasks classic 层注入的真实任务数组
 * @param {Object} options
 *   - allTags: Array        classic 层注入的标签数组
 *   - selectedTagFilter: any classic 层注入的当前标签筛选（null = 不过滤）
 *   - search: string        当前搜索词（大小写不敏感）
 *   - filter: string        unlocked | all | daily | weekly | urgent
 * @returns {Array} 命中的任务数组
 */
export function selectTasks(allTasks, options) {
  var opts = options || {};
  var allTags = opts.allTags || [];
  var selectedTagFilter = opts.selectedTagFilter;
  var search = String(opts.search == null ? '' : opts.search).toLowerCase();
  var filter = opts.filter;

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
  return tasks;
}

/**
 * 真实渲染任务网格（唯一 DOM 写入点）。
 *
 * @param {Object} deps 注入的 classic 层依赖（见文件头约定）
 * @returns {boolean} 是否真的写了一屏
 */
export function renderTaskGrid(deps) {
  var d = deps || {};
  var getTasks = typeof d.getTasks === 'function' ? d.getTasks : function () { return []; };
  var getTags = typeof d.getTags === 'function' ? d.getTags : function () { return []; };
  var getSelectedTagFilter = typeof d.getSelectedTagFilter === 'function'
    ? d.getSelectedTagFilter
    : function () { return null; };
  var prereqHint = typeof d.prereqHint === 'function' ? d.prereqHint : function () { return ''; };
  var buildTaskCardHtml = typeof d.buildTaskCardHtml === 'function'
    ? d.buildTaskCardHtml
    : function () { return ''; };
  var escapeHtml = typeof d.escapeHtml === 'function'
    ? d.escapeHtml
    : function (s) { return String(s == null ? '' : s); };

  // —— 数据与筛选条件：在写 DOM 的这一刻读取，保证渲染的永远是最新状态 ——
  var allTasks = getTasks();
  if (!allTasks) return false;
  var allTags = getTags() || [];

  var searchEl = document.getElementById('taskSearch');
  var filterEl = document.getElementById('taskFilter');
  var search = searchEl ? String(searchEl.value || '').toLowerCase() : '';
  var filter = filterEl ? String(filterEl.value || '') : '';

  var tasks = selectTasks(allTasks, {
    allTags: allTags,
    selectedTagFilter: getSelectedTagFilter(),
    search: search,
    filter: filter
  });

  var grid = document.getElementById('taskGrid');
  if (!grid) return false;

  if (tasks.length === 0) {
    grid.innerHTML = '<div class="empty-state"><i class="fa-solid fa-inbox"></i><p>没有匹配的任务</p></div>';
    return true;
  }

  var html = '', batch = '';
  for (var i = 0; i < tasks.length; i++) {
    var t = tasks[i];
    var statusIcons = [];
    if (t.completed) statusIcons.push('<span class="badge bg-green">已完成</span>');
    if (t.in_discard_pile) statusIcons.push('<span class="badge bg-red">弃牌堆</span>');
    if (!t.is_unlocked) statusIcons.push('<span class="badge bg-purple">阻塞</span>');
    var hint = prereqHint(t);
    var blockedNote = hint
      ? '<div class="card-meta mt8" style="color:var(--purple)">' + escapeHtml(hint) + '</div>'
      : '';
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
  return true;
}

// ---------------------------------------------------------------------------
// 任务 / 反馈 / 弃牌堆的 DOM 呈现适配器（#124 从 static/app.js 归位）
// ---------------------------------------------------------------------------
// 这些函数只做 DOM 读写与 HTML 呈现，不持有业务状态、不直连 API。
// 业务编排仍归 tasks/lifecycle.js 与 tasks/editor.js 的 ESM owner。

var REPEAT_LABELS = { none: '单次', daily: '每日', weekly: '每周', accumulation: '积累' };

/** P3-Bug-C：Markdown → HTML（marked.js + 正则 fallback）。 */
export function mdToHtml(md) {
  if (!md) return '';
  if (typeof marked !== 'undefined') {
    marked.setOptions({
      breaks: true, gfm: true, headerIds: false, mangle: false
    });
    try {
      return marked.parse(md);
    } catch (e) {
      console.warn('marked.js 解析失败，回退到正则:', e);
    }
  }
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

/** 打开任务反馈模态并预填表单初值。 */
export function renderFeedbackModal(taskId, category, finishEarly) {
  var idEl = document.getElementById('fbTaskId');
  if (idEl) idEl.value = String(taskId);
  var energyEl = document.getElementById('fbEnergy');
  if (energyEl) energyEl.value = '5';
  var energyVal = document.getElementById('fbEnergyVal');
  if (energyVal) energyVal.textContent = '5';
  setMood(3);
  if (typeof window !== 'undefined' && typeof window.showModal === 'function') {
    window.showModal('feedbackModal');
  }
  return { taskId: taskId, category: category || null, finishEarly: !!finishEarly };
}

/** 心情按钮的 DOM 选中态。 */
export function setMood(v, el) {
  document.querySelectorAll('.feedback-emoji button').forEach(function (b) {
    b.classList.remove('sel');
    if (el ? (b === el) : (b.getAttribute('data-mood') === String(v))) b.classList.add('sel');
  });
}

/** 关怀弹窗 DOM 呈现。 */
export function renderCareModal(encText, catLabel) {
  document.getElementById('careEncourage').textContent = encText;
  document.getElementById('careTaskInfo').textContent = '当前科目：' + catLabel;
  document.getElementById('gachaResult').innerHTML = '';
  if (typeof window !== 'undefined' && typeof window.showModal === 'function') {
    window.showModal('careModal');
  }
}

/** 休息后的结果区呈现。 */
export function renderCareRest() {
  document.getElementById('gachaResult').innerHTML =
    '<div class="empty-state"><i class="fa-solid fa-circle-check" style="color:var(--gold)"></i><p>休息也是一种进步，好好放松！</p></div>';
}

/** 反馈提交成功后的结果区呈现。 */
export function renderFeedbackSuccess() {
  document.getElementById('gachaResult').innerHTML =
    '<div class="empty-state"><i class="fa-solid fa-circle-check" style="color:var(--green)"></i><p>太棒了，继续加油！</p></div>';
}

/** 抽取跳过 / 拒绝 / 完成卡片后的结果区呈现。 */
export function renderDrawnCardResult(kind, message) {
  document.getElementById('gachaResult').innerHTML =
    '<div class="empty-state"><i class="fa-solid fa-' + kind + '"></i><p>' + message + '</p></div>';
}

export function formatDiscardTime(iso) {
  if (!iso) return '-';
  try {
    var d = new Date(iso);
    if (isNaN(d.getTime())) return iso.slice(0, 16).replace('T', ' ');
    return d.toLocaleString('zh-CN', { hour12: false });
  } catch (e) {
    return iso.slice(0, 16);
  }
}

export function discardTaskStatus(t) {
  if (t.completed) return '已完成';
  if (t.in_discard_pile) return '弃牌堆';
  if (t.is_unlocked === false) return '阻塞';
  return '可用';
}

/** 弃牌堆加载态。返回 false 表示容器不存在。 */
export function renderDiscardPileLoading() {
  var wrap = document.getElementById('discardPileList');
  if (!wrap) return false;
  wrap.innerHTML = '<p style="color:var(--text-muted);font-size:.85rem">加载中...</p>';
  return true;
}

/** 弃牌堆空态。 */
export function renderDiscardPileEmpty() {
  var wrap = document.getElementById('discardPileList');
  if (!wrap) return;
  wrap.innerHTML = '<div class="empty-state" style="padding:16px"><i class="fa-solid fa-inbox"></i><p>暂无弃牌任务</p></div>';
}

/** 弃牌堆列表态（含「恢复」按钮的真实事件绑定）。 */
export function renderDiscardPileItems(items, onRestore) {
  var wrap = document.getElementById('discardPileList');
  if (!wrap) return;
  var escapeHtml = typeof window !== 'undefined' && typeof window.escapeHtml === 'function'
    ? window.escapeHtml
    : function (s) { return String(s == null ? '' : s); };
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
      (t.restore_block_reason ? '<span class="text-muted">' + escapeHtml(t.restore_block_reason) + '</span>' :
        '<button type="button" class="btn pri sm discard-restore-btn" data-id="' + t.id + '" data-name="' + safeName + '">' +
        '<i class="fa-solid fa-rotate-left"></i> 恢复</button>') + '</div>';
  }).join('');
  if (typeof onRestore === 'function') {
    wrap.querySelectorAll('.discard-restore-btn').forEach(function (btn) {
      btn.addEventListener('click', function () {
        onRestore(parseInt(btn.getAttribute('data-id'), 10), btn.getAttribute('data-name'));
      });
    });
  }
}

/** 弃牌堆错误态。 */
export function renderDiscardPileError() {
  var wrap = document.getElementById('discardPileList');
  if (!wrap) return;
  wrap.innerHTML = '<p style="color:var(--text-muted)">弃牌堆加载失败</p>';
}


/**
 * 任务事件反馈弹窗 / 任务删除（#124 从 static/app.js 归位）
 */
// ---------------------------------------------------------------------------

/** 温情文案库（#124 从 static/app.js 归位，lifecycle owner 唯一权威）。 */
export var WARM_MESSAGES = {
  poolEmpty: '今天的你已经完成了所有挑战，明天继续加油！',
  skipped: '好的，这张牌先收起来，随时可以再抽',
  refused: '好的，已经记下来了',
  discarded: '先放一边，等状态好的时候再试试',
  completedEarly: '太棒了，比预计快这么多',
  timeout: '还在努力呢，不着急，慢慢来',
  unlock: '恭喜解锁了新任务'
};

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

/** 创建任务事件反馈弹窗 owner（#124 从 static/app.js 归位）。 */
export function createTaskFeedbackPrompt(deps) {
  var d = deps || {};
  var documentRef = d.documentRef || (typeof document !== 'undefined' ? document : null);
  var showModal = typeof d.showModal === 'function' ? d.showModal : function () {};
  var closeModal = typeof d.closeModal === 'function' ? d.closeModal : function () {};
  var submit = typeof d.submitTaskFeedbackEvent === 'function'
    ? d.submitTaskFeedbackEvent
    : function () { return Promise.resolve(); };

  function prompt(presetKey, context) {
    var preset = TASK_FEEDBACK_PRESETS[presetKey];
    if (!preset || !documentRef) return Promise.resolve({ saved: false });
    _taskFeedbackContext = context || {};
    _taskFeedbackPresetKey = presetKey;
    documentRef.getElementById('taskFeedbackQuestion').textContent = preset.question;
    var html = preset.options.map(function (opt, idx) {
      return '<label class="feedback-option"><input type="radio" name="taskFbOpt" value="' + idx +
        '"> ' + opt.label + '</label>';
    }).join('');
    documentRef.getElementById('taskFeedbackOptions').innerHTML = html;
    documentRef.getElementById('taskFeedbackNote').value = '';
    showModal('taskFeedbackModal');
    return new Promise(function (resolve) { _taskFeedbackResolve = resolve; });
  }

  function confirm() {
    var selected = documentRef && documentRef.querySelector('input[name="taskFbOpt"]:checked');
    var ctx = _taskFeedbackContext || {};
    var preset = TASK_FEEDBACK_PRESETS[_taskFeedbackPresetKey];
    var opt = null;
    if (selected) {
      var idx = parseInt(selected.value, 10);
      opt = preset ? preset.options[idx] : null;
    }
    var note = ((documentRef && documentRef.getElementById('taskFeedbackNote').value) || '').trim();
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
    Promise.resolve(submit(payload)).finally(function () {
      if (resolve) resolve({ saved: true });
    });
  }

  function cancel() {
    closeModal('taskFeedbackModal');
    var resolve = _taskFeedbackResolve;
    _taskFeedbackResolve = null;
    _taskFeedbackContext = null;
    _taskFeedbackPresetKey = null;
    if (resolve) resolve({ saved: false });
  }

  return { prompt: prompt, confirm: confirm, cancel: cancel };
}

/** 创建任务删除 owner（#124 从 static/app.js 归位）。 */
export function createTaskDeleteOwner(deps) {
  var d = deps || {};
  var api = typeof d.api === 'function' ? d.api : function () { return Promise.resolve({}); };
  var toast = typeof d.toast === 'function' ? d.toast : function () {};
  var loadTasks = typeof d.loadTasks === 'function' ? d.loadTasks : function () {};
  var confirmFn = typeof d.confirm === 'function' ? d.confirm : function () { return false; };

  return async function deleteTask(id) {
    var msg = '确认删除该任务？';
    try {
      var info = await api('/api/tasks/' + id + '/dependents');
      if (info.count > 0) {
        var names = info.dependents.map(function (x) { return x.name; }).join('、');
        msg = '该任务被 ' + info.count + ' 个任务依赖（' + names + '）。删除后将自动清理依赖，是否继续？';
      }
    } catch (e) { /* 继续默认确认 */ }
    if (!confirmFn(msg)) return;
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
  };
}
