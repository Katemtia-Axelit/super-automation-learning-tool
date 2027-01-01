"""server.schema — 集中 Schema 的 **唯一编排入口**。

AR03-SCHEMA-G01 / Issue #58 + #62。

本模块 **不含任何 DDL**：它只做三件事 ——

1. 导出 ``REQUIRED_TABLES``（22 张集中业务表的权威清单）；
2. 把编排委托给各 **域模块** 的 ``ensure_schema()``；
3. 保留历史函数名（``ensure_indexes`` / ``ensure_task_dependency_schema`` /
   ``ensure_schedule_schema`` / ``ensure_timer_schema`` /
   ``ensure_task_feedback_events_schema`` / ``ensure_assessment_schema`` /
   ``ensure_daily_state_schema`` / ``migrate_legacy_schedule_tables``）
   作为 **兼容转发壳**，以免破坏既有调用方。

域模块 → 表归属：

======================  ====================================================
域模块                  表
======================  ====================================================
``schema/tasks.py``     ``tasks`` ``tags`` ``task_tags`` ``task_dependencies``
``schema/gacha.py``     ``gacha_records`` ``task_rejection_log``
                        ``m05_anomaly_events`` ``m05_feedback_prompts``
``schema/timer.py``     ``timer_sessions``
``schema/state.py``     ``daily_user_state`` ``state_assessments``
                        ``user_schedule`` ``daily_schedules`` ``activities``
``schema/feedback.py``  ``task_feedback_events`` ``task_completion_feedback``
``schema/records.py``   ``records``
``schema/exam_bank.py`` ``exam_questions`` ``exam_question_tags``
                        ``exam_practice_sessions`` ``exam_attempts``
                        ``exam_bank_events``
======================  ====================================================

另有两张表由 **专用 Store** 自主管理，**不在** 集中 Schema 内：
``free_task_events``（``FreeTaskEventStore``）与
``free_task_session_ownership``（``SessionOwnershipStore``）。
``ensure_all()`` **不得** 创建它们。
"""

from __future__ import annotations

from typing import FrozenSet, Tuple

from . import exam_bank as _exam_bank
from . import feedback as _feedback
from . import gacha as _gacha
from . import records as _records
from . import state as _state
from . import tasks as _tasks
from . import timer as _timer

#: 集中 Schema 管理的 **22** 张业务表（与门禁
#: ``scripts/check_schema_consistency.py`` 的 ``CENTRAL_TABLES`` 逐字一致）。
#:
#: 类型为 ``frozenset``：调用方既需要 **集合语义**（差集/包含判断），
#: 又需要 **确定的迭代顺序**（门禁 C1 的清单比对、错误消息的可复现打印）。
#: ``frozenset`` 不可变 ⇒ 不存在「调用方意外改动全局清单」的风险。
REQUIRED_TABLES: FrozenSet[str] = frozenset(
    (
        # 任务域
        "tasks",
        "tags",
        "task_tags",
        "task_dependencies",
        # 抽卡域
        "gacha_records",
        "task_rejection_log",
        "m05_anomaly_events",
        "m05_feedback_prompts",
        # 计时器域
        "timer_sessions",
        # 状态域
        "daily_user_state",
        "state_assessments",
        "user_schedule",
        "daily_schedules",
        "activities",
        # 反馈域
        "task_feedback_events",
        "task_completion_feedback",
        # 记录域（M03）
        "records",
        # 题库域
        "exam_questions",
        "exam_question_tags",
        "exam_practice_sessions",
        "exam_attempts",
        "exam_bank_events",
    )
)

#: ``REQUIRED_TABLES`` 的 **有序** 清单（与门禁 ``CENTRAL_TABLES`` 顺序一致）。
#: 需要稳定顺序的展示 / 比对场景请用这个，而不是直接迭代 frozenset。
REQUIRED_TABLES_ORDERED: Tuple[str, ...] = (
    "tasks",
    "tags",
    "task_tags",
    "task_dependencies",
    "gacha_records",
    "task_rejection_log",
    "m05_anomaly_events",
    "m05_feedback_prompts",
    "timer_sessions",
    "daily_user_state",
    "state_assessments",
    "user_schedule",
    "daily_schedules",
    "activities",
    "task_feedback_events",
    "task_completion_feedback",
    "records",
    "exam_questions",
    "exam_question_tags",
    "exam_practice_sessions",
    "exam_attempts",
    "exam_bank_events",
)


# ---------------------------------------------------------------------------
# 编排入口
# ---------------------------------------------------------------------------

def ensure_all(conn) -> None:
    """按依赖顺序运行全部域模块的幂等迁移（空库可成功）。

    顺序：任务域 → 抽卡域 → 计时器域 → 状态域 → 反馈域 → 记录域 → 索引。
    任务域最先，因为其余域的表都对 ``tasks`` 有外键引用。
    """
    _tasks.ensure_schema(conn)
    _gacha.ensure_schema(conn)
    _timer.ensure_schema(conn)
    _state.ensure_schema(conn)
    _feedback.ensure_schema(conn)
    _records.ensure_schema(conn)
    _exam_bank.ensure_schema(conn)
    _tasks.ensure_indexes(conn)


# ---------------------------------------------------------------------------
# 兼容转发壳（历史函数名保留；**不含** DDL）
# ---------------------------------------------------------------------------

def ensure_indexes(conn) -> None:
    """转发到 ``server.schema.tasks.ensure_indexes``。"""
    _tasks.ensure_indexes(conn)


def ensure_task_dependency_schema(conn) -> None:
    """转发到 ``server.schema.tasks.ensure_schema``。"""
    _tasks.ensure_schema(conn)


def ensure_schedule_schema(conn) -> None:
    """转发到 ``server.schema.state.ensure_schedule_schema``。"""
    _state.ensure_schedule_schema(conn)


def ensure_timer_schema(conn) -> None:
    """转发到 ``server.schema.timer.ensure_schema``。"""
    _timer.ensure_schema(conn)


def ensure_task_feedback_events_schema(conn) -> None:
    """转发到 ``server.schema.feedback.ensure_schema``。"""
    _feedback.ensure_schema(conn)


def ensure_assessment_schema(conn) -> None:
    """转发到 ``server.schema.state.ensure_assessment_schema``。"""
    _state.ensure_assessment_schema(conn)


def ensure_daily_state_schema(conn) -> None:
    """转发到 ``server.schema.state.ensure_daily_state_schema``。"""
    _state.ensure_daily_state_schema(conn)


def migrate_legacy_schedule_tables(conn) -> None:
    """转发到 ``server.schema.state._migrate_legacy_schedule_tables``。"""
    _state._migrate_legacy_schedule_tables(conn)


def ensure_records_schema(conn) -> None:
    """转发到 ``server.schema.records.ensure_schema``。"""
    _records.ensure_schema(conn)


def ensure_exam_bank_schema(conn) -> None:
    """转发到 ``server.schema.exam_bank.ensure_schema``。"""
    _exam_bank.ensure_schema(conn)


__all__ = [
    "REQUIRED_TABLES",
    "REQUIRED_TABLES_ORDERED",
    "ensure_all",
    "ensure_assessment_schema",
    "ensure_daily_state_schema",
    "ensure_exam_bank_schema",
    "ensure_indexes",
    "ensure_records_schema",
    "ensure_schedule_schema",
    "ensure_task_dependency_schema",
    "ensure_task_feedback_events_schema",
    "ensure_timer_schema",
    "migrate_legacy_schedule_tables",
]
