# AR03 彻底重构 · 方向与路线图

> **产出方**：Worker 会话（AR03 彻底重构：定方向 + 建里程碑与 Issue + 修正出错统计）
> **产出日期**：2026-11-30
> **状态**：**方向已定，尚未开工。** 本文件是方向与路线图，不是完成声称。
> **基线 ref**：`origin/main` = `488de8fa20940556f33eb6a260f64894f6c1b95e`（行数与路由数一律以此为准；工作区对照另注）
> **本轮性质**：**零实现代码改动**。产出 = 本文件 + GitHub Milestone/Issue 台账 + 三份文档修正。
> **最高工程思想（D2）**：「高内聚低耦合、可维护可扩展」十二字。全文每条技术建议都注明它服务于哪几条。

---

## 0. 事实基线

### 0.0 行数口径声明（全文统一）

任何行数数字若未标注口径即视为无效。本文件使用三种口径：

| 口径代号 | 定义 | 取证方法 |
|---|---|---|
| **总行** | 文件物理行数（含空行、含注释行） | `git cat-file blob <ref>:<path>` → `len(text.split("\n"))` |
| **非空行** | 去空白后长度 > 0 的行 | 同上，`sum(1 for l in lines if l.strip())` |
| **非空非注释行** | 非空且不以 `//`（Python 为 `#`）开头 | 同上，`sum(1 for l in lines if l.strip() and not l.strip().startswith(cmt))` |

> ⚠️ **禁止**使用 PowerShell 的 `(Get-Content | Measure-Object -Line).Count` —— 它会丢空行。
> 对 `1e5b80a` 的 `static/app.js` 它报 **3482**，真实**总行**是 **3801**。
> 本文件的全部数字由 `git cat-file blob` + Python 行解析产出，脚本见 §9.3。

### 0.1 仓库与 Git 现场（本轮实测）

| 事实 | 值 | 证据 |
|---|---|---|
| 仓库路径 | `D:\Axelit\.工作\trae\超级自动化学习工具` | — |
| 远端 | `Katemtia-Axelit/super-automation-learning-tool` | `git remote -v` |
| `origin/main` | `488de8fa20940556f33eb6a260f64894f6c1b95e` | `git rev-parse origin/main` |
| 主工作区分支 | `fix/ar03-fe-p0-frontend-boot`（**本轮未切换**） | `git rev-parse --abbrev-ref HEAD` |
| 主工作区 HEAD | `565aed5` | `git log --oneline -1` |
| 主工作区未跟踪 | `?? docs/PLAN_AR03_DEEP_REFACTOR_STRATEGY_20261129.md`（上一轮 Plan 侦察成果，**本轮未删、未 commit**） | `git status --porcelain` |
| 审计报告所在分支 | `docs/ar03-giant-file-audit-20261129` @ `b15a418`（PR #103 OPEN） | `git branch -a` |
| 在飞修复分支 | `fix/ar03-fe-p0-frontend-boot` @ `565aed5`（PR #102 OPEN） | `git branch -a` |
| 台账分支 | `docs/audit-issues-ledger-20261129`（PR #101 OPEN） | `git branch -a` |
| 本轮建立的隔离 worktree | `D:\tmp\wt-ar03-strategy`（本文件）/ `D:\tmp\wt-ar03-audit-doc`（审计报告修正） | `git worktree list` |
| 既有 worktree | `D:/tmp/ar03-gap-issues/wt-main`（`main` @ `5efc0f3`） | `git worktree list` |
| GitHub 认证 | `gh auth status` → 已登录 `Katemtia-Axelit`，scopes 含 `repo` | 本轮实测 |
| 既有 Milestone | `#1` 产品里程碑 M01–M05 + RPG 专项（open）/ `#2` 工程里程碑 AR01–AR05（open） | `gh api .../milestones` |
| 既有 OPEN Issue | `#58`–`#72`、`#76`、`#94`–`#100` | `gh issue list --state all` |

> ⚠️ **基线分叉登记**：`origin/main`（`488de8fa`）与工作区分支 `fix/ar03-fe-p0-frontend-boot`（`565aed5`）相差 **4 个 commit**，其中 **`2d4dc94` 同时改动了 `static/app.js` 与 `server/backend_api.py`**。
> 本文件的**行数/路由数/装配链**结论一律以 `origin/main` 为准（便于与既有审计报告对账）；**运行期事实**（哪些代码在 `2d4dc94` 已被修掉）另注，两者在 §0.12 逐条分列。

### 0.2 巨型文件现状（本轮实测，三口径）

| 文件 | ref | 总行 | 非空行 | 非空非注释行 | 证据 |
|---|---|---|---|---|---|
| `static/app.js` | `origin/main` `488de8fa` | **3838** | 3512 | **2924** | `git cat-file blob` + 行解析 |
| `static/app.js` | 工作区 `565aed5`（= `2d4dc94` 后） | 3659 | 3357 | 2746 | 同上 |
| `server/backend_api.py` | `origin/main` `488de8fa` | **2586** | 2310 | **2169** | 同上 |
| `server/backend_api.py` | 工作区 `565aed5` | 2609 | 2333 | 2178 | 同上 |

### 0.3 `app.js` 关键结构指标（`origin/main`）

| 事实 | 值 | 证据 |
|---|---|---|
| 顶层函数声明数 | **174** | 逐行正则 `^(async )?function NAME` |
| 顶层可执行语句数（花括号深度 0） | **287** | 括号深度扫描 |
| 其中位于 L942 之后（首屏崩溃点之后） | **204** | 同上 |
| 顶层 `document.getElementById(X).` 直接解引用 | **31** 处 | 深度 0 扫描 |
| 全文 `getElementById` 去重 id 数 | **62**（54 个存在于 `index.html`，**8 个不存在**） | id 集合差 |
| 31 处顶层解引用中 **id 不存在**的 | **1**（L942 `gachaMultiBtn`） | 同上 |
| 对 owner 的**动态** `import()` | **9** 处 | 逐行正则 `import('/static/modules/...')` |
| `app.entry.js` 的**静态** `import` | **2** 个（`tasks/editor.js`、`tasks/lifecycle.js`） | `app.entry.js` L27–L28 |
| `src/index.html` 的 `<script>` 总数 | **20**（19 classic + 1 ESM） | 逐行正则 |
| `src/index.html` 的 inline handler 属性数 | **24**（click 20 / input 2 / change 1 / keydown 1） | 属性正则 |
| inline handler 调用的**业务函数名** | **20**（另含 `clearTimeout`/`setTimeout` 两个浏览器内建） | 属性值内调用标识符提取 |

**`app.js` 动态 import 的 9 处逐条**（`origin/main`）：

| # | 行 | 目标 | 说明 |
|---|---|---|---|
| 1 | L619 | `modules/timer/index.js` | 计时 owner 懒加载 |
| 2 | L2811 | `modules/gacha/presentation.js` | 弃牌堆统计 |
| 3 | L2819 | `modules/gacha/presentation.js` | 弃牌堆视觉 |
| 4 | L3182 | `modules/schedule/index.js` | 日程 owner |
| 5 | L3246 | `modules/knowledge/index.js` | 知识库 owner |
| 6 | L3341 | `modules/config/index.js` | 配置 owner |
| 7 | L3390 | `modules/agent-readonly/index.js` | agent 只读 owner |
| 8 | L3478 | `modules/prompts/index.js` | 提示词 owner |
| 9 | L3592 | `modules/state-assessment/index.js` | 状态评估 owner |

> ⇒ **owner 装配链的真实形态**：11 个 owner 目录中，只有 **2 个**（`tasks/editor`、`tasks/lifecycle`）被**静态 import**（同步可用）；**7 个**靠 `app.js` 内的**动态 import** 挂载（异步）；**2 个**（`gacha/index.js`、`free-card/index.js`）**完全没有任何运行时接入方**。

### 0.4 owner 模块现状（`static/modules/`，11 目录 / 16 文件）

| owner 文件 | `origin/main` 总行 | 运行时接入方（实测） | 判定 |
|---|---|---|---|
| `tasks/editor.js` | 387 | `app.entry.js` L27 **静态 import** | 已装配 · 唯一实现 |
| `tasks/lifecycle.js` | 731 | `app.entry.js` L28 **静态 import** | 已装配 · 唯一实现 |
| `tasks/index.js` | 360 | **无** | 未接线（内含完整实现） |
| `tasks/presentation.js` | 143 | 仅被 `tasks/index.js` 静态 import | 随 `tasks/index.js` 一同未接线 |
| `gacha/index.js` | 793 | **无** | 未接线（内含完整实现，但 ESM 链接期失败，见 §0.5） |
| `gacha/presentation.js` | 43 | `app.js` L2811/L2819 **动态 import** | 被动装配 |
| `free-card/index.js` | 961 | **无** | 未接线（内含完整实现） |
| `sleep/index.js` | 167 | **无**（`origin/main` 上 `app.entry.js` 未 import） | 未接线（工作区 `2d4dc94` 已接线） |
| `timer/index.js` | 380 | `app.js` L619 **动态 import** | 被动装配（仅管会话） |
| `timer/presentation.js` | 169 | `app.js`（动态）+ `timer/index.js`（静态） | 被动装配 |
| `schedule/index.js` | 243 | `app.js` L3182 动态 | 被动装配（真 facade） |
| `knowledge/index.js` | 234 | `app.js` L3246 动态 | 被动装配（真 facade） |
| `config/index.js` | 123 | `app.js` L3341 动态 | 被动装配（真 facade） |
| `prompts/index.js` | 372 | `app.js` L3478 动态 | 被动装配（真 facade） |
| `agent-readonly/index.js` | 374 | `app.js` L3390 动态 | 被动装配（真 facade） |
| `state-assessment/index.js` | 220 | `app.js` L3592 动态 | 被动装配（真 facade） |

> **口径澄清（主控 §2.3 要求的逐文件核实）**：「4 个 owner 全仓外部引用 = 0」指的是这 4 个目录的 **`index.js`** 无人 import；同目录的 `presentation.js` 另有引用方（`gacha/presentation.js` ← `app.js` L2811/L2819；`timer/presentation.js` ← `app.js` + `timer/index.js`）。本表逐文件给出结论，不停留在目录粒度。

**4 个零接入 owner 的三问回答（决定 D3「唯一实现」的工作量）**：

| owner | 内部有没有完整实现？ | 答案 | 缺口 |
|---|---|---|---|
| `gacha/index.js` | **有** | 已实现但没接线 | `origin/main` 上 ESM **链接期失败**：`import { renderMultiResults, playCardFlyAnimation } from './presentation.js'`，而 `presentation.js` 只导出 `refreshGachaStats` / `updateDiscardPileVisual` ⇒ 静态链接 `SyntaxError` |
| `free-card/index.js` | **有** | 已实现但没接线 | 7 个同名函数在 `app.js` L1344–L2027 另有一份完整实现 |
| `tasks/index.js` | **有** | 已实现但没接线 | `allTasks`/`allTags`/`selectedTagFilter` 在 `app.js` L2839–L3088 另有一份可写数组副本 |
| `sleep/index.js` | **有** | 已实现但没接线 | `app.js` L3554–L3573 调用的 `loadSleepInfo`/`loadWeeklyEnergyTable`/`saveSleep` 在 `app.js` 内**无任何声明** ⇒ 悬空引用 |

⇒ **工作量是「接线 + 迁出 + 删 classic 侧」，不是「从零实现」。**

### 0.5 `static/core/**` 与 `static/shared/**` 现状

- `static/core/` = **14 个文件**（`api` / `constants` / `event-bus` / `registry` / `router` / `state` / `theme-init` / `theme` / `ui` / `ui/{modal,sandbox,theme,toast,xss}`）—— **全部**被 `src/index.html` 加载（19 个 classic script 中占 13 个）。
- `static/shared/` = **3 个文件**（`formatters` / `timer` / `xss`）—— 全部被加载。
- **「已加载但零使用」**（第二类双轨，实测）：

| 符号 | 全仓命中 | 说明 |
|---|---|---|
| `registry.register` | **0 个文件** | `core/registry.js` 从未被调用 |
| `__kernelBootReport` | **0 个文件** | P1 §2.1 承诺的断言式启动自检不存在 |
| `APP_SCOPED_MODULES` | **0 个文件** | 仅在 `static/modules/tasks/index.js` L313 的**注释**里被提及 |
| `MODULE_CONTRACTS` | **1 个文件**，且只是注释 | 同上；**实际声明不存在** |
| `createDerivedMap` | 定义在 `core/state.js` L154，**业务侧 0 调用** | P3-D 承诺「首次真实启用」未兑现 |

> ⇒ 历史记录「10 个 core 文件从未被加载」**不成立**（实测 14 个全部加载）；真正的问题是**已加载却零使用**。

### 0.6 git 历史：P1–P5 未触及巨型文件（E1，本轮复现）

`git show --numstat --format='' <sha> -- static/app.js server/backend_api.py`：

| commit | 主题 | `static/app.js` | `server/backend_api.py` |
|---|---|---|---|
| `562f314` | P1 架构权威层 | **空** | **空** |
| `594f0e4` | P2 服务与仓储分层 | **空** | **空** |
| `92c92fa` | P3 前端 Feature 模块化 | **空** | **空** |
| `8305c6e` | P4 CSS 分层 | **空** | **空** |
| `05e29db` | P5 收敛交付 | **空** | **空** |
| `1e5b80a` | 建立 AR03 accepted frontend baseline | **+2340 / −1429（净 +911）** | — |
| `2d4dc94` | FE-P0 首屏崩溃修复 | **+86 / −265（净 −179）** | +30 / −7 |
| `dfaff5a` | 初始化项目仓库 | +640 / −810 | +6 / −50 |

⇒ **P1–P5 期间 `app.js` 净 +0 行**（3801 → 3801）；此后 +37（到 3838）。

### 0.7 `app.js` 行数轨迹（三口径，本轮实测）

| commit | 日期 | 主题 | 总行 | 非空行 | 非空非注释行 |
|---|---|---|---|---|---|
| `179deeb` | 2026-06-05 | 完整视觉升级 | **2685** | 2500 | 2475 |
| `2b29386` | 2026-08-04 | 归档清理 | 2711 | — | — |
| `1e5b80a` | 2026-11-12 | AR03 accepted frontend baseline | **3801** | 3482 | 2934 |
| `92c92fa` | 2026-11-27 | P3 前端模块化 | 3801 | 3482 | 2934 |
| `05e29db` | 2026-11-27 | P5 收敛交付 | 3801 | 3482 | 2934 |
| `488de8fa` | 2026-11-29 | 审计基线 | **3838** | 3512 | 2924 |
| `2d4dc94` | 2026-11-29 | FE-P0 首屏崩溃修复 | 3659 | 3357 | 2746 |

**这组数字同时否定了两条指控**（详见 §9 文档修正记录）：

1. **P3 报告的「3482 → 2935（−547）」数字真实存在**，只是口径不同：`92c92fa` 的**总行 3801** → **非空行 3482** → **非空非注释行 2934**（≈ 报告所称 2935）。548/547 之差是 `//` 注释行数，**不是被删的代码行数**。
2. **P5 报告的「2685」真实存在**：`179deeb`（**2026-06-05**）的**总行数**。P5 交付当天的文件是 **3801 总行**。⇒ P5 的「2711 → 2685」是一次**跨 4 个月**的回溯比对。

### 0.8 后端事实（`origin/main:server/backend_api.py`）

| 事实 | 值 | 证据 |
|---|---|---|
| `@app.route` 装饰器数 | **50** | 逐行正则 |
| `.execute(` 调用数 | **76**（其中 `cursor.execute` **37**，其余 39 为 `cur.execute` / `conn.execute`） | 逐行正则 |
| DDL（`CREATE TABLE`/`CREATE INDEX`/`ALTER TABLE`） | **0** | 逐行正则 |
| schema/DML **转发壳**数 | **10**：`ensure_indexes`(L388) / `ensure_task_dependency_schema`(L693) / `ensure_schedule_schema`(L702) / `_ensure_table_columns`(L711) / `ensure_timer_schema`(L721) / `ensure_task_feedback_events_schema`(L738) / `insert_task_feedback_event`(L747) / `ensure_assessment_schema`(L761) / `ensure_daily_state_schema`(L770) / `migrate_legacy_schedule_tables`(L779) | 逐行正则 |
| 顶层 `class` 数 | **9**（5 枚举 + `Task` + `GachaPool`/`GachaSessionContext`/`DrawResult`） | 逐行正则 |
| 已注册 Blueprint | **14**：`agent` / `agent_policy` / `config` / `discard` / `feedback` / `gacha` / `index` / `knowledge` / `prompts` / `schedule` / `state` / `tags` / `tasks` / `timer` | `server/app/app_factory.py` 的 `register_blueprint(` 调用 |
| `server/blueprints/` 文件数 | **16**（15 个 `*_bp.py` + `_common.py`；含 `__init__.py` 时 17 个条目） | 目录枚举 |
| 未注册的 Blueprint | **1**：`free_task_bp.py`（工厂函数形态，docstring 明文「不得自动接线」⇒ **刻意隔离**，不是缺口） | `app_factory.py` 无 `free_task` 引用 |
| `server/schema/__init__.py` | 已导出 `REQUIRED_TABLES`(L50) / `REQUIRED_TABLES_ORDERED`(L76) / `ensure_all`(L98) | 逐行定位 |
| `server/app/legacy_compat.py` | **退役墓碑**：`RETIRED = True`、`EXACT_ROUTES = set()`、`PREFIX_ROUTES = ()`、`register_legacy_compat()` 返回 0 | 文件全文 |
| `server/domain/models.py` | **343 总行**，真领域模型（纯 dataclass，不依赖 Flask/DB/IO） | 文件头 docstring + 计数 |

> **对主控 §2.8 的口径修正**：Issue `#59` 的「`app_factory` 只注册 8/15 个 Blueprint」**口径已过时** —— 实测 **14** 个已注册。实际未注册的只有 1 个，且是**刻意的安全隔离形态**。⇒ **链接既有 Issue #59，不新建重复条目**。

### 0.9 后端分层边界（实测）

| 检查项 | 结果 | 证据 |
|---|---|---|
| `server/repositories/**` 反向 import `server.services` | **0 处**（仅 docstring 文本提及） | 全量 grep |
| `server/services/**` 直接 `sqlite3.connect` | **3 个文件**：`free_task_events.py`(L280)、`free_task_session_ownership.py`（**依赖注入的连接**，L198/L206 强制要求注入，不提供默认连接）、`free_task_adapter_ab_opus.py`（**明确声明绝不** `sqlite3.connect`） | 逐行定位 |
| `server/blueprints/**` 直接 import `server/repositories` | **3 个文件**：`knowledge_bp.py` / `schedule_bp.py` / `state_bp.py`（轻度越层：blueprint 越过 service） | 全量 grep |
| `server/services/` 文件数 | 24 | 目录枚举 |
| `server/repositories/` 文件数 | 13 | 目录枚举 |
| `server/schema/` 文件数 | 6 | 目录枚举 |

### 0.10 门禁体系（`origin/main`）

`ci/gate-baseline.json` 共 **7 个门禁**：

| 门禁 id | 基线 exitCode | 基线失败集合 | 拦什么 |
|---|---|---|---|
| `module-imports` | 0 | 空 | `scripts/check_module_imports.js` 的 9 条规则 |
| `css-architecture` | **1** | **3 条** | `src/index.html` 内联 `<style>`、CSS `<link>` 层序、主题同步机制 |
| `layout-utility-conflicts` | 0 | 空 | 布局工具类冲突 |
| `schema-consistency` | 0 | 空 | `scripts/check_schema_consistency.py` |
| `p0-cleanup` | 0 | 空 | `scripts/verify_p0_cleanup.py` |
| `gacha-golden` | 0 | 空 | 抽卡权重黄金快照 |
| `pytest-collection` | **2** | **1 条**：`collection-error tests/characterize/test_free_task_factory_optin.py` | pytest 收集阶段 |

**关键事实**：

1. **7 个门禁无一涉及文件体量。** 「`app.js` 可能无声长胖」在 P3 交付报告中被宣称已设防（`docs/P3_FRONTEND_MODULARIZATION_DELIVERY_20261121.md` §4「因此 `app.js` **不可能无声地长胖**」）—— **该宣称不成立**。实证：`1e5b80a` 一次性向 `app.js` **+911 行**，全程门禁 exit 0。
2. `scripts/check_module_imports.js`（**692 总行**）的 9 条规则：① Feature 契约 ② 跨模块不越界 import ③ core/shared 不反向依赖 modules ④ helper 唯一权威 ⑤ 循环依赖 ⑥ 模块不写全局状态 ⑦ app.js 可写全局 ⑧ app-scoped / 页面级生命周期分级。
3. **规则⑦/⑧ 的结构盲区**：规则⑦的「未登记可写全局」检测只看 `window.X =` 形态（`check_module_imports.js` L514 正则）；顶层 `function X()` 声明**完全不在检测视野**（L530–L536 的注释自述：「只用于『白名单条目是否还存在』的判断；**不**参与上面的未登记检测」）。⇒ `app.js` 的 **174 个顶层函数声明**可以无限增长而不被拦。
4. **白名单已腐化**：`APP_JS_GLOBAL_WHITELIST`（L458–L492）共 8 条。其中 `showReplaceReason` / `readAllowRepeatReplaced` / `doReplace` 三条登记理由为「classic 层既有全局名（换卡理由弹窗入口）」，而其 DOM 由 `showReplaceReason()` **运行时 `createElement` 生成**（§1.1 第 20 段）⇒ **登记理由与事实脱节**。
5. `scripts/ci/gate_ratchet.js` 的棘轮机制：基线存 `ci/gate-baseline.json`（每门禁记 `exitCode` + `failures` 签名数组）；**失败集合只能收缩**（新增签名即红）；CI workflow 的 `gates` job 跑它。
6. **CI 不跑行为测试体**：`pytest tests/characterize` 只 `--collect-only`；`scripts/verify_frontend_boot.js` **不在 `origin/main` 上**（见 §0.12 冲突登记 #6）。

### 0.11 行为测试现状

| 事实 | 值 | 证据 |
|---|---|---|
| `tests/characterize/` 文件数 | **84**（其中 `.py` **82**） | 目录枚举 |
| `tests/e2e/` 文件数 | 19 | 目录枚举 |
| **本轮是否重跑全量** | **否** | 上一轮 Plan 会话已采一次并冻结：461 failed / 1458 passed / 12 skipped / **24 errors** / 248 subtests passed，261.31 s。**依「不反复全量跑套件」纪律，本轮不重跑**，沿用冻结基线 |
| 24 个 error 归属 | 全部集中于 `tests/characterize/test_timer_single_source_contract.py::TimerBehaviorTests` ⇒ 该文件整体处于 **ERROR 态**（非断言失败）。**根因未查清 ⇒ 登记为 §7 UNKNOWN** | 上一轮实测输出 |
| 前端首屏冒烟脚本 | `scripts/verify_frontend_boot.js` **在 `origin/main` 上不存在**；仅存在于 `fix/ar03-fe-p0-frontend-boot`（由 `2d4dc94` 引入） | `git ls-tree` + `git log --diff-filter=A` |
| CI 是否跑该脚本 | **否**（`origin/main` 的 CI workflow 无引用） | `.github/workflows/ci.yml` 全文 |

> ⇒ **结论（U-9 的答案）**：**当前不存在足以保护「删除 `app.js` 代码」的行为基线。**
> ① 首屏冒烟脚本不在 `origin/main`、不在 CI；② `pytest tests/characterize` 全量有 461 failed / 24 errors，且 CI 只做 `--collect-only`；③ 抽卡/换卡/自由卡等关键域**缺少逐行为的红→绿保护**。
> ⇒ **任何删代码的批次之前，必须先补行为特征测试基线**（§4 批次 FE-0）。

### 0.12 与主控 §2 基线的差异登记（逐条，不静默改写）

