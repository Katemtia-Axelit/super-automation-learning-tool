"""server.repositories.free_task_repo - 自由任务事件账本的 **DML owner**。

定位（BE-7 / #118）
-------------------
``server.services.free_task_events`` 持有路径校验、状态机、业务编排与
``free_task_events`` 的建表 DDL（Schema 一致性门禁 C2b/C4 归属）；
本模块只承担在显式注入连接上的 DML 读取与写入。

注入式连接契约
--------------
- 每个函数都 **必须** 接收调用方显式传入的 ``sqlite3.Connection``；
- 本模块 **不** 打开任何连接、**不** 持有默认路径、**不** 定位
  ``data/task_publisher.db``（生产库）；
- 参数一律化，除固定表名常量外不做字符串拼接；
- 事务边界由调用方管理（本模块不发 BEGIN / COMMIT / ROLLBACK）。

表名与列名来自领域层常量，因此本模块不复制任何取值域定义。
"""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, Optional, Sequence

from server.services import free_task_domain as domain

# 表名与完成事件类型都来自领域层常量（本模块不复制任何取值域定义）。
TABLE_NAME = "free_task_events"
COMPLETION_EVENT_TYPE = domain.EVENT_COMPLETED
__all__ = [
    "count_events_for_session",
    "count_completion_events",
    "find_event_by_event_id",
    "insert_event",
    "latest_event_payload",
    "latest_session_status",
    "list_session_events",
]


def _require_conn(conn: Any) -> sqlite3.Connection:
    """fail closed：没有显式注入的连接就拒绝执行（绝不自行连接）。"""
    if conn is None:
        raise ValueError(
            "free_task_repo 需要显式注入 sqlite3.Connection；本模块不提供默认连接"
        )
    if not isinstance(conn, sqlite3.Connection):
        raise TypeError("conn 必须是 sqlite3.Connection")
    return conn


# ---------------------------------------------------------------------------
# 读取
# ---------------------------------------------------------------------------

def list_session_events(conn: sqlite3.Connection, session_id: str) -> Sequence:
    """按写入顺序返回某会话的全部事件行。"""
    return _require_conn(conn).execute(
        f"SELECT * FROM {TABLE_NAME} WHERE session_id = ? ORDER BY id",
        (session_id,),
    ).fetchall()


def find_event_by_event_id(
    conn: sqlite3.Connection, event_id: str
) -> Optional[Dict[str, Any]]:
    """按 ``event_id`` 取既有行（``payload_hash`` / ``id`` / ``payload_json``）。"""
    row = _require_conn(conn).execute(
        f"SELECT payload_hash, id, payload_json FROM {TABLE_NAME} WHERE event_id = ?",
        (event_id,),
    ).fetchone()
    return dict(row) if row is not None else None


def latest_session_status(
    conn: sqlite3.Connection, session_id: str
) -> Optional[str]:
    """某会话最后一条事件的状态（状态机用）。"""
    row = _require_conn(conn).execute(
        f"SELECT status FROM {TABLE_NAME} WHERE session_id = ? ORDER BY id DESC LIMIT 1",
        (session_id,),
    ).fetchone()
    return row["status"] if row is not None else None


def count_completion_events(conn: sqlite3.Connection, session_id: str) -> int:
    """某会话已有的完成事件数（拒绝第二个完成事件）。"""
    row = _require_conn(conn).execute(
        f"SELECT COUNT(*) AS n FROM {TABLE_NAME} WHERE session_id = ? AND event_type = ?",
        (session_id, COMPLETION_EVENT_TYPE),
    ).fetchone()
    return int(row["n"]) if row is not None else 0


def count_events_for_session(conn: sqlite3.Connection, session_id: str) -> int:
    """某会话的事件总数。"""
    row = _require_conn(conn).execute(
        f"SELECT COUNT(*) AS n FROM {TABLE_NAME} WHERE session_id = ?",
        (session_id,),
    ).fetchone()
    return int(row["n"]) if row is not None else 0


def latest_event_payload(
    conn: sqlite3.Connection, session_id: str, event_type: str
) -> Optional[str]:
    """某会话某类型的最新一条事件 ``payload_json``。"""
    row = _require_conn(conn).execute(
        f"SELECT payload_json FROM {TABLE_NAME} "
        f"WHERE session_id = ? AND event_type = ? ORDER BY id DESC LIMIT 1",
        (session_id, event_type),
    ).fetchone()
    return row["payload_json"] if row is not None else None


# ---------------------------------------------------------------------------
# 写入
# ---------------------------------------------------------------------------

_INSERT_SQL = f"""
INSERT INTO {TABLE_NAME} (
    event_id, session_id, event_type, activity, category,
    reason, policy_version, status, actual_minutes,
    reported_study_minutes, completed_count_delta,
    study_minutes, study_pomodoros, occurred_at,
    payload_hash, payload_json
) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
"""


def insert_event(
    conn: sqlite3.Connection,
    *,
    event_id: str,
    session_id: str,
    record: Dict[str, Any],
    payload_hash: str,
    payload_json: str,
) -> int:
    """插入一条事件行，返回新行 id。

    唯一性 / 追加式约束由 schema 保证；违反时由 sqlite3 抛出
    ``IntegrityError``，由调用方翻译成领域错误。
    """
    cursor = _require_conn(conn).execute(
        _INSERT_SQL,
        (
            event_id,
            session_id,
            record["event_type"],
            record["activity"],
            record["category"],
            record["reason"],
            record["policy_version"],
            record["status"],
            record["actual_minutes"],
            record["reported_study_minutes"],
            record["completed_count_delta"],
            record["study_minutes"],
            record["study_pomodoros"],
            record["occurred_at"],
            payload_hash,
            payload_json,
        ),
    )
    return int(cursor.lastrowid)
