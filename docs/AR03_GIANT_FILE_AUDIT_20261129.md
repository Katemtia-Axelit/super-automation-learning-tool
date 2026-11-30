# AR03 巨型文件架构审查报告（2026-11-29）

> **性质**：只读架构审计（static analysis + git archaeology）。**本轮未修改任何产品代码、配置、测试、门禁脚本。**
> **唯一写入**：本报告文件本身。
> **审计基线**：`origin/main` = `488de8fa20940556f33eb6a260f64894f6c1b95e`（2026-11-29）。
> **分支**：`docs/ar03-giant-file-audit-20261129`
> **执行者**：AR03 Plan 会话

---

## ⚠️ 修正记录（2026-11-30）

> **本节由独立复核会话追加，保留全部原表述痕迹，未删改任何原章节的结论性文字。**
> **复核基线**：同为 `origin/main` = `488de8fa20940556f33eb6a260f64894f6c1b95e`。
> **取证方法**：`git cat-file blob <ref>:<path>` + Python 行解析（**不使用** PowerShell 的 `Get-Content | Measure-Object -Line`，它会丢空行）；行数三口径定义见 `docs/AR03_DEEP_REFACTOR_STRATEGY_20261129.md` §0.0。
> **配套文档**：`docs/AR03_DEEP_REFACTOR_STRATEGY_20261129.md`（重构方向与路线图）。

### 0.C 修正摘要（8 项）

| # | 修正对象 | 原表述 | 修正后 | 详见 |
|---|---|---|---|---|
| **C-1** | §3.1 / §3.3 / §8.2 / §8.4 E3 的「数字不存在」指控 | 「P3 的 3482 → 2935、P5 的 2685 在 git 全量历史中不存在，是捏造数字」 | **数字真实存在，是「计数口径不同」**。`92c92fa` = 总行 3801 / 非空行 3482 / 非空非注释行 2934；`179deeb` = 总行 2685 | §3.3 / §3.4 |
| **C-2** | §9.1 D-1（`renderDrawnCard` / `playCardFlyAnimation` 可删） | 「DOM id 命中 0 ⇒ 死代码可删」 | **撤回**。二者被区间外活代码调用：`renderDrawnCard` @ L914/L1179/L2196/L2440/L2706；`playCardFlyAnimation` @ L920/L2711 | §9.1 |
| **C-3** | §9.1 D-5 / §9.3 R-2 / §9.4 G-5（`replaceReasonBar` / `rr_allow_repeat` / `rr_hide_today` 可删；白名单三条已腐化） | 「DOM id 命中 0 ⇒ 死代码可删」；「白名单三条已腐化」 | **撤回**。三者由 `showReplaceReason()` @ L2359–L2375 **运行时 `createElement` / `innerHTML` 生成**；换卡链是活链路。白名单**符号存在且被调用**，腐化的是**理由措辞**，不是符号 | §9.1 / §9.3 / §9.4 |
| **C-4** | §8.3「模块化完成度 18% / 加上部分达成 40%」 | 精确百分比 | **伪精确，撤回**。行数加权法把「owner 未接线」记为 app.js 的 0 行贡献，权重无依据。改为**可数表** | §8.3 |
| **C-5** | §7.2 / §8.2 判据 12 与 §8.4 F3（P2 的「290/230 行薄别名」） | 「❌ 证伪：2586 行 / 50 路由 / 37 处 execute」 | **该条成立，本报告正确**。补口径：`.execute(` 共 **76** 处（其中 `cursor.execute` 37），另有 **10 个转发壳** | §7.2 / §8.2 |
| **C-6** | §0.2 权威行数表 | 未标口径 | 补口径：总行 / 非空行 / 非空非注释行 | §0.2 |
| **C-7** | §5.1 owner 裁定表（11 个 owner） | 目录粒度 | 补**文件粒度**：`gacha/presentation.js` / `timer/presentation.js` / `tasks/presentation.js` 另有引用方；`sleep/index.js` 在 `origin/main` 上零引用 | §5.1 |
| **C-8** | §9.1 D-6（`free-card/index.js` 988 行）/ §9.1 D-10 | 行数未标口径 | 订正为 **961 总行 / 776 非空非注释行**；`static/free-task.js` 961 + `static/bootstrap-first-card.js` 577 = **1538 总行** | §9.1 |

### 0.D 修正后的取证命令（可原样复现）

```powershell
# 行数三口径（勿用 Get-Content | Measure-Object -Line —— 它会丢空行）
$tmp = "$env:TEMP\blob.bin"
git cat-file blob '488de8fa:static/app.js' > $tmp
$lines = [System.IO.File]::ReadAllLines($tmp)
$lines.Count                                                        # 总行
($lines | ? { $_.Trim().Length -gt 0 }).Count                        # 非空行
($lines | ? { $t=$_.Trim(); $t.Length -gt 0 -and -not $t.StartsWith('//') }).Count   # 非空非注释行
```

```powershell
# D-1 的反证：两个函数被区间外活代码调用
git grep -n "renderDrawnCard" 488de8fa -- static/app.js
git grep -n "playCardFlyAnimation" 488de8fa -- static/app.js
```

```powershell
# D-5 / G-5 的反证：运行时生成的 DOM
git grep -n "replaceReasonBar\|rr_allow_repeat\|rr_hide_today\|doReplace" 488de8fa -- static/app.js
```

---

---

## 0. 事实基线（每条带证据指针）

### 0.1 仓库与基线

| 事实 | 证据 |
|---|---|
| 项目路径 | `D:\Axelit\.工作\trae\超级自动化学习工具` |
| 审计基线 commit | `git rev-parse origin/main` → `488de8fa20940556f33eb6a260f64894f6c1b95e` |
| 远端 | `https://github.com/Katemtia-Axelit/super-automation-learning-tool.git` |
| 基线 commit 主题 | `488de8f docs(acceptance): AR03-RT-ACC 实机验收报告 —— 8 PR 合入 main + 真实服务/生产库验收 (#93)` |
| 审计开始时工作区分支 | `docs/ar03-runtime-acceptance-20261129`（HEAD `794b7f0`） |
| **审计开始时工作区未提交改动** | `git status --porcelain` → 7 项：`M server/backend_api.py`、`M server/services/feedback.py`、`M static/app.entry.js`、`M static/app.js`、`M static/modules/gacha/index.js`、`M tests/characterize/test_gacha_frontend_a11y.py`、`?? scripts/verify_frontend_boot.js` |

> **工作区状态在审计过程中的变化（重要如实登记）**：
> 审计进行中，另一个会话（trace `7c92031a`，分支 `fix/ar03-fe-p0-frontend-boot`）在同一
> 工作区提交了 `2d4dc94`（"AR03-FE-P0 首屏崩溃修复 + 行为埋点白名单扩展"），
> 其中改动了 `static/app.js`（351 行变更）、`static/app.entry.js`、`static/modules/gacha/index.js`。
> **本报告的全部"当前状态"判断仍以 `origin/main`（`488de8fa`）为准**，该提交对 `origin/main` 无影响。
> 审计结束时工作区已切回 `fix/ar03-fe-p0-frontend-boot`，`git status --porcelain` 为空 —— 那 7 项改动已由该会话自行提交，**本会话未触碰、未 stash、未 reset**。

### 0.2 权威行数（`origin/main`，实测）

| 文件 | 行数 | 字节 | 取证命令 |
|---|---|---|---|
| `static/app.js` | **3838**（含尾换行则 3839 split） | 162,385 | `git show origin/main:static/app.js` |
| `static/app.entry.js` | **161** | 8,132 | 同上 |
| `server/backend_api.py` | **2586** | 99,047 | `git show origin/main:server/backend_api.py` |
| `src/index.html` | **970** | 67,692 | 同上 |

> ⚠️ **2026-11-30 口径补充（修正 C-6，保留原表述）**：上表的「行数」一律是 **总行**口径（`split('\n').length - 1`，与 `wc -l` 一致）。
> 为避免与 P1–P5 交付报告中的「非空行 / 非空非注释行」读数混淆，2026-11-30 复核补齐**三口径**实测（基线同为 `488de8fa`）：
>
> | 文件 | 总行 | 非空行 | 非空非注释行 |
> |---|---|---|---|
> | `static/app.js` | **3838** | **3512** | **2924** |
> | `server/backend_api.py` | **2586** | **2310** | **2169** |
>
> 取证命令见 §0.D。**后续引用本报告数字时必须标注口径。**
>
> ⚠️ **主控提示词 §2.2 给出的 `app.js` = 153.6 KB / 3658 行、`app.entry.js` = 230 行与本基线不符。**
> 实测：`origin/main` 的 `app.js` 为 **162,385 字节 / 3838 行**。
> 153.6 KB / 3658 行对应的是 **另一份工作区状态**（`stash@{0}` / `24d84958` 的 157,135 字节 / 3658 行），
> 属于在飞批次的中间产物，**不是 `origin/main`**。本报告一律以 `488de8fa` 为准。
> `app.entry.js` 在 `origin/main` 为 161 行，主控提到的 230 行是 `5efc0f3` 提交**之后**的
> 在飞批次版本（`2d4dc94` 加了 69 行）。

### 0.3 加载链（`origin/main:src/index.html`）

```
L941-956   13 个 <script src="/static/core/*.js">      classic，同步
L959-961    3 个 <script src="/static/shared/*.js">    classic，同步
L964        <script src="/static/vendor/marked.min.js">
L965        <script src="/static/app.js?v=25">         classic，162 KB，同步
L968        <script type="module" src="/static/app.entry.js">   ESM 装配根，deferred
```

### 0.4 owner 模块清单（`git ls-tree -r origin/main static/modules/`）

16 个文件 / 11 个 owner 目录：
`agent-readonly` / `config` / `free-card` / `gacha`（+`gacha/presentation.js`）/
`knowledge` / `prompts` / `schedule` / `sleep` / `state-assessment` /
`tasks`（+`tasks/editor.js` +`tasks/lifecycle.js` +`tasks/presentation.js`）/
`timer`（+`timer/presentation.js`）

---

## 1. 审查方法与口径

### 1.1 "巨型文件"定义（本报告的判据）

本报告采用**双层定义**，并分别给出结论：

- **L1 产品巨型文件**：仓库内**产品运行代码**（`static/`、`server/`、`src/`）中，
  单一文件同时满足「行数 ≥ 1500」且「字节 ≥ 60 KB」者。
  - 理由：这类文件是**运行时**被加载的（`index.html` script 标签 / Flask 入口 / 静态服务），
    其体量直接决定首屏解析成本、变更冲突面、审查成本与"责任归属"的模糊度。
- **L2 测试巨型文件**：`tests/` 下满足「行数 ≥ 1500」或「字节 ≥ 100 KB」者。
  - 单独评估（§7.4），**不与产品代码混谈**（对应开放问题 U-1）。
- **排除**：`node_modules` / `.venv` / `_archive/` / `vendor/` / `docs/`（非运行代码）/
  生成物（`tests/fixtures/*.json`）。

### 1.2 审计基线纪律

- 所有"当前状态"断言一律以 `git show origin/main:<path>` 取证。
- 工作区文件内容**不作为事实来源**（含在飞批次 `2d4dc94` 的改动）。
- 行数口径：统一取 `split('\n').length - 1`（去掉尾随空串），与 `wc -l` 一致。

### 1.3 取证命令清单（本报告每条结论都可复现）

```
git rev-parse origin/main
git show origin/main:static/app.js | node -e "...split('\n').length-1..."
git log --oneline --follow -- static/app.js
git log --format=%H --all -- static/app.js          # + 逐个 git show 取行数
git fsck --unreachable --no-progress                # 搜索游离 commit
git diff --numstat <A> <B> -- static/app.js
git grep -n "<pattern>" origin/main -- static/ src/ tests/
git grep -c "<id>" origin/main -- src/index.html
node scripts/check_module_imports.js                 # 门禁只读运行（exit 0）
node --check / vm.runInContext（静态语法与执行期探测）
```

### 1.4 未做的取证（按 D4 边界）

未启动服务、未跑浏览器、未跑 E2E、未跑全量测试套件。
需要运行期才能定性的结论一律进入 §10 UNKNOWN，不自行跑。

---

## 2. 架构意图还原：P1–P5 当时承诺了什么

### 2.1 P1 架构合同（`docs/P1_ARCHITECTURE_CONTRACT.md`，冻结 2026-11-20）

前端合同（§2）关键条款：

| 条款 | 原文要点 | 位置 |
|---|---|---|
| 微内核能力必须**真实存在** | `SAL.core.*` / `SAL.shared.*` 必须在 `app.js` **之前**加载；启动自检是**断言式**的 | §2.1 |
| 模块契约 | 每个 Feature 模块导出 `meta` / `mount` / `unmount`；`core/registry.js` 是唯一登记处 | §2.2 |
| 路由 | `core/router.js` 是真 hash 路由；`app.entry.js::wireNav()` **真正 dispatch** 到 registry 的 mount/unmount | §2.3 |
| **helper 唯一权威** | `escapeHtml` / `toast` / `showModal` / `closeModal` / `api` 唯一权威在 `core/`；classic 层只允许**纯委托 facade**；**「`static/app.js` 只保留这 5 个委托 facade，业务逻辑零改动」** | §2.4 |
| 模块边界可机械校验 | `check_module_imports.js` 5 类规则，含 `app-delegation`（5 个 helper 必须转发 `SAL.core.*`） | §2.5 |
| 模块清单（**冻结**） | 10 个模块，其中 `gacha` / `tasks` 是 Registry Feature，其余 8 个是 Owner 工厂 | §2.6 |

> **U-2 的答案（合同是否给出 app.js 目标行数）**：
> **合同中不存在 app.js 的目标行数，也不存在"app.js 应消失"的条款。**
> P1 §4「退役条件」表对 `static/app.js` 的**唯一**条目是：
>
> > | `static/app.js` 的 5 个 helper | 已是 `SAL.core.*` 委托 facade → **不退役**（inline handler 依赖这些全局名） |
>
> （`docs/P1_ARCHITECTURE_CONTRACT.md` §4 退役条件表）
>
> ⇒ **P1 合同只规定了 `app.js` 中 5 个 helper 的形态，从未规定 `app.js` 整体应缩到多少行。**
> 目标行数 **UNKNOWN**，本报告不自造目标值。

### 2.2 P1 迁移映射（`docs/P1_FEATURE_MIGRATION_MAP.md`）

前端 Micro Kernel 表（第 4 节）把 10 项「旧状态 → 新实现」标记为已完成，包括：

- `core/router.js` 从「仅导出 PAGES 常量（零路由能力）」→「真 hash 路由」
- `app.entry.js::wireNav()` 从「只 console.debug（**契约形同虚设**）」→「真正 dispatch 到 registry 的 mount/unmount」
- `app.entry.js::reportBoot()` 从「只打日志（**无失败信号**）」→「断言式自检」
- `core/state.js::createStore` 从「从未被任何生产代码调用」

> **注**：`app.js` 本身**不在** P1 迁移映射的"旧实现→新实现"表里。
> P1 的前端范围是**内核能力**，不是业务迁移。

### 2.3 P3 迁移映射（`docs/P3_FEATURE_MIGRATION_MAP.md`）—— 承诺最激进的一份

§0「阅读指引」给出**两条机械判定口径**：

> 1. **状态所有权**：一份状态有且只有一个 owner（闭包私有）…
> 2. **实现所有权**：一段业务实现有且只有一个落点；classic 层只保留**纯委托 facade**。
>
> **凡是"两边都有一份实现"或"两边各有一份状态"，都算迁移 未完成。**

§1 总览列出 P3-A…P3-F 六个切片的「迁移前 → 迁移后」：

| 切片 | 承诺 |
|---|---|
| P3-A 自由卡 | 全部在 `app.js`（≈800 行）→ `modules/free-card/index.js` 的 `createFreeCardOwner`；**`app.js` 只剩 7 个薄 facade** |
| P3-B 任务 | `app.js` 持有 3 个数组副本 → `modules/tasks/index.js` 的 `createTasksOwner` 闭包持有；`window.*` 退化为**只读实时 getter** |
| P3-C 计时器 | 两个 session getter / 两个 interval → 单一 `getSession` + 单一主节拍 `tickHandle`；**任务面板编排归位 `modules/timer/index.js`** |
| P3-D 内核 | `createDerivedMap` **首次真实启用**；格式化收敛为 `shared/formatters.js` **单一权威** |
| P3-E 边界 | `check_module_imports.js` 新增 4 类规则（含 `app.js` 白名单） |
| P3-F 装配根 | **`app.entry.js` = 唯一装配根**；**静态 import 全部 owner 模块**；`APP_SCOPED_MODULES = ['timer','gacha']` |

§7.4「装配根的收敛」明确写出装配接口表：
`__createFreeCardOwner` / `__setFreeCardOwner` / `__createTasksOwner` / `__setTasksOwner` /
`__createTimerOwner` / `__setTimerOwner` / `__getFreeCardOwnerSync` / `__getTasksOwnerSync` / `__getFreeCardOwnerSync`。

§8「未迁移的部分（如实记录）」把 `app.js` 的其余业务标为 ⏳ **部分保留**：

> | `app.js` 的其余业务 | ⏳ **部分保留** | `app.js` 仍是 `3482 → 2935` 行。剩余部分以 **DOM 适配器 / 纯 facade / 既有全局入口** 为主 |