| # | 主控 §2 说法 | 本轮实测 | 处置 |
|---|---|---|---|
| 1 | `app.js` @ `origin/main` = 3838 / 3512 / 2924 | **完全一致** | 无冲突 |
| 2 | `backend_api.py` @ `origin/main` = 2586 / 2310 / 2169 | **完全一致** | 无冲突 |
| 3 | 50 条 `@app.route`、76 处 `.execute`、37 处 `cursor.execute` | **完全一致** | 无冲突 |
| 4 | 19 个 classic script | **完全一致**（`src/index.html` 共 20 个 `<script>`） | 无冲突 |
| 5 | `app_factory` 注册 14 个 Blueprint | **完全一致** | 无冲突 |
| 6 | 「`scripts/verify_frontend_boot.js` 存在」 | ⚠️ **仅存在于 `fix/ar03-fe-p0-frontend-boot`，`origin/main` 上不存在** | 记为 **UNKNOWN-B1**（§7） |
| 7 | `static/core/` 14 个文件全部被加载 | **一致**；但「已加载零使用」的孤儿是 `registry.js`/`router.js`/`state.js`/`constants.js`/`event-bus.js` | §0.5 已分列 |
| 8 | 「4 个 owner 全仓外部引用 = 0」 | 目录粒度成立，但需逐文件分列（`gacha/presentation.js`、`timer/presentation.js`、`tasks/presentation.js` 另有引用方） | §0.4 逐文件表 |
| 9 | Issue `#58`「schema 未导出 `REQUIRED_TABLES`」 | **已导出**（L50/L76/L98）⇒ 口径已过时 | **链接既有 Issue，不新建** |
| 10 | Issue `#59`「只注册 8/15」 | **实测 14 个已注册** ⇒ 口径已过时 | **链接既有 Issue，不新建** |
| 11 | `free-card/index.js` = 960 总行 / 776 非空非注释 | 实测 **961 总行**（含尾换行差异 1 行）；非空非注释口径一致为 776 | 记 1 行差异，取实测值 |
| 12 | `docs/_local/` 36 个文件 | **36**（工作区文件系统 walk） | 一致 |
| 13 | `_archive/` 2505 个文件 | **2505**（工作区 walk）；git 跟踪 273 | 口径不同（工作区含未跟踪），两者都记 |
| 14 | `sleep/index.js` = 166 行 | 实测 **167 总行**（含尾换行差异 1 行） | 记 1 行差异 |
| 15 | 上一轮 Plan 称 `server/repositories/**` 有 6 个文件 import `server.services`（反向依赖） | ⚠️ **仅 docstring 文本提及，无真实 import** ⇒ **上一轮该项结论过强**，本轮订正为「0 处真实反向依赖」 | §0.9 已订正 |

### 0.13 红线实地盘点（§4 批次不得触碰清单的来源）

| 类别 | 实测位置与数量 | 状态 |
|---|---|---|
| `data/**` 整树 | 11 个文件（含 `task_publisher.db` / `.db-wal` / `.db-shm` / `task_publisher.before_chapter_deps_fix.db` / `backup/*.db` ×4） | **禁止触碰** |
| `config/config.json` | 存在 | **禁止触碰** |
| `src/notes/**` | **2208** 个文件（含 `vault.zip`） | **禁止触碰** |
| 任意 `*.db` / `*.db-wal` / `*.db-shm` | `_archive/03_数据库备份/*.db`、`data/backup/*.db`、`.run/baseline_verification_backup/task_publisher.db` 等 | **禁止触碰** |
| 任意 `*.zip` | `src/notes/vault.zip`、`_archive/09_审计报告/AI_TEAM.zip`、`prototypes/art-p0/.../P0_LAYERING_V19_G1_INTERNAL_WORK_20261014.zip`、`.python/python311.zip` | **禁止触碰** |
| `docs/_local/**` | **36** 个文件 | **禁止触碰** |
| `_archive/**` | **2505** 个文件（14 子目录），含 `src_tasks_legacy` 旧源码副本 | **历史副本区，不参与重构范围，也不删除** |
| `.run/**` | 存在（含 `baseline_verification_backup/task_publisher.db`） | **禁止触碰** |
| `src/tasks/**` | 存在 | **禁止触碰** |
| git 跟踪态红线文件 | `git ls-files` 按 CI `PROTECTED_RE` 过滤 ⇒ **0 命中** | 合规 |

> ⚠️ **红线是「内容类别」不是文件名**（`AGENTS.md` LT_DATA_REDLINES_V3）。后续 Worker 合同必须按**类别**表述抄写，不能只列具体路径。

---

## 1. 现状问题清单（按影响排序）

### 1.0 问题总表

| 排名 | # | 问题 | 规模 | 证据 | 影响（扣 D2） |
|---|---|---|---|---|---|
| 1 | **P-1** | **`app.js` 与 `backend_api.py` 从未被真正瘦身**：P1–P5 五个里程碑 commit 对二者 numstat 全空 | `app.js` 3838 总行 / `backend_api.py` 2586 总行 | §0.6 | 模块化只在文件系统上多了一层目录；**高内聚**不成立 |
| 2 | **P-2** | **无任何体量门禁**：7 个门禁无一涉及体积；顶层 `function` 声明（174 个）不在门禁视野 | `1e5b80a` 净 +911 行全程 exit 0 | §0.10 | 「无声长胖」可重演；**可维护**无保障 |
| 3 | **P-3** | **2 个 owner 完全无接入方、2 个仅静态 import、7 个靠动态 import** | `gacha`(793) + `free-card`(961) + `tasks/index`(360) + `sleep`(167) = **2281 总行** owner 代码运行时不可达 | §0.4 | owner 与 `app.js` **双轨**；**低耦合**不成立 |
| 4 | **P-4** | **装配根缺权威声明**：`app.entry.js` 无 `MODULE_CONTRACTS` / `APP_SCOPED_MODULES` | 2 个声明缺失 | §0.5 | 「模块化完成」无客观判据；**可扩展**无契约 |
| 5 | **P-5** | **`app.js` 承载 9 个业务域**：抽卡 / 自由卡 / 任务 / 计时 / 知识库 / 日程 / 配置 / 提示词 / 状态评估 + agent 只读 = **10 个域** | 10 域 / 3838 行 | §1.1 | **低耦合**彻底不达标 |
| 6 | **P-6** | **31 处顶层 `document.getElementById(X).` 直接解引用**；其中 L942 的 id 不存在 ⇒ 其后 204 条顶层语句中止 | 1 处即致命 | §0.3 | 首屏崩溃的直接成因；**可维护**风险 |
| 7 | **P-7** | **`backend_api.py` 仍持 50 条路由 + 76 处 `.execute(` + 10 个转发壳 + 9 个模型类** | ≈1500 行 | §0.8 | 后端同样「只增不删」 |
| 8 | **P-8** | **CI 不跑行为测试体**；首屏冒烟脚本不在 `origin/main`、不在 CI | 461 failed / 24 errors 的冻结基线无人拦 | §0.11 | 删代码必然回归且不可察；**可维护** |
| 9 | **P-9** | **白名单与文档失真**：白名单 3 条理由已被证伪；`docs/CURRENT_PROJECT_STATE.md` L456 仍写 `app.js` = 3482 行（未标口径） | 3 条白名单 + 2 处文档 | §0.10 / §9 | 门禁登记与事实脱节 |

### 1.1 前端 `app.js` 分区解剖表（`origin/main`，3838 总行）

> **覆盖性校验**：共 **37 段**，首尾相接求和 = 3838 = 文件总行，**无空洞、无重叠**（校验脚本见 §9.3）。
> **分类**（本文件自建判据，**不采用**审计报告的 A/B/C，因其 B 类含 D-1/D-5 毒判据）：
> **L** = 活代码（运行时可达且承担业务）｜**R** = 可达但与 owner 重复（双轨）｜**U** = 存在但因崩溃点之后而不可达（**不是死代码**）｜**X** = 真死代码｜**F** = 纯装配/胶水

| # | 区间 | 行数 | 类 | 职责（依据 `// ====` 分段横幅） | 与 owner 的重叠 / 归属 owner | 证据 |
|---|---|---|---|---|---|---|
| 0 | L1–3 | 3 | F | `"use strict"` 前言 | — | L1 |
| 1 | L4–9 | 6 | F | 全局错误捕获 `window.onerror` | — | L4 横幅 |
| 2 | L10–22 | 13 | F | `api()` 委托 `SAL.core.api` | — | L10 横幅 |
| 3 | L23–44 | 22 | F | `toast`/`showModal`/`closeModal`/`escapeHtml` 薄 facade | — | L23 横幅 |
| 4 | L45–55 | 11 | L | 温情文案库 `WARM_MESSAGES` | — | L45 横幅 |
| 5 | L56–159 | 104 | L | 任务事件反馈提交 | — | L56 横幅 |
| 6 | L160–308 | 149 | **R** | 统一抽卡行为事件上报（`newUnifiedGachaEventId` / `sendUnifiedGachaEvent` / `beginUnifiedGachaSession` / `reportUnifiedGachaCardShown`） | `gacha/index.js` 内另有一份完整实现 | L160 横幅 + 同名函数交叉表 |
| 7 | L309–366 | 58 | L | 页面切换 `showPage(id)` | — | L309 横幅 |
| 8 | L367–374 | 8 | L | `.nav-btn` 委托 | — | L367 横幅 |
| 9 | L375–391 | 17 | L | 健康检查 `setInterval` + `#fbEnergy` 绑定 | — | L375 横幅 |
| 10 | L392–400 | 9 | L | 卡牌主题常量 | — | L392 横幅 |
| 11 | L401–463 | 63 | L | 卡类型（`normalizeCardType` / `cardTypeLabel`） | `tasks/editor.js` 经注入消费 | L401 横幅 |
| 12 | L464–538 | 75 | L | 动画系统 `playCardAnim` | `tasks/lifecycle.js` 经注入消费 | L464 横幅 |
| 13 | L539–597 | 59 | **R** | 抽卡状态 `gachaState` + 换卡链 `resetReplaceChain` + `initGachaTagSelect` | `gacha/index.js` 另有一份 | L539 横幅 |
| 14 | L598–843 | 246 | L | 计时器 Dock 编排 | `timer/index.js` 只管会话，编排仍在 classic | L598 横幅 |
| 15 | L844–936 | 93 | **R** | 抽卡主流程 `drawGacha` | `gacha/index.js` 另有一份完整实现 | L844 横幅 |
| 16 | L937–1343 | 407 | **U+R+X 混合** | 多抽连抽段 | 见下方逐项拆解 | L937 横幅 |
| 17 | L1344–1782 | 439 | **R** | 自由卡接受（`openFreeCardAcceptForm` / `submitFreeCardAccept` / `normalizeFreeCardInputs` / `suggestFreeCardActivity` / `resolveFreeCardMinutes` / `cancelFreeCardAcceptForm` / `compensateFreeCardAcceptFailure`） | `free-card/index.js` 7 个同名函数各一份 | L1344 横幅 + 同名交叉表 |
| 18 | L1783–2027 | 245 | **R** | 自由卡结束反馈（`openFreeCardEndForm` / `submitFreeCardEnd` / `cancelFreeCardEndForm`） | `free-card/index.js` 同名 | L1783 横幅 |
| 19 | L2028–2171 | 144 | L | 停止计时 + 反馈事件写入 + 顺利结束 | — | L2028 横幅 |
| 20 | L2172–2476 | 305 | **R/L** | 开始任务 `startTask` + 内联计时 + 换卡链 `showReplaceReason`/`readAllowRepeatReplaced`/`doReplace` | `tasks/lifecycle.js` 同名 17 个；`gacha/index.js` 换卡三函数同名 | L2172 横幅 + 同名交叉表 |
| 21 | L2477–2524 | 48 | **R** | 完成任务 `completeWithFeedback` | `tasks/lifecycle.js` 同名 | L2477 横幅 |
| 22 | L2525–2604 | 80 | **R** | 反馈表单 modal（`openFeedbackModalForTask` / `submitFeedback` / `cancelFeedback`） | `tasks/lifecycle.js` 同名 | L2525 横幅 |
| 23 | L2605–2815 | 211 | **R** | 任务完成关怀问询 + `drawGachaWithCategory` + `flyCardToDiscard` + `setMood`/`handleSkip`/`handleRefuse` | `tasks/lifecycle.js` 同名 6 个；`gacha/index.js` 同名 | L2605 横幅 |
| 24 | L2816–2838 | 23 | F | 弃牌堆视觉薄 facade + 卡牌大小滑块 | 委托 `gacha/presentation.js` | L2816 / L2824 横幅 |
| 25 | L2839–3088 | 250 | **R** | TASKS：`allTasks`/`allTags`/`selectedTagFilter` 可写数组 + `loadTasks`/`loadTags`/`filterByTag`/`renderTasks`/`openBatchTags`/`openDepGraph` + 弃牌堆 7 函数 | `tasks/index.js` 6 个同名 + `tasks/lifecycle.js` 弃牌 3 个 | L2839 横幅 + 同名交叉表 |
| 26 | L3089–3163 | 75 | L | TASK EDITOR：`deleteTask` 保留（其余 5 个入口已由 `tasks/editor.js` 接管） | — | L3089 横幅 + `app.entry.js` L27 |
| 27 | L3164–3227 | 64 | F | SCHEDULE 纯 facade（5 个单行 `return _scheduleCall(...)`） | 委托 `schedule/index.js` | L3164 横幅 + L3182 |
| 28 | L3228–3323 | 96 | F | KNOWLEDGE 纯 facade（5 个单行） | 委托 `knowledge/index.js` | L3228 横幅 + L3246 |
| 29 | L3324–3373 | 50 | F | CONFIG 纯 facade（2 个单行） | 委托 `config/index.js` | L3324 横幅 + L3341 |
| 30 | L3374–3457 | 84 | F | AGENT READONLY 纯 facade（4 个单行 + `refreshAgentReadonlyHint`） | 委托 `agent-readonly/index.js` | L3374 横幅 + L3390 |
| 31 | L3458–3553 | 96 | F | PROMPTS 纯 facade（11 个单行） | 委托 `prompts/index.js` | L3458 横幅 + L3478 |
| 32 | L3554–3573 | 20 | **U** | SLEEP TRACKING：`todayDateStr`/`validateBedTime`/`loadSleepPanel`（3 个薄壳）；其调用的 `loadSleepInfo`/`loadWeeklyEnergyTable`/`saveSleep` 在 `app.js` 内**无声明** | `sleep/index.js` 闭包内是唯一实现 | L3554 横幅 + 全文检索 3 符号 0 声明 |
| 33 | L3574–3633 | 60 | F | STATE ASSESSMENT 纯 facade | 委托 `state-assessment/index.js` | L3574 横幅 + L3592 |
| 34 | L3634–3790 | 157 | L | TIMER 编排（`formatElapsed`/`populateTimerTaskSelect`/`updateTimerDisplay`/`loadTimerPanel`/`startTimer`/`stopTimer`/`handleTimerOutcome`） | `timer/presentation.js` 有同名 `updateTimerDisplay`/`updateTimerDockDisplay`；`shared/formatters.js` 已有 `formatElapsed` 语义重复 | L3634 横幅 + 同名交叉表 |
| 35 | L3791–3828 | 38 | **U** | INIT：顶层 `addEventListener` 绑定 | 绑定目标 id **全部存在于 `index.html`** ⇒ 是「从未执行的活代码」，**不是死代码** | L3791 横幅 + id 集合差 |
| 36 | L3829–3838 | 10 | **U** | 启动加载：9 个启动调用 | — | L3829 横幅 |

**第 16 段（L937–L1343）的逐项拆解 —— 本文件对审计报告 **D-1** 的纠正依据**：

| 子区间 | 函数 | 本文件判定 | 证据（实测调用点） |
|---|---|---|---|
| L937–L943 | `var multiDrawResults = []` + `document.getElementById('gachaMultiBtn').addEventListener(...)` | **X（真死）** | `gachaMultiBtn` 在 `index.html` 命中 **0**；工作区 `2d4dc94` 已删除此行 |
| L944–L1048 | `drawGachaMulti` | **X** | 唯一调用点即上一行的绑定；`gachaMultiCount`/`gachaMultiResult` 在 `index.html` 命中 0 |
| L1049–L1132 | `renderMultiResults` | **X** | 调用点仅 L996、L1049（自递归/同段）；`gachaMultiList` 命中 0 |
| L1133–L1191 | `activateMultiCard` | **X** | 调用点 L1121、L1133；`.gacha-multi-item` class 在 `index.html` 命中 **0** |
| **L1192–L1230** | **`playCardFlyAnimation`（39 行）** | **L（活）** | 调用点 **L920、L2711**（抽卡主流程与关怀抽卡）⇒ 审计报告 D-1「可删」**错误** |
| **L1231–L1343** | **`renderDrawnCard`（113 行）** | **L（活）** | 调用点 **L914、L1179、L2196、L2440、L2706** ⇒ 审计报告 D-1「可删」**错误** |

> ⇒ **可删的真死代码在 `origin/main` 上只有 L937–L1191 的 255 行（多抽段前半）；L1192–L1343 必须保留。**
> 工作区 `2d4dc94` 实际删了 265 行（净 −179），量级吻合 ⇒ **正确判据 = 「是否被区间外活代码调用」，不是「DOM id 是否在 `index.html` 命中」**。

**第 20 段的换卡链三函数 —— 本文件对审计报告 **D-5 / G-5** 的纠正依据**：

| 符号 | `index.html` 命中 | `app.js` 内实测 | 结论 |
|---|---|---|---|
| `showReplaceReason` | **0** | 定义 L2359；被 L1268 的运行时 `onclick="showReplaceReason(...)"` 字符串引用 | **活**（运行时生成入口） |
| `replaceReasonBar` | **0** | L2361 `getElementById` + **L2364 `bar.id = 'replaceReasonBar'`（运行时生成）** + L2399 | **活**（运行时 DOM） |
| `rr_allow_repeat` | **0** | **L2373 运行时 `innerHTML` 字符串生成** + L2382 + L2390 | **活** |
| `rr_hide_today` | **0** | **L2374 运行时 `innerHTML` 字符串生成** + L2384 + L2406 | **活** |
| `readAllowRepeatReplaced` | 0 | 定义 L2389；被 L2405 调用 | **活** |
| `doReplace` | 0 | 定义 L2396；被 **L2375 运行时生成的 `onclick="doReplace()"`** 调用 | **活** |

⇒ **D-5「死代码可删」错误；照做 = 打断换卡主链路。**
⇒ 同时，审计报告 §9.3 R-2 / §9.4 G-5 认定「白名单三条已腐化」的**结论也错**：那三个符号**确实存在且确实被运行时路径调用**，腐化的是**白名单理由的措辞**（写「classic 层既有全局名」而非「运行时生成的换卡链入口」），不是符号本身。

**跨域耦合统计（D2「低耦合」的直接证据）**：`app.js` 同时触碰 **10 个业务域** —— 抽卡 / 自由卡 / 任务 / 计时 / 知识库 / 日程 / 配置 / 提示词 / 状态评估 / agent 只读。单个文件跨越 10 个域 ⇒ **低耦合彻底不达标**。

### 1.2 前端 owner 装配链差距表（覆盖全部 11 个 owner 目录）

| # | owner 目录 | 是否有完整业务实现 | 运行时接入方 | `app.js` 中与其职责重叠的区间 | 差距定性 |
|---|---|---|---|---|---|
| 1 | `tasks/` | **是**（editor + lifecycle 已接入；`index.js` 未接入） | `editor.js` ← `app.entry.js` L27（静态）<br>`lifecycle.js` ← `app.entry.js` L28（静态）<br>`index.js` ← **无**<br>`presentation.js` ← 仅 `tasks/index.js` | editor → L3089–3163（仅留 `deleteTask`）<br>lifecycle → L2172–2524 / L2525–2604 / L2605–2815 / L2986–3084<br>index → L2839–3088 | **三块不同状态**：editor/lifecycle 已唯一实现；index 是双轨 |
| 2 | `gacha/` | **是**（`index.js` 完整；`origin/main` 上**链接期失败**） | `presentation.js` ← `app.js` L2811/L2819（动态）<br>`index.js` ← **无** | index → L160–308、L539–597、L844–936、L937–1191、L2359–2470、L2605–2815 | **最大双轨区**：owner 793 行 + `app.js` 约 700 行并存 |
| 3 | `free-card/` | **是**（7 个同名函数 + 策略函数） | **无** | L1344–L2027（684 行） | **纯双轨**：两套完整实现 |
| 4 | `sleep/` | **是**（唯一真实实现） | `origin/main`：**无**；工作区 `2d4dc94`：`app.entry.js` + `app.js` | L3554–3573 | 工作区已解决；`origin/main` 上 `app.js` 引用 3 个**未声明**符号 |
| 5 | `timer/` | **是**（会话状态 + 展示） | `app.js` L619（动态） | L598–843、L2028–2171、L3634–3790 | **半双轨**：owner 管状态，classic 管编排 |
| 6 | `schedule/` | **是** | `app.js` L3182（动态） | L3164–3227 | 真 facade（classic 侧可删） |
| 7 | `knowledge/` | **是** | `app.js` L3246（动态） | L3228–3323 | 真 facade |
| 8 | `config/` | **是** | `app.js` L3341（动态） | L3324–3373 | 真 facade |
| 9 | `prompts/` | **是** | `app.js` L3478（动态） | L3458–3553 | 真 facade |
| 10 | `agent-readonly/` | **是** | `app.js` L3390（动态） | L3374–3457 | 真 facade |
| 11 | `state-assessment/` | **是** | `app.js` L3592（动态） | L3574–3633 | 真 facade |

**「已加载未接线」的第二类双轨**（与 owner 双轨并列，同样是低耦合问题）：

| 文件 | 加载状态 | 使用状态 |
|---|---|---|
| `static/core/registry.js` | 已加载（`index.html` L955） | `registry.register` 全仓 **0 命中** |
| `static/core/router.js` | 已加载（L952） | `app.entry.js` 读取 `SAL.core.router` 并只 `console.log` |
| `static/core/state.js` | 已加载（L953） | `createDerivedMap` 定义在 L154，业务侧 **0 调用** |
| `static/core/constants.js` | 已加载（L954） | 仅 `reportBoot()` 打印存在性 |
| `static/core/event-bus.js` | 已加载（L941） | `wireNav()` `emit('page:change')` 但监听者只 `console.debug` |

### 1.3 后端 `backend_api.py` 职责分区表 + 50 条路由归属表

> **覆盖性校验**：共 **34 段**，首尾相接求和 = 2586 = 文件总行，**无空洞、无重叠**（脚本见 §9.3）。

| 区间 | 行数 | 职责 | 归属目标 | 已有承接模块 |
|---|---|---|---|---|
| L1–11 | 11 | import 头 | 保留 | — |
| L12–93 | 82 | `load_config()` + `CONFIG` | `server/app/config.py` | 已存在 |
| L94–122 | 29 | 5 个枚举（`TaskCategory`/`RepeatType`/`TaskProfile`/`Resistance`/`EnergyRequired`） | `server/domain/models.py` | 已存在 |
| L123–299 | 177 | `class Task`（含 `to_dict`/`from_dict`/`from_row`） | `server/domain/models.py` | 已存在 |
| L300–347 | 48 | `GachaPool` / `GachaSessionContext` / `DrawResult` | `server/domain/models.py` | 已存在 |
| L348–355 | 8 | `get_db_connection()` | `server/repositories/db.py` | 已存在 |
| L356–387 | 32 | 标签批处理（`get_task_tags`/`get_all_tags_for_tasks`/`_attach_tags`） | `server/repositories/tags_repo.py` | 已存在 |
| L388–396 | 9 | `ensure_indexes` 转发壳 | `server/schema/tasks.py` | 已是转发壳，**可直接删** |
| L397–545 | 149 | 任务 CRUD（`get_all_tasks`/`get_task_by_id`/`add_task`/`update_task`/`set_task_tags`） | `server/repositories/task_repo.py` | 已存在，legacy 侧仍持一份 |
| L546–692 | 147 | 依赖机制（`normalize_prereq_ids` … `get_task_dependents`） | `server/repositories/task_repo.py` / `server/services/tasks.py` | 同上 |
| L693–787 | 95 | **9 个 schema/DML 薄转发壳** | `server/schema/*` / `server/repositories/feedback_repo.py` | 已是转发壳，**可直接删** |
| L788–912 | 125 | `delete_task` / `_complete_task` / `chain_unlock` / `record_refusal` | `server/repositories/task_repo.py` + `server/services/tasks.py` | 同上 |
| L913–1135 | 223 | 抽卡权重算法（`_calculate_*` ×5 / `select_weighted_random_task` / `get_available_tasks_for_gacha` / `draw_single` / `_weighted_pick` / `update_draw_count`） | `server/services/gacha.py` + `server/repositories/gacha_repo.py` | 已存在对应能力 |
| L1136–1202 | 67 | 弃牌堆 / 卡池移动 | `server/repositories/discard_repo.py` | 已存在 |
| L1203–1215 | 13 | `_task_blocked_message` | `server/services/gacha.py` | — |
| L1216–1286 | 71 | gacha 3 路由 | `server/blueprints/gacha_bp.py` | **已覆盖（重复）** |
| L1287–1290 | 4 | **`GET /api/health`** | **需新建承接**（建议 `index_bp.py`） | **legacy 独有** |
| L1291–1360 | 70 | knowledge 2 路由 + `get_category_id` / `get_category_name` | `knowledge_bp.py` + `server/services/knowledge.py` | **已覆盖（重复）** |
| L1361–1541 | 181 | 知识库图谱构建（`_wiki_link_target`/`_vault_rel_path`/`_note_category`/`_parse_note_tags`/`_resolve_wiki_target`/`_resolve_md_link`/`_extract_links_from_content`/`build_vault_knowledge_graph`） | `server/services/knowledge.py` | **已覆盖（重复）** |
| L1542–1654 | 113 | knowledge 5 路由 + `open-in-obsidian` | `knowledge_bp.py` | **已覆盖（重复）** |
| L1655–1728 | 74 | tags 4 路由 | `tags_bp.py` | **已覆盖（重复）** |
| L1729–1741 | 13 | 日程时段常量 `SCHEDULE_SLOTS`（11 条） | `server/domain/models.py` 或 `server/services/schedule.py` | — |
| L1742–1892 | 151 | schedule 8 路由 | `schedule_bp.py` | **已覆盖（重复）** |
| L1893–1989 | 97 | state 6 路由 | `state_bp.py` | **已覆盖（重复）** |
| L1990–2063 | 74 | feedback 3 路由 | `feedback_bp.py` | **已覆盖（重复）** |
| L2064–2150 | 87 | gacha 3 路由（pools/detail / statistics / replace） | `gacha_bp.py` | **已覆盖（重复）** |
| L2151–2193 | 43 | 依赖图数据 + `migrate_dependency_data` | `server/app/bootstrap.py` | `bootstrap.py` 已声明收口意图 |
| L2194–2208 | 15 | `GET /` | `index_bp.py` | **已覆盖（重复）** |
| L2209–2208→2234 | 26 | `GET /api/agent-policy/status` | `agent_policy_bp.py` | **已覆盖（重复）** |
| L2235–2265 | 31 | `GET /api/gacha/free-card/suggestion` | `gacha_bp.py` | **已覆盖（重复）** |
| L2266–2393 | 128 | timer 5 路由 | `timer_bp.py` | **已覆盖（重复）** |
| L2394–2413 | 20 | 提示词编辑器段（无路由） | `prompts_bp.py` | **已覆盖** |
| L2414–2548 | 135 | 状态评估 5 路由 + `calculate_state_scores` | `state_bp.py` | **已覆盖（重复）** |
| L2549–2586 | 38 | `configure_sqlite` + `__main__` 启动块 | `server/app/extensions.py` / `server/app/bootstrap.py` | 已存在 |

