"""server.services.exam_bank — 授权本地题库领域逻辑、判分与事务边界。

职责与不变量
------------
1. **事务所有权**：所有写操作通过 :func:`_write_tx` 在单一连接上以
   ``BEGIN IMMEDIATE`` 开启事务并原子提交/回滚（覆盖题目+标签、会话+提示事件、
   作答+M03记录+事件、以及唯一更正链）。
2. **M03 联写**：每次作答在同事务内调用 ``records.append_record(conn, ...)``，
   使用 ``record_type="task_behavior"``、``contribution_status="self_reported"``、
   ``provenance_source="exam_bank"`` 与唯一 ``provenance_ref="exam_attempt:<attempt_id>"``；
   任何异常或错误码都向上传播并整笔回滚（绝不伪造 ``confirmed`` 目标贡献）。
3. **受信任提示状态**：``hint_state`` 由服务端会话状态机持有，仅通过显式
   ``request_hint`` 跃迁为 ``hinted``；拒绝任何客户端自报 ``independent`` /
   ``hint_state``；会话缺失或未知时快照恒为 ``hint_state="unknown"``、
   ``session_trust="missing"``（绝不记为 ``independent``）。
4. **判分与防泄漏**：仅 ``single`` / ``multiple`` / ``boolean`` 且具备可信参考答案时
   自动判分；``short_answer`` / ``essay`` / ``material`` 及缺参考答案题目保持
   ``pending_review``（``is_correct=None``）；绝不采信模型判分作为真值；
   提交作答前严禁返回 ``reference_answer`` 与 ``explanation``。
5. **版权与隔离**：``rights_status="unknown"`` 强制 ``visibility="private"``。
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import random
import re
import sqlite3
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from server.repositories import exam_bank_repo
from server.repositories.db import service_transaction
from server.services import records as records_service

__all__ = [
    "OBJECTIVE_TYPES",
    "PRACTICE_MODES",
    "RIGHTS_STATUSES",
    "SUBJECTIVE_TYPES",
    "VALID_QUESTION_TYPES",
    "ExamBankError",
    "correct_event",
    "correct_event_action",
    "create_session",
    "create_session_action",
    "get_attempt",
    "get_attempt_action",
    "get_session",
    "get_session_action",
    "import_questions",
    "import_questions_action",
    "list_mistakes",
    "list_mistakes_action",
    "list_questions",
    "list_questions_action",
    "request_hint",
    "request_hint_action",
    "submit_attempt",
    "submit_attempt_action",
]

OBJECTIVE_TYPES: Tuple[str, ...] = ("single", "multiple", "boolean")
SUBJECTIVE_TYPES: Tuple[str, ...] = ("short_answer", "essay", "material")
VALID_QUESTION_TYPES: Tuple[str, ...] = OBJECTIVE_TYPES + SUBJECTIVE_TYPES
PRACTICE_MODES: Tuple[str, ...] = ("chapter", "random", "mistake")
RIGHTS_STATUSES: Tuple[str, ...] = (
    "authorized",
    "self_authored",
    "public_domain",
    "unknown",
)
VISIBILITY_VALUES: Tuple[str, ...] = ("private", "workspace", "shared")
GRADING_STATUSES: Tuple[str, ...] = ("graded", "pending_review", "unscored")

_NAMESPACE_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_EXTERNAL_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

_FORBIDDEN_CLIENT_HINT_FIELDS = frozenset(
    {
        "hint_state",
        "hint_state_snapshot",
        "independent",
        "is_independent",
        "session_trust",
        "session_trust_snapshot",
    }
)

_FORBIDDEN_CLIENT_SCORE_FIELDS = frozenset(
    {
        "score",
        "is_correct",
        "grading_status",
        "effective_score",
        "effective_is_correct",
        "effective_grading_status",
        "contribution_status",
        "confirmed",
        "m03_record_id",
    }
)

ERROR_REASON_MAX_LEN = 500


class ExamBankError(Exception):
    """题库领域错误（fail closed，携带稳定错误码与 HTTP 状态码）。"""

    def __init__(self, code: str, message: str = "", *, status_code: int = 400) -> None:
        super().__init__(message or code)
        self.code = code
        self.message = message or code
        self.status_code = int(status_code)


@contextlib.contextmanager
def _write_tx(db_path: Optional[str] = None):
    with service_transaction(db_path, commit=True) as conn:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        yield conn


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _sha256_json(obj: Any) -> str:
    return hashlib.sha256(_canonical_json(obj).encode("utf-8")).hexdigest()


def _clean_text(
    value: Any,
    *,
    field_name: str,
    required: bool = False,
    max_len: int = 4000,
) -> Optional[str]:
    if value is None:
        if required:
            raise ExamBankError(f"{field_name}_required", f"{field_name} is required")
        return None
    if not isinstance(value, str):
        raise ExamBankError(f"{field_name}_invalid", f"{field_name} must be a string")
    if _CONTROL_CHARS.search(value):
        raise ExamBankError(
            f"{field_name}_invalid", f"{field_name} contains control characters"
        )
    text = value.strip()
    if required and not text:
        raise ExamBankError(f"{field_name}_required", f"{field_name} cannot be empty")
    if len(text) > max_len:
        raise ExamBankError(
            f"{field_name}_too_long", f"{field_name} exceeds max length ({max_len})"
        )
    return text or None


def _reject_forged_hint_fields(payload: Dict[str, Any]) -> None:
    present = sorted(k for k in _FORBIDDEN_CLIENT_HINT_FIELDS if k in payload)
    if present:
        raise ExamBankError(
            "forged_hint_state_assertion",
            f"Client cannot assert hint/independence fields: {', '.join(present)}",
            status_code=400,
        )


def _reject_forged_score_fields(payload: Dict[str, Any]) -> None:
    present = sorted(k for k in _FORBIDDEN_CLIENT_SCORE_FIELDS if k in payload)
    if present:
        raise ExamBankError(
            "forged_score_assertion",
            f"Client cannot assert grading/score/confirmation fields: {', '.join(present)}",
            status_code=400,
        )


def _normalize_confidence(value: Any) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ExamBankError(
            "confidence_invalid",
            "confidence must be a number between 0 and 1 (booleans rejected)",
        )
    fval = float(value)
    if not math.isfinite(fval) or fval < 0.0 or fval > 1.0:
        raise ExamBankError(
            "confidence_out_of_range",
            "confidence must be a finite number between 0 and 1",
        )
    return fval


def _normalize_self_evaluation(value: Any) -> Optional[bool]:
    if value is None:
        return None
    if not isinstance(value, bool):
        raise ExamBankError(
            "self_evaluation_invalid",
            "self_evaluation must be a boolean or null",
        )
    return value


def _encode_self_evaluation(value: Optional[bool]) -> Optional[int]:
    if value is None:
        return None
    return 1 if value else 0


def _decode_self_evaluation(value: Any) -> Optional[bool]:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    return None


def _normalize_error_reason(value: Any) -> Optional[str]:
    return _clean_text(
        value,
        field_name="error_reason",
        required=False,
        max_len=ERROR_REASON_MAX_LEN,
    )


def _metadata_is_all_absent(
    confidence: Any,
    self_evaluation: Any,
    error_reason: Any,
) -> bool:
    return confidence is None and self_evaluation is None and error_reason is None


def _normalize_options(qtype: str, raw_options: Any) -> List[Dict[str, str]]:
    if qtype in SUBJECTIVE_TYPES:
        if raw_options is None:
            return []
        if not isinstance(raw_options, list):
            raise ExamBankError("options_invalid", "options must be a list")
        return []

    if qtype == "boolean" and (raw_options is None or raw_options == []):
        return [
            {"key": "true", "text": "正确"},
            {"key": "false", "text": "错误"},
        ]

    if not isinstance(raw_options, list) or not raw_options:
        raise ExamBankError(
            "options_required", f"Objective type {qtype!r} requires non-empty options"
        )

    normalized: List[Dict[str, str]] = []
    seen_keys = set()
    for idx, opt in enumerate(raw_options):
        if isinstance(opt, str):
            key = chr(ord("A") + idx) if idx < 26 else str(idx + 1)
            text = _clean_text(opt, field_name="option_text", required=True, max_len=1000)
        elif isinstance(opt, dict):
            key = _clean_text(opt.get("key"), field_name="option_key", required=True, max_len=32)
            text = _clean_text(
                opt.get("text"), field_name="option_text", required=True, max_len=1000
            )
        else:
            raise ExamBankError("options_invalid", "Each option must be string or {key, text}")
        assert key is not None and text is not None
        if key in seen_keys:
            raise ExamBankError("options_duplicate_key", f"Duplicate option key: {key!r}")
        seen_keys.add(key)
        normalized.append({"key": key, "text": text})
    return normalized


def _normalize_bool_token(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value == 1:
            return "true"
        if value == 0:
            return "false"
    if isinstance(value, str):
        low = value.strip().lower()
        if low in {"true", "t", "1", "yes", "y", "正确", "对"}:
            return "true"
        if low in {"false", "f", "0", "no", "n", "错误", "错"}:
            return "false"
    raise ExamBankError("boolean_answer_invalid", f"Invalid boolean value: {value!r}")


def _normalize_reference_answer(
    qtype: str, raw_ref: Any, options: List[Dict[str, str]]
) -> Any:
    if raw_ref is None:
        return None
    if isinstance(raw_ref, str) and not raw_ref.strip():
        return None

    if qtype == "single":
        ans = _clean_text(raw_ref, field_name="reference_answer", required=True, max_len=128)
        option_keys = {o["key"] for o in options}
        if option_keys and ans not in option_keys:
            raise ExamBankError(
                "reference_answer_invalid",
                f"Single-choice reference {ans!r} not in options {sorted(option_keys)}",
            )
        return ans

    if qtype == "multiple":
        if not isinstance(raw_ref, list) or not raw_ref:
            raise ExamBankError(
                "reference_answer_invalid",
                "Multiple-choice reference_answer must be a non-empty list",
            )
        option_keys = {o["key"] for o in options}
        cleaned = []
        for item in raw_ref:
            k = _clean_text(item, field_name="reference_answer_item", required=True, max_len=128)
            assert k is not None
            if option_keys and k not in option_keys:
                raise ExamBankError(
                    "reference_answer_invalid",
                    f"Multiple-choice reference {k!r} not in options {sorted(option_keys)}",
                )
            cleaned.append(k)
        return sorted(set(cleaned))

    if qtype == "boolean":
        return _normalize_bool_token(raw_ref)

    # short_answer / essay / material: 可保存参考要点供复核，绝不自动判分
    if isinstance(raw_ref, str):
        return _clean_text(raw_ref, field_name="reference_answer", required=False, max_len=4000)
    if isinstance(raw_ref, (dict, list)):
        return raw_ref
    raise ExamBankError("reference_answer_invalid", "Unsupported reference_answer type")


def _normalize_tags(raw_tags: Any) -> List[str]:
    if raw_tags is None:
        return []
    if not isinstance(raw_tags, list):
        raise ExamBankError("tags_invalid", "tags must be a list of strings")
    out: List[str] = []
    seen = set()
    for item in raw_tags:
        tag = _clean_text(item, field_name="tag", required=True, max_len=64)
        assert tag is not None
        if tag not in seen:
            seen.add(tag)
            out.append(tag)
    return out


def _normalize_provenance(raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, dict):
        raise ExamBankError("provenance_required", "provenance object is required")
    source_type = _clean_text(
        raw.get("source_type"), field_name="provenance.source_type", required=True, max_len=64
    )
    source_ref = _clean_text(
        raw.get("source_ref"), field_name="provenance.source_ref", required=True, max_len=256
    )
    imported_at = _clean_text(
        raw.get("imported_at"), field_name="provenance.imported_at", required=False, max_len=64
    ) or datetime.now().isoformat()
    return {
        "source_type": source_type,
        "source_ref": source_ref,
        "imported_at": imported_at,
    }


def _resolve_rights_and_visibility(raw_rights: Any, raw_visibility: Any) -> Tuple[str, str]:
    rights = "unknown" if raw_rights is None else raw_rights
    if not isinstance(rights, str) or rights.strip() not in RIGHTS_STATUSES:
        raise ExamBankError(
            "rights_status_invalid",
            f"rights_status must be one of {RIGHTS_STATUSES}",
        )
    rights = rights.strip()
    if rights == "unknown":
        # 未知版权强制私有，禁止任何共享/公开标记覆盖
        return "unknown", "private"

    if raw_visibility is None:
        return rights, "private"
    if not isinstance(raw_visibility, str) or raw_visibility.strip() not in VISIBILITY_VALUES:
        raise ExamBankError(
            "visibility_invalid", f"visibility must be one of {VISIBILITY_VALUES}"
        )
    return rights, raw_visibility.strip()


def _format_question_redacted(
    row: Dict[str, Any], tags: Sequence[str]
) -> Dict[str, Any]:
    """格式化提交前题目对象 —— 严格剥离 reference_answer 与 explanation。"""
    return {
        "id": int(row["id"]),
        "namespace": row["namespace"],
        "external_id": row["external_id"],
        "question_key": row["question_key"],
        "version": int(row["version"]),
        "chapter": row["chapter"],
        "question_type": row["question_type"],
        "stem": row["stem"],
        "options": json.loads(row["options_json"] or "[]"),
        "has_reference": bool(row.get("has_reference") or row.get("reference_answer_json") is not None),
        "provenance": json.loads(row["provenance_json"] or "{}"),
        "rights_status": row["rights_status"],
        "visibility": row["visibility"],
        "tags": list(tags),
        "created_at": row["created_at"],
    }


def _format_question_revealed(
    row: Dict[str, Any], tags: Sequence[str]
) -> Dict[str, Any]:
    """仅在服务端确认作答已落库后，附加参考答案与解析。"""
    out = _format_question_redacted(row, tags)
    raw_ref = row.get("reference_answer_json")
    out["reference_answer"] = json.loads(raw_ref) if raw_ref is not None else None
    out["explanation"] = row.get("explanation")
    return out


# ---------------------------------------------------------------------------
# 导入（版本化 + 版权/溯源 + 多标签）
# ---------------------------------------------------------------------------

def import_questions(conn, payload: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(payload, dict):
        raise ExamBankError("invalid_payload", "Request body must be a JSON object")

    items = payload.get("items")
    if items is None and "questions" in payload:
        items = payload.get("questions")
    if not isinstance(items, list) or not items:
        raise ExamBankError("items_required", "items must be a non-empty list")

    default_ns = payload.get("default_namespace")
    results: List[Dict[str, Any]] = []
    created_count = 0
    unchanged_count = 0

    for idx, raw_item in enumerate(items):
        if not isinstance(raw_item, dict):
            raise ExamBankError("item_invalid", f"items[{idx}] must be an object")

        ns = raw_item.get("namespace") if raw_item.get("namespace") is not None else default_ns
        if not isinstance(ns, str) or not _NAMESPACE_RE.match(ns.strip()):
            raise ExamBankError(
                "namespace_invalid",
                f"items[{idx}]: namespace must match {_NAMESPACE_RE.pattern}",
            )
        ns = ns.strip()

        ext_id = raw_item.get("external_id")
        if not isinstance(ext_id, str) or not _EXTERNAL_ID_RE.match(ext_id.strip()):
            raise ExamBankError(
                "external_id_invalid",
                f"items[{idx}]: external_id must match {_EXTERNAL_ID_RE.pattern}",
            )
        ext_id = ext_id.strip()
        question_key = f"{ns}:{ext_id}"
        if raw_item.get("question_key") is not None and raw_item.get("question_key") != question_key:
            raise ExamBankError(
                "question_key_mismatch",
                f"items[{idx}]: question_key must equal {question_key!r}",
            )

        version = raw_item.get("version", 1)
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            raise ExamBankError("version_invalid", f"items[{idx}]: version must be >= 1")

        chapter = _clean_text(
            raw_item.get("chapter", ""), field_name="chapter", required=False, max_len=128
        ) or ""
        qtype = raw_item.get("question_type")
        if not isinstance(qtype, str) or qtype not in VALID_QUESTION_TYPES:
            raise ExamBankError(
                "question_type_invalid",
                f"items[{idx}]: question_type must be one of {VALID_QUESTION_TYPES}",
            )

        stem = _clean_text(
            raw_item.get("stem"), field_name="stem", required=True, max_len=8000
        )
        assert stem is not None
        options = _normalize_options(qtype, raw_item.get("options"))
        ref_ans = _normalize_reference_answer(qtype, raw_item.get("reference_answer"), options)
        explanation = _clean_text(
            raw_item.get("explanation"), field_name="explanation", required=False, max_len=8000
        )
        provenance = _normalize_provenance(raw_item.get("provenance"))
        rights_status, visibility = _resolve_rights_and_visibility(
            raw_item.get("rights_status"), raw_item.get("visibility")
        )
        tags = _normalize_tags(raw_item.get("tags"))

        # 幂等与版本冲突指纹（不把 imported_at 时间戳算入内容冲突判定）
        canonical_spec = {
            "question_key": question_key,
            "version": version,
            "chapter": chapter,
            "question_type": qtype,
            "stem": stem,
            "options": options,
            "reference_answer": ref_ans,
            "explanation": explanation,
            "source_type": provenance["source_type"],
            "source_ref": provenance["source_ref"],
            "rights_status": rights_status,
            "visibility": visibility,
            "tags": tags,
        }
        content_hash = _sha256_json(canonical_spec)

        existing = exam_bank_repo.get_question_by_key_version(conn, question_key, version)
        if existing is not None:
            if existing["content_hash"] != content_hash:
                raise ExamBankError(
                    "version_conflict",
                    f"Version conflict for {question_key} v{version}: content differs",
                    status_code=409,
                )
            unchanged_count += 1
            results.append(
                {
                    "id": int(existing["id"]),
                    "question_key": question_key,
                    "version": version,
                    "status": "unchanged",
                    "visibility": existing["visibility"],
                    "rights_status": existing["rights_status"],
                }
            )
            continue

        qid = exam_bank_repo.insert_question(
            conn,
            namespace=ns,
            external_id=ext_id,
            question_key=question_key,
            version=version,
            chapter=chapter,
            question_type=qtype,
            stem=stem,
            options_json=_canonical_json(options),
            reference_answer_json=_canonical_json(ref_ans) if ref_ans is not None else None,
            explanation=explanation,
            provenance_json=_canonical_json(provenance),
            rights_status=rights_status,
            visibility=visibility,
            content_hash=content_hash,
        )
        exam_bank_repo.insert_question_tags(conn, qid, tags)
        created_count += 1
        results.append(
            {
                "id": qid,
                "question_key": question_key,
                "version": version,
                "status": "created",
                "visibility": visibility,
                "rights_status": rights_status,
            }
        )

    return {
        "imported_count": len(results),
        "created_count": created_count,
        "unchanged_count": unchanged_count,
        "items": results,
    }


def import_questions_action(payload: Dict[str, Any]) -> Dict[str, Any]:
    with _write_tx() as conn:
        return import_questions(conn, payload)


# ---------------------------------------------------------------------------
# 题库只读查询（严禁提交前泄题）
# ---------------------------------------------------------------------------

def list_questions(
    conn,
    *,
    chapter: Optional[str] = None,
    tag: Optional[str] = None,
    question_type: Optional[str] = None,
    namespace: Optional[str] = None,
    all_versions: bool = False,
) -> Dict[str, Any]:
    if question_type is not None and question_type not in VALID_QUESTION_TYPES:
        raise ExamBankError("question_type_invalid", "Invalid question_type filter")
    rows = exam_bank_repo.list_latest_questions_redacted(
        conn,
        chapter=chapter.strip() if isinstance(chapter, str) and chapter.strip() else None,
        tag=tag.strip() if isinstance(tag, str) and tag.strip() else None,
        question_type=question_type,
        namespace=namespace.strip() if isinstance(namespace, str) and namespace.strip() else None,
        all_versions=bool(all_versions),
    )
    tag_map = exam_bank_repo.list_tags_for_question_ids(
        conn, [int(r["id"]) for r in rows]
    )
    items = [_format_question_redacted(r, tag_map.get(int(r["id"]), ())) for r in rows]
    return {"count": len(items), "items": items}


def list_questions_action(**kwargs: Any) -> Dict[str, Any]:
    with service_transaction(commit=False) as conn:
        return list_questions(conn, **kwargs)


# ---------------------------------------------------------------------------
# 作答与更正链有效状态推导
# ---------------------------------------------------------------------------

def _effective_attempt_state(
    conn, attempt: Dict[str, Any]
) -> Dict[str, Any]:
    events = exam_bank_repo.list_events_for_attempt(conn, attempt["attempt_id"])
    grading_status = attempt["grading_status"]
    is_correct = attempt["is_correct"]
    score = attempt["score"]
    correction_chain: List[Dict[str, Any]] = []

    for ev in events:
        if ev["event_type"] == "attempt_corrected":
            p = json.loads(ev["payload_json"] or "{}")
            if "corrected_grading_status" in p and p["corrected_grading_status"] is not None:
                grading_status = p["corrected_grading_status"]
            if "corrected_is_correct" in p:
                is_correct = p["corrected_is_correct"]
            if "corrected_score" in p:
                score = p["corrected_score"]
            correction_chain.append(
                {
                    "event_id": ev["event_id"],
                    "correction_of_event_id": ev["correction_of_event_id"],
                    "m03_record_id": ev["m03_record_id"],
                    "reason": p.get("correction_reason"),
                    "review_note": p.get("review_note"),
                    "original_attempt_metadata": p.get("original_attempt_metadata"),
                    "created_at": ev["created_at"],
                }
            )

    root_event = next(
        (ev for ev in events if ev["event_type"] == "attempt_submitted"), None
    )
    latest_event = events[-1] if events else None
    return {
        "attempt_id": attempt["attempt_id"],
        "session_id": attempt["session_id"],
        "question_id": int(attempt["question_id"]),
        "question_key": attempt["question_key"],
        "question_version": int(attempt["question_version"]),
        "submitted_answer": json.loads(attempt["submitted_answer_json"]),
        "original_grading_status": attempt["grading_status"],
        "original_is_correct": attempt["is_correct"],
        "effective_grading_status": grading_status,
        "effective_is_correct": is_correct,
        "effective_score": score,
        "confidence": attempt.get("confidence"),
        "self_evaluation": _decode_self_evaluation(attempt.get("self_evaluation")),
        "error_reason": attempt.get("error_reason"),
        "hint_state_snapshot": attempt["hint_state_snapshot"],
        "session_trust_snapshot": attempt["session_trust_snapshot"],
        "m03_record_id": attempt["m03_record_id"],
        "root_event_id": root_event["event_id"] if root_event else None,
        "latest_event_id": latest_event["event_id"] if latest_event else None,
        "correction_count": len(correction_chain),
        "corrections": correction_chain,
        "created_at": attempt["created_at"],
    }


def list_mistakes(conn) -> Dict[str, Any]:
    attempts = exam_bank_repo.list_wrong_question_ids(conn)
    latest_by_qid: Dict[int, Dict[str, Any]] = {}
    for att in attempts:
        eff = _effective_attempt_state(conn, att)
        latest_by_qid[eff["question_id"]] = eff

    mistake_qids = [
        qid
        for qid, eff in latest_by_qid.items()
        if eff["effective_is_correct"] == 0
    ]
    questions = exam_bank_repo.list_questions_by_ids_redacted(conn, mistake_qids)
    tag_map = exam_bank_repo.list_tags_for_question_ids(conn, mistake_qids)

    items = []
    for q in questions:
        qid = int(q["id"])
        eff = latest_by_qid[qid]
        item = _format_question_redacted(q, tag_map.get(qid, ()))
        item["latest_attempt"] = eff
        items.append(item)

    return {"count": len(items), "items": items}


def list_mistakes_action() -> Dict[str, Any]:
    with service_transaction(commit=False) as conn:
        return list_mistakes(conn)


# ---------------------------------------------------------------------------
# 练习会话 & 提示状态机（章节 / 随机 / 错题）
# ---------------------------------------------------------------------------

def create_session(conn, payload: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(payload, dict):
        raise ExamBankError("invalid_payload", "Request body must be a JSON object")
    _reject_forged_hint_fields(payload)
    _reject_forged_score_fields(payload)

    mode = payload.get("mode")
    if not isinstance(mode, str) or mode not in PRACTICE_MODES:
        raise ExamBankError("mode_invalid", f"mode must be one of {PRACTICE_MODES}")

    chapter = _clean_text(payload.get("chapter"), field_name="chapter", required=False, max_len=128)
    tag = _clean_text(payload.get("tag"), field_name="tag", required=False, max_len=64)

    count = payload.get("count", 10)
    if isinstance(count, bool) or not isinstance(count, int) or count < 1 or count > 100:
        raise ExamBankError("count_invalid", "count must be an integer between 1 and 100")

    if mode == "chapter":
        if not chapter:
            raise ExamBankError("chapter_required", "chapter is required for chapter mode")
        candidates = exam_bank_repo.list_latest_questions_redacted(
            conn, chapter=chapter, tag=tag
        )
        selected = candidates[:count]
    elif mode == "random":
        candidates = exam_bank_repo.list_latest_questions_redacted(
            conn, chapter=chapter, tag=tag
        )
        if len(candidates) <= count:
            selected = list(candidates)
            random.shuffle(selected)
        else:
            selected = random.sample(candidates, count)
    else:  # mistake
        mistakes = list_mistakes(conn)["items"]
        if chapter:
            mistakes = [m for m in mistakes if m["chapter"] == chapter]
        if tag:
            mistakes = [m for m in mistakes if tag in m["tags"]]
        selected_ids = [m["id"] for m in mistakes[:count]]
        selected = exam_bank_repo.list_questions_by_ids_redacted(conn, selected_ids)

    if not selected:
        raise ExamBankError(
            "no_questions_available",
            "No matching questions available for this practice mode",
            status_code=404,
        )

    session_id = str(uuid.uuid4())
    qids = [int(r["id"]) for r in selected]
    exam_bank_repo.insert_session(
        conn,
        session_id=session_id,
        mode=mode,
        chapter_filter=chapter,
        tag_filter=tag,
        question_ids_json=_canonical_json(qids),
    )

    tag_map = exam_bank_repo.list_tags_for_question_ids(conn, qids)
    questions_out = [
        _format_question_redacted(r, tag_map.get(int(r["id"]), ())) for r in selected
    ]
    return {
        "session_id": session_id,
        "mode": mode,
        "chapter": chapter,
        "tag": tag,
        "hint_state": "independent",
        "hint_count": 0,
        "session_trust": "trusted",
        "question_ids": qids,
        "questions": questions_out,
    }


def create_session_action(payload: Dict[str, Any]) -> Dict[str, Any]:
    with _write_tx() as conn:
        return create_session(conn, payload)


def request_hint(conn, session_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(session_id, str) or not session_id.strip():
        raise ExamBankError("session_id_required", "session_id is required")
    if not isinstance(payload, dict):
        raise ExamBankError("invalid_payload", "Request body must be a JSON object")

    question_id = payload.get("question_id")
    if isinstance(question_id, bool) or not isinstance(question_id, int) or question_id <= 0:
        raise ExamBankError("question_id_invalid", "question_id must be a positive integer")

    session = exam_bank_repo.get_session(conn, session_id.strip())
    if session is None:
        raise ExamBankError("session_not_found", "Practice session not found", status_code=404)

    qids = json.loads(session["question_ids_json"] or "[]")
    if question_id not in qids:
        raise ExamBankError(
            "question_not_in_session",
            "Question does not belong to this practice session",
            status_code=400,
        )

    q_redacted = exam_bank_repo.get_question_redacted(conn, question_id)
    if q_redacted is None:
        raise ExamBankError("question_not_found", "Question not found", status_code=404)

    event_id = _clean_text(
        payload.get("event_id"), field_name="event_id", required=False, max_len=128
    ) or str(uuid.uuid4())
    req_hash = _sha256_json(
        {"event_type": "hint_requested", "session_id": session_id, "question_id": question_id}
    )

    existing_ev = exam_bank_repo.find_event_by_event_id(conn, event_id)
    if existing_ev is not None:
        if existing_ev["payload_hash"] != req_hash:
            raise ExamBankError(
                "event_conflict",
                f"event_id {event_id!r} already exists with different payload",
                status_code=409,
            )
        stored_payload = json.loads(existing_ev["payload_json"])
        stored_payload["duplicate"] = True
        return stored_payload

    hinted_qids = json.loads(session["hinted_question_ids_json"] or "[]")
    if question_id not in hinted_qids:
        hinted_qids.append(question_id)

    exam_bank_repo.mark_session_hint_requested(
        conn, session_id, _canonical_json(hinted_qids)
    )
    updated_session = exam_bank_repo.get_session(conn, session_id)
    assert updated_session is not None

    tag_map = exam_bank_repo.list_tags_for_question_ids(conn, [question_id])
    tags = tag_map.get(question_id, [])

    # 安全提示：只返回章节、知识点标签与题型引导，严禁暴露参考答案或解析
    cue = (
        f"提示线索（章节：{q_redacted['chapter'] or '未分章'}；"
        f"知识点：{', '.join(tags) if tags else '暂无标签'}；"
        f"题型：{q_redacted['question_type']}）。请先独立推导后再提交。"
    )
    ev_payload = {
        "event_id": event_id,
        "event_type": "hint_requested",
        "session_id": session_id,
        "question_id": question_id,
        "hint_state": updated_session["hint_state"],
        "hint_count": int(updated_session["hint_count"]),
        "cue": cue,
        "tags": tags,
        "chapter": q_redacted["chapter"],
        "duplicate": False,
    }
    exam_bank_repo.insert_event(
        conn,
        event_id=event_id,
        event_type="hint_requested",
        attempt_id=None,
        session_id=session_id,
        correction_of_event_id=None,
        m03_record_id=None,
        payload_hash=req_hash,
        payload_json=_canonical_json(ev_payload),
    )
    return ev_payload


def request_hint_action(session_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    with _write_tx() as conn:
        return request_hint(conn, session_id, payload)


def get_session(conn, session_id: str) -> Dict[str, Any]:
    if not isinstance(session_id, str) or not session_id.strip():
        raise ExamBankError("session_id_required", "session_id is required")
    session = exam_bank_repo.get_session(conn, session_id.strip())
    if session is None:
        raise ExamBankError("session_not_found", "Practice session not found", status_code=404)

    qids = json.loads(session["question_ids_json"] or "[]")
    redacted_rows = exam_bank_repo.list_questions_by_ids_redacted(conn, qids)
    tag_map = exam_bank_repo.list_tags_for_question_ids(conn, qids)
    attempts = exam_bank_repo.list_attempts_for_session(conn, session["session_id"])

    attempts_by_q: Dict[int, Dict[str, Any]] = {}
    for att in attempts:
        eff = _effective_attempt_state(conn, att)
        attempts_by_q[eff["question_id"]] = eff

    # 只对**已在该会话中落库作答**的题目揭晓参考答案与解析；未作答题目严禁泄漏
    attempted_qids = [qid for qid in qids if qid in attempts_by_q]
    reveal_rows = exam_bank_repo.list_questions_by_ids_for_reveal(conn, attempted_qids)

    questions_out = []
    for row in redacted_rows:
        qid = int(row["id"])
        tags = tag_map.get(qid, ())
        if qid in attempts_by_q and qid in reveal_rows:
            q_obj = _format_question_revealed(reveal_rows[qid], tags)
            q_obj["attempt"] = attempts_by_q[qid]
        else:
            q_obj = _format_question_redacted(row, tags)
            q_obj["attempt"] = None
        questions_out.append(q_obj)

    return {
        "session_id": session["session_id"],
        "mode": session["mode"],
        "chapter": session["chapter_filter"],
        "tag": session["tag_filter"],
        "hint_state": session["hint_state"],
        "hint_count": int(session["hint_count"]),
        "hinted_question_ids": json.loads(session["hinted_question_ids_json"] or "[]"),
        "session_trust": session["session_trust"],
        "question_ids": qids,
        "questions": questions_out,
    }


def get_session_action(session_id: str) -> Dict[str, Any]:
    with service_transaction(commit=False) as conn:
        return get_session(conn, session_id)


# ---------------------------------------------------------------------------
# 判分与作答提交（同事务 M03 records + exam_attempts + exam_bank_events）
# ---------------------------------------------------------------------------

def _grade_submission(
    question: Dict[str, Any], submitted_answer: Any
) -> Tuple[str, Optional[int], Optional[float], Any]:
    qtype = question["question_type"]
    raw_ref = question.get("reference_answer_json")
    has_ref = raw_ref is not None
    ref_val = json.loads(raw_ref) if has_ref else None

    if qtype == "single":
        if isinstance(submitted_answer, str):
            norm_ans: Any = submitted_answer.strip()
        else:
            raise ExamBankError("answer_invalid", "Single-choice answer must be a string")
        if not norm_ans:
            raise ExamBankError("answer_required", "Answer cannot be empty")
        if not has_ref:
            return "pending_review", None, None, norm_ans
        ok = 1 if norm_ans == str(ref_val) else 0
        return "graded", ok, float(ok), norm_ans

    if qtype == "multiple":
        if not isinstance(submitted_answer, list) or not submitted_answer:
            raise ExamBankError(
                "answer_invalid", "Multiple-choice answer must be a non-empty list"
            )
        norm_list = sorted(
            {
                _clean_text(x, field_name="answer_item", required=True, max_len=128)
                for x in submitted_answer
            }
        )
        if not has_ref:
            return "pending_review", None, None, norm_list
        ok = 1 if norm_list == sorted(str(x) for x in ref_val) else 0
        return "graded", ok, float(ok), norm_list

    if qtype == "boolean":
        norm_bool = _normalize_bool_token(submitted_answer)
        if not has_ref:
            return "pending_review", None, None, norm_bool
        ok = 1 if norm_bool == str(ref_val) else 0
        return "graded", ok, float(ok), norm_bool

    # short_answer / essay / material: 永远不自动判分，一律待人工复核
    if isinstance(submitted_answer, str):
        norm_subj = _clean_text(
            submitted_answer, field_name="answer", required=True, max_len=8000
        )
    elif isinstance(submitted_answer, dict) and submitted_answer:
        norm_subj = submitted_answer
    else:
        raise ExamBankError(
            "answer_invalid", "Subjective/material answer must be non-empty text or object"
        )
    return "pending_review", None, None, norm_subj


def submit_attempt(conn, payload: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(payload, dict):
        raise ExamBankError("invalid_payload", "Request body must be a JSON object")

    # 拒绝任何客户端伪造的独立性/提示状态/判分字段
    _reject_forged_hint_fields(payload)
    _reject_forged_score_fields(payload)

    question_id = payload.get("question_id")
    if isinstance(question_id, bool) or not isinstance(question_id, int) or question_id <= 0:
        raise ExamBankError("question_id_invalid", "question_id must be a positive integer")

    if "answer" not in payload or payload.get("answer") is None:
        raise ExamBankError("answer_required", "answer is required")
    raw_answer = payload.get("answer")

    confidence = _normalize_confidence(payload.get("confidence"))
    self_evaluation = _normalize_self_evaluation(payload.get("self_evaluation"))
    error_reason = _normalize_error_reason(payload.get("error_reason"))

    raw_session_id = payload.get("session_id")
    if raw_session_id is not None and not isinstance(raw_session_id, str):
        raise ExamBankError("session_id_invalid", "session_id must be a string")
    requested_session_id = (
        raw_session_id.strip() if isinstance(raw_session_id, str) and raw_session_id.strip() else None
    )

    idempotency_key = _clean_text(
        payload.get("idempotency_key"),
        field_name="idempotency_key",
        required=False,
        max_len=128,
    ) or str(uuid.uuid4())

    actor = _clean_text(
        payload.get("actor"), field_name="actor", required=False, max_len=128
    ) or "exam_bank_user"

    legacy_request_hash = _sha256_json(
        {
            "session_id": requested_session_id,
            "question_id": question_id,
            "answer": raw_answer,
        }
    )
    request_hash = _sha256_json(
        {
            "session_id": requested_session_id,
            "question_id": question_id,
            "answer": raw_answer,
            "confidence": confidence,
            "self_evaluation": self_evaluation,
            "error_reason": error_reason,
        }
    )

    existing = exam_bank_repo.find_attempt_by_idempotency_key(conn, idempotency_key)
    if existing is not None:
        stored_meta_absent = _metadata_is_all_absent(
            existing.get("confidence"),
            existing.get("self_evaluation"),
            existing.get("error_reason"),
        )
        req_meta_absent = _metadata_is_all_absent(
            confidence, self_evaluation, error_reason
        )
        is_exact_match = existing["payload_hash"] == request_hash
        is_legacy_match = (
            stored_meta_absent
            and req_meta_absent
            and existing["payload_hash"] == legacy_request_hash
        )
        if not is_exact_match and not is_legacy_match:
            raise ExamBankError(
                "idempotency_conflict",
                f"idempotency_key {idempotency_key!r} already exists with different payload",
                status_code=409,
            )
        q_full = exam_bank_repo.get_question_for_grading(conn, int(existing["question_id"]))
        assert q_full is not None
        tags = exam_bank_repo.list_tags_for_question_ids(conn, [int(q_full["id"])]).get(
            int(q_full["id"]), []
        )
        eff = _effective_attempt_state(conn, existing)
        return {
            "duplicate": True,
            "attempt": eff,
            "event_id": eff["root_event_id"],
            "m03_record_id": existing["m03_record_id"],
            "hint_state_snapshot": existing["hint_state_snapshot"],
            "session_trust_snapshot": existing["session_trust_snapshot"],
            "question": _format_question_revealed(q_full, tags),
        }

    question = exam_bank_repo.get_question_for_grading(conn, question_id)
    if question is None:
        raise ExamBankError("question_not_found", "Question not found", status_code=404)

    # 服务端解析受信任会话与提示状态：缺失或未知会话恒为 unknown，绝不标记 independent
    if requested_session_id is None:
        resolved_session_id: Optional[str] = None
        session_trust_snapshot = "missing"
        hint_state_snapshot = "unknown"
    else:
        session = exam_bank_repo.get_session(conn, requested_session_id)
        if session is None:
            resolved_session_id = None
            session_trust_snapshot = "missing"
            hint_state_snapshot = "unknown"
        else:
            qids = json.loads(session["question_ids_json"] or "[]")
            if question_id not in qids:
                raise ExamBankError(
                    "question_not_in_session",
                    "Question does not belong to this practice session",
                    status_code=400,
                )
            resolved_session_id = session["session_id"]
            session_trust_snapshot = "trusted"
            hint_state_snapshot = session["hint_state"]

    grading_status, is_correct, score, norm_answer = _grade_submission(
        question, raw_answer
    )

    attempt_id = str(uuid.uuid4())
    event_id = _clean_text(
        payload.get("event_id"), field_name="event_id", required=False, max_len=128
    ) or str(uuid.uuid4())

    # 先写 M03 records（同一连接同一事务，self_reported + 唯一 attempt 引用），
    # 任何错误码或异常均触发整笔回滚
    m03_payload = {
        "record_date": datetime.now().strftime("%Y-%m-%d"),
        "record_type": "task_behavior",
        "contribution_status": "self_reported",
        "subject_key": f"exam:{question['question_key']}@v{int(question['version'])}",
        "numeric_value": score,
        "unit": "score" if score is not None else "attempt",
        "provenance_source": "exam_bank",
        "provenance_actor": actor,
        "provenance_ref": f"exam_attempt:{attempt_id}",
        "payload": {
            "attempt_id": attempt_id,
            "event_id": event_id,
            "session_id": resolved_session_id,
            "requested_session_id": requested_session_id,
            "question_id": question_id,
            "question_key": question["question_key"],
            "question_version": int(question["version"]),
            "question_type": question["question_type"],
            "grading_status": grading_status,
            "is_correct": is_correct,
            "hint_state": hint_state_snapshot,
            "session_trust": session_trust_snapshot,
            "confidence": confidence,
            "self_evaluation": self_evaluation,
            "error_reason": error_reason,
        },
    }
    m03_record, m03_err, m03_status = records_service.append_record(conn, m03_payload)
    if m03_err is not None or m03_record is None:
        raise ExamBankError(
            "m03_record_failed",
            m03_err or "Failed to append M03 record",
            status_code=m03_status if m03_status >= 400 else 500,
        )
    m03_record_id = int(m03_record["id"])

    exam_bank_repo.insert_attempt(
        conn,
        attempt_id=attempt_id,
        session_id=resolved_session_id,
        question_id=question_id,
        question_key=question["question_key"],
        question_version=int(question["version"]),
        submitted_answer_json=_canonical_json(norm_answer),
        grading_status=grading_status,
        is_correct=is_correct,
        score=score,
        hint_state_snapshot=hint_state_snapshot,
        session_trust_snapshot=session_trust_snapshot,
        idempotency_key=idempotency_key,
        payload_hash=request_hash,
        m03_record_id=m03_record_id,
        confidence=confidence,
        self_evaluation=_encode_self_evaluation(self_evaluation),
        error_reason=error_reason,
    )

    event_payload = {
        "event_id": event_id,
        "event_type": "attempt_submitted",
        "attempt_id": attempt_id,
        "session_id": resolved_session_id,
        "requested_session_id": requested_session_id,
        "question_id": question_id,
        "question_key": question["question_key"],
        "question_version": int(question["version"]),
        "grading_status": grading_status,
        "is_correct": is_correct,
        "score": score,
        "confidence": confidence,
        "self_evaluation": self_evaluation,
        "error_reason": error_reason,
        "hint_state_snapshot": hint_state_snapshot,
        "session_trust_snapshot": session_trust_snapshot,
        "m03_record_id": m03_record_id,
    }
    exam_bank_repo.insert_event(
        conn,
        event_id=event_id,
        event_type="attempt_submitted",
        attempt_id=attempt_id,
        session_id=resolved_session_id,
        correction_of_event_id=None,
        m03_record_id=m03_record_id,
        payload_hash=_sha256_json(event_payload),
        payload_json=_canonical_json(event_payload),
    )

    stored_attempt = exam_bank_repo.get_attempt_by_id(conn, attempt_id)
    assert stored_attempt is not None
    tags = exam_bank_repo.list_tags_for_question_ids(conn, [question_id]).get(question_id, [])
    return {
        "duplicate": False,
        "attempt": _effective_attempt_state(conn, stored_attempt),
        "event_id": event_id,
        "m03_record_id": m03_record_id,
        "hint_state_snapshot": hint_state_snapshot,
        "session_trust_snapshot": session_trust_snapshot,
        "question": _format_question_revealed(question, tags),
    }


def submit_attempt_action(payload: Dict[str, Any]) -> Dict[str, Any]:
    with _write_tx() as conn:
        return submit_attempt(conn, payload)


# ---------------------------------------------------------------------------
# 唯一更正链事件（不改写/删除既有作答与事件，联动 M03 correct_record）
# ---------------------------------------------------------------------------

def correct_event(conn, payload: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(payload, dict):
        raise ExamBankError("invalid_payload", "Request body must be a JSON object")

    target_event_id = _clean_text(
        payload.get("correction_of_event_id"),
        field_name="correction_of_event_id",
        required=True,
        max_len=128,
    )
    assert target_event_id is not None

    correction_reason = _clean_text(
        payload.get("correction_reason"),
        field_name="correction_reason",
        required=True,
        max_len=500,
    )
    assert correction_reason is not None

    event_id = _clean_text(
        payload.get("event_id"), field_name="event_id", required=False, max_len=128
    ) or str(uuid.uuid4())

    actor = _clean_text(
        payload.get("actor"), field_name="actor", required=False, max_len=128
    ) or "exam_bank_reviewer"

    review_note = _clean_text(
        payload.get("review_note"), field_name="review_note", required=False, max_len=2000
    )

    corrected_grading_status = payload.get("corrected_grading_status")
    if corrected_grading_status is not None:
        if (
            not isinstance(corrected_grading_status, str)
            or corrected_grading_status not in GRADING_STATUSES
        ):
            raise ExamBankError(
                "grading_status_invalid",
                f"corrected_grading_status must be one of {GRADING_STATUSES}",
            )

    has_is_correct = "corrected_is_correct" in payload
    raw_is_correct = payload.get("corrected_is_correct")
    if has_is_correct:
        if raw_is_correct is None:
            corrected_is_correct: Optional[int] = None
        elif isinstance(raw_is_correct, bool):
            corrected_is_correct = 1 if raw_is_correct else 0
        elif isinstance(raw_is_correct, int) and raw_is_correct in (0, 1):
            corrected_is_correct = raw_is_correct
        else:
            raise ExamBankError(
                "corrected_is_correct_invalid",
                "corrected_is_correct must be boolean, 0, 1, or null",
            )
    else:
        corrected_is_correct = None

    request_spec = {
        "correction_of_event_id": target_event_id,
        "correction_reason": correction_reason,
        "corrected_grading_status": corrected_grading_status,
        "corrected_is_correct": corrected_is_correct if has_is_correct else "__omit__",
        "review_note": review_note,
    }
    req_hash = _sha256_json(request_spec)

    existing_ev = exam_bank_repo.find_event_by_event_id(conn, event_id)
    if existing_ev is not None:
        if existing_ev["payload_hash"] != req_hash:
            raise ExamBankError(
                "event_conflict",
                f"event_id {event_id!r} already exists with different payload",
                status_code=409,
            )
        stored_payload = json.loads(existing_ev["payload_json"])
        stored_payload["duplicate"] = True
        return stored_payload

    target = exam_bank_repo.find_event_by_event_id(conn, target_event_id)
    if target is None:
        raise ExamBankError(
            "target_event_not_found",
            f"Target event not found: {target_event_id!r}",
            status_code=404,
        )
    if target["event_type"] not in ("attempt_submitted", "attempt_corrected"):
        raise ExamBankError(
            "target_event_not_correctable",
            "Only attempt_submitted or attempt_corrected events can be corrected",
            status_code=400,
        )
    if not target.get("attempt_id"):
        raise ExamBankError(
            "target_attempt_missing",
            "Target event has no associated attempt_id",
            status_code=400,
        )

    existing_corr = exam_bank_repo.find_correction_by_target_event_id(conn, target_event_id)
    if existing_corr is not None:
        raise ExamBankError(
            "duplicate_correction",
            f"Event {target_event_id!r} already has a linked correction event {existing_corr['event_id']!r}",
            status_code=409,
        )

    attempt = exam_bank_repo.get_attempt_by_id(conn, target["attempt_id"])
    if attempt is None:
        raise ExamBankError("attempt_not_found", "Attempt not found", status_code=404)

    eff_before = _effective_attempt_state(conn, attempt)
    next_status = corrected_grading_status or eff_before["effective_grading_status"]
    if has_is_correct:
        next_is_correct = corrected_is_correct
    else:
        next_is_correct = eff_before["effective_is_correct"]

    if next_status == "graded" and next_is_correct is None:
        raise ExamBankError(
            "corrected_is_correct_required",
            "corrected_is_correct (0/1 or bool) is required when grading_status is 'graded'",
        )
    if next_status != "graded" and next_is_correct is not None:
        raise ExamBankError(
            "corrected_is_correct_invalid",
            "is_correct must be null unless grading_status is 'graded'",
        )
    next_score = float(next_is_correct) if next_is_correct is not None else None
    original_attempt_metadata = {
        "confidence": attempt.get("confidence"),
        "self_evaluation": _decode_self_evaluation(attempt.get("self_evaluation")),
        "error_reason": attempt.get("error_reason"),
    }

    new_m03_record_id: Optional[int] = None
    target_m03_id = target.get("m03_record_id")
    if target_m03_id is not None:
        m03_corr, m03_err, m03_status = records_service.correct_record(
            conn,
            int(target_m03_id),
            {
                "contribution_status": "self_reported",
                "numeric_value": next_score,
                "unit": "score" if next_score is not None else "attempt",
                "correction_reason": correction_reason,
                "provenance_source": "exam_bank",
                "provenance_actor": actor,
                "provenance_ref": f"exam_correction:{event_id}",
                "payload": {
                    "attempt_id": attempt["attempt_id"],
                    "event_id": event_id,
                    "correction_of_event_id": target_event_id,
                    "grading_status": next_status,
                    "is_correct": next_is_correct,
                    "review_note": review_note,
                    "original_attempt_metadata": original_attempt_metadata,
                },
            },
        )
        if m03_err is not None or m03_corr is None:
            raise ExamBankError(
                "m03_correction_failed",
                m03_err or "Failed to append M03 correction record",
                status_code=m03_status if m03_status >= 400 else 500,
            )
        new_m03_record_id = int(m03_corr["id"])

    ev_payload = {
        "event_id": event_id,
        "event_type": "attempt_corrected",
        "attempt_id": attempt["attempt_id"],
        "session_id": target.get("session_id"),
        "correction_of_event_id": target_event_id,
        "correction_reason": correction_reason,
        "corrected_grading_status": next_status,
        "corrected_is_correct": next_is_correct,
        "corrected_score": next_score,
        "review_note": review_note,
        "original_attempt_metadata": original_attempt_metadata,
        "m03_record_id": new_m03_record_id,
        "duplicate": False,
    }
    try:
        exam_bank_repo.insert_event(
            conn,
            event_id=event_id,
            event_type="attempt_corrected",
            attempt_id=attempt["attempt_id"],
            session_id=target.get("session_id"),
            correction_of_event_id=target_event_id,
            m03_record_id=new_m03_record_id,
            payload_hash=req_hash,
            payload_json=_canonical_json(ev_payload),
        )
    except sqlite3.IntegrityError as exc:
        raise ExamBankError(
            "duplicate_correction",
            f"Correction constraint violated: {exc}",
            status_code=409,
        ) from exc

    updated_attempt = _effective_attempt_state(conn, attempt)
    ev_payload["attempt"] = updated_attempt
    return ev_payload


def correct_event_action(payload: Dict[str, Any]) -> Dict[str, Any]:
    with _write_tx() as conn:
        return correct_event(conn, payload)


def get_attempt(conn, attempt_id: str) -> Dict[str, Any]:
    if not isinstance(attempt_id, str) or not attempt_id.strip():
        raise ExamBankError("attempt_id_required", "attempt_id is required")
    att = exam_bank_repo.get_attempt_by_id(conn, attempt_id.strip())
    if att is None:
        raise ExamBankError("attempt_not_found", "Attempt not found", status_code=404)
    return _effective_attempt_state(conn, att)


def get_attempt_action(attempt_id: str) -> Dict[str, Any]:
    with service_transaction(commit=False) as conn:
        return get_attempt(conn, attempt_id)
