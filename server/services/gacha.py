"""server.services.gacha - 抽卡算法与业务编排唯一 owner。

设计：
- ``GachaAlgo`` / ``DefaultGachaAlgo`` / ``WeightInputs``：与 legacy 权重算法 100%
  等价，支持无 Flask 独立导入运行 Golden 校验。
- 业务编排与事务边界：卡池归属、候选过滤、发行/拒绝台账分离、换牌原子事务
  全部收敛在本模块；SQL 全部委派给 :mod:`server.repositories.gacha_repo`。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import json
import random
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Protocol, Tuple, runtime_checkable

from server.repositories import gacha_repo


@dataclass
class WeightInputs:
    """Per-task input bundle for GachaAlgo.compute_weight."""

    task: object  # duck-typed: priority/energy_required/resistance/success_rate/refusal_count/...
    current_energy: str  # 'low' | 'medium' | 'high'
    session_context: Optional[object] = None  # duck-typed: last_drawn_task_id / last_drawn_category / category_count_in_last_3 / draw_count_today
    deadline: Optional[str] = None
    task_profile: Optional[str] = None
    draw_count_today: int = 0


@runtime_checkable
class GachaAlgo(Protocol):
    """抽卡算法接口。任何实现需提供：

    - compute_weight(inputs) -> float  (0.01 ~ ∞; 越小越难被选中)
    - pick(tasks, weights, rng) -> int  (返回选中的下标；rng = random module)
    """

    def compute_weight(self, inputs: WeightInputs) -> float: ...

    def pick(
        self, n: int, weights: List[float], rng: object
    ) -> int: ...


class DefaultGachaAlgo:
    """默认实现：行为等价 backend_api.py L1019-1138 段。

    1) compute_weight 综合 priority/deadline/energy/resistance/success_rate/
       refusal_count/profile_strategy/cooldown
    2) pick 走 cumulative weight 抽样
    """

    ENERGY_SCORE = {"low": 0, "medium": 1, "high": 2}
    RESISTANCE_PENALTY = {"low": 1.0, "medium": 0.8, "high": 0.6}
    DAILY_HABIT = "daily_habit"
    WEEKLY_ROUTINE = "weekly_routine"
    DEADLINE_FLEXIBLE = "deadline_flexible"
    DEADLINE_PROGRESSIVE = "deadline_progressive"

    def compute_weight(self, inputs: WeightInputs) -> float:
        t = inputs.task
        energy = inputs.current_energy
        sess = inputs.session_context
        weight = 1.0
        # priority 5 为基准
        weight *= getattr(t, "priority", 5) / 5.0
        # deadline urgency
        weight *= self._deadline_urgency(
            getattr(t, "deadline", None) or inputs.deadline
        )
        # energy match
        weight *= self._energy_match(
            getattr(t, "energy_required", "medium"), energy
        )
        # resistance penalty
        weight *= self.RESISTANCE_PENALTY.get(
            getattr(t, "resistance", "low"), 1.0
        )
        # success rate [0,1] -> [0.5, 1.0]
        weight *= 0.5 + getattr(t, "success_rate", 0.0) * 0.5
        # refusal count penalty (min 0.3)
        weight *= max(0.3, 1.0 - getattr(t, "refusal_count", 0) * 0.1)
        # profile strategy
        profile = getattr(t, "task_profile", None) or inputs.task_profile
        weight *= self._profile_strategy(profile, t)
        # cooldown / session context
        if sess is not None:
            weight *= self._cooldown(t, sess, inputs.draw_count_today)
        return max(0.01, float(weight))

    def pick(self, n, weights, rng):
        if n == 0:
            raise IndexError("Cannot pick from empty task list")
        total = sum(weights)
        if total <= 0:
            # all weights <= 0 → uniform random fallback
            return rng.randrange(n) if hasattr(rng, "randrange") else 0
        r = rng.random() * total if hasattr(rng, "random") else rng.uniform(0, total)
        cum = 0.0
        for i, w in enumerate(weights):
            cum += w
            if r <= cum:
                return i
        return n - 1

    # ----- helpers -----

    def _deadline_urgency(self, deadline):
        if not deadline:
            return 1.0
        try:
            dt = datetime.fromisoformat(deadline)
        except (TypeError, ValueError):
            return 1.0
        now = datetime.now()
        if dt <= now:
            return 3.0
        days_left = (dt - now).days
        if days_left <= 1:
            return 2.5
        if days_left <= 3:
            return 1.5
        if days_left <= 7:
            return 1.0 + (7.0 - days_left) * 0.1
        return 0.5

    def _energy_match(self, task_energy, current_energy):
        task_score = self.ENERGY_SCORE.get(task_energy, 1)
        cur_score = self.ENERGY_SCORE.get(current_energy, 1)
        diff = abs(task_score - cur_score)
        return max(0.5, 1.5 - diff * 0.3)

    def _profile_strategy(self, profile, task):
        if not profile:
            return 1.0
        now = datetime.now()
        if profile == self.DAILY_HABIT:
            return 0.0
        if profile == self.WEEKLY_ROUTINE:
            wd = now.weekday()
            if wd <= 3:
                return 0.3
            if wd <= 5:
                return 1.5
            return 3.0
        if profile == self.DEADLINE_FLEXIBLE:
            deadline = getattr(task, "deadline", None)
            if not deadline:
                return 1.0
            try:
                dt = datetime.fromisoformat(deadline)
            except (TypeError, ValueError):
                return 1.0
            days_left = (dt - now).days
            if days_left > 7:
                return 0.5
            if days_left > 3:
                return 1.0
            if days_left > 1:
                return 1.5
            return 2.5
        if profile == self.DEADLINE_PROGRESSIVE:
            return 1.0
        return 1.0

    def _cooldown(self, task, sess, draw_count_today):
        factor = 1.0
        last_id = getattr(sess, "last_drawn_task_id", None)
        if last_id is not None and getattr(task, "id", None) == last_id:
            return 0.0
        last_cat = getattr(sess, "last_drawn_category", None)
        if last_cat is not None and getattr(task, "category", None) == last_cat:
            factor *= 0.3
        cat_count = getattr(sess, "category_count_in_last_3", {}) or {}
        if cat_count.get(getattr(task, "category", None), 0) >= 2:
            factor *= 0.5
        if draw_count_today >= 3:
            factor *= 0.2
        return factor


# ---------------------------------------------------------------------------
# 卡池与业务编排（显式 conn + 自持事务入口）
# ---------------------------------------------------------------------------

POOLS = [
    {"id": "fragment", "name": "碎片卡池", "description": "0-15分钟"},
    {"id": "tomato", "name": "番茄卡池", "description": "15-45分钟"},
    {"id": "deep", "name": "深度卡池", "description": "45分钟以上"},
]

TIME_RANGES = {
    "fragment": (0, 15),
    "tomato": (15, 45),
    "deep": (45, 9999),
}

POOL_ORDER = ("fragment", "tomato", "deep")

VALID_REPLACE_REASONS = frozenset({
    "low_energy",
    "no_time",
    "similar_done",
    "other",
})


def row_to_dict(row: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize a task dict for JSON responses (parse ``prerequisite_ids``)."""
    d = dict(row)
    prereq = d.get("prerequisite_ids")
    if isinstance(prereq, str):
        try:
            d["prerequisite_ids"] = json.loads(prereq)
        except (TypeError, ValueError):
            d["prerequisite_ids"] = []
    return d