**50 条路由的逐条归属**：

| # | 路由 | 方法 | legacy 行 | 承接方 | 判定 |
|---|---|---|---|---|---|
| 1 | `/api/gacha/pools` | GET | 1216 | `gacha_bp.py` | 重复 |
| 2 | `/api/gacha/draw` | POST | 1225 | `gacha_bp.py` | 重复 |
| 3 | `/api/gacha/care-draw` | POST | 1250 | `gacha_bp.py` | 重复 |
| 4 | **`/api/health`** | GET | **1286** | — | **legacy 独有（须迁出）** |
| 5 | `/api/knowledge/categories` | GET | 1290 | `knowledge_bp.py` | 重复 |
| 6 | `/api/knowledge/points` | GET | 1325 | `knowledge_bp.py` | 重复 |
| 7 | `/api/knowledge/graph` | GET | 1541 | `knowledge_bp.py` | 重复 |
| 8 | `/api/knowledge/note/<path:note_path>` | GET | 1545 | `knowledge_bp.py` | 重复 |
| 9 | `/api/knowledge/recent` | GET | 1558 | `knowledge_bp.py` | 重复 |
| 10 | `/api/knowledge/notes` | GET | 1568 | `knowledge_bp.py` | 重复 |
| 11 | `/api/knowledge/note-content/<path:note_path>` | GET | 1587 | `knowledge_bp.py` | 重复 |
| 12 | `/api/knowledge/point-detail/<subject>/<point_name>` | GET | 1600 | `knowledge_bp.py` | 重复（同名，blueprint 版本已在服务） |
| 13 | `/api/knowledge/open-in-obsidian` | POST | 1615 | `knowledge_bp.py` | 重复 |
| 14 | `/api/tags` | GET | 1655 | `tags_bp.py` | 重复 |
| 15 | `/api/tags` | POST | 1665 | `tags_bp.py` | 重复 |
| 16 | `/api/tags/<int:tag_id>` | DELETE | 1701 | `tags_bp.py` | 重复 |
| 17 | `/api/tags/batch` | POST | 1712 | `tags_bp.py` | 重复 |
| 18 | `/api/schedule/slots` | GET | 1742 | `schedule_bp.py` | 重复 |
| 19 | `/api/schedule/weekly` | GET | 1746 | `schedule_bp.py` | 重复 |
| 20 | `/api/schedule/weekly` | POST | 1770 | `schedule_bp.py` | 重复 |
| 21 | `/api/schedule/daily` | GET | 1789 | `schedule_bp.py` | 重复 |
| 22 | `/api/schedule/daily` | POST | 1812 | `schedule_bp.py` | 重复 |
| 23 | `/api/schedule/activities` | GET | 1832 | `schedule_bp.py` | 重复 |
| 24 | `/api/schedule/activities` | POST | 1842 | `schedule_bp.py` | 重复 |
| 25 | `/api/schedule/activities/<int:act_id>` | DELETE | 1879 | `schedule_bp.py` | 重复 |
| 26 | `/api/state/daily-tone` | GET | 1893 | `state_bp.py` | 重复 |
| 27 | `/api/state/daily-tone` | POST | 1905 | `state_bp.py` | 重复 |
| 28 | `/api/state/energy` | POST | 1919 | `state_bp.py` | 重复 |
| 29 | `/api/state/sleep` | GET | 1934 | `state_bp.py` | 重复 |
| 30 | `/api/state/sleep` | POST | 1945 | `state_bp.py` | 重复 |
| 31 | `/api/state/weekly-energy` | GET | 1978 | `state_bp.py` | 重复 |
| 32 | `/api/tasks/<int:task_id>/feedback` | POST | 1990 | `feedback_bp.py` | 重复 |
| 33 | `/api/task-feedback` | POST | 2012 | `feedback_bp.py` | 重复 |
| 34 | `/api/task-feedback` | GET | 2042 | `feedback_bp.py` | 重复 |
| 35 | `/api/gacha/pools/detail` | GET | 2064 | `gacha_bp.py` | 重复 |
| 36 | `/api/gacha/statistics` | GET | 2089 | `gacha_bp.py` | 重复 |
| 37 | `/api/gacha/replace` | POST | 2113 | `gacha_bp.py` | 重复 |
| 38 | `/` | GET | 2194 | `index_bp.py` | 重复 |
| 39 | `/api/agent-policy/status` | GET | 2209 | `agent_policy_bp.py` | 重复 |
| 40 | `/api/gacha/free-card/suggestion` | GET | 2235 | `gacha_bp.py` | 重复 |
| 41 | `/api/timer/start` | POST | 2266 | `timer_bp.py` | 重复 |
| 42 | `/api/timer/complete` | POST | 2288 | `timer_bp.py` | 重复 |
| 43 | `/api/timer/active` | GET | 2312 | `timer_bp.py` | 重复 |
| 44 | `/api/timer/pause` | POST | 2331 | `timer_bp.py` | 重复 |
| 45 | `/api/timer/resume` | POST | 2366 | `timer_bp.py` | 重复 |
| 46 | `/api/state/questions` | GET | 2450 | `state_bp.py` | 重复 |
| 47 | `/api/state/assessment` | GET | 2454 | `state_bp.py` | 重复 |
| 48 | `/api/state/assessment` | POST | 2477 | `state_bp.py` | 重复 |
| 49 | `/api/state/assessment/history` | GET | 2500 | `state_bp.py` | 重复 |
| 50 | `/api/state/assessment/correlate` | GET | 2512 | `state_bp.py` | 重复 |

> ⇒ **路由唯一写者 = `server/blueprints/**`，已有 49/50 成立；余 1 条（`/api/health`）须迁出。**
> ⇒ **DDL 唯一写者 = `server/schema/**`，已成立**（`backend_api.py` 中 DDL 命中 0，10 个转发壳可直接删）。
> ⇒ **DML 唯一写者 = `server/repositories/**`，尚未成立**（76 处 `.execute(` 全在 `backend_api.py`）。

### 1.4 门禁缺口与测试缺口

| 缺口 | 现状 | 后果 |
|---|---|---|
| 体量门禁 | **完全缺失** | `1e5b80a` 净 +911 行全程 exit 0 |
| 顶层函数声明的边界门禁 | 规则⑦只检测 `window.X =` 形态（脚本 L514 正则）；顶层 `function X()` 声明**不在视野**（脚本 L530–L536 自述） | 业务实现可无限藏进顶层函数声明 |
| 「同一职责只能有一份实现」的机械判据 | **不存在** | `app.js` 与 owner 的同名函数对长期并存 |
| 装配根权威声明 | `app.entry.js` 无 `MODULE_CONTRACTS` / `APP_SCOPED_MODULES`（仅在 `tasks/index.js` L313 注释中被提及） | 「模块化完成」无客观判据 |
| DOM id 完整性门禁 | **不存在** | `app.js` 全文 62 个 `getElementById` id 中 **8 个不在 `index.html`** |
| 行为测试入 CI | `pytest --collect-only` 只查收集；首屏冒烟脚本不在 `origin/main`、不在 CI | 首屏崩溃类问题无人拦 |
| 白名单理由失真 | `showReplaceReason`/`readAllowRepeatReplaced`/`doReplace` 三条理由写「classic 层既有全局名」，而其 DOM 是**运行时生成** | 门禁登记与事实脱节 |
| `docs/CURRENT_PROJECT_STATE.md` L456 | 仍写 `static/app.js` 行数 = **3482**，未标口径（实为「非空行」） | 文档口径未标注 |

---


## 2. 重构目标架构

> 本节给出**备选方案 + 推荐 + 切换条件**。**技术选型最终由用户拍板**（D10 / C16）。本节不把任何一条写成既定结论。

### 2.1 模块划分与依赖方向（目标形态，单向）

```mermaid
graph TD
    subgraph kernel["内核层（唯一权威，不依赖业务）"]
        core["static/core/** (14)<br/>api · ui · router · state · registry · event-bus"]
        shared["static/shared/** (3)<br/>formatters · timer · xss"]
    end
    subgraph owners["owner 层（业务唯一实现）"]
        gacha["gacha/"]
        freecard["free-card/"]
        tasks["tasks/"]
        timer["timer/"]
        sleep["sleep/"]
        sched["schedule/"]
        know["knowledge/"]
        cfg["config/"]
        prompts["prompts/"]
        agentro["agent-readonly/"]
        stateass["state-assessment/"]
    end
    subgraph entry["装配层"]
        entryjs["static/app.entry.js<br/>唯一装配根 · 静态 import 全部 owner"]
        boot["static/app.js<br/>仅装配胶水 · 5 个 SAL.core facade"]
    end
    html["src/index.html<br/>只加载内核 + entry + app.js 胶水"]

    core --> shared
    owners --> shared
    owners --> core
    entryjs --> owners
    boot --> entryjs
    html --> core
    html --> boot
    html --> entryjs
```

**方向约束（D2「低耦合」的可机械表达）**：

| # | 约束 | 对应门禁 |
|---|---|---|
| 1 | `core/**` 与 `shared/**` **不得** import `modules/**` | 现有规则③（继续有效） |
| 2 | `modules/<X>/**` **不得** import `modules/<Y>/**` 的内部文件 | 现有规则②（继续有效） |
| 3 | **`app.js` 不得 import 任何 owner**（owner 由 `app.entry.js` 装配，`app.js` 只消费已装配的公开接口） | **新增** |
| 4 | **`app.js` 不得声明业务实现**（只允许装配胶水、事件注册、5 个 `SAL.core.*` 委托 facade） | **新增**（覆盖 174 个顶层函数声明的盲区） |
| 5 | **同一函数名不得同时出现在 `app.js` 与任一 owner** | **新增**（责任排他） |
| 6 | owner 必须**静态 import**（保证 inline handler 的同步入口就绪），**不得**用动态 `import()` 提供同步入口 | **新增**（装配时序） |
| 7 | 后端：`blueprints → services → repositories → db` 单向；DDL 只在 `schema/**` | 部分已由 Python 镜像测试覆盖 |

### 2.2 `app.js` 目标形态与目标体量（U-1 的候选）

| 方案 | `app.js` 目标内容 | 目标总行 | 目标非空非注释行 | 优点 | 缺点 | 切换条件 |
|---|---|---|---|---|---|---|
| **F1（推荐）「装配胶水」** | ① `window.onerror`；② `api`/`toast`/`showModal`/`closeModal`/`escapeHtml` 5 个 `SAL.core.*` 委托 facade；③ `src/index.html` 的 inline handler **全部改写为事件绑定**（`addEventListener`）/ 直接调用 owner 公开接口 —— **不建声明式绑定表**；④ 顶层健康检查与启动调用**移交 `app.entry.js`**；⑤ 计时 Dock 的 DOM 骨架渲染**移交 `timer/presentation.js`** | **≤ 400** | **≤ 300** | 与 P1 合同「5 个 facade 不退役」兼容；inline handler 依赖被显式消除而非登记为一张表；新增域 = 加 owner，**不触碰 `app.js`**、**不新增绑定表** | 需改写 `index.html` 的 inline handler；一次性工作量最大 | 若用户选择「不动 inline handler」，退到 F2 |
| **F2「保留 inline handler 依赖的全局」** | 同 F1，但保留全部 20 个 inline 业务名（作为指向 owner 的薄绑定） | ≤ 600 | ≤ 450 | 改动面小；`index.html` 一行不用改 | 全局名数量与 owner 数量耦合；白名单需按 owner 动态生成 | 若 F1 的「绑定表 + 事件委托」被用户否决 |
| **F3「`app.js` 完全删除」** | 全部内容进 `app.entry.js`，`app.js` 不存在 | 0 | 0 | 最彻底 | ① 需全量 ESM 化；② `index.html` 19 个 classic script 全部改写；③ `window` 全局面（174 个顶层函数声明 + 白名单）彻底消失，但 24 个 inline handler 需全部改写；④ 在 CI 不跑行为测试体的前提下回归不可察 | 仅当用户明确选择「一次性全量 ESM 化」 |

**本文件推荐 F1**，理由（逐条扣 D2 十二字）：

- **高内聚**：`app.js` 只做「装配」，不拥有任何业务；每个 owner 内部高内聚。
- **低耦合**：`app.js` 对 owner 的认知从「同域函数群」降为「零业务认知」—— inline 依赖改写为事件绑定后，耦合面收敛到 O(事件注册数)。
- **可维护**：与 P1 架构合同「`app.js` 只保留 5 个委托 facade」**方向一致**，是对 P1 未竟目标的补齐而非另起炉灶。
- **可扩展**：新增业务域 = 新增 owner，**不触碰 `app.js`**。

**明确不推荐 F3 的理由（扣「可维护」）**：全量 ESM 化会同时触碰 `index.html`（20 个 script 标签）、`window` 全局面（174 个顶层函数声明 + 8 条白名单）、inline handler（24 个属性）三处高危面；而 **CI 当前不跑行为测试体**（§0.11）⇒ 回归不可察，风险收益比失衡。

### 2.3 `backend_api.py` 目标形态与目标体量（U-5 / U-6 / U-7）

| 方案 | `backend_api.py` 目标内容 | 目标总行 | 优点 | 缺点 | 本文件立场 |
|---|---|---|---|---|---|
| **B1（推荐）「纯装配入口」** | ① `load_config` 委托 `server/app/config.py`；② `create_app()` 委托 `server/app/app_factory.py`；③ `__main__` 启动块（`ensure_all`/`sync_all_unlock_states`/`app.run`）委托 `server/app/bootstrap.py`；④ **0 条 `@app.route`**；⑤ **0 处 `.execute(`**；⑥ **0 个转发壳**；⑦ **0 个模型类**；⑧ **0 个抽卡权重函数** | **≤ 200** | 与 P1 合同「DDL 只允许出现在 `server/schema/**`」及 P2 的分层方向完全一致；`app_factory.py` 已注册 14 个 blueprint，接线成本低 | 需先把 `/api/health` 落到 blueprint；需迁移 76 处 DML 到 repository | **推荐** |
| **B2「直接删除 `backend_api.py`」** | 只保留 `run_app.py` → `create_app()` | 0（文件删） | 最彻底 | `scripts/launch_server.py` 的 legacy 模式、`tests/characterize/test_legacy_route_full_parity.py`、`AGENTS.md` 明列的「开发直启」方式全部要改 | 不推荐（可作为 B1 完成后的**后续**动作） |
| **B3「保留 legacy 作为薄别名」** | 保留一个 `backend_api.py` 转发到 `create_app()` | ≤ 120 | 兼容最好 | 需要保留 `legacy_compat` 语义；`legacy_compat.py` 已是「退役墓碑」，再复活它违反 P2 的退役裁决 | **否决**（墓碑不复活，扣「高内聚」：同一业务两个挂载点） |

**U-6（唯一写者）本文件的答案**：

| 关注点 | 唯一写者 | 当前状态 |
|---|---|---|
| DDL | `server/schema/**` | **已成立**（`backend_api.py` 中 DDL 命中 0；10 个转发壳可直接删） |
| DML | `server/repositories/**` | **未成立**（76 处 `.execute(` 全在 `backend_api.py`） |
| 路由 | `server/blueprints/**` | **49/50 已成立**（余 `/api/health`） |
| 业务编排 | `server/services/**` | 部分成立（223 行抽卡权重算法 + 181 行知识库图谱构建仍在 `backend_api.py`） |
| 领域模型 | `server/domain/models.py` | **已成立**（343 行真 dataclass 模型层）；但 `backend_api.py` 仍持 **9 个同名 class** ⇒ 重复定义 |

**U-7（blueprint 保留与否）本文件的答案**：

- 保留 **14 个已注册 blueprint**（域路由的自然归属）。
- `free_task_bp.py`（工厂函数形态，**刻意未注册**）：**保留但明确标注为「隔离预览组件」**，不纳入生产装配，不计入路由总数；其体量应纳入棘轮的**观察名单**（否则会成为新的巨型文件温床）。
- **目标路由总数 = 79 对**（blueprint 78 + 迁移 `/api/health` 1 条）。`/api/health` 建议落到 `server/blueprints/index_bp.py`（首页与健康同属「系统状态」域）；是否新建 `health_bp.py` 属**需用户裁决项**（§7 的 D-C）。

### 2.4 classic script 双轨收束方案（U-2 / U-3）

| 方案 | 描述 | 影响面 | 优点 | 缺点 | 本文件立场 |
|---|---|---|---|---|---|
| **E1（推荐）「owner 全 ESM + classic 仅留内核」** | 11 个 owner 全部 ESM，由 `app.entry.js` **静态 import**（保证 inline handler 的同步入口就绪）；`core/**` 与 `shared/**` 保持 classic（它们是 `SAL.*` 全局命名空间的提供者）；`app.js` 降级为胶水 classic（在 `app.entry.js` 之前加载） | `app.entry.js` + 11 个 owner + `index.html`（若采用 F2 需调 1 行顺序） | ① 与既有 3 个已装配 owner 的做法一致（`tasks/editor` / `tasks/lifecycle` / 工作区的 `sleep`）；② classic 内核不需重写；③ 渐进可执行：可逐 owner 迁移 | 需要一个「owner 创建顺序」契约（`app.js` 的 classic 顶层代码可能引用 owner） | **推荐** |
| **E2「全量 ESM」** | `core/**`/`shared/**` 也改 ESM | 全部 37 个静态文件 | 最终形态最统一 | 需重写 `SAL.*` 命名空间提供方式；`theme-init.js` 需保持「早期同步执行」语义（主题闪烁风险） | **不推荐**（收益小于风险） |
| **E3「保持双轨」** | owner 继续用动态 `import()`（现状） | 最小 | 改动最小 | 动态 import 是**异步**的 ⇒ owner 方法只能被 `await` 调用 ⇒ inline handler 需要的**同步**入口无法就绪 ⇒ 永久无法真正删除 classic 侧实现 | **否决**（这正是双轨得以长期存在的技术根因，扣「低耦合」） |

**U-3（`window.X` 全局白名单处置）本文件推荐三段式**：

1. **保留**：P1 合同点名「不退役」的 5 个 `SAL.core.*` 委托 facade（`api`/`toast`/`showModal`/`closeModal`/`escapeHtml`）—— 它们是「内核 API 的全局出口」，不是业务。
2. **收敛为事件绑定**：`src/index.html` 的 inline handler 依赖的 **20 个业务函数名**（24 个 inline 属性中提取，扣掉 `clearTimeout`/`setTimeout` 两个浏览器内建与 `if`/`preventDefault` 两个 JS 关键字），全部改写为 `addEventListener` 事件绑定 / 直接调用 owner 公开接口。**不建声明式绑定表**（#122 裁决冲突 1：绑定表会把「全局名数量」与「owner 数量」重新耦合，且「白名单从手写常量改为机器生成」会引入第二份需同步的清单）。
3. **清退**：其余顶层业务函数声明（174 − 5 − 20 ≈ **149** 个）随业务迁出而删除。

**白名单门禁的演进方向**：白名单**保持为手写常量**，但每条必须携带可核验的运行时引用证据；现存的 8 条中，`showReplaceReason`/`readAllowRepeatReplaced`/`doReplace` 三条的**符号确实存在且被运行时路径调用**（§1.1），但**登记理由措辞失实**（写「classic 层既有全局名」，实为「运行时 `createElement` 生成的换卡链入口」）⇒ 应**改理由**而非**删条目**。

### 2.5 被否方案 + 否决理由（每条扣 D2 十二字中的具体条目）

| # | 被否方案 | 否决理由（扣 D2） |
|---|---|---|
| **R-1** | 「保留 `app.js` 作为存档副本 / facade 转发层」 | **低耦合**：一个 3800 行文件即使只做转发，仍是全局命名空间的最大污染源。**可维护**：读者无法从文件大小判断该看哪里。**可扩展**：新增业务时总有人往「现成的巨型文件」里加。直接违反 D3。 |
| **R-2** | 「先只做门禁，重构以后再说」 | **低耦合**：门禁不改变任何耦合关系。**可维护**：不改代码而只加尺子，等于允许巨型文件继续服务生产，用户问题不解。 |
| **R-3** | 「全量 ESM 化（E2 / F3）」 | **可维护**：同时改动 37 个静态文件 + 20 个 script 标签 + 174 个顶层函数声明，而 CI 当前**不跑行为测试体**（§0.11），回归不可察。风险收益比失衡。 |
| **R-4** | 「保持动态 import 双轨（E3）」 | **低耦合**：动态 import 的异步语义使 owner 无法提供同步 inline 入口 ⇒ classic 侧实现永远删不掉 ⇒ 结构性锁死双轨。 |
| **R-5** | 「按目录而非按职责拆 `app.js`」（切成 4 个 900 行文件） | **高内聚**：切分不改变「一个文件同时知道 10 个域」的事实，只是把耦合从 1 个文件变成 4 个互相 import 的文件。**可扩展**：新域仍要改多文件。 |
| **R-6** | 「用 `window.X =` 白名单长期承载 owner 入口」 | **低耦合**：白名单把「谁拥有这个能力」从代码结构降级为一张手写表；实测已腐化 3 条**理由**（§1.1）。 |
| **R-7** | 「以总行数作为体量指标」 | **可维护**：总行数可被空行/注释刷高/刷低，不反映真实体量；**易骗**。改用非空非注释行（§3.3）。 |
| **R-8** | 「复活 `legacy_compat.py` 作为过渡桥」 | **高内聚**：同一业务两个挂载点，正是 P2 裁决要消灭的东西；`legacy_compat.py` 已是墓碑（`RETIRED = True`）。 |
| **R-9** | 「把 `static/free-task.js`(961) / `bootstrap-first-card.js`(577) 一并接入」 | **低耦合**：它们是孤儿文件（`index.html` 未加载、全仓 0 引用），接入即新增两个职责边界不清的域。**高内聚**：职责不清。正确处置是先查清来源再决定（§7 U-11）。 |
| **R-10** | 「先修 Issue #94 再重构」 | **可维护**：#94 的代码修复已在工作区 `2d4dc94` 完成，**不需要**单独前置；但 #94 的**回归防护**（首屏冒烟进 CI + DOM id 完整性门禁）必须**先于**任何删代码批次落地 ⇒ 否则删代码必然回归且不可察。 |
| **R-11** | 「每批只删 50 行，渐进 3 个月」 | **可维护**：与 D3「严格态单轨、整体迁出并删除」冲突；分批删除但保留双轨 = 再造一次 P1–P5。 |
| **R-12** | 「用 worktree 之外的分支并行改同一巨型文件」 | **可维护**：2026-11-29 审计会话的 `git checkout` 污染事故（其报告被另一会话 `git add -A` 误扫入 commit `8376090`）已证明并行会话共用工作区会互相污染。⇒ D11 的 worktree 隔离是硬前置，不可协商。 |
| **R-13** | 「复活 Issue #58 / #59 的旧缺口描述」 | **可维护**：实测 `REQUIRED_TABLES` 已导出、Blueprint 已注册 14 个 ⇒ 旧描述是**过时口径**。按旧描述开工会做无用功并污染台账。正确做法是**链接既有 Issue 并注明口径已更新**。 |

### 2.6 与 Issue #94 的关系（U-8）

