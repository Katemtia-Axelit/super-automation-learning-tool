"""server.services.records — M03 记录域、不可变更正链与低耦合命名只读编排。

职责：
1. 维护集中表 ``records`` 的 append-only 写入与线性更正链（``supersedes_id`` +
   ``chain_id`` + ``provenance_*``），绝不原地更新或删除历史行；
2. 显式隔离目标贡献状态（``planned`` / ``self_reported`` / ``confirmed``），
   禁止把计划或自报混入已确认统计；
3. 组合 schedule/course、sleep、water/activity、timer/task 行为的低耦合
   按日与跨日命名只读视图；
4. 提供 Litorbit 薄读取与薄命令分发。
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Sequence, Tuple

from server.repositories import record_repo
from server.repositories.db import service_transaction

__all__ = [
    "CONTRIBUTION_STATUSES",
    "LITORBIT_COMMANDS",
    "LITORBIT_READ_SCOPES",
    "VALID_RECORD_TYPES",
    "append_record",
    "append_record_action",
    "correct_record",
    "correct_record_action",
    "execute_litorbit_command",
    "execute_litorbit_command_action",
    "execute_litorbit_read",
    "execute_litorbit_read_action",
    "get_cross_day_summary",
    "get_cross_day_summary_action",
    "get_daily_summary",
    "get_daily_summary_action",
    "get_record",
    "get_record_action",
    "get_record_chain",
    "get_record_chain_action",
    "query_records",
    "query_records_action",
    "read_behavior",
    "read_behavior_action",
    "read_goal_contributions",
    "read_goal_contributions_action",
    "read_schedule_course",
    "read_schedule_course_action",
    "read_sleep",
    "read_sleep_action",
    "read_water_activity",
    "read_water_activity_action",
]

VALID_RECORD_TYPES: Tuple[str, ...] = (
    "schedule",
    "course",
    "sleep",
    "water",
    "activity",
    "timer_behavior",
    "task_behavior",
    "goal_contribution",
    "note",
)

CONTRIBUTION_STATUSES: Tuple[str, ...] = (
    "planned",
    "self_reported",
    "confirmed",
)

LITORBIT_READ_SCOPES: Tuple[str, ...] = (
    "daily",
    "range",
    "schedule_course",
    "sleep",
    "water_activity",
    "behavior",
    "goal_contributions",
    "records",
    "chain",
)

LITORBIT_COMMANDS: Tuple[str, ...] = (
    "append_record",
    "correct_record",
    "archive_task",
)

_FORBIDDEN_VAULT_COMMANDS = frozenset({
    "save_note",
    "write_note",
    "write_vault",
    "save_knowledge",
})

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_TIMER_EVIDENCE_REF_RE = re.compile(r"^timer_session:([1-9]\d*)$")
CONFIRMED_GOAL_EVIDENCE_SOURCES = frozenset({"timer_session", "timer_sync"})
_MINUTE_UNITS = frozenset({"min", "minutes"})
MAX_RANGE_DAYS = 366


def _normalize_unit(unit: Optional[str]) -> str:
    if not isinstance(unit, str):
        return "unitless"
    cleaned = unit.strip().lower()
    if not cleaned:
        return "unitless"
    if cleaned in _MINUTE_UNITS:
        return "minutes"
    return cleaned


def _verify_confirmed_goal_evidence(
    conn,
    *,
    record_date: Optional[str],
    task_id: Optional[int],
    numeric_value: Any,
    unit: Optional[str],
    provenance_source: Optional[str],
    provenance_ref: Optional[str],
    exclude_chain_id: Optional[str] = None,
    check_duplicate: bool = True,
) -> Tuple[bool, Optional[str], Optional[str], int]:
    """Verify confirmed goal contribution against real completed timer_sessions evidence.

    Returns ``(ok, canonical_ref, error_message, http_status)``.
    """
    if provenance_source not in CONFIRMED_GOAL_EVIDENCE_SOURCES:
        return (
            False,
            None,
            "Confirmed goal_contribution requires a verifiable evidence source (timer_session/timer_sync)",
            400,
        )
    if not isinstance(provenance_ref, str) or not provenance_ref.strip():
        return (
            False,
            None,
            "Confirmed goal_contribution requires provenance_ref (timer_session:<id>)",
            400,
        )
    match = _TIMER_EVIDENCE_REF_RE.match(provenance_ref.strip())
    if not match:
        return (
            False,
            None,
            "Unsupported provenance_ref for confirmed goal_contribution; expected timer_session:<id>",
            400,
        )
    session_id = int(match.group(1))
    canonical_ref = f"timer_session:{session_id}"

    if isinstance(task_id, bool) or not isinstance(task_id, int) or task_id <= 0:
        return (
            False,
            None,
            "Confirmed goal_contribution requires task_id matching the timer session",
            400,
        )
    if _normalize_unit(unit) != "minutes":
        return (
            False,
            None,
            "Confirmed timer_session goal_contribution unit must be minutes or min",
            400,
        )
    if isinstance(numeric_value, bool) or not isinstance(numeric_value, (int, float)):
        return (
            False,
            None,
            "Confirmed goal_contribution requires a finite numeric_value",
            400,
        )
    claimed_val = float(numeric_value)
    if not math.isfinite(claimed_val):
        return (
            False,
            None,
            "Confirmed goal_contribution requires a finite numeric_value",
            400,
        )

    if not _table_exists(conn, "timer_sessions"):
        return False, None, "Timer evidence table is unavailable", 400

    from server.repositories import timer_repo

    session = timer_repo.get_session(conn, session_id)
    if session is None:
        return False, None, f"Evidence timer session not found: {canonical_ref}", 400
    if session.get("status") != "ended" or session.get("result") != "completed":
        return (
            False,
            None,
            f"Evidence timer session is not completed: {canonical_ref}",
            400,
        )
    session_task_id = session.get("task_id")
    if session_task_id is None or int(session_task_id) != task_id:
        return (
            False,
            None,
            f"Evidence timer session task_id does not match: {canonical_ref}",
            400,
        )
    session_date = str(session.get("ended_at") or session.get("started_at") or "")[:10]
    if not session_date or session_date != record_date:
        return (
            False,
            None,
            f"Evidence timer session date ({session_date or 'missing'}) does not match record_date ({record_date})",
            400,
        )
    actual_minutes = session.get("actual_minutes")
    if (
        isinstance(actual_minutes, bool)
        or not isinstance(actual_minutes, (int, float))
        or not math.isfinite(float(actual_minutes))
        or float(actual_minutes) < 0
    ):
        return (
            False,
            None,
            f"Evidence timer session missing valid actual_minutes: {canonical_ref}",
            400,
        )
    if abs(claimed_val - float(actual_minutes)) > 1e-6:
        return (
            False,
            None,
            f"Claimed numeric_value ({claimed_val}) does not match session actual_minutes ({float(actual_minutes)})",
            400,
        )

    if check_duplicate:
        existing = record_repo.find_effective_by_evidence_ref(
            conn,
            record_type="goal_contribution",
            contribution_status="confirmed",
            provenance_ref=canonical_ref,
            exclude_chain_id=exclude_chain_id,
        )
        if existing is not None:
            return (
                False,
                None,
                f"Evidence reference already credited by record {existing['id']}: {canonical_ref}",
                409,
            )

    return True, canonical_ref, None, 200


# ---------------------------------------------------------------------------
# 内部校验与格式化工具
# ---------------------------------------------------------------------------

def _today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _table_exists(conn, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone()
    return row is not None


def _validate_date(value: Any, *, field_name: str = "date") -> Tuple[Optional[str], Optional[str]]:
    if not isinstance(value, str) or not _DATE_RE.match(value.strip()):
        return None, f"Invalid {field_name}; expected YYYY-MM-DD"
    text = value.strip()
    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        return None, f"Invalid {field_name}; calendar date does not exist"
    return text, None


def _resolve_window(
    *,
    date_str: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """解析单日或跨日时间窗 ``(start_date, end_date, error)``。"""
    if start_date is not None or end_date is not None:
        if not start_date or not end_date:
            return None, None, "Both start_date and end_date are required"
        s_date, err = _validate_date(start_date, field_name="start_date")
        if err:
            return None, None, err
        e_date, err = _validate_date(end_date, field_name="end_date")
        if err:
            return None, None, err
        assert s_date is not None and e_date is not None
        s_dt = datetime.strptime(s_date, "%Y-%m-%d")
        e_dt = datetime.strptime(e_date, "%Y-%m-%d")
        if s_dt > e_dt:
            return None, None, "start_date must be <= end_date"
        if (e_dt - s_dt).days + 1 > MAX_RANGE_DAYS:
            return None, None, f"Date range exceeds {MAX_RANGE_DAYS} days"
        return s_date, e_date, None

    target = date_str if date_str is not None else _today_str()
    valid, err = _validate_date(target, field_name="date")
    if err:
        return None, None, err
    return valid, valid, None


def _clean_short_text(
    value: Any,
    *,
    field_name: str,
    required: bool = False,
    max_len: int = 128,
) -> Tuple[Optional[str], Optional[str]]:
    if value is None:
        if required:
            return None, f"{field_name} is required"
        return None, None
    if not isinstance(value, str):
        return None, f"{field_name} must be a string"
    if _CONTROL_CHARS.search(value):
        return None, f"{field_name} contains invalid control characters"
    cleaned = value.strip()
    if required and not cleaned:
        return None, f"{field_name} is required"
    if len(cleaned) > max_len:
        return None, f"{field_name} exceeds max length ({max_len})"
    return (cleaned or None), None


def _validate_numeric(value: Any) -> Tuple[Optional[float], Optional[str]]:
    if value is None:
        return None, None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None, "numeric_value must be a finite number"
    num = float(value)
    if not math.isfinite(num):
        return None, "numeric_value must be a finite number"
    return num, None


def _validate_task_id(value: Any) -> Tuple[Optional[int], Optional[str]]:
    if value is None:
        return None, None
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None, "task_id must be a positive integer"
    return value, None


def _format_record(row: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(row)
    raw_payload = out.get("payload_json")
    if isinstance(raw_payload, str):
        try:
            parsed = json.loads(raw_payload or "{}")
            out["payload"] = parsed if isinstance(parsed, dict) else {}
        except (TypeError, ValueError):
            out["payload"] = {}
    elif isinstance(raw_payload, dict):
        out["payload"] = dict(raw_payload)
    else:
        out["payload"] = {}
    out["is_superseded"] = out.get("superseded_by_id") is not None
    return out


# ---------------------------------------------------------------------------
# Append-only 写入与不可变更正链
# ---------------------------------------------------------------------------

def append_record(
    conn, payload: Dict[str, Any]
) -> Tuple[Optional[Dict[str, Any]], Optional[str], int]:
    """追加一条不可变记录并附带完整溯源（绝不覆写既有行）。"""
    if not isinstance(payload, dict):
        return None, "Invalid JSON object", 400

    record_type = payload.get("record_type")
    if not isinstance(record_type, str) or record_type not in VALID_RECORD_TYPES:
        return None, "Invalid or missing record_type", 400

    status = payload.get("contribution_status", "self_reported")
    if not isinstance(status, str) or status not in CONTRIBUTION_STATUSES:
        return None, "contribution_status must be planned, self_reported, or confirmed", 400

    raw_date = payload.get("record_date") or _today_str()
    record_date, err = _validate_date(raw_date, field_name="record_date")
    if err:
        return None, err, 400

    provenance_source, err = _clean_short_text(
        payload.get("provenance_source"),
        field_name="provenance_source",
        required=True,
        max_len=64,
    )
    if err:
        return None, err, 400

    provenance_actor, err = _clean_short_text(
        payload.get("provenance_actor"),
        field_name="provenance_actor",
        required=True,
        max_len=128,
    )
    if err:
        return None, err, 400

    provenance_ref, err = _clean_short_text(
        payload.get("provenance_ref"),
        field_name="provenance_ref",
        required=False,
        max_len=256,
    )
    if err:
        return None, err, 400

    subject_key, err = _clean_short_text(
        payload.get("subject_key"),
        field_name="subject_key",
        required=False,
        max_len=128,
    )
    if err:
        return None, err, 400

    unit, err = _clean_short_text(
        payload.get("unit"),
        field_name="unit",
        required=False,
        max_len=32,
    )
    if err:
        return None, err, 400

    task_id, err = _validate_task_id(payload.get("task_id"))
    if err:
        return None, err, 400

    numeric_value, err = _validate_numeric(payload.get("numeric_value"))
    if err:
        return None, err, 400

    if record_type == "goal_contribution" and status == "confirmed":
        ok, canonical_ref, ev_err, ev_status = _verify_confirmed_goal_evidence(
            conn,
            record_date=record_date,
            task_id=task_id,
            numeric_value=numeric_value,
            unit=unit,
            provenance_source=provenance_source,
            provenance_ref=provenance_ref,
            check_duplicate=True,
        )
        if not ok:
            return None, ev_err, ev_status
        provenance_ref = canonical_ref

    extra_payload = payload.get("payload")
    if extra_payload is None:
        extra_payload = {}
    if not isinstance(extra_payload, dict):
        return None, "payload must be a JSON object", 400
    payload_json = json.dumps(extra_payload, ensure_ascii=False, sort_keys=True)
    if len(payload_json) > 16000:
        return None, "payload too large", 400

    recorded_at = payload.get("recorded_at")
    if recorded_at is None:
        recorded_at_str = datetime.now().isoformat()
    elif isinstance(recorded_at, str) and recorded_at.strip():
        recorded_at_str = recorded_at.strip()
    else:
        return None, "recorded_at must be a non-empty ISO timestamp", 400

    uid = uuid.uuid4().hex
    assert record_date is not None and provenance_source is not None and provenance_actor is not None
    row_id = record_repo.insert_record(
        conn,
        record_uid=uid,
        chain_id=uid,
        supersedes_id=None,
        record_date=record_date,
        record_type=record_type,
        contribution_status=status,
        subject_key=subject_key,
        task_id=task_id,
        numeric_value=numeric_value,
        unit=unit,
        payload_json=payload_json,
        provenance_source=provenance_source,
        provenance_actor=provenance_actor,
        provenance_ref=provenance_ref,
        correction_reason=None,
        recorded_at=recorded_at_str,
    )
    created = record_repo.get_record(conn, row_id)
    assert created is not None
    created["superseded_by_id"] = None
    return _format_record(created), None, 201


def correct_record(
    conn, target_record_id: int, payload: Dict[str, Any]
) -> Tuple[Optional[Dict[str, Any]], Optional[str], int]:
    """追加不可变更正记录：保留原行与全部历史，严格线性链防止分叉。"""
    if not isinstance(payload, dict):
        return None, "Invalid JSON object", 400
    if isinstance(target_record_id, bool) or not isinstance(target_record_id, int) or target_record_id <= 0:
        return None, "Invalid record_id", 400

    target = record_repo.get_record(conn, target_record_id)
    if target is None:
        return None, "Record not found", 404

    successor = record_repo.get_successor(conn, target_record_id)
    if successor is not None:
        return None, "Record already superseded; correct the latest record in the chain", 409

    correction_reason, err = _clean_short_text(
        payload.get("correction_reason"),
        field_name="correction_reason",
        required=True,
        max_len=500,
    )
    if err:
        return None, err, 400

    provenance_source, err = _clean_short_text(
        payload.get("provenance_source"),
        field_name="provenance_source",
        required=True,
        max_len=64,
    )
    if err:
        return None, err, 400

    provenance_actor, err = _clean_short_text(
        payload.get("provenance_actor"),
        field_name="provenance_actor",
        required=True,
        max_len=128,
    )
    if err:
        return None, err, 400

    provenance_ref, err = _clean_short_text(
        payload.get("provenance_ref"),
        field_name="provenance_ref",
        required=False,
        max_len=256,
    )
    if err:
        return None, err, 400

    record_type = payload.get("record_type", target["record_type"])
    if not isinstance(record_type, str) or record_type not in VALID_RECORD_TYPES:
        return None, "Invalid record_type", 400

    status = payload.get("contribution_status", target["contribution_status"])
    if not isinstance(status, str) or status not in CONTRIBUTION_STATUSES:
        return None, "contribution_status must be planned, self_reported, or confirmed", 400

    raw_date = payload.get("record_date", target["record_date"])
    record_date, err = _validate_date(raw_date, field_name="record_date")
    if err:
        return None, err, 400

    if "subject_key" in payload:
        subject_key, err = _clean_short_text(
            payload.get("subject_key"), field_name="subject_key", required=False, max_len=128
        )
        if err:
            return None, err, 400
    else:
        subject_key = target.get("subject_key")

    if "unit" in payload:
        unit, err = _clean_short_text(
            payload.get("unit"), field_name="unit", required=False, max_len=32
        )
        if err:
            return None, err, 400
    else:
        unit = target.get("unit")

    if "task_id" in payload:
        task_id, err = _validate_task_id(payload.get("task_id"))
        if err:
            return None, err, 400
    else:
        task_id = target.get("task_id")

    if "numeric_value" in payload:
        numeric_value, err = _validate_numeric(payload.get("numeric_value"))
        if err:
            return None, err, 400
    else:
        numeric_value = target.get("numeric_value")

    if record_type == "goal_contribution" and status == "confirmed":
        ok, canonical_ref, ev_err, ev_status = _verify_confirmed_goal_evidence(
            conn,
            record_date=record_date,
            task_id=task_id,
            numeric_value=numeric_value,
            unit=unit,
            provenance_source=provenance_source,
            provenance_ref=provenance_ref,
            exclude_chain_id=target["chain_id"],
            check_duplicate=True,
        )
        if not ok:
            return None, ev_err, ev_status
        provenance_ref = canonical_ref

    if "payload" in payload:
        extra_payload = payload.get("payload")
        if extra_payload is None:
            extra_payload = {}
        if not isinstance(extra_payload, dict):
            return None, "payload must be a JSON object", 400
        payload_json = json.dumps(extra_payload, ensure_ascii=False, sort_keys=True)
    else:
        payload_json = target.get("payload_json") or "{}"

    recorded_at = payload.get("recorded_at")
    if recorded_at is None:
        recorded_at_str = datetime.now().isoformat()
    elif isinstance(recorded_at, str) and recorded_at.strip():
        recorded_at_str = recorded_at.strip()
    else:
        return None, "recorded_at must be a non-empty ISO timestamp", 400

    assert record_date is not None and provenance_source is not None and provenance_actor is not None
    try:
        row_id = record_repo.insert_record(
            conn,
            record_uid=uuid.uuid4().hex,
            chain_id=target["chain_id"],
            supersedes_id=target_record_id,
            record_date=record_date,
            record_type=record_type,
            contribution_status=status,
            subject_key=subject_key,
            task_id=task_id,
            numeric_value=numeric_value,
            unit=unit,
            payload_json=payload_json,
            provenance_source=provenance_source,
            provenance_actor=provenance_actor,
            provenance_ref=provenance_ref,
            correction_reason=correction_reason,
            recorded_at=recorded_at_str,
        )
    except sqlite3.IntegrityError:
        return None, "Record already superseded; correct the latest record in the chain", 409

    created = record_repo.get_record(conn, row_id)
    assert created is not None
    created["superseded_by_id"] = None
    return _format_record(created), None, 201


# ---------------------------------------------------------------------------
# 单条与更正链只读查询
# ---------------------------------------------------------------------------

def get_record(conn, record_id: int) -> Optional[Dict[str, Any]]:
    row = record_repo.get_record(conn, record_id)
    if row is None:
        return None
    successor = record_repo.get_successor(conn, record_id)
    row["superseded_by_id"] = successor["id"] if successor else None
    return _format_record(row)


def get_record_chain(conn, record_id: int) -> Optional[Dict[str, Any]]:
    """返回完整不可变更正链（按时间顺序 root → latest）及溯源摘要。"""
    anchor = record_repo.get_record(conn, record_id)
    if anchor is None:
        return None
    raw_chain = record_repo.list_chain(conn, anchor["chain_id"])
    next_by_prev: Dict[int, int] = {}
    for item in raw_chain:
        sup = item.get("supersedes_id")
        if sup is not None:
            next_by_prev[int(sup)] = int(item["id"])

    formatted: List[Dict[str, Any]] = []
    for item in raw_chain:
        enriched = dict(item)
        enriched["superseded_by_id"] = next_by_prev.get(int(item["id"]))
        formatted.append(_format_record(enriched))

    effective = formatted[-1] if formatted else None
    return {
        "chain_id": anchor["chain_id"],
        "queried_record_id": record_id,
        "length": len(formatted),
        "effective_record": effective,
        "chain": formatted,
    }


def query_records(
    conn,
    *,
    date_str: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    record_type: Optional[str] = None,
    contribution_status: Optional[str] = None,
    subject_key: Optional[str] = None,
    include_superseded: bool = False,
    limit: int = 500,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    if date_str is not None or start_date is not None or end_date is not None:
        s_date, e_date, err = _resolve_window(
            date_str=date_str, start_date=start_date, end_date=end_date
        )
        if err:
            return None, err
    else:
        s_date, e_date = None, None

    if record_type is not None and record_type not in VALID_RECORD_TYPES:
        return None, "Invalid record_type"
    if contribution_status is not None and contribution_status not in CONTRIBUTION_STATUSES:
        return None, "Invalid contribution_status"

    rows = record_repo.list_records(
        conn,
        start_date=s_date,
        end_date=e_date,
        record_type=record_type,
        contribution_status=contribution_status,
        subject_key=subject_key,
        include_superseded=include_superseded,
        limit=limit,
    )
    items = [_format_record(r) for r in rows]
    return {
        "start_date": s_date,
        "end_date": e_date,
        "include_superseded": bool(include_superseded),
        "count": len(items),
        "items": items,
    }, None


# ---------------------------------------------------------------------------
# 低耦合命名只读（Schedule/Course, Sleep, Water/Activity, Behavior, Goals）
# ---------------------------------------------------------------------------

def _empty_contribution_buckets() -> Dict[str, Dict[str, Any]]:
    return {
        status: {
            "count": 0,
            "total_value": 0.0,
            "totals_by_unit": {},
            "has_mixed_units": False,
            "items": [],
        }
        for status in CONTRIBUTION_STATUSES
    }


def _finalize_bucket_totals(bucket: Dict[str, Any]) -> None:
    totals = bucket["totals_by_unit"]
    if not totals:
        bucket["total_value"] = 0.0
        bucket["has_mixed_units"] = False
    elif len(totals) == 1:
        bucket["total_value"] = next(iter(totals.values()))
        bucket["has_mixed_units"] = False
    else:
        bucket["total_value"] = None
        bucket["has_mixed_units"] = True


def _aggregate_contributions(
    items: List[Dict[str, Any]], *, conn=None
) -> Dict[str, Any]:
    """严格按 planned / self_reported / confirmed 分桶，按单位独立汇总，且校验 confirmed 证据。"""
    buckets = _empty_contribution_buckets()
    by_goal: Dict[str, Dict[str, Dict[str, Any]]] = {}
    seen_confirmed_refs = set()
    duplicate_evidence_count = 0
    reclassified_unverified_count = 0

    for raw_item in items:
        item = dict(raw_item)
        status = item.get("contribution_status")
        if status not in buckets:
            continue

        if status == "confirmed" and conn is not None:
            ok, canonical_ref, ev_err, _ev_status = _verify_confirmed_goal_evidence(
                conn,
                record_date=item.get("record_date"),
                task_id=item.get("task_id"),
                numeric_value=item.get("numeric_value"),
                unit=item.get("unit"),
                provenance_source=item.get("provenance_source"),
                provenance_ref=item.get("provenance_ref"),
                check_duplicate=False,
            )
            if not ok:
                item["claimed_contribution_status"] = "confirmed"
                item["evidence_verified"] = False
                item["classification_reason"] = ev_err
                status = "self_reported"
                reclassified_unverified_count += 1
            elif canonical_ref in seen_confirmed_refs:
                item["evidence_verified"] = True
                item["duplicate_evidence"] = True
                duplicate_evidence_count += 1
                continue
            else:
                seen_confirmed_refs.add(canonical_ref)
                item["evidence_verified"] = True

        val = item.get("numeric_value")
        num = float(val) if isinstance(val, (int, float)) and not isinstance(val, bool) else 0.0
        unit_key = _normalize_unit(item.get("unit"))

        bucket = buckets[status]
        bucket["count"] += 1
        bucket["totals_by_unit"][unit_key] = round(
            bucket["totals_by_unit"].get(unit_key, 0.0) + num, 4
        )
        bucket["items"].append(item)

        goal_key = item.get("subject_key") or "unspecified"
        if goal_key not in by_goal:
            by_goal[goal_key] = {
                s: {
                    "count": 0,
                    "total_value": 0.0,
                    "totals_by_unit": {},
                    "has_mixed_units": False,
                }
                for s in CONTRIBUTION_STATUSES
            }
        goal_bucket = by_goal[goal_key][status]
        goal_bucket["count"] += 1
        goal_bucket["totals_by_unit"][unit_key] = round(
            goal_bucket["totals_by_unit"].get(unit_key, 0.0) + num, 4
        )

    for s in CONTRIBUTION_STATUSES:
        _finalize_bucket_totals(buckets[s])
    for goal_buckets in by_goal.values():
        for s in CONTRIBUTION_STATUSES:
            _finalize_bucket_totals(goal_buckets[s])

    return {
        "planned": buckets["planned"],
        "self_reported": buckets["self_reported"],
        "confirmed": buckets["confirmed"],
        "by_goal": by_goal,
        "duplicate_evidence_count": duplicate_evidence_count,
        "reclassified_unverified_count": reclassified_unverified_count,
    }


def read_schedule_course(
    conn,
    *,
    date_str: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    include_superseded: bool = False,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    from server.services import schedule as schedule_service

    s_date, e_date, err = _resolve_window(
        date_str=date_str, start_date=start_date, end_date=end_date
    )
    if err or s_date is None or e_date is None:
        return None, err

    schedule_data: Dict[str, Any]
    if _table_exists(conn, "daily_schedules") and _table_exists(conn, "user_schedule"):
        if s_date == e_date:
            schedule_data = schedule_service.get_daily_schedule_read(conn, s_date)
        else:
            schedule_data = schedule_service.get_cross_day_schedule_read(conn, s_date, e_date)
    else:
        schedule_data = {"start_date": s_date, "end_date": e_date, "entries": []}

    records_items = [
        _format_record(r)
        for r in record_repo.list_records(
            conn,
            start_date=s_date,
            end_date=e_date,
            record_types=("schedule", "course"),
            include_superseded=include_superseded,
        )
    ]
    return {
        "start_date": s_date,
        "end_date": e_date,
        "schedule": schedule_data,
        "records": records_items,
    }, None


def read_sleep(
    conn,
    *,
    date_str: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    include_superseded: bool = False,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    from server.services import state as state_service

    s_date, e_date, err = _resolve_window(
        date_str=date_str, start_date=start_date, end_date=end_date
    )
    if err or s_date is None or e_date is None:
        return None, err

    if _table_exists(conn, "daily_user_state"):
        if s_date == e_date:
            state_sleep = state_service.get_daily_sleep_read(conn, s_date)
        else:
            state_sleep = state_service.get_cross_day_sleep_read(conn, s_date, e_date)
    else:
        state_sleep = {"start_date": s_date, "end_date": e_date, "items": []}

    records_items = [
        _format_record(r)
        for r in record_repo.list_records(
            conn,
            start_date=s_date,
            end_date=e_date,
            record_type="sleep",
            include_superseded=include_superseded,
        )
    ]
    return {
        "start_date": s_date,
        "end_date": e_date,
        "state_sleep": state_sleep,
        "records": records_items,
    }, None


def read_water_activity(
    conn,
    *,
    date_str: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    include_superseded: bool = False,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    from server.repositories import schedule_repo

    s_date, e_date, err = _resolve_window(
        date_str=date_str, start_date=start_date, end_date=end_date
    )
    if err or s_date is None or e_date is None:
        return None, err

    water_items = [
        _format_record(r)
        for r in record_repo.list_records(
            conn,
            start_date=s_date,
            end_date=e_date,
            record_type="water",
            include_superseded=include_superseded,
        )
    ]
    activity_items = [
        _format_record(r)
        for r in record_repo.list_records(
            conn,
            start_date=s_date,
            end_date=e_date,
            record_type="activity",
            include_superseded=include_superseded,
        )
    ]
    water_totals = {
        s: round(
            sum(
                float(item["numeric_value"])
                for item in water_items
                if item.get("contribution_status") == s
                and isinstance(item.get("numeric_value"), (int, float))
                and not isinstance(item.get("numeric_value"), bool)
            ),
            4,
        )
        for s in CONTRIBUTION_STATUSES
    }
    catalog = (
        schedule_repo.list_activities(conn)
        if _table_exists(conn, "activities")
        else []
    )
    return {
        "start_date": s_date,
        "end_date": e_date,
        "water": {
            "count": len(water_items),
            "totals_by_status": water_totals,
            "items": water_items,
        },
        "activity": {
            "count": len(activity_items),
            "items": activity_items,
            "catalog": catalog,
        },
    }, None


def read_behavior(
    conn,
    *,
    date_str: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    include_superseded: bool = False,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    from server.services import tasks as tasks_service
    from server.services import timer as timer_service

    s_date, e_date, err = _resolve_window(
        date_str=date_str, start_date=start_date, end_date=end_date
    )
    if err or s_date is None or e_date is None:
        return None, err

    if _table_exists(conn, "timer_sessions"):
        if s_date == e_date:
            timer_data = timer_service.get_daily_timer_behavior(conn, s_date)
        else:
            timer_data = timer_service.get_cross_day_timer_behavior(conn, s_date, e_date)
    else:
        timer_data = {"start_date": s_date, "end_date": e_date, "session_count": 0, "sessions": []}

    if _table_exists(conn, "tasks"):
        task_data = tasks_service.get_task_behavior_read(
            conn, start_date=s_date, end_date=e_date
        )
    else:
        task_data = {"start_date": s_date, "end_date": e_date, "tasks_touched": 0}

    behavior_records = [
        _format_record(r)
        for r in record_repo.list_records(
            conn,
            start_date=s_date,
            end_date=e_date,
            record_types=("timer_behavior", "task_behavior"),
            include_superseded=include_superseded,
        )
    ]
    return {
        "start_date": s_date,
        "end_date": e_date,
        "timer": timer_data,
        "task": task_data,
        "records": behavior_records,
    }, None


def read_goal_contributions(
    conn,
    *,
    date_str: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    include_superseded: bool = False,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    s_date, e_date, err = _resolve_window(
        date_str=date_str, start_date=start_date, end_date=end_date
    )
    if err or s_date is None or e_date is None:
        return None, err

    items = [
        _format_record(r)
        for r in record_repo.list_records(
            conn,
            start_date=s_date,
            end_date=e_date,
            record_type="goal_contribution",
            include_superseded=include_superseded,
        )
    ]
    aggregated = _aggregate_contributions(items, conn=conn)
    aggregated["start_date"] = s_date
    aggregated["end_date"] = e_date
    aggregated["superseded_count"] = record_repo.count_superseded(
        conn, start_date=s_date, end_date=e_date, record_type="goal_contribution"
    )
    return aggregated, None


def get_daily_summary(
    conn, date_str: Optional[str] = None, *, include_superseded: bool = False
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """M03 按日聚合命名只读视图。"""
    s_date, _, err = _resolve_window(date_str=date_str)
    if err or s_date is None:
        return None, err

    sched, err = read_schedule_course(
        conn, date_str=s_date, include_superseded=include_superseded
    )
    if err:
        return None, err
    slp, err = read_sleep(
        conn, date_str=s_date, include_superseded=include_superseded
    )
    if err:
        return None, err
    wa, err = read_water_activity(
        conn, date_str=s_date, include_superseded=include_superseded
    )
    if err:
        return None, err
    beh, err = read_behavior(
        conn, date_str=s_date, include_superseded=include_superseded
    )
    if err:
        return None, err
    goals, err = read_goal_contributions(
        conn, date_str=s_date, include_superseded=include_superseded
    )
    if err:
        return None, err

    effective_rows = [
        _format_record(r)
        for r in record_repo.list_records(
            conn, start_date=s_date, end_date=s_date, include_superseded=False
        )
    ]
    return {
        "date": s_date,
        "schedule_course": sched,
        "sleep": slp,
        "water_activity": wa,
        "behavior": beh,
        "goal_contributions": goals,
        "provenance_summary": {
            "effective_record_count": len(effective_rows),
            "superseded_record_count": record_repo.count_superseded(
                conn, start_date=s_date, end_date=s_date
            ),
            "sources": sorted({r["provenance_source"] for r in effective_rows}),
        },
    }, None


def get_cross_day_summary(
    conn,
    start_date: str,
    end_date: str,
    *,
    include_superseded: bool = False,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """M03 跨日聚合命名只读视图。"""
    s_date, e_date, err = _resolve_window(start_date=start_date, end_date=end_date)
    if err or s_date is None or e_date is None:
        return None, err

    sched, err = read_schedule_course(
        conn, start_date=s_date, end_date=e_date, include_superseded=include_superseded
    )
    if err:
        return None, err
    slp, err = read_sleep(
        conn, start_date=s_date, end_date=e_date, include_superseded=include_superseded
    )
    if err:
        return None, err
    wa, err = read_water_activity(
        conn, start_date=s_date, end_date=e_date, include_superseded=include_superseded
    )
    if err:
        return None, err
    beh, err = read_behavior(
        conn, start_date=s_date, end_date=e_date, include_superseded=include_superseded
    )
    if err:
        return None, err
    goals, err = read_goal_contributions(
        conn, start_date=s_date, end_date=e_date, include_superseded=include_superseded
    )
    if err:
        return None, err

    s_dt = datetime.strptime(s_date, "%Y-%m-%d")
    e_dt = datetime.strptime(e_date, "%Y-%m-%d")
    day_count = (e_dt - s_dt).days + 1

    all_effective = [
        _format_record(r)
        for r in record_repo.list_records(
            conn, start_date=s_date, end_date=e_date, include_superseded=False
        )
    ]
    by_day_records: Dict[str, List[Dict[str, Any]]] = {}
    for rec in all_effective:
        by_day_records.setdefault(rec["record_date"], []).append(rec)

    daily_breakdown: List[Dict[str, Any]] = []
    for offset in range(day_count):
        cur_date = (s_dt + timedelta(days=offset)).strftime("%Y-%m-%d")
        day_recs = by_day_records.get(cur_date, [])
        day_goals = [r for r in day_recs if r["record_type"] == "goal_contribution"]
        day_goal_agg = _aggregate_contributions(day_goals, conn=conn)
        daily_breakdown.append(
            {
                "date": cur_date,
                "record_count": len(day_recs),
                "goal_contributions": {
                    s: {
                        "count": day_goal_agg[s]["count"],
                        "total_value": day_goal_agg[s]["total_value"],
                        "totals_by_unit": day_goal_agg[s]["totals_by_unit"],
                        "has_mixed_units": day_goal_agg[s]["has_mixed_units"],
                    }
                    for s in CONTRIBUTION_STATUSES
                },
            }
        )

    return {
        "start_date": s_date,
        "end_date": e_date,
        "day_count": day_count,
        "schedule_course": sched,
        "sleep": slp,
        "water_activity": wa,
        "behavior": beh,
        "goal_contributions": goals,
        "daily_breakdown": daily_breakdown,
        "provenance_summary": {
            "effective_record_count": len(all_effective),
            "superseded_record_count": record_repo.count_superseded(
                conn, start_date=s_date, end_date=e_date
            ),
            "sources": sorted({r["provenance_source"] for r in all_effective}),
        },
    }, None


# ---------------------------------------------------------------------------
# Thin Litorbit Reads & Commands
# ---------------------------------------------------------------------------

def execute_litorbit_read(
    conn, params: Dict[str, Any]
) -> Tuple[Optional[Dict[str, Any]], Optional[str], int]:
    """Litorbit 薄只读分发：复用 M03 命名只读接口。"""
    scope = (params.get("scope") or "daily").strip()
    if scope not in LITORBIT_READ_SCOPES:
        return None, f"Unsupported Litorbit read scope: {scope}", 400

    date_str = params.get("date")
    start_date = params.get("start_date")
    end_date = params.get("end_date")
    include_superseded = str(params.get("include_superseded", "false")).lower() == "true"

    if scope == "daily":
        payload, err = get_daily_summary(
            conn, date_str, include_superseded=include_superseded
        )
    elif scope == "range":
        if not start_date or not end_date:
            return None, "Both start_date and end_date are required", 400
        payload, err = get_cross_day_summary(
            conn, start_date, end_date, include_superseded=include_superseded
        )
    elif scope == "schedule_course":
        payload, err = read_schedule_course(
            conn,
            date_str=date_str,
            start_date=start_date,
            end_date=end_date,
            include_superseded=include_superseded,
        )
    elif scope == "sleep":
        payload, err = read_sleep(
            conn,
            date_str=date_str,
            start_date=start_date,
            end_date=end_date,
            include_superseded=include_superseded,
        )
    elif scope == "water_activity":
        payload, err = read_water_activity(
            conn,
            date_str=date_str,
            start_date=start_date,
            end_date=end_date,
            include_superseded=include_superseded,
        )
    elif scope == "behavior":
        payload, err = read_behavior(
            conn,
            date_str=date_str,
            start_date=start_date,
            end_date=end_date,
            include_superseded=include_superseded,
        )
    elif scope == "goal_contributions":
        payload, err = read_goal_contributions(
            conn,
            date_str=date_str,
            start_date=start_date,
            end_date=end_date,
            include_superseded=include_superseded,
        )
    elif scope == "records":
        payload, err = query_records(
            conn,
            date_str=date_str,
            start_date=start_date,
            end_date=end_date,
            record_type=params.get("record_type"),
            contribution_status=params.get("contribution_status"),
            subject_key=params.get("subject_key"),
            include_superseded=include_superseded,
        )
    else:  # chain
        raw_id = params.get("record_id")
        try:
            rid = int(raw_id)
        except (TypeError, ValueError):
            return None, "Valid record_id is required", 400
        chain = get_record_chain(conn, rid)
        if chain is None:
            return None, "Record not found", 404
        return {"scope": scope, "data": chain}, None, 200

    if err is not None:
        return None, err, 400
    return {"scope": scope, "data": payload}, None, 200


def execute_litorbit_command(
    conn, payload: Dict[str, Any]
) -> Tuple[Optional[Dict[str, Any]], Optional[str], int]:
    """Litorbit 薄命令分发：严格拒绝 Vault 写入（403），委托各域服务。"""
    if not isinstance(payload, dict):
        return None, "Invalid JSON object", 400
    command = payload.get("command")
    if not isinstance(command, str) or not command.strip():
        return None, "command is required", 400
    cmd = command.strip()

    if cmd in _FORBIDDEN_VAULT_COMMANDS:
        return None, "AI knowledge-base writes are disabled", 403
    if cmd not in LITORBIT_COMMANDS:
        return None, f"Unsupported Litorbit command: {cmd}", 400

    args = payload.get("args")
    if args is None:
        args = {}
    if not isinstance(args, dict):
        return None, "args must be a JSON object", 400

    if cmd == "append_record":
        enriched = dict(args)
        enriched.setdefault("provenance_source", "litorbit")
        enriched.setdefault("provenance_actor", payload.get("actor") or "litorbit")
        created, err, status = append_record(conn, enriched)
        if err is not None:
            return None, err, status
        return {"command": cmd, "result": created}, None, status

    if cmd == "correct_record":
        target_id = args.get("record_id") or args.get("target_record_id")
        if isinstance(target_id, bool) or not isinstance(target_id, int) or target_id <= 0:
            return None, "Valid record_id is required", 400
        enriched = dict(args)
        enriched.setdefault("provenance_source", "litorbit")
        enriched.setdefault("provenance_actor", payload.get("actor") or "litorbit")
        corrected, err, status = correct_record(conn, target_id, enriched)
        if err is not None:
            return None, err, status
        return {"command": cmd, "result": corrected}, None, status

    # archive_task
    from server.services import tasks as tasks_service

    task_id = args.get("task_id")
    if isinstance(task_id, bool) or not isinstance(task_id, int) or task_id <= 0:
        return None, "Valid task_id is required", 400
    outcome, res, err = tasks_service.archive_task(
        conn, task_id, reason=args.get("reason")
    )
    if outcome == "not_found":
        return None, "Task not found", 404
    if err is not None:
        return None, err, 400
    return {"command": cmd, "result": res}, None, 200


# ---------------------------------------------------------------------------
# 自持事务入口（供 Blueprint 与 Agent 调用）
# ---------------------------------------------------------------------------

def append_record_action(
    payload: Dict[str, Any],
) -> Tuple[Optional[Dict[str, Any]], Optional[str], int]:
    with service_transaction() as conn:
        return append_record(conn, payload)


def correct_record_action(
    target_record_id: int, payload: Dict[str, Any]
) -> Tuple[Optional[Dict[str, Any]], Optional[str], int]:
    with service_transaction() as conn:
        return correct_record(conn, target_record_id, payload)


def get_record_action(record_id: int) -> Optional[Dict[str, Any]]:
    with service_transaction(commit=False) as conn:
        return get_record(conn, record_id)


def get_record_chain_action(record_id: int) -> Optional[Dict[str, Any]]:
    with service_transaction(commit=False) as conn:
        return get_record_chain(conn, record_id)


def query_records_action(**kwargs: Any) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    with service_transaction(commit=False) as conn:
        return query_records(conn, **kwargs)


def read_schedule_course_action(
    **kwargs: Any,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    with service_transaction(commit=False) as conn:
        return read_schedule_course(conn, **kwargs)


def read_sleep_action(**kwargs: Any) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    with service_transaction(commit=False) as conn:
        return read_sleep(conn, **kwargs)


def read_water_activity_action(
    **kwargs: Any,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    with service_transaction(commit=False) as conn:
        return read_water_activity(conn, **kwargs)


def read_behavior_action(**kwargs: Any) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    with service_transaction(commit=False) as conn:
        return read_behavior(conn, **kwargs)


def read_goal_contributions_action(
    **kwargs: Any,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    with service_transaction(commit=False) as conn:
        return read_goal_contributions(conn, **kwargs)


def get_daily_summary_action(
    date_str: Optional[str] = None, *, include_superseded: bool = False
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    with service_transaction(commit=False) as conn:
        return get_daily_summary(
            conn, date_str, include_superseded=include_superseded
        )


def get_cross_day_summary_action(
    start_date: str, end_date: str, *, include_superseded: bool = False
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    with service_transaction(commit=False) as conn:
        return get_cross_day_summary(
            conn, start_date, end_date, include_superseded=include_superseded
        )


def execute_litorbit_read_action(
    params: Dict[str, Any],
) -> Tuple[Optional[Dict[str, Any]], Optional[str], int]:
    with service_transaction(commit=False) as conn:
        return execute_litorbit_read(conn, params)


def execute_litorbit_command_action(
    payload: Dict[str, Any],
) -> Tuple[Optional[Dict[str, Any]], Optional[str], int]:
    with service_transaction() as conn:
        return execute_litorbit_command(conn, payload)
