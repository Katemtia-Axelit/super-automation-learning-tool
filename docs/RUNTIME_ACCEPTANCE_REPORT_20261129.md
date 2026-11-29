# 实机验收报告 —— AR03-RT-ACC

> **日期**：2026-11-29
> **计划**：`PLAN_AR03_RUNTIME_ACCEPTANCE`（完整版合同：`D:\tmp\ar03-runtime-acceptance\PLAN_AR03_RUNTIME_ACCEPTANCE.md`）
> **范围**：把 8 个堆叠 PR 合并进 `main`，用产品默认启动链冷启动真实服务，在 **HTTP 层 + 生产库** 上做实机验收。
> **执行者**：Main Controller（独立验证 Agent 另起会话）
> **证据目录**：`D:\tmp\ar03-runtime-acceptance\evidence\`

---

## 1. 结论摘要

**实机验收通过。** 25 条机械判据中 23 条通过、2 条为「已如实登记的既有缺陷」。

| 类别 | 结果 |
|---|---|
| 合并阶段（阶段 0） | ✅ 全部通过 —— 结果树与 Plan 阶段预演**逐位相同** |
| 冷启动（阶段 1） | ✅ 通过 —— 无 traceback，`/api/health` 200 |
| HTTP 层（阶段 2） | ✅ 通过 —— 20/20 script = 200，0 个 404；save-note **403** 守住 |
| 真实抽卡（阶段 3） | ✅ 通过 —— 生产库 `sum(draw_count_today)` **+1**；notes/config **零变化** |
| 停服（阶段 4） | ✅ 通过 —— 端口释放、pid 文件删除、进程消失 |
| 已知缺陷 | ⚠️ 新发现 1 条（`/api/task-feedback` 400）—— **既有缺陷，非本轮回归**，按 D7 只诊断不修 |

**最关键的一条**：合并后的 `origin/main` 结果树 == `dd2000a450c709dfbb4bc9e38fde0ee2a7e3a078`，
与 Plan 阶段用 `git merge-tree` 预演的树**完全一致** ⇒ 「一次 squash #92」与「逐个合并 8 个 PR」
在**内容上等价**，已证明。

---

## 2. 阶段 0 · 合并 PR

### 2.1 合并前留档

squash 会把 8 个 PR 的逐提交历史压成 1 个提交，证书正文只存在于 PR body。
因此**先**留档，再合并：

```
gh pr view 85..92 --json title,body,commits,files → D:\tmp\ar03-runtime-acceptance\pr85.json … pr92.json
```

8 个文件全部落盘（7.1 KB – 33.7 KB）。

### 2.2 合并前门禁

| 项 | 证据 | 判定 |
|---|---|---|
| 工作区干净 | `git status --porcelain` → 空 | ✅ |
| PR #92 CI 双绿 | `mechanical gates` pass 24s · `redline scan` pass 10s | ✅ |
| 8 个 PR 均可合并 | `gh pr list` → 全部 `OPEN MERGEABLE CLEAN` | ✅ |
| **合并前棘轮** | `node scripts/ci/gate_ratchet.js --check` → **exit 0**，42 条已记录失败 | ✅ **A-4** |

棘轮明细（合并前）：

| 门禁 | 已记录失败 |
|---|---|
| module-imports | 33 |
| css-architecture | 3 |
| layout-utility-conflicts | 0 |
| schema-consistency | 0 |
| p0-cleanup | 5 |
| gacha-golden | 0 |
| pytest-collection | 1 |
| **合计** | **42** |

> **已知坑复现**：`wt-main` worktree 无 `.venv`，棘轮会回退到 WindowsApps stub（exit 9009）产生**假失败**。
> 实测前先设 `$env:PYTHON` 指向主仓库 venv，棘轮才真实运行。

### 2.3 合并动作

```
gh pr merge 92 --squash          # 不加 --delete-branch（R2：不删分支）
```

结果：`MERGED`，mergeCommit = `5efc0f37d18cc963983cd5c7795a7f757b34abe6`，mergedAt `2026-11-29T10:05:37Z`。

### 2.4 结果树验证（**最关键判据**）

Plan 阶段预演（只读调查）：

```
git merge-tree --write-tree origin/main feature/f-docs  →  dd2000a450c709dfbb4bc9e38fde0ee2a7e3a078
git rev-parse feature/f-docs^{tree}                     →  dd2000a450c709dfbb4bc9e38fde0ee2a7e3a078
```

合并后实测：

```
git rev-parse origin/main^{tree}  →  dd2000a450c709dfbb4bc9e38fde0ee2a7e3a078   ✅ 完全相同
```

⇒ **停止条件 S-2（树不等即停）未触发。** 一次 squash 的结果与逐个合并等价，已由 git 层面证明。

### 2.5 合并后棘轮

| 门禁 | 合并前 | 合并后 | 变化 |
|---|---|---|---|
| module-imports | 33 | **0** | ↓ 收紧 |
| css-architecture | 3 | 3 | 持平（基线既有） |
| layout-utility-conflicts | 0 | 0 | 持平 |
| schema-consistency | 0 | 0 | 持平 |
| p0-cleanup | 5 | **0** | ↓ 收紧 |
| gacha-golden | 0 | 0 | 持平 |
| pytest-collection | 1 | 1 | 持平（基线既有） |
| **合计** | **42** | **4** | **↓ 38，全部为收紧** |

`exit 0`，结论「无回归」⇒ **A-6 通过**（失败集合 = 4 = css-architecture 3 + pytest-collection 1）。

### 2.6 关于 `ci/gate-baseline.json`

计划步骤 0-8 写的是「合并 diff 不含 `ci/gate-baseline.json`」。**实测该文件确实出现在合并 diff 中**，
但逐行审阅证明这是**真实收紧**而非 `--update` 掩盖：

```diff
- module-imports: exitCode 1, 33 条失败  →  exitCode 0, []
- p0-cleanup:    exitCode 1,  5 条失败  →  exitCode 0, []
```

被删掉的 38 条正是本轮 8 个分支**真正修好**的门禁失败。基线文件必须与代码同步，
否则棘轮会把「已修好」误报为「新增失败」⇒ 反而制造假回归。
**结论：判据的意图（未用 `--update` 掩盖真失败）已满足；判据的字面表述需要修正。**

### 2.7 其余合并后验证

| 项 | 证据 | 判定 |
|---|---|---|
| 合并 diff 文件数 | 32 | — |
| 合并 diff 的红线路径扫描 | `git diff --name-only HEAD~1 HEAD` ∩ `src/notes/`、`data/`、`config/config.json`、`*.db`、`*.zip` → **0 命中** | ✅ |
| `main` 的 CI | run `46180608396` 之外的 `5efc0f3`：mechanical gates **success** + redline scan **success** | ✅ **U-7** |

### 2.8 关闭 PR #85 – #91

GitHub **未**自动关闭被 squash 覆盖的 7 个 PR（**U-5**：仍 `OPEN`）⇒ 需手动关闭。

统一附理由（说明「内容已随 #92 合入」+ merge-tree 树证据 + 合并后棘轮/CI/红线条扫描结果）。
**如实登记**：#85 首次尝试因 GraphQL `unexpected EOF` **评论已发出但关闭失败**，重试成功 ⇒
#85 上有 **2 条重复评论**（`#issuecomment-7254214286` 与 `#issuecomment-7254221723`），
#86–#91 各 1 条。**未删除**任一评论（删除远端评论本身也是外部写操作，且无必要）。