| 事实 | 结论 |
|---|---|
| #94 的四个子症状 | ① `app.js` L941/L942 顶层崩溃（`gachaMultiBtn`）→ 工作区 `2d4dc94` 已修（删多抽段）；② gacha ESM 导入缺失 → 工作区已改为依赖注入；③ 睡眠模块断链 → 工作区 `app.entry.js` 已静态 import `sleep/index.js`；④ `#tfCardType` 控件缺失 → **工作区未修**（本轮未复核其状态） |
| 代码修复所在 | PR #102（`fix/ar03-fe-p0-frontend-boot`），**OPEN，尚未合入 main** |
| 本文件的建议 | **不把 #94 当作重构的前置**（代码已修）；但把 #94 的**回归防护**（首屏冒烟进 CI + DOM id 完整性门禁）作为 **FE-0 的强制内容** ⇒ 「先有尺子，再动刀」 |
| ⚠️ 分叉冲突 | 若重构分支基于 `origin/main`（不带 #102），FE-0 的起点是「崩溃仍存在」的状态 ⇒ **FE-0 必须显式处理这条分叉**（§7 U-12） |
| 本文件与 #94 的**职责边界** | 本轮**不评论、不关闭、不修改** #94；仅在 §9 登记二者关系 |

---

## 3. 模块与合同草案

### 3.1 每个模块：职责边界 / 公开接口 / 数据所有权 / 依赖方向 / 允许修改范围

| 模块 | 职责边界 | 公开接口（建议） | 数据所有权 | 允许 import | 允许修改范围 |
|---|---|---|---|---|---|
| `gacha/` | 抽卡会话、换卡链、抽卡事件上报、抽卡卡片渲染 | `createGachaOwner(deps)` → `{init, drawGacha, drawGachaMulti, activateMultiCard, drawGachaWithCategory, resetReplaceChain, showReplaceReason, doReplace, readAllowRepeatReplaced, begin/endUnifiedGachaSession, sendUnifiedGachaEvent, reportUnifiedGachaCardShown, getGachaAvailableMinutes, initGachaTagSelect, getStateSnapshot}` | `gachaState`（会话 / 换卡链）闭包私有 | `gacha/presentation.js`（同模块内部）、`shared/formatters.js` | `static/modules/gacha/**` + `static/app.js` 的抽卡段 |
| `free-card/` | 自由卡接受 / 结束反馈全流程 | `createFreeCardOwner(deps)` → `{openFreeCardAcceptForm, cancelFreeCardAcceptForm, submitFreeCardAccept, compensateFreeCardAcceptFailure, openFreeCardEndForm, cancelFreeCardEndForm, submitFreeCardEnd, isFreeCardTask, suggestFreeCardActivity, normalizeFreeCardInputs, resolveFreeCardMinutes}` | 自由卡表单状态闭包私有 | 无（策略来自 `server/services/free_card_policy.py` 的后端契约） | `static/modules/free-card/**` + `static/app.js` 的自由卡段 |
| `tasks/` | 任务列表 / 过滤 / 渲染（`index.js`）+ 编辑器（`editor.js`）+ 生命周期（`lifecycle.js`）+ 渲染层（`presentation.js`） | `createTasksOwner(deps)`、`createTaskEditorOwner(deps)`、`createTaskLifecycleOwner(deps)`、`renderTaskGrid(deps)` | `allTasks`/`allTags`/`selectedTagFilter` **收敛为 owner 闭包内的只读 getter** | `tasks/presentation.js` | `static/modules/tasks/**` + `static/app.js` 的任务段 |
| `timer/` | 计时会话状态 + Dock / 面板编排 + 展示 | `createTimerOwner(deps)`、`updateTimerDockDisplay(deps)`、`updateTimerDisplay(deps)` | 计时会话闭包私有 | `timer/presentation.js`、`shared/timer.js` | `static/modules/timer/**` + `static/app.js` 的计时段 |
| `sleep/` | 睡眠面板 + 近 7 日能量表 | `createSleepOwner(deps)` → `{loadPanel, loadSleepInfo, saveSleep, loadWeeklyEnergyTable, todayDateStr, validateBedTime}` | 无全局状态 | — | `static/modules/sleep/**` + `static/app.js` 的睡眠段 |
| `schedule/` `knowledge/` `config/` `prompts/` `agent-readonly/` `state-assessment/` | 各自域的单点实现（已存在） | 各 `createXxxOwner(deps)` | 各自信任状态闭包私有 | — | 各自目录 + `static/app.js` 对应 facade 段 |
| `app.entry.js` | **唯一装配根**：声明 `MODULE_CONTRACTS` / `APP_SCOPED_MODULES`，**静态 import 全部 owner**，同步创建唯一实例，绑定全局名表 | — | owner 实例（只读 getter） | 全部 `modules/*/index.js` | `static/app.entry.js` |
| `app.js` | **仅装配胶水**：5 个 `SAL.core.*` 委托 facade + 顶层健康检查 | — | 无业务状态 | **无（禁止 import owner）** | `static/app.js` |
| `server/blueprints/*` | 路由唯一提供者 | Blueprint 对象 | 无 | `server/services/*`、`server/repositories/*` | 各自文件 |
| `server/services/*` | 业务编排唯一写者 | 函数 | 无（不含 DDL/DML） | `server/repositories/*`、`server/schema/*` | 各自文件 |
| `server/repositories/*` | DML 唯一写者 | 函数 | 无 | `server/repositories/db.py` | 各自文件 |
| `server/schema/*` | DDL 唯一写者 | `ensure_schema(conn)` / `ensure_all(conn)` / `REQUIRED_TABLES` | 表结构定义 | 无 | 各自文件 |
| `server/domain/models.py` | 领域模型 | dataclass | 无 | 无 | 该文件 |

**后端越层现状（实测，§0.9）**：

| 越层 | 实测 | 处置 |
|---|---|---|
| `server/services/**` 直连 `sqlite3` | **3 个文件**：`free_task_events.py`（自带 store，`sqlite3.connect` 在 L280）、`free_task_session_ownership.py`（**强制依赖注入**连接，L206 明确「必须显式注入 `sqlite3.Connection`；本模块不提供默认连接」）、`free_task_adapter_ab_opus.py`（**明确声明绝不** `sqlite3.connect`，L20） | **不是同一种问题**：前两者是 free_task 隔离域的刻意安全边界（fail-closed），第三者无实际直连。⇒ 登记为 §7 的 D-F 裁决项，**不机械下沉** |
| `server/repositories/**` 反向 import `server.services` | **0 处真实 import**（仅 docstring 文本提及） | ✅ 无反向依赖 |
| `server/blueprints/**` 直接 import `server/repositories` | **3 个文件**：`knowledge_bp.py` / `schedule_bp.py` / `state_bp.py` | 轻度越层（blueprint 越过 service），优先级低，不阻塞主线 |

### 3.2 「死代码判定」判据集合（可机械复核，显式避开 D-1 / D-5）

**本判据集合的六步**（对任一候选代码段，六步全过才算「可删」）：

| 步骤 | 判据 | 机械实现 | 本轮实测结果 |
|---|---|---|---|
| **S1 静态引用计数** | 该代码段内的标识符，在**全仓**（`static/ src/ scripts/ tests/ server/` 的 `.js/.html/.py`）的**裸标识符引用数**为 0（不含其自身声明处） | 正则 `\bNAME\b` 全仓计数，排除定义行 | 174 个顶层函数中**仅 4 个**引用数为 1（仅自身）：`loadAgentRawList` / `loadAgentRawContent` / `loadAgentVaultList` / `loadAgentVaultContent` |
| **S2 inline handler 排除** | 该标识符**不在** `src/index.html` 的任何 `onclick/onchange/oninput/onsubmit/onkeydown` 属性中被调用 | 属性值正则提取调用标识符集合 | inline handler 属性 **24** 个；提取标识符 24 个 ⇒ **20 个业务名**（+ `clearTimeout`/`setTimeout` 浏览器内建 + `if`/`preventDefault` 关键字） |
| **S3 运行时生成路径排除** | 该标识符**不**被任何 `document.createElement(...)` 或 `innerHTML` 赋值之后设置的 `id` / 内联 `onclick` 路径引用；且其 DOM id **不**由运行时生成 | 静态扫 `createElement` + `innerHTML` 中的 `id="..."` / `onclick="..."` | `replaceReasonBar`(L2364 `bar.id=`) / `rr_allow_repeat`(L2373) / `rr_hide_today`(L2374) **由 `showReplaceReason` 运行时生成** ⇒ **不可删** |
| **S4 owner 依赖排除** | 该代码段**不被**任何 owner 通过 `deps` 注入消费；且没有等价的 owner 实现 | 交叉比对 owner 的 `deps` 清单 + 同名函数表 | `playCardAnim` / `loadTasks` / `refreshGachaStats` / `updateDiscardPileVisual` / `renderDiscardPile*` 被 `tasks/lifecycle.js` 注入消费 ⇒ **不可删** |
| **S5a 同名实现存在** | 存在**同名**函数于某个 owner | 同名函数交叉表 | `app.js` 与 owner 存在多组同名函数 |
| **S5b owner 侧实现可加载** | owner 侧实现**能通过 ESM 链接期**（导出/导入集匹配） | 静态比对 owner 内部 `import {…} from './x.js'` 与被导入文件的 `export` 集 | `origin/main` 上 `gacha/index.js` **不满足**（`renderMultiResults`/`playCardFlyAnimation` 无导出 ⇒ 链接期 `SyntaxError`）；工作区已改为依赖注入 |
| **S5c owner 侧有运行时接入方** | owner 侧实现**被实际装配**，否则只是换了个存放位置，classic 侧仍不能删 | `app.entry.js` 静态 import + `app.js` 动态 import 清单 | `gacha/index.js` / `free-card/index.js` / `tasks/index.js` / `sleep/index.js` **不满足**（`origin/main` 上零接入） |

**「不可达但不是死代码」的判据 S6**（专门修正「崩溃点之后 = 死代码」这类混淆）：

- 若代码段位于某个**未捕获异常点之后**（`origin/main` 的 L942），则它**不可达**；
- 但若它的绑定目标 DOM **确实存在**于 `index.html`，它是「**从未执行的活代码**」⇒ **处置是修崩溃让它执行**，**不是删除**。
- 本轮实测：`origin/main` 上 L942 之后有 **204 条顶层语句**；其中 INIT 段（L3792–L3827）的绑定目标 id **全部存在于 `index.html`**（31 处顶层解引用中**仅 L942 一处** id 不存在）⇒ ⇒ **INIT 段是「从未执行的活代码」，不是死代码**。

**本判据集合如何显式避开 D-1 / D-5 / G-5**：

| 毒判据 | 为什么错 | 本判据的修正（机械可复核） |
|---|---|---|
| **D-1**：`renderDrawnCard` / `playCardFlyAnimation` 的 DOM id 在 `index.html` 命中 0 ⇒ 死代码可删 | 这两个函数**根本不绑定 DOM id**；它们**被区间外活代码调用**。实测：`renderDrawnCard` @ L914 / L1179 / L2196 / L2440 / L2706；`playCardFlyAnimation` @ L920 / L2711 | **S1 覆盖「被活代码调用」**：引用数 ≠ 0 ⇒ 不是死代码。**D-1 的根因是把「DOM 命中」当成唯一判据**；本判据集合把「全仓裸标识符引用计数」作为第一道筛 |
| **D-5**：`replaceReasonBar` / `rr_allow_repeat` / `rr_hide_today` 命中 0 ⇒ 死代码可删 | 三者由 `showReplaceReason()` @ L2359 在 **L2361–L2375 运行时 `createElement` / `innerHTML` 生成**；`doReplace` 由 L2375 **运行时生成的 `onclick="doReplace()"`** 调用 ⇒ 换卡链是活链路 | **S3 专门排除运行时生成路径**：静态扫 `createElement` + `innerHTML` 中的 `id=` / `onclick=` |
| **G-5**：白名单条目「理由基于 DOM 命中」⇒ 判定三条已腐化 | 三条符号**确实存在且确实被运行时路径调用**；腐化的是**理由的措辞**，不是符号本身 | **S3 + §2.4**：白名单理由改为「运行时生成的换卡链入口」，**改理由而非删条目** |

**本判据集合无法覆盖的部分（诚实声明）**：

- **纯 CSS/样式导致的不可见**（例：`.energy-btn` / `.pool-btn` 在 `index.html` 命中 **0**、`.gacha-multi-item` 命中 **0**、`.discard-restore-btn` 命中 **0**）—— 本判据**不**据样式判死；这类只能由「运行时可达性」测试裁定。
- **字符串拼接出的标识符**（动态属性名）—— 静态正则无法覆盖；需运行时探针补充。
- **跨仓库 / 跨进程调用**（本项目不存在）。

### 3.3 体量棘轮合同

**指标**：

- **主指标 = 非空非注释行**（抗「加空行 / 加注释」规避）。
- **辅指标 = 总行**（抗「把代码写成一行」压缩）。
- **第三指标 = 字节数**（抗「用 Unicode 压缩体积」等边角）。
- **棘轮判定 = 三个指标都不得上升**（任一上升即失败）。

**覆盖对象**（不只巨型文件本体，防「新巨型文件」）：

| 对象 | 说明 |
|---|---|
| `static/app.js` | 巨型文件本体，**绝对上限**（拆成 6 个 600 行文件不算数） |
| `server/backend_api.py` | 巨型文件本体，**绝对上限** |
| `static/modules/**/*.js` | owner 单文件上限，防「把 `app.js` 拆成更多 owner 文件」 |
| `static/free-task.js`、`static/bootstrap-first-card.js` | 两个孤儿巨型文件，处置前先冻结当前值（不因处置而放松） |
| `server/blueprints/free_task_bp.py` | 隔离域的观察名单（当前 830 总行） |

**基线存放**：`ci/volume-baseline.json`（**新建**，与 `ci/gate-baseline.json` 并列但语义不同：后者记「失败签名」，前者记「体量上限」）。

**收紧路径（棘轮只许降不许升）**：

| 阶段 | `app.js` 非空非注释行 | `app.js` 总行 | `backend_api.py` 非空非注释行 | `backend_api.py` 总行 | owner 单文件上限 | 触发时机 |
|---|---|---|---|---|---|---|
| **V0（引入期）** | **2924** | **3838** | **2169** | **2586** | 700 | 门禁上线当批 |
| V1 | 2600 | 3400 | 1900 | 2250 | 600 | FE-2 / FE-3 完成后 |
| V2 | 1800 | 2400 | 1200 | 1400 | 600 | FE-4 / FE-5 完成后 |
| V3 | 1200 | 1600 | 800 | 900 | 500 | FE-6 / FE-7 + BE-1 / BE-2 完成后 |
| **V4（目标）** | **≤ 300** | **≤ 400** | **≤ 170** | **≤ 200** | **500** | 全部批次完成 |

> **V0 基线的取值规则（必须统一）**：棘轮基线取 **`origin/main` 的实测值**（`488de8fa`）作为上限，因为门禁跑在「该批次分支合入后的 `main`」上，而不是某个开发分支上。
> 若开发分支的值**大于** `origin/main`（本轮 `backend_api.py` 工作区 2178 > main 2169，+9 行，源于 `2d4dc94`），则 V0 上限取 **max(origin/main, 开工时 main)**，并在 PR 描述中注明该行的来源 commit；**不得**用「工作区值」隐式放宽基线。

**收紧方式**：每批次在 PR 内**显式**更新 `ci/volume-baseline.json`（值只能下降），并在 PR 描述中给出 `git show <sha>:<path>` 取证行。**不接受**「本批次未下降但也未上升」的自动续期。

**CI 接入**：新增独立门禁 id `volume-ratchet`，加入 `scripts/ci/gate_ratchet.js` 的 `GATES` 数组（与其它 7 个并列，走同一条棘轮机制）。

**「体积搬运」漏洞的对策（行数棘轮的天然漏洞 —— 删 A 加 B）**：

| 漏洞 | 对策 | 门禁形态 |
|---|---|---|
| 把 A 域的实现搬到 B 文件，总行不变 | **「职责归属唯一性」门禁**：同一函数名不得同时出现在 `app.js` 与任一 owner；owner 之间不得同名实现 | 新门禁 `responsibility-exclusivity`（复用 §3.2 的同名函数交叉表机制） |
| 把代码压成一行以降低行数 | 同时约束非空非注释行 + 总行 + 字节数 | `volume-ratchet` 三指标 |
| 把实现挪进注释 / 文档字符串 | 非空非注释行已排除 `//` 注释；需补排除块注释 `/* */` 与模板字符串 | `volume-ratchet` 的口径扩展为「剔除行注释 + 块注释 + 模板字符串」 |
| 把实现挪进一个**新**文件 | owner 单文件上限（500 非空非注释行）+ **新增 owner 必须在 `app.entry.js` 声明**（变更可见） | `volume-ratchet` + 装配根声明门禁 |
| **总体量不变但用户问题不解**（把 3838 行拆成 6 个 600 行文件） | **巨型文件本体仍单独棘轮**（`app.js` 必须降到 ≤300），拆文件不算数 | `volume-ratchet` 对 `app.js` / `backend_api.py` 的绝对上限 |

**本判据无法防住的（残余风险，诚实登记）**：

- 把业务实现改写成**配置数据 / 规则表**（如把 100 个 if 分支改成一张 JSON 规则表）⇒ 体量棘轮量的是「行」，量不到「规则条数」。**对策（本期不做）**：增加「业务规则表体积」指标；登记为 §7 的残余风险。
- 把实现挪进**另一个已存在的巨型文件**（如 `app.js` → `backend_api.py`）⇒ 跨语言指标不可比；**对策**：`app.js` 与 `backend_api.py` **各自独立棘轮**，任一方向的搬运都会被另一侧的绝对上限抓到（只有「同时减小两侧」才可能，但两侧目标都是收敛）。

### 3.4 门禁合同：新增 / 修改的门禁各自拦什么、失败集合如何演进

| 门禁 id | 动作 | 拦什么 | 引入期的失败集合 | 演进 |
|---|---|---|---|---|
| `module-imports` | **修改** | ① 规则⑦扩展：顶层 `function X(){}` 声明**必须**在 `src/index.html` 中有对应的 `addEventListener` 绑定（把 174 个顶层函数纳入视野）；② 规则⑧白名单**保持手写常量**，但每条理由须携带可核验的运行时引用证据 | **红**（当前 174 个顶层函数未绑定）⇒ **必须与「inline handler 改写」同批**，否则 CI 一上线即红 | 随 FE-2…FE-7 逐批收敛至 0 |
| `responsibility-exclusivity` | **新增** | 任一函数名不得同时出现在 `app.js` 与任一 `modules/**` 文件；owner 之间不得同名实现 | **红**（当前存在多组同名函数对）⇒ 与迁出批次同步收敛 | 随迁出逐批收敛 |
| `volume-ratchet` | **新增** | 三指标（总行 / 非空非注释行 / 字节）不得超 `ci/volume-baseline.json` 的上限 | **绿**（基线 = 当前实测值） | 每次收紧即更新基线 |
| `app-entry-contract` | **新增** | `app.entry.js` 必须声明 `MODULE_CONTRACTS` 与 `APP_SCOPED_MODULES`；两者必须与 `modules/` 目录一致；已装配 owner 数 = 声明数 | **红**（当前无声明）⇒ 修复后绿 | 与既有 27 个失败测试的期望**一致** |
| `dom-id-integrity` | **新增** | `static/app.js` 与 `static/modules/**` 中所有**顶层** `document.getElementById(X).` 直接解引用的 X，必须存在于 `src/index.html`；且 X 不得在运行时被 `createElement` 生成（避免误报） | **红**（当前 31 处顶层解引用中 `gachaMultiBtn` 在 `origin/main` 不存在）⇒ 必须与删除多抽段同批 | 与 FE-2 同批转绿 |
| `frontend-boot-smoke` | **新增（接入 CI）** | 直接跑首屏冒烟脚本（5 条断言），退出码非 0 即红 | **绿**（FE-0 首跑实测 **5/5 PASS**；用只读静态服务器 + `/api/*` 合成 mock，**不启动生产服务、不占生产端口、不碰生产 DB**） | 已接入 CI job `frontend-boot-smoke`；断言语义不变 |
| `behavior-subset` | **新增（接入 CI）** | 关键域 9 个特征测试文件的失败集合必须 ⊆ `ci/behavior-baseline.json`（棘轮）：**出现基线之外的新失败即红**；失败集合缩小则绿并提示收紧基线 | **红但已被棘轮吸收**（FE-0 开工前实测 **117 条已知失败**，其中含 1 条真实 flaky —— `test_hide_today_false_leaves_the_card_drawable`，根因是 `available_port()` 的端口竞态；基线用 **3 轮并集**生成以吸收偶发失败） | 随 FE-2 / FE-5 / BE 批次逐批收紧至 0 |
| `behavior-test-names` | **新增（逐测试名 diff）** | `tests/characterize/_baseline/behavior-test-names.txt` 记录关键域**测试名全集**（FE-0 实测 **208** 个）⇒ 判定「测试被悄悄删除 / 新增」 | **绿**（FE-0 首跑已冻结） | 随关键域测试演进逐批更新 |
| `pytest-collection` | **保持** | 收集错误基线 1 条 | 不变 | 不变 |
| `css-architecture` / `layout-utility-conflicts` / `schema-consistency` / `p0-cleanup` / `gacha-golden` | **保持** | 不变 | 不变 | 不变 |

**门禁与 Python 镜像测试的等价性（历史教训：曾不等价 —— `test_whitelist_entries_all_still_exist` 与 JS 门禁口径不等价，导致同一条规则两侧给出相反结论）**：

`tests/characterize/test_module_boundary_contract.py` 是 `scripts/check_module_imports.js` 的 Python 镜像。

- **每个新增门禁必须同时有 JS 实现与 Python 镜像测试**；
- 两侧口径**必须由同一份数据驱动** ⇒ 新建 `ci/architecture-contracts.json` 作为单一权威清单，JS 与 Python 都读它；
- CI 中已有 `.cursor/infra-tests/redline-guard/consistency_probe.js` 的「一致性探针」做法可复用（读 CI 正则直接比对）⇒ 应新增同类探针校验 JS 门禁与 Python 镜像的一致性。

---

## 4. 执行批次（本轮只设计、不执行）

> ⚠️ **本节是「方向设计」的一部分，属于本轮必须产出**；但本轮**不执行任何批次** —— 那是后续批次的事，不是本轮的第二阶段。每个批次开工前需单独授权。

### 4.1 批次总览与依赖图

```mermaid
graph TD
    FE0["FE-0 回归防护 + 装配根契约"]
    FE1["FE-1 体量棘轮 + 责任唯一性门禁"]
    FE2["FE-2 gacha 域唯一实现"]
    FE3["FE-3 free-card 域唯一实现"]
    FE4["FE-4 tasks/index 域唯一实现"]
    FE5["FE-5 计时 Dock/面板编排归位"]
    FE6["FE-6 七个真 facade 收敛 + inline handler 改写"]
    FE7["FE-7 app.js 收敛为装配胶水"]
    FE8["FE-8 孤儿静态文件处置"]
    BE1["BE-1 /api/health + gacha 路由组归位"]
    BE2["BE-2 knowledge 域归位"]
    BE3["BE-3 tags/schedule/state 路由组归位"]
    BE4["BE-4 feedback/timer/assessment 路由组归位"]
    BE5["BE-5 任务 CRUD/依赖下沉 repositories"]
    BE6["BE-6 模型类/启动装配下沉"]
    BE7["BE-7 free_task 直连 DB 裁决"]
    BE8["BE-8 legacy 兼容面退役"]

    FE0 --> FE1
    FE1 --> FE2
    FE1 --> FE3
    FE1 --> FE4
    FE1 --> FE5
    FE2 --> FE6
    FE3 --> FE6
    FE4 --> FE6
    FE5 --> FE6
    FE6 --> FE7
    FE0 --> BE1
    BE1 --> BE2
    BE2 --> BE3
    BE3 --> BE4
    BE4 --> BE5
    BE5 --> BE6
    BE6 --> BE7
    BE1 --> BE8
```

### 4.2 硬前置（每个批次开工前必须满足）

