"""server.repositories.exam_bank_repo — 授权本地题库 SQL 数据访问层。

所有函数只接收显式 ``conn``（由 Service 层管理连接生命周期与事务边界），
不 import Flask、不自动 commit/rollback、不包含任何 DDL。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

__all__ = [
    "find_attempt_by_idempotency_key",
    "find_correction_by_target_event_id",
    "find_event_by_event_id",
    "get_attempt_by_id",
    "get_latest_attempt_event",
    "get_question_by_key_version",
    "get_question_for_grading",
    "get_question_redacted",
    "get_session",
    "insert_attempt",
    "insert_event",
    "insert_question",
    "insert_question_tags",
    "insert_session",
    "list_attempts_for_session",
    "list_events_for_attempt",
    "list_events_for_session",
    "list_latest_questions_redacted",
    "list_questions_by_ids_for_reveal",
    "list_questions_by_ids_redacted",
    "list_tags_for_question_ids",
    "list_wrong_question_ids",
    "mark_session_hint_requested",
]

_REDACTED_QUESTION_COLS = """
    q.id,
    q.namespace,
    q.external_id,
    q.question_key,
    q.version,
    q.chapter,
    q.question_type,
    q.stem,
    q.options_json,
    CASE WHEN q.reference_answer_json IS NOT NULL THEN 1 ELSE 0 END AS has_reference,
    q.provenance_json,
    q.rights_status,
    q.visibility,
    q.content_hash,
    q.created_at
"""


def get_question_by_key_version(
    conn, question_key: str, version: int
) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        """
        SELECT id, namespace, external_id, question_key, version, chapter,
               question_type, stem, options_json, provenance_json,
               rights_status, visibility, content_hash, created_at
        FROM exam_questions
        WHERE question_key = ? AND version = ?
        """,
        (question_key, int(version)),
    ).fetchone()
    return dict(row) if row else None


def insert_question(
    conn,
    *,
    namespace: str,
    external_id: str,
    question_key: str,
    version: int,
    chapter: str,
    question_type: str,
    stem: str,
    options_json: str,
    reference_answer_json: Optional[str],
    explanation: Optional[str],
    provenance_json: str,
    rights_status: str,
    visibility: str,
    content_hash: str,
) -> int:
    cur = conn.execute(
        """
        INSERT INTO exam_questions (
            namespace, external_id, question_key, version, chapter,
            question_type, stem, options_json, reference_answer_json,
            explanation, provenance_json, rights_status, visibility, content_hash
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            namespace,
            external_id,
            question_key,
            int(version),
            chapter,
            question_type,
            stem,
            options_json,
            reference_answer_json,
            explanation,
            provenance_json,
            rights_status,
            visibility,
            content_hash,
        ),
    )
    return int(cur.lastrowid)


def insert_question_tags(conn, question_id: int, tags: Sequence[str]) -> None:
    for tag in tags:
        conn.execute(
            """
            INSERT OR IGNORE INTO exam_question_tags (question_id, tag)
            VALUES (?, ?)
            """,
            (int(question_id), tag),
        )


def list_tags_for_question_ids(
    conn, question_ids: Sequence[int]
) -> Dict[int, List[str]]:
    ids = [int(qid) for qid in question_ids]
    if not ids:
        return {}
    placeholders = ",".join("?" for _ in ids)
    rows = conn.execute(
        f"""
        SELECT question_id, tag
        FROM exam_question_tags
        WHERE question_id IN ({placeholders})
        ORDER BY id ASC
        """,
        ids,
    ).fetchall()
    out: Dict[int, List[str]] = {qid: [] for qid in ids}
    for row in rows:
        out.setdefault(int(row["question_id"]), []).append(row["tag"])
    return out