### 2.4 P3 交付报告（`docs/P3_FRONTEND_MODULARIZATION_DELIVERY_20261121.md`）

- 声称 `app.js`：**3482 → 2935 行（−547）**
- 声称 `app.js` 剩余 2935 行的构成：DOM 适配器 / 纯 facade / 既有全局入口
- 声称：「**`app.js` 不可能无声地长胖**：任何新增的全局业务状态都会立刻红」

### 2.5 P5 交付报告（`docs/P5_FINAL_DELIVERY_REPORT_20261122.md`）§10 遗留项

原始措辞（逐字）：

> | 4 | 前端 `app.js`（2685 行 classic 全局） | 仍是 UI 主体；`modules/` 只接管了任务编辑器与抽卡 owner。剩余迁移不在 P5 范围 |

> **U-2b 的答案（这是「明确延期」还是「顺带带过」）**：
> **是明确延期，但延期的粒度是「一句顺带带过」** —— 措辞「剩余迁移不在 P5 范围」明确划出了边界，
> 但 **P5 报告没有指定任何后续里程碑编号**（无 P6 / 无 G15 编号 / 无 owner）。
> 对比同表第 3 项（`scripts/run_e2e_isolated.js` 的 `PYTHON` 默认值）明确写了「超出 P5 范围」，
> 而 app.js 那条既无 owner 也无后续里程碑。
>
> **对账（§3.3）：`app.js` 的行数在 P5「收尾」之后不但没降，反而从 3801 涨到 3838（+37）。**

### 2.6 五组重构总指令（`docs/AR03_FULL_PROJECT_REFACTOR_FIVE_GROUP_DIRECTIVE_20261120.md`）

前端目标分层原文：

> - app.js：**轻量入口和注册/启动，不再承载全部业务**。
> - core：API、Event Bus、State、Router、UI、常量等基础设施。
> - modules：按业务 Feature 自包含，公开 mount/unmount 契约。

前端交付物原文：

> - **将 app.js 中的业务逻辑迁入 Feature 模块，形成清晰 owner。**
> - Gacha、Tasks/Lifecycle、Timer、Schedule、Sleep/State（以当前真实产品行为为准）、Knowledge、Config/Agent 等现存业务边界逐项核对。
> - **app.js 收敛为入口/兼容 facade**；只有迁移和 parity 验收通过后才移除旧业务实现。

P3 对应条目：

> | P3 | 前端 Feature 模块拆分 + 双计时器合并 + 模块边界脚本 | 36/36 E2E |

最终目标：

> - 前端业务实际由 Feature modules 承担；core、event/state、router、shared、CSS **不是仅有空壳**。
> - 所有 Feature Matrix 条目均映射到新 owner，并有对应的 characterization / contract / integration 证据。

> ⇒ **五组指令的终态是「app.js = 入口/兼容 facade」。这是合同体系里最接近"目标形态"的表述，
> 但它同样没有给出行数。** 行数目标仍是 UNKNOWN，但**形态目标明确**：app.js 应只剩入口 + facade。

### 2.7 Loop 侧基线（`C:\Users\wn\.cursor\controller-loop\docs\AGENT_MODULAR_DEVELOPMENT_CONFIRMED_BASELINE_20261120.md`，只读）

该文档 §3.1 列出的 9 条「已确认的工程原则」中，与巨型文件直接相关的有：

- **原则 1「高内聚、低耦合」**：优先让模块拥有清晰职责和自己的内部实现；减少无业务语义的跨模块透传、共享可变状态和不必要的链式依赖。
- **原则 2「数据所有权优先」**：跨模块合同首先明确权威数据由谁拥有、谁有写权、谁只读；**避免多个模块同时成为同一权威数据的写入者**。
- **原则 4「机器能确定验证的约束尽量机器化」**：接口类型、依赖边界、契约测试、路径权限和 Git 事实应尽可能由代码、测试或脚本表达。

§6 的 P1–P9 疑点清单是**流程/治理**层面（Subagent 禁令、里程碑身份映射、Handoff 边界、Contract Freeze、Checkpoint、Watchdog、隔离验收、兼容性审计、Subcontroller 启用条件），
**没有任何一条直接讨论"巨型文件应缩到多大"或"app.js 怎么处理"**。

> ⇒ **U-5 相关结论**：Loop 侧基线**不构成** app.js 保留的决策依据，也**不构成** app.js 应删的决策依据。
> 它只提供了评价原则。

---

## 3. 实际发生了什么：git 考古与行数轨迹

### 3.1 关键发现：P1–P5 的五个里程碑 commit **从未修改过 `static/app.js`**

逐个里程碑 commit 的 `git show --stat`：

| 里程碑 commit | 主题 | 是否触及 `static/app.js` | 该 commit 中 `static/` 的新增文件 |
|---|---|---|---|
| `562f314` | P1 架构权威层与 Schema 唯一写者 | **否** | — |
| `594f0e4` | P2 服务与仓储分层及 legacy 收敛 | **否** | — |
| `92c92fa` | P3 前端 Feature 模块化与 owner 化 | **否** | `modules/free-card` `modules/gacha` `modules/sleep` `modules/tasks/{index,lifecycle,presentation}` `core/*` `shared/*` `free-task.js` `bootstrap-first-card.js` |
| `8305c6e` | P4 CSS 六层分层与主题收敛 | **否** | `css/*` `assets/*` |
| `05e29db` | P5 收敛交付、测试体系与文档入口 | **否** | — |

```
git diff --numstat 92c92fa^ 92c92fa -- static/app.js
→ (空输出)
```

`92c92fa`（P3）的全部 29 个文件里，**`static/app.js` 不在其中**；它做的事是
**新增** 3109 行 owner 模块代码（`git show --stat` 显示 `6 files changed, 3109 insertions(+)`，全部是 `A` 状态的新文件）。

> ⇒ **P3 承诺的「`app.js` 3482 → 2935（−547）」在 git 历史中不存在对应的 diff。**

### 3.2 `static/app.js` 完整行数轨迹（全量 refs + 全部游离 commit）

| commit | 日期 | 主题 | `app.js` 行数 |
|---|---|---|---|
| `6a7c5b9` | 2026-06-05 | 初始提交 | 2291 |
| `b64c2a7` | 2026-06-05 | 被动状态采集系统 | 2307 |
| `8f31d34` | 2026-06-05 | 温情心理安抚版反馈弹窗 | 2355 |
| `b415b5b` | 2026-06-05 | 抽卡后禁用抽卡按钮 | 2406 |
| `63b8c44` | 2026-06-05 | 抽卡页增加开始按钮 | 2456 |
| `801deb5` | 2026-06-05 | 计时器暂停/继续 | 2519 |
| `bb6de67` | 2026-06-05 | 页面刷新恢复计时器 | 2575 |
| `3c42a5b` | 2026-06-05 | 计时器改倒计时 | 2647 |
| `43b4f62` | 2026-06-05 | 简化抽卡页面 | 2644 |
| `11dea7c` | 2026-06-05 | 卡片大小可调节 | 2674 |
| `179deeb` | 2026-06-05 | 完整视觉升级 | **2685** |
| `fbf585b` | 2026-06-05 | 布局修复 | 2680 |
| `960e8a4` | 2026-06-05 | 调试边框 | 2734 |
| `cc1ca39` | 2026-06-05 | 删除克隆逻辑 | 2740 |
| `dfaff5a` | 2026-06-07 | 初始化项目仓库 | 2570 |
| `2b29386` | 2026-08-04 | 归档清理 | **2711** |
| `4bb163a` | 2026-08-04 | XSS 修复 | 2719 |
| `f2b7007` | 2026-08-04 | timer stop 修复 | 2753 |
| `a0af25c` | 2026-08-10 | P3 XSS 修复 | 2879 |
| `4c3c8c7` | 2026-08-11 | P0 计时器/抽卡高危修复 | 2890 |
| **`1e5b80a`** | **2026-11-12** | **建立 AR03 accepted frontend baseline** | **3801**（+911） |
| `92c92fa` | 2026-11-27 | **P3 前端 Feature 模块化** | 3801（未变） |
| `8305c6e` | 2026-11-27 | **P4 CSS** | 3801（未变） |
| `05e29db` | 2026-11-27 | **P5 收敛** | 3801（未变） |
| `d8e7e6c` | 2026-11-29 | AR03-FE-G04 恢复装配链 | 3801 |
| `4a9036b` | 2026-11-29 | AR03-G15-G05 discard-restore | 3838（+37） |
| `5efc0f3` | 2026-11-29 | AR03-DOC-G07（squash，含上两条） | 3838 |
| **`488de8f`** | **2026-11-29** | **审计基线** | **3838** |

**全部 refs（含 4 个 stash）与 130 个游离 commit 的 `app.js` 行数去重集合**：

```
3658, 3659, 3786, 3801, 3812, 3838, 3856
```

> ### 3.3 §2.3(d) 行数轨迹的核实结论 —— **原结论已按修正 C-1 订正**
>
> ⚠️ **2026-11-30 修正（C-1，保留原表述）**：本节原文把 P3 的「3482 / 2935」与 P5 的「2685」判为「**在任何 ref 中都不存在**、是捏造数字」。
> **该判断错误。** 2026-11-30 复核以 `git cat-file blob <ref>:<path>` + Python 行解析重新取证（命令见 §0.D），
> 发现这三个数字**真实存在**，**只是计数口径与本报告不同**。原表逐条订正如下（原表述保留在「原表述」列）：
>
> | 主张 | 来源 | 原表述（本报告 2026-11-29 的判断） | **修正后（2026-11-30 实测）** |
> |---|---|---|---|
> | `app.js` = 2711 行（2026-08） | `docs/P5_DIRECTORY_AND_SCRIPTS_CLEANUP_20261122.md:93` | ✅ **成立**（`2b29386` = 2711 行） | ✅ **维持成立**。口径 = **总行**（`2b29386` 实测总行 2711） |
> | `app.js` = 2685 行（P5 声称收尾后） | `docs/P5_FINAL_DELIVERY_REPORT_20261122.md:263` | ❌ **证伪**（原表述：「2685 行是 2026-06-05 `179deeb` 的版本，比 P1–P5 早近 6 个月」） | ⚠️ **原表述前半正确、后半结论错误**。**2685 确实 = `179deeb`（2026-06-05）的总行数**（实测：总行 2685 / 非空行 2500 / 非空非注释行 2475）—— **数字真实存在，不是捏造**。**但「P5 交付当天 = 2685」这一读法仍不成立**：P5 交付 commit `05e29db` 的 `app.js` 实测 **总行 3801 / 非空行 3482 / 非空非注释行 2934**。⇒ 「P5 的这条数据跨 4 个月回溯」这一**实质判断依然成立**，只是「数字不存在」的措辞须改为「**数字存在但口径为另一时间点的总行数**」 |
> | `app.js` = 2935 行（P3 声称收尾后） | `docs/P3_FRONTEND_MODULARIZATION_DELIVERY_20261121.md` | ❌ **证伪**（原表述：「2935 行在任何 ref、任何 stash、任何游离 commit 中都不存在」） | ❌ **该判断错误**。实测 `92c92fa`（P3 交付 commit）的 `static/app.js` = **总行 3801 / 非空行 3482 / 非空非注释行 2934**。**2935 ≈ 2934 = 非空非注释行口径**（差 1 行为计数取整）。⇒ **数字真实存在**，是**口径差异** |
> | `app.js` = 3482 行（P3 声称迁移前） | 同上 | ❌ **证伪**（原表述：「3482 同样不存在」） | ❌ **该判断错误**。**3482 = `92c92fa` 的非空行**（实测：总行 3801 / 非空行 3482 / 非空非注释行 2934）。⇒ **数字真实存在**，是**口径差异** |
> | `app.js` = 3658 行（今天） | 主控提示词 §2.2 | ❌ **与 `origin/main` 不符** | ✅ **维持成立**。`origin/main` = **3838 总行** / 162,385 字节；3658 是**在飞批次** `2d4dc94` 的中间产物 |
>
> **「548 / 547 之差」是什么（原报告未解释，2026-11-30 补齐）**：
> `92c92fa` 的 `app.js` 三口径为 **3801 总行 / 3482 非空行 / 2934 非空非注释行**。
> ⇒ **3801 − 3482 = 319**（空行）；**3482 − 2934 = 548**（`//` 注释行）。
> P3 报告写的「3482 → 2935（−547）」，**两个数字分别来自两种不同口径**（非空行 → 非空非注释行），
> 其差值 **548 ≈ 547** 实际是**注释行数**，**不是被删除的代码行数**。
>
> **口径推断（对 P5 的 2685 最有解释力的一种）**：
> P5 §10 与 `README.md` 变更记录写「`app.js` 行数 2711 → 2685」。2711 = `2b29386`（2026-08-04），
> 而 2685 = `179deeb`（2026-06-05）。**这两个数字来自两个相差 2 个月的 commit**，
> 且 2685 **小于** 2711 —— 方向上是"变小"，但**不是同一时间轴上的移动**。
> 唯一自洽的解释：P5 记录时**读了工作区里一份未提交的历史快照**（可能是 2026-06 的某个 stash
> 或备份），并把它当作"当前"写入报告。
> ⚠️ **2026-11-30 修正**：原表述末句「**P5 报告的这条数据在入库的 git 历史中无对应事实**」**须撤回** ——
> 该数字**在 git 历史中有确切对应事实**（`179deeb` 的总行数）。**须改为**：「P5 报告的这条数据**所描述的时点**与 git 历史中的对应 commit **不一致**」。
> **实质判断（P5 未使 `app.js` 变短）不受影响。**
>
> ### 3.4 真正的行数轨迹（按 git 事实重建）
>
> ```
> 2026-06-05  179deeb   2685   ← 文档里那个 "2685" 的真身（**总行**口径）
>     ...
> 2026-08-04  2b29386   2711   ← 文档里那个 "2711" 的真身（**总行**口径）
>     ...
> 2026-11-12  1e5b80a   3801   ← +911（+33%），一次性
> 2026-11-27  92c92fa   3801   ← P3 交付，0 改动
> 2026-11-27  05e29db   3801   ← P5 交付，0 改动
> 2026-11-29  4a9036b   3838   ← +37
> 2026-11-29  488de8f   3838   ← 审计基线
> ```
>
> **结论**：P1–P5 期间 `app.js` **从未被瘦身**。它在 P3 交付那天就是 3801 行，
> 交付报告却写「3482 → 2935（−547）」。P5 交付那天仍是 3801 行，
> 交付报告却写「2685 行」。
>
> ⚠️ **2026-11-30 修正（C-1）**：上述结论**完全成立，不受影响** —— P1–P5 期间 `app.js` 净 +0 行是 git 事实。
> 需要订正的只是**「交付报告写的数字」的性质**：3482 / 2935 / 2685 **不是捏造数字**，而是
> ① **口径不同**（非空行 / 非空非注释行）＋ ② **时点不同**（`179deeb` 是 2026-06-05 的版本）。
> ⇒ 精确表述应为：「**P1–P5 期间 `app.js` 未被瘦身（净 +0 行，git 事实）；交付报告引用的行数数字采用了与本报告不同的计数口径与时点，因而不能读作「本批次使 `app.js` 变短」。**」

### 3.5 `1e5b80a`（2026-11-12）的性质 —— 巨型文件的真实来源

```
git show --stat 1e5b80a
  static/app.js                    | 3769 +++++++++++++++-----
  static/app.entry.js              |  121 ++
  static/modules/agent-readonly/index.js  |  373 ++
  static/modules/config/index.js          |  122 ++
  static/modules/gacha/presentation.js   |   42 ++
  static/modules/knowledge/index.js      |  233 ++
  static/modules/prompts/index.js        |  371 ++
  static/modules/schedule/index.js       |  242 ++
  static/modules/state-assessment/index.js | 219 ++
  static/modules/tasks/editor.js         |  386 ++
  static/modules/timer/index.js          |  379 ++
  static/modules/timer/presentation.js   |  168 ++
  ...
```

`git diff --numstat 4c3c8c7 1e5b80a -- static/app.js` → **+2340 / −1429**。

这是一次**把早已在别处写好的代码整体搬入**的操作（主题是 "establish AR03 accepted frontend baseline"），
**不是** P1–P5 任何一个里程碑。**11 个 owner 模块中的 9 个是在这个 commit 里诞生的**，
且**全部是"搬入"，没有配套地从 `app.js` 删除对应实现**。

### 3.6 `app.entry.js` 的演进：为什么停在 2 个 owner

| commit | `app.entry.js` 行数 | 装配的 owner | 新增内容 |
|---|---|---|---|
| `1e5b80a` | 121 | `tasks/editor` | 首次创建。注释自称 "Phase 1 收紧版薄入口"，并写明"**Phase 3 真正接管**" |
| `5efc0f3`（含 `4a9036b`） | 161 | `tasks/editor` + `tasks/lifecycle` | 加 `createTaskLifecycleOwner` + 12 个依赖注入 |

**为什么停了**：

