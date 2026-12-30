"""server.schema.schedule — 本地可选日程提醒表（幂等、独立于既有日程表）。

设计原则：
- 不改动 ``server/schema/state.py`` 中既有表（``user_schedule`` /
  ``daily_schedules`` / ``activities``），确保既有用户数据完全不受影响；
- 提醒默认关闭（``enabled = 0``），仅在用户显式启用后写入偏好；
- 每次日程发生（``date + slot_id + start_time``）在
  ``schedule_reminder_deliveries`` 中以主键去重，避免重复打扰。
"""
from __future__ import annotations

#: 提醒设置表（单行配置，id 固定为 1）。
REMINDER_SETTINGS_TABLE = "schedule_reminder_settings"

#: 已投递提醒去重记录表（按 occurrence_key 唯一）。
REMINDER_DELIVERIES_TABLE = "schedule_reminder_deliveries"

#: 默认提前提醒分钟数。
DEFAULT_LEAD_MINUTES = 10

SCHEDULE_REMINDER_SETTINGS_DDL = """
CREATE TABLE IF NOT EXISTS schedule_reminder_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    enabled INTEGER NOT NULL DEFAULT 0,
    lead_minutes INTEGER NOT NULL DEFAULT 10,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
)
"""

SCHEDULE_REMINDER_DELIVERIES_DDL = """
CREATE TABLE IF NOT EXISTS schedule_reminder_deliveries (
    occurrence_key TEXT PRIMARY KEY,
    date TEXT NOT NULL,
    slot_id TEXT NOT NULL,
    start_time TEXT NOT NULL,
    activity TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'daily',
    delivered_at TEXT NOT NULL
)
"""


def ensure_reminder_schema(conn) -> None:
    """幂等创建本地日程提醒所需的两张表（不会写入开启状态）。"""
    cur = conn.cursor()
    cur.execute(SCHEDULE_REMINDER_SETTINGS_DDL)
    cur.execute(SCHEDULE_REMINDER_DELIVERIES_DDL)
    conn.commit()


__all__ = [
    "DEFAULT_LEAD_MINUTES",
    "REMINDER_DELIVERIES_TABLE",
    "REMINDER_SETTINGS_TABLE",
    "SCHEDULE_REMINDER_DELIVERIES_DDL",
    "SCHEDULE_REMINDER_SETTINGS_DDL",
    "ensure_reminder_schema",
]
