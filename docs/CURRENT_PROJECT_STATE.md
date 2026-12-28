# Current Project State

## 2026-12-29 — M05 第一阶段（#10 / #68）：**待 Controller 独立验证**

> 任务：`DOT-LEARN-10-68-M05-INHERITED-20261229-0355`（继承自 `DOT_LEARN_10_68_M05_CURSOR_20261229_0045`）
> 执行模式：无头只改 16 个授权文件（未调用任何命令行工具，未读取/修改真实个人数据；所有测试与门禁由 Controller 独立执行；仅追加本节，不改写下方历史章节）。

### 已锁定的审阅裁决

- **裁决点 A（前端挂载）**：在 `src/index.html` 通过 `<script type="module" src="/static/modules/agent/index.js"></script>` 独立 ESM 挂载并自绑定事件，未修改 `static/app.entry.js`。
- **裁决点 B（反馈理由兼容）**：未修改授权外的 `server/services/feedback.py`；向 `/api/task-feedback` 上报时 `reason_category` 沿用既有 `other` 并在 `reason_detail` 逐字保存用户显式选择（`dont_know_just_unwilling` / 「不知道，我就是不想做」），同时在 `m05_feedback_prompts` 完整保留 `selected_reason` 与 `reason_category`。
- **裁决点 C（发布与回滚边界）**：`POST /api/agent-policy/preview` 仅调用只读校验与 `prepare`，`GET /api/agent-policy/rollback-info` 仅只读查询版本与锁状态；工作台「批准发布」与回滚按钮仅生成待 Controller 核对的请求摘要，绝不自动发布或自动回滚，绝不直接写 `data/agent-policy/latest.json`。

### 本批交付（16 文件范围）

| 层 | 改动文件 | 核心能力 |
|---|---|---|
| Schema / Repo | `server/schema/gacha.py`、`server/repositories/gacha_repo.py` | 幂等新增 `m05_anomaly_events`、`m05_feedback_prompts` 及显式 `conn` 纯 SQL 读写查询。 |
| 抽卡服务 / BP | `server/services/gacha.py`、`server/blueprints/gacha_bp.py` | `VALID_REPLACE_REASONS` 新增 `dont_know_just_unwilling`；确定性 `detect_anomalies`（`repeated_replacement` / `same_day_refusal_spike`）；`replace_task` 附加非破坏性 `anomaly_hint`；新增 `GET /api/gacha/anomalies` 与 `POST /api/gacha/m05-feedback`；未改实时权重算法与 `get_statistics` 既有返回形状。 |
| 策略与工作台后端 | `server/services/agent_policy.py`、`server/blueprints/agent_policy_bp.py`、`server/services/agent.py` | 只读 `GET /api/agent-policy/context`、`POST /api/agent-policy/preview`（仅 `prepare`，当隔离沙箱无 `scripts/` 时提供等价只读 V1 校验回退）、`GET /api/agent-policy/rollback-info` 及 `load_steward_prompt()` 元信息索引。 |
| 前端 UI / ESM | `static/modules/gacha/index.js`、`static/modules/gacha/presentation.js`、`static/modules/gacha/card-renderer.js`、`static/modules/agent/index.js`、`src/index.html`、`scripts/verify_frontend_boot.js` | 换卡与 skip/refuse 显式「不知道，我就是不想做」选项；卡面下方不打断轻提示条；独立挂载 Agent 工作台模态（场景切换、脱敏上下文导出与剪贴板降级、提案效果预览、待核对发布/回滚摘要）。 |
| 合成测试 | `tests/characterize/test_m05_feedback.py`、`tests/e2e/m05-feedback.spec.js` | 合成 SQLite + Flask 特征测试与隔离 Chromium 真实页面 E2E（待 Controller 执行）。 |

### 如实登记的限制与待办（供 Controller 核对）

1. **无头模式未运行测试**：本会话按 `HEADLESS EXECUTION CONSTRAINT` 未执行任何 shell 命令；以下检查待 Controller 独立运行并裁决 PASS/FAIL/SKIP：
   - `pytest tests/characterize/test_m05_feedback.py tests/characterize/test_gacha_replace_no_repeat.py tests/characterize/test_gacha_frontend_multidraw_contract.py tests/characterize/test_task_skip_refuse_owner.py`
   - `node scripts/verify_frontend_boot.js`
   - `npx playwright test tests/e2e/m05-feedback.spec.js tests/e2e/gacha-96-realpage.spec.js --config tests/e2e/playwright.config.js`
2. **授权范围外门禁常量未同步更新（已预见）**：
   - `scripts/check_schema_consistency.py` 的 `DDL_WHITELIST["server/schema/gacha.py"]` 仍登记为 `{"gacha_records", "task_rejection_log"}`（未含 `m05_anomaly_events` / `m05_feedback_prompts`）；
   - `scripts/verify_p0_cleanup.py` 的 `EXPECTED_ROUTE_COUNTS` 仍登记为 `"gacha": 7`、`"agent_policy": 1`（本批各新增 2 / 3 条路由）。
   以上两脚本均在本次 16 文件授权写范围之外，未作修改，待后续按 Controller 评审意见同步门禁口径。
3. **受控发布与回滚**：仍需真实用户对话批准证据后由 Controller 调用 `scripts/agent_policy_publisher.py` 执行，界面不直写策略文件。

## 2026-12-28 — M02 主循环 ScopeFix（#7 / #96 / #67）实施：**待 Controller 独立验证**

> 任务：`DOT-LEARN-7-M02-MAIN-LOOP-SCOPEFIX-20261228-1921` · 计划令牌：`DOT_LEARN_7_M02_MAIN_LOOP_SCOPEFIX_PLAN_20261228_1921`
> 执行模式：无头只读/编辑授权文件（未调用任何命令行工具，所有测试与 E2E 由 Controller 独立执行；仅追加本节，不改写下方历史章节）。

### 本批交付（按已审阅计划 + Controller Review Supplement）

| 模块 | 变更摘要 |
|---|---|
| `server/services/gacha.py` | ① `replace_task` 在读取候选与任何写入前严格校验 `hide_today` 与 `allow_repeat_replaced` 必须为 `bool`（拒绝 `0`/`1`/`"true"`/`None` → 400 零副作用）；② `get_statistics` 保留既有字段同时附加 `outcome_stats`。 |
| `server/repositories/gacha_repo.py` | 新增只读 `aggregate_outcome_categories(conn)`：从 `task_feedback_events.note` 与关联 `timer_sessions.reason`（按 `session_id` 链接）聚合显式 `study` vs `entertainment`（含 `completed`/`interrupted`/`total`），严格校验 `schema_version == 1`、`source == "free_card_end"` 与显式分类，按会话/事件身份去重，忽略畸形/非法来源记录，将未分类历史记录单独暴露在 `unclassified`；绝不从非学习类别推断娱乐，绝不将发卡/接受计入完成。 |
| `server/blueprints/gacha_bp.py` | 在 `/api/gacha/draw`、`/api/gacha/care-draw`、`/api/gacha/replace` 的 HTTP 边界通过 `_enrich_free_card_payload` 解析已批准策略并注入 `free_card_dispatchable` 与 `effective_minutes`（缺失/未批准/异常一律 fail closed 为 `False` / `None`）。 |
| `static/modules/free-card/index.js` | ① 接受/结束表单支持显式分类选择（`study` / `entertainment` / 未分类）并从已批准「帮我选」建议带入显式分类（缺省保留未分类，绝不从自由文本推断）；② 中断路径在 `completeSession(result='abandoned')` 时将版本化 JSON（含实际活动、原因、显式分类、`session_id`）写入 `reason`，由 `timer.complete` 原子落库并写唯一一条 `abandon_task`，不再重复发送 `POST /api/task-feedback`（保留无活动 session 兜底与重试安全，支持刷新后从 `accept_task` 恢复预填）。 |
| `static/modules/gacha/card-renderer.js` | 移除过期文案「结束时的顺利/中断反馈即将上线。」，改为「结束时请如实选择顺利或中断。」。 |
| `static/modules/gacha/presentation.js` | `refreshGachaStats` 在 `#gachaStats` 中独立渲染 `学习`、`娱乐/休息`、`未分类结果` 完成/中断计数，绝不将娱乐标为学习。 |
| `scripts/verify_frontend_boot.js`、`tests/characterize/test_gacha_replace_no_repeat.py`、`tests/characterize/test_ar05_card_loop_integration.py`、`tests/e2e/gacha-96-realpage.spec.js` | 对齐真实后端响应形状与合成 mock，补全严格 bool 拒绝、Factory/Legacy 双入口策略字段与回滚/幂等/显式分类统计测试，以及隔离 Chromium 真实页面主循环与中断持久化/去重端到端用例。 |

### 如实登记的限制与待验证项

1. **无头模式未运行测试**：本会话按 `HEADLESS EXECUTION CONSTRAINT` 未执行任何 shell 命令；以下验证需由 Controller 独立运行并裁决 PASS/FAIL/SKIP：
   - `pytest tests/characterize/test_gacha_pool_membership.py tests/characterize/test_gacha_replace_no_repeat.py tests/characterize/test_ar05_card_loop_integration.py tests/characterize/test_task_lifecycle_owner.py tests/characterize/test_timer_single_source_contract.py`
   - `node scripts/verify_frontend_boot.js`
   - `npx playwright test tests/e2e/gacha-96-realpage.spec.js --config tests/e2e/playwright.config.js`
2. **既有非自由卡历史口径**：非自由卡与历史无 `free_card_end` 元数据的完成/中断事件归入 `outcome_stats.unclassified`，未改动既有 `tasks.category` 与历史统计键语义。

## 2026-12-28 — AR05 抽卡主链路集成缺陷修复与合成闭环刻画（#17 / #66）：**待 Controller 独立验证**

> 任务：`DOT-LEARN-17-66-AR05-INHERITED-20261228-1410` · 基线：`8fbce9f5c28a3ff0ae22967be2091a9978f6716c`
> 执行模式：无头只改授权文件（未在本会话运行任何 shell/测试命令，全量与合成验证由 Controller 独立执行）。
> 本节**追加**于顶部，**不改写**下方任何历史章节。

### 已修复的确认集成缺陷

| # | 位置 | 缺陷与修法 |
|---|---|---|
| 1 | `static/app.entry.js` | `renderTaskRightPanel(taskId, html)` 原把第 2 参数当 `planned` 分钟插进模板且返回 `'OK'`，导致标准卡 `startTask` 永不启计时；已对齐为直接写入渲染好的 `html` 并返回 `'RENDERED'`（保留错误恢复按钮与三态返回值）。 |
| 2 | `static/app.entry.js` | `flyDrawnCardToDiscard` 原直接透传 `cardRenderer.flyCardToDiscard`，把数字 `taskId` 当 `cardEl` 抛错阻断后续 `/move-to-discard` 与反馈；现先查询 `.task-card.drawn-card[data-task-id="..."]` 元素，缺失时安全 `Promise.resolve()` 返回。 |
| 3 | `static/modules/timer/index.js` + `static/app.entry.js` | `createTimerPanelController` 在 `handleTimerOutcome('completed')` 中原误把 `/complete` 与 `/move-to-discard` URL 字符串传给 `submitTaskFeedbackEvent`；已在装配根注入 `api` 并在计时面板完成路径直接 `POST` 任务状态接口，同时保留 `finish_on_time` 反馈负载语义。 |
| 4 | `static/app.entry.js` + `static/modules/tasks/editor.js` | ① 为 `createTaskFeedbackPrompt` 注入 `submitTaskFeedbackEvent`；② 将 `renderDiscardPileItems` 的 `onRestore` 回调接回 `taskLifecycleOwner.restoreFromDiscard`；③ 对齐 `renderDrawnCardResult`（映射 `'skipped'`/`'refused'` 图标与 `WARM_MESSAGES`）及 `showCareModal`（接收 `lifecycle` 传入的 `encText`/`catLabel`）；④ `editor.js` 新增 `skipModalAutoBind`（默认 `false`），装配根传 `true`，消除 `#taskModal` 重复事件监听。 |
| 5 | `scripts/verify_frontend_boot.js` + `tests/characterize/test_ar05_card_loop_integration.py` | 修正前端合成 mock `/api/discard/pile` → `/api/discard-pile`，并新增 `AR05-1..AR05-7` 区分性检查（标准卡启动、完成/飞牌/反馈→关怀、计时面板完成、跳过先反馈、弃牌恢复、任务弹窗单发绑定、零报错）；新增纯 `tempfile`/`sandbox_env` 的 Factory & Legacy 集成刻画测试（完整卡循环、自由卡 vs 标准卡差异、中断自由卡不标记完成、SQLite 实例/事务隔离）。 |

### 如实登记的限制与基线事实

1. **未在本会话执行测试**：受无头执行约束（禁止调用 shell/命令行工具），以上前端与 Python 合成测试**尚未在本会话运行**，需由 Controller 独立运行 `node scripts/verify_frontend_boot.js` 与 `pytest tests/characterize/test_ar05_card_loop_integration.py`（及既有门禁）裁决通过与否。
2. **授权范围外旧源码字面量断言**：`tests/characterize/test_task_lifecycle_owner.py`（不在本轮授权写范围内）仍包含两条针对旧 `#125` 缺陷形态的源码字符串断言（`"renderTaskRightPanel: function (taskId, planned)"` 与 `"flyDrawnCardToDiscard: cardRenderer.flyCardToDiscard"`），在 `static/app.entry.js` 修复后该两处旧字面量不再存在，待后续在测试写范围内同步更新。
3. **基线既有限制保持不变**：既有的 `css-architecture` 与 `pytest-collection` 基线失败属于既有基线事实，本轮未改动门禁或削弱基线；后端代码未改动，范围外疑似重复 abandon 问题未追查。


## 2026-11-29 — 前端首屏崩溃修复 + 行为埋点白名单扩展（AR03-FE-P0）：**已交付**

