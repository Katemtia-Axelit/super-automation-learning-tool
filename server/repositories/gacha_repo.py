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

from typing import Any, Dict, List, Optional

from server.repositories import tags_repo

__all__ = [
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
    "insert_rejection_log",
    "list_eligible_tasks",
]


def get_all_tags_for_tasks(conn, task_ids: List[int]) -> Dict[int, List[str]]:
    """批量取任务标签（``{task_id: [tag_name, ...]}``）。"""
    return tags_repo.get_all_tags_for_tasks(conn, task_ids)


def get_task_tags(conn, task_id: int) -> List[str]:
    """取单个任务的标签名列表。"""
    return tags_repo.get_task_tags(conn, task_id)


def list_eligible_tasks(
    conn, now: str, *, ordered: bool = True
) -> List[Dict[str, Any]]:
    """查询当前可抽取的任务列表。"""
    order_clause = " ORDER BY priority DESC, id ASC" if ordered else ""
    rows = conn.execute(
        "SELECT * FROM tasks "
        "WHERE completed = 0 "
        "AND (next_available_at IS NULL OR next_available_at <= ?) "
        "AND (in_discard_pile = 0 OR in_discard_pile IS NULL) "
        f"AND is_unlocked = 1{order_clause}",
        (now,),
    ).fetchall()
    return [dict(row) for row in rows]


def insert_rejection_log(
    conn,
    task_id: int,
    reason: str,
    timestamp: str,
) -> None:
    """写入一条拒绝日志（``task_rejection_log``）。"""
    conn.execute(
        "INSERT INTO task_rejection_log (task_id, reason, timestamp) VALUES (?,?,?)",
        (task_id, reason, timestamp),
    )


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