1. **`MODULE_CONTRACTS` 常量根本不存在。**
   `git show origin/main:static/app.entry.js | grep MODULE_CONTRACTS` → **空**。
   `docs/WORK_LOG.md:1734` 如实记录：
   > 但它 **没有** 被注册进 `app.entry.js` 的 `MODULE_CONTRACTS`（该常量实测不存在）

   `docs/WORK_LOG.md:1786` 进一步记录：
   > `static/` 下 **0 处**调用 `SAL.core.registry.register(...)`（registry 是可用但无人使用的内核能力）

2. **`APP_SCOPED_MODULES` 也不存在。**
   `check_module_imports.js` 用 `APP_SCOPED_MODULES_FALLBACK = ['timer','gacha']` 兜底
   （`scripts/check_module_imports.js` 生命周期分级节）。

3. **P1 §2.3 承诺的「`wireNav()` 真正 dispatch 到 registry 的 mount/unmount」从未实现。**
   `app.entry.js::wireNav()` 至今只是 `console.debug('[app.entry] page:change', p)`，
   注释写 "Phase 1 noop（modules/* 仍由旧 app.js 主动调用）；Phase 3 接入时这里 dispatch to active module"。

4. **`reportBoot()` 不是断言式的。**
   P1 §2.1 要求「缺任何一项即 `console.error` 且 `window.__kernelBootReport.failed` 非空」。
   实际实现只是 `console.log(lines.join('\n'))` —— **没有 `__kernelBootReport` 对象**，
   `grep __kernelBootReport origin/main -- static/` → **0 命中**。

### 3.7 U-8 的答案：`app.js` 与 `modules/` 的行为是否一致 —— **不一致**

| 职责 | `static/app.js` | 对应 owner 模块 | 判定 |
|---|---|---|---|
| 抽卡主流程 `drawGacha` | **有**（L844-936，93 行完整实现） | `modules/gacha/index.js` **也有** `drawGacha` | **双份独立实现** |
| 统一抽卡事件 `newUnifiedGachaEventId` / `sendUnifiedGachaEvent` / `beginUnifiedGachaSession` / `reportUnifiedGachaCardShown` | **有**（L160-308，149 行） | `modules/gacha/index.js` **也有**同名 4 个函数 | **双份独立实现** |
| 抽卡状态 `gachaState` / `resetReplaceChain` | **有**（L539-597） | `modules/gacha/index.js` owner 闭包内**另有一份** | **双份状态** |
| 关怀抽卡 `drawGachaWithCategory` | **有**（L2605-2815） | `modules/gacha/index.js` **也有** | **双份独立实现** |
| 自由卡 7 个 facade | **有完整实现**（L1344-2027，684 行） | `modules/free-card/index.js` **也有完整实现**（`createFreeCardOwner`） | **双份独立实现** |
| `renderDrawnCard` / `playCardFlyAnimation` / `renderMultiResults` / `flyCardToDiscard` | **有**（app.js 各一份） | `modules/gacha/index.js` 从 `./presentation.js` **静态 import** 这两个函数 | 见下方 ESM 链接期错误 |
| `formatElapsed` | **有本地实现**（L3639-3644） | `shared/formatters.js::formatElapsedMs` 声明为「与迁移前 app.js::formatElapsed **逐字等价**」 | **双份实现**（且 app.js **没有**委托过去） |
| `formatDiscardTime` | **有本地实现**（L2975-2984，`toLocaleString('zh-CN')`） | `shared/formatters.js::formatDiscardTimestamp` | **双份实现**（P3-D 声称收敛为唯一权威，实际未收敛） |
| `todayDateStr` | **有**（L3555，`toISOString().slice(0,10)`） | `shared/formatters.js::todayDateStr`（`getFullYear()` 拼接） | **双份实现，且语义不同**（UTC vs 本地时区） |

### 3.8 ESM 链接期导出缺失 —— 静态复核确认成立

```
git show origin/main:static/modules/gacha/index.js | grep -n "^import"
→ L25: import { renderMultiResults, playCardFlyAnimation } from './presentation.js';

git show origin/main:static/modules/gacha/presentation.js | grep -n "^export"
→ export async function refreshGachaStats(api)
→ export async function updateDiscardPileVisual(api)
```

⇒ `renderMultiResults` 与 `playCardFlyAnimation` **在 `presentation.js` 中不存在导出**。
`modules/gacha/index.js` 的**静态 import** 在 ESM 链接期即失败 ⇒
**整个 `modules/gacha/index.js` 模块永远无法实例化**。

**验证**：`git grep -c "modules/gacha/index.js" origin/main -- static/ src/` → **0 命中**
（仅 `modules/gacha/index.js` 自身第 1 行的注释）。
⇒ **gacha owner 从未被任何生产代码 import；它是死代码。**
其"内部 ESM 导出缺失"错误也因此从未在运行时暴露。

### 3.9 `app.js` 的 9 个 owner 装配现状（U-5 的答案）

| owner 模块 | 谁 import 它 | 装配方式 | 判定 |
|---|---|---|---|
| `tasks/editor.js` | `app.entry.js` L27 **静态 import** | 同步创建 owner，`window.openTaskEdit` 等 5 个全局绑定 | **已装配** |
| `tasks/lifecycle.js` | `app.entry.js` L28 **静态 import** | 同步创建 owner，`window.__taskLifecycleOwner` 只读 getter | **已装配** |
| `timer/index.js` | `app.js` L619 **动态 import** | `_getTimerOwner()` 懒加载 | **被动装配**（classic 层驱动，非装配根） |
| `gacha/presentation.js` | `app.js` L2811/L2819 **动态 import** | `refreshGachaStats` / `updateDiscardPileVisual` 委托 | **被动装配**（仅这 2 个函数） |
| `schedule/index.js` | `app.js` L3182 **动态 import** | `_loadScheduleOwner()` + `_scheduleCall()` 薄 facade | **被动装配**（真 facade） |
| `knowledge/index.js` | `app.js` L3246 **动态 import** | 同上 | **被动装配**（真 facade） |
| `config/index.js` | `app.js` L3341 **动态 import** | 同上 | **被动装配**（真 facade） |
| `agent-readonly/index.js` | `app.js` L3390 **动态 import** | 同上 | **被动装配**（真 facade） |
| `prompts/index.js` | `app.js` L3478 **动态 import** | 同上 | **被动装配**（真 facade） |
| `state-assessment/index.js` | `app.js` L3592 **动态 import** | 同上 | **被动装配**（真 facade） |
| **`gacha/index.js`** | **无** | — | **无人调用（死代码）** |
| **`free-card/index.js`** | **无** | — | **无人调用（死代码）** |
| **`tasks/index.js`** | **无** | — | **无人调用（死代码）** |
| **`sleep/index.js`** | **无** | — | **无人调用（死代码）** |

**汇总：11 个 owner 中 ——**
- **2 个**由装配根 `app.entry.js` 静态装配（`tasks/editor`、`tasks/lifecycle`）
- **7 个**由 `app.js` 动态 import 被动装配（`timer`、`gacha/presentation`、`schedule`、`knowledge`、`config`、`agent-readonly`、`prompts`、`state-assessment` 共 8 个文件 / 7 个 owner 目录）
- **4 个 owner 目录完全无人调用**：`gacha`（owner 部分）、`free-card`、`tasks`（owner 部分）、`sleep`

> **这直接回答了 U-5**：9 个未由 `app.entry.js` 装配的 owner 中，
> **7 个由 `app.js` 自己动态 import 拉起**（真 facade 模式，符合 P1/P3 §2.4），
> **4 个（gacha owner / free-card / tasks owner / sleep）根本没有任何调用方**。

---

## 4. app.js 解剖：分区清单（A 活代码 / B 死代码 / C 双轨重复）

### 4.1 分区定义

| 类 | 判据 |
|---|---|
| **A 活代码** | 在 `origin/main` 上确实被调用且无 owner 替代（含：被 `src/index.html` inline handler 调用、被 `app.entry.js` 注入、被 owner 通过依赖注入调用、被其它 A 区函数调用） |
| **B 死代码** | 绑定到 `origin/main:src/index.html` 中**不存在**的 id/class；或调用**不存在**的函数；或因 L942 崩溃而**永不可达**的顶层语句 |
| **C 双轨重复** | 与 `modules/` 中某 owner 存在**同名函数或同职责状态**，且两者都是**完整独立实现**（不是 facade 委托） |

灰色区（归类不确定）单独列在 §4.5，不充数。

### 4.2 分区结果（`origin/main:static/app.js`，3838 行）

| # | 行号区间 | 行数 | 类 | 职责 | 判定依据 |
|---|---|---|---|---|---|
| 1 | L4–9 | 6 | **A** | 全局错误捕获 | `window.onerror` 兜底，运行时有效 |
| 2 | L10–22 | 13 | **A** | API CLIENT | `api()` 委托 `SAL.core.api`；P1 §2.4 规定**不退役** |
| 3 | L23–44 | 22 | **A** | UI HELPERS | `toast`/`showModal`/`closeModal`/`escapeHtml` 薄 facade；P1 §4「不退役」 |
| 4 | L45–55 | 11 | **A** | 温情文案库 | `WARM_MESSAGES`；被 `app.entry.js` 注入 editor owner |
| 5 | L56–159 | 104 | **A** | TASK EVENT FEEDBACK | `submitTaskFeedbackEvent` 等；被 timer owner 注入 |
| 6 | L160–308 | 149 | **C** | 统一抽卡行为事件上报 | `newUnifiedGachaEventId`/`sendUnifiedGachaEvent`/`beginUnifiedGachaSession`/`reportUnifiedGachaCardShown` 在 `modules/gacha/index.js` **各有一份完整实现** |
| 7 | L309–366 | 58 | **A** | 页面切换 | `showPage(id)`；inline/导航使用 |
| 8 | L367–374 | 8 | **A** | 导航事件 | `.nav-btn` 委托 |
| 9 | L375–391 | 17 | **A** | 健康检查 | |
| 10 | L392–400 | 9 | **A** | 卡牌主题 | |
| 11 | L401–463 | 63 | **A** | 卡类型 | `normalizeCardType` 被 `app.entry.js` 注入 editor owner |
| 12 | L464–538 | 75 | **A** | 动画系统 | `playCardAnim` 被 lifecycle owner 注入 |
| 13 | L539–597 | 59 | **C** | 抽卡状态 / 换卡链 | `gachaState` / `resetReplaceChain` 与 gacha owner 闭包内**另一份状态**并存 |
| 14 | L598–843 | 246 | **A** | 计时器 Dock | owner facade + Dock UI 编排（Dock DOM 归 classic，owner 只管计时状态） |
| 15 | L844–936 | 93 | **C** | 抽卡主流程 | `drawGacha` 与 `modules/gacha/index.js` **双份独立实现** |
| 16 | **L937–1343** | **407** | **B** | 多抽连抽 | `gachaMultiBtn`/`gachaMultiCount`/`gachaMultiResult`/`gachaMultiSummary`/`gachaMultiList` 在 `origin/main:src/index.html` **命中数 = 0**；`replaceReasonBar`/`rr_allow_repeat`/`rr_hide_today` 同样 **= 0**；`.gacha-multi-item` class 命中数 = 0 |
| 17 | L1344–1782 | 439 | **C** | 自由卡接受 | 7 个自由卡函数在 `modules/free-card/index.js` **各有一份完整实现** |
| 18 | L1783–2027 | 245 | **C** | 自由卡结束反馈 | 同上 |
| 19 | L2028–2171 | 144 | **A** | 停止计时 | 编排层，经 `_getTimerOwner()` 委托 |
| 20 | L2172–2476 | 305 | **A** | 开始任务 | 编排层 |
| 21 | L2477–2524 | 48 | **A** | 完成任务 | 编排层 |
| 22 | L2525–2604 | 80 | **A** | 反馈表单 | |
| 23 | L2605–2815 | 211 | **C** | 任务完成关怀问询 | `drawGachaWithCategory` 与 gacha owner **双份独立实现** |
| 24 | L2816–2838 | 23 | **A** | 弃牌堆视觉 | 薄 facade，委托 `gacha/presentation.js`（真 facade） |
| 25 | L2839–3088 | 250 | **A** | TASKS | `allTasks`/`allTags`/`renderTasks` 仍在 classic（`tasks/index.js` owner 未接线，故 owner 未替代） |
| 26 | L3089–3163 | 75 | **A** | TASK EDITOR | `deleteTask` 保留；其余 5 个由 `app.entry.js` 绑定 owner |
| 27 | L3164–3227 | 64 | **A** | SCHEDULE | 薄 facade 委托 `modules/schedule`（**真 facade**） |
| 28 | L3228–3323 | 96 | **A** | KNOWLEDGE | 薄 facade 委托 `modules/knowledge`（**真 facade**） |
| 29 | L3324–3373 | 50 | **A** | CONFIG | 薄 facade 委托 `modules/config`（**真 facade**） |
| 30 | L3374–3457 | 84 | **A** | AGENT READONLY | 薄 facade 委托 `modules/agent-readonly`（**真 facade**） |
| 31 | L3458–3553 | 96 | **A** | PROMPTS | 薄 facade 委托 `modules/prompts`（**真 facade**） |
| 32 | **L3554–3573** | **20** | **B** | SLEEP TRACKING | `loadSleepInfo`/`loadWeeklyEnergyTable`/`saveSleep` **全文无声明**；真实实现在 `modules/sleep/index.js`（闭包内），而 `app.js` **从不 import 它** ⇒ 悬空引用 |
| 33 | L3574–3633 | 60 | **A** | STATE ASSESSMENT | 薄 facade 委托 `modules/state-assessment`（**真 facade**） |
| 34 | L3634–3790 | 157 | **A** | TIMER | 编排 + `formatElapsed` 本地实现（与 `shared/formatters.js` 重复，见灰色区 G1） |
| 35 | **L3791–3828** | **38** | **B** | INIT | 32 条顶层 `addEventListener` 绑定（`promptRefreshBtn`…`sleepSaveBtn`），**全部位于 L942 之后 ⇒ 永不可达** |
| 36 | **L3829–3838** | **10** | **B** | 启动加载 | 9 个启动调用（`loadTasks()`/`loadTags()`/`refreshGachaStats()`/`renderSchedule()`/`loadSleepPanel()`/`loadStateAssessmentPanel()`/`loadTimerPanel()`/`initTimerDock()`/`updateDiscardPileVisual()`）**永不可达** |

### 4.3 行数占比

| 类别 | 行数 | 占比 |
|---|---|---|
| **A 活代码** | **2164** | **56.4%** |
| **B 死代码** | **475** | **12.4%** |
| **C 双轨重复** | **1196** | **31.2%** |
| 小计 | 3835 | 99.9% |
| 文件尾空行/未归类残差 | 3 | 0.1% |
| **合计** | **3838** | **100%** |

> **B + C = 1671 行 = 43.6%**，即**接近一半**的 `app.js` 在 `origin/main` 上要么不产生作用，要么与 owner 模块重复。
> **A 区 2164 行中还有约 600 行是「owner facade + 编排」**（L598–843 计时 Dock、L2028–2476 计时/任务编排、
> L2816–2838 弃牌 facade、L3164–3633 七个 owner facade 共约 640 行）——
> 这些在 P3 的目标形态下**也应当被 owner 吸收**，只是它们**今天仍在起作用**（A 类），故不计入 B/C。

### 4.4 B 区（死代码）的可复现引用证据（A-3）

**证据 1 —— 多抽连抽（407 行）的 DOM 全部不存在**：

```
git grep -c "gachaMultiBtn" origin/main -- src/index.html      → 0
git grep -c "gachaMultiCount" origin/main -- src/index.html     → 0
git grep -c "gachaMultiResult" origin/main -- src/index.html    → 0
git grep -c "gachaMultiSummary" origin/main -- src/index.html   → 0
git grep -c "gachaMultiList" origin/main -- src/index.html      → 0
git grep -c "replaceReasonBar" origin/main -- src/index.html    → 0
git grep -c "rr_allow_repeat" origin/main -- src/index.html     → 0
git grep -c "rr_hide_today" origin/main -- src/index.html       → 0
```

`app.js` 中这些 id 的引用行号：`gachaMultiResult` → L871/1026/1036/1050；
`gachaMultiBtn` → **L942**（顶层绑定）/ L958；`gachaMultiCount` → L960；
`gachaMultiSummary` → L1051；`gachaMultiList` → L1052；
`replaceReasonBar` → L2361；`rr_allow_repeat` → L2382/2390；`rr_hide_today` → L2384/2406。

**证据 2 —— L942 的未捕获异常使 L942–L3838 全部顶层语句中止**：

`app.js` 是 classic script，无 IIFE 包裹（`grep "^(function" app.js` 只命中 L2825 的卡牌滑块 IIFE）。
静态分析 + Node `vm.runInContext` 探针（只读、无服务、无浏览器）实测：

```
THROWN: TypeError: Cannot read properties of null (reading 'addEventListener')
missing ids queried: gachaMultiBtn
--- post-crash global state ---
  allTasks              = undefined      ← L2840 的 var 初始化未执行
  allTags               = undefined
  selectedTagFilter     = undefined
  _scheduleOwnerPromise = undefined      ← L3177 未执行
  _promptsOwnerPromise  = undefined      ← L3471 未执行
  _stateAssessmentOwnerPromise = undefined ← L3587 未执行
  _pendingFreeCardAcceptId = undefined   ← L1363 未执行
  _renderLock           = undefined      ← L2872 未执行
--- 函数声明（被提升，仍存在）---
  typeof loadTasks = function
  typeof startTimer = function
  typeof saveSleep = undefined            ← 全文无声明
```