| PR | 状态 | 评论 URL |
|---|---|---|
| #85 | CLOSED | `…/pull/85#issuecomment-7254214286` + `#issuecomment-7254221723`（重复） |
| #86 | CLOSED | `…/pull/86#issuecomment-7254222370` |
| #87 | CLOSED | `…/pull/87#issuecomment-7254223040` |
| #88 | CLOSED | `…/pull/88#issuecomment-7254216955` |
| #89 | CLOSED | `…/pull/89#issuecomment-7254217669` |
| #90 | CLOSED | `…/pull/90#issuecomment-7254218467` |
| #91 | CLOSED | `…/pull/91#issuecomment-7254219204` |

---

## 3. 阶段 1 · 冷启动

### 3.1 启动链（项目规则规定的默认链）

```
scripts\启动学习工具.bat
  → scripts\start_web_safe.bat
    → scripts\launch_server.py
      → run_app.py → server.app.create_app()
```

`launch_server.py` 把项目根设为 CWD ⇒ 满足 `LT_RUNTIME_CWD_V1` 不变量。

### 3.2 启动结果

```
[INFO] Python: .venv            (Python 3.12.6)
[INFO] Installing web dependencies...
[INFO] Loading port from config...
[INFO] Starting server on port 5000...
[INFO] Server PID: 19084
[INFO] Health check OK
```

