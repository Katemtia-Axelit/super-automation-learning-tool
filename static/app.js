// static/app.js - #125 classic 薄核心委托层（零业务实现）
// 唯一权威：SAL.core.*（api / ui）；全部业务实现已归位至 static/modules/*。
// 装配、owner 创建与事件绑定统一由 static/app.entry.js 负责。

"use strict";

window.onerror = function (m, s, l) {
  console.error('[app.js]', 'L' + l + ':', m, s || '');
  return false;
};

const API = '';
async function api(url, opts) {
  return SAL.core.api(API + url, opts);
}

function toast(msg, type) {
  return SAL.core.ui.toast.show(msg, type);
}
function showModal(id) {
  return SAL.core.ui.modal.show(id);
}
function closeModal(id) {
  return SAL.core.ui.modal.close(id);
}
function escapeHtml(s) {
  return SAL.core.ui.escapeHtml(s);
}