> 计划：AR03-FE-P0 批次合同 · 分支：`fix/ar03-fe-p0-frontend-boot` · 执行者：Worker（实现）+ Main（裁决）
> 证据：`D:\tmp\ar03-runtime-acceptance\evidence\` · 日志：`docs/WORK_LOG.md` 末节

### 结论

**已交付。** 首屏 0 个未捕获异常、抽卡卡片真的渲染出来、行为埋点真的落库。
本节**追加**，**不改写**上一节（AR03-RT-ACC）的任何条目。

### 修的是什么

| 缺陷 | 根因 | 修法 |
|---|---|---|
| **首屏抽卡卡片渲染不出来** | `static/app.js:942` 对不存在的 `#gachaMultiBtn` 调用 `addEventListener` ⇒ 未捕获 `TypeError` ⇒ **L942 之后全部顶层语句中止**（`var` 声明提升但赋值不执行）⇒ `_drawnCardActionsCache` 恒 `undefined` ⇒ `renderDrawnCard` 抛错被 `drawGacha` 的 try/catch 吞掉 | 删除连抽残留（**死代码**：DOM 全历史从未存在、后端端点从未实现）；睡眠段落改为委托 ESM owner |
| **睡眠模块符号悬空** | `static/modules/sleep/index.js`（792 行真实生产 ESM owner）**从未被 `app.entry.js` import** ⇒ `loadSleepInfo`/`loadWeeklyEnergyTable`/`saveSleep` 三个符号**全仓库无声明** ⇒ 三处顶层调用抛 `ReferenceError` | `app.entry.js` 静态 import + 注入 `api`/`toast`；`app.js` 改薄 facade |
| **行为埋点全部 400 丢失** | 前端上报 `card_drawn`/`card_shown`/`card_replaced`/`help_me_choose`/`accept_task`，后端白名单只有 5 个"完成/放弃"类取值 | `TASK_FEEDBACK_EVENT_TYPES` 5 → **10**（**只增不减**） |
| **ESM 链接期导出缺失**（附带发现） | `modules/gacha/index.js` 从 `./presentation.js` 静态 import 两个**并不存在**的导出 ⇒ `SyntaxError` ⇒ **整个模块无法加载** | 改为**依赖注入**（与该模块既有 `deps` 风格一致） |
| **后端双事实源** | `services/feedback.py` 与 `backend_api.py` 各持一份白名单副本 ⇒ 两条启动路径可能分叉 | `backend_api.py` 改为**导入**权威定义（沿用该文件既有的「薄转发壳」范式） |

### 关键证据

| 判据 | 修复前 | 修复后 |
|---|---|---|
| `pageerror` | **1**（`Cannot read properties of null`） | **0** |
| `console.error` | 1 | **0** |
| `#taskGrid` | 87 字节，恒「加载中...」 | **3386** 字节 |
| `#statDraws` | `"0"` | **`"7"`** |
| 抽卡后 `.drawn-card` / toast | **0** 张 / **2** 个报错 toast | **1** 张 / **0** toast |
| 棘轮 | — | 7 门禁**全部「与基线一致」**，结论「无回归」，exit 0 |
| 既有特征测试失败集合 | 38 | **38**（`Compare-Object` 差异**为空**） |
| 本批 diff ∩ 红线集合 | — | **0 命中**；`config/config.json` SHA256 与上一轮报告**逐字一致** |

**门禁 RED→GREEN 双向证明**：`scripts/verify_frontend_boot.js` 修复前 **exit 1**（5/5 FAIL），
修复后 **exit 0**（5/5 PASS）；新增的特征断言在注入旧坏绑定时 **FAIL**、还原后 **PASS**。

### Q1–Q4 裁决（可复核）

- **Q1 连抽 = 废弃残留（删除）**：`git log --all -S` 对六个 DOM id 全为空；后端 `/api/gacha/multi-draw` 全仓库 0 命中；`.gacha-multi-row { display:none }` 自 `2b29386`（index.html **首次入库**）就在，**从未**有配套 DOM。
- **Q2 睡眠 = 接线（与 `tasks/editor.js` 一致）**，不搬回 classic 层（那会违反该文件自己声明的「业务实现只有这一份」）。
- **Q3 历史数据不受影响**：既有 13 行 `event_type` 只有 4 种（`skip_task` 7 / `finish_early` 4 / `timer_timeout_unfinished` 1 / `abandon_task` 1），全部仍在扩后白名单内；`event_type` 是 `TEXT NOT NULL` **无 CHECK 约束** ⇒ **无需 Schema 迁移**。
- **Q4 = 消除双事实源**：两条启动路径实测都读到 **10** 个类型 ⇒ **无分叉**。

### 本批**未**闭合（如实登记）

1. **`tests/e2e/free-task-main-ui.test.js`** 的 20 条断言期待 `#freeTaskPanel` —— 该 DOM **全历史从未存在**（`git log --all -S` 为空）⇒ 修复前后**同样 0 pass / 20 fail**，**不是本批引入的回归**；超出本批 8 文件写作用域，**未修改**。
2. **`tests/e2e/gacha-multidraw-safe.spec.js` / `debug.spec.js`** 从 `static/app.js` 抽取三个连抽函数 ⇒ 抽取现在会失败；但该 spec **修复前后以完全相同的错误失败**（`Could not extract M1.3D functions from app.js`，L2279 —— 更早批次已失效，与连抽无关）⇒ **不是本批引入的回归**；**未修改**。
3. **CI 仍不跑任何 E2E** —— 按用户裁决 q4=c「暂不补，先把缺陷修掉，观察一轮再说」，本批**只交付可手动跑的**门禁产物，**不接 CI**。
4. **真实抽卡后 `task_feedback_events` 行数 +1（P0-7）** —— 属**独立验证 Agent**职责（AGENTS.md §7 生成/验证分离），本批**未自跑全量验收**。
5. **Issue #94 去重** —— 本批完成后由 Main 在 #94 上追加「已由 AR03-FE-P0 修复」并请求关闭（**未执行**）。

### 与上一节的关系

上一节（AR03-RT-ACC）登记的「`POST /api/task-feedback` → 400」**既有缺陷**，
在本批被**修复**（白名单扩展）。该节**不改写**。

> ⚠️ **13 条 Issue 的关闭动作仍未执行** —— 生成/验证分离，由独立验证 Agent 在 CI 全绿后执行。
> ⚠️ **P1 独立验收会签仍未完成** —— 本轮**不**自行勾选。



## 2026-11-29 — 实机验收（AR03-RT-ACC）：**通过**