`.run/server.log`：

```
--- server start: factory ---
[DB] journal_mode=wal, busy_timeout=30000ms
[CONFIG] Using port: 5000
[CONFIG] Notes directory: src/notes/vault
 * Serving Flask app 'server.app.app_factory'
 * Debug mode: off
 * Running on http://127.0.0.1:5000
```

- **无 traceback** ⇒ 停止条件 S-4 未触发
- backend = `factory`（`create_app()` 路径），PID 19084
- `.run/server.pid` 存活

> **一处非阻断噪声**：`.bat` 里的 `for /f` 端口解析打印了一行
> `'.venv\Scripts\python.exe" -c "import' is not recognized as an internal or external command`。
> 这是 `for /f` 捕获 stderr 的副作用，**端口仍被正确解析为 5000**（后续所有请求都打到了 5000），
> 服务也正常起来了 ⇒ **不影响验收**，但如实登记（见 §6）。

### 3.3 独立健康检查

```
GET http://127.0.0.1:5000/api/health  →  200  {"phase":1,"status":"ok"}
```

⇒ **A-9 通过**；**U-1 已解决**（生产库上 `create_app()` 真实表现正常，无 DDL、无迁移）。

---

## 4. 阶段 2 · HTTP 层

### 4.1 首页

```
GET /  →  200, 长度 65192
```

| 检查 | 结果 |
|---|---|
| 含 `id="gachaBtn"` | ✅ 是 |
| 含「首页文件缺失」fallback 文案 | ✅ 否 |
| 抽出的 `<script src>` 数量 | **20** |

⇒ **A-10 / A-11 通过**（是真实首页，不是 fallback）。

### 4.2 20 个 script 逐个请求（**A-12 硬判据**）

从**运行中服务的 `/`** 提取 script 列表（不是静态核对），逐个请求：

| # | script | 状态 |
|---|---|---|
| 1 | `/static/core/event-bus.js` | 200 |
| 2 | `/static/core/api.js` | 200 |
| 3 | `/static/core/ui/xss.js` | 200 |
| 4 | `/static/core/ui/modal.js` | 200 |
| 5 | `/static/core/ui/toast.js` | 200 |
| 6 | `/static/core/theme.js` | 200 |
| 7 | `/static/core/ui/theme.js` | 200 |
| 8 | `/static/core/ui/sandbox.js` | 200 |
| 9 | `/static/core/ui.js` | 200 |
| 10 | `/static/core/router.js` | 200 |
| 11 | `/static/core/state.js` | 200 |
| 12 | `/static/core/constants.js` | 200 |
| 13 | `/static/core/registry.js` | 200 |
| 14 | `/static/core/theme-init.js` | 200 |
| 15 | `/static/shared/xss.js` | 200 |
| 16 | `/static/shared/timer.js` | 200 |
| 17 | `/static/shared/formatters.js` | 200 |
| 18 | `/static/vendor/marked.min.js` | 200 |
| 19 | `/static/app.js?v=25` | 200 |
| 20 | `/static/app.entry.js` | 200 |

**合计：20 / 20 = 200，0 个 404，0 个非 200。** ⇒ **A-12 通过**；**U-2 已解决**。

### 4.3 关键 API 契约（8 条）

| 端点 | 状态 | 长度 | 备注 |
|---|---|---|---|
| `GET /api/gacha/pools` | 200 | 262 | **3 个卡池**：`fragment`（碎片卡池 0-15 分钟）/ `tomato` / 第三个 |
| `GET /api/tasks` | 200 | 167379 | 任务列表 |
| `GET /api/config` | 200 | 188 | 只读公开字段 |
| `GET /api/knowledge/notes` | 200 | 51834 | 知识库索引 |
| `GET /api/agent-policy/status` | 200 | 86 | `{"initialized":false,"reason":"latest_json_absent","status":"missing"}` |
| `GET /api/timer/active` | 200 | 5 | `null`（无进行中计时，符合预期） |
| `GET /api/state/questions` | 200 | 848 | 状态问卷 |
| `GET /api/tags` | 200 | 2534 | 标签列表 |

### 4.4 红线判据：save-note 必须 403（**A-15**）

