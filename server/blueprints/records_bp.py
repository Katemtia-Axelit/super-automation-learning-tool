"""server.blueprints.records_bp — M03 记录域与命名只读 HTTP 边界（真 Blueprint）。

只做协议转换（参数解析、状态码映射、JSON 响应），业务逻辑与事务边界全部在
``server.services.records``。
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Optional, Tuple

from flask import Blueprint, jsonify, request

from server.services import records as records_service

records_bp = Blueprint("records", __name__, url_prefix="/api")


def _json_body() -> Tuple[Optional[Dict[str, Any]], Optional[Tuple[Any, int]]]:
    raw = request.get_json(silent=True)
    if raw is None:
        return {}, None
    if not isinstance(raw, dict):
        return None, (jsonify({"error": "Invalid JSON object"}), 400)
    return raw, None


def _window_kwargs() -> Dict[str, Any]:
    return {
        "date_str": request.args.get("date"),
        "start_date": request.args.get("start_date"),
        "end_date": request.args.get("end_date"),
        "include_superseded": (
            request.args.get("include_superseded", "false").lower() == "true"
        ),
    }


def _named_read_response(fn: Callable[..., Tuple[Optional[Dict[str, Any]], Optional[str]]]):
    payload, error = fn(**_window_kwargs())
    if error is not None:
        return jsonify({"error": error}), 400
    return jsonify(payload)


@records_bp.route("/records", methods=["GET"])
def list_records():
    raw_limit = request.args.get("limit", "500")
    try:
        limit = int(raw_limit)
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid limit"}), 400
    payload, error = records_service.query_records_action(
        date_str=request.args.get("date"),
        start_date=request.args.get("start_date"),
        end_date=request.args.get("end_date"),
        record_type=request.args.get("record_type"),
        contribution_status=request.args.get("contribution_status"),
        subject_key=request.args.get("subject_key"),
        include_superseded=(
            request.args.get("include_superseded", "false").lower() == "true"
        ),
        limit=limit,
    )
    if error is not None:
        return jsonify({"error": error}), 400
    return jsonify(payload)


@records_bp.route("/records", methods=["POST"])
def append_record():
    data, bad = _json_body()
    if bad is not None:
        return bad
    assert data is not None
    payload, error, status = records_service.append_record_action(data)
    if error is not None:
        return jsonify({"error": error}), status
    return jsonify(payload), status


@records_bp.route("/records/<int:record_id>", methods=["GET"])
def get_record(record_id: int):
    record = records_service.get_record_action(record_id)
    if record is None:
        return jsonify({"error": "Record not found"}), 404
    return jsonify(record)


@records_bp.route("/records/<int:record_id>/chain", methods=["GET"])
def get_record_chain(record_id: int):
    chain = records_service.get_record_chain_action(record_id)
    if chain is None:
        return jsonify({"error": "Record not found"}), 404
    return jsonify(chain)


@records_bp.route("/records/<int:record_id>/correct", methods=["POST"])
def correct_record(record_id: int):
    data, bad = _json_body()
    if bad is not None:
        return bad
    assert data is not None
    payload, error, status = records_service.correct_record_action(record_id, data)
    if error is not None:
        return jsonify({"error": error}), status
    return jsonify(payload), status


@records_bp.route("/records/daily", methods=["GET"])
def get_daily_summary():
    include_superseded = (
        request.args.get("include_superseded", "false").lower() == "true"
    )
    payload, error = records_service.get_daily_summary_action(
        request.args.get("date"),
        include_superseded=include_superseded,
    )
    if error is not None:
        return jsonify({"error": error}), 400
    return jsonify(payload)


@records_bp.route("/records/range", methods=["GET"])
def get_range_summary():
    start_date = request.args.get("start_date")
    end_date = request.args.get("end_date")
    if not start_date or not end_date:
        return jsonify({"error": "Both start_date and end_date are required"}), 400
    include_superseded = (
        request.args.get("include_superseded", "false").lower() == "true"
    )
    payload, error = records_service.get_cross_day_summary_action(
        start_date,
        end_date,
        include_superseded=include_superseded,
    )
    if error is not None:
        return jsonify({"error": error}), 400
    return jsonify(payload)


@records_bp.route("/records/reads/schedule-course", methods=["GET"])
def read_schedule_course():
    return _named_read_response(records_service.read_schedule_course_action)


@records_bp.route("/records/reads/sleep", methods=["GET"])
def read_sleep():
    return _named_read_response(records_service.read_sleep_action)


@records_bp.route("/records/reads/water-activity", methods=["GET"])
def read_water_activity():
    return _named_read_response(records_service.read_water_activity_action)


@records_bp.route("/records/reads/behavior", methods=["GET"])
def read_behavior():
    return _named_read_response(records_service.read_behavior_action)


@records_bp.route("/records/reads/goal-contributions", methods=["GET"])
def read_goal_contributions():
    return _named_read_response(records_service.read_goal_contributions_action)


@records_bp.route("/records/litorbit/read", methods=["GET"])
def litorbit_read():
    payload, error, status = records_service.execute_litorbit_read_action(
        dict(request.args)
    )
    if error is not None:
        return jsonify({"error": error}), status
    return jsonify(payload), status


@records_bp.route("/records/litorbit/command", methods=["POST"])
def litorbit_command():
    data, bad = _json_body()
    if bad is not None:
        return bad
    assert data is not None
    payload, error, status = records_service.execute_litorbit_command_action(data)
    if error is not None:
        return jsonify({"error": error}), status
    return jsonify(payload), status


__all__ = ["records_bp"]
