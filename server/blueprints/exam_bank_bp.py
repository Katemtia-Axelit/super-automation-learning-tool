"""server.blueprints.exam_bank_bp — 授权本地题库 HTTP 边界（真 Blueprint）。

只做请求解析、状态码映射与 JSON 响应组装，业务逻辑与事务边界全部在
``server.services.exam_bank``。提交前不返回参考答案与解析；不采信客户端自报
``hint_state`` / ``independent``。
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from flask import Blueprint, jsonify, request

from server.services import exam_bank as exam_bank_service
from server.services.exam_bank import ExamBankError

exam_bank_bp = Blueprint("exam_bank", __name__, url_prefix="/api/exam-bank")


def _json_body() -> Tuple[Optional[Dict[str, Any]], Optional[Tuple[Any, int]]]:
    raw = request.get_json(silent=True)
    if raw is None:
        return {}, None
    if not isinstance(raw, dict):
        return None, (jsonify({"error": "Invalid JSON object"}), 400)
    return raw, None


def _error_response(exc: ExamBankError):
    return jsonify({"error": exc.message, "code": exc.code}), exc.status_code


@exam_bank_bp.route("/import", methods=["POST"])
def import_questions():
    data, bad = _json_body()
    if bad is not None:
        return bad
    assert data is not None
    try:
        res = exam_bank_service.import_questions_action(data)
    except ExamBankError as exc:
        return _error_response(exc)
    status = 201 if res.get("created_count", 0) > 0 else 200
    return jsonify(res), status


@exam_bank_bp.route("/questions", methods=["GET"])
def list_questions():
    all_versions = request.args.get("all_versions", "false").lower() == "true"
    try:
        res = exam_bank_service.list_questions_action(
            chapter=request.args.get("chapter"),
            tag=request.args.get("tag"),
            question_type=request.args.get("question_type"),
            namespace=request.args.get("namespace"),
            all_versions=all_versions,
        )
    except ExamBankError as exc:
        return _error_response(exc)
    return jsonify(res)


@exam_bank_bp.route("/sessions", methods=["POST"])
def create_session():
    data, bad = _json_body()
    if bad is not None:
        return bad
    assert data is not None
    try:
        res = exam_bank_service.create_session_action(data)
    except ExamBankError as exc:
        return _error_response(exc)
    return jsonify(res), 201


@exam_bank_bp.route("/sessions/<session_id>", methods=["GET"])
def get_session(session_id: str):
    try:
        res = exam_bank_service.get_session_action(session_id)
    except ExamBankError as exc:
        return _error_response(exc)
    return jsonify(res)


@exam_bank_bp.route("/sessions/<session_id>/hint", methods=["POST"])
def request_hint(session_id: str):
    data, bad = _json_body()
    if bad is not None:
        return bad
    assert data is not None
    try:
        res = exam_bank_service.request_hint_action(session_id, data)
    except ExamBankError as exc:
        return _error_response(exc)
    return jsonify(res), 200


@exam_bank_bp.route("/attempts", methods=["POST"])
def submit_attempt():
    data, bad = _json_body()
    if bad is not None:
        return bad
    assert data is not None
    try:
        res = exam_bank_service.submit_attempt_action(data)
    except ExamBankError as exc:
        return _error_response(exc)
    status = 200 if res.get("duplicate") else 201
    return jsonify(res), status


@exam_bank_bp.route("/attempts/<attempt_id>", methods=["GET"])
def get_attempt(attempt_id: str):
    try:
        res = exam_bank_service.get_attempt_action(attempt_id)
    except ExamBankError as exc:
        return _error_response(exc)
    return jsonify(res)


@exam_bank_bp.route("/events/correct", methods=["POST"])
def correct_event():
    data, bad = _json_body()
    if bad is not None:
        return bad
    assert data is not None
    try:
        res = exam_bank_service.correct_event_action(data)
    except ExamBankError as exc:
        return _error_response(exc)
    status = 200 if res.get("duplicate") else 201
    return jsonify(res), status


@exam_bank_bp.route("/mistakes", methods=["GET"])
def list_mistakes():
    try:
        res = exam_bank_service.list_mistakes_action()
    except ExamBankError as exc:
        return _error_response(exc)
    return jsonify(res)


__all__ = ["exam_bank_bp"]
