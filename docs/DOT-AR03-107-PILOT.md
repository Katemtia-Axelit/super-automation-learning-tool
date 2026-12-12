# DOT-AR03-107-PILOT · #107 前置核查说明

- 任务 ID：**DOT-AR03-107-PILOT**
- 核查基准：隔离 HEAD `30f5ec6`
- 规格优先级：以 **#107 的 2026-12-03 主控规格修订**为准；与之冲突的旧设计（`docs/AR03_DEEP_REFACTOR_STRATEGY_20261129.md` §3.4 / §4.3 FE-1 / §7 D-A）以修订为准。

本文件只登记**只读核查**的事实、判据与缺口，不宣称任何门禁已实现，也不宣称全门禁无回归。

## 1. 规格要点（2026-12-03 修订）

1. **DOM 完整性仅人工诊断**：不接入 CI、不接入 `scripts/ci/gate_ratchet.js`、不写入 `ci/gate-baseline.json`、不阻塞 PR。
2. **app-entry 契约已实现**（commit `8c693e9`，AR03-FE-0）：基线 `static/app.entry.js` 中 `MODULE_CONTRACTS` 与 `APP_SCOPED_MODULES` 两项声明在位，且已随 `bfcaa3c`（#127）进入基线；`git diff 8c693e9 30f5ec6 -- static/app.entry.js` 为空。
3. **#107 剩余的实质工作 = 独立棘轮接线与失败签名**：契约检查目前寄生在 `module-imports` 与特征测试里，尚未成为可独立比对、可独立收紧的门禁项。

## 2. 已有接线（基线源码事实）

| 能力 | 路径 | 事实 |
|---|---|---|
| 体量棘轮 | `scripts/check_volume_ratchet.js` | 三指标（totalLines / codeLines / bytes）+ 同名白名单 + `baseline-raised`（只许降不许升） |
| 体量基线 | `ci/volume-baseline.json` | `static/app.js` = 2746 codeLines / 3659 totalLines；`server/backend_api.py` = 2178 / 2609 |
| 棘轮驱动 | `scripts/ci/gate_ratchet.js`、`ci/gate-baseline.json` | 已登记 8 项：`volume-ratchet`、`module-imports`、`css-architecture`、`layout-utility-conflicts`、`schema-consistency`、`p0-cleanup`、`gacha-golden`、`pytest-collection` |
| CI 接线 | `.github/workflows/ci.yml` | 四个 job：`gates`、`redline-scan`、`frontend-boot-smoke`、`behavior-subset` |
| 装配根声明 | `static/app.entry.js` L57-61 | `MODULE_CONTRACTS = [{ name: 'tasks' }]`、`APP_SCOPED_MODULES = ['timer', 'gacha']` |
| **已有**的声明检查 | `scripts/check_module_imports.js` | `readRegistryModuleNames()`（L136-145）读 `MODULE_CONTRACTS` 供规则①；`readAppScopedModuleNames()`（L564-574）读 `APP_SCOPED_MODULES` 供规则⑨ |
| Python 镜像 | `tests/characterize/test_kernel_contract.py` L436 | 同一正则读取 `MODULE_CONTRACTS` |
| 首屏冒烟 | `scripts/verify_frontend_boot.js` | 5 条断言 P0-1…P0-5；只读静态服务器 + `/api/*` mock |

`package.json` 只有 `devDependencies`（`@playwright/test`、`playwright`），无 `scripts` 段；`package-lock.json` 已入库，CI 用 `npm ci`。

## 3. 仍缺（#107 的目标，不是现状）

- **人工诊断脚本**：基线上尚无 `scripts/check_dom_id_integrity.js`。它不属于 CI 门禁。
- **独立棘轮项与签名**：`scripts/ci/gate_ratchet.js` 和 `ci/gate-baseline.json` 尚未单独登记 app-entry 契约。
- **已存在但非独立门禁**：`module-imports` 的规则①/⑨ 会读取并校验这两项声明；这是**既有能力**，不等于 #107 要求的独立门禁项。
- **悬空引用**：`docs/PLAN_FE1_VOLUME_RATCHET_20261203.md` 被 `scripts/check_volume_ratchet.js` L23 引用，但不在仓库中。

