# 本地授权题库（Exam Bank）

## 1. 范围与定位

本地授权题库提供离线本地 JSON 题目导入、章节/随机/错题练习、受信任的服务端提示状态机、客观题确定性判分、主观/材料题待复核归档、不可变作答/更正链与 M03 `records` 同事务联写。

- **安全与隐私红线**：不提交任何真实题库、个人笔记（`src/notes/**`）、数据库（`data/**`）或配置（`config/config.json`）进 Git。`rights_status="unknown"` 强制 `visibility="private"`。
- **架构边界**：
  - Schema 唯一权威：[server/schema/exam_bank.py](../server/schema/exam_bank.py)，由 [server/schema/__init__.py](../server/schema/__init__.py) `ensure_all()` 统一编排，并受 [scripts/check_schema_consistency.py](../scripts/check_schema_consistency.py) 校验。
  - Factory 与 Legacy 双入口注册同一个 `exam_bank_bp` Blueprint（`server/app/app_factory.py` 与 `server/backend_api.py`），`legacy_compat.py` 保持退役墓碑不变，`bootstrap.py` 未改动。

## 2. Schema（5 张集中表）

| 表名 | 用途 | 关键约束 |
|---|---|---|
| `exam_questions` | 版本化题目、参考答案、解析、溯源与版权 | `UNIQUE(question_key, version)`；`rights_status='unknown'` 强制 `visibility='private'` |
| `exam_question_tags` | 多知识点标签 | `UNIQUE(question_id, tag)` + `ON DELETE CASCADE` |
| `exam_practice_sessions` | 练习会话与服务端 `hint_state` | `hint_state` 初值 `'independent'`，仅经服务端提示接口跃迁为 `'hinted'` |
| `exam_attempts` | 不可变作答记录 | `UNIQUE(idempotency_key)` + `BEFORE UPDATE`/`DELETE` 触发器禁止篡改 |
| `exam_bank_events` | 追加式事件账本与唯一更正链 | `UNIQUE(event_id)` + `UNIQUE(correction_of_event_id) WHERE NOT NULL` + 触发器 |

## 3. 事务所有权与核心不变量

1. **事务所有权**：`server/services/exam_bank.py` 通过 `service_transaction()` + `BEGIN IMMEDIATE` 在单一连接上原子执行所有多表写操作；`exam_bank_repo.py` 只接收显式 `conn`，不自行建连或提交。
2. **M03 同事务联写**：`submit_attempt` 先调用 `records.append_record(conn, ...)`（`record_type="task_behavior"`、`contribution_status="self_reported"`、`provenance_source="exam_bank"`、`provenance_ref="exam_attempt:<attempt_id>"`），再写 `exam_attempts` 与 `exam_bank_events`；`correct_event` 同步调用 `records.correct_record(conn, ...)`。任一步报错均整笔回滚，绝不伪造 `confirmed` 目标贡献。
3. **受信任提示状态与防伪造**：拒绝客户端传入 `hint_state` / `independent` / `is_independent` / `session_trust` 以及 `score` / `is_correct` / `grading_status` / `contribution_status` / `confirmed` / `m03_record_id`（HTTP 400）；会话缺失或未知时快照恒为 `hint_state_snapshot="unknown"`、`session_trust_snapshot="missing"`，绝不标为 `independent`。
4. **判分与防泄题**：仅 `single` / `multiple` / `boolean` 且有可信参考答案时自动判分；`short_answer` / `essay` / `material` 及缺参考答案题目保持 `pending_review`（`is_correct=None`），绝不采信模型判断作为真值。`GET /questions`、`POST /sessions`、`POST /sessions/<id>/hint` 与未作答的 `GET /sessions/<id>` 严格剥离 `reference_answer` 与 `explanation`。
5. **可选作答自报元数据**：`exam_attempts` 幂等新增可空列 `confidence REAL`（`0`–`1` 有限数值，拒绝 bool）、`self_evaluation INTEGER`（严格 boolean `true`/`false` 映射为 `1`/`0`，`NULL` 表示未填写）、`error_reason TEXT`（去首尾空白、禁止控制字符、最长 500 字，空白归一化为 `NULL`）。全程区分 `NULL`/未填写与 `0`/`false`，绝不改变确定性判分、`is_correct`、`score` 或 M03 `self_reported` 状态；幂等哈希纳入归一化元数据，仅当已存与请求元数据**全部缺失**时才兼容旧哈希回放；更正事件与 M03 更正记录附加 `original_attempt_metadata` 溯源且不修改不可变原记录。UI 全部字段转义渲染并沿用既有 CSS。

## 4. HTTP 接口

- `POST /api/exam-bank/import` — 本地批量导入（幂等 `200` / 新建 `201` / 版本内容冲突 `409` 整批回滚）
- `GET /api/exam-bank/questions` — 按 `chapter` / `tag` / `question_type` / `namespace` 查询脱敏题目
- `POST /api/exam-bank/sessions` — 创建 `chapter` / `random` / `mistake` 练习会话（脱敏返回）
- `GET /api/exam-bank/sessions/<session_id>` — 查询会话（仅已作答题目揭示答案）
- `POST /api/exam-bank/sessions/<session_id>/hint` — 显式请求提示（服务端将 `hint_state` 置为 `hinted`，不泄题）
- `POST /api/exam-bank/attempts` — 提交作答（幂等 `idempotency_key`，同事务写 M03 记录并提交后揭晓答案）
- `GET /api/exam-bank/attempts/<attempt_id>` — 查询作答与更正链有效状态
- `POST /api/exam-bank/events/correct` — 追加唯一更正事件并联动 M03 更正链（重复更正同一目标事件返回 `409`）
- `GET /api/exam-bank/mistakes` — 查询当前有效错题列表

## 5. 验证命令（供 Controller 执行）

```bash
python scripts/check_schema_consistency.py
node scripts/check_module_imports.js
node scripts/check_css_architecture.js
node scripts/check_layout_utility_conflicts.js
python -m pytest tests/characterize/test_exam_bank.py tests/characterize/test_factory_bootstrap.py tests/characterize/test_legacy_route_full_parity.py tests/characterize/test_module_boundary_contract.py -q
npx playwright test tests/e2e/exam-bank.spec.js --config tests/e2e/playwright.config.js
```