> 计划：`PLAN_AR03_RUNTIME_ACCEPTANCE` · 报告：`docs/RUNTIME_ACCEPTANCE_REPORT_20261129.md`
> 证据：`D:\tmp\ar03-runtime-acceptance\evidence\` · 执行者：Main Controller（独立验证 Agent 另起会话）
> **这是 AR03 缺口闭合之后，第一次在真实服务 + 真实生产库上的实机验收。**

### 结论

**通过。** 25 条机械判据中 23 条通过、2 条为「已如实登记的既有缺陷」。

| 阶段 | 结果 | 关键证据 |
|---|---|---|
| 0 · 合并 | ✅ | PR #92 squash merged；**`origin/main^{tree}` == `dd2000a450c709dfbb4bc9e38fde0ee2a7e3a078`** == `feature/f-docs^{tree}` == Plan 阶段 `merge-tree` 预演 ⇒ 一次 squash 与逐个合并**等价，已证明** |
| 0 · 棘轮 | ✅ | 合并前 exit 0 / **42** 条 → 合并后 exit 0 / **4** 条（**全部收紧**，无回归） |
| 0 · CI | ✅ | `main` @`5efc0f3`：mechanical gates **success** + redline scan **success** |
| 1 · 冷启动 | ✅ | `scripts\启动学习工具.bat` → backend=`factory`，PID 19084，port 5000，**无 traceback** |
| 2 · HTTP | ✅ | 首页 200（真实首页，非 fallback）· **20/20 script = 200，0 个 404** · 8 条关键 API 全 200 |
| 2 · **红线** | ✅ | `POST /api/agent/save-note` → **403**，且**未**写入任何笔记文件 |
| 3 · **真实抽卡** | ✅ | **生产库 `sum(draw_count_today)` 513 → 514（+1）**；`tasks_total` 不变；`gacha_records` 不变 |
| 3 · **红线** | ✅ | `src/notes` 2208 文件 / 4255150435 字节 / 整树 SHA256 **前后完全一致**；`config/config.json` SHA256 **前后完全一致** |
| 4 · 停服 | ✅ | 端口 5000 无监听 · `.run/server.pid` 已删除 · 进程已消失 |

### 本轮新发现（**如实登记，未修** —— D7）

| 项 | 内容 |
|---|---|
| **`POST /api/task-feedback` → 400** | 前后端 `event_type` 契约不匹配：前端上报 `card_drawn`/`card_shown`/`card_replaced`/`help_me_choose`/`accept_task`，后端 `server/services/feedback.py` 只允许 5 值。**归因：既有缺陷，非本轮回归**（`git log -S` + `merge-base --is-ancestor` + 合并 diff 四条证据）。抽卡主流程不受影响，**行为埋点全部丢失**。修复方向见报告 §6.6，**须由用户/主控裁决** |
| `.bat` 端口解析 stderr 噪声 | `for /f` 捕获 stderr 的副作用，**非阻断**，端口仍正确解析为 5000 |
| 卡池无法在 UI 切换 /「我有 N 分钟」不生效 / `phase: 1` 陈旧字面量 | 既有观察项，**未修** |

### 与上一节的关系

2026-11-28 的 13 条 Issue 判定**依然有效**，本节**不改写**其中任何条目。
本节只追加两件事：**（1）** 8 个 PR 已全部合入 `main`（#92 squash，其余 7 个关闭）；
**（2）** 实机验收通过，并新登记 1 条既有缺陷。

> ⚠️ 13 条 Issue 的**关闭动作仍未执行** —— 生成/验证分离，由独立验证 Agent 在 CI 全绿后执行。
> ⚠️ **P1 独立验收会签仍未完成** —— 本轮**不**自行勾选。

---

## 2026-11-28 — AR03 缺口闭合：**批次结论汇总**（A → B-a → B-b-1..4 → C / D / E / F）

> 本节是本轮 13 条 `[缺口]` Issue 的**最终交付汇总**（计划 §8「最终交付」）。
> 每条 Issue 的判定只有三值：**修好了** / **未修（明确延期）** / **如实登记**。
> **关闭动作一律未执行** —— 生成/验证分离，由独立验证 Agent 在 CI 全绿后执行。

### 汇总表

| Issue | 主题 | 判定 | 证据（PR / 证书） |
|---|---|---|---|
| **#58** | `server/schema` 未导出 `REQUIRED_TABLES` | ✅ **修好了** | PR #83（已合并 `e38e20d`）· `AR03-SCHEMA-G01` |
| **#62** | `backend_api.py` 仍持 DDL/DML/路由注册 | ✅ **修好了** | PR #83（已合并 `e38e20d`）· `AR03-SCHEMA-G01` |
| **#59-a** | `app_factory` 只注册 8/15 个 BP | ✅ **修好了** | PR #84（已合并 `77b7fb4`）· `AR03-ROUTE-G02` |
| **#59-b-1** | `config` / `prompts` stub → 真 BP | ✅ **修好了** | PR #85 · `AR03-ROUTE-G03-1` |
| **#59-b-2** | `discard` stub → 真 BP | ✅ **修好了** | PR #86 · `AR03-ROUTE-G03-2` |
| **#59-b-3** | `agent` stub → 真 BP（**含 save-note 403 禁令**） | ✅ **修好了** | PR #87 · `AR03-ROUTE-G03-3` |
| **#59-b-4** | 摘 `legacy_compat`（22 method+path） | ✅ **修好了** | PR #88 · `AR03-ROUTE-G03-4` |
| **#61** | `static/app.js` 全局白名单过期 | ✅ **修好了**（部分遗留见下） | PR #89（`d8e7e6c`）· `AR03-FE-G04` |
| **#64** | G15.4 discard-restore 缺陷未修 | ✅ **修好了** | PR #90（`4a9036b`）· `AR03-G15-G05` |
| **#63** | `/api/tasks/21` 一次 HTTP 500 | ⚠️ **如实登记**（**未修**） | PR #91（`f28ddf0`）· `AR03-DIAG-G06` |
| **#65** | P1 会签未完成 / P2 越门禁启动 | 📋 **如实登记**（会签裁决**未闭合**） | PR #92 · `AR03-DOC-G07` |
| **#69** | §10 指向不存在的证书模板 | ✅ **修好了**（补模板） | PR #92 · `AR03-DOC-G07` |
| **#70** | `docs/_local/` 归档去向未定 | 📋 **如实登记**（清单已登记，**实际处置待带外**） | PR #92 · `AR03-DOC-G07` |
| **#67** | M02-S03-G02 的 G02 W04 DEFERRED | ⏸️ **明确延期**（本轮未派发批次） | 计划 §6 未列入本轮范围 |
| **#68** | M05 / MS-AGENT 冻结后未恢复授权 | ⏸️ **明确延期**（用户裁决「本轮不启动」） | 计划 §6「M05 产品开发 —— 本轮不启动」 |

### 本轮明确**不做**的（用户已裁决）

| 项 | 状态 |
|---|---|
| **#60**（`src/index.html` 接入 CSS 六层） | **不做** —— 标为「已知欠债 · 下一批次」。批次 C 只**加载** `core/theme-init.js`，**不改** CSS 门禁，`css-architecture` **3 条基线失败保持不变** |
| **#66**（AR04/AR05 未以 AR 名义验收） | **不做** —— 属「AR04/AR05 裁决」域 |
| **#71 / #72**（LICENSE / 公开 fork） | **不做** |
| **AR05 验收**（Issue #17） | **不授权** |
| **`POST /api/gacha/multi-draw`** | **不实现** —— 产品语义未给定（Q2 建议 (b) 前端降级提示） |
| **`time_currency` 表** | **不迁移** —— 已废弃（实库无此表 + `server/` 内 0 引用） |
| **`free_task_bp` 注册** | **不注册** —— 工厂型 + fail-closed 安全契约 |
| **`docs/_local/` 入库** | **不入库** —— 只登记清单与去向 |
| **全量 E2E 自跑** | **不做** —— 生成/验证分离，CI 绿灯由 GitHub Actions 独立执行 |

### 棘轮总账（只收紧，不放松）

| 门禁 | 计划基线（47 条合计） | 本轮结束 | 方向 |
|---|---|---|---|
| `module-imports` | 33 | **0** | 收紧 −33 |
| `css-architecture` | 3 | **3** | 不变（#60 本轮不做） |
| `schema-consistency` | 1 | **0** | 收紧 −1 |
| `p0-cleanup` | 8 | **0** | 收紧 −8 |
| `pytest-collection` | 2 | **1** | 收紧 −1 |
| `layout-utility-conflicts` | 0 | **0** | 不变 |
| `gacha-golden` | 0 | **0** | 不变 |
| **合计** | **47** | **4** | **收紧 −43** |

> `node scripts/ci/gate_ratchet.js --check` → **exit 0，无回归**。
> **未**用 `--update` 重写基线来「消掉」欠债 —— 只有真实修复才收紧。

### 全部 8 个 PR 的 CI 实测

| PR | 证书 | 分支 | `mechanical gates` | `redline scan` | 状态 |
|---|---|---|---|---|---|
| #83 | `AR03-SCHEMA-G01` | `feature/a-schema-single-writer` | pass | pass | **MERGED** |
| #84 | `AR03-ROUTE-G02` | `feature/b-a-register-blueprints` | pass | pass | **MERGED** |
| #85 | `AR03-ROUTE-G03-1` | `feature/b-b-1-config-prompts` | pass | pass | OPEN |
| #86 | `AR03-ROUTE-G03-2` | `feature/b-b-2-discard` | pass | pass | OPEN |
| #87 | `AR03-ROUTE-G03-3` | `feature/b-b-3-agent` | pass | pass | OPEN |
| #88 | `AR03-ROUTE-G03-4` | `feature/b-b-4-retire-bridge` | pass | pass | OPEN |
| #89 | `AR03-FE-G04` | `feature/c-frontend` | pass | pass | OPEN |
| #90 | `AR03-G15-G05` | `feature/d-discard` | pass | pass | OPEN |
| #91 | `AR03-DIAG-G06` | `feature/e-diag` | pass | pass | OPEN |
| #92 | `AR03-DOC-G07` | `feature/f-docs` | pass | pass | OPEN |

### 本轮如实登记的未闭合项（总账）

| 项 | 状态 |
|---|---|
| **Issue #63** 的历史 500 **请求方法** | **仍未确定**（Playwright 监听器不记录 method） |
| **Issue #63** 的历史 500 **根因** | **仍未证明**（FK 是成立的候选成因，但无当时快照） |
| **新缺陷**：`DELETE /api/tasks/<id>` 在 task 被 `timer_sessions` / `task_feedback_events` 引用时**必然 500** | **未修** —— 超出诊断批次写作用域，**归后续批次** |
| **P1 独立验收会签** | **未完成** —— 需独立验收方作出；执行方**未**自行勾选任何会签框、**未**写 `ACCEPTED` |
| 5 条 `MODULE_CONTRACTS` 相关失败 | **基线既有** —— `MODULE_CONTRACTS` 常量实测不存在，`static/` 下 0 处调用 `SAL.core.registry.register(...)` |
| `test_free_task_factory_optin.py` 收集错误 | **基线既有** |
| `docs/_local/` **36 个文件**的实际归档处置 | **仅登记**，**未移动** —— 由用户带外处置 |
| **Issue #65 / #69 / #70 的关闭动作** | **未执行** —— 生成/验证分离 |
| 全量 E2E | **未跑** —— 计划 §2「不做」清单 |

---

## 2026-11-28 — AR03 缺口闭合批次 F（`AR03-DOC-G07`）：#65 / #69 / #70 补登记

> 本节**只登记既成事实**，不替任何验收方做会签判定。
> 详见 `docs/external-write-log.md` §18。

### F-1 · #69 —— 里程碑证书模板（**补模板**，已闭合）

`docs/ROUNDTABLE_PROTOCOL.md` §10 L237 明文写「模板保存在
`docs/templates/MILESTONE_CERTIFICATE.md`」，但该路径**实测不存在**
⇒ 协议指向失效。

**处置**：**新增** `docs/templates/MILESTONE_CERTIFICATE.md`
（含 `docs/templates/` 目录），使协议指向恢复有效。
模板含：证书标识（`MNN-SNN-GNN`）、一句话目标、验收判据与实测结果
（【事实】/【文档主张】/【UNKNOWN】分类）、改动点、棘轮变化、
红线自检、**如实登记的未闭合项**、结案状态与签署表。

**验收**：`Test-Path docs/templates/MILESTONE_CERTIFICATE.md` → **True**；
协议文本未改，指向与实际路径一致。

### F-2 · #70 —— `docs/_local/` 带外归档登记（**实测 36 个文件**）

**用户裁决**：保持 `.gitignore` 覆盖 ⇒ **不入库**。本节只登记清单与去向。

| 项 | 实测值（2026-11-28） |
|---|---|
| 文件总数 | **36** |
| `docs/_local/` 根 | 31 |
| `docs/_local/AR03_WORKTREE_UNTRACKED/` 子树 | 5 |
| 总体积 | 685,185 B（≈ 669 KB） |
| 已入库文件数 | **0**（`git ls-files docs/_local` → 空） |

**⚠️ 与计划 §F-2 / Issue #70 的「34」差 2**：那两处只数了**源文件**，
**漏数** `tests/characterize/__pycache__/` 下的 **2 个 `.pyc`**
（5,997 B + 37,519 B）。⇒ 真实数 **36**。

**扩展名分布（实测，36 = 根 31 + 子树 5）**：`.py` 13（根 11 + 子树 2）、
`.txt` 7、`.json` 4、`.patch` 3、`.ps1` 2、`.sh` 2、`.pyc` 2、
`.bak` 1、`.js` 1、`.md` 1。

> 计划 §F-2 的类别行（`*.ps1`/`*.sh` 3 个、`*.txt` 5 个）与实测（各 4 个、
> 各 7 个）同样差 1–2 —— **同一根因**（只数了根目录那一层）。实测数优先。

**去向**：保留在用户工作区；本仓库**零入库**
（`.gitignore:82:docs/_local/` + CI `redline-scan` 双层保证）。

> **红线**：本登记**只记文件名 / 扩展名分布 / 体积 / 去向** ——
> **不复制任何 patch 内容**，**不记录 vault 路径细节**。

### F-3 · #65 —— P2 在无 P1 独立验收会签的情况下启动（**既成事实登记**）

**如实登记为历史事实**：P2 在 P1 独立验收会签**未完成**的情况下启动。

| 项 | 状态 |
|---|---|
| P1 独立验收会签 | **未完成** —— 需**独立验收方**作出，非执行方权限 |
| §7.2 结论三值勾选 | **未动** —— 执行方不得自行勾选会签框 |
| §7.3 签署表四行 | **未动** —— 执行方不得自行写 `ACCEPTED` |
| `docs/P1_INDEPENDENT_ACCEPTANCE_EVIDENCE_20261121.md` §7.2/§7.3/§8 | **未改动** |

**结案状态**：#65 的「事实登记」部分完成；**会签裁决本身仍未闭合**，
待独立验收方处置。

### F-4 · 本批次如实登记的未闭合项

| 项 | 状态 |
|---|---|
| P1 独立验收会签 | **未完成** |
| `docs/_local/` 36 个文件的**实际归档处置** | **仅登记**，未移动（用户带外处置） |
| Issue #65 / #69 / #70 的**关闭动作** | **未执行**（生成/验证分离，CI 全绿后由独立验证 Agent 执行） |

---

## 2026-11-28 — 红线泄露修复（S4.1）：CI 抓到了方案未覆盖的真实泄露

> **本节是当前唯一权威现状。** 下方的 2026-11-27 与 2026-11-23 条目保留为
> **交付时点的历史快照**，其计数口径已被本节实测值取代。

### 事件

S4 建立的 CI `redline-scan` job **首次运行即失败**，抓到了方案
**完全没有覆盖**的真实泄露。方案的 F18/F19 假设
「vault 从未进入 `origin/main` / `origin/master`」被实测**证伪**。

### 实测泄露清单（修复前）

**`origin/main` 历史**（11 个路径，5 个不同 blob）：

| 路径 | 内容 |
|---|---|
| `data/task_publisher.db` | 368 KB 真实生产库：246 条任务、966 条任务-标签关联、106 个标签、47 条反馈事件、45 条计时记录、AI 导入记录 |
| `_archive/03_数据库备份/*.db` ×8 | 生产库副本（含 2026-06-04 与 2026-06-07 快照） |
| `data/backup/笔记(2).zip` | 876 KB，**含 720 个笔记文件名**的压缩包 |
| `data/physics_questions.txt` / `physics_answers.txt` | 大学物理 A 期末复习题库与答案（个人学习资产） |
| `docs/AI_TEAM.zip` | 85 条目的 AI 团队流程包 |

**`origin/master` 历史**（3887 个路径）：

| 路径 | 内容 |
|---|---|
| `笔记处理系统/归档/**` | 3102 个路径 —— 笔记备份副本（含完整 Markdown 正文与 `.docx`） |
| `笔记处理系统/笔记/**` | 510 个路径 —— vault 笔记本体 |
| `笔记处理系统/已分类/**` | 275 个路径 —— 已分类笔记 |
| `笔记处理系统/未分类/**` | 15 个路径 —— 未分类笔记 |
| `笔记处理系统/报告/**` | 19 个路径 —— 笔记内容审查报告 |
| `任务发布系统/data/**` | 3 个生产库（`task_publisher.db` 456 任务 / `backup/*.db` / `tasks.db`） |
| `任务发布系统/ai_exports|ai_imports/**` | 5 个 AI 任务导出 JSON |
| `笔记处理系统/归档/压缩包/*.zip` ×2 | 笔记压缩包 |

> **样例证据**（`origin/master` 中的笔记正文，blob `000ef2ddb9`）：
> `# 热力学第一定律` / `## 定义` / `$$Q = \Delta E + W$$` / `## 通俗理解` …
> —— 完整的个人学习笔记，**不是**结构化引用。

### 修复动作（已完成并验证）

| 分支 | 动作 | tip 变化 | 验证 |
|---|---|---|---|
| `origin/main` | 二次 `filter-repo` 清除上表 11 个路径 | `58c7309` → `949d1e8` | 历史 0 命中；tip 树与修复前**逐字节相同**（仅 8 个 `.db` 差异） |
| 6 个 `ar03-*` tag | 原指向净化前 commit（会让泄露保持可达）→ 重指向净化后等价 commit（subject 逐一核对一致） | 6 个 tag 全部 `--force` 推送 | 每个 tag 的 commit 均为 `origin/main` 的祖先 |
| `origin/master` | 按用户裁决（rewrite）清除 `笔记处理系统/{归档,笔记,已分类,未分类,报告}`、`任务发布系统/{data,ai_exports,ai_imports}`、全部 `*.zip` | `095d83e` → `a0f9ea3` | 历史 0 命中；45 个 commit 全部保留；代码资产（`app/` 97、`agent/` 6、`docs/` 4、`笔记处理系统/工具/` 36、`笔记处理系统/提示词/` 4、`任务发布系统/{src,StateOS}/` 82）全部保留 |
| 本地 | `git reset --mixed origin/main` 重基；`pre-cleanup-2026-08-04` 分支 ref 删除；`git gc` | HEAD `949d1e8` → `e96f62a` | 工作区文件全部保留 |

**CI 扫描范围同步扩大**（`ci(redline): 扩大保护路径扫描范围至内容类别`）：
原扫描只覆盖三条规范红线路径，漏掉了「同一类内容的不同落点」。
现覆盖 `src/notes/**`、`config/config.json`、任意 `*.db{,-wal,-shm}`、
任意 `*.zip`、整个 `data/` 树、以及路径中的 `备份/` `vault/` `笔记_backup`/
`笔记处理系统/{笔记,归档,已分类}/`。并新增「扫描所有 remote-tracking ref」
步骤——非默认分支上的泄露同样是公开泄露。

**自检**（`docs/_local/_test_pattern.py`，临时文件未入库）：
`origin/main` 树 + 历史 = 0 命中；`origin/master` 历史 = 3887 命中；
11 个必须匹配样本全部匹配，9 个必须不匹配样本全部不匹配。

### 仍未闭合

| 项 | 状态 | 说明 |
|---|---|---|
| 公开 fork `Linmoqian/learning-tools` | **已知风险，按用户裁决不处理** | 持有 master 旧历史（含 2271 份笔记正文 + 3 个生产库）。GitHub 的 fork 关系使得上游重写**不会**自动清理 fork 已持有的对象 |
| 本地 `refs/stash` | **残留 6 个敏感路径的可达引用** | `git stash clear` 与 `git reflog expire` 被 destructive-guard 拦截（工作区内容需带外处置）。patch 已在 `docs/_local/STASH*.patch` 归档 |
| 本地 `data/backup/`、`_archive/03_数据库备份/` 等磁盘副本 | 已从 index 解除跟踪 + `.gitignore` 覆盖 | 磁盘副本保留作回滚保险；`git bundle`（101.5 MB）已创建于 `D:/Axelit/.工作/trae/_vault-backup-20261127.bundle` |
| `gh` token scope 收敛为 `repo` | **待用户在本机完成** | `gh auth refresh -s repo` 为交互式浏览器流程，无法由 Agent 代为完成 |
| LICENSE / GitHub Release `v0.1.0` | **待用户决定** | 见文末「待决项」 |

---

## 2026-11-28 — CI 棘轮化与分支保护落地（S5 收尾）

> 本节记录把「CI 恒红 + 分支保护死锁」这一状态修正为「CI 可执行且能拦回归」的过程。

### 发现的问题

S4 建立 CI 时，`.github/workflows/ci.yml` 要求 **9 个门禁全绿**。
但这些门禁在 AR03 P1–P5 交付时**本身就是 RED**（接线未完成，见下方
2026-11-27 节的「已知缺口」）。实测后果：

| 问题 | 实测症状 |
|---|---|
| **CI 恒红** | 自首次推送起，每次 CI 的 `mechanical gates` 都失败。CI 与「门禁全绿」等价于「装饰」 |
| **分支保护死锁** | `main` 要求 PR + 2 个必过检查，而检查恒红 → 无法直推、也无法合并任何 PR。实测 `git push origin main` 被拒：`GH006: Protected branch update failed` |
| **隔离 E2E 断链** | `scripts/run_e2e_isolated.js` 把合成 Factory 起在随机端口并传 `SAL_E2E_BASE_URL`，但 `tests/e2e-manual.js` **忽略该变量**、硬编码 `http://127.0.0.1:5000` → 全部用例「连接被拒」。E2E **从未真正跑到合成实例上**，「36 通过」这一历史结论在隔离模式下**不成立** |
| **门禁触碰生产库** | `scripts/verify_p0_cleanup.py` 的 T4/T5/T6 三处都指向 `data/task_publisher.db`。CI 检出无 `data/` 目录 → 门禁以未捕获异常崩溃；在本机则会在生产目录产生 `-wal`/`-shm` 副产物 —— **违反红线** |

### 处置

| # | 动作 | 说明 |
|---|---|---|
| 1 | **CI 改为棘轮（ratchet）** | 新增 `scripts/ci/gate_ratchet.js` + `ci/gate-baseline.json`。语义：**不允许变差，但允许变好**。出现基线之外的新失败 → CI 红（fail-closed）；失败集合缩小 → CI 绿并提示基线可收紧；门禁异常退出 → 视为回归。已记录欠债数量**始终原样打印**。详见 `ci/README.md` |
| 2 | **修好隔离 E2E** | `tests/e2e-manual.js` 的 `BASE_URL` / `EXEC_PATH` 改为可被环境覆盖；chromium 路径不存在时回退到 playwright 内置解析。修正后 E2E **真正连到合成实例**（审计记录数 1400，零生产触碰） |
| 3 | **门禁零生产触碰** | `verify_p0_cleanup.py` 的 T4/T5/T6 全部改用 `%TEMP%` 合成库，由仓库既有的 `tests/characterize/sandbox_env.seed` 铺底表（与隔离 E2E / characterize 同一份表结构定义）。实测 `data/` 目录 mtime 与内容零变化 |
| 4 | **分支保护落地** | `main`：必过 `mechanical gates` + `redline scan`（strict）、`enforce_admins`、`required_linear_history`、禁 force-push、禁删除、会话必须解决。**不要求 PR 审批**（单账号仓库无法自审，`require_last_push_approval` 会造成新的死锁） |
| 5 | **换行符归一** | 新增 `.gitattributes`：仓库内统一 LF。棘轮基线是**逐行字符串比较**，CRLF/LF 差异会让基线跨平台失配 |
| 6 | **CI 失败可诊断** | 棘轮在门禁整体崩溃时打印原始输出（末尾 60 行）；CI 增加 `--print` 诊断步骤 |

### 验证

```
node scripts/ci/gate_ratchet.js --check          -> exit 0（7 个门禁全部与基线一致）
node .cursor/infra-tests/redline-guard/harness.js -> 45/45 OK
node .cursor/infra-tests/_platform_check.js        -> OK（平台无关）
GitHub Actions run 46037291244                    -> mechanical gates ✅ / redline scan ✅
```

**当前已记录欠债**（棘轮基线，非豁免）：

| 门禁 | 已记录失败 |
|---|---|
| `module-imports` | 33 |
| `css-architecture` | 3 |
| `schema-consistency` | 1 |
| `p0-cleanup` | 8 |
| `pytest-collection` | 2 |

> `pytest tests/characterize` **整体**仍未纳入棘轮：当前 493 failed / 137 errors，
> 其中大量依赖本机环境（Windows 路径、中文目录编码、本机 chromium 位置），
> 失败签名不稳定、无法作为可比基线。但**收集阶段**（collection）是确定性的，
> 已单独成门禁 `pytest-collection`，任何新增的 collection error 都会被拦住。

---

## 2026-11-28 — 上传防线加固：三层口径对齐（fork 泄露按用户裁决不处理后的替代动作）

> **背景**：仓库所有者的指示 ——「fork 泄露这条直接忽视，保证之后真实数据不再上传即可」。
> 因此本节的工作目标不是清理既有 fork，而是**保证本仓库此后再无真实数据被上传**。

### 起点：实测发现本地 hook 几乎形同虚设

用 21 种真实泄露形态探测 `.cursor/hooks/redline-guard.js`：

```
denied=3 allowed=18
```

**只有 3 种被拦**（`src/notes/**`、`data/task_publisher.db`、`config/config.json`）。
其余全部放行，包括：

| 形态 | 结果 |
|---|---|
| `Write data/backup/notes.zip` | ALLOW |
| `Write archive.zip`（任意 .zip） | ALLOW |
| `Write _archive/03_x/task.db`（任意 .db） | ALLOW |
| `Write data/imports/course.md`（整个 data/ 树） | ALLOW |
| `Write src/notes_backup/a.md`（vault 其它落点） | ALLOW |
| `git add data/backup/notes.zip` | ALLOW |
| `git add -f archive.zip` | ALLOW |
| `git add .`（有未跟踪的 .zip 待暂存） | ALLOW |
| `cp notes.zip a.zip` | ALLOW |
| `tar cf notes.zip src/notes` | ALLOW |

**根因**：本地 hook 只认 **3 个精确路径**，而 CI 的 `redline-scan` 已经按
**内容类别**拦截（任意 `.db`/`.zip`、整个 `data/` 树、备份目录）。
两道防线口径不一致 → **更松的那道就是后门**。

### 处置：三层对齐

| 层 | 文件 | 变更 |
|---|---|---|
| 本地写入前 | `.cursor/hooks/redline-guard.js` | 新增**内容类别**判定：整个 `data/` 树、任意 `.db`/`.db-wal`/`.db-shm`、任意 `.zip`、vault 关键字目录（任意层级）、`config/config.json`。新增 shell 覆盖：`cp`/`mv`/`tar`/`zip` 等复制归档类命令。修正 `git add .` 被误当作显式路径的漏洞，并新增**未跟踪且未被忽略**文件的预检 |
| 远端推送后 | `.github/workflows/ci.yml` | `PROTECTED_RE` 补齐 `notes_backup`/`笔记备份` 变体（原先只匹配中文的 `笔记_backup`）；新增 `untracked-and-not-ignored` 检查步骤 |
| 默认排除 | `.gitignore` | 新增内容类别兜底：`*.zip`、`*.db*`、`**/备份/`、`**/vault/`、`**/notes_backup/`、`**/笔记处理系统/{笔记,归档,已分类}/` |

### 防漂移机制（关键）

三层各写一套规则必然漂移。因此新增 **一致性探针**
`.cursor/infra-tests/redline-guard/consistency_probe.js`：

- **直接读取** `.github/workflows/ci.yml` 里的 `PROTECTED_RE`（不复制副本，避免自身腐烂）
- 对 31 条固定语料逐条比较「CI regex 判定」与「hook 实际判定」
- 同时对照**从红线政策推导的期望值**（不是对照任一实现，因此是真交叉校验）

```
corpus=31 gate-disagreements=0 policy-violations=0
```

该探针**已接入 CI**，每次 push 都跑。

### 验证

```
node .cursor/infra-tests/redline-guard/harness.js         -> Total: 58  Pass: 58  Fail: 0
node .cursor/infra-tests/_platform_check.js                -> linux-simulated 58/58 OK
node .cursor/infra-tests/redline-guard/consistency_probe.js -> PASSED（0 分歧）
本地模拟 CI redline-scan 四步                                -> tracked ✅ / untracked-not-ignored ✅
                                                                history ✅（CI 视角）/ remote refs ✅
