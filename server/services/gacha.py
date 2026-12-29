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
import re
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
    "dont_know_just_unwilling",
})

M05_EVENT_TYPES = frozenset({"replace", "skip", "refuse"})

VALID_M05_FEEDBACK_REASONS = VALID_REPLACE_REASONS | frozenset({
    "state_issue",
    "task_definition_issue",
    "time_estimation_issue",
    "ability_issue",
    "external_interrupt",
    "priority_issue",
})

M05_MAX_NOTE_LENGTH = 500
_M05_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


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
) -> int:
    """同一连接内原子写入拒绝日志、递增 ``refusal_count`` 及拒绝台账行，返回日志 id。"""
    now = datetime.now().isoformat()
    rejection_id = gacha_repo.insert_rejection_log(conn, task_id, reason, now)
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
    return rejection_id


def _m05_table_exists(conn, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone()
    return row is not None


def _parse_iso_dt(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is not None:
            dt = dt.astimezone().replace(tzinfo=None)
        return dt
    except (TypeError, ValueError):
        return None


def detect_anomalies(
    conn,
    now: Optional[datetime] = None,
    *,
    chain_task_ids: Optional[List[int]] = None,
    session_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """纯读：从近期换牌拒绝与跳过/拒绝事件中确定性检测 M05 异常线索。

    仅产生两类中性线索（不是诊断）：
    - ``repeated_replacement``：同一连续换卡链连续 ≥2 次换牌
    - ``same_day_refusal_spike``：同任务/同类别当日拒绝 ≥2 次，或当日总拒绝 ≥3 次
    """
    now_dt = now if isinstance(now, datetime) else datetime.now()
    if now_dt.tzinfo is not None:
        now_dt = now_dt.astimezone().replace(tzinfo=None)
    local_date = now_dt.strftime("%Y-%m-%d")
    since = local_date

    rejections = gacha_repo.query_recent_rejections(conn, since, limit=500)
    today_rejections = [
        r for r in rejections if str(r.get("timestamp") or "")[:10] == local_date
    ]
    today_rejections.sort(key=lambda r: (str(r.get("timestamp") or ""), int(r.get("id") or 0)))

    feedbacks = gacha_repo.query_recent_feedback_events(conn, since, limit=500)
    today_refusal_feedbacks = [
        f
        for f in feedbacks
        if str(f.get("created_at") or "")[:10] == local_date
        and f.get("event_type") in ("skip_task", "refuse")
    ]

    anomalies: List[Dict[str, Any]] = []
    seen_keys = set()

    def _add_anomaly(
        anomaly_key: str,
        anomaly_type: str,
        severity: str,
        evidence: Dict[str, Any],
        summary: str,
    ) -> None:
        if anomaly_key in seen_keys:
            return
        seen_keys.add(anomaly_key)
        anomalies.append(
            {
                "anomaly_key": anomaly_key,
                "anomaly_type": anomaly_type,
                "severity": severity,
                "evidence": evidence,
                "evidence_json": json.dumps(evidence, ensure_ascii=False, sort_keys=True),
                "summary": summary,
                "created_at": now_dt.isoformat(),
            }
        )

    # 1) repeated_replacement
    if chain_task_ids and len(chain_task_ids) >= 2:
        unique_chain: List[int] = []
        for tid in chain_task_ids:
            if tid not in unique_chain:
                unique_chain.append(tid)
        chain_set = set(unique_chain)
        chain_items = [
            {
                "rejection_id": r["id"],
                "task_id": r["task_id"],
                "category": r.get("category"),
                "reason": r.get("reason"),
                "timestamp": r.get("timestamp"),
            }
            for r in today_rejections
            if r.get("task_id") in chain_set
        ]
        if len(chain_items) >= 2 or len(chain_task_ids) >= 2:
            chain_id = (
                session_id.strip()
                if isinstance(session_id, str) and session_id.strip()
                else f"chain-{chain_task_ids[0]}"
            )
            evidence = {
                "date": local_date,
                "chain_id": chain_id,
                "count": max(len(chain_items), len(chain_task_ids)),
                "task_ids": list(chain_task_ids),
                "items": chain_items,
            }
            _add_anomaly(
                f"repeated_replacement|{local_date}|{chain_id}",
                "repeated_replacement",
                "clue",
                evidence,
                f"连续换牌 {evidence['count']} 次，可能精力低或有情绪卡点，仅作讨论线索，不是诊断。",
            )
    elif len(today_rejections) >= 2:
        # 纯 DB 回溯：将今日 30 分钟时间窗内连续换牌聚成一条链
        chains: List[List[Dict[str, Any]]] = []
        current_chain: List[Dict[str, Any]] = []
        prev_dt: Optional[datetime] = None
        for r in today_rejections:
            dt = _parse_iso_dt(r.get("timestamp"))
            if (
                current_chain
                and prev_dt is not None
                and dt is not None
                and (dt - prev_dt) <= timedelta(minutes=30)
            ):
                current_chain.append(r)
            else:
                if len(current_chain) >= 2:
                    chains.append(current_chain)
                current_chain = [r]
            prev_dt = dt
        if len(current_chain) >= 2:
            chains.append(current_chain)
        for ch in chains:
            chain_id = f"chain-{ch[0]['task_id']}"
            items = [
                {
                    "rejection_id": r["id"],
                    "task_id": r["task_id"],
                    "category": r.get("category"),
                    "reason": r.get("reason"),
                    "timestamp": r.get("timestamp"),
                }
                for r in ch
            ]
            evidence = {
                "date": local_date,
                "chain_id": chain_id,
                "count": len(items),
                "task_ids": [r["task_id"] for r in ch],
                "items": items,
            }
            _add_anomaly(
                f"repeated_replacement|{local_date}|{chain_id}",
                "repeated_replacement",
                "clue",
                evidence,
                f"连续换牌 {len(items)} 次，可能精力低或有情绪卡点，仅作讨论线索，不是诊断。",
            )

    # 2) same_day_refusal_spike
    combined_events: List[Dict[str, Any]] = []
    for r in today_rejections:
        combined_events.append(
            {
                "source": "task_rejection_log",
                "event_id": r["id"],
                "task_id": r["task_id"],
                "category": r.get("category"),
                "reason": r.get("reason"),
                "timestamp": r.get("timestamp"),
            }
        )
    for f in today_refusal_feedbacks:
        combined_events.append(
            {
                "source": "task_feedback_events",
                "event_id": f["id"],
                "task_id": f["task_id"],
                "category": f.get("category"),
                "reason": f.get("reason_detail") or f.get("reason_category") or f.get("event_type"),
                "event_type": f.get("event_type"),
                "timestamp": f.get("created_at"),
            }
        )

    by_task: Dict[int, List[Dict[str, Any]]] = {}
    by_category: Dict[str, List[Dict[str, Any]]] = {}
    for ev in combined_events:
        tid = ev.get("task_id")
        if isinstance(tid, int) and tid > 0:
            by_task.setdefault(tid, []).append(ev)
        cat = ev.get("category")
        if isinstance(cat, str) and cat.strip():
            by_category.setdefault(cat.strip(), []).append(ev)

    for tid, evs in sorted(by_task.items()):
        if len(evs) >= 2:
            evidence = {
                "date": local_date,
                "subject": f"task:{tid}",
                "task_id": tid,
                "count": len(evs),
                "rejection_ids": [e["event_id"] for e in evs if e["source"] == "task_rejection_log"],
                "feedback_event_ids": [e["event_id"] for e in evs if e["source"] == "task_feedback_events"],
                "items": evs,
            }
            _add_anomaly(
                f"same_day_refusal_spike|{local_date}|task:{tid}",
                "same_day_refusal_spike",
                "clue",
                evidence,
                f"任务 #{tid} 今日被拒绝或跳过 {len(evs)} 次，可能精力低或任务颗粒度不合适，仅作讨论线索，不是诊断。",
            )

    for cat, evs in sorted(by_category.items()):
        if len(evs) >= 2:
            evidence = {
                "date": local_date,
                "subject": f"category:{cat}",
                "category": cat,
                "count": len(evs),
                "rejection_ids": [e["event_id"] for e in evs if e["source"] == "task_rejection_log"],
                "feedback_event_ids": [e["event_id"] for e in evs if e["source"] == "task_feedback_events"],
                "items": evs,
            }
            _add_anomaly(
                f"same_day_refusal_spike|{local_date}|category:{cat}",
                "same_day_refusal_spike",
                "clue",
                evidence,
                f"类别 {cat} 今日被拒绝或跳过 {len(evs)} 次，可能精力低或有情绪阻力，仅作讨论线索，不是诊断。",
            )

    if len(combined_events) >= 3:
        evidence = {
            "date": local_date,
            "subject": "total",
            "count": len(combined_events),
            "rejection_ids": [e["event_id"] for e in combined_events if e["source"] == "task_rejection_log"],
            "feedback_event_ids": [e["event_id"] for e in combined_events if e["source"] == "task_feedback_events"],
            "items": combined_events,
        }
        _add_anomaly(
            f"same_day_refusal_spike|{local_date}|total",
            "same_day_refusal_spike",
            "clue",
            evidence,
            f"今日累计拒绝或跳过 {len(combined_events)} 次，可能精力低或有情绪卡点，仅作讨论线索，不是诊断。",
        )

    return anomalies


def _persist_detected_anomalies(
    conn, anomalies: List[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """把检测到的异常幂等写入 ``m05_anomaly_events``，返回本次新写入的线索列表。"""
    if not anomalies or not _m05_table_exists(conn, "m05_anomaly_events"):
        return []
    newly_inserted: List[Dict[str, Any]] = []
    for item in anomalies:
        row_id, inserted_new = gacha_repo.insert_m05_anomaly(
            conn,
            anomaly_key=item["anomaly_key"],
            anomaly_type=item["anomaly_type"],
            severity=item["severity"],
            evidence_json=item["evidence_json"],
            summary=item["summary"],
            created_at=item["created_at"],
        )
        if inserted_new and row_id > 0:
            copied = dict(item)
            copied["id"] = row_id
            newly_inserted.append(copied)
    return newly_inserted


def record_m05_feedback(
    conn, payload: Dict[str, Any]
) -> Tuple[Optional[Dict[str, Any]], Optional[str], int]:
    """校验并幂等持久化 M05 显式反馈记录。"""
    if not isinstance(payload, dict):
        return None, "Invalid JSON object", 400

    task_id = payload.get("task_id")
    if type(task_id) is not int or task_id <= 0:
        return None, "Invalid or missing task_id", 400

    event_type = payload.get("event_type")
    if not isinstance(event_type, str) or event_type not in M05_EVENT_TYPES:
        return None, "Invalid event_type", 400

    selected_reason = payload.get("selected_reason")
    if (
        not isinstance(selected_reason, str)
        or selected_reason not in VALID_M05_FEEDBACK_REASONS
    ):
        return None, "Invalid or missing selected_reason", 400

    event_id = payload.get("event_id")
    if event_id is not None and (type(event_id) is not int or event_id <= 0):
        return None, "Invalid event_id", 400

    raw_cat = payload.get("reason_category")
    if raw_cat is None:
        reason_category = (
            "no_explicit_reason"
            if selected_reason == "dont_know_just_unwilling"
            else selected_reason
        )
    else:
        if (
            not isinstance(raw_cat, str)
            or not raw_cat.strip()
            or len(raw_cat.strip()) > 64
            or _M05_CONTROL_CHARS.search(raw_cat)
        ):
            return None, "Invalid reason_category", 400
        reason_category = raw_cat.strip()

    raw_note = payload.get("note")
    clean_note: Optional[str] = None
    if raw_note is not None:
        if not isinstance(raw_note, str):
            return None, "Invalid note", 400
        stripped_note = _M05_CONTROL_CHARS.sub("", raw_note).strip()
        if len(stripped_note) > M05_MAX_NOTE_LENGTH:
            return None, "Note too long", 400
        clean_note = stripped_note or None

    raw_ctx = payload.get("prompt_context")
    ctx_json: Optional[str] = None
    if raw_ctx is not None:
        if not isinstance(raw_ctx, dict):
            return None, "Invalid prompt_context", 400
        ctx_json = json.dumps(raw_ctx, ensure_ascii=False, sort_keys=True)
        if len(ctx_json) > 2000:
            return None, "prompt_context too long", 400

    if not _m05_table_exists(conn, "m05_feedback_prompts"):
        return None, "M05 feedback table missing", 500

    now_iso = datetime.now().isoformat()
    row_id, inserted_new = gacha_repo.insert_m05_feedback(
        conn,
        event_id=event_id,
        task_id=task_id,
        event_type=event_type,
        selected_reason=selected_reason,
        reason_category=reason_category,
        note=clean_note,
        prompt_context_json=ctx_json,
        created_at=now_iso,
    )
    if row_id <= 0:
        return None, "Failed to persist m05 feedback", 500

    return (
        {
            "saved": True,
            "id": row_id,
            "duplicate": not inserted_new,
            "event_id": event_id,
            "task_id": task_id,
            "event_type": event_type,
            "selected_reason": selected_reason,
            "reason_category": reason_category,
        },
        None,
        201 if inserted_new else 200,
    )


def get_anomalies(conn, days: int = 7) -> Dict[str, Any]:
    """只读返回近期 M05 异常线索与结构化统计（供 Agent 工作台导出）。"""
    safe_days = max(1, min(int(days), 90))
    now_dt = datetime.now()
    since_dt = (now_dt - timedelta(days=safe_days - 1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    since = since_dt.isoformat()

    anomalies_raw = gacha_repo.list_m05_anomalies(conn, since, limit=200)
    anomalies: List[Dict[str, Any]] = []
    for row in anomalies_raw:
        item = dict(row)
        try:
            item["evidence"] = json.loads(item.get("evidence_json") or "{}")
        except (TypeError, ValueError):
            item["evidence"] = {}
        anomalies.append(item)

    rejections = gacha_repo.query_recent_rejections(conn, since, limit=500)
    feedbacks = gacha_repo.query_recent_feedback_events(conn, since, limit=500)
    refusal_feedbacks = [
        f for f in feedbacks if f.get("event_type") in ("skip_task", "refuse")
    ]

    by_date: Dict[str, int] = {}
    by_category: Dict[str, int] = {}
    by_reason: Dict[str, int] = {}
    rejection_ids: List[int] = []
    feedback_event_ids: List[int] = []

    for r in rejections:
        d = str(r.get("timestamp") or "")[:10]
        if d:
            by_date[d] = by_date.get(d, 0) + 1
        cat = str(r.get("category") or "unclassified")
        by_category[cat] = by_category.get(cat, 0) + 1
        rsn = str(r.get("reason") or "unknown")
        by_reason[rsn] = by_reason.get(rsn, 0) + 1
        rejection_ids.append(int(r["id"]))

    for f in refusal_feedbacks:
        d = str(f.get("created_at") or "")[:10]
        if d:
            by_date[d] = by_date.get(d, 0) + 1
        cat = str(f.get("category") or "unclassified")
        by_category[cat] = by_category.get(cat, 0) + 1
        rsn = str(f.get("reason_detail") or f.get("reason_category") or "unknown")
        by_reason[rsn] = by_reason.get(rsn, 0) + 1
        feedback_event_ids.append(int(f["id"]))

    return {
        "days": safe_days,
        "generated_at": now_dt.isoformat(),
        "anomalies": anomalies,
        "statistics": {
            "total_anomalies": len(anomalies),
            "total_rejections": len(rejections),
            "total_refusal_feedbacks": len(refusal_feedbacks),
            "by_date": by_date,
            "by_category": by_category,
            "by_reason": by_reason,
            "rejection_event_ids": rejection_ids,
            "feedback_event_ids": feedback_event_ids,
        },
    }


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

    session_id = data.get("session_id")
    if session_id is not None:
        if (
            not isinstance(session_id, str)
            or len(session_id) > 128
            or _M05_CONTROL_CHARS.search(session_id)
        ):
            return None, "Invalid session_id", 400

    energy = data.get("energy", "medium")
    hide_today = data.get("hide_today", False)
    allow_repeat = data.get("allow_repeat_replaced", False)

    tasks = _available_tasks(conn)
    row_info = conn.execute("PRAGMA table_info(tasks)").fetchall()
    if any(r[1] == "is_archived" for r in row_info):
        target_row = conn.execute(
            "SELECT is_archived FROM tasks WHERE id = ?", (task_id,)
        ).fetchone()
        if target_row is not None and target_row["is_archived"]:
            return None, "Archived task cannot be replaced", 400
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

    now_dt = datetime.now()
    rejection_log_id = record_rejection(conn, task_id, reason, pool_id, 30)
    if _m05_table_exists(conn, "m05_feedback_prompts"):
        gacha_repo.insert_m05_feedback(
            conn,
            event_id=rejection_log_id,
            task_id=task_id,
            event_type="replace",
            selected_reason=reason,
            reason_category=(
                "no_explicit_reason"
                if reason == "dont_know_just_unwilling"
                else reason
            ),
            note=None,
            prompt_context_json=json.dumps(
                {
                    "pool": pool_id,
                    "hide_today": hide_today,
                    "allow_repeat_replaced": allow_repeat,
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
            created_at=now_dt.isoformat(),
        )
    record_draw(conn, selected["id"])
    if hide_today:
        until = (now_dt + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        ).isoformat()
        gacha_repo.hide_task_until(conn, task_id, until, now_dt.isoformat())

    chain_ids = list(replaced_raw or []) + [task_id]
    detected = detect_anomalies(
        conn, now=now_dt, chain_task_ids=chain_ids, session_id=session_id
    )
    newly_inserted = _persist_detected_anomalies(conn, detected)

    response: Dict[str, Any] = {
        "task": row_to_dict(selected),
        "replaced": task_id,
        "reason": reason,
        "rejection_log_id": rejection_log_id,
    }
    if newly_inserted:
        first_new = newly_inserted[0]
        response["anomaly_hint"] = {
            "anomaly_key": first_new["anomaly_key"],
            "anomaly_type": first_new["anomaly_type"],
            "message": "最近换牌有点多，想聊聊是什么卡住了吗？",
            "summary": first_new["summary"],
        }

    return response, None, 200


def persist_refusal_anomalies(
    conn, now: Optional[datetime] = None
) -> Optional[Dict[str, Any]]:
    """在 skip_task / refuse 反馈写入后检测并幂等持久化当日拒绝激增线索。

    仅处理 ``same_day_refusal_spike``，不触发无关的 ``repeated_replacement``；
    仅当本次新写入异常线索时返回中性低打扰 ``anomaly_hint``。
    """
    now_dt = now if isinstance(now, datetime) else datetime.now()
    detected = [
        item
        for item in detect_anomalies(conn, now=now_dt)
        if item.get("anomaly_type") == "same_day_refusal_spike"
    ]
    newly_inserted = _persist_detected_anomalies(conn, detected)
    if not newly_inserted:
        return None
    first_new = newly_inserted[0]
    return {
        "anomaly_key": first_new["anomaly_key"],
        "anomaly_type": first_new["anomaly_type"],
        "message": "今天跳过或拒绝的次数有点多，想聊聊是什么卡住了吗？",
        "summary": first_new["summary"],
    }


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


def get_anomalies_action(days: int = 7) -> Dict[str, Any]:
    from server.repositories.db import service_transaction

    with service_transaction(commit=False) as conn:
        return get_anomalies(conn, days=days)


def record_m05_feedback_action(
    payload: Dict[str, Any]
) -> Tuple[Optional[Dict[str, Any]], Optional[str], int]:
    from server.repositories.db import service_transaction

    with service_transaction() as conn:
        return record_m05_feedback(conn, payload)


__all__ = [
    "DefaultGachaAlgo",
    "GachaAlgo",
    "M05_EVENT_TYPES",
    "POOLS",
    "POOL_ORDER",
    "TIME_RANGES",
    "VALID_M05_FEEDBACK_REASONS",
    "VALID_REPLACE_REASONS",
    "WeightInputs",
    "care_draw_task",
    "care_draw_task_action",
    "detect_anomalies",
    "draw_from_tasks",
    "draw_task",
    "draw_task_action",
    "filter_pool",
    "get_anomalies",
    "get_anomalies_action",
    "get_pools_detail",
    "get_pools_detail_action",
    "get_statistics",
    "get_statistics_action",
    "list_pools",
    "persist_refusal_anomalies",
    "pool_id_for_minutes",
    "record_draw",
    "record_issuance",
    "record_m05_feedback",
    "record_m05_feedback_action",
    "record_rejection",
    "replace_task",
    "replace_task_action",
    "row_to_dict",
]
