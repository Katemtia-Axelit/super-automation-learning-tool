"""server.services.schedule - schedule 域的业务编排。

拥有：
- ``SCHEDULE_SLOTS`` 常量（10 个时间槽，一天的模板）—— **唯一** 权威副本
- 参数校验（错误串由客户化测试锁定）
- 通过 :func:`server.repositories.db.service_transaction` 自持事务，
  数据访问委托给 :mod:`server.repositories.schedule_repo`

无 Flask 依赖（``today`` 由调用方传入），可被 CLI 或 Blueprint 复用。
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple


DEFAULT_REMINDER_LEAD_MINUTES = 10
MIN_REMINDER_LEAD_MINUTES = 0
MAX_REMINDER_LEAD_MINUTES = 180
ZERO_LEAD_GRACE_MINUTES = 5


# 10 个时间槽常量 — 一天的时间块模板
SCHEDULE_SLOTS: List[Dict[str, str]] = [
    {"slot_id": "am1", "name": "上午第一节", "start_time": "08:00", "end_time": "08:50"},
    {"slot_id": "am2", "name": "上午第二节", "start_time": "09:00", "end_time": "09:50"},
    {"slot_id": "am3", "name": "上午第三节", "start_time": "10:10", "end_time": "11:00"},
    {"slot_id": "am4", "name": "上午第四节", "start_time": "11:10", "end_time": "12:00"},
    {"slot_id": "noon", "name": "午休", "start_time": "12:00", "end_time": "14:00"},
    {"slot_id": "pm1", "name": "下午第一节", "start_time": "14:00", "end_time": "14:50"},
    {"slot_id": "pm2", "name": "下午第二节", "start_time": "15:00", "end_time": "15:50"},
    {"slot_id": "pm3", "name": "下午第三节", "start_time": "16:10", "end_time": "17:00"},
    {"slot_id": "pm4", "name": "下午第四节", "start_time": "17:10", "end_time": "18:00"},
    {"slot_id": "night", "name": "晚自习", "start_time": "19:00", "end_time": "21:30"},
]


def _today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


# ---------------------------------------------------------------------------
# 纯函数：校验（返回 error 串或 None）
# ---------------------------------------------------------------------------


def validate_weekly(day: Any, slot_id: Any) -> Optional[str]:
    if day is None or not slot_id:
        return "day_of_week and slot_id required"
    return None


def validate_daily(slot_id: Any) -> Optional[str]:
    if not slot_id:
        return "slot_id required"
    return None


def validate_activity_name(name: Any) -> Optional[str]:
    if not (name or "").strip():
        return "Activity name required"
    return None


# ---------------------------------------------------------------------------
# 自持事务的整体动作入口（Blueprint 只组装响应）
# ---------------------------------------------------------------------------


def get_weekly(conn) -> Dict[str, Any]:
    from server.repositories import schedule_repo

    return schedule_repo.get_weekly_schedule(conn)


def save_weekly_action(
    day: Any, slot_id: Any, activity: Any
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    error = validate_weekly(day, slot_id)
    if error:
        return None, error
    from server.repositories import schedule_repo
    from server.repositories.db import service_transaction

    with service_transaction() as conn:
        schedule_repo.save_weekly_entry(
            conn, day, slot_id, (activity or "").strip()
        )
    return {"saved": True}, None


def get_daily(conn, date_str: Optional[str]) -> List[Dict[str, Any]]:
    from server.repositories import schedule_repo

    return schedule_repo.get_daily_schedule(conn, date_str or _today())


def get_daily_schedule_read(conn, date_str: str) -> Dict[str, Any]:
    """M03 命名只读：返回某日日程与对应星期模板（含课程/固定日程，纯读）。"""
    from server.repositories import schedule_repo

    weekday = datetime.strptime(date_str, "%Y-%m-%d").weekday()
    daily_entries = schedule_repo.get_daily_schedule(conn, date_str)
    weekly_template = schedule_repo.list_weekly_by_day(conn, weekday)
    return {
        "date": date_str,
        "weekday": weekday,
        "daily_entries": daily_entries,
        "weekly_template": weekly_template,
    }


def get_cross_day_schedule_read(
    conn, start_date: str, end_date: str
) -> Dict[str, Any]:
    """M03 命名只读：返回跨日日程与每周模板（纯读）。"""
    from server.repositories import schedule_repo

    entries = schedule_repo.list_daily_schedules_range(conn, start_date, end_date)
    weekly_template = schedule_repo.get_weekly_schedule(conn)
    return {
        "start_date": start_date,
        "end_date": end_date,
        "entries": entries,
        "weekly_template": weekly_template,
    }


def save_daily_action(
    date_str: Optional[str], slot_id: Any, activity: Any, notes: Any
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    error = validate_daily(slot_id)
    if error:
        return None, error
    from server.repositories import schedule_repo
    from server.repositories.db import service_transaction

    with service_transaction() as conn:
        schedule_repo.save_daily_schedule(
            conn,
            date_str or _today(),
            slot_id,
            (activity or "").strip(),
            (notes or "").strip(),
        )
    return {"saved": True}, None


def list_activities(conn) -> List[Dict[str, Any]]:
    from server.repositories import schedule_repo

    return schedule_repo.list_activities(conn)


def add_activity_action(
    name: Any, activity_type: Any, duration_minutes: Any
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    error = validate_activity_name(name)
    if error:
        return None, error
    name = name.strip()
    activity_type = (activity_type or "custom").strip() or "custom"
    try:
        duration = int(duration_minutes if duration_minutes is not None else 30)
    except (TypeError, ValueError):
        duration = 30

    from server.repositories import schedule_repo
    from server.repositories.db import service_transaction

    with service_transaction() as conn:
        existing = schedule_repo.find_activity_by_name(conn, name)
        if existing:
            return ({
                "id": existing["id"],
                "name": existing["name"],
                "type": activity_type,
                "duration_minutes": duration,
                "added": False,
            }, None)
        new_id = schedule_repo.insert_activity(conn, name)
    return ({
        "id": new_id,
        "name": name,
        "type": activity_type,
        "duration_minutes": duration,
        "added": True,
    }, None)


def delete_activity_action(act_id: int) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    from server.repositories import schedule_repo
    from server.repositories.db import service_transaction

    with service_transaction() as conn:
        deleted = schedule_repo.delete_activity(conn, act_id)
    if not deleted:
        return None, "活动不存在"
    return {"deleted": act_id}, None


# ---------------------------------------------------------------------------
# 本地可选日程提醒（默认关闭、可配置提前量、按发生实例去重）
# ---------------------------------------------------------------------------


def _parse_now(now: Optional[Any]) -> datetime:
    if now is None or now == "":
        return datetime.now()
    if isinstance(now, datetime):
        return now
    if isinstance(now, str):
        text = now.strip()
        if text.endswith("Z"):
            text = text[:-1]
        dt = datetime.fromisoformat(text)
        return dt.replace(tzinfo=None)
    raise ValueError("Invalid now timestamp")


def _build_occurrence_key(date_str: str, slot_id: str, start_time: str) -> str:
    return f"{date_str}:{slot_id}:{start_time}"


def validate_reminder_settings(
    enabled: Any, lead_minutes: Any
) -> Tuple[Optional[bool], Optional[int], Optional[str]]:
    if not isinstance(enabled, bool):
        return None, None, "enabled must be a boolean"
    if isinstance(lead_minutes, bool) or not isinstance(lead_minutes, int):
        return None, None, "lead_minutes must be an integer"
    if lead_minutes < MIN_REMINDER_LEAD_MINUTES or lead_minutes > MAX_REMINDER_LEAD_MINUTES:
        return (
            None,
            None,
            f"lead_minutes must be between {MIN_REMINDER_LEAD_MINUTES} and {MAX_REMINDER_LEAD_MINUTES}",
        )
    return enabled, lead_minutes, None


def get_reminder_settings(conn) -> Dict[str, Any]:
    from server.repositories import schedule_repo

    return schedule_repo.get_reminder_settings(conn)


def save_reminder_settings_action(
    enabled: Any, lead_minutes: Any, now: Optional[Any] = None
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    valid_enabled, valid_lead, error = validate_reminder_settings(enabled, lead_minutes)
    if error:
        return None, error
    try:
        updated_at = _parse_now(now).isoformat(timespec="seconds")
    except ValueError as exc:
        return None, str(exc)

    from server.repositories import schedule_repo
    from server.repositories.db import service_transaction

    with service_transaction() as conn:
        saved = schedule_repo.save_reminder_settings(
            conn, valid_enabled, valid_lead, updated_at
        )
    return saved, None


def resolve_effective_day_entries(conn, date_str: str) -> List[Dict[str, Any]]:
    """Resolve effective schedule entries for ``date_str``.

    Precedence matches the existing schedule UI:
    - If a daily row exists for ``slot_id``, it wins (an empty daily activity
      suppresses the weekly entry for that day).
    - Otherwise fall back to the weekly entry for that weekday.
    """
    from server.repositories import schedule_repo

    weekday = datetime.strptime(date_str, "%Y-%m-%d").weekday()
    daily_rows = {
        row["slot_id"]: row for row in schedule_repo.get_daily_schedule(conn, date_str)
    }
    weekly_rows = {
        row["slot_id"]: row for row in schedule_repo.list_weekly_by_day(conn, weekday)
    }

    resolved: List[Dict[str, Any]] = []
    for slot in SCHEDULE_SLOTS:
        slot_id = slot["slot_id"]
        if slot_id in daily_rows:
            activity = (daily_rows[slot_id].get("activity") or "").strip()
            source = "daily"
        elif slot_id in weekly_rows:
            activity = (weekly_rows[slot_id].get("activity") or "").strip()
            source = "weekly"
        else:
            continue
        if not activity:
            continue
        resolved.append(
            {
                "date": date_str,
                "slot_id": slot_id,
                "slot_name": slot["name"],
                "start_time": slot["start_time"],
                "end_time": slot["end_time"],
                "activity": activity,
                "source": source,
            }
        )
    return resolved


def get_due_reminders(
    conn, now: Optional[Any] = None, *, mark_delivered: bool = True
) -> Dict[str, Any]:
    """Compute due local schedule reminders for ``now`` with per-occurrence dedup."""
    from server.repositories import schedule_repo

    current_dt = _parse_now(now)
    now_iso = current_dt.isoformat(timespec="seconds")
    settings = schedule_repo.get_reminder_settings(conn)
    lead_minutes = int(settings["lead_minutes"])

    if not settings["enabled"]:
        return {
            "enabled": False,
            "lead_minutes": lead_minutes,
            "now": now_iso,
            "reminders": [],
            "deduped_count": 0,
        }

    date_str = current_dt.strftime("%Y-%m-%d")
    entries = resolve_effective_day_entries(conn, date_str)
    delivered_keys = set(schedule_repo.list_delivered_occurrence_keys(conn, date_str))

    due_items: List[Dict[str, Any]] = []
    deduped_count = 0

    for entry in entries:
        slot_start = datetime.strptime(
            f"{date_str} {entry['start_time']}", "%Y-%m-%d %H:%M"
        )
        remind_at = slot_start - timedelta(minutes=lead_minutes)
        if lead_minutes == 0:
            window_end = slot_start + timedelta(minutes=ZERO_LEAD_GRACE_MINUTES)
        else:
            window_end = slot_start

        if not (remind_at <= current_dt < window_end):
            continue

        occurrence_key = _build_occurrence_key(
            date_str, entry["slot_id"], entry["start_time"]
        )
        if occurrence_key in delivered_keys:
            deduped_count += 1
            continue

        if mark_delivered:
            recorded = schedule_repo.record_reminder_delivery(
                conn,
                occurrence_key,
                date_str,
                entry["slot_id"],
                entry["start_time"],
                entry["activity"],
                entry["source"],
                now_iso,
            )
            if not recorded:
                deduped_count += 1
                continue
            delivered_keys.add(occurrence_key)

        due_items.append(
            {
                "occurrence_key": occurrence_key,
                "date": date_str,
                "slot_id": entry["slot_id"],
                "slot_name": entry["slot_name"],
                "start_time": entry["start_time"],
                "end_time": entry["end_time"],
                "activity": entry["activity"],
                "source": entry["source"],
                "remind_at": remind_at.isoformat(timespec="seconds"),
                "lead_minutes": lead_minutes,
            }
        )

    return {
        "enabled": True,
        "lead_minutes": lead_minutes,
        "now": now_iso,
        "reminders": due_items,
        "deduped_count": deduped_count,
    }


def check_due_reminders_action(
    now: Optional[Any] = None,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    from server.repositories.db import service_transaction

    try:
        with service_transaction() as conn:
            result = get_due_reminders(conn, now=now, mark_delivered=True)
    except ValueError as exc:
        return None, str(exc)
    return result, None


__all__ = [
    "DEFAULT_REMINDER_LEAD_MINUTES",
    "MAX_REMINDER_LEAD_MINUTES",
    "MIN_REMINDER_LEAD_MINUTES",
    "SCHEDULE_SLOTS",
    "ZERO_LEAD_GRACE_MINUTES",
    "add_activity_action",
    "check_due_reminders_action",
    "delete_activity_action",
    "get_cross_day_schedule_read",
    "get_daily",
    "get_daily_schedule_read",
    "get_due_reminders",
    "get_reminder_settings",
    "get_weekly",
    "list_activities",
    "resolve_effective_day_entries",
    "save_daily_action",
    "save_reminder_settings_action",
    "save_weekly_action",
    "validate_activity_name",
    "validate_daily",
    "validate_reminder_settings",
    "validate_weekly",
]
