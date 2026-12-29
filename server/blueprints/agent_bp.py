"""server.blueprints.agent_bp — Agent 域的 HTTP 边界（**真 Blueprint**）。

AR03-ROUTE-G03 / Issue #59-b（批次 B-b-3）。

路由（9 条）：
  GET  /api/agent/agents
  GET  /api/agent/agents/<agent_id>/prompt
  GET  /api/agent/files/raw
  GET  /api/agent/files/raw/content
  GET  /api/agent/files/vault
  GET  /api/agent/files/vault/content
  POST /api/agent/process
  POST /api/agent/save-note
  POST /api/agent/import-tasks

设计
----
本文件只做 **协议转换**：解析请求 → 调 ``server.services.agent`` →
组装响应。词表、路径安全判定、产出解析、任务导入全部在服务层，
文件 IO 在 repository 层（``server/repositories/vault_repo`` /
``server/repositories/prompt_repo``），LLM 调用在
``server/ai/llm_client.py``。

🔒 **save-note 禁令（内建）**
--------------------------------
``POST /api/agent/save-note`` **恒返回 403** 且 **零文件写入**。

此前该禁令由兼容桥（``legacy_compat.py``）注入视图函数实现 ——
那种「打补丁式」护栏在桥被删除时就会失效。本 Blueprint 把禁令
**内建**在路由实现里（``agent_service.save_note_blocked()``），
⇒ 桥退役后禁令依然成立。

安全边界
--------
* 文件路径必须先过 :func:`server.services.agent.safe_raw_path` /
  :func:`server.services.agent.safe_vault_path`（拒绝 ``..``、绝对路径、
  越界路径、越界扩展名）；
* raw 域只读 ``.txt``，vault 域只读 ``.md``；
* 本 Blueprint **绝不** 写 vault —— ``save-note`` 是 403 空操作。

产品边界
--------
按 ``NO_API_AGENT_INTERACTION_PRODUCT_DIRECTION_20261023``：
Agent 交互的 **主路径** 是「复制提示词 → 外部聊天 → 手动粘贴产出回来」
（``/api/agent/import-tasks``）。``/api/agent/process``（服务端直调 LLM）
保留为 **可选** 能力，**不** 是默认路径。
"""

from __future__ import annotations

import os

from flask import Blueprint, current_app, jsonify, request

from server.services import agent as agent_service

agent_bp = Blueprint("agent", __name__, url_prefix="/api")


def _notes_dir() -> str:
    """解析 vault（笔记库）根目录。

    优先 ``app.config["_notes_dir"]``（合成环境注入）；
    否则回落到 ``<project_root>/src/notes/vault``（真实布局）。
    """
    override = current_app.config.get("_notes_dir")
    if override:
        return str(override)
    from server.app.config import resolve_knowledge_root

    return str(resolve_knowledge_root(dict(current_app.config)).get(
        "_notes_dir", ""
    ))


def _prompts_dir() -> str:
    """解析提示词根目录（与 ``prompts_bp`` 同款解析）。"""
    override = current_app.config.get("_prompts_dir")
    if override:
        return str(override)
    from server.app.config import resolve_knowledge_root

    return str(resolve_knowledge_root(dict(current_app.config)).get(
        "_prompts_dir", ""
    ))


def _raw_dir() -> str:
    """解析 raw 域根目录（``未分类/``）。

    #142：由 ``server.app.config`` 解析出的知识根派生；
    ``_root_dir()`` 给出知识根本身（旧布局为 ``<project_root>/src/notes``），
    ``未分类/`` 与 ``已分类/`` 是其平行子目录 —— **不**在 vault 目录之下。
    """
    override = current_app.config.get("_raw_dir")
    if override:
        return str(override)
    return os.path.join(_root_dir(), "未分类")


def _classified_dir() -> str:
    """解析 raw 域的 ``已分类/`` 目录（与 :func:`_raw_dir` 平行）。"""
    override = current_app.config.get("_classified_dir")
    if override:
        return str(override)
    return os.path.join(_root_dir(), "已分类")


def _root_dir() -> str:
    """解析知识根本身（``_knowledge_root`` 由唯一 owner 派生）。"""
    override = current_app.config.get("_knowledge_root")
    if override:
        return str(override)
    from server.app.config import resolve_knowledge_root

    return str(resolve_knowledge_root(dict(current_app.config)).get(
        "_knowledge_root", ""
    ))


def _api_config() -> dict:
    """解析 LLM 凭据配置子对象（合成环境下为空 key ⇒ 调用时 fail-closed）。"""
    section = current_app.config.get("api")
    return dict(section) if isinstance(section, dict) else {}


# =============================================================================
# GET /api/agent/agents
# =============================================================================

@agent_bp.route("/agent/agents", methods=["GET"])
def list_agents():
    """列出可用 Agent（前端下拉框）。"""
    return jsonify(agent_service.list_agents())


# =============================================================================
# GET /api/agent/agents/<agent_id>/prompt
# =============================================================================

@agent_bp.route("/agent/agents/<agent_id>/prompt", methods=["GET"])
def get_agent_prompt(agent_id):
    """读取某个 Agent 的提示词。

    * 无效 Agent → 404；
    * 提示词文件不存在 → 200 + ``{"exists": False}``（**不是** 错误）。
    """
    payload, error = agent_service.read_agent_prompt(agent_id, _prompts_dir())
    if error:
        return jsonify({"error": error}), 404
    return jsonify(payload)


