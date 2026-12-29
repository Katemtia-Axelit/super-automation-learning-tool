"""server.blueprints.tasks_bp - 任务域的 HTTP 边界（仅协议转换）.

迁移自 backend_api.py L1292-1470 段。范围：
- GET /api/tasks
- GET /api/tasks/<id>
- POST /api/tasks
- PUT /api/tasks/<id>
- DELETE /api/tasks/<id>
- GET /api/tasks/<id>/dependents
- POST /api/tasks/<id>/complete
- POST /api/tasks/<id>/skip
- POST /api/tasks/<id>/refuse
- GET /api/dependencies

本文件只做 HTTP 参数解析、状态码映射与响应组装；业务逻辑与事务边界在
``server.services.tasks``，SQL 在 ``server.repositories.task_repo``。
"""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from server.services import tasks as tasks_service


tasks_bp = Blueprint("tasks", __name__, url_prefix="/api")


@tasks_bp.route("/tasks", methods=["GET"])
def list_tasks():
    include_completed = (
        request.args.get("include_completed", "false").lower() == "true"
    )
    unlocked_only = (
        request.args.get("unlocked_only", "true").lower() == "true"
    )
    include_archived = (
        request.args.get("include_archived", "false").lower() == "true"
    )
    archived_only = (
        request.args.get("archived_only", "false").lower() == "true"
    )
    return jsonify(
        tasks_service.list_tasks_action(
            include_completed=include_completed,
            unlocked_only=unlocked_only,
            include_archived=include_archived,
            archived_only=archived_only,
        )
    )


@tasks_bp.route("/tasks/archived", methods=["GET"])
def list_archived_tasks():
    return jsonify(tasks_service.list_archived_tasks_action())


@tasks_bp.route("/tasks/<int:task_id>", methods=["GET"])
def get_task(task_id):
    task = tasks_service.get_task_action(task_id)
    if task is None:
        return jsonify({"error": "Task not found"}), 404
    return jsonify(task)


@tasks_bp.route("/tasks", methods=["POST"])
def create_task():
    data = request.json or {}
    task_id, error = tasks_service.create_task_action(data)
    if error is not None:
        return jsonify({"error": error}), 400
    return jsonify({"id": task_id, "message": "Task created successfully"}), 201


@tasks_bp.route("/tasks/<int:task_id>", methods=["PUT"])
def update_task(task_id):
    data = request.json or {}
    result, error = tasks_service.update_task_action(task_id, data)
    if result == "not_found":
        return jsonify({"error": "Task not found"}), 404
    if error is not None:
        return jsonify({"error": error}), 400
    if result == "no_fields":
        return jsonify({"message": "No fields to update"})
    return jsonify({"message": "Task updated successfully"})


@tasks_bp.route("/tasks/<int:task_id>", methods=["DELETE"])
def delete_task(task_id):
    outcome, payload, error = tasks_service.archive_task_action(
        task_id, reason="deleted"
    )
    if outcome == "not_found":
        return jsonify({"error": "Task not found"}), 404
    if error is not None:
        return jsonify({"error": error}), 400
    assert payload is not None
    return jsonify(
        {
            "message": "Task archived successfully",
            "archived": True,
            "already_archived": payload["already_archived"],
            "task_id": task_id,
            "archived_at": payload["archived_at"],
            "archive_reason": payload["archive_reason"],
            "detached_dependent_ids": payload["detached_dependent_ids"],
            "task": payload["task"],
        }
    )


@tasks_bp.route("/tasks/<int:task_id>/dependents", methods=["GET"])
def get_dependents(task_id):
    dependents = tasks_service.get_dependents_action(task_id)
    if dependents is None:
        return jsonify({"error": "Task not found"}), 404
    return jsonify(
        {
            "task_id": task_id,
            "dependents": dependents,
            "count": len(dependents),
        }
    )


@tasks_bp.route("/tasks/<int:task_id>/complete", methods=["POST"])
def complete_task(task_id):
    outcome, unlocked, error = tasks_service.complete_task_action(task_id)
    if outcome == "not_found":
        return jsonify({"error": "Task not found"}), 404
    if outcome == "blocked":
        return jsonify({"error": error}), 400
    return jsonify(
        {
            "message": "Task completed successfully",
            "unlocked_tasks": unlocked,
        }
    )


@tasks_bp.route("/tasks/<int:task_id>/skip", methods=["POST"])
def skip_task(task_id):
    outcome, unlocked, error = tasks_service.skip_task_action(task_id)
    if outcome == "not_found":
        return jsonify({"error": "Task not found"}), 404
    if outcome == "blocked":
        return jsonify({"error": error}), 400
    return jsonify(
        {
            "message": "Task skipped",
            "unlocked_tasks": unlocked,
        }
    )


@tasks_bp.route("/tasks/<int:task_id>/refuse", methods=["POST"])
def refuse_task(task_id):
    tasks_service.refuse_task_action(task_id)
    return jsonify({"message": "Refusal recorded"})


@tasks_bp.route("/tasks/<int:task_id>/archive", methods=["POST"])
def archive_task(task_id):
    raw = request.get_json(silent=True)
    if raw is not None and not isinstance(raw, dict):
        return jsonify({"error": "Invalid JSON object"}), 400
    data = raw or {}
    outcome, payload, error = tasks_service.archive_task_action(
        task_id, reason=data.get("reason")
    )
    if outcome == "not_found":
        return jsonify({"error": "Task not found"}), 404
    if error is not None:
        return jsonify({"error": error}), 400
    return jsonify(payload)


@tasks_bp.route("/dependencies", methods=["GET"])
def get_dependencies():
    """返回依赖图 ``{"nodes": [...], "edges": [...]}``。"""
    return jsonify(tasks_service.build_dependency_graph_action())


__all__ = ["tasks_bp"]
