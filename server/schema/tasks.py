"""server.schema.tasks — task tables + dependency schema + indexes.

**唯一 Schema 权威**（AR03-SCHEMA-G01 / Issue #58 + #62）。

本模块拥有 4 张集中表：

==============  ==========================================================
表              说明
==============  ==========================================================
``tasks``       任务主表
``tags``        标签字典
``task_tags``   任务↔标签多对多
``task_dependencies``  前置依赖（与 ``tasks.prerequisite_ids`` 双轨）
==============  ==========================================================

列集合口径（开放问题 Q1 的裁决）
--------------------------------
``tasks`` 的列集合取 **归档基线列 ∪ 生产实库增量列**：

* 基线列来自 **已归档的桌面端模型**（``_archive`` 下的
  ``models/database.py`` 的 ``_init_tables()``，20 列）；
* 增量列来自生产实库（``docs/STRUCTURE_MAP_2026-08-04_auto.md`` §2.3）
  与 ``server/backend_api.py`` 的 INSERT / UPDATE 列表
  （``repeat_type`` / ``task_profile`` / ``parent_task_id`` / ``group_id`` /
  ``last_completed_at`` / ``next_available_at`` / ``last_drawn_at`` /
  ``draw_count_today`` / ``min_push_time`` / ``in_discard_pile`` /
  ``completed_count`` / ``difficulty`` / ``linked_note_path`` 等）。

**硬约束**：只允许 ``CREATE TABLE IF NOT EXISTS`` 与
``ALTER TABLE ... ADD COLUMN``（幂等增量）。
**禁止** ``DROP`` / 重建表 / 改列类型 —— 既有行与既有列必须逐条保留
（门禁 C8 的数据保全契约）。

``gacha_records.rarity`` **不建**：生产实库无该列，且 ``server/`` 的 INSERT
不写它（与 ``_archive`` 的 DDL 差异，取实库口径）。
"""

from __future__ import annotations

import sqlite3
from typing import List, Optional, Sequence, Tuple

__all__ = [
    "TAGS_COLUMNS",
    "TASKS_COLUMNS",
    "TASK_DEPENDENCIES_COLUMNS",
    "TASK_TAGS_COLUMNS",
    "ensure_indexes",
    "ensure_schema",
]


#: ``tasks`` 的权威 DDL（基线列 + 生产实库增量列的并集）。
TASKS_DDL = """
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    task_type TEXT DEFAULT 'other',
    description TEXT,
    estimated_time INTEGER,
    preferred_time TEXT,
    deadline TEXT,
    resistance TEXT,
    energy_required TEXT,
    rarity TEXT DEFAULT 'common',
    priority INTEGER DEFAULT 5,
    success_rate REAL DEFAULT 0.0,
    refusal_count INTEGER DEFAULT 0,
    is_daily BOOLEAN DEFAULT 0,
    completed BOOLEAN DEFAULT 0,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
    prerequisite_ids TEXT DEFAULT '[]',
    is_unlocked INTEGER DEFAULT 1,
    task_profile TEXT DEFAULT 'deadline_flexible',
    parent_task_id INTEGER,
    group_id TEXT,
    repeat_type TEXT DEFAULT 'none',
    last_completed_at TEXT,
    next_available_at TEXT,
    in_discard_pile INTEGER DEFAULT 0,
    completed_count INTEGER DEFAULT 0,
    difficulty TEXT,
    draw_count_today INTEGER DEFAULT 0,
    last_drawn_at TEXT,
    min_push_time TEXT DEFAULT '20:00',
    linked_note_path TEXT,
    is_archived INTEGER DEFAULT 0,
    archived_at TEXT,
    archive_reason TEXT
)
"""

#: ``tasks`` 的幂等补列清单（列名, 类型, 默认值）。
#: 覆盖「最小 ``tasks`` 表」（只有 ``id/name/category``）与旧实库两种情形。
TASKS_COLUMNS: Tuple[Tuple[str, str, Optional[str]], ...] = (
    ("task_type", "TEXT", "'other'"),
    ("description", "TEXT", None),
    ("estimated_time", "INTEGER", None),
    ("preferred_time", "TEXT", None),
    ("deadline", "TEXT", None),
    ("resistance", "TEXT", None),
    ("energy_required", "TEXT", None),
    ("rarity", "TEXT", "'common'"),
    ("priority", "INTEGER", "5"),
    ("success_rate", "REAL", "0.0"),
    ("refusal_count", "INTEGER", "0"),
    ("is_daily", "BOOLEAN", "0"),
    ("completed", "BOOLEAN", "0"),
    ("created_at", "TEXT", "CURRENT_TIMESTAMP"),
    ("updated_at", "TEXT", "CURRENT_TIMESTAMP"),
    ("prerequisite_ids", "TEXT", "'[]'"),
    ("is_unlocked", "INTEGER", "1"),
    ("task_profile", "TEXT", "'deadline_flexible'"),
    ("parent_task_id", "INTEGER", None),
    ("group_id", "TEXT", None),
    ("repeat_type", "TEXT", "'none'"),
    ("last_completed_at", "TEXT", None),
    ("next_available_at", "TEXT", None),
    ("in_discard_pile", "INTEGER", "0"),
    ("completed_count", "INTEGER", "0"),
    ("difficulty", "TEXT", None),
    ("draw_count_today", "INTEGER", "0"),
    ("last_drawn_at", "TEXT", None),
    ("min_push_time", "TEXT", "'20:00'"),
    ("linked_note_path", "TEXT", None),
    ("is_archived", "INTEGER", "0"),
    ("archived_at", "TEXT", None),
    ("archive_reason", "TEXT", None),
)

