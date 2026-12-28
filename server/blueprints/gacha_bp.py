"""server.blueprints.gacha_bp - 抽卡域 HTTP 边界（仅协议转换）.

范围：
- GET /api/gacha/pools
- GET /api/gacha/pools/detail
- POST /api/gacha/draw
- POST /api/gacha/care-draw
- GET /api/gacha/statistics
- POST /api/gacha/replace
- GET /api/gacha/free-card/suggestion

业务逻辑、权重算法与事务边界全部在 ``server.services.gacha``，
SQL 全部在 ``server.repositories.gacha_repo``。
"""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request

from server.services import gacha as gacha_service


gacha_bp = Blueprint("gacha", __name__, url_prefix="/api")

# 兼容别名：纯透传给服务层，不含任何 SQL / 连接逻辑。
_filter_pool = gacha_service.filter_pool


@gacha_bp.route("/gacha/pools", methods=["GET"])
def list_pools():
    return jsonify(gacha_service.list_pools())


@gacha_bp.route("/gacha/pools/detail", methods=["GET"])
def pools_detail():
    return jsonify(gacha_service.get_pools_detail_action())


@gacha_bp.route("/gacha/draw", methods=["POST"])
def draw():
    payload, error, status = gacha_service.draw_task_action(request.json or {})
    if error is not None:
        return jsonify({"error": error}), status
    return jsonify(payload)


@gacha_bp.route("/gacha/care-draw", methods=["POST"])
def care_draw():
    payload, error, status = gacha_service.care_draw_task_action(
        request.json or {}
    )
    if error is not None:
        return jsonify({"error": error}), status
    return jsonify(payload)


@gacha_bp.route("/gacha/statistics", methods=["GET"])
def gacha_statistics():
    return jsonify(gacha_service.get_statistics_action())


@gacha_bp.route("/gacha/replace", methods=["POST"])
def gacha_replace():
    payload, error, status = gacha_service.replace_task_action(
        request.json or {}
    )
    if error is not None:
        return jsonify({"error": error}), status
    return jsonify(payload)


@gacha_bp.route("/gacha/free-card/suggestion", methods=["GET"])
def free_card_suggestion():
    """自由卡「帮我选」——从 **已批准** 策略的候选池里取 **一条** 建议。"""
    from server.services import free_card_suggest

    policy_dir = free_card_suggest.resolve_policy_dir(
        project_root=current_app.config.get("_project_root"),
        override=current_app.config.get("_agent_policy_dir"),
    )
    payload, status = free_card_suggest.suggest_activity(policy_dir)
    return jsonify(payload), status


__all__ = ["gacha_bp"]
