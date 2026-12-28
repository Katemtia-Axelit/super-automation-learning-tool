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


def _enrich_free_card_payload(payload):
    """为自由卡响应注入来自已批准策略的 ``free_card_dispatchable`` 与 ``effective_minutes``。

    策略缺失、未批准或非法时一律 fail closed（``False`` / ``None``），绝不回落默认值。
    """
    if not isinstance(payload, dict):
        return payload
    task = payload.get("task")
    if not isinstance(task, dict) or task.get("task_type") != "free":
        return payload

    from server.services import free_card_policy, free_card_suggest

    dispatchable = False
    effective_minutes = None
    try:
        policy_dir = free_card_suggest.resolve_policy_dir(
            project_root=current_app.config.get("_project_root"),
            override=current_app.config.get("_agent_policy_dir"),
        )
        policy = free_card_policy.read_free_card_policy(policy_dir)
        if policy.get("ok"):
            selected_minutes = free_card_policy.select_free_card_minutes(policy)
            if (
                type(selected_minutes) is int
                and selected_minutes in free_card_policy.FREE_CARD_MINUTES_OPTIONS
            ):
                dispatchable = True
                effective_minutes = selected_minutes
    except Exception:
        dispatchable = False
        effective_minutes = None

    task["free_card_dispatchable"] = dispatchable
    task["effective_minutes"] = effective_minutes
    return payload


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
    return jsonify(_enrich_free_card_payload(payload))


@gacha_bp.route("/gacha/care-draw", methods=["POST"])
def care_draw():
    payload, error, status = gacha_service.care_draw_task_action(
        request.json or {}
    )
    if error is not None:
        return jsonify({"error": error}), status
    return jsonify(_enrich_free_card_payload(payload))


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
    return jsonify(_enrich_free_card_payload(payload))


@gacha_bp.route("/gacha/anomalies", methods=["GET"])
def gacha_anomalies():
    raw_days = request.args.get("days", "7")
    try:
        days = int(raw_days)
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid days"}), 400
    if days < 1 or days > 90:
        return jsonify({"error": "Invalid days"}), 400
    return jsonify(gacha_service.get_anomalies_action(days=days))


@gacha_bp.route("/gacha/m05-feedback", methods=["POST"])
def gacha_m05_feedback():
    data = request.get_json(silent=True)
    if data is None:
        data = {}
    if not isinstance(data, dict):
        return jsonify({"error": "Invalid JSON object"}), 400
    payload, error, status = gacha_service.record_m05_feedback_action(data)
    if error is not None:
        return jsonify({"error": error}), status
    return jsonify(payload), status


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