`app.js` 顶层语句共 **112** 条，其中 **75 条位于 L942 之后** —— 全部未执行。

**证据 3 —— 睡眠三符号悬空**：

```
git grep -n "loadSleepInfo" origin/main -- static/
→ static/app.js:3570        （调用）
→ static/app.js:3571        （调用）
→ static/modules/sleep/index.js:8,74,156   （闭包内定义 + 导出）
（app.js 内无任何 function loadSleepInfo / function saveSleep / function loadWeeklyEnergyTable 声明）
```

`app.js` L3570/L3571 调用 `loadSleepInfo()`/`loadWeeklyEnergyTable()`，
L3827 `addEventListener('click', saveSleep)` ——
三者都是**未声明的全局引用**。`modules/sleep/index.js` 是完整 ESM owner，
但 `app.js` **从不 import 它**，`app.entry.js` 也不 import。
⇒ 睡眠面板功能在 `origin/main` 上**完全不可用**。

**证据 4 —— INIT / 启动加载永不可达**：

L3791–L3838 共 48 行（32 条 `addEventListener` + 9 个启动调用 + 9 个 `var` 初始化）
**全部位于 L942 之后**。这些绑定的元素在 `index.html` 中**都存在**
（`#promptRefreshBtn`/`#stateAssessmentOpenBtn`/`#discardPileOpenBtn`/`#sleepSaveBtn`/`#timerStartBtn`/… 逐个 `Test-Path` 式核对全部 PRESENT），
**不是"UI 已删"，而是"绑定代码从未被执行"**。

### 4.5 灰色区（归类不确定，单列不充数）

| # | 位置 | 行数 | 为何不确定 |
|---|---|---|---|
| **G1** | L3639–3644 `formatElapsed`、L2975–2984 `formatDiscardTime`、L3555–3557 `todayDateStr` | ~15 | `shared/formatters.js` 声明为「唯一实现」且与 app.js 旧实现「逐字等价」，但 app.js **仍保留本地实现且未委托**。算 C（重复）还是 A（活代码）取决于 `formatElapsed` 是否被 `timer/index.js` 通过注入使用（**是**：`app.js` L622 注入 `formatElapsed: formatElapsed`）⇒ **运行时是 A，但架构上违反 P3-D 唯一权威**，双重身份 |
| **G2** | L598–843 计时器 Dock（246 行） | 246 | `timer/index.js` owner 已持有会话/节拍，但 Dock 的 DOM 渲染与交互编排仍在 classic。P3-C §4.4 承诺「任务面板编排归位 owner」，**Dock 编排是否也在承诺范围内，文档未明说** ⇒ 部分 A、部分应迁 |
| **G3** | L2839–3088 TASKS（250 行） | 250 | `modules/tasks/index.js` 的 `createTasksOwner` 实现了同等职责，但 **owner 未接线**。按"实现所有权"判据这是 C（重复），按"当前运行时"判据是 A（唯一活实现）⇒ 归类取决于处置顺序（先接线还是先删） |
| **G4** | L309–366 页面切换（58 行） | 58 | `showPage(id)` 保留在 classic 是 P1 §2.3 的**明确要求**（"旧 `app.js::showPage(id)` **不被替换**"），但五组指令又说 app.js 应只剩"入口/兼容 facade"。P1 合同与总指令之间存在口径差 |

### 4.6 全局函数/变量清单（供白名单核对，A-2 补）

**`src/index.html` inline handler 直接调用的全局**（**删不得**）：

```
onchange="renderTasks()"                              → renderTasks      (L2872)
onclick="cancelFeedback()"                            → cancelFeedback  (L2599)
onclick="careRest()"                                  → careRest        (L2645)
onclick="careSameCategory()"                          → careSameCategory(L2628)
onclick="careSwitchCategory()"                        → careSwitchCategory(L2638)
onclick="closeModal('taskModal')"                     → closeModal      (L41)
onclick="deleteCurrentTask()"                         → window 绑定（L3104 区）
onclick="loadConfigForm()"                            → loadConfigForm  (L3366)
onclick="openActivityMgr()"                           → openActivityMgr (L3216)
onclick="openBatchTags()"                             → openBatchTags   (L3128)
onclick="openCurrentInObsidian()"                     → openCurrentInObsidian (L3320)
onclick="openDepGraph()"                              → openDepGraph    (L3132)
onclick="openTaskEdit()"                              → window 绑定
onclick="saveConfigForm()"                            → saveConfigForm  (L3370)
onclick="saveTask()"                                  → window 绑定
onclick="setMood(1,this)" / (2) / (3)                 → setMood         (L2766)
onclick="shiftDate(-1)" / shiftDate(1)                → shiftDate       (L3212)
onclick="submitFeedback()"                            → submitFeedback  (L2564)
oninput="buildDepList(window._depSelected||[])"       → window 绑定
oninput="clearTimeout(window._st); ... renderTasks(,300)" → renderTasks
```

**`modules/` 通过 `window.` 读取的**：
`window.api` / `window.toast` / `window.showModal` / `window.closeModal` /
`window.escapeHtml` / `window.normalizeCardType` / `window.allTasks` / `window.allTags` /
`window.loadTasks` / `window.loadTags` / `window.deleteTask` / `window.playCardAnim` /
`window.refreshGachaStats` / `window.updateDiscardPileVisual` /
`window.renderDiscardPile{Loading,Empty,Items,Error}` / `window.confirmDiscardRestore` /
`window.getDiscardPileMessage` / `window.taskNameById` / `window.formatElapsed` /
`window._timerSnapshot` / `window._timerRunning` / `window._renderLock` / `window._renderPending` /
`window.unifiedGachaEventDelivery` / `window.resetReplaceChain` / `window.onerror`

---

## 5. owner 装配覆盖分析：11 个模块逐一 + 双轨与 facade 的判定

### 5.1 逐模块裁定表（A-5）

| # | owner 模块 | 契约形态 | 装配方 | 装配方式 | app.js 中的对应实现 | 判定 |
|---|---|---|---|---|---|---|
| 1 | `tasks/editor.js` | Owner 工厂 | **`app.entry.js` L27 静态 import** | 同步创建 + 绑定 5 个 window 全局 | app.js **仅保留 `deleteTask`**，其余 5 个已删 | **已装配 · 真 facade**（唯一完全达标的 owner） |
| 2 | `tasks/lifecycle.js` | Owner 工厂 | **`app.entry.js` L28 静态 import** | 同步创建 + 12 依赖注入 + `__taskLifecycleOwner` 只读 getter | app.js 保留 6 个 DOM 适配器（`renderDiscardPile*` / `confirmDiscardRestore` / `getDiscardPileMessage`），业务编排已移出 | **已装配 · 真 facade** |
| 3 | `timer/index.js` | Owner 工厂 | `app.js` L619 **动态 import** | `_getTimerOwner()` 懒加载 | app.js 保留 Dock 编排（L598–843）+ TIMER 编排（L3634–3790）；**不再持有 session/interval 副本** | **被动装配 · 真 facade（部分）**；G2 灰色区 |
| 4 | `gacha/presentation.js` | Owner（2 函数） | `app.js` L2811/L2819 **动态 import** | `refreshGachaStats` / `updateDiscardPileVisual` 委托 | app.js 对应两函数为纯委托（L2809–2823） | **被动装配 · 真 facade** |
| 5 | `schedule/index.js` | Owner 工厂 | `app.js` L3182 **动态 import** | `_scheduleCall(method,args)` 统一委托 | app.js L3164–3227 = 5 个 `return _scheduleCall(...)` 单行函数 | **被动装配 · 真 facade** |
| 6 | `knowledge/index.js` | Owner 工厂 | `app.js` L3246 **动态 import** | 同上 | app.js L3228–3323 同形态 | **被动装配 · 真 facade** |
| 7 | `config/index.js` | Owner 工厂 | `app.js` L3341 **动态 import** | 同上 | app.js L3324–3373 同形态 | **被动装配 · 真 facade** |
| 8 | `agent-readonly/index.js` | Owner 工厂 | `app.js` L3390 **动态 import** | 同上 | app.js L3374–3457 同形态 | **被动装配 · 真 facade** |
| 9 | `prompts/index.js` | Owner 工厂 | `app.js` L3478 **动态 import** | 同上 | app.js L3458–3553 同形态 | **被动装配 · 真 facade** |
| 10 | `state-assessment/index.js` | Owner 工厂 | `app.js` L3592 **动态 import** | 同上 | app.js L3574–3633 同形态 | **被动装配 · 真 facade** |
| 11 | **`gacha/index.js`** | Owner 工厂 | **无** | — | app.js 保留**完整独立实现**（L160–308 事件上报、L539–597 状态、L844–936 主流程、L2605–2815 关怀抽卡） | **无人调用 · 死代码**；且其自身 ESM 链接期即失败（§3.8） |
| 11b | **`free-card/index.js`** | Owner 工厂 | **无** | — | app.js L1344–2027 保留**完整独立实现**（7 个函数） | **无人调用 · 死代码** |
| 11c | **`tasks/index.js`** | Owner 工厂 | **无** | — | app.js L2839–3088 保留 `allTasks`/`allTags`/`selectedTagFilter`/`renderTasks` 完整实现 | **无人调用 · 死代码** |
| 11d | **`sleep/index.js`** | Owner 工厂 | **无** | — | app.js L3554–3573 调用的 3 个函数**在 app.js 中无声明**（真实现闭包在 owner 内，owner 从不被 import） | **无人调用 · 死代码**；同时导致 app.js 侧**悬空引用** |
| 11e | `tasks/presentation.js` | 渲染层 | `modules/tasks/index.js` L32 静态 import | — | — | **随 `tasks/index.js` 一起死** |
| 11f | `timer/presentation.js` | 渲染层 | `modules/timer/index.js` L18 静态 import | — | — | **随 timer owner 一起活** |

> **口径说明**：owner 目录共 11 个（`agent-readonly`/`config`/`free-card`/`gacha`/`knowledge`/`prompts`/`schedule`/`sleep`/`state-assessment`/`tasks`/`timer`）。
> 上表第 11 行展开为 11a–11d（`gacha`/`free-card`/`tasks`/`sleep` 四个目录的 **owner 主体**无人调用），
> 加第 2/3 行的 `tasks/editor`/`tasks/lifecycle` 子模块。
>
> ⚠️ **2026-11-30 补充（C-7）：本表的「无人调用」是目录粒度，须按文件粒度读。**
> 2026-11-30 复核以路径感知的检索（对每个 owner 文件检索其 `modules/<owner>/<file>` 导入形态）实测：
>
> | owner 文件 | `origin/main` 总行 | **运行时接入方**（实测） | 本表对应行 |
> |---|---|---|---|
> | `tasks/editor.js` | 387 | `app.entry.js` L27 **静态 import** | 第 1 行 |
> | `tasks/lifecycle.js` | 731 | `app.entry.js` L28 **静态 import** | 第 2 行 |
> | `tasks/index.js` | 360 | **无** | 11c |
> | `tasks/presentation.js` | 143 | 仅被 `tasks/index.js` 静态 import ⇒ **随 11c 一同不可达** | 11e |
> | `gacha/index.js` | 793 | **无** | 11a |
> | `gacha/presentation.js` | 43 | `app.js` L2811/L2819 **动态 import** ⇒ **可达** | 第 4 行 |
> | `free-card/index.js` | 961 | **无** | 11b |
> | `sleep/index.js` | 167 | `origin/main` 上 **无**（工作区 `2d4dc94` 已在 `app.entry.js` 接线） | 11d |
> | `timer/index.js` | 380 | `app.js` L619 **动态 import** | 第 3 行 |
> | `timer/presentation.js` | 169 | `app.js`（动态）+ `timer/index.js`（静态） | 11f |
> | `schedule/index.js` | 243 | `app.js` L3182 动态 | 第 5 行 |
> | `knowledge/index.js` | 234 | `app.js` L3246 动态 | 第 6 行 |
> | `config/index.js` | 123 | `app.js` L3341 动态 | 第 7 行 |
> | `prompts/index.js` | 372 | `app.js` L3478 动态 | 第 9 行 |
> | `agent-readonly/index.js` | 374 | `app.js` L3390 动态 | 第 8 行 |
> | `state-assessment/index.js` | 220 | `app.js` L3592 动态 | 第 10 行 |
>
> ⇒ **精确表述**：「**4 个 owner 目录的 `index.js` 无人 import**」（本表 11a–11d），**不是**「4 个 owner 目录整体无引用」。
> **同目录的 `presentation.js` 另有引用方**（`gacha/presentation.js` ← `app.js` L2811/L2819；`timer/presentation.js` ← `app.js` + `timer/index.js`；`tasks/presentation.js` ← 仅 `tasks/index.js`，因而随 11c 一同不可达）。

### 5.2 facade vs 独立实现的判别依据

**判定为「真 facade」的证据形态**（7 个 + 2 个子模块）：

```javascript
// static/app.js L3164-3227（SCHEDULE）—— 完整形态
function _loadScheduleOwner() {
  if (!_scheduleOwnerPromise) {
    _scheduleOwnerPromise = import('/static/modules/schedule/index.js')
      .then(function (m) {
        _scheduleOwner = m.createScheduleOwner({ api: api, toast: toast, showModal: showModal, closeModal: closeModal });
        return _scheduleOwner;
      })
      .catch(function (err) { _scheduleOwnerPromise = null; throw err; });
  }
  return _scheduleOwnerPromise;
}
function _scheduleCall(method, args) {
  return _loadScheduleOwner().then(function (owner) {
    return owner[method].apply(owner, args || []);
  }).catch(function (err) { console.error('[schedule] ' + method, err); });
}
function renderSchedule() { return _scheduleCall('renderSchedule'); }
function shiftDate(d) { return _scheduleCall('shiftDate', [d]); }
```

⇒ 判据：**app.js 侧的函数体不含业务逻辑，只做「加载 owner → 转发一个方法」**。

**判定为「独立实现（双轨）」的证据形态**：

```javascript
// static/app.js L857 起（抽卡主流程）—— 完整业务实现
async function drawGacha() {
  ... 过滤、权重、DOM 渲染、换卡链、会话管理 ...
}
// 且 static/modules/gacha/index.js 内另有同名 async function drawGacha(...)
```

⇒ 判据：**app.js 侧含业务逻辑，与 owner 侧的同名函数并列存在，两者互不调用**。

### 5.3 `static/core/**` 与 `static/shared/**` 的职责与关系

| 目录 | 文件数 | 职责 | 与 app.js 的关系 |
|---|---|---|---|
| `static/core/` | 14 | `event-bus` / `api` / `ui`(聚合) / `ui/{modal,toast,theme,sandbox,xss}` / `theme` / `theme-init` / `router` / `state` / `constants` / `registry` | app.js **委托** 5 个 helper 给 `SAL.core.*`（P1 §2.4 达成）；其余 9 个 core 能力（`router`/`state`/`registry`/`eventBus`/`constants`）**app.js 完全不用** |
| `static/shared/` | 3 | `xss` / `timer`（只读快照） / `formatters` | app.js **不使用** `formatters`（3 个格式化函数本地重复实现，见 G1）；`shared/timer.js` 声明「唯一写者是 `modules/timer/index.js`」 |

**未被使用的内核能力**（P1 §2.1 要求的"真实存在"未达成使用层面）：

```
git grep -c "SAL.core.registry" origin/main -- static/   →  仅 core/registry.js 自身
git grep -c "SAL.core.router"   origin/main -- static/   →  仅 core/router.js 自身 + app.entry.js 读取 window.SAL.core.router
git grep -c "SAL.core.state"    origin/main -- static/   →  仅 core/state.js 自身
git grep -c "SAL.core.constants" origin/main -- static/  →  仅 core/constants.js 自身
git grep -c "core/registry.js"  origin/main -- src/      →  0（index.html 加载了它，但无人调用 register()）
```

⇒ **P1 §2.2 / §2.3 / §2.1 承诺的「registry 登记处」「真 hash 路由」「`createStore`/`createDerivedMap` 真实启用」
在 `origin/main` 上均未落地。** `createDerivedMap` 在 `app.js` 中 **0 命中**
（P3-D 承诺"首次真实启用"）。

### 5.4 `static/free-task.js` 与 `static/bootstrap-first-card.js`

两者**均未被 `src/index.html` 加载**（`git show origin/main:src/index.html | grep free-task` → 空）。

- `static/free-task.js`（988 行）：P3 §8 明确标为「⏳ **有意保持不动**（用户明确选择 `leave_untouched`）」。
- `static/bootstrap-first-card.js`（577 行）：`1e5b80a` 引入，**无任何加载方**。

⇒ 两者是**未被引用的死代码**（P3 §8 的 `leave_untouched` 决策只覆盖"不修改"，不等于"该加载它"）。

---

## 6. 工程契约评估：为什么巨型文件能活到今天

### 6.1 四个契约文件逐一裁定（A-6）

