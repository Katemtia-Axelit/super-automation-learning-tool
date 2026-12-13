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

/**
 * 创建卡面渲染器。
 * @param {Object} deps 见文件头说明
 * @returns {{renderDrawnCard: Function, playCardFlyAnimation: Function}}
 */
export function createCardRenderer(deps) {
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
          : '<div style="font-size:.72rem;color:var(--text-muted);margin-bottom:6px;line-height:1.4">自由卡：本次时长 ' + freeMinutes + ' 分钟（来自策略本次发行）；结束时的顺利/中断反馈即将上线。</div>')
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

    // 双 rAF 触发动画
    raf(function () {
      raf(function () { card.classList.add('is-revealing'); });
    });
    return wrap;
  }

  return {
    renderDrawnCard: renderDrawnCard,
    playCardFlyAnimation: playCardFlyAnimation
  };
}