| # | 前置 | 机械判据 |
|---|---|---|
| **P-1** | **独立 git worktree** | `git worktree list` 显示本批次有独立条目，路径在 `D:\tmp\` 或仓库同级，**不得**嵌套在仓库内 |
| **P-2** | **基于的 ref 已声明** | 分支从 `origin/main`（或用户指定的 ref）切出，并在 PR 描述中写明 base sha |
| **P-3** | **红线零触碰** | `git diff --name-only <base> <head>` 不含任何 §8.2 清单中的路径；CI 的 `redline-scan` 绿 |
| **P-4** | **装配根已声明** | `app.entry.js` 含 `MODULE_CONTRACTS` 与 `APP_SCOPED_MODULES`（FE-0 之后恒成立） |
| **P-5** | **行为基线可跑** | 首屏冒烟脚本在本批次前为 5/5 PASS，且本批次后仍为 5/5 PASS |
| **P-6** | **体量不退化** | 本批次结束时 `ci/volume-baseline.json` 的对应上限**下降或持平**，不得上升 |
| **P-7** | **判据可复核** | 本批次删除的任何代码段，都必须能引用 §3.2 的 S1–S6 六步判据并给出机械取证 |

### 4.3 前端批次清单

#### FE-0 · 回归防护 + 装配根契约（**必须最先执行**）—— ✅ **已执行（2026-12-03）**

| 项 | 内容 |
|---|---|
| 目标 | ① 让 `app.entry.js` 声明 `MODULE_CONTRACTS` / `APP_SCOPED_MODULES`；② 把首屏冒烟脚本接入 CI；③ 把关键域特征测试接入 CI（棘轮 + 逐测试名 diff 基线）；④ 补齐 #94 残留子症状 `#tfCardType` 控件；⑤ 修正 `app.entry.js` 中「sleep owner 792 行」的错误注释（实为 167 总行；792 是 `gacha/index.js` 在 `origin/main` 上的总行） |
| 逻辑范围 | 装配根契约 + CI 行为门禁接入 + 契约四件套断言重锚。**不改任何业务逻辑** |
| write_scope（**18 个具体文件**，见 §7.5.3 例外清单） | `static/app.entry.js`<br>`static/modules/tasks/index.js`<br>`static/modules/gacha/index.js`<br>`src/index.html`<br>`tests/characterize/test_module_boundary_contract.py`<br>`tests/characterize/test_module_lifecycle_contract.py`<br>`tests/characterize/test_frontend_module_contract.py`<br>`tests/characterize/test_timer_single_source_contract.py`<br>`tests/characterize/test_gacha_frontend_multidraw_contract.py`<br>`scripts/verify_frontend_boot.js`<br>`scripts/ci/behavior_ratchet.js`（新）<br>`ci/behavior-baseline.json`（新）<br>`tests/characterize/_baseline/behavior-test-names.txt`（新）<br>`docs/AR03_DEEP_REFACTOR_STRATEGY_20261129.md`（本文件）<br>`.github/workflows/ci.yml` |
| 验收判据 | ① 契约四件套由 **27 failed** 变为 **0 failed / 0 error**（断言重锚为当前架构的等价不变式，见 §7.5.6）；② 首屏冒烟脚本 → **5/5 PASS**（已实测）；③ CI 新增 job `frontend-boot-smoke` 与 `behavior-subset` 且为绿；④ `ci/behavior-baseline.json` 与 `tests/characterize/_baseline/behavior-test-names.txt` 入库 |
| 停止条件 | 修 27 个失败测试时发现必须改 `app.js` 业务逻辑才能通过 ⇒ **停下报告**（说明装配根声明不足，需扩大范围） |
| 备注 | `static/modules/gacha/index.js` 在本批只做「被 `APP_SCOPED_MODULES` 声明后不再被规则①要求 registry 契约」的适配，**不接线业务**；同时修复其 `origin/main` 上的 ESM 链接期失败（`renderMultiResults` / `playCardFlyAnimation` 无导出） |

#### FE-1 · 体量棘轮 + 责任唯一性 + DOM 完整性门禁

| 项 | 内容 |
|---|---|
| 目标 | 新增 `volume-ratchet` / `responsibility-exclusivity` / `dom-id-integrity` / `app-entry-contract` 四个门禁并接入棘轮；建立 `ci/volume-baseline.json` 与 `ci/architecture-contracts.json`；扩展 `check_module_imports.js` 规则⑦/⑧ |
| 逻辑范围 | 只加门禁与基线，**不改业务** |
| write_scope（**8 个具体文件**） | `scripts/check_volume_ratchet.js`（新）<br>`scripts/check_responsibility_exclusivity.js`（新）<br>`scripts/check_dom_id_integrity.js`（新）<br>`ci/volume-baseline.json`（新）<br>`ci/architecture-contracts.json`（新）<br>`scripts/ci/gate_ratchet.js`<br>`ci/gate-baseline.json`<br>`scripts/check_module_imports.js` |
| 验收判据 | ① `node scripts/ci/gate_ratchet.js --check` 通过（新增门禁的已知失败已记入 `ci/gate-baseline.json`）；② `scripts/check_volume_ratchet.js` 对 `app.js` 报出当前基线值；③ **负向验证**：人为把 `app.js` 复制 +10 行后该门禁**必须失败**；④ 新增门禁与 Python 镜像测试的口径由 `ci/architecture-contracts.json` 单一驱动 |
| 停止条件 | 新门禁在 CI 上无法稳定产出失败签名（如签名含时间戳 / 临时路径 / 端口）⇒ 停下报告（棘轮要求签名稳定） |
| ⚠️ 需用户裁决 | `dom-id-integrity` 与 `app-entry-contract` 引入期即红（当前各有 1 处 / 2 处失败）⇒ 须与 FE-2 / FE-0 同批或先行合入。**取舍见 §7 D-A** |

#### FE-2 · gacha 域唯一实现（**最大批次**）

| 项 | 内容 |
|---|---|
| 目标 | `static/app.js` 的抽卡实现（L160–308、L539–597、L844–936、L937–1191 的真死段、L2359–2470、L2605–2815 中的抽卡部分）**整体迁出并删除**；`gacha/index.js` 成为唯一实现并被**静态 import** |
| 前置 | FE-1 完成；抽卡关键行为（抽卡 → 渲染 → 换卡 → 关怀抽卡 → 弃牌 → 恢复）的**行为特征测试已补**（§5.2 B-3） |
| write_scope（**8 个具体文件**） | `static/app.js`<br>`static/app.entry.js`<br>`static/modules/gacha/index.js`<br>`static/modules/gacha/presentation.js`<br>`static/modules/gacha/card-renderer.js`（新，承载 `renderDrawnCard`/`playCardFlyAnimation`）<br>`tests/characterize/test_gacha_frontend_a11y.py`<br>`tests/characterize/test_gacha_frontend_multidraw_contract.py`<br>`tests/characterize/test_gacha_replace_no_repeat.py` |
| 验收判据 | ① `app.js` 非空非注释行 ≤ 2600（V1 上限）；② `responsibility-exclusivity` 中 gacha 相关失败归零；③ 首屏冒烟 5/5 PASS；④ 抽卡 / 换卡 / 关怀抽卡三条流程的测试全绿；⑤ `dom-id-integrity` 转绿 |
| 停止条件 | 出现「owner 与 classic 行为不等价」且无法在一个批次内裁定 ⇒ 停下报告（**不得**保留双份实现） |
| 风险 | **高**（抽卡是主链路）。缓解见 §6.2 H-1 / H-2 / H-7 |

#### FE-3 · free-card 域唯一实现 —— ❌ **已取消（#122 裁决 D-B），范围并入 FE-2**

> **裁决（#122 / D-B，2026-12-03）**：**FE-3 取消**，其范围**并入 FE-2**；
> `free-card/index.js` **必须拆分**为 `accept.js` + `end.js` + `policy.js`（3 文件）。
> Issue **#109 随之关闭为 not planned**。
> 下表原文保留作为历史记录，写入 FE-2 时以 §7.5.2 的裁决结论为准。

| 项 | 内容 |
|---|---|
| 目标 | `static/app.js` L1344–L2027（684 行）整体迁出并删除；`free-card/index.js` 唯一实现 |
| write_scope（基础 **6 个具体文件**） | `static/app.js`<br>`static/app.entry.js`<br>`static/modules/free-card/index.js`<br>`tests/characterize/test_free_card_acceptance_contract.py`<br>`tests/characterize/test_free_card_gacha_contract.py`<br>`tests/characterize/test_free_card_care_draw_contract.py` |
| write_scope（**含 D-B 拆分后 = 9 个具体文件 ⇒ 超上限**） | 上述 6 个 + `static/modules/free-card/accept.js`（新）<br>+ `static/modules/free-card/end.js`（新）<br>+ `static/modules/free-card/policy.js`（新） |
| 验收判据 | ① `app.js` 非空非注释行 ≤ 2200；② free-card 三个契约测试文件全绿；③ `responsibility-exclusivity` 中 free-card 失败归零；④ `static/modules/free-card/**` 每个文件非空非注释行 ≤ 500（owner 单文件上限；当前 `index.js` = 776 ⇒ **必然需要拆分**） |
| 停止条件 | 同 FE-2；**另**：若 D-B 未获用户批准，则本批迁出后 `free-card/index.js` 会破 500 行上限 ⇒ **停下报告**，不得制造新的巨型文件 |
| ⚠️ 需用户裁决 | **D-B**（见 §7.3）—— **已裁决**：拆分 + FE-3 并入 FE-2 |

#### FE-4 · tasks/index 域唯一实现

| 项 | 内容 |
|---|---|
| 目标 | `static/app.js` L2839–L3088 的任务状态（`allTasks`/`allTags`/`selectedTagFilter`）与渲染迁出到 `tasks/index.js`；兑现 P3-B 的「只读实时 getter」 |
| write_scope（**7 个具体文件**） | `static/app.js`<br>`static/app.entry.js`<br>`static/modules/tasks/index.js`<br>`static/modules/tasks/presentation.js`<br>`tests/characterize/test_stage2_tasks_domain.py`<br>`tests/characterize/test_task_lifecycle_owner.py`<br>`tests/characterize/test_task_discard_restore_owner.py` |
| 验收判据 | ① `app.js` 非空非注释行 ≤ 2000；② `window.allTasks` 变为只读 getter（可机械断言：赋值抛错或被门禁拦）；③ `responsibility-exclusivity` 中 tasks 失败归零 |
| 停止条件 | 若 `window.allTasks` 的可写语义被其它模块依赖（实测 grep）⇒ 停下报告 |

#### FE-5 · 计时 Dock / 面板编排归位

| 项 | 内容 |
|---|---|
| 目标 | `static/app.js` L598–843（246）、L2028–2171（144）、L3634–3790（157）合计约 **547 行**编排迁入 `timer/index.js` + `timer/presentation.js` |
| write_scope（**8 个具体文件**） | `static/app.js`<br>`static/app.entry.js`<br>`static/modules/timer/index.js`<br>`static/modules/timer/presentation.js`<br>`static/shared/timer.js`<br>`tests/characterize/test_timer_single_source_contract.py`<br>`tests/characterize/test_module_lifecycle_contract.py`<br>`tests/characterize/test_task_feedback_care_owner.py` |
| 验收判据 | ① `app.js` 非空非注释行 ≤ 1500；② `test_timer_single_source_contract.py` 全绿（当前该文件 24 个测试**整体 ERROR**，起点为红）；③ 计时 Dock 在页面切换后仍运行（app-scoped 语义不破）；④ Issue #97 的 `paused_seconds` 漏算**未被顺手改动**（改动前须先取得用户授权） |
| 停止条件 | 计时会话语义在迁移中出现不一致 ⇒ 停下报告并链接 #97 |

#### FE-6 · 七个真 facade 收敛 + inline handler 改写

| 项 | 内容 |
|---|---|
| 目标 | 删除 `static/app.js` 中 schedule / knowledge / config / prompts / agent-readonly / state-assessment / gacha-presentation 的 7 组纯 facade（合计约 **473 行**），并把 `src/index.html` inline handler 需要的 **20 个业务名** 全部改写为 `addEventListener` 事件绑定 / 直接调用 owner 公开接口（**不建声明式绑定表**） |
| write_scope（**8 个具体文件**） | `static/app.js`<br>`static/app.entry.js`<br>`src/index.html`<br>`static/modules/schedule/index.js`<br>`static/modules/knowledge/index.js`<br>`static/modules/config/index.js`<br>`static/modules/prompts/index.js`<br>`static/modules/agent-readonly/index.js` |
| 验收判据 | ① `app.js` 非空非注释行 ≤ 600（方案 F2 的中间态）；② `src/index.html` 的 **20 个 inline 业务名全部**能在 `src/index.html` 中找到对应的 `addEventListener` 绑定；③ `check_module_imports.js` 规则⑦/⑧ 改造后退出码 0 |
| 停止条件 | 某 inline handler 依赖的函数在 owner 中**没有对应能力** ⇒ 停下报告（不允许保留 classic 侧兜底） |
| ⚠️ 需用户裁决 | **D-C**（见 §7.3）：`state-assessment/index.js` 与 `gacha/presentation.js` 的调整若必须并入本批，则 write_scope 达 **10 个文件 > 8**。**已裁决（#122）**：**破 8 文件上限**，FE-6 write_scope = **10**，记为**临时例外**（例外清单见 §8）。三个选项：① 收缩本批为 5 个域，后两个顺延至 FE-7；② 破 8 文件上限；③ 拆成 FE-6a…FE-6c。**本文件立场：②**（原立场 ① 已被 #122 裁决推翻） |

#### FE-7 · `app.js` 收敛为装配胶水（最终形态）

| 项 | 内容 |
|---|---|
| 目标 | `app.js` 只保留：① `window.onerror`；② 5 个 `SAL.core.*` 委托 facade；③ 顶部健康检查。**业务实现 0 留存** |
| write_scope（**5 个具体文件**） | `static/app.js`<br>`static/app.entry.js`<br>`src/index.html`<br>`ci/volume-baseline.json`<br>`scripts/check_module_imports.js` |
| 验收判据 | ① `app.js` 非空非注释行 **≤ 300** 且总行 **≤ 400**；② `app.js` 内 0 个业务函数声明（可由 `responsibility-exclusivity` 与新增的「顶层业务函数数 = 0」断言验证）；③ 首屏冒烟 5/5 PASS；④ E2E 全绿 |
| 停止条件 | `app.js` 残留任何业务实现 ⇒ 批次不通过，**不得**通过「登记白名单」方式放行 |

#### FE-8 · 孤儿静态文件处置

| 项 | 内容 |
|---|---|
| 目标 | 处置 `static/free-task.js`（961 总行）、`static/bootstrap-first-card.js`（577 总行）、`static/test.js`：查明来源后**删除或归档**，**不得**接入（理由见 §2.5 R-9） |
| write_scope（**3 个具体文件**） | `static/free-task.js`<br>`static/bootstrap-first-card.js`<br>`static/test.js` |
| 验收判据 | ① 三个文件从 `static/` 下消失或移入 `_archive/**`（**移入 `_archive` 需用户批准**，因为 `_archive` 内含红线类文件）；② `ci/volume-baseline.json` 中对应条目移除；③ 无任何运行时引用残留 |
| 停止条件 | 若某文件承载**未被别处记录的真实功能** ⇒ 停下报告，交由用户决定「接入」还是「归档」 |
| ⚠️ 需用户裁决 | **D-E**（见 §7.3） |

### 4.4 后端批次清单

#### BE-1 · `/api/health` 归位 + gacha 路由组归位

| 项 | 内容 |
|---|---|
| 目标 | ① `GET /api/health` 落到 blueprint（建议 `index_bp.py`，属需裁决项）；② 删除 `backend_api.py` 中 6 条 gacha 路由（L1216/L1225/L1250/L2064/L2089/L2113）；③ 删除 `backend_api.py` 中 gacha 权重算法（L913–1135）与弃牌相关（L1136–1202） |
| write_scope（**8 个具体文件**） | `server/backend_api.py`<br>`server/blueprints/index_bp.py`<br>`server/blueprints/gacha_bp.py`<br>`server/services/gacha.py`<br>`server/repositories/gacha_repo.py`<br>`server/repositories/discard_repo.py`<br>`tests/characterize/test_health_contract.py`<br>`tests/characterize/test_golden_http_snapshot.py` |
| 验收判据 | ① `backend_api.py` 非空非注释行 ≤ 1900（V1 上限）；② `scripts/route_inventory.py` 的 shadowed 路由数下降；③ `test_legacy_route_full_parity.py` 全绿（两个入口路由集仍一致） |
| 停止条件 | legacy 入口与 factory 入口的路由集出现差异 ⇒ 停下报告 |

#### BE-2 · knowledge 域归位

| 项 | 内容 |
|---|---|
| 目标 | 删除 `backend_api.py` 中 9 条 knowledge 路由 + L1361–1540 的知识库图谱构建（181 行）；确保 `point-detail` 只有 blueprint 一份 |
| write_scope（**6 个具体文件**） | `server/backend_api.py`<br>`server/blueprints/knowledge_bp.py`<br>`server/services/knowledge.py`<br>`server/repositories/note_index_repo.py`<br>`server/repositories/vault_repo.py`<br>`tests/characterize/test_stage4_domains.py` |
| 验收判据 | ① `backend_api.py` 非空非注释行 ≤ 1600；② knowledge 域在 `backend_api.py` 中 0 条路由；③ `test_legacy_route_full_parity.py` 全绿 |
| 停止条件 | 知识库路径解析在两处实现的行为不一致（`server/services/knowledge.py` 405 行 vs legacy 181 行，可能有差异）⇒ 停下报告，先补行为特征测试 |

#### BE-3 · tags / schedule / state 路由组归位

| 项 | 内容 |
|---|---|
| 目标 | 删除 `backend_api.py` 中 4 条 tags + 8 条 schedule + 6 条 state 路由 |
| write_scope（**7 个具体文件**） | `server/backend_api.py`<br>`server/blueprints/tags_bp.py`<br>`server/blueprints/schedule_bp.py`<br>`server/blueprints/state_bp.py`<br>`server/services/tags.py`<br>`server/services/schedule.py`<br>`tests/characterize/test_stage4_domains.py` |
| 验收判据 | ① `backend_api.py` 非空非注释行 ≤ 1300；② 三域路由在 legacy 侧归零；③ parity 测试全绿 |
| 停止条件 | 同 BE-1 |

#### BE-4 · feedback / timer / assessment / agent-policy / index 路由组归位

| 项 | 内容 |
|---|---|
| 目标 | 删除 `backend_api.py` 中 3 条 feedback + 5 条 timer + 5 条 assessment + 1 条 agent-policy + 1 条 index + 1 条 free-card/suggestion 路由（合计 **16** 条） |
| write_scope（**7 个具体文件**） | `server/backend_api.py`<br>`server/blueprints/feedback_bp.py`<br>`server/blueprints/timer_bp.py`<br>`server/blueprints/state_bp.py`<br>`server/blueprints/agent_policy_bp.py`<br>`server/blueprints/index_bp.py`<br>`server/blueprints/gacha_bp.py` |
| 验收判据 | ① `backend_api.py` 非空非注释行 ≤ 1000；② legacy 侧仅剩 0 条路由（`/api/health` 已在 BE-1 迁出）；③ parity 测试全绿 |
| 停止条件 | 同 BE-1 |

#### BE-5 · 任务 CRUD / 依赖机制下沉 repositories

| 项 | 内容 |
|---|---|
| 目标 | 删除 `backend_api.py` 中 L397–545、L546–692、L788–912（合计约 **318 行**）的任务 CRUD 与依赖机制实现，统一到 `server/repositories/task_repo.py` + `server/services/tasks.py` |
| write_scope（**7 个具体文件**） | `server/backend_api.py`<br>`server/repositories/task_repo.py`<br>`server/services/tasks.py`<br>`server/repositories/tags_repo.py`<br>`server/blueprints/tasks_bp.py`<br>`tests/characterize/test_stage2_tasks_domain.py`<br>`tests/characterize/test_task_delete_500_diagnostic.py` |
| 验收判据 | ① `backend_api.py` 非空非注释行 ≤ 700；② `task_repo.py` 非空非注释行 ≤ 900（不得成为新巨型文件）；③ `test_task_delete_500_diagnostic.py` 全绿（与 Issue #95 同源） |
| 停止条件 | 任务删除的 500 缺陷（Issue #95）在迁移中出现行为变化 ⇒ **停下报告并链接 #95，不得顺手改行为** |

#### BE-6 · 模型类 / 启动装配下沉

| 项 | 内容 |
|---|---|
| 目标 | ① 5 个枚举 + `class Task`(177) + 3 个抽卡数据类(48) 迁到 `server/domain/models.py`；② `load_config` 委托 `server/app/config.py`；③ `__main__` 启动块迁到 `server/app/bootstrap.py`；④ **10 个转发壳**（8 个 `ensure_*` + `insert_task_feedback_event` + `migrate_legacy_schedule_tables`）删除 |
| write_scope（**8 个具体文件**） | `server/backend_api.py`<br>`server/domain/models.py`<br>`server/app/config.py`<br>`server/app/bootstrap.py`<br>`server/app/extensions.py`<br>`server/schema/__init__.py`<br>`tests/characterize/test_factory_bootstrap.py`<br>`tests/characterize/test_launch_chain.py` |
| 验收判据 | ① `backend_api.py` 非空非注释行 **≤ 170** 且总行 **≤ 200**；② `backend_api.py` 中 **0 处 `.execute(`、0 条 `@app.route`、0 个 `CREATE TABLE`、0 个转发壳**；③ `test_launch_chain.py` 全绿（启动链文档口径一致） |
| 停止条件 | `python server/backend_api.py` 作为「开发直启」方式（`AGENTS.md` 明列）被破坏 ⇒ 停下报告（可保留一个 ≤200 行的转发壳，但必须与用户确认） |
| ⚠️ 需用户裁决 | **D-D**（见 §7.3） |

#### BE-7 · free_task 直连 DB 的裁决与下沉

| 项 | 内容 |
|---|---|
| 目标 | 处置 `server/services/free_task_events.py`（自带 store，`sqlite3.connect` @ L280）、`free_task_session_ownership.py`（强制依赖注入连接 @ L198/L206）、`free_task_adapter_ab_opus.py`（声明绝不 connect @ L20）三者的 DML 边界；把 DML 下沉到 `server/repositories/` |
| write_scope（**6 个具体文件**） | `server/services/free_task_events.py`<br>`server/services/free_task_session_ownership.py`<br>`server/services/free_task_adapter_ab_opus.py`<br>`server/repositories/free_task_repo.py`（新）<br>`tests/characterize/test_free_task_events.py`<br>`tests/characterize/test_free_task_session_ownership.py` |
| 验收判据 | ① `server/services/**` 中 0 处 `sqlite3.connect`；② free_task 相关测试全绿；③ `free_task_bp.py`（830 总行）纳入 `volume-ratchet` 观察名单 |
| 停止条件 | 若该域的「自带 store」是刻意的安全边界（fail-closed 角色标记）⇒ **停下报告，交用户裁决**，不得机械下沉 |
| ⚠️ 需用户裁决 | **D-F**（见 §7.3） |

#### BE-8 · legacy 兼容面清点与退役

| 项 | 内容 |
|---|---|
| 目标 | 清点 `server/app/legacy_compat.py`（已是墓碑：`RETIRED = True` / `EXACT_ROUTES = set()` / `PREFIX_ROUTES = ()` / `register_legacy_compat()` 返回 0）与 `scripts/launch_server.py` 的 legacy 模式；确认 BE-6 完成后 legacy 入口（≤200 行壳）是否仍需保留，并据此**要么**删除 legacy 分支，**要么**固化为「仅转发 `create_app()` 的启动壳」 |
| write_scope（**5 个具体文件**） | `server/app/legacy_compat.py`<br>`server/backend_api.py`<br>`scripts/launch_server.py`<br>`tests/characterize/test_legacy_route_full_parity.py`<br>`scripts/route_inventory.py` |
| 验收判据 | ① `server/app/legacy_compat.py` 保持 `RETIRED = True` 且 `register_legacy_compat()` 返回 0（**不复活**）；② `test_legacy_route_full_parity.py` 全绿（或在 legacy 入口删除后被**显式改写为「factory 单入口」断言**并记入 PR 描述）；③ `scripts/route_inventory.py` 的 shadowed 路由数 = 0、legacy 独有路由数 = 0 |
| 停止条件 | 删除 legacy 入口会破坏 `scripts/启动学习工具.bat` → `start_web_safe.bat` → `launch_server.py` → `backend_api.py` 的启动链（`AGENTS.md` 的 `LT_RUNTIME_CWD_V1` 契约）⇒ **停下报告**，改为「保留 ≤200 行转发壳」并交用户确认 |

### 4.5 不可并行的批次对（共享同一关键资源）

| 批次对 | 共享资源 | 为何不可并行 |
|---|---|---|
| FE-2 ↔ FE-3 ↔ FE-4 ↔ FE-5 | **`static/app.js`**（同一巨型文件）+ **`static/app.entry.js`**（同一装配根） | 并行改同一文件 ⇒ 必然冲突；且 `app.entry.js` 是唯一装配根，两个批次同时改它 ⇒ 装配顺序错乱 |
| FE-0 ↔ FE-1 ↔ FE-6 ↔ FE-7 | **`static/app.entry.js`** + **`.github/workflows/ci.yml`** + **`scripts/check_module_imports.js`** | 同上 |
| FE-6 ↔ FE-7 | **`static/app.js`** + **`src/index.html`** | 同上 |
| FE-1 ↔ 任何其它 FE 批次 | **`scripts/ci/gate_ratchet.js`** + **`ci/gate-baseline.json`** | 棘轮基线是**全局共享**的单一文件；两个批次同时改基线 ⇒ 收紧量丢失 |
| BE-1 ↔ BE-2 ↔ BE-3 ↔ BE-4 | **`server/backend_api.py`**（同一巨型文件） | 同上 |
| BE-1 ↔ BE-7 | **`server/app/bootstrap.py`** + **`server/app/config.py`** | 启动装配链唯一 |
| BE-5 ↔ BE-6 | **`server/repositories/task_repo.py`** + **`server/services/tasks.py`** | 同一批 DML 落点 |
| **任意 FE ↔ 任意 BE** | `ci/volume-baseline.json` | 文件本身不同，但两者都会更新同一份基线 ⇒ **实际不可并行**，除非先合入其中一个 |
| FE-* ↔ BE-* | `.github/workflows/ci.yml`（仅 FE-0 / FE-1 改） | 仅当 BE 批次不改 CI 时可并行 |