## 4. DOM 完整性：人工诊断结论（不接入任何门禁）

- 诊断范围：`static/app.js` 中**列首**写法的 `document.getElementById(X)` 直接解引用，共 30 处；与 `src/index.html` 的 `id="X"` 文本逐一对齐，缺失 0 处。
- `gachaMulti*` / `replaceReasonBar` / `rr_*` 由 `static/modules/gacha/index.js` 运行时 `createElement` 生成，若按 id 命中判死会误报 —— 这也是修订把它降为人工诊断的原因之一。
- 历史上致命的 `gachaMultiBtn` 顶层解引用已由 `1ca1d0b`（#102）移除。
- 该结论**不进入 CI、不进入 `gate_ratchet`、不写入 baseline、不阻塞 PR**。

## 5. 最小可复跑命令与判据（只读）

- `git rev-parse --short HEAD` → 判据：`30f5ec6`。
- `git diff 8c693e9 30f5ec6 -- static/app.entry.js` → 判据：无输出（契约与 FE-0 交付一致）。
- `node scripts/check_volume_ratchet.js` → 判据：exit 0 且报「无违规」；任何 `[volume]` 行即违规。
- `node scripts/check_module_imports.js` → 判据：exit 0（11 个 Feature 模块，app-scoped = timer/gacha）。
- `node scripts/ci/gate_ratchet.js --check` → 判据：exit 0 且无「基线之外的新失败」；exit 1 且打印「门禁异常退出且无法解析失败签名」时，属于**环境/门禁自身**问题，不能当作代码回归结论。
- DOM 人工诊断（PowerShell，可选）：

  ```powershell
  $html = Get-Content -LiteralPath src/index.html -Raw
  $ids = Select-String -LiteralPath static/app.js -Pattern '^document\.getElementById\([''"]?([A-Za-z0-9_\-]+)' -AllMatches |
    ForEach-Object { $_.Matches } | ForEach-Object { $_.Groups[1].Value }
  "top-level deref count: $($ids.Count)"
  foreach ($id in $ids) { if ($html -notmatch ('id="' + [regex]::Escape($id) + '"')) { "MISSING in index.html: $id" } }
  ```

  - 判据：计数为 30，且不打印任何 `MISSING` 行。
  - 局限：正则锚定第 0 列，因此 (a) 缩进调用不计入；(b) `var el = document.getElementById(...)` 形态不计入；(c) 跨行书写或 `documentRef` 别名不计入；(d) 只校验 id 文本存在，不区分元素是否真实在 DOM、是否被隐藏、是否执行时就位；(e) 运行时 `createElement` 生成的 id 会被误判为缺失。⇒ 只能证伪「列首直接解引用的坏 id」，不能证明 DOM 完整性。
- `node scripts/verify_frontend_boot.js` → 需先 `npm ci` 且有 chromium；判据 5/5 PASS。本次未执行。

## 6. 核查记录与结论边界

- Plan 阶段两项 Node 校验：`check_volume_ratchet.js` **exit 0**、`check_module_imports.js` **exit 0**。
- Plan 阶段完整棘轮 `gate_ratchet.js --check` **exit 1**：运行环境缺 Python 依赖（`flask`、`pytest`），3 个 Python 门禁异常退出。这是**依赖缺失**，既不能作为回归证据，也不能作为无回归证据。
- **Build 阶段未重跑任何命令**，因此**无法判定全门禁**；本文件不对整体门禁状态作结论。

## 7. 边界声明

此变更仅记录上述核查，不修改任何代码、CI 配置或数据，也不关闭 #107。