#: ``tags`` 的权威 DDL。
TAGS_DDL = """
CREATE TABLE IF NOT EXISTS tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE
)
"""

#: ``tags`` 的幂等补列清单。
TAGS_COLUMNS: Tuple[Tuple[str, str, Optional[str]], ...] = (
    ("name", "TEXT", None),
)

#: ``task_tags`` 的权威 DDL。
TASK_TAGS_DDL = """
CREATE TABLE IF NOT EXISTS task_tags (
    task_id INTEGER NOT NULL,
    tag_id INTEGER NOT NULL,
    PRIMARY KEY (task_id, tag_id),
    FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE,
    FOREIGN KEY (tag_id) REFERENCES tags(id) ON DELETE CASCADE
)
"""

#: ``task_tags`` 的幂等补列清单。
TASK_TAGS_COLUMNS: Tuple[Tuple[str, str, Optional[str]], ...] = (
    ("task_id", "INTEGER", None),
    ("tag_id", "INTEGER", None),
)

#: ``task_dependencies`` 的权威 DDL。
TASK_DEPENDENCIES_DDL = """
CREATE TABLE IF NOT EXISTS task_dependencies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    depends_on_task_id INTEGER NOT NULL,
    FOREIGN KEY (task_id) REFERENCES tasks(id),
    FOREIGN KEY (depends_on_task_id) REFERENCES tasks(id)
)
"""

#: ``task_dependencies`` 的幂等补列清单。
TASK_DEPENDENCIES_COLUMNS: Tuple[Tuple[str, str, Optional[str]], ...] = (
    ("task_id", "INTEGER", None),
    ("depends_on_task_id", "INTEGER", None),
)


def _ensure_table_columns(
    cur,
    table: str,
    columns: Sequence[Tuple[str, str, Optional[str]]],
) -> None:
    """幂等补列（仅在列缺失时 ``ADD COLUMN``）。

    ``sqlite3.OperationalError`` 一律吞掉：列已存在时 SQLite 报
    "duplicate column name"，这正是幂等场景下的预期结果。
    """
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
    """幂等建立任务域的 4 张表并补齐列（空库可成功）。"""
    cur = conn.cursor()
    cur.execute(TASKS_DDL)
    _ensure_table_columns(cur, "tasks", TASKS_COLUMNS)
    cur.execute(TAGS_DDL)
    _ensure_table_columns(cur, "tags", TAGS_COLUMNS)
    cur.execute(TASK_TAGS_DDL)
    _ensure_table_columns(cur, "task_tags", TASK_TAGS_COLUMNS)
    cur.execute(TASK_DEPENDENCIES_DDL)
    _ensure_table_columns(cur, "task_dependencies", TASK_DEPENDENCIES_COLUMNS)
    conn.commit()


def ensure_indexes(conn) -> None:
    """Idempotent index creation.

    Direct migration of `backend_api.ensure_indexes(conn)`. Kept in the
    same module because every index here is on `tasks` / `task_dependencies`
    / `task_tags`.

    Note: the connection's ``row_factory`` is **not** assumed to be
    ``sqlite3.Row`` —— the index name is read positionally so that this
    works with the default tuple rows too.

    ``ensure_schema(conn)`` is called first so that the indexed tables and
    columns exist. Index creation is an **optimization**; a missing column
    must never abort the migration — such an index is simply skipped.
    """
    ensure_schema(conn)
    cur = conn.cursor()
    cur.execute(
        "SELECT name FROM sqlite_master WHERE type='index' AND name LIKE 'idx_auto_%'"
    )
    existing = {row[0] for row in cur.fetchall()}
    indexes = {
        'idx_auto_tasks_category': 'CREATE INDEX idx_auto_tasks_category ON tasks(category)',
        'idx_auto_tasks_completed': 'CREATE INDEX idx_auto_tasks_completed ON tasks(completed)',
        'idx_auto_tasks_unlocked': 'CREATE INDEX idx_auto_tasks_unlocked ON tasks(is_unlocked)',
        'idx_auto_tasks_discard': 'CREATE INDEX idx_auto_tasks_discard ON tasks(in_discard_pile)',
        'idx_auto_tasks_archived': 'CREATE INDEX idx_auto_tasks_archived ON tasks(is_archived)',
        'idx_auto_tasks_deadline': 'CREATE INDEX idx_auto_tasks_deadline ON tasks(deadline)',
        'idx_auto_td_task': 'CREATE INDEX idx_auto_td_task ON task_dependencies(task_id)',
        'idx_auto_td_depends': 'CREATE INDEX idx_auto_td_depends ON task_dependencies(depends_on_task_id)',
        'idx_auto_tt_tag': 'CREATE INDEX idx_auto_tt_tag ON task_tags(tag_id)',
    }
    created = 0
    for name, sql in indexes.items():
        if name in existing:
            continue
        try:
            cur.execute(sql)
            created += 1
        except sqlite3.OperationalError:
            # 目标表或列不存在（例如只建了 ``tasks`` 的最小表）——
            # 索引是优化，不是契约，跳过即可。
            continue
    if created:
        conn.commit()
        print(f"[INDEX] Created {created} new indexes")