### 4.6 每批的通用停止条件（超出即停并报告）

1. 出现**首屏崩溃**（首屏冒烟的 `pageerror` / `console.error` 非 0）⇒ 立即停。
2. 出现**新的**行为特征测试失败（超出 §0.11 冻结基线）⇒ 停。
3. 需要修改 §8.2 红线清单中的任何路径 ⇒ 立即停。
4. 需要修改本批次 `write_scope` 之外的文件 ⇒ 停并申请扩范围（**不得**自行扩写）。
5. 发现 owner 与 classic 侧行为**无法裁定**（差异各有道理）⇒ 停并交用户裁决。
6. 批次结束时 `app.js` / `backend_api.py` 行数**未下降**且未迁出任何业务 ⇒ 停（该批次等于没做事）。

---

## 5. 验收判据（机械可验）

> 每条判据给出**跑什么**、**期望输出**。**禁止**「大幅提升」「基本完成」「显著改善」这类不可检验表述。

### 5.1 数量型判据

| # | 判据 | 起点（`origin/main`） | 终点 | 怎么跑 | 产出物 |
|---|---|---|---|---|---|
| **Q-1** | `static/app.js` 非空非注释行 | **2924** | **≤ 300** | `node scripts/check_volume_ratchet.js` + `ci/volume-baseline.json` | 门禁输出 |
| **Q-2** | `static/app.js` 总行 | **3838** | **≤ 400** | 同上 | 同上 |
| **Q-3** | `server/backend_api.py` 非空非注释行 | **2169** | **≤ 170** | 同上 | 同上 |
| **Q-4** | `server/backend_api.py` 总行 | **2586** | **≤ 200** | 同上 | 同上 |
| **Q-5** | `backend_api.py` 中 `@app.route` 数 | **50** | **0** | `git grep -c "@app\.route" -- server/backend_api.py` | 命令输出 |
| **Q-6** | `backend_api.py` 中 `.execute(` 数 | **76** | **0** | `git grep -c "\.execute(" -- server/backend_api.py` | 命令输出 |
| **Q-7** | `backend_api.py` 中 `CREATE TABLE`/`CREATE INDEX`/`ALTER TABLE` 数 | **0** | **0**（保持） | `git grep -cE "CREATE (TABLE|INDEX)|ALTER TABLE" -- server/backend_api.py` | 命令输出 |
| **Q-8** | `backend_api.py` 中 schema/DML 转发壳数 | **10** | **0** | `git grep -cE "^def (ensure_\|_ensure_\|insert_task_feedback_event\|migrate_legacy_schedule_tables)" -- server/backend_api.py` | 命令输出 |
| **Q-9** | `backend_api.py` 中模型类/枚举数 | **9** | **0** | `git grep -cE "^class " -- server/backend_api.py` | 命令输出 |
| **Q-10** | `app.js` 中与 owner 同名的函数对数 | 多组（§1.1 各 R 段） | **0** | `node scripts/check_responsibility_exclusivity.js` | 门禁输出 |
| **Q-11** | `app.js` 中顶层业务函数声明数（非 facade / 非胶水） | **174** | **0** | 新增断言（`scripts/check_module_imports.js` 规则⑦扩展） | 门禁输出 |
| **Q-12** | 已装配 owner 数（`app.entry.js` **静态** import） | **2**（`origin/main`） | **11** | `git grep -c "^import" -- static/app.entry.js` + `MODULE_CONTRACTS` 声明 | 门禁输出 |
| **Q-13** | 生产路由总数（blueprint） | 78 对 | **79 对**（+1 = `/api/health`） | `python scripts/route_inventory.py` + `app.url_map` 比对 | JSON |
| **Q-14** | owner 单文件非空非注释行上限 | 无约束 | **≤ 500** | `node scripts/check_volume_ratchet.js` | 门禁输出 |
| **Q-15** | `static/modules/**` 中零接入 owner 数 | **4**（`origin/main`） | **0** | `app.entry.js` 静态 import 集 ∩ `modules/` 目录集 | 门禁输出 |
| **Q-16** | `app.js` 顶层 `document.getElementById(X).` 中 X 不在 `index.html` 的处数 | **1**（L942） | **0** | `node scripts/check_dom_id_integrity.js` | 门禁输出 |
| **Q-17** | `app.js` 全文 `getElementById` id 中不在 `index.html` 的个数 | **8** | **0** | `git grep -oE "getElementById\('[^']+'\)" -- static/app.js` 与 `index.html` 的 id 集合求差 | 命令输出 |
| **Q-18** | `static/core/**` 中零使用的文件数 | **5**（registry/router/state/constants/event-bus） | **0** | `git grep` 逐文件符号检索 | 命令输出 |

### 5.2 行为型判据

| # | 判据 | 怎么跑 | 期望 |
|---|---|---|---|
| **B-1** | **首屏无未捕获异常** | 首屏冒烟脚本（`scripts/verify_frontend_boot.js`） | 5/5 PASS（pageerror = 0、console.error = 0、`#taskGrid` 有内容、`#statDraws` ≠ 0、点击 `#gachaBtn` 后 `.drawn-card` ≥ 1）。**注**：本轮**未实测**（触 C6：需启动服务、占 5000 端口），实际期望值由 FE-0 首跑确定 |
| **B-2** | **首屏行为门禁在 CI 中生效** | CI job `frontend-boot-smoke` | 绿；任一断言失败即红 |
| **B-3** | **抽卡主链路**（抽卡 → 渲染卡牌 → 换卡 → 关怀抽卡 → 弃牌 → 恢复） | `tests/characterize/test_gacha_*.py` + `tests/e2e/gacha-multidraw-safe.spec.js` | 全绿，且**每个行为断言在迁移前先写成 RED**（§5.4） |
| **B-4** | **任务生命周期**（开始 → 完成 → 反馈 → 关怀 → 跳过 / 拒绝 → 弃牌 → 恢复） | `test_task_lifecycle_owner.py` / `test_task_feedback_care_owner.py` / `test_task_skip_refuse_owner.py` / `test_task_discard_restore_owner.py` | 全绿 |
| **B-5** | **计时**（开始 → 暂停 → 恢复 → 结束 → 结果写反馈） | `test_timer_single_source_contract.py`（24 个测试） | 全绿（当前该文件 **整体处于 ERROR 态**，起点为红） |
| **B-6** | **自由卡**（接受 → 计时 → 结束反馈） | `test_free_card_acceptance_contract.py` / `test_free_card_gacha_contract.py` / `test_free_card_care_draw_contract.py` | 全绿 |
| **B-7** | **睡眠**（面板加载 → 保存 → 7 日能量表） | `test_stage4_domains.py` 中的 sleep 断言 + 首屏冒烟 | 全绿 |
| **B-8** | **HTTP 契约**（两入口路由集一致 + golden 快照） | `test_legacy_route_full_parity.py` / `test_golden_http_snapshot.py` / `test_http_characterization.py` | 全绿 |
| **B-9** | **Schema 幂等** | `python scripts/check_schema_consistency.py` | exit 0（基线已是 0） |
| **B-10** | **计时器 app-scoped 语义**（切页不停摆） | `test_module_lifecycle_contract.py::AssemblyRootTests` + `test_timer_single_source_contract.py` | 全绿 |
| **B-11** | **换卡链运行时 DOM 可达**（`replaceReasonBar` / `rr_allow_repeat` / `rr_hide_today` / `doReplace` 由运行时生成） | 抽卡域测试中新增断言：触发换卡入口后这些节点**存在于 DOM** | 存在（防止 §1.1 纠正的 D-5 误删在将来复发） |

### 5.3 证据型判据（每条产出什么文件）

| # | 判据 | 产出物 |
|---|---|---|
| **E-1** | 每个批次的 `git show --numstat` 显示 `app.js` / `backend_api.py` 行数下降 | PR 描述中的 numstat 片段 |
| **E-2** | `ci/volume-baseline.json` 的每次变更**只下降** | PR diff 中的 JSON diff |
| **E-3** | 每个批次的行为测试在**迁移前**为 RED、**迁移后**为 GREEN | PR 描述中的两次 pytest 输出片段 |
| **E-4** | 全量 `pytest tests/characterize` 的**逐测试名 diff**（非全量重跑比对） | `docs/` 下的批次证据文件 |
| **E-5** | **门禁负向验证**（人为制造违规，门禁必须失败） | PR 描述中的两次门禁输出 |
| **E-6** | **红线零触碰** | CI `redline-scan` job 绿 + `git diff --name-only` 输出 |
| **E-7** | 装配根声明与 `modules/` 目录一致 | `node scripts/check_module_imports.js` exit 0 |
| **E-8** | 每个 owner 的公开接口清单与实际导出**逐条对照** | PR 描述中的对照表 |
| **E-9** | 每个被删除的代码段都引用 §3.2 的 S1–S6 判据并给出取证行号 | PR 描述中的判据表 |
| **E-10** | 每个新增门禁都有 Python 镜像测试，且两者由同一份 `ci/architecture-contracts.json` 驱动 | PR 描述中的两侧输出一致性说明 |

### 5.4 「测试先行」的操作要求（承 `AGENTS.md` 第 5、6、8 条）

| 场景 | 要求 |
|---|---|
| 删除 / 迁出某段业务 | **先**为该段的关键行为补一个特征测试，确认它在**迁移前**为 RED（或至少能证明「删掉就会红」）⇒ **再**迁出 ⇒ 迁移后必须 GREEN |
| 重构 owner 内部结构 | **先**补一组测试固定当前所有行为（含奇怪边界），在**原代码**上全部通过 ⇒ 再重构 |
| 交付前 | 对抗性自测：异常输入、边界值、并发、网络失败、错误假设；发现问题修复并补**永久**回归测试 |

### 5.5 禁止的验收表述

- ❌「`app.js` 大幅缩减」「重构基本完成」「模块化程度显著提升」「耦合明显降低」
- ✅「`static/app.js` 非空非注释行 = 2924 → 2746（口径：非空非注释行；基线 ref `origin/main` = `488de8fa`；取证：`git cat-file blob 488de8fa:static/app.js` + Python 行解析）」

---

## 6. 风险与回滚

### 6.1 每批的回滚方式

| 批次类型 | 回滚方式 | 是否需要数据回滚 |
|---|---|---|
| 全部前端批次（FE-*） | **分支级 revert 即可**：PR 未合 ⇒ 直接关分支；已合 ⇒ `git revert <merge-sha>` 或 `git revert -m 1 <pr-sha>` | **否**（前端不写生产库） |
| 全部后端批次（BE-*） | 同上 | **需评估**：**设计约束** —— 所有后端批次**只允许移动代码位置，不允许改变表结构** ⇒ 无需数据回滚。若某批确需 DDL 变更，必须**独立成批**、单独评审、单独备份 |
| FE-8（孤儿文件处置） | 同上；若文件被误删，从 `_archive` 或 git 历史恢复 | 否 |
| BE-7（free_task 下沉） | 同上；free_task 有独立 store（`FreeTaskEventStore`），若误改需检查 `free_task_events` 表 | **可能需要**（该表不在 `REQUIRED_TABLES` 内，由专用 Store 管理） |

**硬约束**：**任何批次都不得**在 `data/` 内做写操作、不得改表结构、不得执行数据迁移。

### 6.2 高危项与保护措施

| # | 高危 | 触发场景 | 保护措施 | 机械证据 |
|---|---|---|---|---|
| **H-1** | **首屏崩溃** | 顶层 `document.getElementById(X).` 的 X 不在 `index.html` ⇒ 未捕获 `TypeError` ⇒ 其后**全部**顶层语句中止（`origin/main` 已实际发生于 L942，导致 **204 条顶层语句**未执行） | ① `dom-id-integrity` 门禁（FE-1）；② 首屏冒烟进 CI（FE-0）；③ **每个前端批次的验收第一条** | 门禁输出 + 5/5 PASS |
| **H-2** | **功能回归**（删掉活代码） | 迁移时误判某段为死代码 —— D-1 / D-5 类误判已在审计报告中实证发生 | ① §3.2 的 S1–S6 判据；② §5.4 的「先 RED 后 GREEN」；③ 冻结基线做逐测试名 diff；④ **B-11 专项断言**保护换卡链运行时 DOM | PR 描述中的判据表 + diff 片段 |
| **H-3** | **装配顺序错乱** | classic `app.js` 的顶层代码在 ESM `app.entry.js` 之前执行（classic 同步、ESM deferred）⇒ owner 尚未创建 | ① owner 一律**静态 import**（保证 inline handler 同步可用）；② 装配根内 owner 创建顺序显式声明并被门禁校验；③ 不得依赖动态 `import()` 提供同步入口 | `app.entry.js` 顺序 + 门禁 |
| **H-4** | **inline handler 失效** | 20 个 inline 业务名中的某个未被改写为事件绑定 | ① FE-6 引入「inline 覆盖度」断言（`src/index.html` 的 inline 业务名 ⊆ `addEventListener` 绑定集）；② 首屏冒烟不覆盖全部 inline ⇒ 需补一条「点击关键按钮」断言 | 门禁输出 |
| **H-5** | **数据损坏** | 后端批次误触生产库 | ① 红线清单（§8.2）+ `.cursor/hooks/redline-guard.js` + CI `redline-scan`；② 后端批次禁止 DDL；③ 测试一律用 `sandbox_env` / `%TEMP%` 合成根 / `mode=ro&immutable=1` | CI job 输出 |
| **H-6** | **门禁误报**（新门禁上线即红或乱红） | 新门禁签名不稳定 | ① 新门禁的失败签名必须稳定（不含时间戳 / 临时路径 / 端口）；② 引入期把已知失败记入 `ci/gate-baseline.json`；③ 棘轮机制本身 fail-closed | `gate_ratchet.js --check` 输出 |
| **H-7** | **双轨语义漂移** | owner 与 classic 两份实现并存期间行为不一致（如 `todayDateStr` 的 UTC vs 本地时区、`formatDiscardTime` 未委托 `formatElapsed`） | ① 每批**必须同一批内**完成「迁出 + 删除」（D3 严格态），**不允许**「先接线后删除」跨批；② 迁移前必须做行为比对并把差异写进 PR | PR 描述中的行为比对表 |
| **H-8** | **并行会话互相污染** | 两个批次共用同一工作区 | ① §8.1 的 worktree 硬前置；② 每批一个分支一个 PR；③ 禁止在共享工作区做并行试验 | `git worktree list` |
| **H-9** | **半迁出状态**（owner 已接线但 classic 侧未删） | 分批执行时把「接线」与「删除」拆到两批 | ① D3 严格态：每批必须同时完成迁出 + 删除；② `responsibility-exclusivity` 门禁在**每一批结束时**必须为绿 | 门禁输出 |
| **H-10** | **基线分叉**（重构分支不含 PR #102 的修复） | 起点是「首屏崩溃仍存在」的状态 | ① §7 U-12 要求用户拍板 base ref；② 若基于 `origin/main`，FE-0 必须同时处理崩溃点 | PR 描述中的 base sha |

### 6.3 必须停下来问用户的情形

1. §5.4 的行为比对发现**语义分歧**且无法裁定（例如 `todayDateStr` 到底用 UTC 还是本地时区）。
2. 需要修改 §8.2 红线清单中的任何路径。
3. 需要**新增**一个 owner 目录（影响 Q-15 的目标结构）。
4. 需要把某个 owner 之外的**新域**纳入重构范围（扩大 D1 范围）。
5. 需要复活 `legacy_compat.py` 或引入新的过渡桥。
6. 需要删掉本文件 §3.4 之外的任何既有门禁。
7. 需要把孤儿文件（`free-task.js` / `bootstrap-first-card.js`）**接入**运行时而非归档。
8. PR #101 / #102 / #103 需要合入、关闭或改内容。
9. 某批次 `write_scope` 超过 8 个文件且无法在不制造微任务的前提下拆分。
10. **棘轮基线需要上调**（例如某批结束时实测值高于 V0 基线）⇒ **不得**自动上调，须用户裁决。

---

## 7. 未知与待裁决项

### 7.1 U-1 … U-13 逐条处置

| # | UNKNOWN | 阻塞哪个批次 | 本文件的推荐 | 需要用户回答什么 |
|---|---|---|---|---|
| **U-1** | `app.js` 最终剩多少行 / 剩什么 | FE-7 的验收线 | **方案 F1：装配胶水（5 个 `SAL.core.*` facade + 事件注册），目标非空非注释行 ≤ 300、总行 ≤ 400**（§2.2）；`backend_api.py` **≤ 170 / ≤ 200** | **已裁决（#122）**：采纳 F1 的目标值。**差异**：原方向含「全局绑定表」，裁决后**删去绑定表**（冲突 1）⇒ 目标体量数值不变，达成路径改写 |
| **U-2** | ESM 化 vs classic 双轨如何收束 | FE-0、FE-2…FE-7 | **方案 E1：owner 全 ESM + classic 仅留内核**（§2.4）；不采纳全量 ESM | 是否接受「`core/**` / `shared/**` 保持 classic」这一例外？ |
| **U-3** | `window.X` 白名单如何处置 | FE-1、FE-6、FE-7 | **三段式**：保留 5 个 `SAL.core.*` facade；20 个 inline 依赖名收敛为**事件绑定**（`addEventListener` / 直接调用 owner 公开接口）；其余约 149 个随业务迁出删除（§2.4） | **已裁决（#122）**：**不采用绑定表**；白名单**保持手写常量**（不改为机器生成）。**差异**：原方向为「三段式 + 机器生成的绑定表」⇒ **推翻** |
| **U-4** | 11 个 owner 的领域划分是否合理 | FE-2…FE-5 | **维持现有 11 个 owner，不新增不合并**。理由：领域边界与 `server/blueprints/` 的 14 个域基本一一对应，已具备高内聚基础；合并会牵动更多代码而不降低耦合 | **已裁决（#122）**：`free-card` **合并进** `gacha`；终态 **10** 个 owner 目录（其余不新增不合并）。**差异**：原方向「维持 11 个」⇒ **推翻** |
| **U-5** | `backend_api.py` 的最终形态 | BE-6 | **方案 B1：纯装配入口**（≤ 200 行）；**不**采纳 B2（直接删文件），因 `AGENTS.md` 明列 `python server/backend_api.py` 为开发直启方式，且 parity 测试依赖双入口 | 是否保留 `backend_api.py` 作为 ≤200 行的兼容转发壳？壳的形态如何定义？（= D-D） |
| **U-6** | 路由 / DDL / DML 的唯一写者 | BE-1…BE-6 | **DDL → `server/schema/**`（已成立）；DML → `server/repositories/**`（76 处待下沉）；路由 → `server/blueprints/**`（49/50 已成立）；业务编排 → `server/services/**`；领域模型 → `server/domain/models.py`**（§2.3） | 是否确认这一五层归属？ |
| **U-7** | 旧 blueprint 保留还是合并；目标路由总数 | BE-1 | 保留 14 个已注册 blueprint；`free_task_bp.py` **保留但明确标注为隔离预览组件**，不纳入生产装配、不计入路由总数；目标路由总数 **79 对** | 是否确认「`free_task_bp` 不纳入生产装配」？`/api/health` 是否并入 `index_bp.py`（= D-G）？ |
| **U-8** | 新重构与 Issue #94 的关系 | FE-0 的起点 | **不把 #94 当前置**（代码已在 PR #102 修好）；把 #94 的**回归防护**（首屏冒烟进 CI + `dom-id-integrity`）作为 FE-0 的强制内容 | **已裁决（#122）**：**#94 全部子症状（含 `#tfCardType`）作为重构前必修项**。**差异**：原方向「不把 #94 当前置」（PR #102 只修好 4/5 子症状，`#tfCardType` 控件缺失）⇒ **推翻** |
| **U-9** | 前端行为测试与 E2E 门禁从哪来 | FE-0…FE-7 | **当前不存在足以保护「删除 `app.js` 代码」的基线**（§0.11：82 个 characterize 文件、冻结基线 461 failed / 24 errors、CI 只 `--collect-only`、首屏冒烟脚本不在 `origin/main`）。建议：① FE-0 把首屏冒烟进 CI；② FE-1 前补齐关键域特征测试；③ **不追求全量 pytest 变绿**（全量一次 261 s 且失败数受环境影响不可信），改用**逐测试名 diff** | **已裁决（#122）**：首屏冒烟 + 关键域特征测试 + 逐测试名 diff；**不追求全量 pytest 变绿**。**差异**：关键域特征测试**提前到 FE-0**（原方向「FE-1 前补齐」）⇒ 改写 |
| **U-10** | 数据 / 配置红线的确切边界 | 全部批次 | 已实地盘点（§0.13）：除 `data/**`、`config/config.json`、`src/notes/**`、任意 `*.db`/`*.db-wal`/`*.db-shm`、任意 `*.zip` 外，**追加** `docs/_local/**`（36 文件）、`_archive/**`（2505 文件）、`.run/**`、`src/tasks/**` | **已裁决（#122）**：**只追加** `docs/_local/**` 与 `src/tasks/**`；`_archive/**`、`.run/**` **不追加**。**差异**：原方向追加 4 类 ⇒ **缩小为 2 类** |
| **U-11** | `_archive/` 是否参与重构范围 | FE-8 | **不参与**。`_archive/` 是历史副本区（14 子目录 / 2505 文件），其中 `src_tasks_legacy` 是旧源码副本。**结论**：它不是活代码，但**也不在本轮删除范围**（删除需用户批准，且含红线类文件） | FE-8 中孤儿静态文件的归档目的地是否批准为 `_archive/`？还是走 git 历史（直接删）？（= D-E） |
| **U-12** | PR #101 / #102 / #103 与重构批次的关系 | 全部批次的 base ref | **建议**：① PR #102（FE-P0 修复）**先合入 main** —— FE-0 的起点应是「崩溃已修」状态；② PR #103（审计报告）在 §9 的修正 commit 合入后合入；③ PR #101（Issue 台账）独立合入。**重构分支 base = 含 #102 的 main** | 是否批准「先合 #102 再开工」？还是允许重构分支自行 cherry-pick？ |
| **U-13** | 是否需要「删除即验收」的量化目标 | 全部批次的验收 | **需要**，已在 §5.1 给出 **18 条数量型判据**（Q-1…Q-18），其中 Q-1…Q-4 是「删除即验收」的核心 | 是否认可 Q-1…Q-18 作为最终验收线？哪些需要调整？ |

### 7.2 本轮调查中新发现的 UNKNOWN