def pool_id_for_minutes(minutes: int) -> str:
    """Exact half-open boundaries: [0,15) fragment, [15,45) tomato, [45,inf) deep."""
    for pool_id in POOL_ORDER:
        lo, hi = TIME_RANGES[pool_id]
        if lo <= minutes < hi:
            return pool_id
    return "deep"


def filter_pool(
    tasks,
    pool_id,
    preferred_tag=None,
    include_category=None,
    exclude_category=None,
):
    """Filter eligible tasks by pool range, preferred tag, and category filters."""
    lo, hi = TIME_RANGES.get(pool_id, (0, 9999))
    pool = [t for t in tasks if lo <= (t.get("estimated_time", 0) or 0) < hi]
    if not pool:
        pool = tasks  # fallback
    if preferred_tag:
        tagged = [t for t in pool if preferred_tag in (t.get("tags") or [])]
        if tagged:
            pool = tagged
    if include_category:
        same = [t for t in pool if t.get("category") == include_category]
        if same:
            pool = same
    if exclude_category:
        pool = [t for t in pool if t.get("category") != exclude_category]
        if not pool:
            pool = [t for t in tasks if t.get("category") != exclude_category]
    return pool


def draw_from_tasks(
    tasks,
    pool_id: str,
    energy: str = "medium",
    preferred_tag: Optional[str] = None,
    include_category: Optional[str] = None,
    exclude_category: Optional[str] = None,
    algo: Optional[GachaAlgo] = None,
    rng: object = random,
):
    """Select one task from eligible candidates via weighted sampling."""
    pool = filter_pool(
        tasks, pool_id, preferred_tag, include_category, exclude_category
    )
    if not pool:
        return None
    session = SimpleNamespace(
        last_drawn_task_id=None,
        last_drawn_category=None,
        category_count_in_last_3={},
    )
    chooser = algo or DefaultGachaAlgo()
    weights = [
        chooser.compute_weight(
            WeightInputs(
                task=SimpleNamespace(
                    **{
                        **task,
                        "refusal_count": (
                            0
                            if task.get("refusal_count") is None
                            else task.get("refusal_count")
                        ),
                    }
                ),
                current_energy=energy,
                session_context=session,
                draw_count_today=task.get("draw_count_today") or 0,
            )
        )
        for task in pool
    ]
    index = chooser.pick(len(pool), weights, rng)
    return pool[index]


