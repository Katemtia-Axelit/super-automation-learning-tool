"""server.repositories.gacha_repo — 抽卡域的纯 SQL 数据访问层。

AR03-P2 / Stage 2 起的定位：**纯 SQL 数据访问层**。

* 所有函数 **接收显式 ``conn``**；
* **不** import Flask、**不** import legacy 单体、**不** 开连接；
* 事务边界由调用方 / Service 层决定。

表归属（Schema 权威在 ``server/schema/gacha.py``）：

====================  ====================================================
表                    说明
====================  ====================================================
``gacha_records``     抽卡 / 领卡记录
``task_rejection_log`` 任务拒绝原因日志
====================  ====================================================
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple

from server.repositories import tags_repo

__all__ = [
    "aggregate_outcome_categories",
    "count_accepted_issuance",
    "count_issuance_by_pool",
    "count_issuance_draws",
    "count_rejection_reasons_recent",
    "count_rejections",
    "get_all_tags_for_tasks",
    "get_task_tags",
    "hide_task_until",
    "increment_draw_count",
    "increment_refusal_count",
    "insert_gacha_record",
    "insert_m05_anomaly",
    "insert_m05_feedback",
    "insert_rejection_log",
    "list_eligible_tasks",
    "list_gacha_records_range",
    "list_m05_anomalies",
    "list_m05_feedback",
    "list_rejections_range",
    "query_recent_feedback_events",
    "query_recent_rejections",
]


def get_all_tags_for_tasks(conn, task_ids: List[int]) -> Dict[int, List[str]]:
    """批量取任务标签（``{task_id: [tag_name, ...]}``）。"""
    return tags_repo.get_all_tags_for_tasks(conn, task_ids)


def get_task_tags(conn, task_id: int) -> List[str]:
    """取单个任务的标签名列表。"""
    return tags_repo.get_task_tags(conn, task_id)


def _has_column(conn, table: str, column: str) -> bool:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return any(row[1] == column for row in rows)


def list_eligible_tasks(
    conn, now: str, *, ordered: bool = True
) -> List[Dict[str, Any]]:
    """查询当前可抽取的任务列表（排除已完成、弃牌、未解锁及已归档任务）。"""
    order_clause = " ORDER BY priority DESC, id ASC" if ordered else ""
    archived_clause = (
        "AND (is_archived = 0 OR is_archived IS NULL) "
        if _has_column(conn, "tasks", "is_archived")
        else ""
    )
    rows = conn.execute(
        "SELECT * FROM tasks "
        "WHERE completed = 0 "
        "AND (next_available_at IS NULL OR next_available_at <= ?) "
        "AND (in_discard_pile = 0 OR in_discard_pile IS NULL) "
        f"{archived_clause}"
        f"AND is_unlocked = 1{order_clause}",
        (now,),
    ).fetchall()
    return [dict(row) for row in rows]


def list_gacha_records_range(
    conn, start_date: str, end_date: str
) -> List[Dict[str, Any]]:
    """按日期范围查询抽卡发行与拒绝台账（纯读）。"""
    if not _table_exists(conn, "gacha_records"):
        return []
    rows = conn.execute(
        "SELECT id, timestamp, pool_name, available_time, task_id, accepted, refusal_reason "
        "FROM gacha_records "
        "WHERE substr(timestamp, 1, 10) BETWEEN ? AND ? "
        "ORDER BY timestamp ASC, id ASC",
        (start_date, end_date),
    ).fetchall()
    return [dict(r) for r in rows]


def list_rejections_range(
    conn, start_date: str, end_date: str
) -> List[Dict[str, Any]]:
    """按日期范围查询拒绝日志（纯读）。"""
    if not _table_exists(conn, "task_rejection_log"):
        return []
    rows = conn.execute(
        "SELECT id, task_id, reason, timestamp "
        "FROM task_rejection_log "
        "WHERE substr(timestamp, 1, 10) BETWEEN ? AND ? "
        "ORDER BY timestamp ASC, id ASC",
        (start_date, end_date),
    ).fetchall()
    return [dict(r) for r in rows]


def insert_rejection_log(
    conn,
    task_id: int,
    reason: str,
    timestamp: str,
) -> int:
    """写入一条拒绝日志（``task_rejection_log``）并返回行 id。"""
    cur = conn.execute(
        "INSERT INTO task_rejection_log (task_id, reason, timestamp) VALUES (?,?,?)",
        (task_id, reason, timestamp),
    )
    return int(cur.lastrowid)


def _table_exists(conn, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone()
    return row is not None


def insert_m05_anomaly(
    conn,
    *,
    anomaly_key: str,
    anomaly_type: str,
    severity: str,
    evidence_json: str,
    summary: str,
    created_at: str,
) -> Tuple[int, bool]:
    """幂等写入一条 M05 异常线索（``UNIQUE(anomaly_key)``）。

    返回 ``(row_id, inserted_new)``。
    """
    cur = conn.execute(
        "INSERT OR IGNORE INTO m05_anomaly_events "
        "(anomaly_key, anomaly_type, severity, evidence_json, summary, created_at) "
        "VALUES (?,?,?,?,?,?)",
        (anomaly_key, anomaly_type, severity, evidence_json, summary, created_at),
    )
    if cur.rowcount and cur.rowcount > 0:
        return int(cur.lastrowid), True
    existing = conn.execute(
        "SELECT id FROM m05_anomaly_events WHERE anomaly_key = ?",
        (anomaly_key,),
    ).fetchone()
    return (int(existing["id"]) if existing else 0), False


def list_m05_anomalies(
    conn, since: str, limit: int = 100
) -> List[Dict[str, Any]]:
    """查询 ``since`` 之后的 M05 异常线索（纯读）。"""
    if not _table_exists(conn, "m05_anomaly_events"):
        return []
    rows = conn.execute(
        "SELECT id, anomaly_key, anomaly_type, severity, evidence_json, "
        "summary, created_at FROM m05_anomaly_events "
        "WHERE created_at >= ? ORDER BY created_at DESC, id DESC LIMIT ?",
        (since, int(limit)),
    ).fetchall()
    return [dict(r) for r in rows]


def insert_m05_feedback(
    conn,
    *,
    event_id: Optional[int],
    task_id: int,
    event_type: str,
    selected_reason: str,
    reason_category: str,
    note: Optional[str],
    prompt_context_json: Optional[str],
    created_at: str,
) -> Tuple[int, bool]:
    """幂等写入一条 M05 显式反馈记录（``UNIQUE(event_id)``）。

    返回 ``(row_id, inserted_new)``。
    """
    cur = conn.execute(
        "INSERT OR IGNORE INTO m05_feedback_prompts "
        "(event_id, task_id, event_type, selected_reason, reason_category, "
        "note, prompt_context_json, created_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (
            event_id,
            task_id,
            event_type,
            selected_reason,
            reason_category,
            note,
            prompt_context_json,
            created_at,
        ),
    )
    if cur.rowcount and cur.rowcount > 0:
        return int(cur.lastrowid), True
    if event_id is not None:
        existing = conn.execute(
            "SELECT id FROM m05_feedback_prompts WHERE event_id = ?",
            (event_id,),
        ).fetchone()
        if existing:
            return int(existing["id"]), False
    return 0, False


def list_m05_feedback(
    conn, since: str, limit: int = 100
) -> List[Dict[str, Any]]:
    """查询 ``since`` 之后的 M05 显式反馈记录（纯读）。"""
    if not _table_exists(conn, "m05_feedback_prompts"):
        return []
    rows = conn.execute(
        "SELECT id, event_id, task_id, event_type, selected_reason, "
        "reason_category, note, prompt_context_json, created_at "
        "FROM m05_feedback_prompts "
        "WHERE created_at >= ? ORDER BY created_at DESC, id DESC LIMIT ?",
        (since, int(limit)),
    ).fetchall()
    return [dict(r) for r in rows]


def query_recent_rejections(
    conn, since: str, limit: int = 200
) -> List[Dict[str, Any]]:
    """查询近期换卡拒绝日志（JOIN ``tasks`` 取 ``category`` 与 ``name``，纯读）。"""
    if not _table_exists(conn, "task_rejection_log"):
        return []
    has_tasks = _table_exists(conn, "tasks")
    if has_tasks:
        rows = conn.execute(
            "SELECT r.id, r.task_id, r.reason, r.timestamp, "
            "t.category AS category, t.name AS task_name "
            "FROM task_rejection_log r "
            "LEFT JOIN tasks t ON t.id = r.task_id "
            "WHERE r.timestamp >= ? "
            "ORDER BY r.timestamp DESC, r.id DESC LIMIT ?",
            (since, int(limit)),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT id, task_id, reason, timestamp, "
            "NULL AS category, NULL AS task_name "
            "FROM task_rejection_log WHERE timestamp >= ? "
            "ORDER BY timestamp DESC, id DESC LIMIT ?",
            (since, int(limit)),
        ).fetchall()
    return [dict(r) for r in rows]


def query_recent_feedback_events(
    conn, since: str, limit: int = 200
) -> List[Dict[str, Any]]:
    """查询近期 ``task_feedback_events``（纯读）。"""
    if not _table_exists(conn, "task_feedback_events"):
        return []
    has_tasks = _table_exists(conn, "tasks")
    if has_tasks:
        rows = conn.execute(
            "SELECT f.id, f.task_id, f.event_type, f.reason_category, "
            "f.reason_detail, f.note, f.completion_status, f.created_at, "
            "t.category AS category, t.name AS task_name "
            "FROM task_feedback_events f "
            "LEFT JOIN tasks t ON t.id = f.task_id "
            "WHERE f.created_at >= ? "
            "ORDER BY f.created_at DESC, f.id DESC LIMIT ?",
            (since, int(limit)),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT id, task_id, event_type, reason_category, "
            "reason_detail, note, completion_status, created_at, "
            "NULL AS category, NULL AS task_name "
            "FROM task_feedback_events WHERE created_at >= ? "
            "ORDER BY created_at DESC, id DESC LIMIT ?",
            (since, int(limit)),
        ).fetchall()
    return [dict(r) for r in rows]


def increment_refusal_count(
    conn, task_id: int, timestamp: Optional[str] = None
) -> None:
    """把任务的 ``refusal_count`` 安全加 1（NULL 视为 0）并更新 ``updated_at``。"""
    if timestamp is not None:
        conn.execute(
            "UPDATE tasks SET refusal_count = COALESCE(refusal_count, 0) + 1, "
            "updated_at = ? WHERE id = ?",
            (timestamp, task_id),
        )
    else:
        conn.execute(
            "UPDATE tasks SET refusal_count = COALESCE(refusal_count, 0) + 1, "
            "updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (task_id,),
        )


def increment_draw_count(conn, task_id: int, timestamp: str) -> None:
    """安全递增任务 ``draw_count_today`` 并记录 ``last_drawn_at`` / ``updated_at``。"""
    conn.execute(
        "UPDATE tasks SET draw_count_today = COALESCE(draw_count_today, 0) + 1, "
        "last_drawn_at = ?, updated_at = ? WHERE id = ?",
        (timestamp, timestamp, task_id),
    )


def hide_task_until(conn, task_id: int, until: str, timestamp: str) -> None:
    """临时隐藏被替换的任务到次日零点（不动完成字段）。"""
    conn.execute(
        "UPDATE tasks SET in_discard_pile = 1, next_available_at = ?, "
        "updated_at = ? WHERE id = ?",
        (until, timestamp, task_id),
    )


def insert_gacha_record(
    conn,
    timestamp: str,
    pool_name: str,
    available_time: int,
    task_id: Optional[int],
    accepted: bool,
    refusal_reason: Optional[str] = None,
) -> None:
    """写入一条抽卡记录（``gacha_records``）。

    注意：**不写** ``rarity`` 列 —— 生产实库没有该列。
    """
    conn.execute(
        "INSERT INTO gacha_records "
        "(timestamp, pool_name, available_time, task_id, accepted, refusal_reason) "
        "VALUES (?,?,?,?,?,?)",
        (timestamp, pool_name, available_time, task_id, accepted, refusal_reason),
    )


def count_issuance_draws(conn) -> int:
    """统计发行行总数（排除 ``refusal_reason IS NOT NULL`` 的拒绝行）。"""
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM gacha_records WHERE refusal_reason IS NULL"
    ).fetchone()
    return int(row["n"])


def count_accepted_issuance(conn) -> int:
    """统计已接受的发行行数。"""
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM gacha_records "
        "WHERE refusal_reason IS NULL AND accepted = 1"
    ).fetchone()
    return int(row["n"])


def count_issuance_by_pool(conn) -> List[Dict[str, Any]]:
    """按卡池统计发行次数（排除拒绝行）。"""
    rows = conn.execute(
        "SELECT pool_name, COUNT(*) AS cnt FROM gacha_records "
        "WHERE refusal_reason IS NULL GROUP BY pool_name ORDER BY cnt DESC"
    ).fetchall()
    return [dict(r) for r in rows]


def count_rejections(conn) -> int:
    """统计拒绝日志总数（``task_rejection_log``）。"""
    row = conn.execute("SELECT COUNT(*) AS n FROM task_rejection_log").fetchone()
    return int(row["n"])


def count_rejection_reasons_recent(conn, days: int = 30) -> List[Dict[str, Any]]:
    """统计近 ``days`` 天的拒绝原因分布。"""
    rows = conn.execute(
        "SELECT reason, COUNT(*) AS cnt FROM task_rejection_log "
        "WHERE timestamp >= date('now', ?) GROUP BY reason ORDER BY cnt DESC",
        (f"-{int(days)} days",),
    ).fetchall()
    return [dict(r) for r in rows]


_OUTCOME_COMPLETED_TYPES = frozenset({"finish_on_time", "finish_early"})
_OUTCOME_INTERRUPTED_TYPES = frozenset({"abandon_task", "timer_timeout_unfinished"})
_EXPLICIT_OUTCOME_CATEGORIES = frozenset({"study", "entertainment"})
_TRUSTED_OUTCOME_SOURCES = frozenset({"free_card_end"})


def _parse_json_object(raw: Any) -> Optional[Dict[str, Any]]:
    """Parse a JSON object string safely; return None for missing/malformed/non-dict."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _parse_positive_int(value: Any) -> Optional[int]:
    """Return strictly positive int (reject bool/float/non-positive)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and value.isdigit():
        parsed = int(value)
        return parsed if parsed > 0 else None
    return None


def _extract_trusted_source(payload: Any) -> Optional[str]:
    """Validate versioned outcome payload source."""
    if not isinstance(payload, dict):
        return None
    version = payload.get("schema_version")
    if isinstance(version, bool) or version != 1:
        return None
    source = payload.get("source")
    if isinstance(source, str) and source in _TRUSTED_OUTCOME_SOURCES:
        return source
    return None


def _extract_explicit_outcome_category(payload: Any) -> Optional[str]:
    """Extract validated explicit 'study' or 'entertainment' category."""
    if _extract_trusted_source(payload) is None:
        return None
    category = payload.get("category")
    if isinstance(category, str) and category in _EXPLICIT_OUTCOME_CATEGORIES:
        return category
    return None


def _extract_session_id(note_obj: Optional[Dict[str, Any]]) -> Optional[int]:
    """Extract session_id from note JSON or deterministic timer-abandon event_id."""
    if not isinstance(note_obj, dict):
        return None
    sid = _parse_positive_int(note_obj.get("session_id"))
    if sid is not None:
        return sid
    event_id = note_obj.get("event_id")
    if isinstance(event_id, str) and event_id.startswith("timer-abandon-"):
        return _parse_positive_int(event_id[len("timer-abandon-"):])
    return None


def aggregate_outcome_categories(conn) -> Dict[str, Dict[str, int]]:
    """Aggregate actual completed/interrupted outcomes by explicit category.

    Reads only ``task_feedback_events`` and ``timer_sessions`` (no schema
    mutations). Validates ``schema_version == 1``, ``source``, and explicit
    ``category`` (``study`` | ``entertainment``); deduplicates by
    session/event identity; ignores issuance/acceptance/skip events and
    malformed payloads; never infers entertainment from non-study categories.
    """
    counts: Dict[str, Dict[str, int]] = {
        "study": {"completed": 0, "interrupted": 0, "total": 0},
        "entertainment": {"completed": 0, "interrupted": 0, "total": 0},
        "unclassified": {"completed": 0, "interrupted": 0, "total": 0},
    }
    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name IN ('task_feedback_events', 'timer_sessions')"
        ).fetchall()
    }

    session_categories: Dict[int, Optional[str]] = {}
    session_valid_sources = set()
    if "timer_sessions" in tables:
        timer_rows = conn.execute(
            "SELECT id, reason FROM timer_sessions "
            "WHERE status = 'ended' AND result = 'abandoned' ORDER BY id ASC"
        ).fetchall()
        for row in timer_rows:
            sid = _parse_positive_int(row["id"])
            if sid is None:
                continue
            reason_obj = _parse_json_object(row["reason"])
            if _extract_trusted_source(reason_obj) is not None:
                session_valid_sources.add(sid)
            session_categories[sid] = _extract_explicit_outcome_category(reason_obj)

    seen_keys = set()

    def _record(bucket: str, kind: str, dedup_key: Tuple[Any, ...]) -> None:
        if dedup_key in seen_keys:
            return
        seen_keys.add(dedup_key)
        counts[bucket][kind] += 1
        counts[bucket]["total"] += 1

    if "task_feedback_events" in tables:
        fb_rows = conn.execute(
            "SELECT id, event_type, note FROM task_feedback_events ORDER BY id ASC"
        ).fetchall()
        for row in fb_rows:
            event_type = row["event_type"]
            if event_type in _OUTCOME_COMPLETED_TYPES:
                kind = "completed"
            elif event_type in _OUTCOME_INTERRUPTED_TYPES:
                kind = "interrupted"
            else:
                continue

            note_obj = _parse_json_object(row["note"])
            sid = _extract_session_id(note_obj)
            event_id = (
                note_obj.get("event_id").strip()
                if isinstance(note_obj, dict)
                and isinstance(note_obj.get("event_id"), str)
                and note_obj.get("event_id").strip()
                else None
            )

            category = _extract_explicit_outcome_category(note_obj)
            if category is None and kind == "interrupted" and sid is not None:
                note_source = (
                    note_obj.get("source") if isinstance(note_obj, dict) else None
                )
                if note_source in (None, "timer_outcome") and sid in session_categories:
                    category = session_categories[sid]

            bucket = (
                category if category in _EXPLICIT_OUTCOME_CATEGORIES else "unclassified"
            )
            if sid is not None:
                dedup_key: Tuple[Any, ...] = ("session", kind, sid)
            elif event_id is not None:
                dedup_key = ("event_id", kind, event_id)
            else:
                dedup_key = ("feedback_row", kind, int(row["id"]))
            _record(bucket, kind, dedup_key)

    for sid in sorted(session_valid_sources):
        cat = session_categories.get(sid)
        bucket = cat if cat in _EXPLICIT_OUTCOME_CATEGORIES else "unclassified"
        _record(bucket, "interrupted", ("session", "interrupted", sid))

    return counts