| # | 新发现 | 影响 | 处置 |
|---|---|---|---|
| **N-1** | `static/app.entry.js` L100 注释称 `sleep/index.js` 是「792 行」owner —— 实为 **167 总行**；792 是 `gacha/index.js` 在 `origin/main` 上的总行 | 注释失真会误导后续 Worker | FE-0 修正（已在 write_scope 内） |
| **N-2** | `static/modules/free-card/index.js` **776 非空非注释行** > 建议的 owner 单文件上限 500 | 若 FE-3 把 `app.js` 的 684 行迁入它，它会变成约 1460 非空非注释行的**新巨型文件** | FE-3 必须**拆分** `free-card/`（`accept.js` + `end.js` + `policy.js`）。拆分后 FE-3 的 write_scope = **9 个具体文件 > 8** ⇒ 登记为需裁决项（**D-B**），**不擅自拆成文件级微任务** |
| **N-3** | `server/services/` 的 3 个 free_task 文件直连 `sqlite3`，但**性质不同**：一个是自带 store，一个是**强制依赖注入**（明确「不提供默认连接」），一个**明确声明绝不 connect** | 若机械下沉，会破坏 free_task 域的 fail-closed 安全边界 | BE-7；但**须用户裁决**（**D-F**） |
| **N-4** | `server/blueprints/knowledge_bp.py` / `schedule_bp.py` / `state_bp.py` 各 1 处直接 import `server/repositories` | 轻度越层（blueprint 越过 service） | 登记为候选项，优先级低（不阻塞主线） |
| **N-5** | `server/blueprints/free_task_bp.py` **830 总行**，非空非注释行 776 | 若纳入 owner 上限门禁会立即红 | BE-7 中一并处理或登记为已知欠债（棘轮机制允许记录） |
| **N-6** | `tests/characterize/test_free_task_factory_optin.py` 收集失败（`FREE_TASK_PREVIEW_CONFIG_KEY` 不在 `app_factory`） | `pytest-collection` 门禁的**唯一**一条已知失败 | 与 free_task 域相关；**不在本重构范围**，但 BE-7 触及 free_task 时可能顺带解决 ⇒ **不得**在 BE-7 中顺手改（会扩大范围） |
| **N-7** | `static/core/registry.js` / `router.js` / `state.js` / `constants.js` / `event-bus.js` **已加载但零使用** | 「已装载未接线」的第二类双轨；P1 §2.1 的微内核能力从未真正启用 | 若 FE-6 的装配根要实现 `MODULE_CONTRACTS` + `page:change` dispatch，则 `registry.js` / `event-bus.js` 会被真正用上 ⇒ 建议在 FE-0 顺带让 `wireNav()` 真正 dispatch 到 registry（**D-H**） |
| **N-8** | `static/free-task.js`（961 总行）/ `static/bootstrap-first-card.js`（577 总行）是 P3 引入的孤儿文件（`index.html` 未加载、全仓 0 引用；仅 `scripts/check_*.js` 的路径清单里出现） | **1538 总行**死代码占据仓库体积，且会让「全仓体量」统计失真 | FE-8 处置（需用户批准归档 / 删除，**D-E**） |
| **N-9** | `docs/CURRENT_PROJECT_STATE.md` **L456** 仍写 `static/app.js` 行数 = **3482**（未标口径，实为「非空行」）；**L752** 仍写「3482 → 2935 行（−547）」 | 文档口径失真（与审计报告 §3.3 同类问题） | **本轮已修正**（见 §9） |
| **N-10** | `check_module_imports.js` 规则⑦的 `window.X =` 形态检测**看不见 174 个顶层函数声明**（脚本 L530–L536 自述「不参与未登记检测」） | 门禁结构性盲区 | FE-1 扩展规则⑦（同时改 Python 镜像测试） |
| **N-11** | `app.js` 全文 62 个 `getElementById` id 中 **8 个不在 `index.html`**（`gachaMultiBtn`/`gachaMultiCount`/`gachaMultiList`/`gachaMultiResult`/`gachaMultiSummary`/`replaceReasonBar`/`rr_allow_repeat`/`rr_hide_today`）；其中仅 **1 个**（L942）在顶层直接解引用 | 运行时生成的 7 个（`replaceReasonBar` / `rr_allow_repeat` / `rr_hide_today` 及 4 个多抽 id）**不可**用 DOM 命中判死 | FE-1 的 `dom-id-integrity` 门禁必须**排除运行时生成路径**（否则误报） |
| **N-12** | `scripts/verify_frontend_boot.js` **在 `origin/main` 上不存在**，仅存在于 `fix/ar03-fe-p0-frontend-boot`（由 `2d4dc94` 引入） | FE-0 的验收判据 B-1 的执行体不在 base ref 上 | FE-0 必须**显式引入**该脚本（已在 write_scope 内），并注明其来源 commit |
| **N-13** | `server/repositories/**` 的 6 个文件 docstring 中提及 `server.services.*`（如 `task_repo.py` L6/L17、`export_repo.py` L38） | 上一轮 Plan 会话据此判断「repository 反向依赖 service」⇒ **该结论过强** | **本轮订正**（§0.9）：实测 **0 处真实 import**，仅文档文本提及。⇒ 无反向依赖 |
| **N-14** | `tests/characterize/test_timer_single_source_contract.py` 的 **24 个 ERROR 根因未查清**（整体 ERROR 态，非断言失败） | FE-5 的起点是红；不知根因则不知迁移后是否仍红 | 登记为 UNKNOWN-B2（§7.4），FE-5 开工前必须先查清 |
| **N-15** | **FE-0 新发现**：`static/modules/tasks/index.js` 是**唯一**有页面级三件套语义的 owner（`pageMeta`/`onPageMount`/`onPageUnmount`），且其注释明确写「刻意不用契约名 meta/mount/unmount，避免契约孤儿」⇒ 它**不在原 write_scope**，是「`registry.register` 有真实调用方」的唯一可行落点 | `git show origin/main:static/modules/tasks/index.js` | FE-0 write_scope **+1**（18 条）；已获用户裁决批准（候选 ①：`tasks` 契约化，保留旧名别名） |
| **N-16** | **FE-0 新发现**：`scripts/check_module_imports.js` 规则①要求「注册进 `MODULE_CONTRACTS` 的模块必须 `export meta` 或 `export default{meta,mount,unmount}` 三键齐全」⇒ **`MODULE_CONTRACTS` 非空与「owner 工厂模式」互斥** | `git show origin/main:scripts/check_module_imports.js` | 与 N-15 联立 ⇒ FE-0 只能注册 `tasks` 一个 page-scoped 模块 |
| **N-17** | **FE-0 新发现**：`main` 分支保护 API 返回中**无 `required_pull_request_reviews` 字段** ⇒ 「自我 approve」不被阻塞；但 `required_linear_history: true` ⇒ **禁止 merge commit** | `gh api repos/.../branches/main/protection` | PR 必须用 squash merge |
| **N-18** | **FE-0 新发现**：`package.json` **无需改** —— `playwright` 已传递依赖 `playwright-core@1.62.1`，`npm ci` 后 `require('playwright-core')` 可用 | `node_modules/playwright-core/package.json` | CI job `frontend-boot-smoke` 不需改依赖清单 |
| **N-19** | **FE-0 新发现**：**4 个测试文件硬编码 `D:\Axelit\...`**，其中 `test_gacha_frontend_multidraw_contract.py` 属关键域子集 ⇒ **必须先修**才能进 CI | `git grep -n "D:\\\\Axelit" origin/main -- tests/characterize/` | FE-0 内改为 `Path(__file__).resolve().parents[2]` |
| **N-20** | **FE-0 新发现**：lifecycle 测试的两条**机械红线** —— `dispatchPage` 函数体不得含 `timer`/`gacha` 字面量；`page:change` 出现后 1200 字符内不得含 `startTick`/`stopTick`/`tickHandle` | `test_module_lifecycle_contract.py` | FE-0 的 dispatch 实现须避开这些字面量 |
| **N-21** | **FE-0 新发现**：后端 `task_type` **权威词表已支持四型**（`CARD_TYPES = (free, micro, goal, standard)` + `validate_task_type`），`static/app.js` 也已按四型实现渲染与自由卡业务流 ⇒ **`#tfCardType` 缺失是纯 UI 缺口** | `server/services/tasks.py`、`static/app.js` | FE-0 批次 5 补控件（不动后端、不动 `app.js`） |
| **N-22** | **FE-0 新发现**：`src/index.html` 的 `#taskModal` 现有 17 个控件，**确认无 `tfCardType`** | `git show origin/main:src/index.html` | 同 N-21 |
| **N-23** | **FE-0 新发现**：`pageMeta`/`onPageMount`/`onPageUnmount` 在 `static/` 与 `tests/` 中**只命中 `tasks/index.js` 自身** ⇒ 改名**零外部影响** | `git grep` | 支撑 N-15 的「安全改名」判定 |
| **N-24** | **FE-0 新发现**：**关键域子集存在真实 flaky 测试** —— `test_gacha_replace_no_repeat.py::FactoryReplacementNoRepeat::test_hide_today_false_leaves_the_card_drawable` 连续 5 次运行失败 2 次 / 通过 3 次；根因是该文件用 `available_port()` 挑空闲端口再起子进程，bind 与真正 listen 之间存在竞态窗口 | 5 次连续单测运行结果 | 棘轮基线用 **3 轮并集**生成（`scripts/ci/behavior_ratchet.js --update`）以吸收偶发失败；否则基线会抖动并产生**假回归**告警 |

### 7.3 需用户裁决的取舍点汇总（不做微任务化拆分）

| # | 取舍点 | 备选 | 本文件立场 |
|---|---|---|---|
| **D-A** | **FE-1 新增的 `dom-id-integrity` / `app-entry-contract` 引入期即红** | ① 与 FE-2 / FE-0 同批落地 ② 先以「已知失败」记入 `ci/gate-baseline.json` ③ 推迟到 FE-2 之后 | ②（棘轮机制本就允许记录已知失败；① 会让 FE-1 的 write_scope 从 8 涨到 11） |
| **D-B** | **FE-3 是否拆分 `free-card/`**（N-2；拆分后 write_scope = 9 > 8） | ① 拆分（3 文件，write_scope 9，超上限）② 允许 `free-card/index.js` 破 500 行上限 ③ 收缩 FE-3 范围（先只迁 `accept` 段，`end` 段顺延） | **已裁决（#122）**：**① 拆分**，且 **FE-3 取消**，其范围**并入 FE-2**（#109 随之关闭为 not planned）。**差异**：原立场 ③（收缩范围）⇒ **推翻** |
| **D-C** | **FE-6 的 8 文件上限与 7 个 facade 域的冲突** | ① 收缩为 5 个域，`state-assessment` + `gacha/presentation` 顺延至 FE-7 ② 破 8 文件上限 ③ 拆成 FE-6a…FE-6c 三批 | **已裁决（#122）**：**② 破 8 文件上限**，FE-6 write_scope = **10**，记为**临时例外**（例外清单见 §8）。**差异**：原立场 ①（收缩为 5 个域）⇒ **推翻** |
| **D-D** | **`backend_api.py` 是否保留为兼容壳**（U-5） | ① 保留 ≤200 行转发壳 ② 直接删除 | ①（`AGENTS.md` 明列该启动方式，且 parity 测试依赖双入口） |
| **D-E** | **孤儿静态文件（`free-task.js` / `bootstrap-first-card.js`）的处置**（U-11） | ① 直接删（git 历史可恢复）② 归档到 `_archive/` ③ 接入运行时 | ①（`_archive` 内含红线类文件，归档会引入红线风险） |
| **D-F** | **free_task 域的 DML 边界**（N-3） | ① 保持 fail-closed 自带 store（登记为已知例外）② 全部下沉到 `server/repositories/free_task_repo.py` | **已裁决（#122）**：**② 全部下沉**到 `server/repositories/free_task_repo.py`，但**必须保留「不提供默认连接」的注入契约**（fail-closed 语义不得被削弱）。**差异**：原立场 ①（保持自带 store）⇒ **推翻** |
| **D-G** | **`/api/health` 的归属**（U-7） | ① 并入 `index_bp.py` ② 新建 `health_bp.py` | **已裁决（#122）**：**② 新建 `health_bp.py`**（不增加路由总数，仅换一个文件承载）。**差异**：原立场 ① ⇒ 手段改写 |
| **D-H** | **FE-0 是否顺带实现 registry dispatch**（N-7） | ① 做（兑现 P1 §2.2/§2.3）② 不做（只加声明） | ①（声明若不 dispatch，仍是「不成立的登记」，重复 P1 的老问题）。**FE-0 已实现**：注册 `tasks`（`meta`/`mount`/`unmount`）+ `page:change` → `registry.mount`，失败可见（`console.error` + `page:dispatch-failed` 事件） |
| **D-I** | **行为基线的达标线**（U-9） | ① 只要求关键域特征测试 + 首屏冒烟 ② 先把 461 个 failed 修绿 | ①（全量套件一次 261 s 且失败数受环境影响，不可靠）。**FE-0 已落地**：首屏冒烟进 CI（`frontend-boot-smoke`）+ 关键域 9 文件进 CI（`behavior-subset`）+ 逐测试名 diff 基线 |

### 7.5 FE-0 裁决回写台账（2026-12-03，#122 裁决落地）

> 本节登记 **FE-0 批次**（Issue #105 + #121 + #94 残留合批）依据 #122 裁决对本文档的
> 逐条回写。凡与 §7.1 / §7.3 的「本文件立场」列不同者，均以本节与 #122 裁决为准。

**7.5.1 被推翻的原方向（5 条）**

| # | 原方向 | 裁决后的结论 | 影响的文档位置 |
|---|---|---|---|
| 1 | U-1 / U-3：建「全局绑定表」，白名单改为机器生成 | **不建绑定表**；inline handler 全部改写为事件绑定；白名单**保持手写常量** | §2.2、§2.4、§3.1、§3.4、§4.3 FE-6/FE-7、§6.2 H-4 |
| 2 | U-4：维持 11 个 owner | `free-card` **合并进** `gacha`；终态 **10** 个 owner | §7.1 U-4 |
| 3 | U-8：不把 #94 当前置 | **#94 全部子症状**作重构前必修项 | §7.1 U-8 |
| 4 | U-10：追加 4 类红线 | 只追加 `docs/_local/**` + `src/tasks/**` | §7.1 U-10、§8.2 |
| 5 | D-B：收缩 FE-3 范围 | **拆分 `free-card/`**；**FE-3 取消**，范围并入 FE-2（#109 关闭为 not planned） | §4.1、§4.3 FE-3、§7.3 D-B |

**7.5.2 取舍点立场改写（5 条）**

| # | 原立场 | 裁决后的立场 |
|---|---|---|
| D-B | ③ 收缩 FE-3 | ① 拆分 + FE-3 并入 FE-2 |
| D-C | ① 收缩为 5 个域 | **② 破 8 文件上限**（FE-6 write_scope = 10，记为临时例外） |
| D-F | ① 保持 fail-closed 自带 store | ② 全部下沉 `free_task_repo.py`，但**保留「不提供默认连接」的注入契约** |
| D-G | ① 并入 `index_bp.py` | ② 新建 `health_bp.py` |
| D-H | ① 做 | ① 做（**已实现**，见 §7.5.4） |

**7.5.3 新增的写上限例外清单（§8 治理约束）**

| 批次 | write_scope | 例外理由 |
|---|---|---|
| **FE-0** | **18** | #105 + #121 + #94 残留**合批交付** + 契约四件套重锚需触碰 5 个关键域测试文件 |
| FE-2 | 13 | 见 #122 |
| FE-6 | 10 | 见 #122 |

**7.5.4 FE-0 本批实际落地（可机械复核）**

| 项 | 落地物 |
|---|---|
| 装配根契约 | `static/app.entry.js` 顶层声明 `MODULE_CONTRACTS` 与 `APP_SCOPED_MODULES` |
| owner 契约化 | `static/modules/tasks/index.js`：`pageMeta`/`onPageMount`/`onPageUnmount` → 契约名 `meta`/`mount`/`unmount`（保留旧名别名，函数体逐字不动） |
| registry dispatch | `page:change` → `registry.mount(name, ctx)`；无匹配契约时 `console.error` + `bus.emit('page:dispatch-failed')`（失败可见，不静默） |
| 首屏冒烟进 CI | job `frontend-boot-smoke`（5 条机械断言） |
| 关键域进 CI | job `behavior-subset`（9 个特征测试文件），棘轮基线 `ci/behavior-baseline.json` |
| 逐测试名 diff 基线 | `tests/characterize/_baseline/behavior-test-names.txt`（208 个测试名） |
| #94 残留 | `src/index.html` 补 `#tfCardType` 控件（4 个 option：标准卡/自由卡/微型卡/目标卡），**独占 commit 可单独 revert** |

**7.5.5 FE-0 关闭的 UNKNOWN**

| # | UNKNOWN | 关闭结论 | 证据 |
|---|---|---|---|
| UNKNOWN-B1 | 首屏冒烟脚本的实际输出 | **5/5 PASS**（只读静态服务器 + `/api/*` 合成 mock，不启动生产服务、不占生产端口、不碰生产 DB） | FE-0 首跑实测记录 |
| UNKNOWN-B4 | PR #102 是否修完 #94 四个子症状 | **未修完** —— `#tfCardType` 控件**全历史从未存在**（`git log -S tfCardType -- src/index.html` 0 命中），属**有效控件缺失**而非废弃代码 | 后端 `CARD_TYPES` 四型齐备 + `app.js` 已按四型渲染 ⇒ UI 是唯一缺口 |
| UNKNOWN-B2 | `test_timer_single_source_contract.py` 的 ERROR 根因 | **不是 24 个而是 10 个 ERROR**（9 failed + 10 error）；根因 = 该测试探针调用 `owner.hasTick()`，而 `static/modules/timer/index.js` 实际导出 `startDockTick`/`startPanelTick`/`hasInlineTimer` —— P3-C 的 tick 统一从未落地 | FE-0 实测 + 导出面比对 |

### 7.4 本文件新增的 UNKNOWN（本轮未查清，不静默假定）

| # | UNKNOWN | 为什么本轮未查清 | 谁来解 |
|---|---|---|---|
| **UNKNOWN-B1** | **首屏冒烟脚本 `scripts/verify_frontend_boot.js` 的当前实际输出** | 该脚本不在 `origin/main` 上；运行它需启动服务并占用生产端口 5000，**触 C6 禁止** | FE-0 开工时首跑确定；**禁止**把未验证的 PASS 写成基线 |
| **UNKNOWN-B2** | **`test_timer_single_source_contract.py` 24 个 ERROR 的根因** | 需要跑该文件的完整收集与执行；且全量套件依「不反复全量跑套件」纪律不应在本轮重跑 | FE-5 开工前单独跑该文件（单文件，非全量）查清 |
| **UNKNOWN-B3** | **`app.js` 与各 owner 的逐函数行为是否等价**（抽卡 `drawGacha`、自由卡 7 函数、知识库路径解析） | 需要抽取函数体做语义 diff；本轮只做了「同名函数并存」的定性确认 | 各迁出批次开工前逐对做行为比对（§6.2 H-7） |
| **UNKNOWN-B4** | **PR #102 是否已完整修复 #94 的四个子症状**（特别是 `#tfCardType` 控件缺失） | 该 commit 不在 `origin/main` 上；本轮未审阅其 diff 内容 | FE-0 开工前复核 `2d4dc94` 的完整 diff |
| **UNKNOWN-B5** | **`docs/_local/` 36 个文件的逐个红线判定** | 本轮只做了目录级判定与「不得触碰」约束；逐个内容判定超出本轮只读勘察范围 | 需要处置该目录时（Issue #70）由专门批次做 |
| **UNKNOWN-B6** | **棘轮基线在「工作区含 #102」的 main 上的取值** | 取决于 PR #102 何时合入 | U-12 拍板后重算 |

---

## 8. 治理与执行约束

### 8.1 每会话独立 worktree 硬前置（D11）—— ⚠️ FE-0 起已取消该硬前置

> **裁决（#122 / D-3，2026-12-03）**：**FE-0 起取消「每会话强制独立 worktree」这一硬前置。**
> 原硬前置的初衷是防止并行会话互相污染（2026-11-29 事故），但它在本次评估中被
> 判定为**成本大于收益**：① 本轮每个批次是**单 Worker 单 PR** 交付，不存在并行
> 会话写同一批次的场景；② worktree 硬前置会迫使每个批次额外付出「建目录 + 建
> 分支 + 收尾清理」的固定成本，而批次规模已被 write_scope 上限约束在可审计范围。
>
> **取消后的替代约束（仍然生效）**：
> - 同一时刻**只允许一个批次处于活动状态**（串行批次）；
> - **禁止**在主工作区做并行试验；禁止 `git checkout --` / `git reset --hard` /
>   `git clean` / `git stash` / `git restore`；
> - 批次分支从 `origin/main` 切出，base ref 记录在 PR 描述里；
> - PR 合入后**才允许**把下一批的 base 设为新的 `main`。
>
> 下面 §8.1 的「协议 1–7」原文保留，作为**历史记录与备选方案**，不作为 FE-0
> 及其后续批次的强制约束。

**协议（原文，已按上文裁决降级为备选）**：