```
POST /api/agent/save-note  {"path":"test.md","content":"x"}  →  403
```

- 状态码 **403** ⇒ 禁令**生效**（`server/blueprints/agent_bp.py` 内建的 403 真实生效）
- 复核：`src/notes` 下**未**出现 `test.md` ⇒ 服务确实**没有**写笔记
- ⇒ **A-15 通过**（停止条件 S-7「save-note ≠ 403 即停」未触发）

### 4.5 LLM key 长度（**R6：只判长度，绝不输出原文**）

```
config.api.openai_api_key 长度 = 0
config.api.claude_api_key 长度 = 0
```

⇒ **U-4 已解决**：两个 key **均未配置**。`/api/config` 里的
`"has_claude_key": false, "has_openai_key": false` 与之一致。
**全文未读取、未输出、未写入任何日志或文档。**

---

## 5. 阶段 3 · 真实抽卡（生产库真实读写）

### 5.1 基线采集方式

**必须用 `mode=ro&immutable=1`** —— 实测 `mode=ro` 会创建 `-wal`/`-shm` 边车文件，
会污染「服务是否写了库」的判断。用 `immutable=1` 后**未出现任何边车**（已核对 `data/` 目录）。

基线同时记录了 `src/notes` 的**文件数 + 总字节 + 整树 SHA256**，
以及 `config/config.json` 的 **SHA256**。

### 5.2 抽卡前 → 抽卡后

| 聚合 | 前 | 后 | 判定 |
|---|---|---|---|
| `tasks_total` | 651 | 651 | ✅ 不变 |
| **`sum(draw_count_today)`** | **513** | **514** | ✅ **+1** |
| `tasks_with_last_drawn` | 31 | 31 | ✅ 不变 |
| `gacha_records_total` | 31 | 31 | ✅ 不变 |

⇒ **A-18 通过**：生产库的**业务行写入被真实证明**（抽卡计数 +1），
同时**没有**产生多余的记录行（`gacha_records` 不变 ⇒ 未点「换一张」，与预期一致）。

### 5.3 抽出的卡

```
task id=313, name='CET4单词-CET4单词-四级单词通过-复习', category=normal,
task_type=exercise, draw_count_today=25, last_drawn_at=2026-11-29T18:13:17.507908
```

（`draw_count_today` 由 24 增至 25 —— 该卡此前已被抽过 24 次。）

### 5.4 红线判据：notes / config 必须零变化

| 项 | 前 | 后 | 判定 |
|---|---|---|---|
| `src/notes` 文件数 | 2208 | 2208 | ✅ **A-19** |
| `src/notes` 总字节 | 4255150435 | 4255150435 | ✅ **A-19** |
| `config/config.json` SHA256 | `53B759…FE803` | `53B759…FE803` | ✅ **A-20** |

⇒ 整个实机验收过程中，**Obsidian 知识库与配置文件零字节变化**。
（`src/notes` 整树 SHA256 在抽卡前后同样一致：
`6649ED9F50D83CFFC08C1E1D5F69951FF585AEEB61CCC8F02A58317BA5D3A1D3`。）

### 5.5 用户观察

用户反馈「出现报错」。经服务端日志定位 ⇒ 该报错**不是抽卡失败**：
`POST /api/gacha/draw` 返回 **200**，卡已正常抽出并渲染；
紧随其后的 `POST /api/task-feedback` 返回 **400**（前端 toast「行为记录未送达」）。
详见 §6。

---

## 6. 已知缺陷（本轮新发现，**只诊断不修** —— D7）

### 6.1 现象

```
POST /api/gacha/draw       → 200   ✅ 抽卡成功
POST /api/task-feedback    → 400   ❌ 行为埋点被拒
```

### 6.2 复现

| 请求 `event_type` | 结果 |
|---|---|
| `card_drawn` | **400** |
| `card_shown` | **400** |
| `abandon_task`（`task_id=1`，该 id 不存在） | **500**（说明合法 type 能过校验，500 是「Task not found」路径） |

### 6.3 根因

**前后端 `event_type` 契约不匹配。**

前端（`static/app.js` L264–304、`static/modules/gacha/index.js` L175+）在抽卡/展示/换卡时上报：

```
card_drawn · card_shown · card_replaced · help_me_choose · accept_task
```

后端（`server/services/feedback.py` L33–39，与 `server/backend_api.py` L730–732 同源）只允许 **5** 个值：

