// static/modules/exam-bank/presentation.js - 本地题库纯渲染视图层（XSS 安全，无全局状态）

function safeEscape(escapeHtml, value) {
  if (typeof escapeHtml === 'function') return escapeHtml(value);
  return String(value == null ? '' : value)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

var TYPE_LABELS = {
  single: '单选',
  multiple: '多选',
  boolean: '判断',
  short_answer: '简答',
  essay: '论述',
  material: '材料'
};

var HINT_STATE_LABELS = {
  independent: '独立作答（未请求提示）',
  hinted: '已使用提示（服务端记录）',
  unknown: '未知（会话缺失/未受信任）'
};

var GRADING_STATUS_LABELS = {
  graded: '已自动判分',
  pending_review: '待人工复核（未计客观分）',
  unscored: '未评分'
};

function formatAnswerDisplay(ans) {
  if (ans == null) return '-';
  if (Array.isArray(ans)) return ans.join(', ');
  if (typeof ans === 'object') return JSON.stringify(ans);
  return String(ans);
}

function formatConfidenceDisplay(val) {
  if (val === null || val === undefined || val === '') return '未填写';
  return String(val);
}

function formatSelfEvaluationDisplay(val) {
  if (val === null || val === undefined) return '未填写';
  if (val === true) return 'true（自评正确）';
  if (val === false) return 'false（自评错误）';
  return String(val);
}

function formatErrorReasonDisplay(val, escapeHtml) {
  if (val === null || val === undefined || val === '') return '未填写';
  return safeEscape(escapeHtml, val);
}

export function renderQuestionList(questions, escapeHtml) {
  if (!Array.isArray(questions) || !questions.length) {
    return '<div class="empty-state"><i class="fa-solid fa-inbox"></i><p>暂无已导入题目，可粘贴本地 JSON 导入或载入合成示例</p></div>';
  }
  return questions.map(function (q) {
    var esc = function (v) { return safeEscape(escapeHtml, v); };
    var tagsHtml = Array.isArray(q.tags) && q.tags.length
      ? q.tags.map(function (t) { return '<span class="badge bg-blue">' + esc(t) + '</span>'; }).join('')
      : '<span class="badge bg-purple">无标签</span>';
    var rightsBadge = q.rights_status === 'unknown'
      ? '<span class="badge bg-red">未知版权 · 私有</span>'
      : '<span class="badge bg-green">' + esc(q.rights_status) + ' · ' + esc(q.visibility) + '</span>';
    var refBadge = q.has_reference
      ? '<span class="badge bg-gold">含参考答案（提交前隐藏）</span>'
      : '<span class="badge bg-purple">无参考答案（将待复核）</span>';

    return '<div class="card mb8" data-eb-question-id="' + esc(q.id) + '">' +
      '<div class="card-head">' +
      '<div>' +
      '<div class="card-title">' + esc(q.question_key) + ' <span class="badge bg-gold">v' + esc(q.version) + '</span></div>' +
      '<div class="card-meta">' + esc(TYPE_LABELS[q.question_type] || q.question_type) +
      ' · 章节：' + esc(q.chapter || '未分章') + '</div>' +
      '</div>' +
      '<div class="flex gap8 wrap">' + rightsBadge + refBadge + '</div>' +
      '</div>' +
      '<div class="card-body">' + esc(q.stem) + '</div>' +
      '<div class="mt8">' + tagsHtml + '</div>' +
      '</div>';
  }).join('');
}

export function renderMistakesList(mistakes, escapeHtml) {
  if (!Array.isArray(mistakes) || !mistakes.length) {
    return '<p style="color:var(--text-muted);font-size:0.85rem">当前无错题记录</p>';
  }
  return mistakes.map(function (m) {
    var esc = function (v) { return safeEscape(escapeHtml, v); };
    var att = m.latest_attempt || {};
    var tagsHtml = Array.isArray(m.tags)
      ? m.tags.map(function (t) { return '<span class="badge bg-blue">' + esc(t) + '</span>'; }).join('')
      : '';
    return '<div class="card mb8" data-eb-mistake-id="' + esc(m.id) + '">' +
      '<div class="card-head">' +
      '<div><div class="card-title">' + esc(m.question_key) + ' (v' + esc(m.version) + ')</div>' +
      '<div class="card-meta">章节：' + esc(m.chapter || '未分章') +
      ' · 最近作答：' + esc(formatAnswerDisplay(att.submitted_answer)) +
      ' · 提示状态：' + esc(att.hint_state_snapshot || 'unknown') + '</div></div>' +
      '<span class="badge bg-red">待巩固</span>' +
      '</div>' +
      '<div class="card-body">' + esc(m.stem) + '</div>' +
      '<div class="mt8">' + tagsHtml + '</div>' +
      '</div>';
  }).join('');
}

function renderAnswerInput(q, escapeHtml) {
  var esc = function (v) { return safeEscape(escapeHtml, v); };
  var qid = esc(q.id);
  var opts = Array.isArray(q.options) ? q.options : [];
  if (q.question_type === 'single' || q.question_type === 'boolean') {
    return '<div class="mt8">' + opts.map(function (o, idx) {
      var inputId = 'eb_opt_' + qid + '_' + idx;
      return '<label class="feedback-option" for="' + inputId + '">' +
        '<input type="radio" id="' + inputId + '" name="eb_ans_' + qid + '" value="' + esc(o.key) + '"> ' +
        '<strong>' + esc(o.key) + '.</strong> ' + esc(o.text) +
        '</label>';
    }).join('') + '</div>';
  }
  if (q.question_type === 'multiple') {
    return '<div class="mt8">' + opts.map(function (o, idx) {
      var inputId = 'eb_opt_' + qid + '_' + idx;
      return '<label class="feedback-option" for="' + inputId + '">' +
        '<input type="checkbox" id="' + inputId + '" name="eb_ans_' + qid + '" value="' + esc(o.key) + '"> ' +
        '<strong>' + esc(o.key) + '.</strong> ' + esc(o.text) +
        '</label>';
    }).join('') + '</div>';
  }
  return '<div class="form-group mt8">' +
    '<label for="eb_text_' + qid + '">作答内容（主观/材料题提交后不自动判分，保持待人工复核）</label>' +
    '<textarea id="eb_text_' + qid + '" class="full-width" rows="3" placeholder="请输入你的作答或分析..."></textarea>' +
    '</div>';
}

function renderMetadataInputs(q, escapeHtml) {
  var esc = function (v) { return safeEscape(escapeHtml, v); };
  var qid = esc(q.id);
  return '<div class="mt8" data-eb-meta-inputs="' + qid + '">' +
    '<div class="card-meta mb8">可选自报元数据（不影响确定性判分或提示状态，留空表示未填写）</div>' +
    '<div class="flex gap8 wrap ac">' +
    '<label for="eb_conf_' + qid + '">把握度(0-1)：' +
    '<input type="number" id="eb_conf_' + qid + '" min="0" max="1" step="0.05" placeholder="留空" style="width:90px">' +
    '</label>' +
    '<label for="eb_self_eval_' + qid + '">自评：' +
    '<select id="eb_self_eval_' + qid + '">' +
    '<option value="">未填写</option>' +
    '<option value="true">自评正确 (true)</option>' +
    '<option value="false">自评错误 (false)</option>' +
    '</select>' +
    '</label>' +
    '<input type="text" id="eb_err_reason_' + qid + '" maxlength="500" placeholder="错因/备注（可选，最多500字）" style="flex:1;min-width:180px">' +
    '</div>' +
    '</div>';
}

function renderAttemptResult(q, attempt, escapeHtml) {
  var esc = function (v) { return safeEscape(escapeHtml, v); };
  var status = attempt.effective_grading_status || attempt.grading_status;
  var isCorrect = attempt.effective_is_correct;
  var statusBadgeCls = status !== 'graded'
    ? 'bg-purple'
    : (isCorrect === 1 ? 'bg-green' : 'bg-red');
  var statusText = status !== 'graded'
    ? (GRADING_STATUS_LABELS[status] || status)
    : (isCorrect === 1 ? '回答正确（1 分）' : '回答错误（0 分）');

  var corrections = Array.isArray(attempt.corrections) ? attempt.corrections : [];
  var corrHtml = corrections.length
    ? '<div class="mt8">' + corrections.map(function (c) {
      var origMeta = c.original_attempt_metadata;
      var origMetaHtml = origMeta && typeof origMeta === 'object'
        ? '（原元数据：把握度 ' + esc(formatConfidenceDisplay(origMeta.confidence)) +
          ' / 自评 ' + esc(formatSelfEvaluationDisplay(origMeta.self_evaluation)) +
          ' / 错因 ' + formatErrorReasonDisplay(origMeta.error_reason, escapeHtml) + '）'
        : '';
      return '<div class="card-meta">更正事件 <code>' + esc(c.event_id) +
        '</code>（原事件 <code>' + esc(c.correction_of_event_id) + '</code>）：' +
        esc(c.reason || '') + (c.review_note ? (' — ' + esc(c.review_note)) : '') + origMetaHtml + '</div>';
    }).join('') + '</div>'
    : '';

  var metaHtml = '<div class="card-meta mt8" data-eb-attempt-meta="' + esc(attempt.attempt_id) + '">' +
    '自报元数据：把握度 <code>' + esc(formatConfidenceDisplay(attempt.confidence)) + '</code>' +
    ' · 自评 <code>' + esc(formatSelfEvaluationDisplay(attempt.self_evaluation)) + '</code>' +
    ' · 错因 <span data-eb-meta-reason="' + esc(attempt.attempt_id) + '">' +
    formatErrorReasonDisplay(attempt.error_reason, escapeHtml) + '</span>' +
    '</div>';

  var latestEventId = attempt.latest_event_id || attempt.root_event_id || '';
  var canCorrect = !!latestEventId;

  return '<div class="card mt8" data-eb-attempt-result="' + esc(attempt.attempt_id) + '">' +
    '<div class="flex gap8 wrap ac sb">' +
    '<span class="badge ' + statusBadgeCls + '">' + esc(statusText) + '</span>' +
    '<span class="card-meta">提示快照：<code>' + esc(attempt.hint_state_snapshot) + '</code>' +
    ' · 会话信任：<code>' + esc(attempt.session_trust_snapshot) + '</code>' +
    ' · M03 记录 #' + esc(attempt.m03_record_id != null ? attempt.m03_record_id : '-') + '</span>' +
    '</div>' +
    '<div class="card-body mt8">' +
    '<div><strong>你的作答：</strong>' + esc(formatAnswerDisplay(attempt.submitted_answer)) + '</div>' +
    '<div><strong>参考答案（仅提交后揭晓）：</strong>' +
    (q.reference_answer != null ? esc(formatAnswerDisplay(q.reference_answer)) : '无参考答案（待人工复核）') + '</div>' +
    (q.explanation ? ('<div><strong>解析：</strong>' + esc(q.explanation) + '</div>') : '') +
    metaHtml +
    '</div>' +
    corrHtml +
    (canCorrect ? (
      '<div class="mt8">' +
      '<button type="button" class="btn sm" data-eb-correct-toggle="' + esc(q.id) + '" data-eb-event-id="' + esc(latestEventId) + '">追加更正事件</button>' +
      '<div class="hidden mt8" id="ebCorrectBox_' + esc(q.id) + '">' +
      '<div class="flex gap8 wrap ac">' +
      '<select id="ebCorrStatus_' + esc(q.id) + '">' +
      '<option value="graded">graded（已复核判分）</option>' +
      '<option value="pending_review">pending_review（待复核）</option>' +
      '</select>' +
      '<select id="ebCorrCorrect_' + esc(q.id) + '">' +
      '<option value="1">正确 (1)</option>' +
      '<option value="0">错误 (0)</option>' +
      '<option value="null">不评对错</option>' +
      '</select>' +
      '<input type="text" id="ebCorrReason_' + esc(q.id) + '" placeholder="更正理由（必填）" style="flex:1;min-width:160px">' +
      '<button type="button" class="btn pri sm" data-eb-correct-submit="' + esc(q.id) + '" data-eb-target-event="' + esc(latestEventId) + '">确认更正</button>' +
      '</div>' +
      '</div>' +
      '</div>'
    ) : '') +
    '</div>';
}

export function renderSessionPanel(session, hintCuesByQuestion, escapeHtml) {
  if (!session) {
    return '<div class="empty-state"><i class="fa-solid fa-pen-to-square"></i><p>选择练习模式后点击「开始练习」，作答前不展示参考答案</p></div>';
  }
  var esc = function (v) { return safeEscape(escapeHtml, v); };
  var hintLabel = HINT_STATE_LABELS[session.hint_state] || session.hint_state;
  var hintBadgeClass = session.hint_state === 'independent' ? 'bg-green' : 'bg-gold';

  var header = '<div class="card mb16" id="ebSessionHeader">' +
    '<div class="flex gap8 wrap ac sb">' +
    '<div><strong>会话：</strong><code>' + esc(session.session_id) + '</code>' +
    ' · 模式：' + esc(session.mode) +
    ' · 信任态：<code>' + esc(session.session_trust) + '</code></div>' +
    '<div class="flex gap8 ac">' +
    '<span class="badge ' + hintBadgeClass + '" id="ebSessionHintBadge">' + esc(hintLabel) + '</span>' +
    '<span class="card-meta">提示次数：' + esc(session.hint_count) + '</span>' +
    '</div>' +
    '</div>' +
    '</div>';

  var cues = hintCuesByQuestion || {};
  var questionsHtml = (session.questions || []).map(function (q, index) {
    var qid = q.id;
    var cueText = cues[qid] || '';
    var attempt = q.attempt || null;
    var tagsHtml = Array.isArray(q.tags)
      ? q.tags.map(function (t) { return '<span class="badge bg-blue">' + esc(t) + '</span>'; }).join('')
      : '';

    return '<div class="card mb16" data-eb-session-question="' + esc(qid) + '">' +
      '<div class="card-head">' +
      '<div>' +
      '<div class="card-title">第 ' + (index + 1) + ' 题 · ' + esc(q.question_key) + ' (v' + esc(q.version) + ')</div>' +
      '<div class="card-meta">' + esc(TYPE_LABELS[q.question_type] || q.question_type) +
      ' · 章节：' + esc(q.chapter || '未分章') + '</div>' +
      '</div>' +
      '<div>' + tagsHtml + '</div>' +
      '</div>' +
      '<div class="card-body">' + esc(q.stem) + '</div>' +
      (cueText ? ('<div class="card-meta mt8" style="color:var(--gold)" data-eb-hint-cue="' + esc(qid) + '">' + esc(cueText) + '</div>') : '') +
      (attempt
        ? renderAttemptResult(q, attempt, escapeHtml)
        : (
          renderAnswerInput(q, escapeHtml) +
          renderMetadataInputs(q, escapeHtml) +
          '<div class="card-actions">' +
          '<button type="button" class="btn sm" data-eb-hint="' + esc(qid) + '"><i class="fa-solid fa-lightbulb"></i> 请求提示</button>' +
          '<button type="button" class="btn pri sm" data-eb-submit="' + esc(qid) + '" data-eb-qtype="' + esc(q.question_type) + '"><i class="fa-solid fa-paper-plane"></i> 提交作答</button>' +
          '</div>'
        )) +
      '</div>';
  }).join('');

  return header + questionsHtml;
}

export default {
  renderQuestionList: renderQuestionList,
  renderMistakesList: renderMistakesList,
  renderSessionPanel: renderSessionPanel
};