1. **每批次一个独立 worktree**，路径必须位于 `D:\tmp\` 或仓库同级，**禁止**在仓库内嵌套。
   - 例：`D:\tmp\wt-ar03-fe-3\`、`D:\tmp\wt-ar03-be-5\`
2. **创建**：`git worktree add D:\tmp\wt-ar03-<batch> -b feature/ar03-<batch> <base-ref>`
   - `base-ref` = 含 PR #102 的 `main`（见 U-12）。
3. **一个 worktree 只服务一个批次**；批次结束即 `git worktree remove D:\tmp\wt-ar03-<batch>`。
4. **禁止**在主工作区做并行试验；禁止 `git checkout --` / `git reset --hard` / `git clean` / `git stash` / `git restore`。
5. **主工作区分支永不切换**（当前 `fix/ar03-fe-p0-frontend-boot`，含 4 个未进 main 的 commit）。
6. **PR 合入后**才允许把下一批的 base 设为新的 `main`。
7. **并发上限**：同时最多 **2** 个 worktree 处于活动状态，且必须分属**不同批次**且**无共享文件写集**（见 §4.5 的不可并行对）。

**事故依据**：2026-11-29 审计会话曾在共享工作区执行 `git checkout` ×2（reflog 20:50:10 / 20:51:16），其报告被另一会话 `git add -A` 误扫入 commit `8376090` 并已 push（受害方已用 `565aed5` 移除，blob 逐字相同 ⇒ 零内容损失，但流程出事了）。

**落地为可执行文件**：新建 `scripts/worktree_new.ps1`（**纯 ASCII**，避免 PS 5.1 中文 BOM 坑 —— `AGENTS.md` 已知坑第 2 条）。参数 `-Batch <id> -Base <ref>`；行为：校验路径在 `D:\tmp\` 或仓库同级、校验当前主工作区分支未变、创建分支与 worktree、打印 worktree 绝对路径。

### 8.2 完整红线清单（后续重构不得触碰）

> ⚠️ **红线是「内容类别」不是文件名**（`AGENTS.md` LT_DATA_REDLINES_V3）。后续 Worker 的合同**必须按类别表述抄用**，否则会漏。

| # | 类别 | 覆盖范围 | 本轮实测位置与数量 |
|---|---|---|---|
| **R-1** | **Obsidian 知识库** | `src/notes/**` | **2208** 个文件（含 `vault.zip`） |
| **R-2** | **运行时配置** | `config/config.json` | 存在 |
| **R-3** | **生产数据库（原子族）** | `data/task_publisher.db` / `.db-wal` / `.db-shm` | `data/` 树共 11 个文件 |
| **R-4** | **整个 data 树** | `data/**`（含 imports / backups / course assets / question banks） | 11 个文件 |
| **R-5** | **任意 SQLite 家族** | 任意 `*.db` / `*.db-wal` / `*.db-shm`（**任意路径任意深度**） | `_archive/03_数据库备份/*.db`、`data/backup/*.db`、`.run/baseline_verification_backup/task_publisher.db` 等 |
| **R-6** | **任意压缩包** | 任意 `*.zip`（**任意路径任意深度**） | `src/notes/vault.zip`、`_archive/09_审计报告/AI_TEAM.zip`、`prototypes/art-p0/.../P0_LAYERING_V19_G1_INTERNAL_WORK_20261014.zip`、`.python/python311.zip` |
| **R-7** | **vault 关键字目录名** | 任意层级含 `备份/`、`vault/`、`notes_backup/`、`笔记备份/`、`笔记_backup/`、`笔记处理系统/{笔记,归档,已分类}/` | `src/notes/vault` 等 |
| **R-8** | **过程材料区** | `docs/_local/**` | **36** 个文件（Issue #70） |
| **R-9** | **归档区** | `_archive/**`（**历史副本，不是活代码**；不在重构范围，也不删除） | **2505** 个文件（14 子目录），含 `src_tasks_legacy` |
| **R-10** | **运行时工作区** | `.run/**` | 存在（含 `baseline_verification_backup/task_publisher.db`） |
| **R-11** | **遗留任务目录** | `src/tasks/**` | 存在 |
| **R-12** | **git 跟踪态红线** | 上述任一类若被 git 跟踪即为泄露 | 本轮实测：`git ls-files` 按 CI `PROTECTED_RE` 过滤 ⇒ **0 命中** ✅ |

**三层防线**（与 `AGENTS.md` 一致）：`.cursor/hooks/redline-guard.js`（写入前）· `.github/workflows/ci.yml` 的 `redline-scan`（推送后）· `.gitignore`（兜底，非门禁）。

### 8.3 外部写操作登记要求（D15）

本轮全部 GitHub 写操作（Milestone / Issue 创建 + 既有 Issue 的链接评论）必须登记进 `docs/external-write-log.md`（项目既有惯例：表格形式，含 操作 / 对象 / 时间 / 结果）。

---

## 9. 文档修正记录

> **本轮实际改到的字节**（A-22 的可验证依据）：
> - `docs/AR03_GIANT_FILE_AUDIT_20261129.md` —— 在分支 `docs/ar03-giant-file-audit-20261129`（PR #103）上，**新增 §0「修正记录」小节** + 逐条修正 §0.2 / §3.1 / §3.3 / §3.4 / §5.1 / §8.3 / §8.4 / §9.1 / §9.3 / §9.4 / §10 / §11.3。
> - `docs/P3_FRONTEND_MODULARIZATION_DELIVERY_20261121.md` —— 在分支 `docs/ar03-deep-refactor-strategy-20261130` 上，修正 §3.2（修改文件表）/ §4（收敛现状）/ §7（遗留事项表）。
> - `docs/P5_FINAL_DELIVERY_REPORT_20261122.md` —— 同分支，修正 §10（遗留项表第 4 行）。
> - `docs/CURRENT_PROJECT_STATE.md` —— 同分支，修正 §Snapshot 附近的行数表与 P3 章节的「收敛」条目，并新增状态指针。
>
> **统一修正方式**：在原处**保留原表述痕迹**，改写为「原表述 → 修正后表述 → 依据（可复现命令）→ 口径说明」。**不另出勘误文件替代原文**（D13）。

### 9.1 修正明细

| # | 文档 | 章节 | 原表述 | 修正后 | 依据 | 口径 |
|---|---|---|---|---|---|---|
| **M-1** | `AR03_GIANT_FILE_AUDIT_20261129.md` | §3.3 / §3.4 / §8.2 / §8.4（E3/F1/F2） | 「P3 的 3482 / 2935、P5 的 2685 在 git 全量历史中不存在，是捏造数字」 | **数字真实存在，是「计数口径不同」**：3482 = `92c92fa` 非空行；2935 ≈ 2934 = 同 commit 非空非注释行；2685 = `179deeb` 总行。**实质判断（P1–P5 未瘦身）不变** | `git cat-file blob 92c92fa:static/app.js` + Python 行解析 | 总行 / 非空行 / 非空非注释行 三口径并列 |
| **M-2** | 同上 | §9.1 D-1 | 「`renderDrawnCard` / `playCardFlyAnimation` 是死代码可删」（判据 = DOM id 在 `index.html` 命中 0） | **撤回**。二者被区间外活代码调用：`renderDrawnCard` @ L914/L1179/L2196/L2440/L2706；`playCardFlyAnimation` @ L920/L2711。**D-1 须拆分为 L937–L1191（255 行，可删）+ L1192–L1343（152 行，保留）** | `git grep -n "renderDrawnCard\|playCardFlyAnimation" 488de8fa -- static/app.js` | — |
| **M-3** | 同上 | §9.1 D-5 | 「`replaceReasonBar` / `rr_allow_repeat` / `rr_hide_today` 是死代码可删」 | **撤回**。三者由 `showReplaceReason()` @ L2359–L2375 **运行时 `createElement` / `innerHTML` 生成**；`doReplace` 由 L2375 运行时生成的 `onclick` 调用 ⇒ 换卡链是活链路 | `git grep -n "replaceReasonBar\|rr_allow_repeat\|rr_hide_today\|doReplace" 488de8fa -- static/app.js` | — |
| **M-4** | 同上 | §9.3 R-2 / §9.4 G-5 | 「白名单三条已腐化」 | **撤回「符号腐化」**，改为「**符号存在且被运行时路径调用；腐化的是登记理由的措辞**」⇒ **改理由，不删条目** | 同 M-3 + `scripts/check_module_imports.js` L458–L492 | — |
| **M-5** | 同上 | §8.3 | 「模块化完成度 18% / 加上部分达成 40%」 | **撤回伪精确百分比**，改为**三张可机械复核的表**（owner 三状态裁定 / 按域残留行数 / 门禁覆盖缺口），并给出唯一无歧义指标「`app.js` 在 P1–P5 期间净 +0 行」 | §4.2 分区表 + §0.4 owner 表 + `ci/gate-baseline.json` | 各表数字均标口径 |
| **M-6** | 同上 | §0.2 | 「权威行数」未标口径 | **补三口径**：`app.js` = 3838 / 3512 / 2924；`backend_api.py` = 2586 / 2310 / 2169 | `git cat-file blob` + Python 行解析 | 三口径并列 |
| **M-7** | 同上 | §5.1 | owner 裁定为目录粒度 | **补文件粒度**（16 行表）：`gacha/presentation.js` ← `app.js` L2811/L2819；`timer/presentation.js` ← `app.js` + `timer/index.js`；`tasks/presentation.js` ← 仅 `tasks/index.js`（随 11c 不可达） | 路径感知检索 | — |
| **M-8** | 同上 | §9.1 D-6…D-10 | 未标口径的行数 | 订正：`free-card/index.js` **961 总行 / 776 非空非注释行**；`gacha/index.js` **793**；`tasks/index.js` **360**；`sleep/index.js` **167**；`static/free-task.js` **961** + `bootstrap-first-card.js` **577** = **1538** | 同 M-1 | 总行 / 非空非注释行 |
| **M-9** | 同上 | §9.4 G-4 | 「175 个顶层 `function` 声明」 | 订正为 **174**；并明确「不在规则 **⑦** 的未登记检测视野（脚本 L530–L536 自述）」 | `scripts/check_module_imports.js` L514 / L530–L536 | — |
| **M-10** | 同上 | §10 U-A | 「不匹配任何 git 版本，仓库中无法定位」 | **已解答**（映射见 §9.1 M-1 的依据列） | 同 M-1 | — |
| **M-11** | 同上 | §11.3 A-4 | 自评「2935 与 3482 ❌ 不存在」 | **订正**：二者真实存在（口径差异）；A-4 的实质目标已达成，但原表述误判 | 同 M-1 | — |
| **M-12** | `P3_FRONTEND_MODULARIZATION_DELIVERY_20261121.md` | §3.2（修改文件表） | 「`static/app.js` \| **3482 → 2935 行**（−547）」 | **保留原表述** + 追加口径修正：3482 = 非空行、2935 ≈ 2934 = 非空非注释行、**548/547 之差是 `//` 注释行数、不是被删的代码行数**；`git show --numstat 92c92fa -- static/app.js` 输出为**空** ⇒ P3 对 `app.js` 的净改动为 0 行 | 同 M-1 | 三口径并列 |
| **M-13** | 同上 | §4（收敛现状） | 「迁移后 `app.js` **仍然保留** 2935 行」 | **保留原表述** + 追加口径修正（2935 = 非空非注释行，实测 2934；总行 3801）。**实质判断不变** | 同 M-1 | 非空非注释行 |
| **M-14** | 同上 | §7（遗留事项表） | 「**`app.js` 仍有 2935 行** \| 🟢 已设防 \| 边界门禁已阻止无声回涨」 | **保留原表述** + 两处追加：① 口径修正；② **「已设防」不成立** —— 7 个门禁无一涉及体量；规则⑦看不见 174 个顶层函数声明；实证 `1e5b80a` 净 +911 行全程 exit 0 | `ci/gate-baseline.json` + `scripts/check_module_imports.js` + `git show --numstat 1e5b80a -- static/app.js` | — |
| **M-15** | `P5_FINAL_DELIVERY_REPORT_20261122.md` | §10（遗留项表第 4 行） | 「前端 `app.js`（2685 行 classic 全局）」 | **保留原表述** + 追加口径修正：2685 = `179deeb`（2026-06-05）的**总行**；P5 交付 commit `05e29db` 实测 **3801 总行 / 3482 非空行 / 2934 非空非注释行** ⇒ 「2685」是**跨 4 个月**的回溯比对。**实质判断不变** | 同 M-1 | 三口径并列 |
| **M-16** | `CURRENT_PROJECT_STATE.md` | Snapshot 附近的行数表 | 「`static/app.js` 行数 \| **3482**」 | **保留原表述** + 追加口径修正：3482 是**非空行**（对应 `92c92fa`）；`origin/main` 实测 = **3838 总行 / 3512 非空行 / 2924 非空非注释行** | 同 M-1 | 三口径并列 |
| **M-17** | `CURRENT_PROJECT_STATE.md` | P3 章节 | 「**`app.js` 收敛**：3482 → 2935 行（−547）」 | **保留原表述** + 追加口径修正（同 M-12） | 同 M-1 | 三口径并列 |

### 9.2 未修正的项（如实登记）

| 项 | 为什么未修正 | 处置 |
|---|---|---|
| `docs/CURRENT_PROJECT_STATE.md` 的 **Snapshot 表**整体 | 该表整体标注 `Date = 2026-10-04`、`Status = STABLE BASELINE / MIGRATION IN PROGRESS`，是**历史快照**而非当前事实；逐字段翻新会破坏其快照语义 | 本轮**只**新增顶部状态指针节（见 §10 与 `docs/CURRENT_PROJECT_STATE.md` 顶部），并修正其中 2 处失真数字（M-16/M-17）。**其余字段留待专门的快照翻新批次** |
| `docs/P1_ARCHITECTURE_CONTRACT.md` / P2 / P4 交付报告 | 本轮指令的修正范围（D12）= 审计报告 + P3 + P5。P1/P2/P4 中**未发现同源的 3482/2935/−547/2685 错误数字** | 未改；如后续发现同源问题，另行登记 |
| `docs/AR03_GIANT_FILE_AUDIT_20261129.md` 的 **§4.4 证据 1** | 该证据的**内容**（8 个 id 在 `index.html` 命中 0）**本身正确**，错的是它被用来支撑的 D-1/D-5 结论 | 已在 D-1/D-5 处逐条撤回并附反证；**证据 1 的原始测量值保留**（这是 D13 要求的「保留原表述痕迹」） |
| 审计报告的 §8.2 判据表第 12 行与 §8.4 F3 | **成立**（P2 的「290 行薄别名」确实不成立） | **未改结论**，仅补口径（76 处 `.execute(` / 10 个转发壳 / DDL 命中 0） |
| `docs/P2_BACKEND_MODULARIZATION_DELIVERY_20261121.md` | 不在 D12 的修正范围内 | 未改；其错误已被审计报告 §8.4 F3 正确指出，**本轮复核确认 F3 成立** |

### 9.3 取证脚本（供第三方复现本文件全部数字）

> **所有行数数字必须由 `git cat-file blob` + 行解析产出。**
> **禁止**使用 PowerShell 的 `(Get-Content | Measure-Object -Line).Count` —— 它会丢空行（对 `1e5b80a` 报 3482，真实总行 3801）。

```powershell
# 三口径行数
$tmp = "$env:TEMP\blob.bin"
git cat-file blob '488de8fa:static/app.js' > $tmp
$lines = [System.IO.File]::ReadAllLines($tmp)
$lines.Count                                                     # 总行
($lines | ? { $_.Trim().Length -gt 0 }).Count                     # 非空行
($lines | ? { $t=$_.Trim(); $t.Length -gt 0 -and -not $t.StartsWith('//') }).Count   # 非空非注释行
```

```powershell
# P1–P5 的 numstat（E1）
foreach ($sha in '562f314','594f0e4','92c92fa','8305c6e','05e29db') {
  git show --numstat --format='' $sha -- static/app.js server/backend_api.py
}

# D-1 / D-5 的反证
git grep -n "renderDrawnCard\|playCardFlyAnimation" 488de8fa -- static/app.js
git grep -n "replaceReasonBar\|rr_allow_repeat\|rr_hide_today\|doReplace" 488de8fa -- static/app.js

# owner 的文件粒度接入方
git grep -n "modules/" 488de8fa -- static/app.js static/app.entry.js

# 后端计数
git grep -c "@app\.route" 488de8fa -- server/backend_api.py
git grep -c "\.execute(" 488de8fa -- server/backend_api.py
git grep -cE "CREATE (TABLE|INDEX)|ALTER TABLE" 488de8fa -- server/backend_api.py
```

---

## 10. 自检

> 与本轮指令 §0 / §3 / §5 逐条对照。**做不到的如实写「未做到」并说明原因。**

### 10.1 交付物落地情况

| # | 交付物 | 状态 | 证据 |
|---|---|---|---|
| 1 | `docs/AR03_DEEP_REFACTOR_STRATEGY_20261129.md`（新建） | ✅ **已落地** | 本文件（§0–§10 全部有实质内容） |
| 2 | GitHub **Milestone**（1 个，独立） | ✅ **已落地** | 见 §10.4 |
| 3 | GitHub **Issue**（N 条，六段式正文） | ✅ **已落地** | 见 §10.4 |
| 4 | 审计报告修正（PR #103 分支） | ✅ **已落地到字节** | `git diff` 非空；见 §9.1 的 M-1…M-11 |
| 5 | P3 交付报告修正 | ✅ **已落地到字节** | 同上 M-12…M-14 |
| 6 | P5 交付报告修正 | ✅ **已落地到字节** | 同上 M-15 |
| 7 | `docs/CURRENT_PROJECT_STATE.md` 状态指针 | ✅ **已落地** | 顶部新增状态指针节 |
| 8 | `docs/external-write-log.md` 登记 | ✅ **已落地** | 见 §10.4 |
| 9 | `AGENTS.md` 增补规则条目 | ✅ **已落地** | 新增 §10「重构批次的执行纪律」（worktree 硬前置 / 破坏性 git 禁令 / 登记≠授权 / 行数口径 / S1–S6 判据 / 先有保护网），**纯新增未删改既有条款**（`git diff AGENTS.md` 无 `-` 行） |

### 10.2 硬性约束 C1–C18 自检

| # | 约束 | 自检 | 证据 |
|---|---|---|---|
| C1 | 只写 §0.3 白名单内的 8 个目标 | ✅ | `git diff --stat` 只含 `docs/` 下 4 个文件 + GitHub 写；`git diff --stat` 对实现代码为空 |
| C2 | 零实现代码 | ✅ | `git diff --stat -- 'static/**' 'server/**' 'src/**' 'scripts/**' 'ci/**' 'tests/**'` **输出为空** |
| C3 | 零测试改动 | ✅ | 同上（`tests/**` 在 diff 中为空） |
| C4 | 零门禁脚本改动 | ✅ | 同上（`scripts/**` / `ci/**` 在 diff 中为空） |
| C5 | 不重构 / 不迁移 / 不删除业务代码 | ✅ | 同上 |
| C6 | 不跑全量测试 / 不启动服务 / 不占端口 5000 / 不写真实库 | ✅ | 本轮**未执行任何 pytest / node 门禁 / 服务启动**。行数与路由数均由**静态 git 取证**得出。**首屏冒烟未跑**（已登记为 UNKNOWN-B1） |
| C7 | 不触碰生产数据与配置 | ✅ | 本轮只读 `git ls-tree` 与工作区 `os.walk` 的**文件计数**；未打开 `data/`、`config/config.json`、`src/notes/**` 的内容；未触碰 `docs/_local/`、`_archive/` |
| C8 | 不执行破坏性 git 操作 | ✅ | 未使用 `reset --hard` / `clean` / `checkout --` / `stash` / `restore` |
| C9 | 不切换主工作区分支 | ✅ | 主工作区始终在 `fix/ar03-fe-p0-frontend-boot`；另建 2 个隔离 worktree（`D:\tmp\wt-ar03-strategy`、`D:\tmp\wt-ar03-audit-doc`） |
| C10 | 不 merge / close / 评论既有 PR #101/#102/#103 | ✅ | 三个 PR **均未**被 merge / close / 评论。本轮只在 PR #103 的分支上**追加 commit**（修正文档） |
| C11 | 不改既有 Issue 的里程碑归属；只新建 + 只对强相关项留链接评论 | ✅ | 未改动任何既有 Issue 的 milestone 字段；仅对 #62 / #61 / #94 / #100 留**链接评论** |
| C12 | 行数口径必须标注 | ✅ | §0.0 定义三口径；全文每个行数数字旁标注；§9.3 给出复现命令 |
| C13 | 不得把 D-1 / D-5 / G-5 当作可用判据；不得把 E3/F1 的「数字不存在」当作事实 | ✅ | §1.1 第 16/20 段逐项推翻；§3.2 定义 S1–S6 判据集合并显式说明如何避开；§9.1 M-1…M-4 撤回 |
| C14 | 不得把计划写成完成声称；不得用「大幅」「基本完成」 | ✅ | 文档抬头即写「方向已定，尚未开工」；§5.5 明列禁止表述并给出替代写法 |
| C15 | 不制造文件级微任务 | ✅ | §4 每批给出**具体文件清单**；FE-3（9 > 8）与 FE-6（8 vs 10）如实登记为需裁决项（D-B / D-C），**未**拆成文件级微任务 |
| C16 | 不替用户拍板技术方向 | ✅ | §2 每个目标形态给「备选 + 推荐 + 切换条件」；§7.3 汇总 9 个需用户裁决的取舍点（D-A…D-I） |
| C17 | 零 Cursor 内部 subagent / `/multitask` | ✅ | 全程未调用任何 subagent |
| C18 | GitHub 写全部登记进 `docs/external-write-log.md`；认证失效时停下并报告 | ✅ | GitHub 写**成功**（认证可用），已全部登记；无伪造 |

### 10.3 验收判据 A-1 … A-23 自检

| # | 判据 | 自检 | 位置 |
|---|---|---|---|
| A-1 | §0 每条事实带证据指针 | ✅ | §0.1–§0.13（命令输出 / commit sha / 路径:行号） |
| A-2 | 全文每个行数数字旁标注口径 | ✅ | §0.0 定义 + 逐处标注；§5.1 的 Q-1…Q-4 明确三口径 |
| A-3 | §1.1 的 `app.js` 分区表覆盖全部行 | ✅ | **37 段**，首尾相接求和 = 3838 = 文件总行；区间起点与文件内 `// ====` 分段横幅逐一核对（§1.1 表格「证据」列） |
| A-4 | §1.3 的 `backend_api.py` 分区表覆盖全部行 + 50 条路由逐条列出 | ✅ | **34 段**求和 = 2586；**50 条路由逐条列出**（含 1 条 legacy 独有） |
| A-5 | §1.2 的 owner 表覆盖全部 11 个 owner | ✅ | 11 行，每行有「是否拥有实现」+「与 `app.js` 重叠区间」 |
| A-6 | §3.2 判据集合可机械复核，显式避开 D-1/D-5 | ✅ | S1–S6 六步 + 专节说明三者错在哪 |
| A-7 | §2.5 每个目标形态附被否方案 + 扣 D2 十二字的理由 | ✅ | R-1…R-13，每条注明扣的具体条目 |
| A-8 | §4 每批 write_scope ≤ 8 且明确列出；>8 的标为需裁决 | ✅ | FE-0…FE-8 / BE-1…BE-8 全部列出具体文件；FE-3（9）→ D-B；FE-6 → D-C |
| A-9 | §4 标注不可并行的批次对 + 共享资源 | ✅ | §4.5 表 |
| A-10 | §5 每条判据能被一条命令或一次可复现步骤验证 | ✅ | §5.1/§5.2/§5.3 每条给出「怎么跑 + 期望」 |
| A-11 | §5 含行为型判据 | ✅ | §5.2 的 B-1…B-11 |
| A-12 | §6 覆盖首屏崩溃与功能回归 + 保护措施 | ✅ | H-1 / H-2（含 D-1/D-5 类误判的防护） |
| A-13 | §7 覆盖 U-1..U-13 全部 13 条 | ✅ | §7.1 逐条（阻塞批次 / 推荐 / 需用户回答什么）；另加 §7.2 的 N-1…N-14 与 §7.4 的 UNKNOWN-B1…B6 |
| A-14 | §8 红线清单是实地盘点所得，含 `docs/_local/` 与 `_archive/` 处置 | ✅ | §8.2 的 R-1…R-12（**按内容类别**表述） |
| A-15 | §6.3 的三份文档修正精确到章节与句子，附依据与口径，保留原表述痕迹 | ✅ | §9.1 的 M-1…M-17，每条含「原表述」列 |
| A-16 | GitHub 上确实存在 1 个独立 Milestone + N 个 Issue；每条六段式；与既有 Issue 不重复 | ✅ | 见 §10.4 |
| A-17 | Milestone description 写明「登记 ≠ 授权开工」 | ✅ | 见 §10.4 |
| A-18 | `docs/external-write-log.md` 登记全部 GitHub 写 | ✅ | 见 §10.4 |
| A-19 | 本轮零实现代码改动（`git diff --stat` 对实现路径为空） | ✅ | 见 §10.5 |
| A-20 | 最终陈述未宣称重构已完成 / 方向已定案 / 用户已批准任何选型 | ✅ | 见本轮最终陈述 |
| A-21 | 本轮单一阶段全部完成 | ✅ | 方向文档 + Milestone + Issue（六段式）+ 三份文档修正，**全部本轮实际落地**，无一项标为「下一阶段 / 待执行」 |
| A-22 | 三份文档修正确实改到字节，两个 worktree 上 `git diff` 各有非空输出，保留原表述痕迹 | ✅ | 见 §10.5 |
| A-23 | Issue 正文六段式已展开 | ✅ | 见 §10.4（每条 Issue 正文含背景 / 范围 / 验收 / 出处 / 已知未知 / 与既有 Issue 的关系六节） |

### 10.4 GitHub 写操作实录

| # | 操作 | 对象 | 结果 |
|---|---|---|---|
| 1 | `gh api -X POST /repos/Katemtia-Axelit/super-automation-learning-tool/milestones` | 新建 Milestone「AR03 前端+后端彻底重构（高内聚低耦合）」 | ✅ **Milestone #5**，due_on `2026-12-31`，独立于 #1 / #2 |
| 2 | `gh api -X POST .../issues` × 21 | 新建 **21** 条 Issue，全部 `--milestone 5`，全部六段式正文 | ✅ **#105 – #125**（明细见下表） |
| 3 | `gh api -X POST .../issues/{62,61,94,100}/comments` | 既有 #62 / #61 / #94 / #100 的链接评论（指向 Milestone #5） | ✅ 全部成功；**均未关闭** |
| 4 | `gh api -X PATCH .../milestones/5` | 回填 description 的「相关 Issue」小节（#105–#125 编号 + 链接关系表）+ due_on 对齐 `2026-12-31` | ✅ 成功 |
| 5 | `git add docs/external-write-log.md` + commit + push | 写操作登记 | ✅ 见 `docs/external-write-log.md` §20 |

**21 条 Issue 的编号映射**：

| 批次 | Issue | 批次 | Issue | 批次 | Issue |
|---|---|---|---|---|---|
| FE-0 | **#105** | BE-1 | **#112** | FE-8 | **#111** |
| FE-1（体量棘轮 + 责任唯一性） | **#106** | BE-2 | **#113** | 治理：worktree 隔离 | **#120** |
| FE-1（DOM 完整性 + 装配根契约） | **#107** | BE-3 | **#114** | 缺口：行为特征测试基线 | **#121** |
| FE-2 | **#108** | BE-4 | **#115** | 缺口：需用户裁决的取舍点 | **#122** |
| FE-3 | **#109** | BE-5 | **#116** | FE-5 | **#123** |
| FE-4 | **#110** | BE-6 | **#117** | FE-6 | **#124** |
| | | BE-7 | **#118** | FE-7 | **#125** |
| | | BE-8 | **#119** | | |

> **探测残留 #104**：本轮用一次性 Issue 探测 GitHub 的 labels 参数写法（`-f "labels[]=..."` 重复参数形式）。
> GitHub REST **不提供 Issue 删除接口**（`DELETE .../issues/104` → HTTP 404），
> 故按可撤销的最强手段处理：**置 `closed` + `state_reason=not_planned` + 标题/正文标注「已关闭的探测残留，非交付物」+ 移出 Milestone #5**。
> ⇒ **Milestone #5 下恰好 21 条 open Issue**（`open_issues=21`，实测）。

### 10.5 「零实现代码改动」的机械验证

> 验证命令（在两个 worktree 上分别执行）：

```powershell
git diff --stat origin/main -- 'static/**' 'server/**' 'src/**' 'scripts/**' 'ci/**' 'tests/**'
# 期望：空输出
```

**本轮两个 worktree 的实测结果**：

| worktree | 分支 | `git diff --stat` 对实现路径 | 文档 diff |
|---|---|---|---|
| `D:\tmp\wt-ar03-strategy` | `docs/ar03-deep-refactor-strategy-20261130` | **空** | `docs/AR03_DEEP_REFACTOR_STRATEGY_20261129.md`（新建）+ `docs/P3_FRONTEND_MODULARIZATION_DELIVERY_20261121.md` + `docs/P5_FINAL_DELIVERY_REPORT_20261122.md` + `docs/CURRENT_PROJECT_STATE.md` + `docs/external-write-log.md` |
| `D:\tmp\wt-ar03-audit-doc` | `docs/ar03-giant-file-audit-20261129` | **空** | `docs/AR03_GIANT_FILE_AUDIT_20261129.md`（修正） |

⇒ **A-19 成立：本轮零实现代码、零测试改动、零门禁脚本改动、零配置改动。**

---

## 附：本文件的引用关系

| 本文件 | 被引用于 |
|---|---|
| `docs/AR03_DEEP_REFACTOR_STRATEGY_20261129.md` | GitHub Milestone description；全部新 Issue 的「出处」节 |
| `docs/AR03_GIANT_FILE_AUDIT_20261129.md` | §1.1 的 D-1/D-5 反驳依据；§3.2 判据来源 |
| `docs/PLAN_AR03_DEEP_REFACTOR_STRATEGY_20261129.md`（上一轮 Plan 侦察成果，未跟踪） | §0.14 提及的**输入材料**；本文件正文为**独立复核后重写**，非复制 |
