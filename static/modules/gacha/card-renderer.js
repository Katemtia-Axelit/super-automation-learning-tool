// static/modules/gacha/card-renderer.js - 抽卡卡面渲染器（FE-2 / #108 单一实现）
//
// 从 classic ``static/app.js`` 逐字迁出（原 L975-1125）：
//   - ``playCardFlyAnimation(task)`` —— 牌堆 → 卡位的飞行动画；
//   - ``renderDrawnCard(task, idx, canReplace)`` —— 抽出的卡面 DOM。
//
// 为什么单独一个文件：渲染器既不属于「抽卡编排」（owner 的 state / 事件链），
// 也不属于 classic 的页面逻辑。单独成文件后 owner 与 classic 都只 **引用**
// 同一份实现，且 gacha/index.js 不会因为多了 150 行而继续膨胀。
//
// 依赖 **全部显式注入**（本模块不通过 window 偷查任何私有依赖）：
//   documentRef / escapeHtml / normalizeCardType / cardTypeLabel /
//   resolveTaskCardTheme / resolveFreeCardMinutes / cacheCardActions
//
// 语义与迁移前逐字一致：同样的 innerHTML 结构、同样的转义、同样的
// inline onclick 全局名（startTask / handleSkip / handleRefuse /
// showReplaceReason / openNoteFromCard）、同样的双 rAF 翻牌触发。

/** 卡主题符号表（单一权威）。 */
var CARD_THEME_SYMBOLS = {
  'theme-math': '\u03A3', 'theme-lang': 'Aa', 'theme-history': '\u23F3',
  'theme-code': '{ }', 'theme-write': '\u270E', 'theme-science': '\u269B',
  'theme-review': '\u21BB', 'theme-default': '\u25C6'
};

/** 内容类别角标（单一权威）。 */
var CARD_CORNER_LABELS = { study: '学习', exercise: '运动', work: '工作', life: '生活', other: '其他' };

/** 重复类型标签（单一权威）。 */
var CARD_REPEAT_LABELS = { none: '单次', daily: '每日', weekly: '每周', accumulation: '积累' };

/** 卡类型展示标签（与 category 正交，单一权威）。 */
var CARD_TYPE_LABELS = { standard: '标准卡', free: '自由卡', micro: '微型卡', goal: '目标卡' };

/** 正式卡类型词表（严格小写，单一权威）。 */
var CARD_TYPE_VALUES = ['standard', 'free', 'micro', 'goal'];

/** 展示侧归一：仅严格四个正式值保留，其余一律 standard。 */
function normalizeCardType(value) {
  if (typeof value !== 'string') return 'standard';
  for (var i = 0; i < CARD_TYPE_VALUES.length; i += 1) {
    if (value === CARD_TYPE_VALUES[i]) return value;
  }
  return 'standard';
}

/** 标签映射仅来自静态表，绝不来自用户输入。 */
function cardTypeLabel(value) {
  var v = normalizeCardType(value);
  return Object.prototype.hasOwnProperty.call(CARD_TYPE_LABELS, v)
    ? CARD_TYPE_LABELS[v]
    : '标准卡';
}

/** 主题匹配的纯文本串。 */
function taskTextBlob(task) {
  var t = task || {};
  var tags = (t.tags || []).join(' ');
  return ((t.category || '') + ' ' + tags + ' ' + (t.name || '') + ' ' + (t.description || '')).toLowerCase();
}

/** 按任务内容决定卡主题。 */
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

/** 任务卡的状态 CSS 类。 */
function getTaskCardStatusClass(task) {
  if (task.completed) return 'status-completed';
  if (task.in_discard_pile) return 'status-discarded';
  if (task.is_unlocked === false || task.is_unlocked === 0) return 'status-blocked';
  return 'status-active';
}

