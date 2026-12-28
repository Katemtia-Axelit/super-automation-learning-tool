"""server.services.agent_policy - 只读的 Agent 策略存储 (policy store).

用途
----
正式产品 P0「第一次启动引导卡」需要回答一个问题：**用户是否已经拥有一份
经过本人明确批准的初始策略？** 如果没有，正式界面必须停在引导流程里，
不得解锁普通抽卡。

本模块只做 *读取* 与 *校验*：

- 默认只读 ``<project_root>/data/agent-policy/latest.json``
- 永远不创建、不写入、不修复该目录或文件
- 任何异常（缺失 / JSON 损坏 / schema 不符 / 缺少显式批准字段）都视为
  **尚未完成初始化**（fail closed）

canonical schema (``latest.json``)
---------------------------------
::

    {
      "schema_version": 1,          # 必须存在且严格等于整数 POLICY_SCHEMA_VERSION
      "version": "2026-10-21.1",    # 必须是无空白的纯文本字符串
      "approved_by_user": true,     # 显式批准：布尔 True 或非空字符串（数字不算）
      "approved_at": "2026-10-21T12:00:00Z",   # 必须可解析的 ISO-8601 带时区时间
      ...                           # 其余业务字段（自由任务时长等）由 Publisher 写入
    }

严格性要点（LT_BOOTSTRAP_G1_BROWSER_QA_20261022_B 收紧）：

- ``schema_version`` 必须是 **严格的整数 1**。``true`` / ``false`` 虽是
  ``int`` 的子类但被显式排除，``1.0``（float）与 ``"1"``（str）同样拒绝。
- ``approved_at`` 必须能被 ``datetime.fromisoformat`` 真实解析，且必须
  带时区信息（否则会把本地时间当成 UTC 判定）。纯空白 / 非字符串 /
  含控制字符 / 明显未来时间一律拒绝——"仅凭无效字符串构成批准日期"
  不再可能。
- ``approved_by_user`` 只接受布尔 ``True`` 或非空字符串；数字 ``1`` /
  ``0`` 不构成显式批准。
- ``version`` 必须是无控制字符、长度受限的纯文本。

只有当上述四项全部合法时，``read_policy_status`` 才返回
``initialized=True``。其余情况一律返回 ``initialized=False`` 并附带一个
*安全的* 状态码（不含路径、不含内容），供前端做 fail-closed 决策。

安全约束
--------
- 不返回策略内容本身（可能包含用户隐私）。
- 不返回文件系统绝对路径。
- 不写入 ``data/agent-policy/``、``data/task_publisher.db``、
  ``config/config.json``、``src/notes/**``。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

#: ``latest.json`` 必须声明的 schema 版本。
POLICY_SCHEMA_VERSION = 1

#: 策略文件名的固定约定。
POLICY_FILENAME = "latest.json"

#: 策略目录相对项目根的默认位置。
DEFAULT_POLICY_DIRNAME = os.path.join("data", "agent-policy")

#: 允许的批准时间超前量（时钟漂移容忍上限）。
APPROVED_AT_FUTURE_TOLERANCE = timedelta(days=1)

#: 禁止出现在自由文本字段中的控制字符。
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")

#: 自由文本字段的长度上限（防止超长 / 注入式载荷）。
MAX_VERSION_LENGTH = 64
MAX_APPROVAL_LENGTH = 128

# --- 安全状态码（不泄露路径 / 内容） -------------------------------------
STATUS_OK = "ok"
STATUS_MISSING = "missing"
STATUS_UNREADABLE = "unreadable"
STATUS_INVALID_JSON = "invalid_json"
STATUS_INVALID_SHAPE = "invalid_shape"
STATUS_SCHEMA_MISMATCH = "schema_mismatch"
STATUS_MISSING_VERSION = "missing_version"
STATUS_INVALID_VERSION = "invalid_version"
STATUS_MISSING_APPROVED_AT = "missing_approved_at"
STATUS_INVALID_APPROVED_AT = "invalid_approved_at"
STATUS_NOT_APPROVED = "not_approved"


def default_policy_dir(project_root: str) -> str:
    """返回项目根下的默认策略目录（绝对路径）。

    ``project_root`` 通常来自 ``app.config['_project_root']``。
    """
    root = os.path.abspath(project_root)
    return os.path.join(root, DEFAULT_POLICY_DIRNAME)


def _is_explicit_approval(value: Any) -> bool:
    """判断 ``approved_by_user`` 是否构成 *显式* 批准。

    接受 ``True``（布尔字面量）或非空字符串（如 ``"user"``）。
    拒绝缺失、``None``、``False``、空字符串，以及任何数字类型
    （含 ``1`` / ``0``）——``True`` 之外的"真值"都不是显式批准。
    注意 ``isinstance(True, int)`` 在 Python 中为真，故必须先判定
    布尔，再显式排除 ``int``。
    """
    if value is True:
        return True
    if value is False:
        return False
    if isinstance(value, str) and value.strip():
        if len(value) > MAX_APPROVAL_LENGTH:
            return False
        # 字符串批准人不得包含控制字符（拒绝伪造 / 注入式载荷）。
        return not _CONTROL_CHARS.search(value)
    # 数字（int / float / Decimal 等）一律不构成显式批准。
    return False


def _non_empty_str(value: Any) -> bool:
    """是否为不含控制字符的非空字符串。"""
    if not isinstance(value, str):
        return False
    if not value.strip():
        return False
    return not _CONTROL_CHARS.search(value)


def _valid_schema_version(value: Any) -> bool:
    """``schema_version`` 必须是 *严格* 的整数 ``1``。

    严格性要点：
    - ``True`` / ``False`` 是 ``bool``，而 ``bool`` 是 ``int`` 的子类，
      因此必须显式排除，否则 ``schema_version: true`` 会冒充整数 1。
    - ``1.0``（浮点）不是整数类型，同样拒绝。
    - ``"1"``（字符串）拒绝。
    """
    if isinstance(value, bool):
        return False
    if not isinstance(value, int):
        return False
    return value == POLICY_SCHEMA_VERSION


def _parse_approved_at(value: Any) -> Optional[datetime]:
    """解析 ``approved_at`` 为带时区的 datetime；不可信则返回 ``None``。

    只接受 ISO-8601 风格字符串，且必须能被真实解析。拒绝：
    - 非字符串（数字 / 布尔 / None）
    - 空字符串 / 纯空白
    - 含控制字符的字符串
    - 无法被 ``datetime.fromisoformat`` 解析的字符串
    - 无时区信息的时间戳（避免把本地时间当成 UTC 判定）
    """
    if not isinstance(value, str):
        return None
    if not value.strip():
        return None
    if _CONTROL_CHARS.search(value):
        return None
    text = value.strip()
    # Python 3.10 的 fromisoformat 不接受末尾 "Z"，这里显式归一化。
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        # 无时区信息 → 不可信，拒绝。
        return None
    return parsed


def _approved_at_is_plausible(parsed: datetime) -> bool:
    """批准时间不得明显晚于当前时间（容忍 1 天时钟漂移）。

    这挡不住"手工伪造一个过去的合法时间戳"，但能挡住明显的
    ``2999-12-31`` 之类的不可信 shape。
    """
    now = datetime.now(timezone.utc)
    return parsed <= now + APPROVED_AT_FUTURE_TOLERANCE


def validate_policy_document(doc: Any) -> Dict[str, Any]:
    """校验已解析的策略文档。

    返回 ``{"initialized": bool, "version": Optional[str], "status": str,
    "reason": str}``。不抛异常，不返回原始内容。
    """
    if not isinstance(doc, dict):
        return _result(False, None, STATUS_INVALID_SHAPE, "policy_root_not_object")

    if "schema_version" not in doc:
        return _result(False, None, STATUS_SCHEMA_MISMATCH, "schema_version_missing")
    if not _valid_schema_version(doc.get("schema_version")):
        # 覆盖 true / false / 1.0 / "1" / 99 等所有非严格情形。
        return _result(False, None, STATUS_SCHEMA_MISMATCH, "schema_version_mismatch")

    version = doc.get("version")
    if version is None:
        return _result(False, None, STATUS_MISSING_VERSION, "version_missing")
    if not _non_empty_str(version):
        return _result(False, None, STATUS_INVALID_VERSION, "version_not_plain_text")
    if len(version.strip()) > MAX_VERSION_LENGTH:
        return _result(False, None, STATUS_INVALID_VERSION, "version_too_long")

    if "approved_at" not in doc:
        return _result(False, None, STATUS_MISSING_APPROVED_AT, "approved_at_missing")
    approved_at = _parse_approved_at(doc.get("approved_at"))
    if approved_at is None:
        # 空字符串 / 纯空白 / 非字符串 / 不可解析 / 无时区 → 不可信。
        return _result(False, None, STATUS_INVALID_APPROVED_AT, "approved_at_not_trustworthy")
    if not _approved_at_is_plausible(approved_at):
        return _result(False, None, STATUS_INVALID_APPROVED_AT, "approved_at_implausible")

    if not _is_explicit_approval(doc.get("approved_by_user")):
        return _result(False, None, STATUS_NOT_APPROVED, "approved_by_user_missing")

    return _result(True, version.strip(), STATUS_OK, "approved")


def read_policy_status(policy_dir: str) -> Dict[str, Any]:
    """读取并校验策略目录中的 ``latest.json``。

    - 目录或文件不存在 → ``initialized=False`` / ``status='missing'``
    - 文件不可读 / JSON 损坏 → ``initialized=False``（fail closed）
    - schema 不符 / 缺少显式批准 → ``initialized=False``

    本函数 **绝不** 创建目录或文件。
    """
    if not policy_dir:
        return _result(False, None, STATUS_MISSING, "policy_dir_not_configured")

    policy_path = os.path.join(policy_dir, POLICY_FILENAME)
    if not os.path.isfile(policy_path):
        return _result(False, None, STATUS_MISSING, "latest_json_absent")

    try:
        with open(policy_path, "r", encoding="utf-8") as handle:
            raw = handle.read()
    except (OSError, UnicodeDecodeError):
        return _result(False, None, STATUS_UNREADABLE, "latest_json_unreadable")

    try:
        doc = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return _result(False, None, STATUS_INVALID_JSON, "latest_json_not_valid_json")

    return validate_policy_document(doc)


def _result(
    initialized: bool,
    version: Optional[str],
    status: str,
    reason: str,
) -> Dict[str, Any]:
    """构造统一的、安全的返回结构。"""
    return {
        "initialized": bool(initialized),
        "version": version if initialized else None,
        "status": status,
        "reason": reason,
    }


# --- 服务端权威闸门 (LT_BOOTSTRAP_G1_BROWSER_QA_20261022_B) --------------
#
# 威胁模型（务必与 Handoff 一致）：
# 前端 bootstrap-first-card.js 的 fetch / click 守卫属于 **UI 层**，
# 只在真实浏览器里、且脚本成功加载时生效。任何直接 HTTP 客户端
# （curl / 另一个标签页里的裸 fetch / 被改过的前端）都能绕过它。
# 下面的闸门是**服务端**限制：它在 Flask 的 before_request 上重新判定，
# 不依赖前端是否诚实。
#
# 默认 **关闭**（见 app_factory.py 的说明）：现有业务特征套件在合成根里
# 不带策略地直接 POST /api/gacha/*、/api/timer/*、/api/tasks/*，
# 默认开启会让它们全部失败。设置 SAL_ENFORCE_AGENT_POLICY=1 才启用。

#: 初始化完成前必须拒绝写请求的路径前缀（服务端权威）。
BLOCKED_WRITE_PREFIXES = (
    "/api/gacha",
    "/api/timer",
    "/api/tasks",
)

#: 闸门拒绝写请求时使用的 HTTP 状态码（423 Locked）。
LOCKED_STATUS_CODE = 423

#: 控制闸门开关的 app config 键。
ENFORCE_CONFIG_KEY = "_agent_policy_enforce"

#: 启用闸门的环境变量名。
ENFORCE_ENV_VAR = "SAL_ENFORCE_AGENT_POLICY"


def should_block_write(path: str, method: str) -> bool:
    """纯函数：该 ``(path, method)`` 是否应被初始化闸门拒绝。

    只拦 **写** 方法；GET / HEAD / OPTIONS 永不拦截（引导卡仍需读取
    任务、知识库等只读数据）。路径比较使用段边界，避免
    ``/api/gachaxx`` 之类的前缀误伤。
    """
    if not path or not method:
        return False
    if str(method).upper() in ("GET", "HEAD", "OPTIONS"):
        return False
    route = str(path).split("?", 1)[0]
    for prefix in BLOCKED_WRITE_PREFIXES:
        if route == prefix or route.startswith(prefix + "/"):
            return True
    return False


def install_bootstrap_gate(app, policy_dir: str) -> bool:
    """在 app 上安装 ``before_request`` 闸门；返回是否真的安装。

    仅当 ``app.config[ENFORCE_CONFIG_KEY]`` 为真时安装。安装后：
    - 策略有效（``initialized=True``）→ 放行
    - 策略缺失 / 损坏 / 未批准 / 不可读 → 423，且 fail closed
    - 读取本身抛异常 → 同样 423（绝不因异常而放行）
    """
    if not app.config.get(ENFORCE_CONFIG_KEY):
        return False

    from flask import jsonify, request

    @app.before_request
    def _sal_bootstrap_gate():
        if not should_block_write(request.path, request.method):
            return None
        try:
            status = read_policy_status(policy_dir)
            initialized = bool(status.get("initialized"))
            code = status.get("status", "unknown")
        except Exception:  # pragma: no cover - fail closed on any surprise
            initialized, code = False, "unreadable"
        if initialized:
            return None
        return jsonify({
            "error": "bootstrap-locked",
            "initialized": False,
            "status": code,
        }), LOCKED_STATUS_CODE

    return True


# ---------------------------------------------------------------------------
# M05 只读上下文导出 / V1 提案效果预览 / 只读回滚信息
# ---------------------------------------------------------------------------


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone()
    return row is not None


def _read_policy_summary_readonly(policy_dir: str) -> Dict[str, Any]:
    """只读读取当前策略状态与历史版本摘要（绝不返回路径或私密正文）。"""
    status = read_policy_status(policy_dir)
    history_versions: List[Dict[str, Any]] = []
    if policy_dir:
        hist_dir = os.path.join(policy_dir, "history")
        if os.path.isdir(hist_dir):
            for name in sorted(os.listdir(hist_dir)):
                if not name.endswith(".json"):
                    continue
                fpath = os.path.join(hist_dir, name)
                if not os.path.isfile(fpath):
                    continue
                try:
                    with open(fpath, "r", encoding="utf-8") as handle:
                        entry = json.load(handle)
                except (OSError, ValueError, UnicodeDecodeError):
                    continue
                if isinstance(entry, dict):
                    history_versions.append(
                        {
                            "sequence": entry.get("sequence"),
                            "version": entry.get("new_version"),
                            "previous_version": entry.get("previous_version"),
                            "published_at": entry.get("published_at"),
                            "effect_summary": entry.get("effect_summary"),
                        }
                    )
            history_versions.sort(key=lambda item: int(item.get("sequence") or 0))
    return {
        "initialized": bool(status.get("initialized")),
        "version": status.get("version"),
        "status": status.get("status"),
        "reason": status.get("reason"),
        "history_versions": history_versions,
    }


def _describe_weight_changes(weights: Dict[str, float]) -> List[Dict[str, Any]]:
    """把合法 [0,1] 权重转成正交维度的可读效果说明（不报伪系数增减）。"""
    changes: List[Dict[str, Any]] = []
    for key, val in sorted(weights.items()):
        if key.startswith("category:"):
            dim = "category"
            target = key.split(":", 1)[1]
        elif key.startswith("card_type:"):
            dim = "card_type"
            target = key.split(":", 1)[1]
        else:
            dim = "custom"
            target = key

        if val == 0.0:
            effect = "暂停抽取该维度"
        elif val == 1.0:
            effect = "维持中性基准"
        else:
            effect = f"相对基准降低抽取倾向（比例 {val}，合法域 [0, 1]）"
        changes.append(
            {
                "key": key,
                "dimension": dim,
                "target": target,
                "weight": val,
                "effect": effect,
            }
        )
    return changes


def build_agent_context(
    policy_dir: str, db_path: Optional[str], days: int = 7
) -> Dict[str, Any]:
    """只读组装 Agent 对话上下文（全历史摘要 + 最近 N 天事件 + 策略版本）。

    绝不创建目录或数据库，绝不返回路径、密钥或笔记正文。
    """
    safe_days = max(1, min(int(days), 90))
    now_dt = datetime.now()
    since_dt = (now_dt - timedelta(days=safe_days - 1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    since = since_dt.isoformat()

    policy_summary = _read_policy_summary_readonly(policy_dir)

    all_time_summary: Dict[str, Any] = {
        "total_draws": 0,
        "total_accepted": 0,
        "total_rejections": 0,
        "rejection_reasons": {},
        "m05_anomaly_count": 0,
        "m05_feedback_count": 0,
        "task_feedback_event_count": 0,
    }
    recent_events: Dict[str, List[Dict[str, Any]]] = {
        "rejections": [],
        "anomalies": [],
        "m05_feedback": [],
        "task_feedback_events": [],
    }
    task_feedback_breakdown: Dict[str, int] = {}
    sources: List[str] = ["policy_status", "policy_history"]
    db_available = False

    if db_path and isinstance(db_path, str) and os.path.isfile(db_path):
        conn: Optional[sqlite3.Connection] = None
        try:
            abs_db = os.path.abspath(db_path)
            conn = sqlite3.connect(f"file:{abs_db}?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            db_available = True

            if _table_exists(conn, "gacha_records"):
                sources.append("gacha_records")
                all_time_summary["total_draws"] = int(
                    conn.execute(
                        "SELECT COUNT(*) AS n FROM gacha_records WHERE refusal_reason IS NULL"
                    ).fetchone()["n"]
                )
                all_time_summary["total_accepted"] = int(
                    conn.execute(
                        "SELECT COUNT(*) AS n FROM gacha_records "
                        "WHERE refusal_reason IS NULL AND accepted = 1"
                    ).fetchone()["n"]
                )

            has_tasks = _table_exists(conn, "tasks")
            if _table_exists(conn, "task_rejection_log"):
                sources.append("task_rejection_log")
                all_time_summary["total_rejections"] = int(
                    conn.execute("SELECT COUNT(*) AS n FROM task_rejection_log").fetchone()["n"]
                )
                for r in conn.execute(
                    "SELECT reason, COUNT(*) AS cnt FROM task_rejection_log GROUP BY reason"
                ).fetchall():
                    all_time_summary["rejection_reasons"][str(r["reason"])] = int(r["cnt"])
                if has_tasks:
                    rej_rows = conn.execute(
                        "SELECT r.id, r.task_id, r.reason, r.timestamp, t.category AS category "
                        "FROM task_rejection_log r LEFT JOIN tasks t ON t.id = r.task_id "
                        "WHERE r.timestamp >= ? ORDER BY r.timestamp DESC, r.id DESC LIMIT 200",
                        (since,),
                    ).fetchall()
                else:
                    rej_rows = conn.execute(
                        "SELECT id, task_id, reason, timestamp, NULL AS category "
                        "FROM task_rejection_log WHERE timestamp >= ? "
                        "ORDER BY timestamp DESC, id DESC LIMIT 200",
                        (since,),
                    ).fetchall()
                recent_events["rejections"] = [
                    {
                        "id": int(r["id"]),
                        "task_id": int(r["task_id"]),
                        "category": r["category"],
                        "reason": r["reason"],
                        "timestamp": r["timestamp"],
                    }
                    for r in rej_rows
                ]

            if _table_exists(conn, "m05_anomaly_events"):
                sources.append("m05_anomaly_events")
                all_time_summary["m05_anomaly_count"] = int(
                    conn.execute("SELECT COUNT(*) AS n FROM m05_anomaly_events").fetchone()["n"]
                )
                anom_rows = conn.execute(
                    "SELECT id, anomaly_key, anomaly_type, severity, evidence_json, summary, created_at "
                    "FROM m05_anomaly_events WHERE created_at >= ? "
                    "ORDER BY created_at DESC, id DESC LIMIT 100",
                    (since,),
                ).fetchall()
                for r in anom_rows:
                    try:
                        evidence = json.loads(r["evidence_json"] or "{}")
                    except (TypeError, ValueError):
                        evidence = {}
                    recent_events["anomalies"].append(
                        {
                            "id": int(r["id"]),
                            "anomaly_key": r["anomaly_key"],
                            "anomaly_type": r["anomaly_type"],
                            "severity": r["severity"],
                            "summary": r["summary"],
                            "evidence": evidence,
                            "created_at": r["created_at"],
                        }
                    )

            if _table_exists(conn, "m05_feedback_prompts"):
                sources.append("m05_feedback_prompts")
                all_time_summary["m05_feedback_count"] = int(
                    conn.execute("SELECT COUNT(*) AS n FROM m05_feedback_prompts").fetchone()["n"]
                )
                fb_rows = conn.execute(
                    "SELECT id, event_id, task_id, event_type, selected_reason, "
                    "reason_category, note, created_at "
                    "FROM m05_feedback_prompts WHERE created_at >= ? "
                    "ORDER BY created_at DESC, id DESC LIMIT 200",
                    (since,),
                ).fetchall()
                recent_events["m05_feedback"] = [
                    {
                        "id": int(r["id"]),
                        "event_id": r["event_id"],
                        "task_id": int(r["task_id"]),
                        "event_type": r["event_type"],
                        "selected_reason": r["selected_reason"],
                        "reason_category": r["reason_category"],
                        "note": r["note"],
                        "created_at": r["created_at"],
                    }
                    for r in fb_rows
                ]

            if _table_exists(conn, "task_feedback_events"):
                sources.append("task_feedback_events")
                all_time_summary["task_feedback_event_count"] = int(
                    conn.execute("SELECT COUNT(*) AS n FROM task_feedback_events").fetchone()["n"]
                )
                for r in conn.execute(
                    "SELECT event_type, COUNT(*) AS cnt FROM task_feedback_events GROUP BY event_type"
                ).fetchall():
                    task_feedback_breakdown[str(r["event_type"])] = int(r["cnt"])
                if has_tasks:
                    tfe_rows = conn.execute(
                        "SELECT f.id, f.task_id, f.event_type, f.reason_category, "
                        "f.reason_detail, f.completion_status, f.created_at, t.category AS category "
                        "FROM task_feedback_events f LEFT JOIN tasks t ON t.id = f.task_id "
                        "WHERE f.created_at >= ? ORDER BY f.created_at DESC, f.id DESC LIMIT 200",
                        (since,),
                    ).fetchall()
                else:
                    tfe_rows = conn.execute(
                        "SELECT id, task_id, event_type, reason_category, "
                        "reason_detail, completion_status, created_at, NULL AS category "
                        "FROM task_feedback_events WHERE created_at >= ? "
                        "ORDER BY created_at DESC, id DESC LIMIT 200",
                        (since,),
                    ).fetchall()
                recent_events["task_feedback_events"] = [
                    {
                        "id": int(r["id"]),
                        "task_id": int(r["task_id"]),
                        "category": r["category"],
                        "event_type": r["event_type"],
                        "reason_category": r["reason_category"],
                        "reason_detail": r["reason_detail"],
                        "completion_status": r["completion_status"],
                        "created_at": r["created_at"],
                    }
                    for r in tfe_rows
                ]
        except sqlite3.Error:
            db_available = False
        finally:
            if conn is not None:
                conn.close()

    all_time_summary["task_feedback_breakdown"] = task_feedback_breakdown

    is_empty = (
        all_time_summary["total_draws"] == 0
        and all_time_summary["total_rejections"] == 0
        and all_time_summary["m05_anomaly_count"] == 0
        and all_time_summary["m05_feedback_count"] == 0
        and all_time_summary["task_feedback_event_count"] == 0
    )
    if is_empty:
        completeness = "empty"
    elif db_available:
        completeness = "complete"
    else:
        completeness = "partial"

    payload: Dict[str, Any] = {
        "generated_at": now_dt.replace(microsecond=0).isoformat(),
        "days": safe_days,
        "empty": is_empty,
        "completeness": completeness,
        "sources": sources,
        "privacy_notice": (
            "本上下文仅包含脱敏后的结构化行为摘要与最近事件，不包含本地路径、密钥或知识库笔记正文。"
        ),
        "policy": policy_summary,
        "all_time_summary": all_time_summary,
        "recent_events": recent_events,
    }
    if is_empty:
        payload["guidance"] = (
            "当前尚无真实历史事件记录。请向用户询问他的目标与真实处境，不得虚构或编造历史数据。"
        )
    return payload


def _fallback_validate_and_prepare(
    proposal: Dict[str, Any], policy_dir: str
) -> Tuple[Optional[Dict[str, Any]], Optional[Tuple[str, str]]]:
    """当独立沙箱未复制 ``scripts/`` 时的等价只读 V1 提案校验与预览回退。"""
    if "schema_version" not in proposal:
        return None, ("invalid_schema_version", "提案缺少 schema_version")
    sv = proposal.get("schema_version")
    if isinstance(sv, bool) or not isinstance(sv, int) or sv != POLICY_SCHEMA_VERSION:
        return None, ("invalid_schema_version", "schema_version 必须是严格整数 1")

    version = proposal.get("version")
    if (
        not isinstance(version, str)
        or not version.strip()
        or len(version.strip()) > MAX_VERSION_LENGTH
        or _CONTROL_CHARS.search(version)
    ):
        return None, ("invalid_version", "version 必须是非空合法字符串")

    effect_summary = proposal.get("effect_summary")
    if not isinstance(effect_summary, str) or len(effect_summary.strip()) < 8:
        return None, ("missing_effect_summary", "effect_summary 太短或缺失")
    if len(effect_summary) > 4000 or _CONTROL_CHARS.sub("", effect_summary) != effect_summary:
        return None, ("invalid_effect_summary", "effect_summary 非法")

    raw_weights = proposal.get("weights")
    weights: Dict[str, float] = {}
    if raw_weights is not None:
        if not isinstance(raw_weights, dict):
            return None, ("invalid_weights", "weights 必须是对象")
        for k, v in raw_weights.items():
            if not isinstance(k, str) or not k.strip() or len(k) > 64 or _CONTROL_CHARS.search(k):
                return None, ("invalid_weights", "weights 的键必须是纯文本")
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                return None, ("invalid_weights", "weights 的值必须是数字")
            num = float(v)
            if num != num or num in (float("inf"), float("-inf")) or num < 0.0 or num > 1.0:
                return None, ("invalid_weights", "weights 的值必须落在 [0, 1] 区间")
            weights[k] = num

    reserved = {
        "schema_version", "version", "approved_by_user", "approved_at",
        "approval", "approval_evidence", "authorization_note", "effect_summary",
        "proposal_sha256", "published_policy_sha256", "previous_policy_sha256",
        "weights", "published_at", "trust_boundary", "entry_type", "sequence",
        "previous_version", "new_version", "history_file", "latest_file",
        "policy_document", "entry_file",
    }
    policy_payload = proposal.get("policy")
    if policy_payload is None:
        policy_payload = {}
    if not isinstance(policy_payload, dict):
        return None, ("invalid_policy_payload", "policy 必须是对象")
    for k in policy_payload:
        if not isinstance(k, str) or not k.strip() or len(k) > 64 or _CONTROL_CHARS.search(k):
            return None, ("invalid_policy_payload", "policy 的键必须是纯文本")
        if k.strip().lower() in reserved:
            return None, ("policy_reserved_field_conflict", f"提案 policy 试图覆盖托管字段: {k}")

    canonical = json.dumps(
        proposal, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    digest = hashlib.sha256(canonical).hexdigest()
    current = read_policy_status(policy_dir)
    warnings: List[str] = []
    if not current.get("initialized"):
        warnings.append("current_policy_missing_or_unreadable")
    ignored = [f for f in ("approved_by_user", "approved_at", "approval") if f in proposal]
    if ignored:
        warnings.append("draft_approval_fields_ignored:" + ",".join(ignored))

    return (
        {
            "ok": True,
            "operation": "prepare",
            "proposal_sha256": digest,
            "proposal": {
                "schema_version": POLICY_SCHEMA_VERSION,
                "version": version.strip(),
                "effect_summary": effect_summary,
                "weights": weights,
                "policy": policy_payload,
            },
            "current": current,
            "effect_summary": effect_summary,
            "expected_change": {
                "proposed_version": version.strip(),
                "previous_version": current.get("version"),
                "weights": weights,
                "policy_fields": sorted(policy_payload.keys()),
            },
            "warnings": warnings,
            "authorized": False,
        },
        None,
    )


def preview_policy_proposal(
    proposal: Any, policy_dir: str
) -> Tuple[Dict[str, Any], int]:
    """只读校验并预览 V1 提案效果（调用发布器 prepare，绝不调用 publish）。"""
    if not isinstance(proposal, dict):
        return (
            {
                "ok": False,
                "error": "proposal_not_object",
                "detail": "提案根必须是 JSON 对象",
                "authorized": False,
            },
            400,
        )

    try:
        from scripts import agent_policy_publisher as publisher
    except ImportError:
        prepared, err = _fallback_validate_and_prepare(proposal, policy_dir)
        if err is not None:
            return (
                {
                    "ok": False,
                    "error": err[0],
                    "detail": err[1],
                    "authorized": False,
                },
                400,
            )
    else:
        try:
            prepared = publisher.prepare(proposal, policy_dir=policy_dir)
        except publisher.PublisherError as exc:
            return (
                {
                    "ok": False,
                    "error": exc.code,
                    "detail": exc.detail,
                    "authorized": False,
                },
                400,
            )

    weights = prepared.get("proposal", {}).get("weights") or {}
    weight_changes = _describe_weight_changes(weights)
    current = prepared.get("current") or {}

    return (
        {
            "ok": True,
            "operation": "preview",
            "proposal_sha256": prepared["proposal_sha256"],
            "proposed_version": prepared["proposal"]["version"],
            "current_version": current.get("version"),
            "current_initialized": bool(current.get("initialized")),
            "effect_summary": prepared["effect_summary"],
            "expected_change": prepared["expected_change"],
            "weight_changes": weight_changes,
            "human_summary": (
                "权重值域为 [0, 1]，category: 与 card_type: 正交相乘；"
                "提高某类相对出现频率应将其保持为 1.0 并压低其他类别。"
            ),
            "warnings": prepared.get("warnings") or [],
            "authorized": False,
            "trust_boundary": (
                "仅完成校验与效果预览；需用户明确批准并经受控发布器与批准证据后才能生效。"
            ),
        },
        200,
    )


def read_rollback_info(policy_dir: str) -> Dict[str, Any]:
    """只读查看可回滚版本与发布锁状态（绝不解锁、绝不执行回滚）。"""
    policy_summary = _read_policy_summary_readonly(policy_dir)
    current_version = policy_summary.get("version")

    lock_info: Dict[str, Any] = {
        "locked": False,
        "age_seconds": None,
        "detail": "无发布锁",
    }
    if policy_dir:
        try:
            from scripts import agent_policy_publisher as publisher
        except ImportError:
            lock_path = os.path.join(policy_dir, ".publish.lock")
            if os.path.isfile(lock_path):
                lock_info = {
                    "locked": True,
                    "age_seconds": None,
                    "detail": "锁文件存在（只读查看，不自动解锁）",
                }
        else:
            try:
                raw_lock = publisher.lock_status(policy_dir)
                lock_info = {
                    "locked": bool(raw_lock.get("locked")),
                    "age_seconds": raw_lock.get("age_seconds"),
                    "detail": str(raw_lock.get("detail") or ""),
                }
            except publisher.PublisherError as exc:
                lock_info = {
                    "locked": False,
                    "age_seconds": None,
                    "detail": exc.detail or exc.code,
                }

    all_versions = list(policy_summary.get("history_versions") or [])
    rollback_candidates = [
        item for item in all_versions if item.get("version") != current_version
    ]
    return {
        "ok": True,
        "current": {
            "initialized": policy_summary["initialized"],
            "version": current_version,
            "status": policy_summary["status"],
            "reason": policy_summary["reason"],
        },
        "lock": lock_info,
        "rollback_candidates": rollback_candidates,
        "all_versions": all_versions,
        "auto_rollback": False,
        "trust_boundary": "回滚需由用户明确批准并经受控发布器执行，本接口只提供只读版本信息。",
    }


__all__ = [
    "BLOCKED_WRITE_PREFIXES",
    "DEFAULT_POLICY_DIRNAME",
    "ENFORCE_CONFIG_KEY",
    "ENFORCE_ENV_VAR",
    "LOCKED_STATUS_CODE",
    "POLICY_FILENAME",
    "POLICY_SCHEMA_VERSION",
    "STATUS_INVALID_APPROVED_AT",
    "STATUS_INVALID_JSON",
    "STATUS_INVALID_SHAPE",
    "STATUS_INVALID_VERSION",
    "STATUS_MISSING",
    "STATUS_MISSING_APPROVED_AT",
    "STATUS_MISSING_VERSION",
    "STATUS_NOT_APPROVED",
    "STATUS_OK",
    "STATUS_SCHEMA_MISMATCH",
    "STATUS_UNREADABLE",
    "APPROVED_AT_FUTURE_TOLERANCE",
    "MAX_APPROVAL_LENGTH",
    "MAX_VERSION_LENGTH",
    "build_agent_context",
    "default_policy_dir",
    "install_bootstrap_gate",
    "preview_policy_proposal",
    "read_policy_status",
    "read_rollback_info",
    "should_block_write",
    "validate_policy_document",
]
