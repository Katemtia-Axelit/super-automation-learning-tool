// static/modules/agent/index.js - M05 Agent 对话与策略复盘工作台 ESM owner
//
// 职责：
//   - 在「设置」页 #agentReadonlyPanel 及抽卡轻提示条入口打开工作台模态 #agentWorkbenchModal；
//   - 只读拉取 GET /api/agent-policy/context、/api/agent-policy/status、
//     /api/agent-policy/rollback-info，生成可预览/可复制的脱敏 Markdown 上下文包；
//   - 粘贴外部 Agent 回复 JSON 后调用 POST /api/agent-policy/preview（仅校验与 prepare，
//     绝不自动发布或自动回滚，绝不写 data/agent-policy/latest.json）；
//   - 用户独立勾选确认并点击「批准发布」/「生成回滚请求摘要」时，生成待 Controller
//     核对的摘要文本，清晰提示需经受控发布器与真实对话批准证据生效。
//
// 约束：
//   - 绝不调用外部 LLM API；
//   - 绝不写 window.<x> = 全局可写状态；
//   - 不导入其它 modules/* 的内部文件。

function defaultDeps() {
  var win = typeof window !== 'undefined' ? window : {};
  return {
    documentRef: typeof document !== 'undefined' ? document : null,
    api: typeof win.api === 'function' ? win.api : null,
    toast: typeof win.toast === 'function' ? win.toast : function () {},
    showModal: typeof win.showModal === 'function' ? win.showModal : function (id) {
      var el = typeof document !== 'undefined' ? document.getElementById(id) : null;
      if (el) el.classList.remove('hidden');
    },
    closeModal: typeof win.closeModal === 'function' ? win.closeModal : function (id) {
      var el = typeof document !== 'undefined' ? document.getElementById(id) : null;
      if (el) el.classList.add('hidden');
    },
    escapeHtml: typeof win.escapeHtml === 'function'
      ? win.escapeHtml
      : function (s) {
        return String(s == null ? '' : s)
          .replace(/&/g, '&amp;')
          .replace(/</g, '&lt;')
          .replace(/>/g, '&gt;')
          .replace(/"/g, '&quot;');
      }
  };
}

function extractProposalJson(rawText) {
  var text = String(rawText == null ? '' : rawText).trim();
  if (!text) return { error: '请先粘贴 Agent 返回的策略提案 JSON' };
  var fenced = /```(?:json)?\s*\n?([\s\S]*?)\n?```/i.exec(text);
  var candidate = fenced ? fenced[1].trim() : text;
  try {
    var parsed = JSON.parse(candidate);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return { error: '提案必须是 JSON 对象' };
    }
    return { proposal: parsed };
  } catch (e) {
    return { error: '提案 JSON 解析失败，请检查格式' };
  }
}

