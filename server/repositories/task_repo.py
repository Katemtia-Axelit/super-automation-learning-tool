"""server.repositories.task_repo — 任务域的 **SQL 层**。

AR03-ROUTE-G03 / Issue #59-b
-----------------------------
本模块是任务域的 **显式 ``conn`` SQL 层**，供 :mod:`server.services.tasks`
与 :mod:`server.services.discard` 调用：

* 所有函数 **接收显式 ``conn``**（调用方管理连接与事务生命周期）；
* **不** import Flask、**不** import legacy 单体、**不** 开连接；
* 业务规则（解锁判定、循环依赖检测、周期语义）在
  :mod:`server.services.tasks` 与 :mod:`server.services.discard`。

契约保持
--------
SQL 与语义与迁移前 **逐条等价**：

* ``compute_is_unlocked`` → :func:`all_prereqs_completed`
  （前置全部 ``completed=1`` 才解锁；缺前置视为已满足）；
* ``chain_unlock`` → :func:`unlock_dependents`
  （**递归**级联解锁下游，返回被解锁任务的 **名字** 列表）；
* ``detect_cycle`` → :func:`detect_cycle`
  （返回 ``[task_id, prereq_id]`` 形状的环路径，与 legacy 一致）；
* ``_task_blocked_message`` → :func:`blocked_message`
  （文案逐字保留）。
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Sequence, Tuple

__all__ = [
    "all_prereqs_completed",
    "archive_task",
    "blocked_message",
    "count_dependency_rows",
    "count_existing_ids",
    "delete_task",
    "detect_cycle",
    "get_task",
    "get_task_dependents",
    "insert_dependency_row",
    "insert_task",
    "insert_task_row",
    "list_archived_tasks",
    "list_dependency_graph_rows",
    "list_incomplete_task_ids",
    "list_tasks",
    "list_tasks_activity_range",
    "list_tasks_with_prerequisites",
    "mark_completed",
    "recompute_task_unlock",
    "refuse_task",
    "sync_dependency_edges",
    "touch_updated_at",
    "unlock_dependents",
    "update_task_fields",
]


# ---------------------------------------------------------------------------
# 内部工具
# ---------------------------------------------------------------------------

def _has_column(conn, table: str, column: str) -> bool:
    """检查表是否包含指定列（兼容未跑全量迁移的最小合成库）。"""
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return any(row[1] == column for row in rows)


def _parse_prereq_ids(raw: Any) -> List[int]:
    """把 ``prerequisite_ids`` 列（JSON 字符串 / list / None）统一成 int 列表。

    * JSON 解析失败 → 空列表（与 legacy 的 ``except: pass`` 一致）；
    * 元素非 int → 忽略。
    """
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        items = list(raw)
    else:
        try:
            items = json.loads(raw or "[]")
        except (TypeError, ValueError):
            return []
        if not isinstance(items, list):
            return []
    out: List[int] = []
    for item in items:
        if isinstance(item, bool):
            continue
        if isinstance(item, int):
            out.append(item)
        else:
            try:
                out.append(int(item))
            except (TypeError, ValueError):
                continue
    return out


# ---------------------------------------------------------------------------
# 读取
# ---------------------------------------------------------------------------

def list_tasks(
    conn,
    *,
    include_completed: bool = False,
    unlocked_only: bool = False,
    include_archived: bool = False,
    archived_only: bool = False,
) -> List[Dict[str, Any]]:
    """列出任务。

    * ``include_completed=False`` → 过滤 ``completed = 0``；
    * ``unlocked_only=True`` → 只留 ``is_unlocked = 1``（NULL 也算解锁）；
    * ``archived_only=True`` → 只列归档任务（忽略 ``include_archived``）；
    * ``include_archived=False`` → 默认排除 ``is_archived = 1``。
    """
    conditions: List[str] = []
    has_archived = _has_column(conn, "tasks", "is_archived")
    if archived_only:
        if has_archived:
            conditions.append("is_archived = 1")
        else:
            return []
    else:
        if not include_completed:
            conditions.append("completed = 0")
        if unlocked_only:
            conditions.append("(is_unlocked = 1 OR is_unlocked IS NULL)")
        if not include_archived and has_archived:
            conditions.append("(is_archived = 0 OR is_archived IS NULL)")
    where = "WHERE " + " AND ".join(conditions) if conditions else ""
    order = (
        "ORDER BY archived_at DESC, id DESC"
        if archived_only and _has_column(conn, "tasks", "archived_at")
        else "ORDER BY created_at DESC"
    )
    rows = conn.execute(
        f"SELECT * FROM tasks {where} {order}"
    ).fetchall()
    return [dict(row) for row in rows]


def list_archived_tasks(conn) -> List[Dict[str, Any]]:
    """列出所有已归档任务（保留全部历史字段，按归档时间倒序）。"""
    return list_tasks(conn, include_completed=True, archived_only=True)


def list_tasks_activity_range(
    conn, start_date: str, end_date: str
) -> List[Dict[str, Any]]:
    """按日期范围查询任务生命周期行为（创建/更新/完成/归档，纯读）。"""
    has_archived = _has_column(conn, "tasks", "is_archived")
    archived_cols = (
        ", is_archived, archived_at, archive_reason"
        if has_archived
        else ", 0 AS is_archived, NULL AS archived_at, NULL AS archive_reason"
    )
    archived_filter = (
        " OR (archived_at IS NOT NULL AND substr(archived_at, 1, 10) BETWEEN ? AND ?)"
        if has_archived
        else ""
    )
    params: List[Any] = [
        start_date,
        end_date,
        start_date,
        end_date,
        start_date,
        end_date,
    ]
    if has_archived:
        params.extend([start_date, end_date])
    rows = conn.execute(
        f"SELECT id, name, category, task_type, completed, completed_count, "
        f"refusal_count, draw_count_today, in_discard_pile, is_unlocked, "
        f"created_at, updated_at, last_completed_at, last_drawn_at"
        f"{archived_cols} "
        f"FROM tasks "
        f"WHERE (created_at IS NOT NULL AND substr(created_at, 1, 10) BETWEEN ? AND ?) "
        f"OR (updated_at IS NOT NULL AND substr(updated_at, 1, 10) BETWEEN ? AND ?) "
        f"OR (last_completed_at IS NOT NULL AND substr(last_completed_at, 1, 10) BETWEEN ? AND ?)"
        f"{archived_filter} "
        f"ORDER BY updated_at DESC, id DESC",
        params,
    ).fetchall()
    return [dict(row) for row in rows]


def get_task(conn, task_id: int) -> Optional[Dict[str, Any]]:
    """按 id 取单个任务（原始 dict）；不存在返回 ``None``。"""
    row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    return dict(row) if row else None


def get_task_dependents(conn, task_id: int) -> List[Dict[str, Any]]:
    """返回直接依赖者（``task_dependencies`` 边 + ``prerequisite_ids`` 兜底）。

    返回 ``[{"id": ..., "name": ..., "completed": ...}, ...]``。
    """
    rows = conn.execute(
        """
        SELECT DISTINCT t.id, t.name, t.completed
        FROM task_dependencies td JOIN tasks t ON td.task_id = t.id
        WHERE td.depends_on_task_id = ?
        """,
        (task_id,),
    ).fetchall()
    deps: List[Dict[str, Any]] = [
        {"id": row["id"], "name": row["name"], "completed": row["completed"]}
        for row in rows
    ]
    seen = {dep["id"] for dep in deps}

    extra = conn.execute(
        "SELECT id, name, completed, prerequisite_ids FROM tasks "
        "WHERE prerequisite_ids IS NOT NULL"
    ).fetchall()
    for row in extra:
        if task_id not in _parse_prereq_ids(row["prerequisite_ids"]):
            continue
        if row["id"] in seen:
            continue
        deps.append(
            {"id": row["id"], "name": row["name"], "completed": row["completed"]}
        )
        seen.add(row["id"])
    return deps


def list_dependency_graph_rows(
    conn, *, include_archived: bool = False
) -> List[Dict[str, Any]]:
    """列出构建依赖图所需的任务行（默认排除已归档任务）。"""
    if not include_archived and _has_column(conn, "tasks", "is_archived"):
        rows = conn.execute(
            "SELECT id, name, prerequisite_ids, is_unlocked, completed "
            "FROM tasks WHERE is_archived = 0 OR is_archived IS NULL"
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT id, name, prerequisite_ids, is_unlocked, completed FROM tasks"
        ).fetchall()
    return [dict(row) for row in rows]


def list_incomplete_task_ids(conn) -> List[int]:
    """列出所有未完成且未归档任务的 id（启动期解锁同步用）。"""
    if _has_column(conn, "tasks", "is_archived"):
        rows = conn.execute(
            "SELECT id FROM tasks WHERE completed = 0 "
            "AND (is_archived = 0 OR is_archived IS NULL)"
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT id FROM tasks WHERE completed = 0"
        ).fetchall()
    return [row["id"] for row in rows]


def list_tasks_with_prerequisites(
    conn,
) -> List[Tuple[int, List[int]]]:
    """列出 ``(task_id, prerequisite_ids)``（启动期依赖迁移用）。

    只取 **有** 前置的任务；单行 JSON 解析失败时 **跳过** 该行
    （不中断整体迁移）。
    """
    rows = conn.execute(
        "SELECT id, prerequisite_ids FROM tasks "
        "WHERE prerequisite_ids IS NOT NULL AND prerequisite_ids != '[]'"
    ).fetchall()
    result: List[Tuple[int, List[int]]] = []
    for row in rows:
        prereqs = _parse_prereq_ids(row["prerequisite_ids"])
        if prereqs:
            result.append((row["id"], prereqs))
    return result


def count_dependency_rows(conn) -> int:
    """``task_dependencies`` 的行数（迁移幂等判定用）。"""
    row = conn.execute("SELECT COUNT(*) AS cnt FROM task_dependencies").fetchone()
    return int(row["cnt"])


def count_existing_ids(conn, task_ids: Sequence[int]) -> int:
    """返回 ``task_ids`` 中 **确实存在** 的任务数量。"""
    ids = [int(tid) for tid in task_ids]
    if not ids:
        return 0
    markers = ",".join("?" for _ in ids)
    row = conn.execute(
        f"SELECT COUNT(*) AS cnt FROM tasks WHERE id IN ({markers})", ids
    ).fetchone()
    return int(row["cnt"])


# ---------------------------------------------------------------------------
# 解锁判定 / 循环依赖
# ---------------------------------------------------------------------------

def all_prereqs_completed(conn, prereq_ids: Sequence[int]) -> bool:
    """全部前置任务是否都已完成。

    * 无前置 → ``True``（可直接执行）；
    * 前置 **缺失**（不存在于 ``tasks``）→ ``False``（与 legacy
      ``compute_is_unlocked`` 的 ``len(status) != len(prereq_ids) → 0`` 一致）；
    * 否则逐个比对 ``completed=1``。
    """
    if not prereq_ids:
        return True
    unique = list(dict.fromkeys(int(pid) for pid in prereq_ids))
    markers = ",".join("?" for _ in unique)
    rows = conn.execute(
        f"SELECT id, completed FROM tasks WHERE id IN ({markers})", unique
    ).fetchall()
    status = {row["id"]: bool(row["completed"]) for row in rows}
    if len(status) != len(unique):
        return False
    return all(status.get(pid) for pid in unique)


def detect_cycle(
    conn, task_id: Optional[int], prereq_ids: Sequence[int]
) -> Optional[List[int]]:
    """检测把 ``prereq_ids`` 设为 ``task_id`` 的前置会不会形成环。

    返回 **环路径** ``[task_id, prereq_id]``（legacy 形状），无环时返回 ``None``。

    判定方式（BFS，与 legacy ``detect_cycle`` 一致）：从每个新前置出发沿
    ``prerequisite_ids`` 走，若能走回 ``task_id`` 即成环。
    """
    if not prereq_ids:
        return None
    if task_id is not None and task_id in prereq_ids:
        return [task_id, task_id]
    if task_id is None:
        return None

    rows = conn.execute("SELECT id, prerequisite_ids FROM tasks").fetchall()
    adjacency: Dict[int, List[int]] = {}
    for row in rows:
        rid = int(row["id"])
        current = _parse_prereq_ids(row["prerequisite_ids"])
        if rid == task_id:
            current = [int(pid) for pid in prereq_ids]
        adjacency[rid] = current

    for pid in prereq_ids:
        stack = [int(pid)]
        visited = set()
        while stack:
            node = stack.pop()
            if node == task_id:
                return [task_id, int(pid)]
            if node in visited:
                continue
            visited.add(node)
            for nxt in adjacency.get(node, []) or []:
                if nxt not in visited:
                    stack.append(int(nxt))
    return None


def blocked_message(conn, task: Dict[str, Any]) -> Optional[str]:
    """任务被阻塞时的说明；可执行时返回 ``None``。

    * 已解锁 / 已完成 → ``None``；
    * 无前置但未解锁 → ``"任务当前不可执行"``；
    * 否则 → ``"前置任务未完成：<名字>、<名字>"``（文案与 legacy 逐字一致）。
    """
    if task.get("is_unlocked") or task.get("completed"):
        return None
    prereqs = _parse_prereq_ids(task.get("prerequisite_ids"))
    if not prereqs:
        return "任务当前不可执行"
    markers = ",".join("?" for _ in prereqs)
    rows = conn.execute(
        f"SELECT id, name FROM tasks WHERE id IN ({markers})", prereqs
    ).fetchall()
    names = {row["id"]: row["name"] for row in rows}
    return "前置任务未完成：" + "、".join(
        names.get(pid, f"ID={pid}") for pid in prereqs
    )


# ---------------------------------------------------------------------------
# 写入
# ---------------------------------------------------------------------------

def insert_task(
    conn,
    *,
    name: str,
    category: str,
    task_type: str,
    description: Optional[str],
    estimated_time: Any,
    preferred_time: Optional[str],
    deadline: Optional[str],
    resistance: str,
    energy_required: str,
    rarity: str,
    priority: Any,
    is_daily: bool,
    repeat_type: str,
    prerequisite_ids: Sequence[int],
    is_unlocked: bool,
    linked_note_path: Optional[str],
    now: str,
) -> int:
    """INSERT 一行 ``tasks`` 并返回新行 id（Service 层入口）。

    这是 ``tasks`` 表 **唯一** 的 INSERT 入口（AR03-SCHEMA-G01）：
    ``server/backend_api.py`` 与 Blueprint 都不得再持有业务 DML。
    """
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO tasks (
            name, category, task_type, description,
            estimated_time, preferred_time, deadline,
            resistance, energy_required, rarity, priority,
            is_daily, repeat_type, created_at, updated_at,
            prerequisite_ids, is_unlocked, linked_note_path
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            name, category, task_type, description,
            estimated_time, preferred_time, deadline,
            resistance, energy_required, rarity, priority,
            1 if is_daily else 0, repeat_type, now, now,
            json.dumps(list(prerequisite_ids or [])), 1 if is_unlocked else 0,
            linked_note_path,
        ),
    )
    return int(cur.lastrowid)


def insert_task_row(
    conn,
    *,
    name: str,
    category: str,
    task_type: str,
    description: Optional[str],
    estimated_time: Any,
    preferred_time: Optional[str],
    deadline: Optional[str],
    resistance: str,
    energy_required: str,
    rarity: str,
    priority: Any,
    is_daily: Any,
    repeat_type: str,
    created_at: str,
    updated_at: str,
    prerequisite_ids_json: str,
    is_unlocked: Any,
    linked_note_path: Optional[str],
) -> int:
    """INSERT 一行 ``tasks``（legacy 调用方形状）。

    与 :func:`insert_task` 的差别只在 **参数名**：legacy 的
    ``backend_api.add_task`` 传的是 ``created_at`` / ``updated_at`` /
    ``prerequisite_ids_json``（已是 JSON 串）。
    """
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO tasks (
            name, category, task_type, description,
            estimated_time, preferred_time, deadline,
            resistance, energy_required, rarity, priority,
            is_daily, repeat_type, created_at, updated_at,
            prerequisite_ids, is_unlocked, linked_note_path
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            name, category, task_type, description,
            estimated_time, preferred_time, deadline,
            resistance, energy_required, rarity, priority,
            int(is_daily) if is_daily is not None else 0, repeat_type,
            created_at, updated_at,
            prerequisite_ids_json, 1 if is_unlocked else 0,
            linked_note_path,
        ),
    )
    return int(cur.lastrowid)


def update_task_fields(
    conn, task_id: int, fields: Dict[str, Any]
) -> None:
    """按字段白名单更新 ``tasks`` 的一行，默认维护 ``updated_at``。"""
    if not fields:
        return
    assignments = [f"{column} = ?" for column in fields]
    if "updated_at" not in fields:
        assignments.append("updated_at = CURRENT_TIMESTAMP")
    values = list(fields.values())
    values.append(task_id)
    conn.execute(
        f"UPDATE tasks SET {', '.join(assignments)} WHERE id = ?", values
    )


def touch_updated_at(conn, task_id: int) -> None:
    """仅刷新任务的 ``updated_at``（如仅改标签时保持时间戳一致）。"""
    conn.execute(
        "UPDATE tasks SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (task_id,),
    )


def sync_dependency_edges(
    conn, task_id: int, prereq_ids: Sequence[int]
) -> None:
    """把 ``task_dependencies`` 里该任务的边 **整体替换** 为 ``prereq_ids``。"""
    conn.execute("DELETE FROM task_dependencies WHERE task_id = ?", (task_id,))
    if prereq_ids:
        conn.executemany(
            "INSERT OR IGNORE INTO task_dependencies (task_id, depends_on_task_id) "
            "VALUES (?, ?)",
            [(task_id, int(pid)) for pid in prereq_ids],
        )


def insert_dependency_row(conn, task_id: int, depends_on_task_id: int) -> None:
    """插入一条依赖边（``INSERT OR IGNORE``，幂等）。"""
    conn.execute(
        "INSERT OR IGNORE INTO task_dependencies (task_id, depends_on_task_id) "
        "VALUES (?, ?)",
        (task_id, depends_on_task_id),
    )


def _detach_all_dependents(conn, task_id: int) -> List[int]:
    """从所有下游任务的 ``prerequisite_ids`` JSON 与 ``task_dependencies`` 中移除 ``task_id`` 并重算解锁。

    由 :func:`delete_task` 与 :func:`archive_task` 共用，保证依赖清理与解锁重算语义完全一致，
    且不在此处提交事务（由调用方统一提交或回滚）。
    """
    dependent_ids = [
        row["task_id"]
        for row in conn.execute(
            "SELECT task_id FROM task_dependencies WHERE depends_on_task_id = ?",
            (task_id,),
        ).fetchall()
    ]
    detached: List[int] = []
    seen = set()

    for dep_id in dependent_ids:
        _detach_prerequisite(conn, dep_id, task_id)
        if dep_id not in seen:
            detached.append(dep_id)
            seen.add(dep_id)

    extra = conn.execute(
        "SELECT id, prerequisite_ids FROM tasks WHERE prerequisite_ids IS NOT NULL"
    ).fetchall()
    for row in extra:
        dep_id = row["id"]
        if dep_id in seen:
            continue
        if task_id in _parse_prereq_ids(row["prerequisite_ids"]):
            _detach_prerequisite(conn, dep_id, task_id)
            detached.append(dep_id)
            seen.add(dep_id)

    return detached


def archive_task(
    conn,
    task_id: int,
    *,
    archived_at: str,
    reason: Optional[str] = None,
) -> Dict[str, Any]:
    """#95 归档任务：保留全部历史，清理下游前置依赖并重算解锁状态。

    注意：
    - 绝不删除任务行或历史表记录；
    - 不触碰 ``in_discard_pile``（与弃牌/恢复严格分离）；
    - 不在本函数内 commit，由外层 ``service_transaction`` 保证原子性（失败整体回滚）。
    """
    detached_ids = _detach_all_dependents(conn, task_id)
    conn.execute(
        "DELETE FROM task_dependencies WHERE depends_on_task_id = ?",
        (task_id,),
    )
    conn.execute(
        "UPDATE tasks SET is_archived = 1, "
        "archived_at = COALESCE(archived_at, ?), "
        "archive_reason = COALESCE(?, archive_reason), "
        "updated_at = ? "
        "WHERE id = ?",
        (archived_at, reason, archived_at, task_id),
    )
    return {"detached_dependent_ids": detached_ids}


def delete_task(conn, task_id: int) -> None:
    """删除任务并清理所有依赖引用。

    与 legacy ``delete_task`` 逐条等价：

    1. 清 ``task_dependencies`` 里指向该任务的 **下游** 边，
       并把这些下游的 ``prerequisite_ids`` 里的该 id 去掉，
       然后 **重算** 它们的解锁状态；
    2. 扫 ``prerequisite_ids`` JSON 列补齐 **未登记** 的下游（同样处理）；
    3. 删掉该任务自身的依赖记录与标签关联；
    4. 删掉该任务本身。
    """
    _detach_all_dependents(conn, task_id)

    conn.execute(
        "DELETE FROM task_dependencies WHERE task_id = ? OR depends_on_task_id = ?",
        (task_id, task_id),
    )
    conn.execute("DELETE FROM task_tags WHERE task_id = ?", (task_id,))
    conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))


def _detach_prerequisite(conn, dep_id: int, removed_prereq_id: int) -> None:
    """把 ``removed_prereq_id`` 从下游任务的 ``prerequisite_ids`` 中摘掉并重算解锁。"""
    row = conn.execute(
        "SELECT prerequisite_ids FROM tasks WHERE id = ?", (dep_id,)
    ).fetchone()
    if row is None:
        return
    prereqs = [
        pid for pid in _parse_prereq_ids(row["prerequisite_ids"])
        if pid != removed_prereq_id
    ]
    conn.execute(
        "UPDATE tasks SET prerequisite_ids=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
        (json.dumps(prereqs), dep_id),
    )
    conn.execute(
        "DELETE FROM task_dependencies WHERE task_id=? AND depends_on_task_id=?",
        (dep_id, removed_prereq_id),
    )
    recompute_task_unlock(conn, dep_id)


def mark_completed(
    conn, task_id: int, *, update_rate: bool
) -> None:
    """标记任务完成；``update_rate=True`` 时递增成功率（上限 1.0）。"""
    conn.execute(
        "UPDATE tasks SET completed = 1, updated_at = CURRENT_TIMESTAMP "
        "WHERE id = ?",
        (task_id,),
    )
    if update_rate:
        row = conn.execute(
            "SELECT success_rate FROM tasks WHERE id = ?", (task_id,)
        ).fetchone()
        rate = (row["success_rate"] or 0.0) if row else 0.0
        conn.execute(
            "UPDATE tasks SET success_rate = ? WHERE id = ?",
            (min(1.0, rate + 0.1), task_id),
        )


def unlock_dependents(conn, parent_id: int) -> List[str]:
    """完成父任务后 **递归** 解锁下游，返回被解锁任务的 **名字** 列表。

    与 legacy ``chain_unlock`` 逐条等价：

    * 只考虑 ``completed=0 AND is_unlocked=0`` 的直接下游；
    * 下游的 **全部** 前置都完成时才解锁；
    * 解锁后 **继续** 递归解锁它的下游。
    """
    unlocked: List[str] = []
    rows = conn.execute(
        """
        SELECT DISTINCT t.id AS dependent_id, t.name AS dependent_name,
               t.prerequisite_ids
        FROM task_dependencies td JOIN tasks t ON td.task_id = t.id
        WHERE td.depends_on_task_id = ? AND t.completed = 0
          AND t.is_unlocked = 0
        """,
        (parent_id,),
    ).fetchall()

    for row in rows:
        prereqs = _parse_prereq_ids(row["prerequisite_ids"])
        if not all_prereqs_completed(conn, prereqs):
            continue
        conn.execute(
            "UPDATE tasks SET is_unlocked = 1, "
            "updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (row["dependent_id"],),
        )
        unlocked.append(row["dependent_name"])
        unlocked.extend(unlock_dependents(conn, row["dependent_id"]))
    return unlocked


def refuse_task(conn, task_id: int) -> None:
    """记录一次拒绝（``refusal_count`` + 1 并更新 ``updated_at``）。"""
    conn.execute(
        "UPDATE tasks SET refusal_count = COALESCE(refusal_count, 0) + 1, "
        "updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (task_id,),
    )


def recompute_task_unlock(conn, task_id: int) -> None:
    """按前置完成状态重算单个任务的 ``is_unlocked``。"""
    row = conn.execute(
        "SELECT prerequisite_ids, is_unlocked FROM tasks WHERE id = ?", (task_id,)
    ).fetchone()
    if row is None:
        return
    prereqs = _parse_prereq_ids(row["prerequisite_ids"])
    unlocked = 1 if all_prereqs_completed(conn, prereqs) else 0
    if row["is_unlocked"] != unlocked:
        conn.execute(
            "UPDATE tasks SET is_unlocked = ?, updated_at = CURRENT_TIMESTAMP "
            "WHERE id = ?",
            (unlocked, task_id),
        )
