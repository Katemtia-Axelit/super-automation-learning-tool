"""server.schema.exam_bank — 授权本地题库与练习记录集中 Schema。

拥有 5 张集中业务表（由 ``server.schema.ensure_all()`` 统一编排）：

===========================  ===================================================
表                           说明
===========================  ===================================================
``exam_questions``           版本化、带命名空间与溯源/版权状态的题目主表
``exam_question_tags``       题目多知识点标签关联表
``exam_practice_sessions``   服务端受信任的练习会话与提示状态（hint_state）
``exam_attempts``            不可变作答记录（与 M03 records 同事务写入）
``exam_bank_events``         追加式事件账本（唯一更正链触发器 + 部分唯一索引）
===========================  ===================================================

硬约束：
- 只允许 ``CREATE TABLE IF NOT EXISTS``、``ALTER TABLE ... ADD COLUMN``、
  ``CREATE [UNIQUE] INDEX IF NOT EXISTS`` 与 ``CREATE TRIGGER IF NOT EXISTS``；
- ``exam_attempts`` 与 ``exam_bank_events`` 通过数据库触发器强制追加语义
  （禁止原地 ``UPDATE`` / ``DELETE``）。
"""

from __future__ import annotations

import sqlite3
from typing import Optional, Sequence, Tuple

__all__ = [
    "EXAM_ATTEMPTS_COLUMNS",
    "EXAM_BANK_EVENTS_COLUMNS",
    "EXAM_PRACTICE_SESSIONS_COLUMNS",
    "EXAM_QUESTIONS_COLUMNS",
    "EXAM_QUESTION_TAGS_COLUMNS",
    "ensure_schema",
]


EXAM_QUESTIONS_DDL = """
CREATE TABLE IF NOT EXISTS exam_questions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    namespace TEXT NOT NULL,
    external_id TEXT NOT NULL,
    question_key TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    chapter TEXT NOT NULL DEFAULT '',
    question_type TEXT NOT NULL,
    stem TEXT NOT NULL,
    options_json TEXT NOT NULL DEFAULT '[]',
    reference_answer_json TEXT,
    explanation TEXT,
    provenance_json TEXT NOT NULL DEFAULT '{}',
    rights_status TEXT NOT NULL DEFAULT 'unknown',
    visibility TEXT NOT NULL DEFAULT 'private',
    content_hash TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(question_key, version)
)
"""

EXAM_QUESTIONS_COLUMNS: Tuple[Tuple[str, str, Optional[str]], ...] = (
    ("namespace", "TEXT", None),
    ("external_id", "TEXT", None),
    ("question_key", "TEXT", None),
    ("version", "INTEGER", "1"),
    ("chapter", "TEXT", "''"),
    ("question_type", "TEXT", None),
    ("stem", "TEXT", None),
    ("options_json", "TEXT", "'[]'"),
    ("reference_answer_json", "TEXT", None),
    ("explanation", "TEXT", None),
    ("provenance_json", "TEXT", "'{}'"),
    ("rights_status", "TEXT", "'unknown'"),
    ("visibility", "TEXT", "'private'"),
    ("content_hash", "TEXT", None),
    ("created_at", "TEXT", "CURRENT_TIMESTAMP"),
)

EXAM_QUESTION_TAGS_DDL = """
CREATE TABLE IF NOT EXISTS exam_question_tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    question_id INTEGER NOT NULL,
    tag TEXT NOT NULL,
    UNIQUE(question_id, tag),
    FOREIGN KEY (question_id) REFERENCES exam_questions(id) ON DELETE CASCADE
)
"""

EXAM_QUESTION_TAGS_COLUMNS: Tuple[Tuple[str, str, Optional[str]], ...] = (
    ("question_id", "INTEGER", None),
    ("tag", "TEXT", None),
)

EXAM_PRACTICE_SESSIONS_DDL = """
CREATE TABLE IF NOT EXISTS exam_practice_sessions (
    session_id TEXT PRIMARY KEY,
    mode TEXT NOT NULL,
    chapter_filter TEXT,
    tag_filter TEXT,
    hint_state TEXT NOT NULL DEFAULT 'independent',
    hint_count INTEGER NOT NULL DEFAULT 0,
    hinted_question_ids_json TEXT NOT NULL DEFAULT '[]',
    session_trust TEXT NOT NULL DEFAULT 'trusted',
    question_ids_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
)
"""

EXAM_PRACTICE_SESSIONS_COLUMNS: Tuple[Tuple[str, str, Optional[str]], ...] = (
    ("mode", "TEXT", None),
    ("chapter_filter", "TEXT", None),
    ("tag_filter", "TEXT", None),
    ("hint_state", "TEXT", "'independent'"),
    ("hint_count", "INTEGER", "0"),
    ("hinted_question_ids_json", "TEXT", "'[]'"),
    ("session_trust", "TEXT", "'trusted'"),
    ("question_ids_json", "TEXT", "'[]'"),
    ("status", "TEXT", "'active'"),
    ("created_at", "TEXT", "CURRENT_TIMESTAMP"),
    ("updated_at", "TEXT", "CURRENT_TIMESTAMP"),
)

