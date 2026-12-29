"""server.schema.records — M03 immutable append-only records schema.

本模块拥有 1 张集中表 ``records``：

- 采用 **append-only** 不可变设计（``BEFORE UPDATE`` / ``BEFORE DELETE`` 触发器
  在数据库层拒绝原地修改或删除）；
- 更正通过追加新行并设置 ``supersedes_id``（带唯一索引防分叉）形成不可变正链；
- 显式区分 ``contribution_status``（``planned`` / ``self_reported`` / ``confirmed``）
  与完整的 ``provenance_*`` 溯源字段。

**硬约束**：只允许 ``CREATE TABLE IF NOT EXISTS``、``ALTER TABLE ... ADD COLUMN``、
``CREATE [UNIQUE] INDEX IF NOT EXISTS`` 与 ``CREATE TRIGGER IF NOT EXISTS``。
"""

from __future__ import annotations

import sqlite3
from typing import Optional, Sequence, Tuple

__all__ = [
    "RECORDS_COLUMNS",
    "RECORDS_DDL",
    "ensure_schema",
]


#: ``records`` 的权威 DDL。
RECORDS_DDL = """
CREATE TABLE IF NOT EXISTS records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    record_uid TEXT NOT NULL,
    chain_id TEXT NOT NULL,
    supersedes_id INTEGER,
    record_date TEXT NOT NULL,
    record_type TEXT NOT NULL,
    contribution_status TEXT NOT NULL DEFAULT 'self_reported',
    subject_key TEXT,
    task_id INTEGER,
    numeric_value REAL,
    unit TEXT,
    payload_json TEXT NOT NULL DEFAULT '{}',
    provenance_source TEXT NOT NULL,
    provenance_actor TEXT NOT NULL,
    provenance_ref TEXT,
    correction_reason TEXT,
    recorded_at TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
)
"""

#: ``records`` 的幂等补列清单。
RECORDS_COLUMNS: Tuple[Tuple[str, str, Optional[str]], ...] = (
    ("record_uid", "TEXT", None),
    ("chain_id", "TEXT", None),
    ("supersedes_id", "INTEGER", None),
    ("record_date", "TEXT", None),
    ("record_type", "TEXT", None),
    ("contribution_status", "TEXT", "'self_reported'"),
    ("subject_key", "TEXT", None),
    ("task_id", "INTEGER", None),
    ("numeric_value", "REAL", None),
    ("unit", "TEXT", None),
    ("payload_json", "TEXT", "'{}'"),
    ("provenance_source", "TEXT", None),
    ("provenance_actor", "TEXT", None),
    ("provenance_ref", "TEXT", None),
    ("correction_reason", "TEXT", None),
    ("recorded_at", "TEXT", None),
    ("created_at", "TEXT", "CURRENT_TIMESTAMP"),
)

_RECORDS_INDEXES: Tuple[str, ...] = (
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_records_uid ON records(record_uid)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_records_supersedes_unique ON records(supersedes_id)",
    "CREATE INDEX IF NOT EXISTS idx_records_chain ON records(chain_id, id)",
    "CREATE INDEX IF NOT EXISTS idx_records_date_type ON records(record_date, record_type)",
    "CREATE INDEX IF NOT EXISTS idx_records_status ON records(contribution_status)",
    "CREATE INDEX IF NOT EXISTS idx_records_task ON records(task_id)",
)

_RECORDS_TRIGGERS: Tuple[str, ...] = (
    """
    CREATE TRIGGER IF NOT EXISTS trg_records_no_update
    BEFORE UPDATE ON records
    BEGIN
        SELECT RAISE(ABORT, 'records is immutable append-only; append a correction instead');
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_records_no_delete
    BEFORE DELETE ON records
    BEGIN
        SELECT RAISE(ABORT, 'records is immutable append-only; deletion is forbidden');
    END
    """,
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
    """幂等建立 M03 ``records`` 表、索引与不可变触发器（空库可成功）。"""
    cur = conn.cursor()
    cur.execute(RECORDS_DDL)
    _ensure_table_columns(cur, "records", RECORDS_COLUMNS)
    for sql in _RECORDS_INDEXES:
        cur.execute(sql)
    for sql in _RECORDS_TRIGGERS:
        cur.execute(sql)
    conn.commit()