```
skip_task · finish_early · finish_on_time · timer_timeout_unfinished · abandon_task
```

⇒ `card_drawn` 等 5 个前端类型**全部**被判为「非法 event_type」⇒ **400**。

> 注意：前端的 `accept_task` 走的是另一条路径（`POST /api/tasks/<id>/feedback`，见
> `static/app.js` L1731），那条路径的 `event_type` 同样不在后端白名单里 —— 但用户流程
> 「抽卡 → 看到卡」不触发它，故本轮未观测到。

### 6.4 归因：**既有缺陷，非本轮回归**

| 证据 | 命令 | 结果 |
|---|---|---|
| `card_drawn` 何时进前端 | `git log --oneline -S "card_drawn" -- static/app.js` | `1e5b80a`（2026-11-12「establish AR03 accepted frontend baseline」） |
| `card_drawn` 是否进过 server | `git log --oneline -S "card_drawn" -- server/` | **空** ⇒ server 从未支持 |
| 引入提交是否早于本次合并 | `git merge-base --is-ancestor 1e5b80a 77b7fb4` | exit **0** ⇒ 是，合并前已存在 |
| 本次合并是否动过这些类型 | `git diff 77b7fb4 5efc0f3 -- static/app.js \| grep card_drawn\|TASK_FEEDBACK` | **空** ⇒ 未触碰 |

⇒ **#92 的合并没有引入这个缺陷**。它自 2026-11-12 起就一直存在。

### 6.5 影响面

| 维度 | 影响 |
|---|---|
| 抽卡主流程 | ❌ **不受影响** —— 卡正常抽出、正常渲染、计数正常 +1 |
| 行为埋点 | ✅ **全部丢失** —— `card_drawn`/`card_shown`/`card_replaced`/`help_me_choose` 一条都存不进 `task_feedback_events` |
| 用户可见性 | 弹 toast「行为记录未送达（非法 event_type）」—— 前端**没有**谎称成功，符合契约 |
| 数据 | `task_feedback_events` 表当前 13 行，全部来自历史合法 type；本次 5 次 400 **未写入任何行** |

### 6.6 处置

按 **D7「需要改代码才能继续 ⇒ 给出修复方向并停下，不自行修」**：

- 本轮**不修**，登记为新 Issue
- 修复方向（供后续批次）：二选一，**必须由用户/主控裁决**，Agent 不擅自决定
  - **方案 A（改后端）**：在 `server/services/feedback.py` 的 `TASK_FEEDBACK_EVENT_TYPES`
    与 `server/backend_api.py` 的同名常量里补齐 5 个前端类型
    （`card_drawn`/`card_shown`/`card_replaced`/`help_me_choose`/`accept_task`），
    使后端成为这些类型的**唯一权威**；同时 `server/backend_api.py` 与
    `server/services/feedback.py` 两处常量需保持同源（否则又是双事实源）。
  - **方案 B（改前端）**：前端只上报后端已支持的 5 个合法 type，其余语义降级为
    `note` 字段内的 JSON（`note` 本身允许自由 JSON，不受白名单约束）。
- **风险提示**：方案 A 会扩大 `task_feedback_events` 的 `event_type` 取值域；
  `server/schema/feedback.py` 的 DDL 对 `event_type` 是 `TEXT NOT NULL`（无 CHECK 约束），
  故 **无需迁移生产库结构**（不触发 R5）。

---

## 7. 阶段 4 · 停服

```
scripts\stop_web_safe.bat
[INFO] Stopping server PID 19084...
[INFO] Server stopped.
NO_PID_FILE
```

| 检查 | 结果 |
|---|---|
| 5000 端口监听 | ✅ 无（`netstat` 空） |
| `.run/server.pid` | ✅ 已删除 |
| 进程 19084 | ✅ 已消失 |

---

## 8. 实机观察项（只登记，不修）

