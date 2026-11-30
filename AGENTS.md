# AGENTS.md - 超级自动化学习工具（项目指南）

> 2026-08-05 重写。本文件是 Cursor/任何 AI 助手在本项目工作时的**唯一权威指南**。
> 旧文档（docs/README.md、使用说明.txt）已删除，结构以本文件 + 真实代码为准。

## 项目定位

AI 笔记 + 任务抽卡学习系统：抽卡抽取学习任务、计时器、日程/睡眠追踪、知识库浏览、状态评估。

## 真实目录结构（2026-08-05 核对）

```
超级自动化学习工具/
├── server/
│   ├── backend_api.py      # Flask 后端 API（全部路由 + SQLite）
│   └── serve_static.py     # 静态文件服务入口
├── static/
│   ├── app.js              # 前端主逻辑（~2700 行，唯一前端逻辑文件）
│   └── test.js             # 历史探测脚本（失效，可清理）
├── src/
│   └── notes/              # 知识库（Obsidian vault）——【红线：绝不提交 git】
├── tests/
│   ├── e2e-manual.js       # E2E 测试（playwright-core，26 用例）
│   └── e2e.spec.js
├── scripts/                # 启停/备份/验收/资料处理脚本
├── config/
│   └── config.json         # 配置（端口/API Key/路径）
├── data/
│   └── task_publisher.db   # SQLite 数据库
├── docs/                   # 权威文档（README 在根目录，docs 只放参考）
└── _archive/               # 归档区（分类存放过期/一次性文件）
```

## 启动/停止/备份（用 scripts/ 实际脚本）

- 启动：`scripts/启动学习工具.bat`（或 `start_web_safe.bat`，自动建 venv + 装依赖 + 健康检查）
- 停止：`scripts/stop_web_safe.bat` / `stop_server.py`
- 备份：`scripts/backup_user_data.bat`
- 开发直启：`python server/backend_api.py`（注意本机 python 是 stub，用完整路径）

## 测试

- E2E：`node tests/e2e-manual.js`（需先启动服务，playwright-core 用固定 chromium 路径）
- 当前基线：26/26 全绿（2026-08-05 R3 收尾）
- ⚠️ E2E 盲区：单浏览器测不出 SQLite 并发、大数据量、跨浏览器

## 红线（2026-11-28 从「一条路径」扩展为「内容类别」）

> **红线是内容的类别，不是具体的文件名。** 2026-11-27 的审计证明：
> 真实泄露会以「同一类内容的不同落点」出现 —— 改名、换目录、打包成 zip，
> 就能绕过所有按名字写的规则。

**绝不提交 git**：

- `src/notes/**`（Obsidian vault）
- 整个 `data/` 树（生产库、备份、导入、课程题库）
- 任意 `*.db` / `*.db-wal` / `*.db-shm`
- 任意 `*.zip`
- vault 关键字目录（任意层级）：`备份/`、`vault/`、`notes_backup/`、
  `笔记备份/`、`笔记_backup/`、`笔记处理系统/{笔记,归档,已分类}/`
- `config/config.json`

**三层防线**（口径必须一致，由一致性探针强制）：

| 层 | 位置 | 时机 |
|---|---|---|
| 本地 hook | `.cursor/hooks/redline-guard.js` | 写入**前** |
| CI 扫描 | `.github/workflows/ci.yml` 的 `redline-scan` | 推送**后** |
| 默认排除 | `.gitignore` | 兜底（非门禁） |

> ⚠️ **`.gitignore` 不是红线**。它对已跟踪文件无效，也不是策略门禁。
> 真正的门禁是 hook 与 CI 扫描。两者由
> `.cursor/infra-tests/redline-guard/consistency_probe.js` 强制保持一致
> （每次 push 都跑）。

## 文档导航

- 根目录 README.md = 项目入口
- docs/STRUCTURE_MAP_2026-08-04_auto.md = 结构参考
- docs/FRONTEND_BUG_LIST_2026-08-04.md = P3 待办清单
- 执行中踩坑 → 记录到 docs/WORK_LOG.md（用户级规则强制）

## 工作纪律（继承用户级规则）

- 证据纪律：结论必须附证据，禁止"修好了"式自报
- 已知坑检查：编码/路径/Python stub 先查规则再动手
- 过程记录：错误必须写 WORK_LOG.md
- 不确定 → 标注"需验证"或询问，不编造

---

## 协作防坑指令（2026-08-09 增强，与用户级 prompt-template v2 一致）