def _attach_tags(conn, tasks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    # Lazy import keeps top-level `server.services.gacha` Flask-free for Golden.
    from server.services import tags as tags_service

    return list(tags_service.attach_task_tags(conn, tasks))


def _available_tasks(conn, *, ordered: bool = True) -> List[Dict[str, Any]]:
    tasks = gacha_repo.list_eligible_tasks(
        conn, datetime.now().isoformat(), ordered=ordered
    )
    return _attach_tags(conn, tasks)


def list_pools() -> List[Dict[str, Any]]:
    """返回卡池元数据列表。"""
    return list(POOLS)


def get_pools_detail(conn) -> Dict[str, Any]:
    """按半开区间 [0,15)/[15,45)/[45,inf)（NULL=0）分池，空池保持为空。"""
    pools = {
        "fragment": {"name": "碎片卡池", "time_range": "0-15分钟", "min": 0, "max": 15, "tasks": []},
        "tomato": {"name": "番茄卡池", "time_range": "15-45分钟", "min": 15, "max": 45, "tasks": []},
        "deep": {"name": "深度卡池", "time_range": "45分钟以上", "min": 45, "max": 999, "tasks": []},
    }
    tasks = _available_tasks(conn, ordered=False)
    for task in tasks:
        minutes = task.get("estimated_time") or 0
        pools[pool_id_for_minutes(minutes)]["tasks"].append(task)
    return pools


def record_draw(conn, task_id: int) -> None:
    """递增任务的 ``draw_count_today`` 并记录时间。"""
    gacha_repo.increment_draw_count(conn, task_id, datetime.now().isoformat())


def record_issuance(
    conn, task_id: int, pool_name: str, available_time: int = 30
) -> None:
    """写入一条抽卡发行台账（``refusal_reason=None``）。"""
    gacha_repo.insert_gacha_record(
        conn,
        datetime.now().isoformat(),
        pool_name,
        available_time,
        task_id,
        accepted=True,
        refusal_reason=None,
    )


def record_rejection(
    conn,
    task_id: int,
    reason: str,
    pool_name: str = "fragment",
    available_time: int = 30,
) -> None:
    """同一连接内原子写入拒绝日志、递增 ``refusal_count`` 及拒绝台账行。"""
    now = datetime.now().isoformat()
    gacha_repo.insert_rejection_log(conn, task_id, reason, now)
    gacha_repo.increment_refusal_count(conn, task_id, now)
    gacha_repo.insert_gacha_record(
        conn,
        now,
        pool_name,
        available_time,
        task_id,
        accepted=False,
        refusal_reason=reason,
    )


def _draw_and_record(
    conn, data: Dict[str, Any], *, care: bool
) -> Tuple[Optional[Dict[str, Any]], Optional[str], int]:
    pool_id = data.get("pool", "fragment")
    if not isinstance(pool_id, str) or pool_id not in TIME_RANGES:
        return None, "Invalid pool", 400
    preferred_tag = data.get("preferred_tag")
    energy = data.get("energy", "medium")
    include_category = data.get("include_category") if care else None
    exclude_category = data.get("exclude_category") if care else None

    tasks = _available_tasks(conn)
    selected = draw_from_tasks(
        tasks,
        pool_id,
        energy=energy,
        preferred_tag=preferred_tag,
        include_category=include_category,
        exclude_category=exclude_category,
    )
    if not selected:
        return None, "No tasks available", 404

    available_time = int(selected.get("estimated_time") or 30)
    record_issuance(conn, selected["id"], pool_id, available_time)
    record_draw(conn, selected["id"])
    return (
        {
            "task": row_to_dict(selected),
            "pool": pool_id,
            "can_replace": True,
            "is_replacement": False,
        },
        None,
        200,
    )


def draw_task(
    conn, data: Dict[str, Any]
) -> Tuple[Optional[Dict[str, Any]], Optional[str], int]:
    """普通抽卡：选卡并原子记录发行台账与计数。"""
    return _draw_and_record(conn, data, care=False)


def care_draw_task(
    conn, data: Dict[str, Any]
) -> Tuple[Optional[Dict[str, Any]], Optional[str], int]:
    """关怀抽卡：带分类过滤并原子记录发行台账与计数。"""
    return _draw_and_record(conn, data, care=True)


def get_statistics(conn) -> Dict[str, Any]:
    """统计抽卡与拒绝数据：发行行与拒绝日志严格分离，并附加显式分类结果统计。"""
    total = gacha_repo.count_issuance_draws(conn)
    accepted = gacha_repo.count_accepted_issuance(conn)
    by_pool = gacha_repo.count_issuance_by_pool(conn)
    rejections = gacha_repo.count_rejections(conn)
    reasons = gacha_repo.count_rejection_reasons_recent(conn, days=30)
    outcome_stats = gacha_repo.aggregate_outcome_categories(conn)
    return {
        "total_draws": total,
        "accepted": accepted,
        "rejections": rejections,
        "acceptance_rate": round(accepted / total * 100, 1) if total else 0,
        "by_pool": by_pool,
        "reject_reasons": reasons,
        "outcome_stats": outcome_stats,
    }


def replace_task(
    conn, data: Dict[str, Any]
) -> Tuple[Optional[Dict[str, Any]], Optional[str], int]:
    """换牌：校验 reason/pool/chain -> 解析候选 -> 仅成功时单事务记账。"""
    task_id = data.get("task_id")
    if not task_id or isinstance(task_id, bool) or not isinstance(task_id, int) or task_id <= 0:
        return None, "task_id required", 400

    reason = data.get("reason")
    if not isinstance(reason, str) or reason not in VALID_REPLACE_REASONS:
        return None, "Invalid or missing reason", 400

    pool_id = data.get("pool", "fragment")
    if not isinstance(pool_id, str) or pool_id not in TIME_RANGES:
        return None, "Invalid pool", 400

    replaced_raw = data.get("replaced_task_ids")
    if "replaced_task_ids" in data and replaced_raw is not None:
        if not isinstance(replaced_raw, list) or any(
            type(tid) is not int or tid <= 0 for tid in replaced_raw
        ):
            return None, "Invalid replaced_task_ids", 400

    if "hide_today" in data and type(data["hide_today"]) is not bool:
        return None, "Invalid hide_today", 400
    if (
        "allow_repeat_replaced" in data
        and type(data["allow_repeat_replaced"]) is not bool
    ):
        return None, "Invalid allow_repeat_replaced", 400

    energy = data.get("energy", "medium")
    hide_today = data.get("hide_today", False)
    allow_repeat = data.get("allow_repeat_replaced", False)

    tasks = _available_tasks(conn)
    excluded_ids = {task_id}
    if not allow_repeat and replaced_raw:
        excluded_ids.update(replaced_raw)
    candidates = [task for task in tasks if task["id"] not in excluded_ids]

    selected = draw_from_tasks(
        candidates,
        pool_id,
        energy=energy,
        preferred_tag=data.get("preferred_tag"),
        exclude_category=data.get("exclude_category"),
    )
    if not selected:
        return None, "No replacement available", 404

    record_rejection(conn, task_id, reason, pool_id, 30)
    record_draw(conn, selected["id"])
    if hide_today:
        now_dt = datetime.now()
        until = (now_dt + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        ).isoformat()
        gacha_repo.hide_task_until(conn, task_id, until, now_dt.isoformat())

    return (
        {
            "task": row_to_dict(selected),
            "replaced": task_id,
            "reason": reason,
        },
        None,
        200,
    )


# ---------------------------------------------------------------------------
# 自持事务的整体动作入口（Blueprint 只做 HTTP 协议转换）
# ---------------------------------------------------------------------------

def get_pools_detail_action() -> Dict[str, Any]:
    from server.repositories.db import service_transaction

    with service_transaction(commit=False) as conn:
        return get_pools_detail(conn)


def draw_task_action(
    data: Dict[str, Any]
) -> Tuple[Optional[Dict[str, Any]], Optional[str], int]:
    from server.repositories.db import service_transaction

    with service_transaction() as conn:
        return draw_task(conn, data)


def care_draw_task_action(
    data: Dict[str, Any]
) -> Tuple[Optional[Dict[str, Any]], Optional[str], int]:
    from server.repositories.db import service_transaction

    with service_transaction() as conn:
        return care_draw_task(conn, data)


def get_statistics_action() -> Dict[str, Any]:
    from server.repositories.db import service_transaction

    with service_transaction(commit=False) as conn:
        return get_statistics(conn)


def replace_task_action(
    data: Dict[str, Any]
) -> Tuple[Optional[Dict[str, Any]], Optional[str], int]:
    from server.repositories.db import service_transaction

    with service_transaction() as conn:
        return replace_task(conn, data)


__all__ = [
    "DefaultGachaAlgo",
    "GachaAlgo",
    "POOLS",
    "POOL_ORDER",
    "TIME_RANGES",
    "VALID_REPLACE_REASONS",
    "WeightInputs",
    "care_draw_task",
    "care_draw_task_action",
    "draw_from_tasks",
    "draw_task",
    "draw_task_action",
    "filter_pool",
    "get_pools_detail",
    "get_pools_detail_action",
    "get_statistics",
    "get_statistics_action",
    "list_pools",
    "pool_id_for_minutes",
    "record_draw",
    "record_issuance",
    "record_rejection",
    "replace_task",
    "replace_task_action",
    "row_to_dict",
]
