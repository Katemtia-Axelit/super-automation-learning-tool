"""server.repositories.record_repo — M03 immutable append-only records SQL layer.

所有函数接收显式 ``conn``（由 Service 层管理事务与连接生命周期），
不 import Flask、不自动 commit、不提供 UPDATE/DELETE 方法（数据库触发器亦禁止之）。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

__all__ = [
    "count_superseded",
    "find_effective_by_evidence_ref",
    "get_record",
    "get_record_by_uid",
    "get_successor",
    "insert_record",
    "list_chain",
    "list_records",
]


def insert_record(
    conn,
    *,
    record_uid: str,
    chain_id: str,
    supersedes_id: Optional[int],
    record_date: str,
    record_type: str,
    contribution_status: str,
    subject_key: Optional[str],
    task_id: Optional[int],
    numeric_value: Optional[float],
    unit: Optional[str],
    payload_json: str,
    provenance_source: str,
    provenance_actor: str,
    provenance_ref: Optional[str],
    correction_reason: Optional[str],
    recorded_at: str,
) -> int:
    """Append one immutable record row and return its new integer ``id``."""
    cur = conn.execute(
        """
        INSERT INTO records (
            record_uid, chain_id, supersedes_id, record_date, record_type,
            contribution_status, subject_key, task_id, numeric_value, unit,
            payload_json, provenance_source, provenance_actor, provenance_ref,
            correction_reason, recorded_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            record_uid,
            chain_id,
            supersedes_id,
            record_date,
            record_type,
            contribution_status,
            subject_key,
            task_id,
            numeric_value,
            unit,
            payload_json,
            provenance_source,
            provenance_actor,
            provenance_ref,
            correction_reason,
            recorded_at,
        ),
    )
    return int(cur.lastrowid)


def get_record(conn, record_id: int) -> Optional[Dict[str, Any]]:
    """Fetch one record row by integer ``id``."""
    row = conn.execute(
        "SELECT * FROM records WHERE id = ?",
        (int(record_id),),
    ).fetchone()
    return dict(row) if row else None


def get_record_by_uid(conn, record_uid: str) -> Optional[Dict[str, Any]]:
    """Fetch one record row by ``record_uid``."""
    row = conn.execute(
        "SELECT * FROM records WHERE record_uid = ?",
        (record_uid,),
    ).fetchone()
    return dict(row) if row else None


def get_successor(conn, record_id: int) -> Optional[Dict[str, Any]]:
    """Return the direct correction row superseding ``record_id``, or ``None``."""
    row = conn.execute(
        "SELECT * FROM records WHERE supersedes_id = ?",
        (int(record_id),),
    ).fetchone()
    return dict(row) if row else None


def list_chain(conn, chain_id: str) -> List[Dict[str, Any]]:
    """Return all records in a lineage chain ordered oldest-to-newest."""
    rows = conn.execute(
        "SELECT * FROM records WHERE chain_id = ? ORDER BY id ASC",
        (chain_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def list_records(
    conn,
    *,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    record_type: Optional[str] = None,
    record_types: Optional[Sequence[str]] = None,
    contribution_status: Optional[str] = None,
    subject_key: Optional[str] = None,
    include_superseded: bool = False,
    limit: int = 500,
) -> List[Dict[str, Any]]:
    """Query records with optional date-range, type, status, subject, and lineage filters."""
    conditions: List[str] = []
    params: List[Any] = []

    if start_date is not None:
        conditions.append("r.record_date >= ?")
        params.append(start_date)
    if end_date is not None:
        conditions.append("r.record_date <= ?")
        params.append(end_date)
    if record_type is not None:
        conditions.append("r.record_type = ?")
        params.append(record_type)
    elif record_types:
        types = list(record_types)
        placeholders = ",".join("?" for _ in types)
        conditions.append(f"r.record_type IN ({placeholders})")
        params.extend(types)
    if contribution_status is not None:
        conditions.append("r.contribution_status = ?")
        params.append(contribution_status)
    if subject_key is not None:
        conditions.append("r.subject_key = ?")
        params.append(subject_key)
    if not include_superseded:
        conditions.append(
            "NOT EXISTS (SELECT 1 FROM records nxt WHERE nxt.supersedes_id = r.id)"
        )

    where = "WHERE " + " AND ".join(conditions) if conditions else ""
    params.append(max(1, min(int(limit), 2000)))
    rows = conn.execute(
        f"""
        SELECT r.*,
               (SELECT nxt.id FROM records nxt WHERE nxt.supersedes_id = r.id LIMIT 1)
               AS superseded_by_id
        FROM records r
        {where}
        ORDER BY r.record_date ASC, r.recorded_at ASC, r.id ASC
        LIMIT ?
        """,
        params,
    ).fetchall()
    return [dict(row) for row in rows]


def find_effective_by_evidence_ref(
    conn,
    *,
    record_type: str,
    contribution_status: str,
    provenance_ref: str,
    exclude_chain_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Return an effective (non-superseded) record already claiming ``provenance_ref``."""
    conditions = [
        "r.record_type = ?",
        "r.contribution_status = ?",
        "r.provenance_ref = ?",
        "NOT EXISTS (SELECT 1 FROM records nxt WHERE nxt.supersedes_id = r.id)",
    ]
    params: List[Any] = [record_type, contribution_status, provenance_ref]
    if exclude_chain_id is not None:
        conditions.append("r.chain_id != ?")
        params.append(exclude_chain_id)
    where = "WHERE " + " AND ".join(conditions)
    row = conn.execute(
        f"SELECT r.* FROM records r {where} ORDER BY r.id ASC LIMIT 1",
        params,
    ).fetchone()
    return dict(row) if row else None


def count_superseded(
    conn,
    *,
    start_date: str,
    end_date: str,
    record_type: Optional[str] = None,
) -> int:
    """Count superseded historical rows in [start_date, end_date]."""
    conditions = [
        "r.record_date >= ?",
        "r.record_date <= ?",
        "EXISTS (SELECT 1 FROM records nxt WHERE nxt.supersedes_id = r.id)",
    ]
    params: List[Any] = [start_date, end_date]
    if record_type is not None:
        conditions.append("r.record_type = ?")
        params.append(record_type)
    where = "WHERE " + " AND ".join(conditions)
    row = conn.execute(
        f"SELECT COUNT(*) AS cnt FROM records r {where}",
        params,
    ).fetchone()
    return int(row["cnt"])
