"""server.blueprints.prompts_bp — 提示词编辑器的 HTTP 边界（**真 Blueprint**）。

AR03-ROUTE-G03 / Issue #59-b（批次 B-b-1）。

路由（5 条）：
  GET  /api/prompts
  GET  /api/prompts/<path:name>
  PUT  /api/prompts/<path:name>
  GET  /api/prompts/<path:name>/backup/latest
  POST /api/prompts/<path:name>/restore-latest

设计
----
本文件只做 **协议转换**：解析请求 → 调 ``server.services.prompts`` →
组装响应。文件名合法性判定、备份决策、文件 IO 全部在服务层 / repository 层。

安全边界
--------
* 文件名 **必须** 是提示词根目录下的纯 ``.md`` 文件名
  （拒绝 ``..``、绝对路径、含 ``:`` 的路径、隐藏文件）⇒ 防路径穿越；
* 备份目录固定 ``<prompts>/.backups``，**不** 允许直接编辑备份；
* 写入采用 **原子替换**（先写临时文件再 ``os.replace``）；
* 提示词根目录由调用方从 ``app.config["_prompts_dir"]`` 解析 ⇒ 合成环境
  **绝不** 写到真实项目的提示词目录。
"""

from __future__ import annotations

import os

from flask import Blueprint, current_app, jsonify, request

from server.services import prompts as prompts_service

prompts_bp = Blueprint("prompts", __name__, url_prefix="/api")


def _prompts_dir() -> str:
    """解析提示词根目录。

    优先 ``app.config["_prompts_dir"]``（合成环境注入）；
    否则回落到 ``<project_root>/src/notes/prompts``（真实布局）。
    """
    override = current_app.config.get("_prompts_dir")
    if override:
        return str(override)
    project_root = (
        current_app.config.get("_project_root")
        or os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
    )
    return os.path.join(str(project_root), "src", "notes", "prompts")


def _error_response(error: str):
    """把服务层的错误码映射成 HTTP 响应。

    与 legacy 逐条一致：

    * ``非法文件名`` → 400；
    * ``文件不存在`` / ``无可用备份`` → 404；
    * 其它 → 500。
    """
    if error == "非法文件名":
        return jsonify({"error": error}), 400
    if error in ("文件不存在", "无可用备份"):
        return jsonify({"error": error}), 404
    return jsonify({"error": error}), 500


# =============================================================================
# GET /api/prompts
# =============================================================================

@prompts_bp.route("/prompts", methods=["GET"])
def list_prompts():
    """列出可编辑的提示词文件。"""
    return jsonify(prompts_service.list_prompts(_prompts_dir()))


# =============================================================================
# GET /api/prompts/<path:name>
# =============================================================================

@prompts_bp.route("/prompts/<path:name>", methods=["GET"])
def get_prompt(name):
    """读取一个提示词。"""
    payload, error = prompts_service.read_prompt(_prompts_dir(), name)
    if error:
        return _error_response(error)
    return jsonify(payload)


# =============================================================================
# PUT /api/prompts/<path:name>
# =============================================================================

@prompts_bp.route("/prompts/<path:name>", methods=["PUT"])
def save_prompt(name):
    """保存一个提示词（先备份，再原子写）。"""
    data = request.json or {}
    content = data.get("content", "")
    payload, error = prompts_service.save_prompt(_prompts_dir(), name, content)
    if error:
        return _error_response(error)
    return jsonify(payload)


# =============================================================================
# GET /api/prompts/<path:name>/backup/latest
# =============================================================================

@prompts_bp.route("/prompts/<path:name>/backup/latest", methods=["GET"])
def prompt_backup_latest(name):
    """查询最新备份信息。"""
    payload, error = prompts_service.latest_backup(_prompts_dir(), name)
    if error:
        return _error_response(error)
    return jsonify(payload)


# =============================================================================
# POST /api/prompts/<path:name>/restore-latest
# =============================================================================

@prompts_bp.route("/prompts/<path:name>/restore-latest", methods=["POST"])
def prompt_restore_latest(name):
    """用最新备份恢复提示词（恢复前再备份一次）。"""
    payload, error = prompts_service.restore_latest(_prompts_dir(), name)
    if error:
        return _error_response(error)
    return jsonify(payload)


__all__ = ["prompts_bp"]