export function buildWorkbenchMarkdown(ctx, scenario) {
  var data = ctx && typeof ctx === 'object' ? ctx : {};
  var summary = data.all_time_summary && typeof data.all_time_summary === 'object' ? data.all_time_summary : {};
  var policy = data.policy && typeof data.policy === 'object' ? data.policy : {};
  var recent = data.recent_events && typeof data.recent_events === 'object' ? data.recent_events : {};
  var historyVersions = Array.isArray(policy.history_versions)
    ? policy.history_versions.filter(function (h) { return h && typeof h === 'object'; })
    : [];
  var rawBreakdown = summary.task_feedback_breakdown;
  var breakdownEntries = rawBreakdown && typeof rawBreakdown === 'object' && !Array.isArray(rawBreakdown)
    ? Object.keys(rawBreakdown).sort().map(function (k) { return k + '=' + (rawBreakdown[k] != null ? rawBreakdown[k] : 0); })
    : [];
  var breakdownText = breakdownEntries.length ? breakdownEntries.join('，') : '暂无';
  var rejections = Array.isArray(recent.rejections) ? recent.rejections : [];
  var anomalies = Array.isArray(recent.anomalies) ? recent.anomalies : [];
  var feedbacks = Array.isArray(recent.m05_feedback) ? recent.m05_feedback : [];
  var taskFeedbackEvents = Array.isArray(recent.task_feedback_events)
    ? recent.task_feedback_events.filter(function (ev) { return ev && typeof ev === 'object'; })
    : [];

  var scenarioTitles = {
    initial_steward: '初次管家引导（建立初始个人策略）',
    policy_review: '策略复盘与微调（基于近 7 天真实记录）',
    refusal_consultation: '长期拒绝原因咨询（探索真实障碍，不做诊断）'
  };
  var scenarioTitle = scenarioTitles[scenario] || scenarioTitles.policy_review;

  var lines = [];
  lines.push('# 超级自动化学习工具 · Agent 讨论上下文');
  lines.push('');
  lines.push('- 场景：' + scenarioTitle);
  lines.push('- 生成时间：' + (data.generated_at || '-'));
  lines.push('- 数据完整度：' + (data.completeness || 'unknown'));
  lines.push('- 当前策略：' + (policy.initialized ? ('已批准版本 ' + (policy.version || '-')) : '未初始化/待批准'));
  if (data.privacy_notice) {
    lines.push('- 隐私说明：' + data.privacy_notice);
  }
  lines.push('');
  lines.push('## 策略历史版本');
  if (!historyVersions.length) {
    lines.push('- 暂无历史版本');
  } else {
    historyVersions.forEach(function (h) {
      var ver = h.version || '-';
      var prev = h.previous_version || '无';
      var eff = h.effect_summary || '-';
      var pubAt = h.published_at || '-';
      lines.push('- 版本 ' + ver + '（前序：' + prev + '） 效果摘要：' + eff + ' @ ' + pubAt);
    });
  }
  lines.push('');
  lines.push('## 全历史摘要');
  lines.push('- 总抽卡数：' + (summary.total_draws || 0) + '，已接受：' + (summary.total_accepted || 0));
  lines.push('- 换牌拒绝总计：' + (summary.total_rejections || 0));
  lines.push('- 异常线索数：' + (summary.m05_anomaly_count || 0) + '，显式反馈数：' + (summary.m05_feedback_count || 0));
  lines.push('- 任务反馈事件总计：' + (summary.task_feedback_event_count || 0) + '（分类分布：' + breakdownText + '）');
  lines.push('');
  lines.push('## 最近 ' + (data.days || 7) + ' 天事件与线索');

  if (data.empty) {
    lines.push('- ' + (data.guidance || '当前没有可用的历史记录，请向用户询问，不得虚构。'));
  } else {
    if (anomalies.length) {
      lines.push('### 异常线索（仅供讨论参考，不是心理诊断）');
      anomalies.forEach(function (a) {
        lines.push('- [' + (a.anomaly_type || '-') + '] ' + (a.summary || '') + ' (' + (a.created_at || '') + ')');
      });
    }
    if (rejections.length) {
      lines.push('### 近期换牌记录');
      rejections.slice(0, 20).forEach(function (r) {
        lines.push('- task#' + r.task_id + ' [' + (r.category || '未分类') + '] 理由=' + r.reason + ' @ ' + (r.timestamp || ''));
      });
    }
    if (feedbacks.length) {
      lines.push('### 近期显式反馈');
      feedbacks.slice(0, 20).forEach(function (f) {
        lines.push('- task#' + f.task_id + ' (' + f.event_type + ') 选择=' + f.selected_reason + (f.note ? (' 备注=' + f.note) : ''));
      });
    }
    if (taskFeedbackEvents.length) {
      lines.push('### 近期任务反馈事件');
      taskFeedbackEvents.slice(0, 20).forEach(function (ev) {
        var taskLabel = ev.task_id != null && ev.task_id !== '' ? ('task#' + ev.task_id) : 'task#-';
        var evtType = ev.event_type || '-';
        var status = ev.completion_status || '-';
        var category = ev.category || '未分类';
        var reasonParts = [];
        if (ev.reason_category) reasonParts.push(String(ev.reason_category));
        if (ev.reason_detail) reasonParts.push(String(ev.reason_detail));
        var reasonText = reasonParts.length ? reasonParts.join(' / ') : '-';
        var createdAt = ev.created_at || '-';
        lines.push(
          '- ' + taskLabel +
          ' [' + category + ']' +
          ' 事件=' + evtType +
          ' 状态=' + status +
          ' 原因=' + reasonText +
          ' @ ' + createdAt
        );
      });
    }
  }

  lines.push('');
  lines.push('## 提案格式约束');
  lines.push('- 仅输出 V1 JSON 提案，含 schema_version=1（严格整数）、version（非空纯文本）、effect_summary（面向用户的预期效果说明）、weights（对象，值域 [0, 1]）、policy（对象，不得覆盖受控托管字段）；');
  lines.push('- 权重维度正交：category:<内容类别> 与 card_type:<free|micro|goal|standard> 不可混用；1.0 为中性基准，0 为停发，(0,1) 为相对压低，只讲预期效果不问用户调系数；');
  lines.push('- 必须先经用户明确批准并由受控发布器（scripts/agent_policy_publisher.py）处理后方可生效；禁止自动发布，提案中自称的 approved_by_user/approved_at/approval 字段会被忽略。');
  return lines.join('\n');
}