# =============================================================================
# GET /api/agent/files/raw
# =============================================================================

@agent_bp.route("/agent/files/raw", methods=["GET"])
def list_raw_files():
    """列出 ``未分类/`` 与 ``已分类/`` 下的 ``.txt`` 文件。"""
    subdir = request.args.get("subdir", "")
    return jsonify(
        agent_service.list_raw_files(
            _notes_dir(),
            raw_dir=_raw_dir(),
            classified_dir=_classified_dir(),
            subdir=subdir,
        )
    )


# =============================================================================
# GET /api/agent/files/raw/content
# =============================================================================

@agent_bp.route("/agent/files/raw/content", methods=["GET"])
def get_raw_file_content():
    """读取 raw 域 ``.txt`` 内容；路径非法 → 400。"""
    rel = request.args.get("path", "")
    payload = agent_service.read_raw_file(
        rel, _notes_dir(), raw_dir=_raw_dir(), classified_dir=_classified_dir()
    )
    if not payload:
        return jsonify({"error": "非法路径或文件不存在"}), 400
    return jsonify(payload)


# =============================================================================
# GET /api/agent/files/vault
# =============================================================================

@agent_bp.route("/agent/files/vault", methods=["GET"])
def list_vault_files():
    """列出 vault 中可供审查 / 处理的笔记文件。"""
    subject = request.args.get("subject", "")
    return jsonify(agent_service.list_vault_files(_notes_dir(), subject))


# =============================================================================
# GET /api/agent/files/vault/content
# =============================================================================

@agent_bp.route("/agent/files/vault/content", methods=["GET"])
def get_vault_file_content():
    """读取 vault 域 ``.md`` 内容；路径非法 → 400。"""
    rel = request.args.get("path", "")
    payload = agent_service.read_vault_file(rel, _notes_dir())
    if not payload:
        return jsonify({"error": "非法路径或文件不存在"}), 400
    return jsonify(payload)


# =============================================================================
# POST /api/agent/process
# =============================================================================

@agent_bp.route("/agent/process", methods=["POST"])
def agent_process():
    """服务端直调 LLM 执行 Agent（**可选** 能力，非默认产品路径）。"""
    data = request.json or {}
    payload, error, status = agent_service.process_agent_action(
        data.get("agent"),
        data.get("file_paths"),
        data.get("text", ""),
        _notes_dir(),
        _prompts_dir(),
        _api_config(),
        raw_dir=_raw_dir(),
        classified_dir=_classified_dir(),
    )
    if error is not None:
        return jsonify({"error": error}), (status or 500)
    return jsonify(payload)


# =============================================================================
# POST /api/agent/save-note  —— 🔒 恒 403，零文件写入
# =============================================================================

@agent_bp.route("/agent/save-note", methods=["POST"])
def agent_save_note():
    """**禁止** AI 写入 Obsidian 笔记 ⇒ 恒 403。

    用户策略：AI 可以改动普通任务，但 **不得** 写入 Obsidian 知识库。

    禁令 **内建** 在本 Blueprint 里（不再依赖兼容桥注入的视图函数）
    ⇒ 兼容桥退役后，本禁令依然成立。
    """
    return jsonify(agent_service.save_note_blocked()), 403


# =============================================================================
# POST /api/agent/import-tasks
# =============================================================================

@agent_bp.route("/agent/import-tasks", methods=["POST"])
def agent_import_tasks():
    """从 Agent 产出解析任务 JSON 并导入（主路径）。"""
    data = request.json or {}
    payload = agent_service.import_tasks_action(data.get("output", ""))
    if "error" in payload:
        return jsonify(payload), 400
    return jsonify(payload)


# =============================================================================
# GET /api/agent/context —— M03 只读上下文（含活跃任务与 M03 摘要）
# =============================================================================

@agent_bp.route("/agent/context", methods=["GET"])
def agent_context():
    """只读返回既有 Agent 任务上下文 + M03 按日/跨日摘要。"""
    payload, error = agent_service.build_m03_agent_context_action(
        date_str=request.args.get("date"),
        start_date=request.args.get("start_date"),
        end_date=request.args.get("end_date"),
    )
    if error is not None:
        return jsonify({"error": error}), 400
    return jsonify(payload)


# =============================================================================
# GET /api/agent/litorbit/read & POST /api/agent/litorbit/command
# =============================================================================

@agent_bp.route("/agent/litorbit/read", methods=["GET"])
def agent_litorbit_read():
    """Litorbit 薄只读入口。"""
    payload, error, status = agent_service.litorbit_read_action(
        dict(request.args)
    )
    if error is not None:
        return jsonify({"error": error}), status
    return jsonify(payload), status


@agent_bp.route("/agent/litorbit/command", methods=["POST"])
def agent_litorbit_command():
    """Litorbit 薄命令入口（拒绝 Vault 写入）。"""
    raw = request.get_json(silent=True)
    if raw is None:
        data = {}
    elif not isinstance(raw, dict):
        return jsonify({"error": "Invalid JSON object"}), 400
    else:
        data = raw
    payload, error, status = agent_service.litorbit_command_action(data)
    if error is not None:
        return jsonify({"error": error}), status
    return jsonify(payload), status


__all__ = ["agent_bp"]
