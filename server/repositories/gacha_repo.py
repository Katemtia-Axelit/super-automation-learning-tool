"""server.repositories.gacha_repo — 抽卡域的数据访问层。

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
    "get_all_tags_for_tasks",
    "get_task_tags",
    "increment_refusal_count",
    "insert_gacha_record",
    "insert_rejection_log",
]


# 标签读取的唯一 SQL owner 是 :mod:`server.repositories.tags_repo`。
# 本模块只保留同名薄转发（历史导入路径 ``gacha_repo.get_task_tags`` 仍可用），
# 绝不 import legacy 单体 ``server.backend_api``。

def get_all_tags_for_tasks(conn, task_ids: List[int]) -> Dict[int, List[str]]:
    """批量取任务标签（``{task_id: [tag_name, ...]}``）。"""
    return tags_repo.get_all_tags_for_tasks(conn, task_ids)


def get_task_tags(conn, task_id: int) -> List[str]:
    """取单个任务的标签名列表。"""
    return tags_repo.get_task_tags(conn, task_id)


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


def increment_refusal_count(conn, task_id: int) -> None:
    """把任务的 ``refusal_count`` 加 1。"""
    conn.execute(
        "UPDATE tasks SET refusal_count = refusal_count + 1 WHERE id = ?",
        (task_id,),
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
