"""server.blueprints.discard_bp — 弃牌域的 HTTP 边界（**真 Blueprint**）。

AR03-ROUTE-G03 / Issue #59-b（批次 B-b-2）。

路由（3 条）：
  GET  /api/discard-pile
  POST /api/discard-pile/<int:task_id>/restore
  POST /api/tasks/<int:task_id>/move-to-discard

设计
----
本文件只做 **协议转换**：解析请求 → 调 ``server.services.discard`` →
组装响应。周期计算、恢复决策、幂等计数全部在服务层，SQL 在 repository 层。

与 legacy 的语义对应
--------------------
* ``GET /api/discard-pile`` → 弃牌堆任务列表；
* ``POST /api/tasks/<id>/move-to-discard`` → 移入弃牌堆；
* ``POST /api/discard-pile/<id>/restore`` → 从弃牌堆恢复。

⚠️ 恢复语义 **不是** legacy 的「无条件搬回卡池」：服务层实现了
「未到期 → 409、已完成的非周期任务 → 409」等保护（见
:mod:`server.services.discard` 的模块文档）。这是 **更严格** 的语义，
不是更宽松。

安全边界
--------
* 本 Blueprint **不开连接** —— 事务边界在 Service（``service_transaction``）；
* 只写 ``tasks`` 表，**绝不**触碰知识库目录；
* ``move-to-discard`` 的幂等性由 Service 保证（重复调用不重复计数）。
"""

from __future__ import annotations

from flask import Blueprint, jsonify

from server.services import discard as discard_service

discard_bp = Blueprint("discard", __name__, url_prefix="/api")


# =============================================================================
# GET /api/discard-pile
# =============================================================================

@discard_bp.route("/discard-pile", methods=["GET"])
def get_discard_pile():
    """列出弃牌堆中的任务。"""
    return jsonify(discard_service.list_discard_pile_action())


# =============================================================================
# POST /api/discard-pile/<int:task_id>/restore
# =============================================================================

@discard_bp.route("/discard-pile/<int:task_id>/restore", methods=["POST"])
def restore_from_discard(task_id):
    """从弃牌堆恢复到卡池。

    状态码由服务层的 outcome 决定：

    * ``restored``   → 200；
    * ``not_found``  → 404；
    * ``not_in_pile``→ 400；
    * ``not_due``    → 409（未到期 / 一次性任务 / 无法判定到期时间）。
    """
    outcome, payload = discard_service.restore_from_discard_action(task_id)
    if outcome == "restored":
        return jsonify(payload)
    if outcome == "not_found":
        return jsonify(payload), 404
    if outcome == "not_in_pile":
        return jsonify(payload), 400
    return jsonify(payload), 409


# =============================================================================
# POST /api/tasks/<int:task_id>/move-to-discard
# =============================================================================

@discard_bp.route("/tasks/<int:task_id>/move-to-discard", methods=["POST"])
def move_to_discard(task_id):
    """把任务移入弃牌堆。

    幂等：已完成任务重复移入 **不重复** 增加 ``completed_count``。
    """
    discard_service.move_to_discard_action(task_id)
    return jsonify({"message": "Task moved to discard pile"})


__all__ = ["discard_bp"]
