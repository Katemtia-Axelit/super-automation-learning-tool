// static/modules/exam-bank/index.js - 授权本地题库 ESM owner
//
// 职责：
//   - 管理 #page-exam-bank 的题库导入、筛选、章节/随机/错题练习、显式提示请求、
//     作答提交、M03 联写回显与唯一更正链；
//   - 严禁在提交前展示参考答案，严禁从客户端向服务端发送自报独立性/hint_state；
//   - 仅保留最小 sessionStorage 会话 ID，刷新后从服务端权威恢复完整会话与提示状态。

import {
  renderMistakesList,
  renderQuestionList,
  renderSessionPanel
} from './presentation.js';

var SESSION_STORAGE_KEY = 'sal.examBank.sessionId';

var SYNTHETIC_SAMPLE_ITEMS = [
  {
    namespace: 'synthetic.sample',
    external_id: 'alg-1',
    version: 1,
    chapter: '第一章',
    question_type: 'single',
    stem: '合成示例题：若 2x = 10，则 x 等于多少？',
    options: [
      { key: 'A', text: '3' },
      { key: 'B', text: '5' },
      { key: 'C', text: '8' }
    ],
    reference_answer: 'B',
    explanation: '两边同时除以 2，得 x = 5。',
    provenance: { source_type: 'local_synthetic', source_ref: 'sample://alg-1' },
    rights_status: 'self_authored',
    visibility: 'private',
    tags: ['代数', '一次方程']
  },
  {
    namespace: 'synthetic.sample',
    external_id: 'essay-1',
    version: 1,
    chapter: '第一章',
    question_type: 'short_answer',
    stem: '合成简答题：请简述为什么主观题必须进入待人工复核而不是自动判分。',
    options: [],
    reference_answer: '主观题语义开放，不可将模型判断当作真值。',
    explanation: '仅作复核参考，不自动计分。',
    provenance: { source_type: 'local_synthetic', source_ref: 'sample://essay-1' },
    rights_status: 'unknown',
    tags: ['方法论', '可信度']
  }
];

function createExamBankDefaultDeps() {
  var win = typeof window !== 'undefined' ? window : {};
  var core = win.SAL && win.SAL.core ? win.SAL.core : {};
  var ui = core.ui || {};
  return {
    documentRef: typeof document !== 'undefined' ? document : null,
    api: typeof win.api === 'function' ? win.api : (typeof core.api === 'function' ? core.api : null),
    toast: typeof win.toast === 'function' ? win.toast : (ui.toast && typeof ui.toast.show === 'function' ? ui.toast.show : function () {}),
    escapeHtml: typeof win.escapeHtml === 'function' ? win.escapeHtml : (typeof ui.escapeHtml === 'function' ? ui.escapeHtml : function (s) { return String(s == null ? '' : s); }),
    bus: core.eventBus || null
  };
}

function readStoredSessionId() {
  try {
    return typeof sessionStorage !== 'undefined' ? sessionStorage.getItem(SESSION_STORAGE_KEY) : null;
  } catch (e) {
    return null;
  }
}

function writeStoredSessionId(sessionId) {
  try {
    if (typeof sessionStorage === 'undefined') return;
    if (sessionId) sessionStorage.setItem(SESSION_STORAGE_KEY, String(sessionId));
    else sessionStorage.removeItem(SESSION_STORAGE_KEY);
  } catch (e) {
    /* ignore storage errors */
  }
}

function newIdempotencyKey(prefix) {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return prefix + '-' + crypto.randomUUID();
  }
  return prefix + '-' + Date.now() + '-' + Math.random().toString(36).slice(2, 10);
}