/** 给卡片操作按钮加上统一的 card-act-btn 类。 */
function cardActButtons(html) {
  return html.replace(/class="btn /g, 'class="btn card-act-btn ');
}

/** 语言类卡片背后的单词纹样。 */
function buildLangPatternHtml() {
  var words = ['verb', 'noun', 'the', 'and', 'word', 'tense', 'phrase', 'read', 'speak'];
  return '<div class="task-card-pattern lang-pattern" aria-hidden="true">' +
    words.map(function (w) { return '<span class="lang-word">' + w + '</span>'; }).join('') +
    '</div>';
}

/**
 * 创建卡面渲染器。
 * @param {Object} deps 见文件头说明
 * @returns {{renderDrawnCard: Function, playCardFlyAnimation: Function}}
 */
function createCardRenderer(deps) {
  var d = deps || {};

  var documentRef = d.documentRef || (typeof document !== 'undefined' ? document : null);
  var escapeHtml = typeof d.escapeHtml === 'function'
    ? d.escapeHtml
    : function (s) { return String(s == null ? '' : s); };
  var normalizeCardType = typeof d.normalizeCardType === 'function'
    ? d.normalizeCardType
    : function () { return 'standard'; };
  var cardTypeLabel = typeof d.cardTypeLabel === 'function'
    ? d.cardTypeLabel
    : function () { return '标准卡'; };
  var resolveTaskCardTheme = typeof d.resolveTaskCardTheme === 'function'
    ? d.resolveTaskCardTheme
    : function () { return 'theme-default'; };
  var resolveFreeCardMinutes = typeof d.resolveFreeCardMinutes === 'function'
    ? d.resolveFreeCardMinutes
    : function () { return null; };
  var cacheCardActions = typeof d.cacheCardActions === 'function'
    ? d.cacheCardActions
    : function () {};

  var raf = (typeof requestAnimationFrame === 'function')
    ? requestAnimationFrame
    : function (fn) { if (typeof fn === 'function') fn(); return 0; };
  var wait = (typeof setTimeout === 'function')
    ? function (fn, ms) { return setTimeout(fn, ms); }
    : function (fn) { if (typeof fn === 'function') fn(); return 0; };

  // 牌堆 → 卡位 的飞行动画（原 app.js playCardFlyAnimation）。
  async function playCardFlyAnimation(task) {
    var deck = documentRef.getElementById('gachaDeck');
    var stage = documentRef.querySelector('.drawn-card-stage');
    var flyLayer = documentRef.getElementById('cardFlyLayer');
    if (!deck || !stage || !flyLayer) return;

    var deckRect = deck.getBoundingClientRect();
    var stageRect = stage.getBoundingClientRect();

    // 创建飞行的卡牌（竖向尺寸，用于飞行动画）
    var flyingCard = documentRef.createElement('div');
    flyingCard.className = 'flying-card';
    flyingCard.style.left = deckRect.left + 'px';
    flyingCard.style.top = deckRect.top + 'px';
    flyingCard.style.width = '140px';
    flyingCard.style.height = '98px';
    flyingCard.style.opacity = '0.9';
    flyLayer.appendChild(flyingCard);

    // 等待下一帧
    await new Promise(function (resolve) { raf(resolve); });

    // 移动到舞台中心（卡片从竖向过渡到横向）
    var targetX = stageRect.left + stageRect.width / 2 - 125;
    var targetY = stageRect.top;

    flyingCard.style.transition = 'all 0.7s cubic-bezier(0.25, 0.46, 0.45, 0.94)';
    flyingCard.style.left = targetX + 'px';
    flyingCard.style.top = targetY + 'px';
    flyingCard.style.width = '250px';
    flyingCard.style.height = '150px';
    flyingCard.style.transform = 'rotate(0deg)';

    await new Promise(function (resolve) { wait(resolve, 700); });

    // 移除飞行卡牌，触发翻牌动画
    flyingCard.remove();
  }

  // 抽出的卡面（原 app.js renderDrawnCard）。
  // ``canReplace`` 由调用方（owner 的 state.canReplace）**显式传入** ——
  // 渲染器不再读 classic 的 gachaState，职责边界因此干净。
  function renderDrawnCard(task, idx, canReplace) {
    var allowReplace = canReplace !== false;
    var theme = resolveTaskCardTheme(task);
    var urgent = task.deadline && new Date(task.deadline) > new Date() &&
      (new Date(task.deadline) - new Date()) / 86400000 < 1;
    var isOneOff = task.repeat_type === 'none';

    // 抽卡后的操作按钮（noteBtn 内含文件路径，必须双重转义：单引号 + HTML 实体）
    // M1.2 hardening: every interpolated field must be escapeHtml'd before
    // landing in innerHTML. task.id must be coerced to a safe integer
    // literal so a payload of '1);alert(1)//' cannot break out of the
    // onclick=... attribute.
    var safeId = parseInt(task.id, 10);
    if (!isFinite(safeId)) safeId = 0;
    var safeNotePath = task.linked_note_path
      ? escapeHtml(
          task.linked_note_path
            .replace(/\\/g, '\\\\')
            .replace(/'/g, "\\'")
            .replace(/"/g, '&quot;')
        )
      : '';
    var noteBtn = task.linked_note_path
      ? '<button class="btn" onclick="openNoteFromCard(\'' + safeNotePath + '\')" style="margin-bottom:6px;width:100%;background:rgba(88,166,255,0.15);border-color:rgba(88,166,255,0.4);color:#7ab8ff"><i class="fa-brands fa-markdown"></i> 在Obsidian中打开</button>'
      : '';
    // M02-S02-G01-W08：自由卡的主操作是"接受自由卡"（点击后由 startTask 委派到
    // 同一张卡片内的接受表单），普通/微型/目标卡的主操作与既有计时器流程保持原样。
    // 按钮统一走 startTask(<safeId>)：自由卡在 startTask 内部**委派**到
    // openFreeCardAcceptForm，**绝不** 走行内估时的普通启动路径。
    var isFreeCard = normalizeCardType(task.task_type) === 'free';
    var freeMinutes = isFreeCard ? resolveFreeCardMinutes(task) : null;
    var primaryActionLabel = isFreeCard ? '接受自由卡' : '开始任务';
    var primaryActionIcon = isFreeCard ? 'fa-solid fa-check' : 'fa-solid fa-play';
    var actions =
      '<button class="btn pri" onclick="startTask(' + safeId + ')" style="margin-bottom:6px;width:100%"><i class="' + primaryActionIcon + '"></i> ' + primaryActionLabel + '</button>' +
      noteBtn +
      '<button class="btn" onclick="handleSkip(' + safeId + ')" style="margin-bottom:6px;width:100%"><i class="fa-solid fa-forward"></i> 跳过</button>' +
      '<button class="btn danger" onclick="handleRefuse(' + safeId + ')" style="margin-bottom:6px;width:100%"><i class="fa-solid fa-xmark"></i> 拒绝</button>' +
      (allowReplace ? '<button class="btn" onclick="showReplaceReason(' + safeId + ')" style="width:100%"><i class="fa-solid fa-shuffle"></i> 换一张</button>' : '');
    // 记住该卡的操作栏 HTML：取消接受时用它 **原样** 恢复卡片操作。
    cacheCardActions(safeId, actions);

    var wrap = documentRef.createElement('div');
    wrap.className = 'drawn-card-stage';
    var card = documentRef.createElement('div');
    card.className = 'task-card card drawn-card ' + theme + (urgent ? ' urgent' : '') + (isOneOff ? ' is-oneoff' : '');
    card.setAttribute('data-task-id', task.id);
    // data-card-type 存的是**归一后**的合法值（standard/free/micro/goal），
    // 绝不是用户/DB 里的原始字符串，因此不可能夹带 HTML。
    card.setAttribute('data-card-type', normalizeCardType(task.task_type));
    card.style.animationDelay = (idx * 0.15) + 's';

    // 横向布局：左侧任务信息，右侧操作按钮
    // corner = **内容类别**角标（原语义不变）；cardType = **独立的卡类型** 角标
    // （自由卡／微型卡／目标卡／标准卡），两者同时出现、互不替代。
    var corner = { study: '学习', exercise: '运动', work: '工作', life: '生活', other: '其他' }[task.category] || '任务';
    var cardType = cardTypeLabel(task.task_type);
    var repeatLbl = { none: '单次', daily: '每日', weekly: '每周' }[task.repeat_type] || '单次';
    var safeName = escapeHtml(task.name);
    var safeDesc = escapeHtml((task.description || '').substring(0, 150));
    var safeTagsHtml = (task.tags || []).map(function (x) { return '<span class="badge bg-gold">' + escapeHtml(x) + '</span>'; }).join('');

    var leftHtml =
      '<div class="task-card-header" style="width:100%;border-bottom:1px solid rgba(255,255,255,0.06);padding:8px 10px;background:linear-gradient(180deg,rgba(0,0,0,0.18),transparent)">' +
      '<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">' +
      '<span style="font-size:.68rem;padding:2px 8px;border-radius:8px;background:rgba(0,0,0,0.28);border:1px solid var(--card-border);color:var(--card-accent);font-family:var(--font-heading)" title="活动类别">' + corner + '</span>' +
      '<span style="font-size:.68rem;padding:2px 8px;border-radius:8px;background:rgba(0,0,0,0.28);border:1px solid var(--card-border);color:var(--gold);font-family:var(--font-heading)" title="卡类型">' + escapeHtml(cardType) + '</span>' +
      '<span style="font-size:.68rem;padding:2px 8px;border-radius:8px;background:rgba(0,0,0,0.28);border:1px solid var(--card-border);color:var(--card-accent);font-family:var(--font-heading)">P' + escapeHtml(String(task.priority == null ? '?' : task.priority)) + '</span>' +
      '</div></div>' +
      '<div style="flex:1;padding:8px 10px;display:flex;flex-direction:column;justify-content:center;min-height:0">' +
      '<div style="font-family:var(--font-heading);font-size:1.05rem;margin-bottom:6px;font-weight:600">' + safeName + '</div>' +
      '<div style="font-size:.82rem;color:var(--text-secondary);margin-bottom:6px;line-height:1.4">' + safeDesc + '</div>' +
      // 自由卡提示：本次发行的合法时长（25/55）来自 effective_minutes；
      // 没有可派发时长时 **绝不** 显示误导性的行内估时。
      (isFreeCard
        ? (freeMinutes === null
          ? '<div style="font-size:.72rem;color:var(--text-muted);margin-bottom:6px;line-height:1.4">自由卡：本次没有可用的已批准时长（25/55 分钟），暂不能开始。</div>'
          : '<div style="font-size:.72rem;color:var(--text-muted);margin-bottom:6px;line-height:1.4">自由卡：本次时长 ' + freeMinutes + ' 分钟（来自策略本次发行）；结束时请如实选择顺利或中断。</div>')
        : '') +
      '<div style="display:flex;gap:6px;flex-wrap:wrap">' +
      '<span style="font-size:.75rem;color:var(--text-muted);display:flex;align-items:center;gap:3px"><i class="fa-solid fa-clock" style="color:var(--gold);font-size:.7rem"></i>' +
        (isFreeCard
          ? (freeMinutes === null ? '时长待定' : freeMinutes + '分')
          : escapeHtml(String(task.estimated_time == null ? '?' : task.estimated_time)) + '分') +
      '</span>' +
      '<span style="font-size:.75rem;color:var(--text-muted);display:flex;align-items:center;gap:3px"><i class="fa-solid fa-repeat" style="color:var(--gold);font-size:.7rem"></i>' + repeatLbl + '</span>' +
      '</div>' +
      (safeTagsHtml ? '<div style="margin-top:6px;display:flex;gap:4px;flex-wrap:wrap">' + safeTagsHtml + '</div>' : '') +
      '</div>';

    var rightHtml =
      '<div class="drawn-card-right-panel" style="flex:1;padding:10px;display:flex;flex-direction:column;justify-content:center;align-items:stretch">' +
      actions +
      '</div>';

    card.innerHTML =
      '<div class="task-card-inner">' +
      '<div class="task-card-face task-card-back"><div class="card-back-pattern"></div><div class="card-back-emblem">\u2726</div></div>' +
      '<div class="task-card-face task-card-front">' +
      '<div style="flex:2;display:flex;flex-direction:column">' + leftHtml + '</div>' +
      '<div style="flex:1;display:flex;flex-direction:column;justify-content:center;padding:8px;border-left:1px solid rgba(255,255,255,0.06)">' + rightHtml + '</div>' +
      '</div></div>';
    card.classList.add('is-drawing');
    wrap.appendChild(card);
    var anomalySlot = documentRef.createElement('div');
    anomalySlot.className = 'm05-anomaly-slot';
    anomalySlot.setAttribute('data-m05-anomaly-slot', '1');
    wrap.appendChild(anomalySlot);

    // 双 rAF 触发动画
    raf(function () {
      raf(function () { card.classList.add('is-revealing'); });
    });
    return wrap;
  }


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
  function appendTaskFeedbackExplicitOption(container, docRef) {
    var doc = docRef || documentRef;
    if (!container || !doc) return null;
    if (container.querySelector('#taskFbOpt_dk')) return container.querySelector('#taskFbOpt_dk');
    var label = doc.createElement('label');
    label.className = 'feedback-option';
    var input = doc.createElement('input');
    input.type = 'radio';
    input.name = 'taskFbOpt';
    input.id = 'taskFbOpt_dk';
    input.value = 'dont_know_just_unwilling';
    label.appendChild(input);
    label.appendChild(doc.createTextNode(' 不知道，我就是不想做'));
    container.appendChild(label);
    return input;
  }

  return {
    renderDrawnCard: renderDrawnCard,
    playCardFlyAnimation: playCardFlyAnimation,
    playCardAnim: playCardAnim,
    flyCardToDiscard: flyCardToDiscard,
    buildTaskCardBodyHtml: buildTaskCardBodyHtml,
    buildTaskCardHtml: buildTaskCardHtml,
    appendTaskFeedbackExplicitOption: appendTaskFeedbackExplicitOption
  };
}

if (typeof window !== 'undefined') {
  window.SAL = window.SAL || {};
  window.SAL.core = window.SAL.core || {};
  window.SAL.core.cardRendererExports = {
    CARD_THEME_SYMBOLS: CARD_THEME_SYMBOLS,
    CARD_CORNER_LABELS: CARD_CORNER_LABELS,
    CARD_REPEAT_LABELS: CARD_REPEAT_LABELS,
    CARD_TYPE_LABELS: CARD_TYPE_LABELS,
    CARD_TYPE_VALUES: CARD_TYPE_VALUES,
    normalizeCardType: normalizeCardType,
    cardTypeLabel: cardTypeLabel,
    taskTextBlob: taskTextBlob,
    resolveTaskCardTheme: resolveTaskCardTheme,
    getTaskCardStatusClass: getTaskCardStatusClass,
    cardActButtons: cardActButtons,
    buildLangPatternHtml: buildLangPatternHtml,
    createCardRenderer: createCardRenderer,
  };
}
