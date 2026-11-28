"""server.schema.feedback — 反馈域的 **唯一 Schema 权威**。

AR03-SCHEMA-G01 / Issue #58 + #62。

本模块拥有 2 张集中表：

============================  ==============================================
表                            说明
============================  ==============================================
``task_feedback_events``      结构化事件反馈（完成/提前完成/超时…）
``task_completion_feedback``  完成后自评（精力 / 心情）
============================  ==============================================

``task_feedback_events`` 的写入方是 ``server/repositories/feedback_repo.py``
（``POST/GET /api/task-feedback``）；``task_completion_feedback`` 的写入方
是同模块的 ``insert_completion_feedback()``
（``POST /api/tasks/<id>/feedback``）。

**硬约束**：只允许 ``CREATE TABLE IF NOT EXISTS`` 与 ``ALTER TABLE ADD COLUMN``。
"""

from __future__ import annotations

import sqlite3
from typing import Optional, Sequence, Tuple

__all__ = [
    "TASK_COMPLETION_FEEDBACK_COLUMNS",
    "TASK_FEEDBACK_EVENTS_COLUMNS",
    "ensure_schema",
]


#: ``task_feedback_events`` 的权威 DDL。
TASK_FEEDBACK_EVENTS_DDL = """
CREATE TABLE IF NOT EXISTS task_feedback_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    planned_minutes INTEGER,
    actual_minutes INTEGER,
    completion_status TEXT,
    reason_category TEXT NOT NULL,
    reason_detail TEXT,
    note TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (task_id) REFERENCES tasks(id)
)
"""

#: ``task_feedback_events`` 的幂等补列清单。
TASK_FEEDBACK_EVENTS_COLUMNS: Tuple[Tuple[str, str, Optional[str]], ...] = (
    ("task_id", "INTEGER", None),
    ("event_type", "TEXT", None),
    ("planned_minutes", "INTEGER", None),
    ("actual_minutes", "INTEGER", None),
    ("completion_status", "TEXT", None),
    ("reason_category", "TEXT", None),
    ("reason_detail", "TEXT", None),
    ("note", "TEXT", None),
    ("created_at", "TEXT", "CURRENT_TIMESTAMP"),
)

#: ``task_completion_feedback`` 的权威 DDL。
#: 列形状逐字对齐 ``_archive/06_测试脚本/rebuild_tasks.py:180-182``
#: （权威口径：``mood_after`` 是 **INTEGER**，不是 TEXT）。
#:
#: ⚠️ **刻意不加 FOREIGN KEY** —— legacy 单体 **从不** 建这张表
#: （``backend_api.py`` 里没有 ``CREATE TABLE task_completion_feedback``），
#: 生产实库同样没有 FK 约束。``POST /api/tasks/<id>/feedback`` 在 legacy
#: 里对 **不存在的** task_id 也照写不误（HTTP 200）；加 FK 会让它变成
#: 500 —— 与 legacy 行为 **不等价**。
TASK_COMPLETION_FEEDBACK_DDL = """
CREATE TABLE IF NOT EXISTS task_completion_feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    energy_after INTEGER,
    mood_after INTEGER,
    timestamp TEXT DEFAULT CURRENT_TIMESTAMP
)
"""

#: ``task_completion_feedback`` 的幂等补列清单。
TASK_COMPLETION_FEEDBACK_COLUMNS: Tuple[Tuple[str, str, Optional[str]], ...] = (
    ("task_id", "INTEGER", None),
    ("energy_after", "INTEGER", None),
    ("mood_after", "INTEGER", None),
    ("timestamp", "TEXT", "CURRENT_TIMESTAMP"),
)


def _ensure_table_columns(
    cur,
    table: str,
    columns: Sequence[Tuple[str, str, Optional[str]]],
) -> None:
    """幂等补列（仅在列缺失时 ``ADD COLUMN``）。"""
    cur.execute(f"PRAGMA table_info({table})")
    existing = {row[1] for row in cur.fetchall()}
    for name, col_type, default in columns:
        if name in existing:
            continue
        try:
            if default is not None:
                cur.execute(
                    f"ALTER TABLE {table} ADD COLUMN {name} {col_type} DEFAULT {default}"
                )
            else:
                cur.execute(f"ALTER TABLE {table} ADD COLUMN {name} {col_type}")
        except sqlite3.OperationalError:
            pass


def ensure_schema(conn) -> None:
    """幂等建立反馈域的 2 张表并补齐列（空库可成功）。"""
    cur = conn.cursor()
    cur.execute(TASK_FEEDBACK_EVENTS_DDL)
    _ensure_table_columns(cur, "task_feedback_events", TASK_FEEDBACK_EVENTS_COLUMNS)
    cur.execute(
        "CREATE INDEX IF NOT EXISTS idx_task_feedback_task ON task_feedback_events(task_id)"
    )
    cur.execute(
        "CREATE INDEX IF NOT EXISTS idx_task_feedback_created ON task_feedback_events(created_at)"
    )
    cur.execute(TASK_COMPLETION_FEEDBACK_DDL)
    _ensure_table_columns(
        cur, "task_completion_feedback", TASK_COMPLETION_FEEDBACK_COLUMNS
    )
    conn.commit()
