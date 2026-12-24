// static/core/gacha-gate.js - #125 classic 阶段「抽卡模块加载中」占位门
//
// 必须以 classic <script> 在 app.js / app.entry.js 之前同步执行，保证
// `type="module"` 的 deferred 空窗期也满足：
//   - #gachaBtn.disabled === true / aria-disabled="true"
//   - 可见 #gachaBtnLoadingHint（含「抽卡模块加载中」）
//   - 空窗期零 click listener、零抽卡请求
//
// owner 绑定成功后由 `static/modules/gacha/index.js` 的 bindDrawButton
// 统一撤销占位并恢复按钮可点。

(function gateGachaButtonUntilOwnerReady() {
  var btn = document.getElementById('gachaBtn');
  if (!btn) return;
  btn.disabled = true;
  btn.setAttribute('aria-disabled', 'true');
  btn.setAttribute('data-loading', '1');
  btn.setAttribute('data-loading-label', '抽卡模块加载中');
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