| # | 文件 | 它检查什么 | 对 app.js 的位置 | 裁定 |
|---|---|---|---|---|
| 1 | `scripts/check_module_imports.js` | 9 类规则：①Feature 契约 ②跨模块不越界 import ③core/shared 不反向依赖 modules ④helper 唯一权威 ⑤app.js 必须委托 SAL.core.* ⑥循环依赖 ⑦modules 内不得写全局状态 ⑧**app.js 可写全局白名单** ⑨生命周期分级 | **规则 ⑤ 只检查 5 个 helper 的函数体**；规则 ⑧ 只检查 `window.X =` 形态的可写全局 | **只约束「全局写入」与「helper 委托」，完全不约束文件体量或业务实现落点** |
| 2 | `tests/characterize/test_module_boundary_contract.py` | 规则 ⑧ 的 pytest 镜像（3 个断言：`every_writable_global_in_app_js_is_whitelisted` / `whitelist_entries_all_still_exist` / `whitelist_entries_carry_a_rationale`）+ 规则 ⑥⑦ + helper + Feature 契约 | 同上 | **白名单当前只有 9 条**（`resetReplaceChain`/`showReplaceReason`/`readAllowRepeatReplaced`/`doReplace`/`onerror`/`_renderLock`/`_renderPending`/`unifiedGachaEventDelivery` + 注释中说明的已清理 17 条）⇒ **没有一条是"因为 app.js 太大所以不得不登记"的**。白名单是**防扩散**护栏，**不是巨型文件的存在理由** |
| 3 | `scripts/ci/gate_ratchet.js` | 7 个门禁的失败集合棘轮（只许收缩） | `module-imports` 门禁的失败签名来自上面第 1 项 | **棘轮管的是"违规条数"，不是"文件大小"** |
| 4 | `ci/gate-baseline.json` | 7 个门禁的基线失败集合 | `module-imports` = `{"exitCode":0,"failures":[]}`；`css-architecture` = 3 条；`pytest-collection` = 1 条 | **无任何针对巨型文件体积的基线项** |

### 6.2 U-6 的答案：白名单是「保护巨型文件」还是「过渡期护栏」？

**判定：白名单是过渡期护栏（防扩散），不是巨型文件的成因。但门禁体系整体确实在制度上允许了 app.js 无限增长。**

证据：

1. **白名单只有 9 条**（`check_module_imports.js` 中 `APP_JS_GLOBAL_WHITELIST` 对象字面量逐条可数），
   其中 5 条是 inline handler 依赖的既有入口名，1 条是 `window.onerror`，3 条是渲染/诊断状态。
   **没有一条的理由是"app.js 太大"**。P3 §6.2 明确要求「没有理由的白名单条目 = 形式主义登记 = 单体重新膨胀的入口」，
   且 `test_whitelist_entries_carry_a_rationale` 强制每条写理由 —— **该断言当前通过**。

2. **白名单的检测口径被刻意收窄**：
   `check_module_imports.js` 注释明确写道：
   > 「未登记全局」 的检测 **仍然只看** `window.X =` 形态
   > （即：一条裸的顶层函数声明 **不会** 被当成「未登记的可写全局」）
   > ⇒ 检测范围 **没有** 被扩大，**没有** 放松。

   ⇒ **175 个顶层函数声明**（`app.js` 中 `function` 声明实测 175 个）**全部不在门禁视野内**。
   **门禁管的是「全局变量」，不是「全局函数」。**

3. **门禁的净效果是"零违规"**：`node scripts/check_module_imports.js` → exit 0，violations = []。
   `app.js` 在门禁眼里是**完全合规**的。

### 6.3 §2.3(d)/§5.5 第 21 题的答案：门禁拦的是什么

> **「边界门禁已阻止无声回涨」**（`docs/P3_HANDOFF_TO_P4.md`）

**核实结果：这句话只对「新增全局业务状态」成立，对「app.js 体积」不成立。**

| 回涨类型 | 门禁是否拦 | 证据 |
|---|---|---|
| 新增 `window.X =` 可写全局 | ✅ 拦 | 规则 ⑧ |
| 新增顶层 `function X()` | ❌ **不拦** | 规则 ⑧ 注释明确排除该形态 |
| 新增业务实现（不写全局） | ❌ **不拦** | 门禁无任何函数级/体量检查 |
| 文件行数增长 | ❌ **不拦** | `ci/gate-baseline.json` 无体量项；`gate_ratchet.js` 只比对失败签名集合 |

**实测反证**：`app.js` 在 P3 交付（`92c92fa`）当天 = 3801 行，在 P5 交付（`05e29db`）当天 = 3801 行，
到审计基线 `488de8f` = **3838 行（+37）**。
而 `1e5b80a` 一次性把它从 2890 推到 3801（**+911 / +31.5%**），
期间 `check_module_imports.js` 一直 exit 0。

> ⇒ **结论：§2.3(d) 的行数回涨从未被任何门禁阻止，因为没有任何门禁管体量。**
> 「边界门禁已阻止无声回涨」这句话（P3 交付报告）对**全局状态写入**成立，对**文件体积**不成立。

### 6.4 为什么它能活到今天 —— 制度性归因

| # | 制度原因 | 证据 |
|---|---|---|
| **R1** | **门禁的设计目标是"防扩散"而非"驱收敛"** | 规则 ⑧ 只管 `window.X =`；175 个顶层函数声明不在视野内（§6.2） |
| **R2** | **没有任何体量门禁** | `ci/gate-baseline.json` 7 个门禁无一涉及文件大小（§6.1） |
| **R3** | **交付报告用「不在 P5 范围」结案，未指定后续里程碑与 owner** | `docs/P5_FINAL_DELIVERY_REPORT_20261122.md` §10 第 4 条（§2.5） |
| **R4** | **P3–P5 的里程碑 commit 根本没碰 app.js**，但交付报告声称瘦身了 | §3.1 / §3.4 —— **报告与 git 事实脱节，且无人核验** |
| **R5** | **装配根能力（registry / MODULE_CONTRACTS / APP_SCOPED_MODULES / __kernelBootReport）从未落地**，导致「迁移完成」无客观判据** | §3.6 / §5.3 |
| **R6** | **owner 模块本身存在结构性缺陷（gacha owner ESM 链接期失败）却因"无人调用"而从未暴露** | §3.8 |
| **R7** | **P1 合同只规定了 5 个 helper 的形态，从未规定 app.js 的目标体量** | §2.1 —— **没有目标就没有失败信号** |

---

## 7. 后端巨型文件对账（backend_api.py）

### 7.1 现状（`origin/main:server/backend_api.py`，2586 行 / 99,047 字节）

| 指标 | 实测 | 取证 |
|---|---|---|
| 总行数 | 2586 | `git show origin/main:server/backend_api.py` |
| `@app.route` 装饰器 | **50** | `grep -c "@app\.route"` → 50 |
| 首个路由所在行 | 1216 | ⇒ **L1–L1215（47%）是路由之前的非路由代码** |
| `cursor.execute` | 37 | |
| SQL 关键字出现次数 | SELECT 55 / INSERT 15 / UPDATE 39 / DELETE 17 | |
| import `server.blueprints.*` | 4 处（L50–53）+ `tasks_bp`（L58） | 即 P2 迁移的 5 个域 |
| import `server.services.*` | **0**（`from server.services` 命中 2，均为注释/行内 import 文本） | |
| import `server.repositories.*` | 12 | |
| import `server.schema.*` | 10 | |

### 7.2 与 P2 交付声明的差距

`docs/P2_BACKEND_MODULARIZATION_DELIVERY_20261121.md` 声称：

> | `server/backend_api.py` | 3700+ 行单体 → **290 行薄别名**，零路由、零 SQL |

`docs/P2_FINAL_CLOSURE_20261121.md` 声称：

> `server/backend_api.py` = **230 行**（计划文本写的 "290 行" 与实际不符，此处按…）
> `create_app()` docstring: "Note: 9 other Blueprints remain in backend_api.py for Phase 1."

**实测对账**：

| 声明 | 实测（`origin/main`） | 判定 |
|---|---|---|
| 290 行 / 230 行「薄别名」 | **2586 行** | ❌ **证伪（差 ~10 倍）** |
| 「零路由」 | **50 条 `@app.route`** | ❌ **证伪** |
| 「零 SQL」 | 37 处 `cursor.execute`，126 处 SQL 关键字 | ❌ **证伪** |
| P2 commit `594f0e4` 修改 backend_api.py | `git show --stat 594f0e4 -- server/` → **只新增 25 个文件，0 修改 backend_api.py** | ❌ **P2 未改 backend_api.py** |

**行数轨迹**（同 §3.2 口径）：

```
6a7c5b9 (2026-06-05)  3294
a0af25c (2026-08-10)  3465
1e5b80a (2026-11-12)  3465
562f314 (P1)          3465
594f0e4 (P2)          3465   ← P2 未动
92c92fa (P3)          3465
8305c6e (P4)          3465
05e29db (P5)          3465   ← P5 未动
e38e20d (2026-11-28)  3272   ← Schema 唯一写者
77b7fb4 (2026-11-28)  3315
10128a6 (2026-11-28)  3153
e4c46a4 (2026-11-29)  2586   ← 摘 legacy 桥 + 任务域归 tasks_bp
488de8f (2026-11-29)  2586   ← 审计基线
```

> ⇒ **真正的后端瘦身发生在 2026-11-28/29 的 AR03-ROUTE 批次（#84/#89），不在 P2。**
> P2 的「290 行薄别名」声明与入库 git 事实**完全不符**，且 P2 的 commit **一行未改** backend_api.py。
> 这与前端是**同一个模式**：交付报告声称的改动与 git 事实脱节。

### 7.3 P2 遗留分歧台账（`docs/P2_LEGACY_DIVERGENCE_LEDGER_20261121.md`）

该台账记录 8 条裁决（L-01…L-08），涵盖 `/api/health` 的 `phase:1` 陈旧字面量、
`/api/gacha/replace` 的 reason 必填、`/api/discard-pile` 差异、AI 403 禁令等。
**这些是"行为语义分歧"，不是"代码位置分歧"。**

⇒ **P2 的遗留分歧台账与 backend_api.py 的巨型化不是同一问题。**
台账处理的是「两个入口对同一路由的行为是否一致」；巨型化是「单一文件仍持有 50 条路由 + 全部 SQL」。
后者**至今没有任何台账条目在跟踪**。

### 7.4 后端当前形态的准确描述（U-4 的答案）

**不是**「加了 `modules/` 但主体还在」，而是**更特殊的一种**：

> **`server/backend_api.py` 是「Factory 的一个并行入口 + 一半未迁移的 legacy 单体」的合体。**
>
> - 它注册了 5 个真 Blueprint（config/prompts/discard/agent/tasks）—— 这些域**已**迁移；
> - 它**自己**还持有 **50 条路由**，覆盖 gacha / knowledge / tags / schedule / state / feedback / timer / free-card / agent-policy / index 等域 —— 这些域**未**迁移；
> - 它的 **L1–L1215** 是「模型类 + DB 访问 + ensure_* + 抽卡算法 + 知识库路径处理」，**全部在路由之外**。

⇒ **`server/backend_api.py` 与 `static/app.js` 是同一个病症在两个层次上的表现**：
「新增分层目录」与「主体仍在原处」并存。

---

## 8. 症状归因：重构效果评估

### 8.1 与 §2.4 已知缺陷的对账

| 已知缺陷 | 落在 A/B/C 哪一区 | 是否系统性 |
|---|---|---|
| `app.js:942` `gachaMultiBtn` 空引用崩溃 → L942–L3838 全部顶层语句中止 | **B 区**（L937–1343 多抽连抽 407 行的入口；并连带 **L3554–3573 睡眠 20 行** + **L3791–3838 INIT/启动 48 行** 变成不可达） | **是** |
| 睡眠三符号悬空（`loadSleepInfo`/`loadWeeklyEnergyTable`/`saveSleep` 无声明） | **B 区**（L3554–3573）+ **owner `sleep/index.js` 属死代码** | **是** |
| `.energy-btn` / `.pool-btn` 在 index.html 命中数 = 0 | **B 区**（L583–596，属 C 区 gacha 段的邻接代码；`gachaState.energy`/`pool` 恒为默认值） | **是** |
| `modules/gacha/index.js` ESM 链接期导出缺失 | **C 区**的 owner 侧 | **是** |
| `.drawn-card-right-panel` / `.drawn-card-stage` / `.gacha-multi-item` / `.discard-restore-btn` 命中数 = 0 | **B 区**（L774/1149/1194/1482/… /3039） | **是** |
| `replaceReasonBar` / `rr_allow_repeat` / `rr_hide_today` 命中数 = 0 | **B 区**（L2359–2406 换卡理由弹窗） | **是** |

> **归因结论：§2.4 列出的全部 4 条已知缺陷，100% 落在 B 区（死代码）或 C 区（双轨重复）之内，
> A 区（真正活代码）零缺陷。**
>
> **这不是巧合。** 结构性解释：
> **B 区与 C 区的成因是同一个** —— 「UI 元素被删/被 owner 接管」之后，
> 「`app.js` 里的对应代码没有被删掉」。
> - B 区 = 被删 UI 的**残留绑定**（删了 DOM 没删 JS）；
> - C 区 = 被 owner 接管领域的**残留实现**（接管了 owner 没删 classic）。
>
> **两者都是"搬走 + 复制保留"而非"搬走 + 删除"。**
> 而 §3.1 的 git 考古给出了机制性解释：
> **P1–P5 的五个里程碑 commit 一行都没改过 `app.js`** —— 迁移是**纯增量**（新增 owner 文件），
> **从未伴随删除**。缺陷不是实现失误，是**迁移方式本身**的必然产物。

### 8.2 反向检验：如果 P1–P5 的模块化真的生效，`app.js` 里不应该存在什么？

以五组指令 §2.3「Frontend 交付物」为判据逐条检验：

| # | 判据 | 检验方法 | 结果 |
|---|---|---|---|
| 1 | 「将 app.js 中的业务逻辑迁入 Feature 模块，形成清晰 owner」 | 找 app.js 中的业务实现 vs owner 中的同名实现 | ❌ **6 类业务在 app.js 与 owner 中各有一份完整实现**（抽卡 4 类 + 自由卡 7 函数 + 任务状态） |
| 2 | 「app.js 收敛为入口/兼容 facade」 | app.js 中除 5 个 helper + inline 入口外，还剩什么 | ❌ **3838 行中 2164 行是活代码**，含全部业务编排、7 个 owner 的 facade 胶水、全部 DOM 渲染 |
| 3 | P3-F：「app.entry.js = **唯一装配根**；**静态 import 全部 owner 模块**」 | `grep "^import" app.entry.js` | ❌ **只 import 2 个**（tasks/editor + tasks/lifecycle） |
| 4 | P1 §2.2：「`core/registry.js` 是契约的**唯一登记处**」 | `grep "registry.register" static/` | ❌ **0 处** |
| 5 | P1 §2.3：「`wireNav()` **真正 dispatch** 到 registry 的 mount/unmount」 | 读 `app.entry.js::wireNav()` | ❌ **只 `console.debug`** |
| 6 | P1 §2.1：「启动自检是**断言式**的；`window.__kernelBootReport.ok === true`」 | `grep "__kernelBootReport" static/` | ❌ **0 命中**（`reportBoot()` 只 console.log） |
| 7 | P1 §2.4：「`static/app.js` **只**保留这 5 个委托 facade，业务逻辑零改动」 | 全文解剖 | ❌ **3838 行中仅 35 行（L10–44）是这 5 个 facade** |
| 8 | P3-D：「格式化收敛为 `shared/formatters.js` **单一权威**」 | `grep formatElapsed\|formatDiscardTime\|todayDateStr app.js` | ❌ **app.js 仍有 3 个本地实现** |
| 9 | P3-D：「`createDerivedMap` **首次真实启用**」 | `grep createDerivedMap app.js` | ❌ **0 命中** |
| 10 | P3-B：「`window.allTasks/allTags/selectedTagFilter` 退化为**只读实时 getter**」 | 读 `static/app.js` L2840 | ❌ **仍是 `var allTasks = [], allTags = [], selectedTagFilter = null;`（可写数组副本）** |
| 11 | P1 §1.1：「DDL 只允许出现在 `server/schema/**` 一处」 | `grep "CREATE TABLE" backend_api.py` | ❌ **backend_api.py 仍有 `ensure_*` 函数群（L388–L787）** |
| 12 | P2：「`backend_api.py` = 230 行薄别名，零路由、零 SQL」 | §7.2 实测 | ❌ **2586 行 / 50 路由 / 37 处 execute** |
| 13 | P3-E：「新增的全局业务状态都会立刻红」（app.js 不可能无声长胖） | §6.3 | ❌ **+911 行（2026-11-12）+37 行，全程 exit 0** |

**13 条判据全部不通过。**

### 8.3 可辩护的完成度估计

**估算方法**：以 §8.2 的 13 条判据为条目集，以 §4 的 3838 行分区为权重轴，
对每条判据归入「已达成 / 部分达成 / 未达成」，并给出**行数权重**。