export function createAgentWorkbenchOwner(deps) {
  var d = Object.assign(defaultDeps(), deps || {});
  var doc = d.documentRef;
  var api = d.api;
  var toast = d.toast;
  var showModal = d.showModal;
  var closeModal = d.closeModal;
  var escapeHtml = d.escapeHtml;

  var state = {
    scenario: 'policy_review',
    contextData: null,
    rollbackData: null,
    lastPreview: null,
    lastProposalRaw: null,
    bound: false
  };

  function byId(id) {
    return doc ? doc.getElementById(id) : null;
  }

  function renderContextPreview() {
    var view = byId('agentWorkbenchContextView');
    var statusInfo = byId('agentWorkbenchStatusInfo');
    if (statusInfo) {
      if (!state.contextData) {
        statusInfo.textContent = '上下文尚未加载';
      } else {
        var pol = state.contextData.policy || {};
        var emptyLabel = state.contextData.empty ? '空历史（请向用户询问，不得虚构）' : '已加载近 ' + (state.contextData.days || 7) + ' 天结构化摘要';
        statusInfo.textContent = '策略状态：' + (pol.initialized ? ('版本 ' + pol.version) : '未初始化') + ' · ' + emptyLabel;
      }
    }
    if (view) {
      view.value = state.contextData ? buildWorkbenchMarkdown(state.contextData, state.scenario) : '';
    }
  }

  function renderRollbackInfo() {
    var box = byId('agentWorkbenchRollbackList');
    var sel = byId('agentWorkbenchRollbackSelect');
    var btn = byId('agentWorkbenchRollbackReqBtn');
    if (!box) return;
    var rb = state.rollbackData;
    if (!rb) {
      box.innerHTML = '<p style="color:var(--text-muted);font-size:.82rem">尚未加载回滚信息</p>';
      if (btn) btn.disabled = true;
      return;
    }
    var candidates = Array.isArray(rb.rollback_candidates) ? rb.rollback_candidates : [];
    var lockText = (rb.lock && rb.lock.locked)
      ? ('发布锁占用中：' + (rb.lock.detail || ''))
      : '无发布锁';
    var currentVer = rb.current && rb.current.version ? rb.current.version : '无';
    box.innerHTML =
      '<div style="font-size:.82rem;color:var(--text-secondary)">当前版本：<strong>' + escapeHtml(currentVer) +
      '</strong> · 锁状态：' + escapeHtml(lockText) + ' · 可回滚历史版本数：' + candidates.length + '</div>';

    if (sel) {
      sel.innerHTML = '';
      if (!candidates.length) {
        var emptyOpt = doc.createElement('option');
        emptyOpt.value = '';
        emptyOpt.textContent = '暂无可回滚历史版本';
        sel.appendChild(emptyOpt);
        if (btn) btn.disabled = true;
      } else {
        candidates.forEach(function (item) {
          var opt = doc.createElement('option');
          opt.value = String(item.version || '');
          opt.textContent = String(item.version || '-') + (item.effect_summary ? (' — ' + item.effect_summary.slice(0, 40)) : '');
          sel.appendChild(opt);
        });
        if (btn) btn.disabled = false;
      }
    }
  }

  function renderPreviewResult(preview, errMsg) {
    var box = byId('agentWorkbenchPreviewResult');
    var approvalSec = byId('agentWorkbenchApprovalSection');
    var approvalReceipt = byId('agentWorkbenchApprovalReceipt');
    var confirmChk = byId('agentWorkbenchApproveConfirm');
    if (approvalReceipt) approvalReceipt.textContent = '';
    if (confirmChk) confirmChk.checked = false;

    if (!box) return;
    if (errMsg || !preview || !preview.ok) {
      if (approvalSec) approvalSec.classList.add('hidden');
      box.innerHTML = '<div style="color:var(--red);font-size:.85rem">校验未通过：' +
        escapeHtml(errMsg || (preview && (preview.detail || preview.error)) || '未知错误') + '</div>';
      return;
    }

    var changes = Array.isArray(preview.weight_changes) ? preview.weight_changes : [];
    var changesHtml = changes.length
      ? ('<ul>' + changes.map(function (c) {
        return '<li><code>' + escapeHtml(c.key) + '</code>：' + escapeHtml(c.effect) + '</li>';
      }).join('') + '</ul>')
      : '<p style="color:var(--text-muted);font-size:.8rem">未调整权重（仅调整策略配置字段）</p>';

    var warnings = Array.isArray(preview.warnings) && preview.warnings.length
      ? ('<div style="color:var(--gold);font-size:.8rem;margin-top:4px">提示：' + escapeHtml(preview.warnings.join('；')) + '</div>')
      : '';

    box.innerHTML =
      '<div style="font-size:.85rem">' +
      '<div><strong>目标版本：</strong>' + escapeHtml(preview.proposed_version) +
      '（当前：' + escapeHtml(preview.current_version || '无') + '）</div>' +
      '<div><strong>预期效果说明：</strong>' + escapeHtml(preview.effect_summary) + '</div>' +
      '<div><strong>维度对照：</strong>' + changesHtml + '</div>' +
      '<div style="font-size:.78rem;color:var(--text-muted)">提案指纹：<code>' + escapeHtml(preview.proposal_sha256) + '</code> · authorized=' + String(Boolean(preview.authorized)) + '</div>' +
      warnings +
      '</div>';

    if (approvalSec) approvalSec.classList.remove('hidden');
  }

  async function refreshContext() {
    if (!api) return null;
    try {
      var results = await Promise.all([
        api('/api/agent-policy/context?days=7'),
        api('/api/agent-policy/rollback-info')
      ]);
      state.contextData = results[0];
      state.rollbackData = results[1];
      renderContextPreview();
      renderRollbackInfo();
      return state.contextData;
    } catch (e) {
      toast((e && e.message) || '上下文加载失败', 'err');
      return null;
    }
  }

  async function openModal(scenario) {
    if (scenario) {
      state.scenario = scenario;
      var sel = byId('agentWorkbenchScenario');
      if (sel) sel.value = scenario;
    }
    var approvalSec = byId('agentWorkbenchApprovalSection');
    if (approvalSec && !state.lastPreview) approvalSec.classList.add('hidden');
    var fallback = byId('agentWorkbenchCopyFallback');
    if (fallback) fallback.classList.add('hidden');
    showModal('agentWorkbenchModal');
    await refreshContext();
  }

  function closeModal_() {
    closeModal('agentWorkbenchModal');
  }

  async function copyText(mode) {
    if (!state.contextData) await refreshContext();
    var text = '';
    if (mode === 'data') {
      text = JSON.stringify(state.contextData || {}, null, 2);
    } else {
      text = buildWorkbenchMarkdown(state.contextData || {}, state.scenario);
    }

    var fallback = byId('agentWorkbenchCopyFallback');
    var view = byId('agentWorkbenchContextView');
    if (view && mode === 'full') view.value = text;

    var nav = typeof navigator !== 'undefined' ? navigator : null;
    if (nav && nav.clipboard && typeof nav.clipboard.writeText === 'function') {
      try {
        await nav.clipboard.writeText(text);
        if (fallback) fallback.classList.add('hidden');
        toast(mode === 'data' ? '已复制数据包' : '已复制完整提示词', 'suc');
        return { copied: true, fallback: false };
      } catch (e) {
        /* 剪贴板权限拒绝时走下方手动复制降级 */
      }
    }

    if (fallback) {
      fallback.classList.remove('hidden');
      var fbArea = byId('agentWorkbenchCopyFallbackText');
      if (fbArea) {
        fbArea.value = text;
        fbArea.focus();
        fbArea.select();
      }
    } else if (view) {
      view.focus();
      view.select();
    }
    toast('剪贴板不可用，请从下方文本框手动全选复制', 'inf');
    return { copied: false, fallback: true };
  }

  async function previewProposal() {
    var input = byId('agentWorkbenchProposalInput');
    var raw = input ? input.value : '';
    var extracted = extractProposalJson(raw);
    if (extracted.error) {
      state.lastPreview = null;
      state.lastProposalRaw = null;
      renderPreviewResult(null, extracted.error);
      return null;
    }
    if (!api) return null;
    try {
      var res = await api('/api/agent-policy/preview', {
        method: 'POST',
        body: JSON.stringify(extracted.proposal)
      });
      state.lastPreview = res;
      state.lastProposalRaw = extracted.proposal;
      renderPreviewResult(res, null);
      return res;
    } catch (e) {
      state.lastPreview = null;
      state.lastProposalRaw = null;
      renderPreviewResult(null, (e && e.message) || '提案预览失败');
      return null;
    }
  }

  function generateApprovalSummary() {
    var receipt = byId('agentWorkbenchApprovalReceipt');
    var confirmChk = byId('agentWorkbenchApproveConfirm');
    if (!state.lastPreview || !state.lastPreview.ok) {
      toast('请先通过提案效果预览', 'err');
      return null;
    }
    if (!confirmChk || !confirmChk.checked) {
      toast('请先勾选明确批准确认框', 'err');
      return null;
    }
    var summaryObj = {
      type: 'pending_controller_publish_approval',
      proposal_sha256: state.lastPreview.proposal_sha256,
      proposed_version: state.lastPreview.proposed_version,
      current_version: state.lastPreview.current_version || null,
      effect_summary: state.lastPreview.effect_summary,
      clicked_at: new Date().toISOString(),
      confirmation_text: '用户已确认以上效果预览，请求经受控发布器与真实批准证据发布此策略提案',
      status: '需经受控发布器与用户批准证据后生效（未直接写入 latest.json）'
    };
    if (receipt) {
      receipt.textContent = JSON.stringify(summaryObj, null, 2);
    }
    toast('已生成待 Controller 核对的发布请求摘要（尚未写入正式策略）', 'inf');
    return summaryObj;
  }

  function generateRollbackSummary() {
    var sel = byId('agentWorkbenchRollbackSelect');
    var box = byId('agentWorkbenchRollbackReceipt');
    var targetVersion = sel ? sel.value : '';
    if (!targetVersion) {
      toast('没有可回滚的历史版本', 'err');
      return null;
    }
    var summaryObj = {
      type: 'pending_controller_rollback_request',
      target_version: targetVersion,
      current_version: state.rollbackData && state.rollbackData.current ? state.rollbackData.current.version : null,
      clicked_at: new Date().toISOString(),
      confirmation_text: '用户请求回滚到历史已批准版本 ' + targetVersion,
      status: '需经受控发布器（rollback）与用户批准证据后生效（本界面不自动回滚）'
    };
    if (box) {
      box.textContent = JSON.stringify(summaryObj, null, 2);
    }
    toast('已生成待核对的回滚请求摘要', 'inf');
    return summaryObj;
  }

  function bindEvents() {
    if (state.bound || !doc) return;
    state.bound = true;

    var on = function (id, evt, fn) {
      var el = byId(id);
      if (el && typeof el.addEventListener === 'function') el.addEventListener(evt, fn);
    };

    on('agentWorkbenchOpenBtn', 'click', function () { openModal(); });
    on('agentWorkbenchCloseBtn', 'click', closeModal_);
    on('agentWorkbenchRefreshCtxBtn', 'click', refreshContext);
    on('agentWorkbenchScenario', 'change', function (ev) {
      state.scenario = ev.target.value || 'policy_review';
      renderContextPreview();
    });
    on('agentWorkbenchCopyFullBtn', 'click', function () { copyText('full'); });
    on('agentWorkbenchCopyDataBtn', 'click', function () { copyText('data'); });
    on('agentWorkbenchPreviewBtn', 'click', previewProposal);
    on('agentWorkbenchApproveBtn', 'click', generateApprovalSummary);
    on('agentWorkbenchRollbackReqBtn', 'click', generateRollbackSummary);

    doc.addEventListener('click', function (ev) {
      var target = ev.target;
      if (!target || typeof target.closest !== 'function') return;
      if (target.closest('[data-m05-open-workbench]')) {
        openModal('refusal_consultation');
      }
    });
  }

  return {
    openModal: openModal,
    closeModal: closeModal_,
    refreshContext: refreshContext,
    copyText: copyText,
    previewProposal: previewProposal,
    generateApprovalSummary: generateApprovalSummary,
    generateRollbackSummary: generateRollbackSummary,
    bindEvents: bindEvents,
    getState: function () {
      return {
        scenario: state.scenario,
        hasContext: !!state.contextData,
        hasPreview: !!(state.lastPreview && state.lastPreview.ok),
        lastPreviewDigest: state.lastPreview ? state.lastPreview.proposal_sha256 : null
      };
    }
  };
}

if (typeof document !== 'undefined') {
  var _bootWorkbench = function () {
    var owner = createAgentWorkbenchOwner();
    owner.bindEvents();
  };
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', _bootWorkbench);
  } else {
    _bootWorkbench();
  }
}

export default {
  createAgentWorkbenchOwner: createAgentWorkbenchOwner,
  buildWorkbenchMarkdown: buildWorkbenchMarkdown
};