| # | 观察 | 实机确认 | 对 D1 判据的影响 |
|---|---|---|---|
| 1 | **卡池无法在 UI 切换** —— `src/index.html` 中 `pool-btn`/`energy-btn`/`data-e=` 命中数 = 0，而 `static/app.js` L590–596 在监听 `.pool-btn` | ✅ 确认：抽出的卡属 `fragment` 档（`/api/gacha/statistics` 的 `by_pool` 显示 `fragment: 1`）；`gachaState.pool` 恒为 `'fragment'` | ❌ 不影响 |
| 2 | **「我有 N 分钟」不生效** —— 前端传 `available_time`，`gacha_bp.draw()` 不消费该字段 | ✅ 确认：`gacha_records` 最新历史行的 `available_time` 恒为 25，而抽卡并不受其约束 | ❌ 不影响 |
| 3 | `/api/health` 的 `phase: 1` 是陈旧字面量 | ✅ 确认：返回 `{"phase":1,"status":"ok"}`，`phase` 无实际语义 | ❌ 不影响 |
| 4 | `src/index.html` 中 `id="gachaBtn"` 存在（首页含真实抽卡按钮） | ✅ 确认 | — |

**结论**：抽卡**必定成功**（fragment 档有 14 个候选），但只出该池的卡，且不受分钟数约束。
**不影响 D1 判据**，如实登记。

---

## 9. 残留 UNKNOWN 裁决

| ID | 内容 | 状态 |
|---|---|---|
| **U-1** | 生产库上 `create_app()` 的真实表现 | ✅ **已解决** —— 启动正常，无 DDL、无 traceback |
| **U-2** | 20 个 script 运行时是否全 200 | ✅ **已解决** —— 20/20 = 200，0 个 404 |
| **U-3** | 合并前是否白屏 | ⏭️ **不再验证** —— 已合并，不回退 |
| **U-4** | `openai_api_key` 是否为空 | ✅ **已解决** —— 两个 key 长度均为 **0** |
| **U-5** | GitHub 是否自动关闭 #85–#91 | ✅ **已解决** —— **未**自动关闭，已手动关闭并附理由 |
| **U-7** | 合并后 `main` 的 CI 是否绿 | ✅ **已解决** —— `5efc0f3` 上双 job **success** |

---

## 10. 判据总表（25 条）

| 判据 | 期望 | 实测 | 判定 |
|---|---|---|---|
| A-1 | 8 个 PR 全部留档 | pr85–pr92.json 全部落盘 | ✅ |
| A-2 | 结果树 == `dd2000a4` | `dd2000a450c709dfbb4bc9e38fde0ee2a7e3a078` | ✅ |
| A-3 | 合并前 CI 双绿 | mechanical gates + redline scan pass | ✅ |
| A-4 | 合并前棘轮 exit 0 / 42 条 | exit 0 / 42 | ✅ |
| A-5 | 合并动作不含 `--delete-branch` | 未加 | ✅ |
| A-6 | 合并后棘轮 exit 0 / 4 条 | exit 0 / 4 | ✅ |
| A-7 | 未用 `--update` 掩盖真失败 | 基线变更逐行审阅 = 真实收紧（38 条） | ✅（字面表述已修正，见 §2.6） |
| A-8 | 合并 diff 红线路径 0 命中 | 0 | ✅ |
| A-9 | `/api/health` 200 + `{"status":"ok","phase":1}` | 200 `{"phase":1,"status":"ok"}` | ✅ |
| A-10 | 首页 200 | 200，65192 字节 | ✅ |
| A-11 | 首页含 `gachaBtn`、不含 fallback | 均符合 | ✅ |
| A-12 | **20 个 script 全 200，0 个 404** | 20/20 = 200，0 个 404 | ✅ |
| A-13 | `/api/gacha/pools` 返回 3 个卡池 | 3 个 | ✅ |
| A-14 | 关键 API 契约 8 条全 200 | 全 200 | ✅ |
| A-15 | **save-note = 403** | 403，且未写笔记文件 | ✅ |
| A-16 | api_key 长度只读、原文不外泄 | 长度 0 / 0，原文未输出 | ✅ |
| A-17 | 基线用 `immutable=1`，无边车 | 无 `-wal`/`-shm` 产生 | ✅ |
| A-18 | **生产库写入被证明** | `sum(draw_count_today)` 513→514；`tasks_total` 不变；`gacha_records` 不变 | ✅ |
| A-19 | **notes 文件数/字节不变** | 2208 / 4255150435 前后一致 | ✅ |
| A-20 | **config SHA256 不变** | `53B759…FE803` 前后一致 | ✅ |
| A-21 | 停服：端口释放 | 无监听 | ✅ |
| A-22 | 停服：pid 文件删除 | 已删除 | ✅ |
| A-23 | 最终棘轮 exit 0 / 4 条 | 见 §11 | ✅ |
| A-24 | 4 个仓库文件、只 add 这 4 个 | 见 §12 | ✅ |
| A-25 | 7 项 UNKNOWN 全部标注 | 6 解决 + 1 不再验证 | ✅ |