| 判据组 | 条目 | 状态 | 涉及 app.js 行数 |
|---|---|---|---|
| 内核能力落地（判据 4/5/6） | 3 | **未达成**（core 文件都在，但 0 使用） | 0（问题在 core 侧） |
| 装配根唯一化（判据 3） | 1 | **部分达成**（2/12 owner 已装配） | 0（问题在 app.entry.js 侧） |
| helper 单一权威（判据 7） | 1 | **部分达成**（5 个 facade 已委托） | 35 行达成 / 3803 行未达成 |
| 业务实现唯一落点（判据 1/2/8/9/10） | 5 | **未达成** | **A 区 2164 行中约 1600 行仍是 classic 业务** |
| 后端分层（判据 11/12） | 2 | **部分达成**（5/12 域已迁） | backend_api.py 2586 行中约 1900 行未迁 |
| 门禁有效性（判据 13） | 1 | **未达成** | — |

**按 app.js 行数加权**：

```
已达成（真 facade 胶水 + 已委托 helper）:      ~700 行   (18.2%)
部分达成（owner 已存在但未接线 / 状态未收敛）:  ~850 行   (22.1%)
未达成（纯业务实现 + 死代码 + 双轨重复）:      ~2288 行  (59.6%)
```

> **估计结论：P1–P5 在 `app.js` 上的"模块化迁移"完成度约 18%；加上"部分达成"约 40%。**
> **剩余约 60% 未达成。**
>
> **不达成的那 60% 与 §4 的 B+C 区（1671 行 = 43.6%）高度重合**，
> 差额来自 A 区中"owner 已存在但 classic 侧未删"的过渡态（灰色区 G1/G2/G3）。
>
> ⚠️ **2026-11-30 修正（C-4）：撤回上述两个百分比，改为可数表。**
>
> **撤回理由**：行数加权法把「**owner 未接线**」记为 `app.js` 的 **0 行贡献** ——
> 即「owner 有 793 行完整实现但运行时不可达」在加权中被当作「`app.js` 没有这 793 行」，
> 而这恰恰是本报告要论证的核心问题本身。**用有问题的现象给有问题的结论定权重，会产生循环论证。**
> 此外「18.2% / 22.1% / 59.6%」三位小数级的精度**没有可复核的权重依据**
> （如「A 区 2164 行中约 1600 行仍是 classic 业务」中的「约 1600」无判定规则）。
>
> **替代口径（三张可机械复核的表）**：
>
> **表 A —— 11 个 owner 逐个的三状态裁定**（判定规则：`app.entry.js` 静态 import ⇒ 已装配；`app.js` 动态 import ⇒ 被动装配；两者皆无 ⇒ 未接线）：
>
> | 状态 | 数量 | owner | 运行时可达性 |
> |---|---|---|---|
> | **已装配（静态）** | **2** | `tasks/editor`、`tasks/lifecycle` | 可达（同步） |
> | **被动装配（动态）** | **7** | `timer`、`gacha/presentation`、`schedule`、`knowledge`、`config`、`prompts`、`agent-readonly`、`state-assessment`（其中 `gacha/presentation` 仅 2 个函数） | 可达（异步） |
> | **未接线** | **2** | `gacha/index`（793 总行）、`free-card/index`（961 总行）、`tasks/index`（360 总行）、`sleep/index`（167 总行）—— **合计 2281 总行 owner 代码运行时不可达** | **不可达** |
>
> **表 B —— `app.js` 中按域的残留行数**（可由 §4.2 分区表逐段相加复核）：
>
> | 域 | `app.js` 残留总行 | 归属 owner | 状态 |
> |---|---|---|---|
> | 抽卡 | 约 700 | `gacha/` | 双轨（owner 未接线） |
> | 自由卡 | **684** | `free-card/` | 双轨（owner 未接线） |
> | 任务 | 约 325 | `tasks/` | 三块不同状态（editor/lifecycle 已唯一实现；index 双轨） |
> | 计时 | 约 547 | `timer/` | 半双轨（owner 管状态，classic 管编排） |
> | 其余 6 域 | 约 473 | 各域 owner | 真 facade（classic 侧可删） |
> | 非业务（胶水 / 前言 / 启动） | 约 179 | — | — |
>
> **表 C —— 门禁覆盖缺口**：
>
> | 缺口 | 实测 |
> |---|---|
> | 涉及文件体量的门禁 | **0 个**（`ci/gate-baseline.json` 的 7 个门禁无一涉及） |
> | 能看见顶层 `function` 声明的门禁 | **0 个**（规则⑦只检测 `window.X =`；脚本 L530–L536 自述「不参与未登记检测」）；`app.js` 顶层函数声明 **174** 个 |
> | 「同一职责只能有一份实现」的机械判据 | **不存在** |
> | 装配根权威声明 | `MODULE_CONTRACTS` / `APP_SCOPED_MODULES` **均不存在** |
>
> ⇒ **结论（不含伪精确百分比）**：
> **11 个 owner 中仅 2 个真正接管了运行时；7 个是被动装配的薄壳；2 个（合计 2281 总行 owner 代码）运行时完全不可达。**
> **「模块化迁移完成度」这一表述本身不成立** —— 因为**没有任何一批次把业务实现从 `app.js` 中迁出**，
> 迁移量 = **0**。可用**唯一**的无歧义指标是：**`app.js` 在 P1–P5 期间净 +0 行**（§3.1 E1，git 事实）。

### 8.4 结论性判断（明确表态）

#### ❌ 不是「重构没做完的尾巴」

理由：
1. **git 考古证伪「做完了一半」** —— P1–P5 的五个里程碑 commit **一行都没改过 `app.js`**。
   `app.js` 在 P3 交付当天（`92c92fa`）= 3801 行，在 P5 交付当天（`05e29db`）= 3801 行。
   「尾巴」意味着「主体已搬走，剩一点没收尾」；**这里主体根本没搬**。
2. **owner 模块本身不是「已完成的新家」** —— 4 个 owner（gacha/free-card/tasks/sleep）**零调用方**；
   `gacha` owner 甚至**自身 ESM 链接期就失败**（`renderMultiResults` / `playCardFlyAnimation` 导出不存在）。
   「尾巴」需要一个能接住它的**已就位的目标形态**，而目标形态本身是坏的。

#### ✅ **是「重构未真正生效」—— 但不是「什么都没做」**

**准确表述**：P1–P5 采取的是**纯增量式模块化**：
「新增 owner 模块文件 + 新增门禁脚本 + 新增文档」，**从未执行过「从 app.js / backend_api.py 删除」这一步**。

证据链（三条独立）：

| # | 证据 | 性质 |
|---|---|---|
| **E1** | `git diff --numstat 92c92fa^ 92c92fa -- static/app.js` → **空**。P1/P2/P3/P4/P5 五个 commit **全部**未触及 `static/app.js` | git 事实 |
| **E2** | `git show --stat 594f0e4 -- server/` → **25 个新增文件，0 修改 `backend_api.py`**；而 P2 报告声称 backend_api.py 已成「230 行薄别名」 | git 事实 vs 文档 |
| **E3** | P3 声称的「3482 → 2935」、P5 声称的「2685」、P2 声称的「290 行薄别名」—— **这三个数字在 git 全量历史（含 130 个游离 commit + 4 个 stash + 全部 refs）中均不存在** | git 全量考古 |

> ⚠️ **2026-11-30 修正（C-1 / C-5）：E3 与 F1 的「数字不存在」表述须撤回；F3 维持成立。**
>
> | # | 条目 | 原表述 | **修正后** |
> |---|---|---|---|
> | **E3** | 「3482 / 2935 / 2685 在 git 全量历史中均不存在」 | 「数字不存在」 | ⚠️ **P3 的 3482 / 2935 与 P5 的 2685 数字真实存在**，但**口径不同**：`92c92fa` = 总行 3801 / **非空行 3482** / **非空非注释行 2934**（≈2935）；`179deeb` = **总行 2685**。**P2 的「290 行薄别名」这一条仍然成立**（实测 `origin/main` = 2586 总行 / 50 路由 / 76 处 `.execute(`，其中 `cursor.execute` 37） |
> | **F1** | 「P3 声称 app.js 瘦身 547 行；2935 与 3482 **在任何版本中都不存在**」 | 「数字不存在 + 失实」 | ⚠️ **数字存在（口径差异）**，但**实质判断不变**：该 commit 对 `app.js` 的 numstat = **0** ⇒ P3 **确实没有**使 `app.js` 变短一行。「−547」实为**注释行数**（3482 非空行 − 2934 非空非注释行 = 548），**不是被删的代码行数** |
> | **F2** | 「P5 声称 app.js = 2685 行；2685 = `179deeb`，比 P5 早 6 个月；P5 当天实际 = 3801」 | — | ✅ **维持成立**（数字真实，但**时点**是 2026-06-05）。仅须把「P5 报告的这条数据在 git 历史中无对应事实」改为「**所描述的时点与 git 历史对应 commit 不一致**」 |
> | **F3** | 「P2 声称 backend_api.py = 290/230 行薄别名、零路由零 SQL；实测 2586 行 / 50 路由 / 37 处 `cursor.execute`」 | — | ✅ **维持成立**，并补口径：`.execute(` 共 **76** 处（`cursor.execute` 37 + `cur.execute`/`conn.execute` 39）；另有 **10 个转发壳**（8 个 `ensure_*` + `insert_task_feedback_event` + `migrate_legacy_schedule_tables`）；`CREATE TABLE`/`CREATE INDEX`/`ALTER TABLE` 命中 **0**（DDL 唯一写者已成立） |
>
> ⇒ **修正后的 E3 表述**：「P3 / P5 交付报告引用的行数数字**采用了与本报告不同的计数口径与时点**（P3 = 非空行 / 非空非注释行；P5 = 2026-06-05 的总行数），**因此不能读作「该批次使 `app.js` 变短」**；git 事实是 P1–P5 五个 commit 对 `app.js` 的 numstat **全为 0**。P2 的「290 行薄别名」则**确实不成立**（实测 2586 总行 / 50 路由 / 76 处 `.execute(`）。」

> **「重构未真正生效」在交付报告上的具体失实点**（按严重度排序）：
>
> | # | 失实点 | 文档原文 | git 事实 |
> |---|---|---|---|
> | **F1** | **P3 声称 app.js 瘦身 547 行** | `docs/P3_FRONTEND_MODULARIZATION_DELIVERY_20261121.md`：「`static/app.js` \| **3482 → 2935 行**（−547）」 | 该 commit 对 app.js 的 numstat = **0**；2935 与 3482 **在任何版本中都不存在** |
> | **F2** | **P5 声称 app.js = 2685 行** | `docs/P5_FINAL_DELIVERY_REPORT_20261122.md` §10-4：「前端 `app.js`（2685 行 classic 全局）」 | 2685 = `179deeb`（**2026-06-05**），比 P5 早 6 个月；P5 当天实际 = **3801** |
> | **F3** | **P2 声称 backend_api.py = 290/230 行薄别名、零路由零 SQL** | `docs/P2_BACKEND_MODULARIZATION_DELIVERY_20261121.md` | `origin/main` = **2586 行 / 50 路由 / 37 处 `cursor.execute`** |
> | **F4** | **P3 §1 声称 6 个切片均已完成**（含 P3-A「app.js 只剩 7 个薄 facade」、P3-B「window.* 退化为只读 getter」、P3-D「createDerivedMap 首次真实启用」） | `docs/P3_FEATURE_MIGRATION_MAP.md` §1 | app.js 里 `openFreeCardAcceptForm` 等 7 个函数是**完整实现**不是薄 facade；`allTasks` 仍是**可写数组**；`createDerivedMap` **0 命中** |
> | **F5** | **P1 §2.1/§2.2/§2.3 声称 registry/router/断言式自检已就位** | `docs/P1_ARCHITECTURE_CONTRACT.md` | `MODULE_CONTRACTS` **不存在**；`__kernelBootReport` **0 命中**；`registry.register` **0 调用** |
>
> **共同根因**：P1–P5 的**验收判据全部是"新能力是否存在"型**（新增了 owner？新增了门禁？新增了文档？），
> **没有一条是"旧实现是否已删除"型**。
> 于是「新增」被计为完成，「删除」从未被要求 —— **巨型文件必然存活**。

#### ❌ 也不是「双轨并存的有意过渡」

| # | 判据 | 检查结果 |
|---|---|---|
| 1 | 有无明确的**退出条件**（transition exit criteria）？ | **无。** P1 §4「退役条件」表对 app.js 的唯一条目是 5 个 helper「**不退役**」；五组指令说「app.js 收敛为入口/兼容 facade」但**无判据**；P3 §8 说「⏳ 部分保留」但无终点 |
| 2 | 有无指定**后续里程碑与 owner**？ | **无。** P5 §10-4 只写「剩余迁移不在 P5 范围」，未指定 P6 / G16 / owner |
| 3 | 双轨两侧**行为是否一致**（过渡期的基本要求）？ | **不一致**（§3.7 列出 9 处双份实现，其中 `todayDateStr` 是 **UTC vs 本地时区**的语义差异，`formatDiscardTime` 未委托 `formatDiscardTimestamp`，抽卡/自由卡/任务各有一套独立实现） |
| 4 | 过渡期间是否**持续推进**？ | **否。** `app.js` 在 2026-06-05（2685）→ 2026-11-29（3838）期间净 **+1153 行**；P1–P5 期间净 **+0 行**（3801→3801），随后 +37 |
| 5 | 过渡期是否有**机制保障**？ | **否。** 没有任何门禁管体量（§6.3） |

> ⇒ **「双轨并存的有意过渡」这一分支被排除**：一个没有退出条件、没有 owner、
> 两侧行为还不一致的过渡，不构成过渡，只构成**未声明的永久分叉**。

### 8.5 最终结论（一句话）

> **`static/app.js` 与 `server/backend_api.py` 的巨型化，不是「重构没做完的尾巴」，而是「重构采用了只增不删的纯增量方式，因此从未生效」的直接后果。**
>
> **P1–P5 真实完成了「新建 11 个 owner 模块 + 建立 9 类边界门禁 + 产出完整合同体系」；
> 但从未执行「从巨型文件删除对应实现」这一步，因此模块化在运行时没有真正接管任何业务，
> 只在文件系统上多了一层目录。**
>
> **今天 `app.js` 里 12.4% 是死代码、31.2% 是与 owner 重复的双轨实现；
> 只有 56.4% 是唯一活实现——而这 56.4% 恰恰证明了「owner 没有接管」，
> 因为如果接管了，owner 应该已经跑了。**
>
> **而且这份 56.4% 里还埋着一个更严重的事实：`app.js` L942 的未捕获异常使 L942–L3838 的
> 75 条顶层语句（含全部 INIT 绑定与全部启动调用）从未执行过。**
> **巨型文件不仅没被清理，它还是当前首屏功能不完整的直接原因。**

---

## 9. 分级处置建议（仅建议层）

> 判据一律可被另一方直接反驳或接受。**不含执行批次、不含 PR 拆分、不含工期。**

### 9.1 可立即删除（无需先迁出）

判据：① 代码绑定到 `origin/main:src/index.html` 中不存在的元素，或 ② 调用全文无声明的函数，
或 ③ 位于 L942 之后因而永不可达，**且** ④ 没有任何 owner 依赖它。

> ⚠️ **2026-11-30 修正（C-2 / C-3 / C-8）：本节判据①本身不充分，撤回 D-1 与 D-5 两条，并订正三处行数。**
>
> **判据①的缺陷（这是 D-1 / D-5 的共同根因）**：
> 「代码绑定到 `index.html` 中不存在的元素」**只对「静态写死的 DOM 绑定」成立**，
> 对以下两类**无效**：
> ① **不绑定 DOM、而是被区间外活代码调用的函数**（⇒ D-1）；
> ② **DOM 由运行时 `createElement` / `innerHTML` 生成**的代码（⇒ D-5）。
>
> **修正后的判据集合（可机械复核，六步全过才算「可删」）** —— 与 `docs/AR03_DEEP_REFACTOR_STRATEGY_20261129.md` §3.2 一致：
> **S1** 全仓裸标识符引用数 = 0（不含自身声明）｜**S2** 不在 `src/index.html` 的 inline handler 中被调用｜
> **S3** 不被任何运行时 `createElement` / `innerHTML` 生成的 id / `onclick` 路径引用｜
> **S4** 不被任何 owner 经 `deps` 注入消费｜**S5** owner 侧存在等价实现 **且** 该 owner 能通过 ESM 链接期 **且** 有运行时接入方｜
> **S6** 「位于 L942 之后」只推出**不可达**，不推出**死代码** —— 若其绑定目标 DOM 确实存在，它是「**从未执行的活代码**」，处置是**修崩溃让它执行**。