EXAM_ATTEMPTS_DDL = """
CREATE TABLE IF NOT EXISTS exam_attempts (
    attempt_id TEXT PRIMARY KEY,
    session_id TEXT,
    question_id INTEGER NOT NULL,
    question_key TEXT NOT NULL,
    question_version INTEGER NOT NULL,
    submitted_answer_json TEXT NOT NULL,
    grading_status TEXT NOT NULL,
    is_correct INTEGER,
    score REAL,
    hint_state_snapshot TEXT NOT NULL,
    session_trust_snapshot TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    payload_hash TEXT NOT NULL,
    m03_record_id INTEGER,
    confidence REAL,
    self_evaluation INTEGER,
    error_reason TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (session_id) REFERENCES exam_practice_sessions(session_id),
    FOREIGN KEY (question_id) REFERENCES exam_questions(id)
)
"""

EXAM_ATTEMPTS_COLUMNS: Tuple[Tuple[str, str, Optional[str]], ...] = (
    ("session_id", "TEXT", None),
    ("question_id", "INTEGER", None),
    ("question_key", "TEXT", None),
    ("question_version", "INTEGER", None),
    ("submitted_answer_json", "TEXT", None),
    ("grading_status", "TEXT", None),
    ("is_correct", "INTEGER", None),
    ("score", "REAL", None),
    ("hint_state_snapshot", "TEXT", None),
    ("session_trust_snapshot", "TEXT", None),
    ("idempotency_key", "TEXT", None),
    ("payload_hash", "TEXT", None),
    ("m03_record_id", "INTEGER", None),
    ("confidence", "REAL", None),
    ("self_evaluation", "INTEGER", None),
    ("error_reason", "TEXT", None),
    ("created_at", "TEXT", "CURRENT_TIMESTAMP"),
)

EXAM_BANK_EVENTS_DDL = """
CREATE TABLE IF NOT EXISTS exam_bank_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL UNIQUE,
    event_type TEXT NOT NULL,
    attempt_id TEXT,
    session_id TEXT,
    correction_of_event_id TEXT,
    m03_record_id INTEGER,
    payload_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (attempt_id) REFERENCES exam_attempts(attempt_id)
)
"""

EXAM_BANK_EVENTS_COLUMNS: Tuple[Tuple[str, str, Optional[str]], ...] = (
    ("event_id", "TEXT", None),
    ("event_type", "TEXT", None),
    ("attempt_id", "TEXT", None),
    ("session_id", "TEXT", None),
    ("correction_of_event_id", "TEXT", None),
    ("m03_record_id", "INTEGER", None),
    ("payload_hash", "TEXT", None),
    ("payload_json", "TEXT", None),
    ("created_at", "TEXT", "CURRENT_TIMESTAMP"),
)

_EXAM_BANK_INDEXES: Tuple[str, ...] = (
    "CREATE INDEX IF NOT EXISTS idx_exam_questions_key_ver ON exam_questions(question_key, version)",
    "CREATE INDEX IF NOT EXISTS idx_exam_questions_chapter ON exam_questions(chapter)",
    "CREATE INDEX IF NOT EXISTS idx_exam_question_tags_tag ON exam_question_tags(tag)",
    "CREATE INDEX IF NOT EXISTS idx_exam_attempts_session ON exam_attempts(session_id, question_id)",
    "CREATE INDEX IF NOT EXISTS idx_exam_attempts_question ON exam_attempts(question_id)",
    "CREATE INDEX IF NOT EXISTS idx_exam_events_attempt ON exam_bank_events(attempt_id, id)",
    "CREATE INDEX IF NOT EXISTS idx_exam_events_session ON exam_bank_events(session_id, id)",
    (
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_exam_events_unique_correction "
        "ON exam_bank_events(correction_of_event_id) "
        "WHERE correction_of_event_id IS NOT NULL"
    ),
)

_EXAM_BANK_TRIGGERS: Tuple[str, ...] = (
    """
    CREATE TRIGGER IF NOT EXISTS trg_exam_attempts_no_update
    BEFORE UPDATE ON exam_attempts
    BEGIN
        SELECT RAISE(ABORT, 'exam_attempts is immutable append-only');
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_exam_attempts_no_delete
    BEFORE DELETE ON exam_attempts
    BEGIN
        SELECT RAISE(ABORT, 'exam_attempts is immutable append-only');
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_exam_bank_events_no_update
    BEFORE UPDATE ON exam_bank_events
    BEGIN
        SELECT RAISE(ABORT, 'exam_bank_events is immutable append-only');
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_exam_bank_events_no_delete
    BEFORE DELETE ON exam_bank_events
    BEGIN
        SELECT RAISE(ABORT, 'exam_bank_events is immutable append-only');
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
    """幂等建立本地题库 5 张表、索引与不可变触发器（空库可成功）。"""
    cur = conn.cursor()
    cur.execute(EXAM_QUESTIONS_DDL)
    _ensure_table_columns(cur, "exam_questions", EXAM_QUESTIONS_COLUMNS)

    cur.execute(EXAM_QUESTION_TAGS_DDL)
    _ensure_table_columns(cur, "exam_question_tags", EXAM_QUESTION_TAGS_COLUMNS)

    cur.execute(EXAM_PRACTICE_SESSIONS_DDL)
    _ensure_table_columns(
        cur, "exam_practice_sessions", EXAM_PRACTICE_SESSIONS_COLUMNS
    )

    cur.execute(EXAM_ATTEMPTS_DDL)
    _ensure_table_columns(cur, "exam_attempts", EXAM_ATTEMPTS_COLUMNS)

    cur.execute(EXAM_BANK_EVENTS_DDL)
    _ensure_table_columns(cur, "exam_bank_events", EXAM_BANK_EVENTS_COLUMNS)

    for sql in _EXAM_BANK_INDEXES:
        cur.execute(sql)
    for sql in _EXAM_BANK_TRIGGERS:
        cur.execute(sql)
    conn.commit()