> 目的：让 Cursor 在本项目工作时尽量不踩已知的坑。违反以下任一条 = 返工风险。

### 1. 先理解，后动手（最高优先级）
- 收到任务后**先不要改代码**。先读相关代码、测试、配置、依赖和相邻功能的实现，弄清楚技术栈、代码约定和可复用逻辑。
- **用自己的话复述需求**，列出关键假设和最小改动方案；只有代码库找不到答案且影响方案时才问用户。
- 用户确认后再动手。

### 2. 最小改动，禁止过度工程
- 用最小改动实现；不为未来需求加抽象，不处理实际不会发生的错误。
- 先读相邻文件匹配现有风格；不要引入新依赖/新目录/重构，除非先说明理由并经确认。

### 3. 三连败即停（防无限试错）
- 同一操作连续失败 3 次 → **立即停下来**，分析根因，报告给用户，禁止继续盲目重试。
- 典型场景：命令反复报错（如 python stub、权限拒绝）、环境探测循环、依赖安装失败。

### 4. 长任务维护 TODO 清单
- 任务步骤较多时，在回复中维护一个执行清单（未完成/进行中/已完成），每完成一步勾选，防止丢失主线。

### 5. Bug 修复：先写复现测试（RED），再修
- 先写能稳定复现 bug 的最小测试并确认它失败（RED）；再修代码到测试通过（GREEN）；测试永久保留。

### 6. 重构：先固定行为，再重构
- 重构前先补一组测试固定当前所有行为（含奇怪边界），测试必须在原代码上全部通过，再开始重构。

### 7. 生成/验证分离（本项目铁律）
- 修复/开发 Agent 只交付：代码修改 + 修复说明（改动点/行号/逻辑/针对性自测证据）。
- **禁止**自己重跑全量 E2E 并自报"全绿"作为通过证据（那是验证 Agent 的职责）。
- 全量回归由独立验证 Agent（新会话）执行。

### 8. 对抗性自测（交付前）
- 功能完成后自测攻击：异常输入、边界值、并发、网络失败、错误假设；发现问题修复并补永久回归测试。

### 9. 已知坑速查（本机）
- `python`/`python3` 是 WindowsApps stub（exit 9009）→ 用完整路径 `C:\Users\wn\AppData\Local\Programs\Python\Python312\python.exe`
- PS 5.1 中文模式串静默失配；.ps1 脚本含中文要 UTF-8 BOM 或全 ASCII
- 服务启动用 `scripts/启动学习工具.bat`（自动建 venv + 装依赖）
- playwright-core 用固定 chromium 路径；找不到浏览器时查 KB §8

### 10. 重构批次的执行纪律（2026-11-30 新增，不修改既有条款）

> 依据：`docs/AR03_DEEP_REFACTOR_STRATEGY_20261129.md`（方向文档）与 GitHub Milestone #5
> 「AR03 前端+后端彻底重构（高内聚低耦合）」。以下规则**只约束后续重构批次**，不影响既有工作方式。

- **每会话 / 每批次强制独立 git worktree**。路径必须在 `D:\tmp\` 或仓库同级，
  **禁止**嵌套在仓库内；主工作区分支**永不切换**。
  ⇒ 并行会话共用同一工作区会互相污染（2026-11-29 已发生：审计会话的 `git checkout`
  与另一会话的 `git add -A` 互相污染，产物误入已推送的 commit `8376090`）。
- **禁止** `git reset --hard` / `git clean` / `git checkout --` / `git stash` / `git restore`。
- **Milestone #5 的登记 ≠ 授权开工**。每个批次开工前需单独授权；
  一批 = 一分支 = 一 PR，PR 描述须写明 base sha。
- **行数证据必须标注口径**：总行 / 非空行 / 非空非注释行。
  **禁止**用 PowerShell 的 `(Get-Content | Measure-Object -Line).Count` 计数（**会丢空行**）。
- **死代码判定不得**用「DOM id 是否在 `index.html` 命中」作唯一判据。
  该判据已被实证导致两次误判（抽卡主流程 `renderDrawnCard` / `playCardFlyAnimation`，
  换卡链 `replaceReasonBar` / `rr_allow_repeat` / `rr_hide_today`）。
  ⇒ 用方向文档 §3.2 的 **S1–S6 六步判据**。
- **删代码前先有保护网**：首屏冒烟 + 关键域行为特征测试必须先就位（方向文档 §5.2）。