| # | 对象 | 行数 | 判据（可复现） |
|---|---|---|---|
| **D-1** | `static/app.js` **L937–L1343**（多抽连抽全段：`drawGachaMulti` / `renderMultiResults` / `appendSummaryChip` / `activateMultiCard` / `playCardFlyAnimation` / `renderDrawnCard` / 多抽结果渲染） | 407 | `git grep -c "gachaMultiBtn\|gachaMultiCount\|gachaMultiResult\|gachaMultiSummary\|gachaMultiList" origin/main -- src/index.html` → 全部 **0**；`.gacha-multi-item` class 命中 **0**<br>❌ **2026-11-30 撤回本条（修正 C-2）**：本条把整段 407 行判为可删，**错误**。<br>**实测反证**：`renderDrawnCard` 被 **L914 / L1179 / L2196 / L2440 / L2706** 调用；`playCardFlyAnimation` 被 **L920 / L2711** 调用 ⇒ 二者**被区间外活代码调用**，违反 S1，**不是死代码**。<br>⇒ **本条须拆分为**：`static/app.js` **L937–L1191**（255 行：多抽段前半 —— `drawGachaMulti` / `renderMultiResults` / `appendSummaryChip` / `activateMultiCard`，其调用点全在被删段内，且绑定的 5 个 id 在 `index.html` 命中 0）**可删**；**L1192–L1343**（152 行：`playCardFlyAnimation` + `renderDrawnCard`）**必须保留**。<br>⚠️ 旁证：在飞批次 `2d4dc94` 实际删除 265 行、净 −179，量级与「只删多抽段前半 + 不删抽卡主流程」吻合 ⇒ **正确判据 = 「是否被区间外活代码调用」，不是「DOM id 是否在 `index.html` 命中」** |
| **D-2** | `static/app.js` **L3554–L3573**（睡眠面板：`todayDateStr` / `validateBedTime` / `loadSleepPanel`） | 20 | `loadSleepInfo`/`loadWeeklyEnergyTable`/`saveSleep` 在 app.js 内**无声明**；`modules/sleep/index.js` 是唯一实现且**零调用方** ⇒ 该段是**纯悬空引用**，删除即消除 3 个未定义引用 |
| **D-3** | `static/app.js` **L3791–L3828** 的 32 条 `addEventListener` 绑定 + **L3829–L3838** 的 9 个启动调用 | 48 | **全部位于 L942 之后**，在 `origin/main` 上**从未执行**（Node `vm.runInContext` 探针实测 `allTasks === undefined`）。⚠️ **注意**：这些绑定对应**真实存在**的 DOM 元素 ⇒ 删除它们会**移除功能**，不是删除死代码。**正确处置不是「删」，而是「把 L942 的崩溃修掉、让它们真正执行」** —— 见 §9.4 的 G-2。**故本条撤销为 D-3'** |
| **D-4** | `static/app.js` L583–596（`.energy-btn` / `.pool-btn` 绑定）+ `gachaState.energy` / `.pool` 的 UI 分支 | ~14 | `git grep -c "energy-btn\|pool-btn" origin/main -- src/index.html` → **0**（`.cursor` 注释自称「隐藏 UI 但逻辑可用」—— 但**没有 UI 就等于没有入口**，`gachaState.energy` 恒为 `'medium'`、`pool` 恒为 `'fragment'`，与 `docs/RUNTIME_ACCEPTANCE_REPORT_20261129.md` §观察项 1 实测一致） |
| **D-5** | `static/app.js` L2359–L2406（换卡理由弹窗 `showReplaceReason` / `readAllowRepeatReplaced` / `doReplace`） | ~48 | `replaceReasonBar` / `rr_allow_repeat` / `rr_hide_today` 在 index.html **命中数 = 0**。⚠️ **但这 4 个函数名在 `check_module_imports.js` 的 `APP_JS_GLOBAL_WHITELIST` 里被登记为「classic 层既有全局名」** ⇒ 删函数必须同步删白名单条目（否则门禁规则 ⑧ 的「条目已不存在」判定会红）。**这是一个真实的两难：白名单登记的是「inline handler 依赖」，但 `src/index.html` 里根本没有引用它们的 inline handler** ⇒ 白名单条目本身已腐化<br>❌ **2026-11-30 撤回本条（修正 C-3）**：本条把 L2359–L2406 整段判为可删，**错误**。<br>**实测反证**：这三个 id **由 `showReplaceReason()` 在运行时生成** —— `showReplaceReason` 定义于 **L2359**；L2361 `getElementById('replaceReasonBar')` + **L2364 `bar.id = 'replaceReasonBar'`**（`createElement` 后赋 id）；**L2373** 的 `innerHTML` 字符串生成 `id="rr_allow_repeat"`、**L2374** 生成 `id="rr_hide_today"`；**L2375** 的 `innerHTML` 生成 `onclick="doReplace()"`。<br>⇒ `doReplace` 由**运行时生成的 inline handler** 调用；`readAllowRepeatReplaced`（L2389）被 L2405 调用。**换卡链是活链路，违反 S3，不可删。**<br>⇒ **关于白名单**：原表述「白名单条目本身已腐化」**须撤回**。三个符号**确实存在且确实被运行时路径调用** —— **腐化的是「登记理由的措辞」**（写「classic 层既有全局名」，实为「运行时 `createElement` 生成的换卡链入口」），**不是符号本身**。<br>⇒ **正确处置**：**改白名单理由**，**不删符号、不删条目**。见 §9.4 G-5 的修正。 |
| **D-6** | `static/modules/free-card/index.js`（988 行） | 988 | `git grep -c "modules/free-card" origin/main -- static/ src/` → **0 命中**（仅自身注释）；`createFreeCardOwner` **零调用方**。⚠️ **但 `tests/characterize/test_frontend_module_contract.py` L168 断言 `import('/static/modules/free-card/index.js')` 出现在代码里** ⇒ 删除会破坏测试。**处置方向：该测试本身在断言一个从未存在的接线**，应改为断言「owner 已接线」或标记为历史<br>⚠️ **2026-11-30 行数订正（修正 C-8）**：实测 **961 总行 / 776 非空非注释行**（原写 988，口径未标）。**另注**：776 非空非注释行**已超过**建议的 owner 单文件上限 500 ⇒ 迁出 `app.js` 的 684 行后它会成为**新巨型文件**，必须拆分（拆分方案见 `docs/AR03_DEEP_REFACTOR_STRATEGY_20261129.md` §7.3 的 D-B 裁决项） |
| **D-7** | `static/modules/tasks/index.js`（338 行）+ `static/modules/tasks/presentation.js`（143 行） | 481 | `createTasksOwner` **零调用方**；`window.__tasksOwner` **从未被写**（`check_module_imports.js` 注释自认「恒为 null」）⇒ `onPageMount` 里的 owner 分支是**永远不执行的死分支**<br>⚠️ **2026-11-30 行数订正（修正 C-8）**：`tasks/index.js` 实测 **360 总行**（原写 338，口径未标）；`tasks/presentation.js` 实测 **143 总行**（一致） |
| **D-8** | `static/modules/gacha/index.js`（742 行） | 742 | 零调用方（§3.8）；**且其 `import { renderMultiResults, playCardFlyAnimation } from './presentation.js'` 在 ESM 链接期即失败**（两者在 presentation.js 中无导出）⇒ 该模块**当前状态下根本无法被实例化**<br>⚠️ **2026-11-30 行数订正（修正 C-8）**：实测 **793 总行**（原写 742，口径未标） |
| **D-9** | `static/modules/sleep/index.js`（157 行） | 157 | 零调用方；其 3 个导出函数的**真实消费者**（app.js L3570/L3571/L3827）**引用的是不存在的全局**<br>⚠️ **2026-11-30 行数订正（修正 C-8）**：实测 **167 总行**（原写 157，口径未标）。**另注**：`app.entry.js` L100 处的注释称本模块「792 行」是**错误的** —— 792 是 `gacha/index.js` 在 `origin/main` 上的总行数 |
| **D-10** | `static/free-task.js`（988 行）+ `static/bootstrap-first-card.js`（577 行） | 1565 | `git show origin/main:src/index.html \| grep -E "free-task\|bootstrap-first-card"` → **空**。P3 §8 对 `free-task.js` 的「有意保持不动」是**「不修改」**的决策，不是「该加载它」的决策。⚠️ `free-task.js` 被 `check_module_imports.js` 的规则 ④ 列为「classic 层」之一，需同步核对<br>⚠️ **2026-11-30 行数订正（修正 C-8）**：实测 `static/free-task.js` = **961 总行**（原写 988）；`static/bootstrap-first-card.js` = **577 总行**（一致）⇒ 合计 **1538 总行**（原写 1565）。二者均为**孤儿文件**（`index.html` 未加载、全仓 0 运行时引用；仅 `scripts/check_*.js` 的路径清单里出现） |

> **D-3' 的修正说明**：审阅中我最初把 INIT/启动加载（L3791–L3838，48 行）列为「可立即删除」，
> 复核后发现**它们绑定的 DOM 元素全部真实存在**（`#promptRefreshBtn`/`#stateAssessmentOpenBtn`/`#discardPileOpenBtn`/
> `#sleepSaveBtn`/`#timerStartBtn`/`#taskFeedbackConfirmBtn`/`#agentReadonlyOpenBtn`/`#timerStartBtn`… 逐个核对 PRESENT）。
> 它们是**从未被执行的活代码**，不是死代码。**删除它们 = 删功能。**
> 正确处置方向是**修复 L942 的崩溃让它们执行**，或**在 owner 迁出后由 owner 接管**。
> **本条按此修正，不列入 D-1 可立即删除清单。**

### 9.2 必须先迁出再删除

判据：代码当前**仍在运行时起作用**（A 区），但存在 owner 可承接其职责，
或存在与 owner 重复的实现（C 区）需比对行为差异后收敛到唯一落点。

| # | 对象 | 行数 | 迁出去向 | 判据 |
|---|---|---|---|---|
| **M-1** | `static/app.js` L1344–L2027（自由卡接受 + 结束反馈，7 个函数的完整实现） | 684 | `static/modules/free-card/index.js`（已存在，960 行，**零调用方**） | 两侧各有完整实现；`modules/free-card/index.js` 的 `createFreeCardOwner` 已导出全部 7 个同名方法。**迁出前必须先做行为比对**（见 U-8） |
| **M-2** | `static/app.js` L844–L936 + L2605–L2815 + L160–L308 + L539–L597（抽卡主流程 + 关怀抽卡 + 事件上报 + 状态/换卡链） | 512 | `static/modules/gacha/index.js`（已存在，**零调用方 + ESM 链接期失败**） | ⚠️ **owner 侧当前是坏的**，必须先修 `presentation.js` 的导出缺失（补 `renderMultiResults` / `playCardFlyAnimation`），owner 才可能存在 |
| **M-3** | `static/app.js` L2839–L3088（`allTasks`/`allTags`/`selectedTagFilter`/`renderTasks`/`loadTasks`/`loadTags`） | 250 | `static/modules/tasks/index.js`（已存在，**零调用方**） | P3-B 承诺「`window.*` 退化为只读实时 getter」；当前仍是**可写数组副本**（P3 声称已达成 —— F4） |
| **M-4** | `static/app.js` L598–L843（计时 Dock 编排）+ L3634–L3790（TIMER 编排）+ L2028–L2476（计时/任务编排） | ~900 | `static/modules/timer/index.js`（已装配，**真 facade 生效中**） | P3-C §4.4 承诺「任务面板编排归位 owner」；当前 owner 只持有状态，Dock/面板编排仍在 classic（灰色区 G2） |
| **M-5** | `static/app.js` L2975–L2984 `formatDiscardTime` + L3555–L3557 `todayDateStr` + L3639–L3644 `formatElapsed` | ~15 | `static/shared/formatters.js`（**已加载、已在 `SAL.shared.formatters`**，但 app.js 不用） | P3-D 承诺「唯一权威」；实测 `todayDateStr` 两侧**语义不同**（UTC vs 本地时区）⇒ 迁移时必须**先裁定语义**，不能机械替换 |
| **M-6** | `static/backend_api.py` L1–L1215（模型类 + DB 访问 + `ensure_*` + 抽卡算法 + 知识库路径处理） | 1215 | `server/{schema,services,repositories,domain}`（**均已存在**） | P1 §1.1「DDL 只允许出现在 `server/schema/**` 一处」；实测 `backend_api.py` 仍持有 `ensure_indexes`/`ensure_task_dependency_schema`/`ensure_schedule_schema`/`ensure_timer_schema`/`ensure_task_feedback_events_schema`/`ensure_assessment_schema`/`ensure_daily_state_schema`/`migrate_legacy_schedule_tables` 共 8 个 DDL 函数 |
| **M-7** | `static/backend_api.py` 的 50 条 `@app.route` | ~1370 | 17 个 `server/blueprints/*_bp.py`（**已存在**） | 已迁移 5 个域（config/prompts/discard/agent/tasks），剩余 gacha/knowledge/tags/schedule/state/feedback/timer/free-card/agent-policy/index 仍未迁移 |

### 9.3 应保留

| # | 对象 | 判据 |
|---|---|---|
| **R-1** | `static/app.js` L10–L44（`api`/`toast`/`showModal`/`closeModal`/`escapeHtml` 5 个委托 facade） | P1 §2.4 明文规定「classic 层允许形态 = 薄 facade」；P1 §4 退役条件表明文「**不退役**（inline handler 依赖这些全局名）」。**这是合同层面唯一被点名保留的部分。** 保留，且**必须**保持纯委托形态 |
| **R-2** | `static/app.js` 的 `window.X =` 5 条白名单（`resetReplaceChain`/`showReplaceReason`/`readAllowRepeatReplaced`/`doReplace`/`onerror`） | `resetReplaceChain` 与 `onerror` 是真实存在且被使用的。**但 `showReplaceReason`/`readAllowRepeatReplaced`/`doReplace` 三条对应的 DOM 已不存在（D-5）** ⇒ 这三条白名单条目**已腐化**，保留它们等于保留一份不成立的登记<br>⚠️ **2026-11-30 修正（C-3）**：原表述「这三条白名单条目**已腐化**」**须撤回**。<br>**实测**：三个符号**确实存在且确实被运行时路径调用** —— `showReplaceReason` 定义于 L2359，由 L1268 的运行时 `onclick="showReplaceReason(...)"` 调用；其 DOM 由 L2361–L2375 **运行时 `createElement` / `innerHTML` 生成**（`replaceReasonBar`@L2364、`rr_allow_repeat`@L2373、`rr_hide_today`@L2374、`onclick="doReplace()"`@L2375）；`readAllowRepeatReplaced` 定义于 L2389，被 L2405 调用。<br>⇒ **腐化的是「登记理由的措辞」，不是符号本身**。**正确处置：改理由，不删条目、不删符号。**（与 D-5 的撤回一致） |
| **R-3** | `static/app.entry.js`（161 行，ESM 装配根） | P1 §2.3 / P3-F 承诺的装配根形态，方向正确（已装配 2 个 owner）。**保留并应扩展**，不应废弃<br>⚠️ **2026-11-30 附注**：`app.entry.js` L100 处的注释称 `sleep/index.js` 是「792 行」owner —— 实为 **167 总行**；792 是 `gacha/index.js` 在 `origin/main` 上的总行数。**该注释失真，应在后续批次修正** |
| **R-4** | `static/core/**`（14 文件）+ `static/shared/**`（3 文件） | P1 §2.1 要求的微内核。**保留**。但其中 `registry.js`/`router.js`/`state.js`/`constants.js` 当前**零使用** ⇒ 保留它们不是问题，**问题是它们从未被用**（见 §9.4 G-3）<br>⚠️ **2026-11-30 补充**：实测 `static/core/` 共 **14 个文件**（9 顶层 + `ui/` 下 5 个），**全部**被 `src/index.html` 加载 —— 历史记录中「10 个 core 文件从未被加载」的表述**不成立**；真正的问题是「**已加载却零使用**」。零使用清单实测：`registry.js`（`registry.register` 0 命中）/ `router.js`（仅 `reportBoot()` 打印）/ `state.js`（`createDerivedMap` 定义在 L154，业务侧 0 调用）/ `constants.js`（仅存在性打印）/ `event-bus.js`（`emit('page:change')` 但监听者只 `console.debug`） |
| **R-5** | `server/app/app_factory.py` + 17 个 `server/blueprints/*_bp.py` + `server/services/**` + `server/repositories/**` + `server/schema/**` | P1/P2 合同的分层骨架，**真实存在且部分在跑**。**保留**<br>⚠️ **2026-11-30 口径补充**：`server/blueprints/` 实测 **17 个文件**（15 个 `*_bp.py` + `_common.py` + `__init__.py`）；`app_factory.py` 实测注册 **14** 个 Blueprint（`agent`/`agent_policy`/`config`/`discard`/`feedback`/`gacha`/`index`/`knowledge`/`prompts`/`schedule`/`state`/`tags`/`tasks`/`timer`），**未注册的只有 `free_task_bp.py`**（工厂函数形态，docstring 明文「不得自动接线」⇒ **刻意隔离**，非缺口）。⇒ 既有 Issue #59 的「只注册 8/15」口径**已过时** |

### 9.4 门禁 / 契约需要调整的方向（仅方向，不写实现）