export function createExamBankOwner(deps) {
  var d = Object.assign(createExamBankDefaultDeps(), deps || {});
  var doc = d.documentRef;
  var api = d.api;
  var toast = d.toast;
  var escapeHtml = d.escapeHtml;
  var bus = d.bus;

  var state = {
    questions: [],
    mistakes: [],
    activeSession: null,
    hintCuesByQuestion: {},
    bound: false,
    loading: false
  };

  function byId(id) {
    return doc ? doc.getElementById(id) : null;
  }

  function renderQuestionsView() {
    var box = byId('examBankQuestionList');
    if (box) box.innerHTML = renderQuestionList(state.questions, escapeHtml);
  }

  function renderMistakesView() {
    var box = byId('examBankMistakesList');
    if (box) box.innerHTML = renderMistakesList(state.mistakes, escapeHtml);
  }

  function renderSessionView() {
    var box = byId('examBankSessionPanel');
    if (box) box.innerHTML = renderSessionPanel(state.activeSession, state.hintCuesByQuestion, escapeHtml);
  }

  async function refreshQuestions() {
    if (!api) return null;
    var chapter = (byId('examBankFilterChapter') && byId('examBankFilterChapter').value || '').trim();
    var tag = (byId('examBankFilterTag') && byId('examBankFilterTag').value || '').trim();
    var qtype = (byId('examBankFilterType') && byId('examBankFilterType').value || '').trim();
    var qs = [];
    if (chapter) qs.push('chapter=' + encodeURIComponent(chapter));
    if (tag) qs.push('tag=' + encodeURIComponent(tag));
    if (qtype) qs.push('question_type=' + encodeURIComponent(qtype));
    var url = '/api/exam-bank/questions' + (qs.length ? ('?' + qs.join('&')) : '');
    try {
      var res = await api(url);
      state.questions = Array.isArray(res && res.items) ? res.items : [];
      renderQuestionsView();
      return res;
    } catch (e) {
      toast((e && e.message) || '题库加载失败', 'err');
      return null;
    }
  }

  async function refreshMistakes() {
    if (!api) return null;
    try {
      var res = await api('/api/exam-bank/mistakes');
      state.mistakes = Array.isArray(res && res.items) ? res.items : [];
      renderMistakesView();
      return res;
    } catch (e) {
      return null;
    }
  }

  async function restorePersistedSession() {
    if (!api) return null;
    var sid = readStoredSessionId();
    if (!sid) {
      renderSessionView();
      return null;
    }
    try {
      var sess = await api('/api/exam-bank/sessions/' + encodeURIComponent(sid));
      state.activeSession = sess;
      renderSessionView();
      return sess;
    } catch (e) {
      writeStoredSessionId(null);
      state.activeSession = null;
      renderSessionView();
      return null;
    }
  }

  async function refreshAll() {
    await Promise.all([refreshQuestions(), refreshMistakes(), restorePersistedSession()]);
  }

  function loadSampleImport() {
    var input = byId('examBankImportInput');
    if (input) {
      input.value = JSON.stringify({ items: SYNTHETIC_SAMPLE_ITEMS }, null, 2);
    }
  }

  async function importQuestions() {
    if (!api) return null;
    var input = byId('examBankImportInput');
    var raw = input ? input.value.trim() : '';
    if (!raw) {
      toast('请先输入本地题库 JSON', 'err');
      return null;
    }
    var parsed;
    try {
      parsed = JSON.parse(raw);
    } catch (e) {
      toast('导入 JSON 格式无效', 'err');
      return null;
    }
    var body = Array.isArray(parsed) ? { items: parsed } : parsed;
    try {
      var res = await api('/api/exam-bank/import', {
        method: 'POST',
        body: JSON.stringify(body)
      });
      toast('导入完成：新增 ' + (res.created_count || 0) + ' 题，未变更 ' + (res.unchanged_count || 0) + ' 题', 'suc');
      await refreshQuestions();
      return res;
    } catch (e) {
      toast((e && e.message) || '题库导入失败', 'err');
      return null;
    }
  }

  async function startSession() {
    if (!api) return null;
    var modeEl = byId('examBankMode');
    var chapterEl = byId('examBankSessionChapter');
    var tagEl = byId('examBankSessionTag');
    var countEl = byId('examBankSessionCount');
    var mode = modeEl ? modeEl.value : 'random';
    var chapter = chapterEl ? chapterEl.value.trim() : '';
    var tag = tagEl ? tagEl.value.trim() : '';
    var count = countEl ? parseInt(countEl.value, 10) || 5 : 5;

    if (mode === 'chapter' && !chapter) {
      toast('章节模式必须填写章节名称', 'err');
      return null;
    }

    var payload = { mode: mode, count: count };
    if (chapter) payload.chapter = chapter;
    if (tag) payload.tag = tag;

    try {
      var sess = await api('/api/exam-bank/sessions', {
        method: 'POST',
        body: JSON.stringify(payload)
      });
      state.activeSession = sess;
      state.hintCuesByQuestion = {};
      writeStoredSessionId(sess.session_id);
      renderSessionView();
      toast('练习会话已创建（共 ' + (sess.questions ? sess.questions.length : 0) + ' 题）', 'suc');
      return sess;
    } catch (e) {
      toast((e && e.message) || '创建练习会话失败', 'err');
      return null;
    }
  }

  async function requestHintForQuestion(questionId) {
    if (!api || !state.activeSession) return null;
    var sid = state.activeSession.session_id;
    try {
      var res = await api('/api/exam-bank/sessions/' + encodeURIComponent(sid) + '/hint', {
        method: 'POST',
        body: JSON.stringify({
          question_id: questionId,
          event_id: newIdempotencyKey('hint')
        })
      });
      state.hintCuesByQuestion[questionId] = res.cue || '已记录提示请求';
      var refreshed = await api('/api/exam-bank/sessions/' + encodeURIComponent(sid));
      state.activeSession = refreshed;
      renderSessionView();
      toast('已获取提示（服务端已记录 hint_state=hinted）', 'inf');
      return res;
    } catch (e) {
      toast((e && e.message) || '请求提示失败', 'err');
      return null;
    }
  }

  function readAnswerForQuestion(questionId, qtype) {
    if (!doc) return null;
    if (qtype === 'single' || qtype === 'boolean') {
      var checked = doc.querySelector('input[name="eb_ans_' + questionId + '"]:checked');
      return checked ? checked.value : '';
    }
    if (qtype === 'multiple') {
      var list = [];
      doc.querySelectorAll('input[name="eb_ans_' + questionId + '"]:checked').forEach(function (el) {
        list.push(el.value);
      });
      return list;
    }
    var area = byId('eb_text_' + questionId);
    return area ? area.value.trim() : '';
  }

  function readMetadataForQuestion(questionId) {
    var meta = {};
    if (!doc) return { meta: meta, error: null };

    var confEl = byId('eb_conf_' + questionId);
    if (confEl && typeof confEl.value === 'string' && confEl.value.trim() !== '') {
      var parsedConf = Number(confEl.value.trim());
      if (!Number.isFinite(parsedConf) || parsedConf < 0 || parsedConf > 1) {
        return { meta: null, error: '把握度必须是 0 到 1 之间的数字' };
      }
      meta.confidence = parsedConf;
    }

    var selfEvalEl = byId('eb_self_eval_' + questionId);
    if (selfEvalEl) {
      if (selfEvalEl.value === 'true') meta.self_evaluation = true;
      else if (selfEvalEl.value === 'false') meta.self_evaluation = false;
    }

    var reasonEl = byId('eb_err_reason_' + questionId);
    if (reasonEl && typeof reasonEl.value === 'string' && reasonEl.value.trim() !== '') {
      meta.error_reason = reasonEl.value.trim();
    }

    return { meta: meta, error: null };
  }

  async function submitQuestionAttempt(questionId, qtype) {
    if (!api) return null;
    var answer = readAnswerForQuestion(questionId, qtype);
    if (
      answer == null ||
      (typeof answer === 'string' && !answer.trim()) ||
      (Array.isArray(answer) && !answer.length)
    ) {
      toast('请先填写或选择答案再提交', 'err');
      return null;
    }
    var metaResult = readMetadataForQuestion(questionId);
    if (metaResult.error) {
      toast(metaResult.error, 'err');
      return null;
    }
    var payload = Object.assign({
      question_id: questionId,
      answer: answer,
      idempotency_key: newIdempotencyKey('att')
    }, metaResult.meta);
    if (state.activeSession && state.activeSession.session_id) {
      payload.session_id = state.activeSession.session_id;
    }
    try {
      var res = await api('/api/exam-bank/attempts', {
        method: 'POST',
        body: JSON.stringify(payload)
      });
      if (state.activeSession && state.activeSession.session_id) {
        state.activeSession = await api(
          '/api/exam-bank/sessions/' + encodeURIComponent(state.activeSession.session_id)
        );
      }
      renderSessionView();
      await refreshMistakes();
      toast('作答已保存', 'suc');
      return res;
    } catch (e) {
      toast((e && e.message) || '提交作答失败', 'err');
      return null;
    }
  }

  async function submitCorrection(questionId, targetEventId) {
    if (!api) return null;
    var statusEl = byId('ebCorrStatus_' + questionId);
    var correctEl = byId('ebCorrCorrect_' + questionId);
    var reasonEl = byId('ebCorrReason_' + questionId);
    var reason = reasonEl ? reasonEl.value.trim() : '';
    if (!reason) {
      toast('请填写更正理由', 'err');
      return null;
    }
    var nextStatus = statusEl ? statusEl.value : 'graded';
    var rawCorrect = correctEl ? correctEl.value : 'null';
    var nextCorrect = rawCorrect === '1' ? 1 : (rawCorrect === '0' ? 0 : null);
    if (nextStatus !== 'graded') nextCorrect = null;

    try {
      var res = await api('/api/exam-bank/events/correct', {
        method: 'POST',
        body: JSON.stringify({
          correction_of_event_id: targetEventId,
          event_id: newIdempotencyKey('corr'),
          correction_reason: reason,
          corrected_grading_status: nextStatus,
          corrected_is_correct: nextCorrect
        })
      });
      if (state.activeSession && state.activeSession.session_id) {
        state.activeSession = await api(
          '/api/exam-bank/sessions/' + encodeURIComponent(state.activeSession.session_id)
        );
      }
      renderSessionView();
      await refreshMistakes();
      toast('已追加更正事件', 'suc');
      return res;
    } catch (e) {
      toast((e && e.message) || '更正失败', 'err');
      return null;
    }
  }

  function handleSessionPanelClick(ev) {
    var target = ev && ev.target;
    if (!target || typeof target.closest !== 'function') return;

    var hintBtn = target.closest('[data-eb-hint]');
    if (hintBtn) {
      var hQid = parseInt(hintBtn.getAttribute('data-eb-hint'), 10);
      if (hQid > 0) requestHintForQuestion(hQid);
      return;
    }

    var submitBtn = target.closest('[data-eb-submit]');
    if (submitBtn) {
      var sQid = parseInt(submitBtn.getAttribute('data-eb-submit'), 10);
      var qtype = submitBtn.getAttribute('data-eb-qtype') || 'single';
      if (sQid > 0) submitQuestionAttempt(sQid, qtype);
      return;
    }

    var toggleBtn = target.closest('[data-eb-correct-toggle]');
    if (toggleBtn) {
      var tQid = toggleBtn.getAttribute('data-eb-correct-toggle');
      var box = byId('ebCorrectBox_' + tQid);
      if (box) box.classList.toggle('hidden');
      return;
    }

    var corrSubmitBtn = target.closest('[data-eb-correct-submit]');
    if (corrSubmitBtn) {
      var cQid = parseInt(corrSubmitBtn.getAttribute('data-eb-correct-submit'), 10);
      var targetEventId = corrSubmitBtn.getAttribute('data-eb-target-event');
      if (cQid > 0 && targetEventId) submitCorrection(cQid, targetEventId);
    }
  }

  function bindEvents() {
    if (state.bound || !doc) return;
    state.bound = true;

    var on = function (id, evt, fn) {
      var el = byId(id);
      if (el && typeof el.addEventListener === 'function') el.addEventListener(evt, fn);
    };

    on('examBankLoadSampleBtn', 'click', loadSampleImport);
    on('examBankImportBtn', 'click', importQuestions);
    on('examBankFilterBtn', 'click', refreshQuestions);
    on('examBankStartBtn', 'click', startSession);
    on('examBankMistakePracticeBtn', 'click', function () {
      var modeEl = byId('examBankMode');
      if (modeEl) modeEl.value = 'mistake';
      startSession();
    });
    on('examBankRefreshBtn', 'click', refreshAll);

    var panel = byId('examBankSessionPanel');
    if (panel) panel.addEventListener('click', handleSessionPanelClick);

    var navBtn = doc.querySelector('.nav-btn[data-page="exam-bank"]');
    if (navBtn) {
      navBtn.addEventListener('click', function () { refreshAll(); });
    }

    if (bus && typeof bus.on === 'function') {
      bus.on('page:change', function (p) {
        if (p && p.page === 'exam-bank') refreshAll();
      });
    }
  }

  return {
    bindEvents: bindEvents,
    refreshQuestions: refreshQuestions,
    refreshMistakes: refreshMistakes,
    restorePersistedSession: restorePersistedSession,
    refreshAll: refreshAll,
    loadSampleImport: loadSampleImport,
    importQuestions: importQuestions,
    startSession: startSession,
    requestHintForQuestion: requestHintForQuestion,
    submitQuestionAttempt: submitQuestionAttempt,
    submitCorrection: submitCorrection,
    getState: function () {
      return {
        questionCount: state.questions.length,
        mistakeCount: state.mistakes.length,
        sessionId: state.activeSession ? state.activeSession.session_id : null,
        hintState: state.activeSession ? state.activeSession.hint_state : null
      };
    }
  };
}

if (typeof document !== 'undefined') {
  var _bootExamBank = function () {
    var owner = createExamBankOwner();
    owner.bindEvents();
    owner.refreshAll();
  };
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', _bootExamBank);
  } else {
    _bootExamBank();
  }
}

export default {
  createExamBankOwner: createExamBankOwner
};
