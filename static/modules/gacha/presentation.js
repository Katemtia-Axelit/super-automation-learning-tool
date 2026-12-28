// static/modules/gacha/presentation.js - AR03-G01 真实生产 ESM owner
//
// 拥有抽卡 presentation 域两个真正有副作用的 DOM 更新：
// - refreshGachaStats(api): GET /api/gacha/statistics -> #statDraws/#statRate/#statRejects
// - updateDiscardPileVisual(api): GET /api/discard-pile -> #discardPileStack/#discardPileEmpty
// 语义与旧 static/app.js 实现逐行一致（地址/格式/舍入/静默/上限5/class/CSS var/zIndex/empty）。
// 旧 app.js 仅保留最薄 classic facade，经 dynamic import 注入 api 后委托到此。

function renderOutcomeBucket(statsBar, spanId, label, bucket) {
  var span = document.getElementById(spanId);
  if (!span) {
    span = document.createElement('span');
    span.id = spanId;
    statsBar.appendChild(span);
  }
  while (span.firstChild) span.removeChild(span.firstChild);
  span.appendChild(document.createTextNode(label + ' '));
  var strong = document.createElement('strong');
  if (bucket && typeof bucket === 'object') {
    var comp = Number(bucket.completed) || 0;
    var intr = Number(bucket.interrupted) || 0;
    strong.textContent = comp + '完成/' + intr + '中断';
  } else {
    strong.textContent = '--';
  }
  span.appendChild(strong);
}

export async function refreshGachaStats(api) {
  try {
    var r = await api('/api/gacha/statistics');
    var se = document.getElementById('statDraws');
    var sr = document.getElementById('statRate');
    var srej = document.getElementById('statRejects');
    if (se) se.textContent = r.total_draws || 0;
    if (sr) sr.textContent = r.acceptance_rate != null ? (Math.round(r.acceptance_rate) + '%') : '--';
    if (srej) srej.textContent = r.rejections || 0;

    var statsBar = document.getElementById('gachaStats');
    if (statsBar) {
      var outcomes = r && r.outcome_stats ? r.outcome_stats : null;
      renderOutcomeBucket(
        statsBar,
        'statOutcomeStudy',
        '学习',
        outcomes ? outcomes.study : null
      );
      renderOutcomeBucket(
        statsBar,
        'statOutcomeEntertainment',
        '娱乐/休息',
        outcomes ? outcomes.entertainment : null
      );
      renderOutcomeBucket(
        statsBar,
        'statOutcomeUnclassified',
        '未分类结果',
        outcomes ? outcomes.unclassified : null
      );
    }
  } catch (e) { /* 统计失败不阻塞 */ }
}

export async function updateDiscardPileVisual(api) {
  try {
    var items = await api('/api/discard-pile');
    var stack = document.getElementById('discardPileStack');
    var empty = document.getElementById('discardPileEmpty');
    if (!stack) return;
    // 移除所有视觉卡
    stack.querySelectorAll('.discard-pile-visual-card').forEach(function (el) { el.remove(); });
    // 显示空状态或堆叠卡
    if (empty) empty.style.display = items && items.length > 0 ? 'none' : 'flex';
    if (items && items.length > 0) {
      var show = Math.min(items.length, 5);
      for (var i = 0; i < show; i++) {
        var card = document.createElement('div');
        card.className = 'discard-pile-visual-card discard-pile-card';
        card.style.setProperty('--di', i);
        card.style.zIndex = i;
        stack.appendChild(card);
      }
    }
  } catch (e) { /* ignore */ }
}

export function renderAnomalyHint(hint, container) {
  var doc = typeof document !== 'undefined' ? document : null;
  if (!doc) return null;
  var host = container || doc.getElementById('gachaResult');
  if (!host) return null;
  var bar = host.querySelector ? host.querySelector('.m05-anomaly-hint') : null;
  if (!hint || !hint.message) {
    if (bar && bar.parentNode) bar.parentNode.removeChild(bar);
    return null;
  }
  if (!bar) {
    bar = doc.createElement('div');
    bar.className = 'm05-anomaly-hint card mt8';
    bar.setAttribute('role', 'status');
    bar.setAttribute('data-anomaly-key', String(hint.anomaly_key || ''));
    host.appendChild(bar);
  } else {
    bar.setAttribute('data-anomaly-key', String(hint.anomaly_key || ''));
  }
  while (bar.firstChild) bar.removeChild(bar.firstChild);

  var textWrap = doc.createElement('div');
  textWrap.style.cssText = 'display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding:8px 12px;font-size:0.85rem;';
  var msgSpan = doc.createElement('span');
  msgSpan.textContent = String(hint.message);
  textWrap.appendChild(msgSpan);

  var actions = doc.createElement('span');
  actions.style.cssText = 'display:inline-flex;gap:6px;align-items:center;';

  var talkBtn = doc.createElement('button');
  talkBtn.type = 'button';
  talkBtn.className = 'btn sm';
  talkBtn.setAttribute('data-m05-open-workbench', '1');
  talkBtn.textContent = '和 Agent 聊聊';
  actions.appendChild(talkBtn);

  var dismissBtn = doc.createElement('button');
  dismissBtn.type = 'button';
  dismissBtn.className = 'btn sm';
  dismissBtn.setAttribute('data-m05-dismiss-hint', '1');
  dismissBtn.textContent = '知道了';
  dismissBtn.addEventListener('click', function () {
    if (bar && bar.parentNode) bar.parentNode.removeChild(bar);
  });
  actions.appendChild(dismissBtn);

  textWrap.appendChild(actions);
  bar.appendChild(textWrap);
  return bar;
}