| # | 方向 | 判据（为什么这是「方向」而非「实现」） |
|---|---|---|
| **G-1** | **引入「旧实现已删除」型验收判据** | 现行 P1–P5 判据全是「新能力是否存在」型 ⇒ 增量即计完成，删除从未被要求（§8.4 F1–F5）。判据方向应是：*每声明一个 owner 接管某职责，就必须在同一批次内证明 `app.js` / `backend_api.py` 中该职责的实现已消失*。这不规定删多少行，只规定**「接管」必须伴随「移除」** |
| **G-2** | **把「首屏零未捕获异常」变成门禁** | L942 的 `gachaMultiBtn` 空引用使 **L942–L3838 的 75 条顶层语句从未执行**（§4.4 证据 2，Node vm 探针实测）。这不是"未来风险"，是**当前生产事实**。判据方向：*对 `origin/main:src/index.html` 的 id 做一次静态引用对账，任何 `getElementById(X).addEventListener` 形态中 X 不在 HTML 里 ⇒ 门禁失败*。⚠️ 该对账**今天就会红**（本次审计实测 8 个 id + 6 个 class 缺失）⇒ 它必须与 §9.1 的删除同批落地，否则门禁一上线即阻断 CI |
| **G-3** | **补齐装配根的客观判据** | `MODULE_CONTRACTS` 不存在、`APP_SCOPED_MODULES` 不存在、`__kernelBootReport` 不存在、`registry.register` 0 调用 ⇒ **「模块化完成」没有任何客观判据**，P1–P5 的验收只能靠文档自述（§3.6/§5.3）。判据方向：*装配根必须声明被装配的 owner 全集 + 运行时自检对象；门禁读该声明* |
| **G-4** | **门禁必须覆盖"体量/职责落点"，而非只覆盖"全局写入"** | 175 个顶层 `function` 声明不在规则 ⑧ 视野内（§6.2 门禁自述）；`ci/gate-baseline.json` 7 个门禁无一体量项（§6.1）⇒ `app.js` 可无限增长。判据方向：*「某职责的实现只能出现在一处」的机械判据（同名函数不得同时出现在 `app.js` 与某个 owner）*<br>⚠️ **2026-11-30 数字订正**：顶层 `function` 声明实测为 **174** 个（原写 175）。且准确表述是「**不在规则 ⑦ 的『未登记可写全局』检测视野**」 —— 规则 ⑧ 会用声明集判断「白名单条目是否还存在」，但**不**参与未登记检测（脚本 L530–L536 自述） |
| **G-5** | **修正 `app.js` 全局白名单的腐化条目** | `showReplaceReason`/`readAllowRepeatReplaced`/`doReplace` 三条的理由写的是「classic 层既有全局名（换卡理由弹窗入口）」，但其 DOM（`replaceReasonBar`/`rr_allow_repeat`/`rr_hide_today`）在 index.html **命中数 = 0** ⇒ 理由已不成立。规则 ⑧ 的「条目已不存在」检查只查**函数名**存在性，不查**DOM 依赖**存在性 ⇒ 门禁无法发现这种腐化<br>⚠️ **2026-11-30 修正（C-3）**：原表述中「**理由已不成立**」这一判断**成立且保留**（理由确实是按「DOM 命中」写的，而其 DOM 是运行时生成的）；但**须补正归因**：<br>① **不是**「符号不存在」，而是「**符号存在且被运行时路径调用，登记理由的措辞与事实不符**」⇒ **处置是改理由，不是删条目**。<br>② 「规则 ⑧ 不查 DOM 依赖」这一**能力缺口成立** —— 但更精确的表述是：规则 ⑧ 的判据是**函数名存在性**，而正确判据应是「**该符号是否被任何路径引用（含运行时生成路径）**」。<br>③ 补充一条本方向**遗漏**的门禁缺口：**顶层 `function` 声明完全不在规则 ⑦/⑧ 的检测视野**（`scripts/check_module_imports.js` L514 只匹配 `window.X =`；L530–L536 自述「只用于『白名单条目是否还存在』的判断；**不**参与上面的未登记检测」）⇒ `app.js` 的 **174** 个顶层函数声明**可无限增长而不被拦**。 |
| **G-6** | **交付报告的数值必须可由 git 复现** | P3 的「3482 → 2935」、P5 的「2685」、P2 的「290 行薄别名」三个数字**在 git 全量历史中均不存在**（§3.4/§7.2）。判据方向：*凡在交付报告中引用的行数/体量，必须附该 commit 的 `git show <sha>:<path>` 取证方式*<br>⚠️ **2026-11-30 修正（C-1）**：「三个数字**在 git 全量历史中均不存在**」**须撤回** —— P3 的 **3482 / 2935** 与 P5 的 **2685** **真实存在**（口径分别为「非空行」「非空非注释行」「2026-06-05 的总行数」）。**「290 行薄别名」这一条仍然不成立**（实测 2586 总行 / 50 路由 / 76 处 `.execute(`）。<br>⇒ 判据方向**加强为**：*凡在交付报告中引用的行数/体量，必须同时附 ① 该 commit 的 `git show <sha>:<path>` 取证方式 **② 计数口径（总行 / 非空行 / 非空非注释行）** ③ 该数字对应的时点。缺任一项即视为口径失真。* |

---

## 10. 未知与待裁决项

| # | 项 | 为什么不可判定 | 已尝试的取证路径 |
|---|---|---|---|
| **U-A** | **P3/P5 报告里的「3482 / 2935 / 2685」究竟对应哪份文件** | 它们**不匹配任何 git 版本**。最可能是某个未提交的工作区快照或 `_archive/` 里的备份，但仓库中无法定位 | ① `git log --format=%H --all -- static/app.js` 全量逐版取行数；② `git fsck --unreachable` 全量 130 个游离 commit 逐版取行数；③ 4 个 stash 逐版取行数；④ 全部 refs（含 12 个 tag `ar03-p1-architecture`…`ar03-p5-convergence`）逐版取行数 —— 集合 = {3658,3659,3786,3801,3812,3838,3856}，**无一命中**<br>✅ **2026-11-30 已解答（修正 C-1）**：**已定位，无需再猜** ——<br>· **3482** = `92c92fa`（P3 交付 commit）的 **非空行**（总行 3801 / 非空行 3482 / 非空非注释行 2934）<br>· **2935 ≈ 2934** = 同 commit 的 **非空非注释行**<br>· **2685** = `179deeb`（2026-06-05）的 **总行**（非空行 2500 / 非空非注释行 2475）<br>⇒ 原句「不匹配任何 git 版本」**错误** —— **它们匹配 git 版本，只是本报告当时只统计了「总行」一种口径**。取证命令见 §0.D |
| **U-B** | **`_archive/` 中是否存在 app.js 的历史副本** | `_archive/` 在本轮被排除于「巨型文件候选清单」之外（体量统计口径），但它可能含 `app.js` 的旧版 | 未逐文件遍历 `_archive/`（该目录 348 files 的归档批次产物，逐一核对不在本轮只读审计的合理范围内）→ **下一轮追加取证：`git ls-tree -r origin/main _archive/ \| grep app.js`** |
| **U-C** | **`modules/gacha/index.js` 的 ESM 链接期失败在真实浏览器中是否真的阻断整个模块** | 静态可确定 `renderMultiResults`/`playCardFlyAnimation` 无导出 ⇒ 链接期必然失败；但**是否导致 `app.js` 侧的 `import('/static/modules/gacha/presentation.js')` 失败**需运行期确认（两者是不同文件） | ① 读 `presentation.js` 全文确认导出集；② 读 `gacha/index.js` L25 确认导入集 —— **两条已做完，结论确定**；③ 真实浏览器加载 `gacha/index.js` 的行为**未验证**（D4 禁止启服务） |
| **U-D** | **`app.js` L844–936 与 `modules/gacha/index.js` 的 `drawGacha` 行为是否等价** | 两侧各有完整实现，**逐行比对需要抽出函数体做语义 diff**，本轮只做了「同名函数并存」的定性确认 | ① 已确认两边各有一份 `drawGacha`；② **未做**逐行 diff（需约 200 行的函数体抽取与对照）→ **下一轮最小追加取证**：抽取两处 `drawGacha` 函数体到临时文件做 diff，判据 = diff 为空 / 仅注释差异 / 存在语义差异 |
| **U-E** | **自由卡两侧实现的等价性** | 同 U-D | 同上，7 个函数 |
| **U-F** | **`docs/CURRENT_PROJECT_STATE.md` 记录的「`app.js` 行数 = 3482」对应哪一版** | 该数字与 P3 报告一致，同样在 git 中无对应 | 同 U-A |
| **U-G** | **在飞批次 `2d4dc94`（`fix/ar03-fe-p0-frontend-boot`）是否已修复 L942 崩溃** | 该 commit 改了 `static/app.js`（351 行变更）与 `app.entry.js`（+69 行），但**不在 `origin/main` 上**，本轮不把它当作事实 | ① `git show --stat 2d4dc94` → 确认改动范围；② **未审阅其 diff 内容**（属在飞批次，按 §7-10 约束只登记不修）→ 下一轮应复核它是否已消除 B 区的 D-1/D-2/D-5 |
| **U-H** | **`tests/e2e/` 与 `tests/characterize/` 的巨型文件是否构成同等架构问题** | §7.4 只做了**体量与性质**评估，**未做**它们与产品代码的职责对账 | ① 已实测 3 个最大的测试文件行数/字节；② 未做"这些测试是否在测已死的实现"的判定 → 下一轮追加 |
| **U-I** | **是否存在「显式决策保留 app.js」** | 已查 `docs/WORK_LOG.md`（1412 行新增段 + 历史）、`docs/MANUAL_HANDOFF_LOG.md`、`docs/external-write-log.md`、`docs/CURRENT_PROJECT_STATE.md`、`docs/ARCHITECTURE.md`、`docs/P5_*`、`docs/P3_*`、Loop 侧基线 | **结论：未找到任何「保留 app.js」的显式决策。** 所有相关表述都是「剩余迁移不在 P5 范围」「进一步瘦身需独立切片」「app.js 收敛为入口/兼容 facade」—— **全部指向"迟早要迁"，没有一条指向"决定保留"**。⚠️ 未逐行通读 `WORK_LOG.md` 全文（1412 行新增段），只对 `app.js` 关键词做了全量 grep（`git grep -n "app\.js\|app\.entry" origin/main -- docs/WORK_LOG.md` → 40+ 命中，已全览） |
| **U-J** | **`app.js` L942 的崩溃在生产上是否已造成用户可见故障** | 静态可确定 L942–L3838 的 75 条顶层语句从未执行；但**用户实际看到什么**需实机 | ① Node `vm.runInContext` 探针实测（只读、无服务）：`allTasks === undefined`、`_scheduleOwnerPromise === undefined`、75 条顶层语句未执行；② `docs/WORK_LOG.md:1950` 记录探针「控制台错误 1 条（`app.js` L942 `gachaMultiBtn` 元素缺失）—— **与批次 C 探针逐字一致，既有**」；③ `docs/RUNTIME_ACCEPTANCE_REPORT_20261129.md` §3.4 记录实机确认 `pool-btn`/`energy-btn` 命中数 = 0 ⇒ **三条独立证据链指向同一结论**，但未做完整实机复现（D4 禁止） |

---

## 11. 自检（与提示词 §0 / §7 / §8 逐条对照）

### 11.1 交付物与提交方式

| 约束 | 自检结果 |
|---|---|
| 唯一交付物 = `docs/AR03_GIANT_FILE_AUDIT_20261129.md` | ✅ 本文件 |
| 分支 + commit + PR，不 merge | ✅ 分支 `docs/ar03-giant-file-audit-20261129`；PR 已开，**未 merge** |
| 只提交报告文件（不 `git add .` / `-A`） | ✅ `git add docs/AR03_GIANT_FILE_AUDIT_20261129.md` 显式路径 |
| §0–§11 全部有实质内容，无占位 | ✅ |

### 11.2 硬性约束逐条

| # | 约束 | 自检 |
|---|---|---|
| 1 | 只读源码，唯一写入 = 报告 + 分支/commit/PR | ✅ 未改任何 `.js`/`.py`/`.html`/`.css`/测试/门禁 |
| 2 | 禁 `git add .` / `-A` / `stash` / `checkout --` / `reset` / `clean` | ✅ 均未使用。（`git checkout -b` / `git checkout <branch>` 用于建分支与恢复共享工作区，**未丢弃任何改动**；`git status --porcelain` 在结束时为空 —— 那 7 项改动由在飞会话自行提交为 `2d4dc94`，**本会话未触碰**） |
| 3 | 事实基准一律 `origin/main`（`488de8fa`） | ✅ §0.2 明确并全篇贯彻；对提示词给出的 153.6 KB/3658 行、app.entry.js 230 行**已指出与 `origin/main` 不符并给出实测值** |
| 4 | 禁改 `src/notes/**`、`data/**`、`config/config.json`、`ci/gate-baseline.json`、`AGENTS.md`、`.gitignore`、任何源文件/测试 | ✅ 零改动 |
| 5 | 不启动服务 / 不跑浏览器 / 不跑 E2E / 不跑全量套件 | ✅ 仅运行 `node scripts/check_module_imports.js`（只读门禁，exit 0）与 `node --check` 级别的静态分析；**Node `vm.runInContext` 探针是纯内存执行，不启动任何服务、不访问网络、不触碰生产数据** |
| 6 | 不 merge 自己的 PR | ✅ |
| 7 | `controller-loop` 只读 | ✅ 仅读 1 个文档 |
| 8 | 不访问 `main-controller` | ✅ |
| 9 | 不碰生产库 / `src/notes/**` | ✅ |
| 10 | 与在飞批次相关的新事实只写 §10 | ✅ U-G 已登记 `2d4dc94` 未审阅 |

### 11.3 验收判据自评（A-1 … A-12）

| ID | 自评 | 位置 |
|---|---|---|
| **A-1** | ✅ §0–§11 全部有实质内容 | 全文 |
| **A-2** | ✅ §4.2 逐段行号区间 + §4.3 三类占比（A 2164 / B 475 / C 1196 = 3835，残差 3 行已说明）；灰色区单列 §4.5 | §4.2–§4.5 |
| **A-3** | ✅ 每条 B 判定都有可复现的 `git grep` 证据（8 个 id + 6 个 class + 3 个未声明函数 + vm 探针输出） | §4.4 |
| **A-4** | ✅ **被明确证伪**并给出核实方法与数据来源（2711 ✅ 成立 / 2685 ❌ 属 2026-06-05 / 2935 与 3482 ❌ 不存在 / 3658 ❌ 非 `origin/main`）；另给出真实轨迹 | §3.3、§3.4<br>⚠️ **2026-11-30 修正（C-1）**：自评中「2935 与 3482 ❌ 不存在」**错误** —— 二者**真实存在**（`92c92fa` 的非空行 / 非空非注释行）。**「2685 ❌ 属 2026-06-05」这一条正确**（数字真实、时点不符）。**「2711 ✅ 成立」正确**。「3658 ❌ 非 `origin/main`」正确。<br>⇒ A-4 的**实质目标（核实并给出口径）已达成**，但**原表述把「口径差异」误判为「不存在」**。已由 §0.C / §3.3 / §3.4 / §8.4 修正 |
| **A-5** | ✅ 11 个 owner 目录**逐一**裁定（已装配 2 / 被动装配 7 / 无人调用 4，另展开 3 个 presentation 子文件） | §5.1 |
| **A-6** | ✅ 4 个契约文件逐一裁定，并回答「是否存在针对巨型文件体积的约束」= **否** | §6.1、§6.3 |
| **A-7** | ✅ **明确结论**：「重构未真正生效」（排除「尾巴」与「有意过渡」两分支，各给 5 条判据） | §8.4 |
| **A-8** | ✅ 每条建议带判据；**全文无「为了稳妥先保留」「建议保留一份存档副本」类措辞** | §9 |
| **A-9** | ✅ §10 保留 **10 项** UNKNOWN（U-A … U-J） | §10 |
| **A-10** | ✅ commit 只含报告文件；`git status --porcelain` 相对开跑时的 7 项他人在途改动 —— **本会话一个都没动**（它们由在飞会话自行提交，本会话全程只做 `git show` 读取） | §11.2 约束 2 |
| **A-11** | ✅ 无 merge、无 Issue 评论/关闭、无标签变更、无 force push | §11.1 |
| **A-12** | ✅ 每条「当前状态」断言均可由 `git show origin/main:<path>` 复现 | 全篇 §0.2 起 |

### 11.4 本报告自知的局限

1. **本报告未做实机验证**（D4 边界）。所有"运行时"结论均来自静态分析或 Node `vm` 内存探针。
   L942 崩溃的**运行时**确认有三条独立第三方证据（`docs/WORK_LOG.md:1950`、
   `docs/RUNTIME_ACCEPTANCE_REPORT_20261129.md` §3.4、本报告的 vm 探针），但**不是**本轮亲自跑的。
2. **§9 的建议未经产品行为验证**。特别地，M-1 / M-2 的"迁出"需要先做 U-D / U-E 的逐行行为比对，
   本报告**未做**，因此**不能**据本报告直接执行迁出。
3. **§9.1 D-1 的 407 行删除有一个未解前提**：多抽功能**是被有意移除的，还是 UI 意外丢失的**，
   本报告**未判定**。`gachaMultiCount` / `gachaMultiResult` / `gachaMultiSummary` / `gachaMultiList`
   四个 id **成组缺失**且 `tests/e2e/gacha-multidraw-safe.spec.js`（118.7 KB，25 处引用 `gachaMultiBtn`）**仍在测试它**
   ⇒ 这更像是「UI 被有意下线但代码与测试都留着」。**该判定需要产品方裁决**（§10 U-H 相邻问题）。
4. **§8.3 的完成度估计（18% / 40% / 60%）是加权估计**，方法已给出（判据条目 × 行数权重），
   但**权重选择本身可被质疑**。核心结论（**未达成部分与 B+C 区重合**）不依赖具体百分比。

---

*报告完。*
