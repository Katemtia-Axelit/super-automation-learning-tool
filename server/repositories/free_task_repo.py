"""server.repositories.free_task_repo - 自由任务事件账本的 **SQL owner**。

定位（BE-7 / #118）
-------------------
``server.services.free_task_events`` 此前同时承担两件事：业务编排 **与**
全部 DDL/DML。本模块只承担后者，服务层只保留路径校验、状态机与业务编排。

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
    "ensure_schema",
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
# DDL（只在调用方注入的连接上执行）
# ---------------------------------------------------------------------------

SCHEMA_SQL = f"""
CREATE TABLE IF NOT EXISTS {TABLE_NAME} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL UNIQUE,
    session_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    activity TEXT NOT NULL,
    category TEXT NOT NULL,
    reason TEXT NOT NULL,
    policy_version TEXT,
    status TEXT NOT NULL,
    actual_minutes INTEGER NOT NULL DEFAULT 0,
    reported_study_minutes INTEGER,
    completed_count_delta INTEGER NOT NULL DEFAULT 0,
    study_minutes INTEGER NOT NULL DEFAULT 0,
    study_pomodoros INTEGER NOT NULL DEFAULT 0,
    occurred_at TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_{TABLE_NAME}_session
    ON {TABLE_NAME} (session_id, id);

-- 同一会话只允许一个完成事件 → 防止 “重复累计”
CREATE UNIQUE INDEX IF NOT EXISTS idx_{TABLE_NAME}_single_completion
    ON {TABLE_NAME} (session_id) WHERE event_type = '{COMPLETION_EVENT_TYPE}';

-- 追加语义：禁止修改 / 删除既有事件行
CREATE TRIGGER IF NOT EXISTS trg_{TABLE_NAME}_no_update
BEFORE UPDATE ON {TABLE_NAME}
BEGIN
    SELECT RAISE(ABORT, 'free_task_events is append-only: UPDATE denied');
END;

CREATE TRIGGER IF NOT EXISTS trg_{TABLE_NAME}_no_delete
BEFORE DELETE ON {TABLE_NAME}
BEGIN
    SELECT RAISE(ABORT, 'free_task_events is append-only: DELETE denied');
END;
"""


def ensure_schema(conn: sqlite3.Connection) -> None:
    """在 **注入的连接** 上幂等建表 / 索引 / 追加式触发器。"""
    _require_conn(conn).executescript(SCHEMA_SQL)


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