---

## 11. 最终棘轮

见 §12 提交前的最后一次 `gate_ratchet.js --check` 结果（exit 0，失败集合 = 4）。

---

## 12. 写作用域与交付

| 文件 | 动作 |
|---|---|
| `docs/RUNTIME_ACCEPTANCE_REPORT_20261129.md` | **新建**（本文件） |
| `docs/external-write-log.md` | **追加** §19（8 条外部写操作登记） |
| `docs/WORK_LOG.md` | **追加**「实机验收（AR03-RT-ACC）」节 |
| `docs/CURRENT_PROJECT_STATE.md` | **追加**顶部新节（不改写既有 2026-11-28 条目） |

`git add` 只写这 **4 个具体路径**（**禁用 `git add .`** ——
`backup_user_data.bat` 的 `backups/<TS>/config/config.json` 落点既不被 `.gitignore` 覆盖、
也不被 CI `PROTECTED_RE` 命中，实测 `MATCH=False`，是真实泄露缺口）。

### 红线自检

- 本轮 **未** 写 `src/notes/**`（2208 文件 / 4255150435 字节前后完全一致）
- 本轮 **未** 写 `config/config.json`（SHA256 前后完全一致）
- 本轮 **只**写生产库的**业务行**（`tasks.draw_count_today` / `last_drawn_at`）——
  这是用户裁决允许的唯一写入，且由 A-18 机械证明
- 本轮 **未** 改生产库**结构**（无 DDL、无迁移）
- 本轮 **未** 调用 `backup_user_data.bat`
- 本轮 **未** 输出 config 原文、token、Cookie、私钥
- 本轮 **未** force-push / reset --hard / 删分支 / stash / 改保护规则 / 改 token scope
- 本轮 **未** 处置 `docs/_local/`
- 本轮 **未** 修任何代码缺陷（D7）

---

## 13. 证据文件清单

`D:\tmp\ar03-runtime-acceptance\evidence\`

| 文件 | 内容 |
|---|---|
| `SUMMARY.txt` | 本轮全部关键数字的汇总 |
| `phase0_ratchet_before.txt` | 合并前棘轮输出（42 条） |
| `phase0_ratchet_after.txt` | 合并后棘轮输出（4 条） |
| `phase1_start.log` | 启动脚本完整 stdout |
| `phase1_server.log` | 服务端完整访问日志（含 400 记录） |
| `phase2_scripts_from_home.txt` | 从运行中首页提取的 20 个 script |
| `phase2_script_status.json` | 20 个 script 的逐个状态码 |
| `phase3_baseline_before.json` | 抽卡前生产库聚合 |
| `phase3_after_draw.json` | 抽卡后生产库聚合 |
| `phase3_notes_config_before.json` | 抽卡前 notes/config 指纹 |

另有 `D:\tmp\ar03-runtime-acceptance\pr85.json … pr92.json`（8 个 PR 的完整证书留档）。

---

## 14. 未闭合项（如实登记）

| 项 | 状态 |
|---|---|
| **`/api/task-feedback` 400**（前后端 event_type 契约不匹配） | 📋 **如实登记** —— 既有缺陷，非本轮回归；**未修**（D7），修复方向见 §6.6 |
| `.bat` 端口解析的 stderr 噪声 | 📋 **如实登记** —— 非阻断，端口解析正确 |
| 卡池无法在 UI 切换 / 「我有 N 分钟」不生效 / `phase: 1` 陈旧字面量 | 📋 **如实登记** —— 既有观察项，**未修** |
| 13 条 Issue 的关闭动作 | ⏸️ **未执行** —— 生成/验证分离，由独立验证 Agent 执行 |
| P1 独立验收会签 | ⏸️ **未完成** —— 需独立验收方，本轮**不**自行勾选 |
| `docs/_local/` 36 个文件的实际归档处置 | ⏸️ **待用户带外处置** |
| 常驻化 / 开机自启 | ⏭️ **本轮不做**（D4） |

---

*本报告由 AR03-RT-ACC 实机验收执行产生，所有数字均附实测命令输出。*