def list_latest_questions_redacted(
    conn,
    *,
    chapter: Optional[str] = None,
    tag: Optional[str] = None,
    question_type: Optional[str] = None,
    namespace: Optional[str] = None,
    all_versions: bool = False,
) -> List[Dict[str, Any]]:
    conditions: List[str] = []
    params: List[Any] = []

    if not all_versions:
        conditions.append(
            "NOT EXISTS ("
            "SELECT 1 FROM exam_questions q2 "
            "WHERE q2.question_key = q.question_key AND q2.version > q.version"
            ")"
        )
    if chapter is not None:
        conditions.append("q.chapter = ?")
        params.append(chapter)
    if question_type is not None:
        conditions.append("q.question_type = ?")
        params.append(question_type)
    if namespace is not None:
        conditions.append("q.namespace = ?")
        params.append(namespace)
    if tag is not None:
        conditions.append(
            "EXISTS ("
            "SELECT 1 FROM exam_question_tags t "
            "WHERE t.question_id = q.id AND t.tag = ?"
            ")"
        )
        params.append(tag)

    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
    rows = conn.execute(
        f"""
        SELECT {_REDACTED_QUESTION_COLS}
        FROM exam_questions q
        {where}
        ORDER BY q.id ASC
        """,
        params,
    ).fetchall()
    return [dict(row) for row in rows]


def get_question_redacted(conn, question_id: int) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        f"""
        SELECT {_REDACTED_QUESTION_COLS}
        FROM exam_questions q
        WHERE q.id = ?
        """,
        (int(question_id),),
    ).fetchone()
    return dict(row) if row else None


def list_questions_by_ids_redacted(
    conn, question_ids: Sequence[int]
) -> List[Dict[str, Any]]:
    ids = [int(qid) for qid in question_ids]
    if not ids:
        return []
    placeholders = ",".join("?" for _ in ids)
    rows = conn.execute(
        f"""
        SELECT {_REDACTED_QUESTION_COLS}
        FROM exam_questions q
        WHERE q.id IN ({placeholders})
        """,
        ids,
    ).fetchall()
    by_id = {int(row["id"]): dict(row) for row in rows}
    return [by_id[qid] for qid in ids if qid in by_id]


def list_questions_by_ids_for_reveal(
    conn, question_ids: Sequence[int]
) -> Dict[int, Dict[str, Any]]:
    """仅在服务端对已作答题目做提交后回显时读取参考答案与解析。"""
    ids = [int(qid) for qid in question_ids]
    if not ids:
        return {}
    placeholders = ",".join("?" for _ in ids)
    rows = conn.execute(
        f"""
        SELECT *
        FROM exam_questions
        WHERE id IN ({placeholders})
        """,
        ids,
    ).fetchall()
    return {int(row["id"]): dict(row) for row in rows}


def get_question_for_grading(conn, question_id: int) -> Optional[Dict[str, Any]]:
    """仅用于服务端判分与提交后结果返回，严禁用于提交前响应。"""
    row = conn.execute(
        "SELECT * FROM exam_questions WHERE id = ?",
        (int(question_id),),
    ).fetchone()
    return dict(row) if row else None


def insert_session(
    conn,
    *,
    session_id: str,
    mode: str,
    chapter_filter: Optional[str],
    tag_filter: Optional[str],
    question_ids_json: str,
) -> None:
    conn.execute(
        """
        INSERT INTO exam_practice_sessions (
            session_id, mode, chapter_filter, tag_filter,
            hint_state, hint_count, hinted_question_ids_json,
            session_trust, question_ids_json, status
        )
        VALUES (?, ?, ?, ?, 'independent', 0, '[]', 'trusted', ?, 'active')
        """,
        (session_id, mode, chapter_filter, tag_filter, question_ids_json),
    )


def get_session(conn, session_id: str) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT * FROM exam_practice_sessions WHERE session_id = ?",
        (session_id,),
    ).fetchone()
    return dict(row) if row else None


def mark_session_hint_requested(
    conn, session_id: str, hinted_question_ids_json: str
) -> None:
    conn.execute(
        """
        UPDATE exam_practice_sessions
        SET hint_state = 'hinted',
            hint_count = hint_count + 1,
            hinted_question_ids_json = ?,
            updated_at = CURRENT_TIMESTAMP
        WHERE session_id = ?
        """,
        (hinted_question_ids_json, session_id),
    )


