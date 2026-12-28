"""server.schema.gacha — gacha records + rejection log（**唯一 Schema 权威**）。

AR03-SCHEMA-G01 / Issue #58 + #62。

本模块拥有 2 张集中表：

====================  ====================================================
表                    说明
====================  ====================================================
``gacha_records``     抽卡 / 领卡记录
``task_rejection_log`` 任务拒绝原因日志
====================  ====================================================

列集合口径（开放问题 Q1 的裁决）
--------------------------------
``gacha_records`` 取 **``_archive`` 基线列 ∩ 生产实库列**：

* 实库列（``docs/STRUCTURE_MAP_2026-08-04_auto.md`` §2.3）：
  ``timestamp, pool_name, available_time, task_id, accepted, refusal_reason``
* ``_archive`` 的 DDL 额外声明了 ``rarity`` → **不建**（实库无该列，
  且 ``server/`` 的 INSERT 也不写它）。

``task_rejection_log`` 与 ``_archive`` 一致：``task_id, reason, timestamp``。

**硬约束**：只允许 ``CREATE TABLE IF NOT EXISTS`` 与 ``ALTER TABLE ADD COLUMN``。
"""

from __future__ import annotations

import sqlite3
from typing import Optional, Sequence, Tuple

__all__ = [
    "GACHA_RECORDS_COLUMNS",
    "M05_ANOMALY_EVENTS_COLUMNS",
    "M05_FEEDBACK_PROMPTS_COLUMNS",
    "TASK_REJECTION_LOG_COLUMNS",
    "ensure_schema",
]


#: ``gacha_records`` 的权威 DDL（**不含** ``rarity``）。
#:
#: ⚠️ **刻意不加 FOREIGN KEY** —— legacy 单体 **从不** 建这两张表
#: （``backend_api.py`` 里既无 ``CREATE TABLE gacha_records`` 也无
#: ``CREATE TABLE task_rejection_log``），生产实库同样没有 FK 约束。
#: ``POST /api/gacha/replace`` 允许传入 **不存在的** ``task_id``
#: （legacy 语义：先记拒绝日志，再抽不到替换卡 → 404
#: ``"No replacement available"``）—— 若加 FK，插入日志会抛
#: ``IntegrityError`` → **HTTP 500**，与 legacy 行为 **不等价**。
GACHA_RECORDS_DDL = """
CREATE TABLE IF NOT EXISTS gacha_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT DEFAULT CURRENT_TIMESTAMP,
    pool_name TEXT NOT NULL,
    available_time INTEGER NOT NULL,
    task_id INTEGER,
    accepted BOOLEAN DEFAULT 1,
    refusal_reason TEXT
)
"""

#: ``gacha_records`` 的幂等补列清单。
GACHA_RECORDS_COLUMNS: Tuple[Tuple[str, str, Optional[str]], ...] = (
    ("timestamp", "TEXT", "CURRENT_TIMESTAMP"),
    ("pool_name", "TEXT", None),
    ("available_time", "INTEGER", None),
    ("task_id", "INTEGER", None),
    ("accepted", "BOOLEAN", "1"),
    ("refusal_reason", "TEXT", None),
)

#: ``task_rejection_log`` 的权威 DDL（**无 FOREIGN KEY**，理由同上）。
TASK_REJECTION_LOG_DDL = """
CREATE TABLE IF NOT EXISTS task_rejection_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    reason TEXT NOT NULL,
    timestamp TEXT DEFAULT CURRENT_TIMESTAMP
)
"""

#: ``task_rejection_log`` 的幂等补列清单。
TASK_REJECTION_LOG_COLUMNS: Tuple[Tuple[str, str, Optional[str]], ...] = (
    ("task_id", "INTEGER", None),
    ("reason", "TEXT", None),
    ("timestamp", "TEXT", "CURRENT_TIMESTAMP"),
)

#: ``m05_anomaly_events`` 的权威 DDL（M05 异常线索，幂等去重，无外键）。
M05_ANOMALY_EVENTS_DDL = """
CREATE TABLE IF NOT EXISTS m05_anomaly_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    anomaly_key TEXT NOT NULL,
    anomaly_type TEXT NOT NULL,
    severity TEXT NOT NULL,
    evidence_json TEXT NOT NULL,
    summary TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(anomaly_key)
)
"""

M05_ANOMALY_EVENTS_COLUMNS: Tuple[Tuple[str, str, Optional[str]], ...] = (
    ("anomaly_key", "TEXT", None),
    ("anomaly_type", "TEXT", None),
    ("severity", "TEXT", None),
    ("evidence_json", "TEXT", None),
    ("summary", "TEXT", None),
    ("created_at", "TEXT", None),
)

#: ``m05_feedback_prompts`` 的权威 DDL（M05 显式反馈持久化，幂等去重，无外键）。
M05_FEEDBACK_PROMPTS_DDL = """
CREATE TABLE IF NOT EXISTS m05_feedback_prompts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER,
    task_id INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    selected_reason TEXT NOT NULL,
    reason_category TEXT NOT NULL,
    note TEXT,
    prompt_context_json TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(event_id)
)
"""

M05_FEEDBACK_PROMPTS_COLUMNS: Tuple[Tuple[str, str, Optional[str]], ...] = (
    ("event_id", "INTEGER", None),
    ("task_id", "INTEGER", None),
    ("event_type", "TEXT", None),
    ("selected_reason", "TEXT", None),
    ("reason_category", "TEXT", None),
    ("note", "TEXT", None),
    ("prompt_context_json", "TEXT", None),
    ("created_at", "TEXT", None),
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
    """幂等建立抽卡域表（含 M05 异常/反馈表）并补齐列（空库可成功）。"""
    cur = conn.cursor()
    cur.execute(GACHA_RECORDS_DDL)
    _ensure_table_columns(cur, "gacha_records", GACHA_RECORDS_COLUMNS)
    cur.execute(TASK_REJECTION_LOG_DDL)
    _ensure_table_columns(cur, "task_rejection_log", TASK_REJECTION_LOG_COLUMNS)
    cur.execute(M05_ANOMALY_EVENTS_DDL)
    _ensure_table_columns(cur, "m05_anomaly_events", M05_ANOMALY_EVENTS_COLUMNS)
    cur.execute(M05_FEEDBACK_PROMPTS_DDL)
    _ensure_table_columns(cur, "m05_feedback_prompts", M05_FEEDBACK_PROMPTS_COLUMNS)
    cur.execute(
        "CREATE INDEX IF NOT EXISTS idx_m05_anomaly_created "
        "ON m05_anomaly_events(created_at)"
    )
    cur.execute(
        "CREATE INDEX IF NOT EXISTS idx_m05_feedback_created "
        "ON m05_feedback_prompts(created_at)"
    )
    conn.commit()
