"""server.blueprints.config_bp — 配置域的 HTTP 边界（**真 Blueprint**）。

AR03-ROUTE-G03 / Issue #59-b（批次 B-b-1）。

路由（3 条）：
  GET  /api/config
  POST /api/config/save
  GET  /api/export

设计
----
本文件只做 **协议转换**：解析请求 → 调 ``server.services`` → 组装响应。
业务规则（脱敏视图、字段合并、原子写入、导出表清单）全部在服务层，
SQL 在 repository 层。

安全边界
--------
* ``GET /api/config`` **只回布尔**（``has_openai_key`` / ``has_claude_key``），
  **绝不** 回显 key 本身；
* ``POST /api/config/save`` 只写 ``config/config.json``，
  **绝不** 触碰 ``data/task_publisher.db*`` 与知识库目录；
* 配置文件路径由调用方从 ``app.config["_config_path"]`` 解析 ⇒ 合成环境
  不会写到真实项目的配置文件。
"""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request

from server.services import config as config_service
from server.services import export as export_service

config_bp = Blueprint("config", __name__, url_prefix="/api")


def _app_config() -> dict:
    """本次请求生效的应用配置（由 ``app_factory`` 注入派生键）。"""
    return dict(current_app.config)


def _effective_config() -> dict:
    """构造 ``GET /api/config`` 用的配置视图。

    **优先** 使用 ``app.config`` 里已注入的 ``server`` / ``obsidian`` / ``api``
    子对象（Factory 装配时从同一份 ``load_config()`` 得到 ⇒ 与 legacy
    单体看到的配置 **一致**）；缺失时回落到 ``load_config()``。
    """
    cfg = dict(current_app.config)
    for key in ("server", "obsidian", "api"):
        if not isinstance(cfg.get(key), dict):
            try:
                from server.app.config import load_config

                loaded = load_config()
            except Exception:  # pragma: no cover - fail closed on any surprise
                loaded = {}
            cfg[key] = loaded.get(key, {}) or {}
    return cfg


# =============================================================================
# GET /api/config
# =============================================================================

@config_bp.route("/config", methods=["GET"])
def get_config():
    """返回 **脱敏** 后的配置视图。"""
    return jsonify(config_service.build_config_view(_effective_config()))


# =============================================================================
# POST /api/config/save
# =============================================================================

@config_bp.route("/config/save", methods=["POST"])
def save_config():
    """保存配置（原子写入）。

    失败时返回 ``200`` + ``{"success": False, "error": ...}`` ——
    与 legacy 的错误语义逐条一致（前端据此提示）。
    """
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"success": False, "error": "config/config.json: 请求体必须是 JSON 对象"})
    path = config_service.resolve_config_path(_app_config())
    try:
        payload = config_service.save_config(path, data)
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)})
    return jsonify(payload)


# =============================================================================
# GET /api/export
# =============================================================================

@config_bp.route("/export", methods=["GET"])
def export_system_state():
    """导出系统状态（**只读快照**）。"""
    return jsonify(export_service.build_export_action())


__all__ = ["config_bp"]