def find_attempt_by_idempotency_key(
    conn, idempotency_key: str
) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT * FROM exam_attempts WHERE idempotency_key = ?",
        (idempotency_key,),
    ).fetchone()
    return dict(row) if row else None


def get_attempt_by_id(conn, attempt_id: str) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT * FROM exam_attempts WHERE attempt_id = ?",
        (attempt_id,),
    ).fetchone()
    return dict(row) if row else None


def list_attempts_for_session(conn, session_id: str) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT * FROM exam_attempts
        WHERE session_id = ?
        ORDER BY rowid ASC
        """,
        (session_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def insert_attempt(
    conn,
    *,
    attempt_id: str,
    session_id: Optional[str],
    question_id: int,
    question_key: str,
    question_version: int,
    submitted_answer_json: str,
    grading_status: str,
    is_correct: Optional[int],
    score: Optional[float],
    hint_state_snapshot: str,
    session_trust_snapshot: str,
    idempotency_key: str,
    payload_hash: str,
    m03_record_id: Optional[int],
    confidence: Optional[float] = None,
    self_evaluation: Optional[int] = None,
    error_reason: Optional[str] = None,
) -> None:
    conn.execute(
        """
        INSERT INTO exam_attempts (
            attempt_id, session_id, question_id, question_key, question_version,
            submitted_answer_json, grading_status, is_correct, score,
            hint_state_snapshot, session_trust_snapshot, idempotency_key,
            payload_hash, m03_record_id, confidence, self_evaluation, error_reason
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            attempt_id,
            session_id,
            int(question_id),
            question_key,
            int(question_version),
            submitted_answer_json,
            grading_status,
            is_correct,
            score,
            hint_state_snapshot,
            session_trust_snapshot,
            idempotency_key,
            payload_hash,
            m03_record_id,
            confidence,
            self_evaluation,
            error_reason,
        ),
    )


def find_event_by_event_id(conn, event_id: str) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT * FROM exam_bank_events WHERE event_id = ?",
        (event_id,),
    ).fetchone()
    return dict(row) if row else None


def find_correction_by_target_event_id(
    conn, correction_of_event_id: str
) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT * FROM exam_bank_events WHERE correction_of_event_id = ?",
        (correction_of_event_id,),
    ).fetchone()
    return dict(row) if row else None


def get_latest_attempt_event(
    conn, attempt_id: str
) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        """
        SELECT * FROM exam_bank_events
        WHERE attempt_id = ?
        ORDER BY id DESC
        LIMIT 1
        """,
        (attempt_id,),
    ).fetchone()
    return dict(row) if row else None


def list_events_for_attempt(conn, attempt_id: str) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT * FROM exam_bank_events
        WHERE attempt_id = ?
        ORDER BY id ASC
        """,
        (attempt_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def list_events_for_session(conn, session_id: str) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT * FROM exam_bank_events
        WHERE session_id = ?
        ORDER BY id ASC
        """,
        (session_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def insert_event(
    conn,
    *,
    event_id: str,
    event_type: str,
    attempt_id: Optional[str],
    session_id: Optional[str],
    correction_of_event_id: Optional[str],
    m03_record_id: Optional[int],
    payload_hash: str,
    payload_json: str,
) -> int:
    cur = conn.execute(
        """
        INSERT INTO exam_bank_events (
            event_id, event_type, attempt_id, session_id,
            correction_of_event_id, m03_record_id, payload_hash, payload_json
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            event_id,
            event_type,
            attempt_id,
            session_id,
            correction_of_event_id,
            m03_record_id,
            payload_hash,
            payload_json,
        ),
    )
    return int(cur.lastrowid)


def list_wrong_question_ids(conn) -> List[Dict[str, Any]]:
    """按题目返回所有完整作答记录，由 Service 推导当前有效错题。"""
    rows = conn.execute(
        """
        SELECT a.*
        FROM exam_attempts a
        ORDER BY a.rowid ASC
        """
    ).fetchall()
    return [dict(row) for row in rows]