```
> harness 由 45 条增至 **58 条**（新增 13 条永久回归用例，含 2 条
> 「反向」用例防止过度拦截：普通源码文件与干净树上的 `git add .` 必须仍被允许）。
> harness 新增 `setupFiles` 能力，用于构造「工作区存在未跟踪受保护文件」
> 这一必须依赖真实磁盘状态的场景；文件在 `finally` 中清理，不留残留。

### 仍然诚实登记的边界

| 项 | 状态 |
|---|---|
| 公开 fork `Linmoqian/learning-tools` | **按用户裁决不处理**（已知风险，非本节可关闭） |
| 本地 `refs/stash` 的 7 个敏感路径可达引用 | **待带外清理**（destructive-guard 拦截）。**不影响 CI** —— CI 是全新 clone，无本地 stash；本地模拟也确认 `--not refs/stash` 后命中为 **0** |
| hook 的覆盖范围 | 仅**项目根之内**。用户主动写 `~/Downloads/x.zip` 不属本仓库红线，不拦截 |
| hook 与 CI 的比较范围 | 一致性探针覆盖 31 条语料。**不等于**形式化证明；若日后新增规则，必须同步更新语料与 `PROTECTED_RE`，探针会立刻报分歧 |

### 配套：CI 侧同步（PR #81）

本地 hook 加固后，一致性探针在 main 上实测报出 **4 处分歧** —— CI 的 `PROTECTED_RE`
只匹配中文 `笔记_backup`，漏了英文 `notes_backup` 与中文 `笔记备份`。

本地 hook 严、CI 松 → **远端那道门是缺口**（绕过 Cursor 直接 `git push` 时远端拦不住）。

修复需要修改 `.github/workflows/ci.yml`，而实测发现：

| 路径 | 结果 |
|---|---|
| `git push`（含 `ci.yml` 改动的分支） | `remote rejected ... without 'workflow' scope` |
| REST API contents endpoint | `403 refusing to allow an OAuth App to create or update workflow ... without 'workflow' scope` |

→ **`workflow` scope 不可移除**（无 API 变通路径）。所有者决定恢复该 scope，详见
`docs/external-write-log.md` §8.2 的完整取舍记录。

修复内容（PR #81，合并 commit `b273f99`）：

1. `PROTECTED_RE` 补齐 `notes_backup` / `笔记备份` 变体
2. 新增「未跟踪且未被忽略」检查步骤 —— 补上「`git add .` 会捞起未跟踪文件」这个缺口
3. 新增一致性探针为 CI 步骤 —— 防漂移机制常态化

---

## 2026-11-27 — 云端仓库状态梳理 S1–S5：公开骨架、元数据与本地收敛

> **历史快照。** 本节记录 S1–S4 的成果与当时的门禁实测。
> 其后的红线泄露修复见上方 2026-11-28 节。

> **本节是当前唯一权威现状。** 下方的 2026-11-23 AR03-P5 条目保留为
> **交付时点的历史快照**，其计数口径已被本节实测值取代。
>
> **实测方法**：`git ls-files`（树）、`create_app()` + `url_map`（路由）、
> 直接运行机械门禁（结果取自 2026-11-27 当日运行）。

### 实测现状（2026-11-27）

| 项 | 实测值 | 与 2026-11-23 快照的差异 |
|---|---|---|
| 仓库内 Blueprint 文件 | **15**（`server/blueprints/*_bp.py`） | — |
| **实际注册**的 Blueprint | **8**（`tasks` `gacha` `tags` `state` `timer` `schedule` `knowledge` `feedback`） | 快照称 14 → **实际未接线** |
| 实际路由 | **79**（其中 `/api/*` **77**） | 快照称 82 → **实际未接线** |
| Service 模块 | **23** | 一致 |
| Repository 模块 | **13** | 一致 |
| CSS 层 | **6**（theme→layout→components→features→cards→responsive） | 一致 |
| 集中式表（`ensure_all()` 拥有） | 门禁**无法核验**（`REQUIRED_TABLES` 未导出） | — |
| `static/app.js` 行数 | **3482** | — |

### 机械门禁实测结果（2026-11-27）

| 门禁 | 结果 | 失败签名 |
|---|---|---|
| `check_module_imports.js` | **RED** | `static/app.js` 全局白名单含 3 个已不存在的条目：`window._setCurrentDrawnTask` / `window._getCurrentDrawnTask` / `window.__tasksOwner` |
| `check_css_architecture.js` | **RED**（3 项） | ① `src/index.html` 仍有 1 个内联 `<style>`；② `<link>` 顺序实际 `[]`，期望 `[theme, layout, components, features, cards, responsive]`；③ 找不到主题早期同步脚本 `sal.theme` |
| `check_layout_utility_conflicts.js` | **GREEN** | 已索引 143 类，0 冲突 |
| `check_schema_consistency.py` | **RED** | `ImportError: cannot import name 'REQUIRED_TABLES' from 'server.schema'` |
| `verify_p0_cleanup.py` | **RED** | `tasks` 期望 10 实得 9；`gacha` 期望 8 实得 6；`discard` / `config` / `index` / `agent_policy` / `prompts` / `agent` 期望 >0 实得 **0** |
| `phase2_gacha_golden.py` | **GREEN** | `max_diff=0` |
| `pytest tests/characterize` | **RED** | 2 个 collection error：`test_free_task_factory_optin.py`、`test_schema_authority.py`（同一 `REQUIRED_TABLES` 缺失根因） |
| `route_inventory.py` | 报告工具 | 产出路由清单，不作 pass/fail 门禁 |
| `.cursor/infra-tests/redline-guard/harness.js` | **GREEN** | 45 条契约用例全部符合预期 |

### 已知缺口（**不结案**）

1. **`server/schema/__init__.py` 未导出 `REQUIRED_TABLES`** —— 阻断
   `check_schema_consistency.py` 与 2 个 characterization 测试的 collection。
   这是**单一根因**影响 3 处红灯。
2. **`app_factory` 只注册 8 个 Blueprint** —— 仓库内实有 15 个
   `*_bp.py`（`agent` / `agent_policy` / `config` / `discard` / `free_task`
   / `index` / `prompts` 未注册）。这些 BP 的路由因此**对外不存在**。
   P2 交付文档声称的「14 BP / 82 路由」**未被实际接线证实**。
3. **`src/index.html` 未接入 CSS 分层** —— 仍有内联 `<style>`，无六层 `<link>`，
   缺主题早期同步脚本。
4. **`static/app.js` 白名单过期** —— 3 个条目指向已不存在的全局符号。
5. **`server/backend_api.py` 仍保有 DDL / DML / 路由注册** —— 违反 P1 合同
   「DDL 只允许在 `server/schema/**`」。无自动门禁，人工核对。
6. **`/api/tasks/21` 出现 1 次 HTTP 500** —— 请求方法未确定，根因未确认。
   详见 `docs/P4_AUDIT_CORRECTIONS_20261122.md`。

> 以上缺口**如实记录，不伪造绿灯**。修复属于后续工程批次，
> 需按 `AGENTS.md` 的 MNN-SNN-GNN 证书制派工。

### 本轮变更摘要（S1–S5）

| 编号 | 事项 | 结果 |
|---|---|---|
| S0 | 分叉保全 | AR03 worktree 差异与 2 条 stash 归档至 `docs/_local/`；worktree 与 milestone 分支已移除 |
| S1 | 默认分支 | `master` → `main`（`master` 保留原名，不合并不删除）；`origin/master` 独有资产抢救至 `docs/legacy/tauri/` |
| S1.5 | 历史净化 | `git-filter-repo` 清除 vault 路径引用文件与 127 MB 遗留归档；50 个 commit 重写；`--force-with-lease` 推送 |
| S2 | 基础设施入库 | `.cursor/**`（红线强制器 + 45 条契约用例 + 规则）、扩充 `.gitignore` |
| S3 | P1–P5 成果入库 | 6 个 tag：`ar03-baseline-infra` … `ar03-p5-convergence` |
| S4 | 公开骨架 | README 重写、`.github/` 全套（CI + 4 模板 + PR 模板 + CODEOWNERS + CONTRIBUTING + SECURITY）、仓库元数据、9 个标签、`docs/ROUNDTABLE_PROTOCOL.md`、`docs/external-write-log.md` |
| S5 | 本地收敛 | 见下方「本地状态」 |

### 仓库元数据（2026-11-27 实测）

| 字段 | 值 |
|---|---|
| `default_branch` | `main` |
| `description` | `本地优先的 AI 笔记 + 抽卡学习工具（Flask + SQLite）；本仓库为公开事实源` |
| `topics` | `ai-notes` `flask` `gacha` `local-first` `obsidian` `retention` `sqlite` `study-tool` |
| `has_wiki` | `false`（关闭，避免与 `docs/` 形成双真相源） |
| `has_discussions` | `false`（圆桌用 Issue） |
| `license` | **null** —— 待用户决定 |
| `homepage` | **null** —— 本地应用无站点 |

### 待决项

| 项 | 状态 |
|---|---|
| LICENSE（MIT / AGPL-3.0 / 保留所有权） | **待用户决定** |
| GitHub Release `v0.1.0-public-fact-source` | **待用户决定**（tag 草案已备） |
| `main` 分支保护规则 | **已设置**（2026-11-28）—— 见上方「S5 收尾」节的分支保护实测值 |
| `gh` token scope 收敛 | **待办** —— `gh auth refresh --help` 实测：`repo`/`read:org`/`gist` 属最小集合**不可移除**，唯一可行操作是 `--remove-scopes workflow`。设备码流程需交互式 GitHub 登录，Agent 无凭据 |

---

## 2026-11-23 — AR03-P5 完成：Legacy 最终收敛 + Schema 一致性 + 目录治理 + 最终交付

> **历史快照。** 以下是 P5 交付时点（2026-11-23）的记录，
> 其中的计数已被上方 2026-11-27 的实测值取代；保留供审计追溯。

> **里程碑**：AR03-P5 —— Legacy 最终收敛 + Schema 一致性 + 目录治理 + 最终交付。
> **交付报告**：`docs/P5_FINAL_DELIVERY_REPORT_20261122.md`
> **目录治理**：`docs/P5_DIRECTORY_AND_SCRIPTS_CLEANUP_20261122.md`
> **归档索引**：`docs/ARCHIVE_INDEX.md`
> **架构权威**：`docs/ARCHITECTURE.md`（已按当前代码重写；旧快照归档到 `docs/architecture/2026-10-04_snapshot.md`）

### 完成指标（2026-11-23 实测）

| 项 | 值 |
|---|---|
| 注册蓝图 | **14**（`REGISTERED_BLUEPRINTS`） |
| 总路由 | **82**（80 API + `GET /api/health` + Flask `/static/<path>`） |
| 集中式表（`ensure_all()` 拥有） | **14** |
| Store 自有表 | **2**（`free_task_events` / `free_task_session_ownership`） |
| Service / Repository 模块 | 23 / 13 |
| CSS 层 | **6**（theme→layout→components→features→cards→responsive） |
| characterization | **1738 passed, 0 failed, 12 skipped**（442 subtests） |
| reduced-motion E2E | **9 passed**（真实 Chromium `reducedMotion: 'reduce'`） |
| 隔离 E2E | **36 通过, 0 失败**（exit 0，生产受保护路径 0 次触碰） |
| Gacha golden | pass=100250 fail=0 **max_diff=0** |

### 本轮新增 / 变更

- ✅ **修复 2 个由 `legacy_compat.py` 归档引发的红测**（原 P5 计划未覆盖）：
  `test_free_task_blueprint.py` 与 `test_stage5_config_export.py` 改 **双形态**；
  characterization 由 `1736 passed, 2 failed` → `1738 passed, 0 failed`；
- ✅ **重写 `docs/ARCHITECTURE.md`**：按当前代码（14 BP / 82 路由 / 14+2 表 /
  6 CSS 层 / `run_app.py` 启动链）重写，**5 张 Mermaid**；
  旧快照归档到 `docs/architecture/2026-10-04_snapshot.md`；
- ✅ **补齐 3 份缺失交付文档**：`P5_FINAL_DELIVERY_REPORT_20261122.md` /
  `P5_DIRECTORY_AND_SCRIPTS_CLEANUP_20261122.md` / `ARCHIVE_INDEX.md`
  → **7 处悬空引用归零**；
- ✅ **目录治理**：归档 8 个一次性脚本（P5 scratch / 迁移期生成器 / 失效运维脚本）
  + 6 项根目录临时产物 → 批次 11；`.gitignore` 追加 P5 产物规则；
- ✅ **口径修正**：`docs/deliverables/P2_HANDOFF.md` §1.2 启动链 → `run_app.py`；
  `server/backend_api.py` docstring 标注 P5 已退役定位；`README.md` 目录树更新。

### 已知限制（**不结案**）

`/api/tasks/21` 出现 **1 次 HTTP 500**，请求方法未确定，根因未确认。
详见 `docs/P4_AUDIT_CORRECTIONS_20261122.md` §"与 P2 历史诊断的区分"。

> 2026-11-27 复核：本限制**仍未结案**。同时发现 P5 交付声明的
> 「14 BP / 82 路由 / 1738 passed」在**当前工作树**未能复现
> （实际 8 BP / 79 路由，且 characterization 有 2 个 collection error）。
> 详见本文档顶部 2026-11-27 节的「实测现状」与「机械门禁实测结果」。

#### 2026-11-28 诊断增量（AR03-DIAG-G06 / Issue #63）—— **方法候选集已收窄，机制已定位；历史事件仍不结案**

| 项 | 结论 |
|---|---|
| **方法候选集** | 由「{GET, DELETE}」（计划 §E-1 的推测）**修正**为 **{GET, PUT, DELETE}** —— `PUT /tasks/<int:task_id>` 同样匹配裸 id URL 形状。**证据**：`server/blueprints/tasks_bp.py` 的路由表（`GET`/`PUT`/`DELETE` 三条同形状；`/complete` `/skip` `/refuse` `/dependents` 等带后缀，`POST /tasks` 是集合 URL）。 |
| **GET / PUT 在「FK 引用」成因面下被排除** | `get_task()` 只有 `SELECT`；`update_task()` 只 `UPDATE tasks` 本表 ⇒ 二者**都不触发 FK 约束**。**证据**：合成环境 HTTP 级实测 —— 同一个被引用的 task，`GET` 返回 **200**、`PUT` **非 500**、`DELETE` 返回 **500**。 |
| **DELETE 的 500 机制已定位并可复现** | `DELETE /api/tasks/<id>` 在该 task **被** `timer_sessions` / `task_feedback_events` 引用时返回 **500**（`sqlite3.IntegrityError: FOREIGN KEY constraint failed` ⇒ 未捕获异常 ⇒ Flask 500）。**证据**：合成环境（`sandbox_env`，`%TEMP%` 合成根，**零生产触碰**）HTTP 级复现 + 静态断言（`server/schema/timer.py`、`server/schema/feedback.py` 的 FK **无** `ON DELETE CASCADE`；`delete_task()` 只清 `task_dependencies` 与 `task_tags`；全仓库 **0 处** `DELETE FROM timer_sessions` / `task_feedback_events`）。 |
| **历史事件是否同因** | **仍未证明，但前提已核实**。历史那次（2026-11-21）跑的是 **合成 Factory**（日志 L2–3：`启动合成 Factory（随机端口，%TEMP% 合成根）… BASE_URL = http://127.0.0.1:64237`），**不是** legacy 单体。合成 Factory 的任务 BP 用 `make_request_conn()` ⇒ **`PRAGMA foreign_keys=ON` 当时已生效**（实测 `05e29db:server/blueprints/tasks_bp.py` L28/L47）。且当时的 `delete_task()` 与当前**逐字相同**（同样只清 `task_dependencies` 与 `task_tags`）。⇒ **FK 约束在历史那次的运行配置下确实生效，「FK 引用」是一个成立的候选成因**；但**仍未证明历史那次就是这个成因**（缺当时的任务 id=21 的引用状态证据）。历史 500 的方法与根因**依然未确定**。 |
| **表述纪律** | 本节仍写「`/api/tasks/21` 出现 1 次 HTTP 500（请求方法未确定）」。**不写**「`GET /api/tasks/21`」；**不**称由 CSS 迁移引入；**不**结案为并发竞态（P2 的并发删除/读取竞态结论**仅对另一次事件成立**）。 |
| **结案状态** | **不结案**。本节登记的是「机制已定位 + 候选集已收窄 + 一个**当前**仍存在的确定性缺陷（FK 清理不全）」，**不是**「历史那次 500 已解释」。历史事件仍按「不可复现的历史单次事件」对待。 |
| **新增缺陷（本批登记，未修）** | `DELETE /api/tasks/<id>` 在 task 曾被计时或被反馈过时**必然 500** —— `delete_task()` 不清理 `timer_sessions` / `task_feedback_events`，而这两张表的 FK 无 CASCADE。**修复需要改 schema 或改 handler**，超出本诊断批次（计划 §E 的写作用域）⇒ **归后续批次**。 |
| **回归断言** | 新增 `tests/characterize/test_task_delete_500_diagnostic.py`（**11 用例**）：方法候选集穷举 + GET/PUT 排除 + DELETE 的 500 复现 + 未引用 task 的 200 对照 + FK 形状静态断言。 |

---

## 2026-11-22 — AR03-P5 启动：P4 独立审查增量审计纠错

> **里程碑**：AR03-P5 —— Legacy 最终收敛 + Schema 一致性 + 目录治理 + 最终交付。
> **执行方**：AR03-P5 Cursor Agent（单一会话连续执行 P4 收尾 + P5 主体，未拆外部 Worker、未用 Subagent）。
> **口径权威**：`docs/P4_AUDIT_CORRECTIONS_20261122.md`（本次新增的增量审计纠错记录）。
> **P5 交付报告**：`docs/P5_FINAL_DELIVERY_REPORT_20261122.md`（本次完成后写入）。

### P4 独立审查的 4 项表述纠错（**不推翻 P4 成果**）

P4 的 **Engineering Complete** 与 **Test Acceptance** 两项结论 **继续成立**
（CSS 六文件分层、Theme 收敛、门禁 6/6、布局冲突 0、characterize 1701 passed、
P0 契约、Gacha Golden 100250、隔离 E2E 36/36、视觉回归 4/4 —— 全部原样继承）。
本节只纠正 **表述** 与登记 **1 项证据缺口**：

| # | 项 | 错误表述 | **统一口径** |
|---|---|---|---|
| 1 | HTTP 500 | 「`GET /api/tasks/21`」 | **`/api/tasks/21` 出现一次 HTTP 500，请求方法未确定，根因未确认。**<br>不得写成 GET；不得称由 CSS 迁移引入；不得擅自结案为并发竞态 |
| 2 | 视觉回归 | 「整个 Dark Mode **逐像素**不变」 | 「**已覆盖元素和属性范围内的计算样式等价**」——<br>6 页 × 2 主题 × 2 视口 × 同一批 DOM 节点 × 25 个计算样式属性；<br>**A/B 两阶段均关闭动画与过渡**；**未执行实际鼠标 hover 交互验证**。<br>**不是**截图像素差异测试；4/4 通过记录保留 |
| 3 | `@font-face` | 「14 条」 | **11 条**（迁移前 `preMigrationCss` 与当前 `theme.css` 均为 11） |
| 4 | `prefers-contrast` 归属 | 未区分外壳与重映射 | **媒体查询外壳在 `static/css/responsive.css`；`:root` 的 Token 重映射在 `static/css/theme.css`** |

### 与 P2 历史诊断的区分（重要）

`scripts/_probe_task_get_500.py` 是 P2 / Stage 8 针对 **另一次事件** 得出的「并发删除与读取竞态」结论。
该结论 **仅对那一次事件成立**；P3 / P4 各观察到的 1 次 500 **未经证据证明** 与之同源。
因此 **不结案、不宣称已复现或未复现** —— 归属登记为 **已知限制**，见 P5 交付报告。

### 移交给 P5 的唯一实质证据缺口

`prefers-reduced-motion` 此前只有 **静态契约证据**，缺 **真实浏览器交互验证**。
P5 补齐：新增隔离 Playwright 测试，真实启用 `prefers-reduced-motion: reduce`
（`browser.newContext({ reducedMotion: 'reduce' })`），覆盖抽卡 / 跳过 / 拒绝 / 弃牌四条流程。

### 本次（截至 P5 启动）已完成的 P4 收尾

- ✅ 新建 `docs/P4_AUDIT_CORRECTIONS_20261122.md`（逐条对照表，**不篡改历史 Trace**）；
- ✅ 修正 `docs/P4_CSS_THEME_DELIVERY_20261122.md`（500 口径 / 视觉回归口径 / `@font-face` 11 /
  `prefers-contrast` 归属 / §6.4 注释逻辑矛盾 / §8.3 启动链末端入口勘误）；
- ✅ 修正 `docs/P4_HANDOFF_TO_P5.md`（同上 + 「无待修缺陷」→「**无阻塞 P5 的 P4 缺陷**」）；
- ✅ **新增**增量审计纠错小节 `docs/P2_FINAL_CLOSURE_20261121.md` §6.1 与 `docs/deliverables/P2_HANDOFF.md` §6.1；
- ✅ 清理 `static/css/responsive.css` 中与实际实现矛盾的旧注释（**只陈述事实**：
  零 `animationend` 监听器 + 状态推进由 JS 定时器负责；**CSS 行为零变化**）；
- ✅ 复跑 CSS 架构门禁 **PASS**（6 门禁 0 违规）+ 布局冲突扫描 **PASS**（0 冲突）。

---

## 2026-11-22 — AR03-P4 CSS 模块化 + Theme 收敛完成

> **里程碑**：AR03-P4 —— CSS 扁平分层模块化（6 文件）+ Theme / Dark Mode 语义化收敛。
> **执行方**：AR03-P4 Cursor Agent（单一会话串行执行，未拆外部 Worker、未用 Subagent）。
> **交付说明**：`docs/P4_CSS_THEME_DELIVERY_20261122.md`
> **P5 交接**：`docs/P4_HANDOFF_TO_P5.md`

### 架构现状（可继承）

- **样式层已模块化**：`src/index.html` 的 3 段内联 `<style>`（≈820 行）→ `static/css/` 下
  **6 个扁平分层文件**（合计 996 行 / 70 149 字节）：
  `theme`（全局主题 Token 唯一权威）→ `layout`（骨架 + 工具类）→ `components`（通用组件）
  → `features`（业务模块）→ `cards`（卡牌系统）→ `responsive`（媒体查询 + 偏好覆盖）。
  `src/index.html` 内 `<style>` 块数 = **0**；**零构建**（纯 ESM + `<link>`）。
- **Token 所有权分层已锁定**：全局主题 Token 只在 `theme.css`；`--card-*` 只在 `cards.css`；
  `--art-*` 只在 `static/assets/art-overrides.css` 定义（消费方限 `cards.css` / `features.css`）；
  `--card-scale` / `--deck-i` 由 JS/DOM 提供，CSS 不定义。
- **Theme 收敛完成**：19 处 Light Mode 硬编码颜色（白/金低透明度底）→ 9 个语义化交互变量
  （`--hover-veil*` / `--active-veil` / `--accent-veil*` / `--danger-veil`）。
  **Dark 值 = 迁移前原硬编码字面量 → Dark 模式在已覆盖元素和属性范围内计算样式等价**；
  Light 模式可读性定向修复。
  > （**2026-11-22 审计纠错**：本行原文为「Dark 模式逐像素不变」，已更正 —— 视觉回归是
  > **A/B 计算样式对比**，非截图像素差异测试。详见 `docs/P4_AUDIT_CORRECTIONS_20261122.md` §1.2。）
- **卡牌深色设计语言 + M1.5 美术接缝合同未变**（`.task-card` / `.task-card-back` 不走语义变量）。
- **`prefers-reduced-motion` 已修正**：用 `animation-duration: 0.01ms`（而非 `animation: none`）
  **缩短视觉动效**同时**保住 `animationend` 事件派发能力**，并恢复动画态 `pointer-events: auto`。
  > （**2026-11-22 审计纠错**：本行原文为「弃牌 / 跳过 / 拒绝 / 燃烧状态机依赖它」，
  > 与实际实现不符 —— `static/**` 中 **零** `animationend` 监听器，卡牌状态推进由
  > **JS 定时器**（`playCardAnim` 的 `setTimeout`）驱动，与 CSS 动画时长解耦。
  > `0.01ms` 是为**保留派发能力**而选，**不是**因为状态机依赖它。真实浏览器验证由 P5 补齐。）

### 新增机械门禁（P5 必须继承）

| 脚本 | 作用 |
|---|---|
| `node scripts/check_css_architecture.js` | CSS 架构 6 道门禁：token 所有权 / 内联收敛 / 选择器唯一归属 / 加载顺序 / 语义变量双定义 / **源序等价性** |
| `node scripts/check_layout_utility_conflicts.js` | 布局工具类与组件类的**胜者改变**级冲突扫描（当前 0 冲突） |
| `npx playwright test --config tests/e2e/playwright.css-visual.config.js` | **A/B 计算样式对比**：同一页面、同一批 DOM 节点，迁移前 vs 迁移后逐属性比对。Dark 要求**零差异**；Light 只允许白名单内的语义化收敛差异 |

### 验证证据（2026-11-22 实测）

| 项 | 命令 | 结果 |
|---|---|---|
| CSS 架构门禁 | `node scripts/check_css_architecture.js` | **PASS**（6 门禁各 0 违规） |
| 布局冲突扫描 | `node scripts/check_layout_utility_conflicts.js` | **PASS**（0 冲突） |
| 模块边界门禁 | `node scripts/check_module_imports.js` | 退出码 **0** |
| 全量 characterization | `python -m pytest tests/characterize -q` | **1701 passed / 0 failed / 10 skipped / 442 subtests** |
| P0 契约 | `python scripts/verify_p0_cleanup.py` | **ALL ASSERTIONS PASSED**（T1–T6） |
| Gacha Golden | `python scripts/phase2_gacha_golden.py` | **100250 组一致，max_diff = 0.000e+00**，`RESULT: OK` |
| 隔离 E2E | `node scripts/run_e2e_isolated.js` | **36/36 PASS**（退出码 0） |
| CSS 视觉回归 | `npx playwright test --config tests/e2e/playwright.css-visual.config.js` | **4/4 PASS**（6 页 × 2 主题 × 2 视口） |

> **运行提示**：`run_e2e_isolated.js` 用 `process.env.PYTHON` 定位解释器。
> 只有 venv、`python` 不在 PATH 时必须先设 `$env:PYTHON`，
> 否则合成 Factory 以退出码 9009（command not found）提前退出。

### 数据安全

全程 **零触碰** 生产数据：`data/task_publisher.db{,-wal,-shm}`、`src/notes/**`、`config/config.json`
均未被任何测试 / 探针 / E2E 打开。隔离 E2E 由 **runner 侧 fs 守卫**（触碰即抛错）+
**server 侧审计钩子**（3994 条访问记录）+ **合成根自证** 共同证明。

### 流程项与已知问题（如实记录，不追溯修改）

- **历史一次性 `/api/tasks/{id}` 500** —— P4 隔离 E2E：**36/36 通过**；
  **同一份运行内再次观察到一次 HTTP 500**（路径 `/api/tasks/21`，方法未在证据中确定 → 不写方法）。
  与 P3 观察到的路径与频次一致；**根因未确认**；**不声称"未复现"**。
  CSS 迁移不触碰任何后端路由 → **非本里程碑引入**。
  归属：建议 P5 或独立收尾任务定位（需先确认触发条件与请求上下文）。
- **工作区迁移期临时文件待清理** —— `.tmp_block_*.css`、`.tmp_vr*.log`、`.tmp_extract_diffs.js`、
  `tests/e2e/.tmp_debug_sampling.js`、`tests/e2e/.tmp_probe_button.js` 等。
  Cursor 的 destructive-guard **禁止**在会话内删除工作区文件 → 需由 Controller / 用户在 Cursor 外清理。
  均在 git 未跟踪区，**无功能影响**。
- **一次性迁移工具保留** —— `scripts/migrate_css_split.js` / `scripts/rewrite_index_head.js`
  保留供追溯，**非**运行时依赖；是否归档请 P5 明确。
- **OpenClaw 集成** —— 本里程碑**明确排除**，未触及。
- **产品意图合同** —— 本里程碑**未改动**任何任务 / 自由任务 / 抽卡 / 计时 / 策略 / 引导流程。

### 迁移过程中发现并修复的真实缺陷

| # | 缺陷 | 修复 |
|---|---|---|
| 1 | `.modal-actions` 收窄为 `.modal .modal-actions` → **设置页**（不在 `.modal` 内）按钮行丢掉 `display: flex` → Chromium 不再对 flex 子项 blockify → `.btn` 由 `flex` 变 `inline-flex`，同时丢掉右对齐 | 改为 `:where(.modal-actions) { display:flex; … }` + `.modal-actions { margin-top: 20px; }`，保持**全站匹配**，margin 由 `:where()` 归零 + 同类覆盖恒定胜过 `.mt16` |
| 2 | 门禁 ⑥ 基线查表用裸类名，而基线存的是带前导点的选择器 → 永远查不到 → `beforeComponentWins` 恒 false → 假阳性 | 查表补 `.` 前缀；基线新增 `aImportant` / `bImportant`，胜者判定与 CSS 层叠规范一致 |
| 3 | 布局冲突扫描器把"同属性重叠"直接判为冲突 → `.modal-actions mt16` 假阳性 | 改为比较**迁移前胜者 vs 迁移后胜者**；支持 `:where()` 特异度归零。冲突数 1 → **0** |

### 浏览器采样三陷阱（已在 spec 中注释固化，P5 改 spec 时勿丢）

1. **bootstrap 遮蔽** —— `bootstrap-first-card.js` 用
   `html.sal-bootstrap-pending body > *:not(#salBootstrapOverlay){display:none !important}`
   隐藏整个应用；隔离沙箱里永远隐藏 → 采样全是噪声。采样前须解除 + 加可见性断言。
2. **样式重算滞后** —— `getComputedStyle` 返回**上次提交**的样式值；切换 `data-theme` 后
   `:root` 变量立刻变，但继承变量的元素要等下一次渲染更新；强制 layout **无效** → 须等 **double rAF**。
3. **过渡动画插值** —— 控件普遍 `transition: 0.2s`，读到的可能是**中间帧** → 采样前须
   `transition: none !important; animation: none !important`（A / B 两阶段都加，避免引入偏差）。

---

## 2026-11-21 — AR03-P3 前端模块化完成（P3-A … P3-F 六个切片）

> **里程碑**：AR03-P3 —— 前端（`static/`）Feature 模块化。
> **执行方**：AR03-P3 Cursor Agent（单一会话串行执行，未拆外部 Worker、未用 Subagent）。
> **交付说明**：`docs/P3_FRONTEND_MODULARIZATION_DELIVERY_20261121.md`
> **迁移映射**：`docs/P3_FEATURE_MIGRATION_MAP.md`
> **P4 交接**：`docs/P3_HANDOFF_TO_P4.md`

### 架构现状（可继承）

- **唯一装配根**：`static/app.entry.js`（ESM）。静态 import 全部 owner 模块 → 装配阶段 **同步** 创建唯一实例 → 经 `window.__set<X>Owner` 注入 classic 层。
- **生命周期分级**：`APP_SCOPED_MODULES = ['timer', 'gacha']`。应用级模块应用启动即创建、**页面切换永不 unmount**（否则 Dock 停摆 = 功能回归）；其余为页面级 `mount`/`unmount`。
- **单一状态所有权**：任务状态（`allTasks` / `allTags` / `selectedTagFilter`）归 `createTasksOwner` 闭包；计时状态（`session` / `paused` / `pausedElapsedMs` / `tickHandle`）归 `createTimerOwner` 闭包；`window.*` 一律为 **只读实时 getter**（不是副本）。
- **单一节拍**：`tickHandle`（主节拍）驱动 Dock + 任务面板；`inlineTickHandle` 为卡内局部显示，读同一 session。
- **`app.js` 收敛**：3482 → 2935 行（−547）。剩余为纯 facade / DOM 适配器 / 既有全局入口。
- **边界门禁**：`scripts/check_module_imports.js` 现有 9 类规则（循环依赖 / 唯一状态所有权 / `app.js` 全局白名单 / 生命周期分级等）+ `--json` 机读输出。

### ⚠️ 两条 **必须继承** 的不变式（验收期真实暴露的功能回归）

| 不变式 | 违反后果 | 闸门 |
|---|---|---|
| **唯一实例**：每个 owner 全生命周期只允许一个实例（classic 降级路径 vs ESM 装配根是竞态的） | 两个实例 → 旧实例的 interval 每秒用空状态覆盖 DOM → **「状态对但界面不动」**（实测：计时器不走动） | `test_module_lifecycle_contract.py::SingleOwnerInstanceTests`（13 条） |
| **options 取值器判自有属性** | `Object.prototype.valueOf` 本身是函数 → `typeof` 判定误通过 → `Cannot convert undefined or null to object` → 任务列表整体渲染失败 | `test_derived_map_contract.py`（11 条，含 Node 运行期验证） |

> 详见 `docs/P3_HANDOFF_TO_P4.md` §4.4 / §4.5（P4 新增 owner 模块时必须照抄）。

### 验证证据（2026-11-21 实测）

| 项 | 命令 | 结果 |
|---|---|---|
| 模块边界门禁 | `node scripts/check_module_imports.js` | 退出码 **0**（`violations: []`） |
| 全量 characterization | `python -m pytest tests/characterize -q` | **1653 passed / 0 failed / 10 skipped / 442 subtests** |
| P0 契约 | `python scripts/verify_p0_cleanup.py` | **ALL ASSERTIONS PASSED**（T1–T6），退出码 0 |
| 隔离 E2E | `node scripts/run_e2e_isolated.js` | **36/36 PASS** |

### 数据安全

全程 **零触碰** 生产数据：`data/task_publisher.db{,-wal,-shm}`、`src/notes/**`、`config/config.json` 均未被任何测试 / 探针 / E2E 打开。隔离 E2E 由 **runner 侧 fs 守卫** + **server 侧审计钩子** + **合成根自证** 共同证明。

### 流程项（如实记录，不追溯修改）

- **P1 独立验收会签** —— 状态 `READY_FOR_INDEPENDENT_ACCEPTANCE`（外部待会签）。
- **P2 门禁违规** —— P2 未取得 P1 会签即进入 Stage 1–8，既成事实，仅登记。
- **历史一次性 `/api/tasks/{id}` 500** —— P3 最终隔离 E2E：**36/36 测试通过**；**同一份运行内观察到一次 HTTP 500**（路径 `/api/tasks/21`）。**根因未确认**；**不确定是否与历史 500 属于同一问题**。不结案、不重跑。

---

## 2026-11-21 — AR03-P2 后端模块化完成（Stage 0–8 全部交付）

> **里程碑**：AR03-P2 —— 后端按业务域完成 Blueprint / Service / Repository 真实分层。
> **执行方**：AR03-P2 Cursor Agent（单一会话串行执行 Stage 0 → Stage 8，未拆外部 Worker、未用 Subagent）。
> **交付说明**：`docs/P2_BACKEND_MODULARIZATION_DELIVERY_20261121.md`
> **迁移映射**：`docs/P2_FEATURE_MIGRATION_MAP.md`
> **差异台账**：`docs/P2_LEGACY_DIVERGENCE_LEDGER_20261121.md`
> **P3 交接**：`docs/deliverables/P2_HANDOFF.md`

### 架构现状（可继承）

- **三层已真实建立**：14 个真 Blueprint（80 条路由）+ 24 个 Service 模块 + 14 个 Repository 模块；`server/repositories/db.py` 是全仓唯一连接/事务入口（`connect` / `read_connection` / `write_connection` / `transaction` / `resolve_db_path`）。
- **分层约定已由契约测试锁定**：Repository 接收显式 `conn`；Service 不写 SQL；Repository 不读进程级全局。
- **进程级可变全局已消除**：`server/extensions.py` 的 `_DB_PATH` 改为 app 作用域解析（`app.extensions["sal"]["db_path"]` → `app.config["_db_path"]`），双 Factory 实例隔离由 `tests/characterize/test_db_path_isolation.py` 断言。
- **兼容桥已退役**：`server/app/legacy_compat.py` 变为墓碑模块（`EXACT_ROUTES = set()`、`PREFIX_ROUTES = ()`、`RETIRED = True`、挂载 0 路由）；`server/**` 无任何文件 import 它（AST 断言）。物理删除受 `[destructive-guard]` 拦截，属带外 Controller 操作。
- **legacy 已收口**：`server/backend_api.py` 由 3700+ 行单体降为 **290 行薄别名**（零 Flask 路由、零 DDL/DML token）；`python server/backend_api.py` ≡ `python run_app.py` ≡ `create_app()`（url_map 逐条一致）。
- **唯一装配根**：`server/app/app_factory.py::create_app()`；生产启动链（`scripts/启动学习工具.bat` → `start_web_safe.bat` → `launch_server.py`）**零改动**。
- **HTTP 契约未变**：所有路径/方法/状态码/响应结构与响应体保持不变，前端无需为 P2 改动。

### 功能保全（双 oracle）

- **Oracle A** 迁移前 Factory 黄金 HTTP 快照：`tests/fixtures/golden_http_snapshot.json`（51 用例）。
- **Oracle B** Legacy 行为差异台账：40 用例 → **32 一致 / 8 差异**，8 条全部逐条裁决留证（L-01…L-08，见差异台账）。
- legacy **43 条**活跃路由 **全部** 在 Factory 中原生实现，缺失数 = 0；兼容桥转发路由数 = **0**。
- Stage 7 后 legacy 单体不再持有路由，故 legacy 侧改为读取 **一次性冻结** 的审计基准：`tests/fixtures/legacy_route_surface.json`（43 条路由清单）+ `tests/fixtures/legacy_baseline.json`（40 用例的 状态码 + 响应体 + SQLite 表摘要，从 Git HEAD 提取后实测冻结）。

### 验证证据（2026-11-21 实测）

| 项 | 命令 | 结果 |
|---|---|---|
| 模块边界 | `node scripts/check_module_imports.js` | 退出码 **0** |
| Gacha Golden | `python scripts/phase2_gacha_golden.py` | **100250 组一致，max_diff = 0.000e+00** |
| P0 契约 | `python scripts/verify_p0_cleanup.py` | **ALL ASSERTIONS PASSED**（T1–T6） |
| 全量 characterization | `python -m pytest tests/characterize -q` | **1529 passed / 0 failed / 10 skipped / 441 subtests** |
| 隔离 E2E | `node scripts/run_e2e_isolated.js` | **36/36 PASS**；fs 守卫 + `sys.addaudithook` 审计 + 合成根自证三重零触碰证明 |

### 数据安全

全程 **零触碰** 生产数据：`data/task_publisher.db{,-wal,-shm}`、`src/notes/**`、`config/config.json` 均未被任何测试 / 探针 / E2E 打开。隔离 E2E 由 **runner 侧 fs 守卫**（触碰即抛错）+ **server 侧审计钩子**（记录全部 sqlite/文件访问）+ **合成根自证**（不在 `%TEMP%` 合成根内即拒绝启动）共同证明。

### P1 独立验收状态（流程项，如实记录）

- Stage 0 隔离器修复 **已由本会话完成并自审**（`docs/P1_ADDENDUM_20261121.md`）；复验 **全绿**；证据包 **已交付**（`docs/P1_INDEPENDENT_ACCEPTANCE_EVIDENCE_20261121.md`）。
- **独立验收会签（主控 / 副 Controller 在本会话之外签署）尚未记录** → 状态 **`READY_FOR_INDEPENDENT_ACCEPTANCE`**（外部待会签）。按 P2 计划 §4.2 原文要求，本节 **不** 写成「已完成」。该项是流程门禁补签事项，与 P2 代码交付物的技术状态无关。

### 未决项（移交）

`/api/health` 形状统一（P5）｜legacy 换牌历史缺陷的 **数据修复**（需单独评估，P2 不触碰生产数据）｜Gacha 策略系数产品语义（待用户裁决）｜dual-vault 布局契约（历史未决）｜`legacy_compat.py` 物理删除（带外）｜`backend_api.py` 归档（P5）。

---

## 2026-11-18 — Main Controller operating-mode update

- AR03/G15 has switched to MANUAL HANDOFF FALLBACK. The project refactor subcontroller prepares a unique-token prompt; the user manually pastes it into a new Cursor chat and clicks Execute; the user then manually returns the automatically generated Handoff.
- The project refactor subcontroller must not depend on the Loop/plugin binding, automated physical dispatch, Relay wake-up or CIG infrastructure repair to continue G15.
- Current transport directive: `docs/PROJECT_SUBCONTROLLER_MANUAL_HANDOFF_DIRECTIVE_20261118.md`.
- Supplemental user-mediated execution log: `docs/MANUAL_HANDOFF_LOG.md`. This is not a canonical Receipt, Collection, Review or Batch Ledger.
- The Loop/plugin binding is intended to be temporarily assigned by the user to a separate CIG infrastructure subcontroller. CIG may use it for CIG-owned tasks only. If foreign Worker reports arrive there, ownership must be checked by exact TASK_TOKEN and canonical Batch/task records; delivery destination does not transfer ownership.
- CIG milestones and startup contract are stored under `C:\Users\wn\.cursor\controller-loop\governance-control\`. G15 continues independently and must not wait for CIG.
- `LATEST_HANDOFF` remains a last-writer-wins convenience pointer. Any pasted report must be checked against its TASK_TOKEN, Conversation ID, Generation ID and Workspace metadata before it is adopted.

> **2026-11-15 RPG Progression 产品设计与待办状态：** RPG Progression 已完成产品设计冻结，权威规范为 `docs/RPG_PROGRESSION_PRODUCT_SPEC_V1.0.md`，原主控交接为 `docs/deliverables/RPG_PROGRESSION_CONTROLLER_HANDOFF_20261115.md`，集成路线图为 `docs/RPG_PROGRESSION_INTEGRATION_ROADMAP.md`。当前登记为候选专项 MS-RPG-PROGRESSION，状态 PARKED / NOT AUTHORIZED TO START；当前仍优先完成 G15 → AR03 → AR04，之后须由主控比较其他候选方向并取得用户启动确认，才从 RP0 只读审计开始。本轮仅维护文档与交接入口，没有修改源码、SQLite、运行配置或真实数据，也没有实现或验收 RPG 功能。产品规范定义目标行为，不得误读为当前实现事实。

> **2026-10-10 约13:17+08 已完成 P0-A 智能时间匹配：** Factory 默认后端 `server/blueprints/gacha_bp.py` 的普通抽卡、关怀抽卡与换卡已支持可选 `available_time` (1–480 整数分钟)，以分钟自动选择碎片(<15)/番茄(15–44)/深度(45+)并严格禁止抽出预计耗时超过预算的任务；无同档匹配时仅降级至更短任务，非法值400且不计抽卡次数。未带此参数的旧 API 路径保持原行为。修正了 `/gacha/pools/detail` 15/45 边界；`static/app.js` 验证输入、换卡附带预算并同步卡池/当前任务 ID。新增 `tests/characterize/test_gacha_time_budget.py` 4项合成回归，修复前13项失败断言，完成后整套特征测试 **27/27 PASS**，Node语法及diff检查均通过。**没有真实 Factory 浏览器全量 E2E 证据；连抽和统计统一尚未实现。** 代码由授权 Controller 直接编辑，不属于此前安全 Guard 拒写的 Cursor Worker。新产品Batch `LEARNING_TOOL_P0_TIME_MATCH_20261010` OPEN以继续P0-B连抽，先前 `LEARNING_TOOL_P0_CORE_FLOW_20261010` CLOSED、原Factory M0–M5总Batch OPEN。只操作临时合成DB，真实Vault/SQLite/config/Guard均未动。

> **2026-10-10 约13:03+08 最新迭代：** 已在默认 Factory 后端实证并修复“换卡抽回刚拒绝的卡”：只动 `server/blueprints/gacha_bp.py` 及新增 `tests/characterize/test_gacha_replace_no_repeat.py`。原测试2/2 FAIL，修后2/2 PASS；全量 `tests/characterize/test_*.py` **23/23 PASS**。仅使用临时合成SQLite/notes；真实DB、Obsidian vault、配置及安全Guard未变。原 Cursor Worker `LT_P0_GACHA_REPLACE_NO_REPEAT_20261010_D` 因 fail-closed Write 拒绝未交付代码，Review NEEDS_FOLLOWUP、resolution REJECTED_FINAL；此次代码实际由授权 Controller 带外修复。单独产品 Batch `LEARNING_TOOL_P0_CORE_FLOW_20261010` 已关闭，历史总 Factory Batch 仍OPEN。应继续P0实际用户流程和浏览器体验，不必重复 Controller 环境验收。具体状态见 Controller `handoff/CURRENT_STATE.md`。

> **2026-10-10 12:33+08 实际代码与回归增量：** 新任 Controller 复测 M4 合成文件 3/3 PASS（仍未跟踪，来源不明，非旧 Worker ACCEPTED）；Legacy/Factory HTTP 基线9/9 PASS。额外发现合成任务的 nullable `priority`/`success_rate`/`refusal_count` 导致两端 `/api/gacha/draw` HTTP 500；在 `server/services/gacha.py` 加空值默认，并于 `tests/characterize/test_http_characterization.py` 加单项隔离回归，最终 HTTP 10/10、weighted 3/3 PASS。此次未改真实笔记、DB、配置；Factory 全量 E2E/parity 仍未验收，总 Batch OPEN。实时详见 Controller `handoff/CURRENT_STATE.md`。

> **2026-10-10 约12:00+08 增量（本段覆盖下方历史Snapshot，不代表Factory已完全验收）：** 当前启动链仍以 scripts/launch_server.py 的 factory 默认、LEARNING_TOOL_BACKEND=legacy 回退为准；旧下方“Legacy DEFAULT” 2026-10-04 表格是历史。2026-10-10 11:47+08 新出现 tests/characterize/test_m4_agent_prompts_contract.py，Git未跟踪、来源未证（不可归属此前失败的Agent）；在现有项目 .venv/Scripts/python.exe 下通过 synthetic Legacy/Factory 三项 unittest（3/3 PASS，TEST_EXIT=0，约5.066秒），覆盖 config/agents GET、prompts/discard/dependencies GET且合成数据库行不变、Factory save-note拒绝403并不写vault。**仅代表合成测试通过，不代表Controller Review ACCEPTED或原M4所有问题修复，也非生产DB/vault检验。** 总 Batch LEARNING_TOOL_FACTORY_UPGRADE_M0_M5_20261008 仍 OPEN，原M4两项 NEEDS_FOLLOWUP、M1旧Plan NEEDS_FOLLOWUP，M2/M5及Factory完整36/36Parity没有最终验收。详细证据：C:\Users\wn\.cursor\controller-loop\SUCCESSOR_DELTA_20261010.md，交接只读检查及测试并未改用户业务数据。原redline-guard.js和hooks.json未变；无需先制造更多Controller基础设施才能开发。



> **2026-10-08 最新状态补充（原表格是历史 2026-10-04 快照）：scripts/launch_server.py 现默认 backend=factory，并允许 LEARNING_TOOL_BACKEND=legacy 回退；旧文中的 Legacy DEFAULT/Factory verification-only 已过时。M1 隔离测试 ACCEPTED、M3 加权合成回归 ACCEPTED，M4 Agent/Prompts 安全测试目标文件不存在且 NEEDS_FOLLOWUP、M5 若干入口/路由/沙箱检查曾通过但全量 E2E parity 未验证。以 controller-loop 的 SUCCESSOR_DELTA_20261008.md 与 Batch ledger、实际代码核对。切换入口不等于整体工厂等价已验收。**

> **Source of truth entry point.** Short, current, verifiable. If this file
> contradicts an older report in `docs/`, trust this file — then trust the code.
>
> Companion: `docs/ARCHITECTURE.md` (what the system *is* today).
>
> **Docs authority.** This file and `docs/ARCHITECTURE.md` are the two current
> source-of-truth entry points. Other files under `docs/` are historical
> background, work logs, evidence, or deliverables unless one of these two files
> explicitly promotes them. See `docs/README.md` for navigation.
>
> **Baseline dates matter.** Verification results below remain evidence from the
> date recorded with them. This 2026-10-07 documentation update did not rerun the
> suites and must not be read as a fresh test pass.

---

## Snapshot

| Field | Value |
|---|---|
| Date | 2026-10-04 |
| Status | `STABLE BASELINE / MIGRATION IN PROGRESS` |
| Default runtime | `server/backend_api.py` (legacy monolith + hybrid BP) |
| Verification entry | `run_app.py` → `server.app.create_app()` |
| Test suite | `tests/e2e-manual.js` (36 cases, playwright-core) |
| Data | `data/task_publisher.db` + Obsidian vault `src/notes/vault` |

---

## Verified Baseline

Latest trustworthy independent verification. These are **recorded results**, not
re-run by this document's author.

| Suite | Result | Evidence |
|---|---|---|
| Full E2E | **36/36 PASS** | `docs/WORK_LOG.md` §"2026-10-04 Knowledge 5.1 TRUE ROOT CAUSE FIX" §4 |
| P0 verification | **ALL ASSERTIONS PASSED** | `scripts/verify_p0_cleanup.py`, log `tests/verify_p0_todo10.log` |
| Gacha golden | **100250/100250 PASS**, `max_diff = 0.000e+00` | `tests/phase2_gacha_golden_2026-08-16.log` (rerun 2026-10-04 15:05) |
| Knowledge 5.1 | **PASS** | same work-log entry |
| Knowledge 5.2 (hardened) | **PASS** | same work-log entry |

### Notes on how to read these numbers

- **P0 = "ALL ASSERTIONS PASSED", not "24/24".** `scripts/verify_p0_cleanup.py`
  is a 6-stage script (T1–T6) that prints one PASS/FAIL line per assertion and
  ends with `ALL ASSERTIONS PASSED`. Any earlier "22/22" / "24 assertions" figure
  in older reports refers to the same script under different conditions; the
  only durable, script-emitted verdict is the `ALL ASSERTIONS PASSED` line.
- **Gacha golden is algorithm-level, not route-level.** It compares weight
  functions (`W_old` vs `W_new`) over 1000 synthetic tasks × 100 energy values,
  plus 250 branch-coverage comparisons. It does **not** prove
  `/api/gacha/*` route parity — see Known Issues.
- **E2E 36/36 is a legacy-runtime result.** It was produced against
  `server/backend_api.py`. The factory entry (`run_app.py`) is not covered by
  this 36/36.
- Under the default legacy runtime, `/api/knowledge/notes` returns **≈172** notes
  for the current verified dataset. Treat 172 as *the current dataset size*, not
  a hard-coded invariant — the vault changes.

---

## Runtime Entry

### Default chain (the real one)

```text
scripts/启动学习工具.bat
  └─> scripts/start_web_safe.bat        (venv bootstrap, pip install, PID/log, health check)
        └─> scripts/launch_server.py   (subprocess spawn, writes .run/server.pid, .run/server.log)
              └─> server/backend_api.py (Flask app, 42 live @app.route + 5 BP registrations)
```

`launch_server.py` spawns `sys.executable server/backend_api.py` with
`cwd=PROJECT_ROOT`. `start_web_safe.bat` polls `/api/health` up to 15× before
opening the browser, and stops any previous instance via `stop_web_safe.bat`.

### Factory verification entry (separate, not default)

```text
run_app.py
  └─> server.app.create_app()          (Application Factory: CORS + 8 real BPs + ensure_all)
```

`run_app.py` is a **verification / Phase 2 harness**, not the shipped entry.

### Current state, stated precisely

```text
LEGACY / HYBRID DEFAULT
+
FACTORY VERIFICATION ENTRY
```

The factory is **not** the default runtime. Nothing in the default chain
imports `create_app()`.

### How the two entries actually differ

Both are "real", but they are not the same app:

| | `backend_api.py` (default) | `create_app()` (factory) |
|---|---|---|
| Live `@app.route` | 42 | 0 |
| Blueprints registered | 5 — state, schedule, timer, feedback, knowledge | 8 — adds tasks, gacha, tags |
| `_db_path` in `app.config` | **never set** | set |
| `_notes_dir` / `_project_root` | set (Knowledge 5.1 fix) | set |
| Tasks / gacha / tags handlers | legacy inline (in `backend_api.py`) | BP implementations |
| Agent / LLM / prompts / config / discard routes | live | **not registered at all** |

A structural consequence worth knowing: the 5 BPs are registered **inside**
`if __name__ == '__main__':`. Importing `server.backend_api` therefore produces an
app with zero BPs. Only direct execution registers them.

---

## Current Architecture

One line:

> **Legacy monolith + hybrid Blueprint migration + optional factory.**

Details in `docs/ARCHITECTURE.md`. Layer status:

| Layer | Status |
|---|---|
| Blueprint (HTTP) | 8 real BPs, actively registered |
| Service (pure logic) | 4 real (gacha, state, timer, feedback, knowledge) |
| Repository (SQL/FS) | 5 real (state, timer, schedule, feedback, note_index) |
| Schema | 5 modules + `ensure_all` |
| Legacy compat | `backend_api.py`, 3 stub BP modules, several repo passthroughs |

Code size for scale: `server/backend_api.py` ≈ 3395 lines,
`static/app.js` ≈ 2674 lines, `src/index.html` ≈ 953 lines.

---

## Recently Resolved

### Knowledge 5.1 — true root cause (2026-10-04)

`server/blueprints/knowledge_bp.py::_notes_dir()` reads
`app.config['_notes_dir']`. Only `create_app()` injected that key. The legacy
default entry never did, so `_notes_dir == ""`, so `/api/knowledge/notes`
returned `[]`, so the UI rendered an empty knowledge pane and E2E 5.1 failed.

Fix — two lines injected before BP registration in the legacy entry:

```3570:3571:d:\Axelit\.工作\trae\超级自动化学习工具\server\backend_api.py
    app.config['_notes_dir'] = NOTES_DIR
    app.config['_project_root'] = _PROJECT_ROOT
```

Effects measured on the legacy runtime after the fix: categories
`390/346/160/108/281` (was the fallback `0/0/8/0/6`), notes `172` (was `0`),
first note-content HTTP 200.

The E2E 5.2 case was also **hardened** in the same change: it previously wrapped
its body in `if (count > 0) { ... if (notes.count > 0) { ... } }`, so an empty
category list *or* empty note list produced zero assertions and still reported
PASS — which is exactly how the empty-vault bug survived. It now asserts
unconditionally.

---

## Known Issues / Debt

Recorded as observed on 2026-10-04. Nothing here is fixed.

### 1. DUAL VAULT LAYOUT — UNRESOLVED PRODUCT/DATA CONTRACT

Two populated, competing layouts exist under `src/notes/vault`:

| Layout | Consumer | Current count |
|---|---|---|
| `<notes_dir>/<subject>/*.md` | `/api/knowledge/notes` (`knowledge.list_notes`) | **≈172** |
| `<notes_dir>/知识点/<subject>/*.md` | categories / knowledge points (`note_index_repo`, `knowledge.list_points`, `read_point_detail`) | **≈1307** |

Top-level directories observed: `.obsidian`, `知识点`, `已分类`, `未分类`,
`高等数学`, `大学物理`, `电子技术`, `计算机`, `英语四级`, `diagrams`.

Both are live and served by different endpoints. The graph builder's
`_note_category()` special-cases `知识点/`, so category attribution differs by
layout. This is a **product decision, not a bug to be quietly fixed** — no
document declares which layout is canonical, and none should be invented here.

### 2. Factory parity incomplete

The factory does not serve the product today. Concrete divergences, read from
the code:

- **Tasks parity — INCOMPLETE.** `tasks_bp.complete_task` / `skip_task` return a
  hardcoded `"unlocked_tasks": []`; the legacy `_complete_task()` computes the
  real unlocked set. Legacy also applies `_task_blocked_message()` gating
  (schedule / energy / dependency reasons); `tasks_bp` uses a coarser
  `is_unlocked or completed` check. `refuse` increments via `COALESCE`, legacy
  via `record_refusal`.
- **Gacha parity — INCOMPLETE, and not equivalent.** `gacha_bp` deliberately
  bypasses the weighted algorithm (`_draw` is `random.choice` over a filtered
  list; its own docstring says so). Legacy routes honour `energy`, weighted
  rarity, `GachaSessionContext` (replace / cooldown), and return a computed
  `can_replace`. The golden test proves the **weight function** matches — it does
  **not** prove the routes match, and these two implementations are not the same
  algorithm.
- **Gacha replace semantics — DIVERGENT.** Legacy `/api/gacha/replace` writes
  `task_rejection_log` + increments `refusal_count` + inserts a `gacha_records`
  row with `accepted=False`, then **redraws** and returns
  `{'task', 'replaced', 'reason'}`. `gacha_bp.gacha_replace` only clears
  `last_drawn_at` / `draw_count_today` and returns `{'message', 'task_id'}`. No
  rejection is recorded and no redraw occurs.
- **Legacy-only routes — MISSING from factory.** Agent (`/api/agent/*`, 9
  routes), prompts (`/api/prompts/*`, 5), config (`/api/config*`, 2), discard
  (`/api/discard-pile*`, 3), `/api/dependencies`, `/api/export`, and the `/`
  index route. E2E case 6.3 (prompts) and 6.4 (agent panel) exercise these, so
  they cannot simply be dropped.
- **Agent / LLM availability — STUB ONLY.** `server/services/ai.py` is an empty
  placeholder; `server/ai/llm_client.py` is a passthrough to
  `backend_api.call_llm`; `agent_bp` / `prompts_bp` / `config_bp` /
  `discard_bp` are no-`Blueprint` re-export stubs that explicitly warn
  "Do NOT register".
- **`_db_path` fallback — LOW-COVERAGE, no longer NameError-broken.**
  `backend_api.py` never sets `app.config['_db_path']`. In the default runtime
  it does not matter, because `tasks_bp` / `gacha_bp` are not registered there.
  In the factory it is always set, so the fallback is normally dead there.
  `gacha_bp.py` now imports `os`, so its `os.path.join(...)` fallback no
  longer has the former `NameError` defect; the branch remains weakly covered
  because normal entries do not exercise it.
- **`/api/health` — TWO DIFFERENT SHAPES + stale factory phase literal.**
  Legacy returns `{"status": "healthy", "timestamp": ...}`; the factory returns
  `{"status": "ok", "phase": 1}`. `start_web_safe.bat` only checks HTTP 200, so
  startup is unaffected — but any health-shape consumer is not portable, and
  the factory's literal `"phase": 1` no longer describes the migration phase.

Status labels: tasks `INCOMPLETE`, gacha `INCOMPLETE`, legacy-only routes
`MISSING IN FACTORY`, replace semantics `DIVERGENT`, Agent/LLM `STUB ONLY`.
None of these are verified as passing.

### 3. `backend_api.py` monolith

≈3395 lines holding the domain model (7 enums, `Task`), the gacha algorithm,
~42 live routes, AI-agent tooling, and the compatibility surface. The Phase 2
cutover approach is *comment out, don't delete* — the file is the parity oracle
and cannot be removed until the factory is proven equivalent.

### 4. Frontend monolith, no build step

`static/app.js` (≈2674 lines) still owns the UI. Modular scaffolding exists
under `static/core/*` / `static/shared/*`, but `src/index.html` currently loads
only six core scripts (`event-bus`, `api`, `ui`, `theme`, `router`,
`theme-init`) before `app.js`; `core/state.js` and `core/constants.js` exist but
are not script-loaded. `app.entry.js` is a thin `type=module` bootstrap and its
boot report currently sees those two namespaces as missing. `modules/*` do not
take over. **Frontend modularization is not complete.** The modular files are
groundwork, not a migration in progress.

### 5. Historical dirty workspace

`git status --porcelain` at snapshot time:

```text
185 entries total
  22  tracked dirty (modified / deleted)
  17  deletions (all under src/tasks/** — desktop-era code, moved to _archive/)
 163  untracked
```

Tracked dirty: `AGENTS.md`, `scripts/main.py`, `server/backend_api.py`
(≈2310 changed lines — most of it the Phase 2 comment-out), `src/index.html`,
`tests/e2e-manual.js`, plus the `src/tasks/**` deletions.

Untracked content is heterogeneous and includes, by category:

- Historical reports and date-stamped deliverables in `docs/`
- Test/verification logs in `tests/` (multiple dated baseline runs)
- Migration code (all of `server/app`, `server/blueprints`, `server/services`,
  `server/repositories`, `server/schema`, `server/utils`, `server/ai` — the
  Phase 2 tree is untracked, i.e. **not yet committed**)
- One-off debug probes in `tests/` and `scripts/` (`probe_*.js`,
  `debug_*.js`, `diag_*.js`, `_check_*.ps1`, `tmp*.log`)
- Runtime config `config/config.json` and the DB, both gitignored

**WORKSPACE IS HISTORICALLY DIRTY.** Consequence: `git diff` **cannot** be used
to attribute a change to a particular agent round. Attribution requires the
work log or a dedicated verification session, not the diff.

---

## Data Safety

### DO NOT TOUCH WITHOUT EXPLICIT TASK

- `src/notes/**` — the real Obsidian vault. The single hard red line; also
  gitignored (`.gitignore` line 68 `src/notes/*`).
- `data/task_publisher.db` — real user data.
- `data/task_publisher.db-wal` — SQLite write-ahead log.
- `data/task_publisher.db-shm` — SQLite shared-memory index.
- `config/config.json` — ports, vault path, API keys. Gitignored.

### The `.db` family is one atomic unit

SQLite in WAL mode means the **live state is the triple**
`.db` + `.db-wal` + `.db-shm`. Copying, backing up, hashing, or diffing the
`.db` alone yields an incomplete or inconsistent snapshot.

```text
NEVER: copy / hash / diff / restore   data/task_publisher.db
ALWAYS: treat  { .db, .db-wal, .db-shm }  as one state unit
```

Practical rules:

- Never delete or truncate a `-wal` / `-shm` file on their own.
- Never open the DB from a script that then exits without closing cleanly while
  another process holds it.
- The schema is applied at startup (`ensure_all` / `ensure_*_schema` are
  idempotent), but that is not a licence to run structural experiments against
  the live file.
- `data/` also holds a stale backup, `task_publisher.before_chapter_deps_fix.db`
  (2026-06-08). Do not mistake it for the live database.

---

## Next Recommended Sequence — 2026-10-10 actual iteration plan

This section supersedes the old 2026-10-04 sequence (which incorrectly
described Factory as non-default and missing routes). **Practice first**:
use the working Controller → original Cursor GUI CDP → Handoff → Review loop
for real feature work. Do not build extra monitoring infrastructure unless
an observed defect blocks delivery.

**Verified today (2026-10-10 +08):** `scripts/launch_server.py` selects
Factory by default with explicit `LEARNING_TOOL_BACKEND=legacy` fallback;
Factory binds native Blueprints plus temporary legacy adapters.
Synthetic-only `unittest discover -s tests/characterize -p test_*.py`:
**21/21 PASS** (including Agent/Prompts, routes, Tasks/Gacha, launcher,
and recent NULL-weight regression). A real background Cursor Agent wrote
`tests/characterize/test_gacha_nullable_weight_contract.py`, independently
2/2 PASS and Controller Review ACCEPTED; its independent acceptance Batch
`CURSOR_FOCUSFREE_E2E_20261010` is CLOSED. Edge auto-notification delivery
is not yet proven in that run. The 36/36 browser E2E was a **historical Legacy**
baseline, not a fresh Factory/browser result. Do not run the old
`tests/e2e-manual.js` against production state: it mutates tasks/timers.

1. **Iteration 1 — make the daily core loop reliable (P0, start here).**
   In isolated synthetic runs exercise real Factory/Legacy behavior for
   task availability → weighted card draw → replace/rejection record →
   complete or skip/dependency unlock → history/stats/feedback. Inspect
   user-visible mismatches and fix **one reproduced defect at a time**,
   with a single regression. Avoid changing the production DB or vault.
   Exit criterion: the complete happy path and a blocked/failure path
   behave as intended, with both API response and synthetic DB effects checked.
2. **Iteration 2 — verify actual Factory browser workflows (P0).**
   Run representative card, task, timer and feedback flows using a disposable
   browser and synthetic server/data, never the current real DB. Reuse existing
   `tests/e2e-manual.js` expectations instead of building a new automation
   framework. Expand to the previous 36 scenarios when safe. Fix observed
   UI failures, not merely untested speculative issues.
3. **Iteration 3 — improve gacha UX and learning follow-through (P1).**
   After core behavior is stable, refine selection explanations, visible
   card/replacement/empty-pool states, transitions to timer, and feedback
   after execution. Art assets/card animations can follow an explicit visual
   brief; do not make their absence a prerequisite for functional progress.
4. **Iteration 4 — knowledge and Agent usability (P1/P2).**
   Check knowledge browsing and read-only Agent/Prompts journeys. The dual
   Obsidian vault layouts remain an **undecided data contract**; do not merge
   them without the user's product choice. Keep AI note writes blocked unless
   separately authorized.
5. **Iteration 5 — migration debt only where product evidence requires (P2).**
   Replace legacy compatibility adapters piecemeal after parity, and only then
   consider Legacy retirement or large front-end refactoring. No forced rewrite,
   new Controller daemon, or Git cleanup as an entry condition.

For each iteration: Controller assigns one bounded Cursor task → original
Cursor performs normal edits/tests in the existing worktree → Handoff and
independent review establish scope/evidence → user-facing functional outcome
is recorded. If the closed-loop delivery itself breaks in actual use, diagnose
that concrete failure; otherwise continue shipping.

---

## Evidence discipline

These claims are traced to code or to a stored log, not to recollection:

| Claim | Source |
|---|---|
| Default chain | `scripts/启动学习工具.bat`, `start_web_safe.bat`, `launch_server.py` |
| Factory registers 8 BPs | `server/app/app_factory.py:63-69` |
| Legacy registers 5 BPs inside `__main__` | `server/backend_api.py:3526-3573` |
| 42 live legacy routes | `server/backend_api.py` (`^@app.route`) |
| Knowledge 5.1 fix | `server/backend_api.py:3558-3573` |
| Layout counts 172 / 1307 | filesystem count under `src/notes/vault`, 2026-10-04 |
| Gacha golden 100250 | `tests/phase2_gacha_golden_2026-08-16.log` |
| E2E 36/36, Knowledge 5.1/5.2 PASS | `docs/WORK_LOG.md`, 2026-10-04 entry |
| P0 verdict | `tests/verify_p0_todo10.log` → `ALL ASSERTIONS PASSED` |
| Workspace dirt counts | `git status --porcelain`, 2026-10-04 |

Older reports in `docs/` (dated 2026-08) predate the Phase 2 migration and the
2026-10-04 fix. Where they conflict, the table above wins.
