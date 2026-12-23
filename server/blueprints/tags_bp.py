"""server.blueprints.tags_bp - 标签 CRUD（HTTP 边界）.

范围：
- GET    /api/tags
- POST   /api/tags
- DELETE /api/tags/<id>
- POST   /api/tags/batch

AR03-P2 / Stage 2 之后业务规则全部在 :mod:`server.services.tags`
（数据访问在 :mod:`server.repositories.tags_repo`）；本模块只做
「解析请求 → 调 Service → 组装响应」。
"""

from flask import Blueprint, jsonify, request

from server.services import tags as tags_service


tags_bp = Blueprint("tags", __name__, url_prefix="/api")


@tags_bp.route("/tags", methods=["GET"])
def list_tags():
    return jsonify(tags_service.list_tags_action())


@tags_bp.route("/tags", methods=["POST"])
def create_tag():
    data = request.json or {}
    payload, error = tags_service.create_tag_action(data.get("name") or "")
    if error:
        return jsonify({"error": error}), 400
    status = 200 if payload.get("duplicate") else 201
    return jsonify({"id": payload["id"], "name": payload["name"]}), status


@tags_bp.route("/tags/<int:tag_id>", methods=["DELETE"])
def delete_tag(tag_id):
    return jsonify(tags_service.delete_tag_action(tag_id))


@tags_bp.route("/tags/batch", methods=["POST"])
def batch_assign_tags():
    data = request.json or {}
    payload, error = tags_service.assign_tags_action(
        data.get("task_ids") or [], data.get("tags") or []
    )
    if error:
        return jsonify({"error": error}), 400
    return jsonify(payload)


__all__ = ["tags_bp"]
