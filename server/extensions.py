"""server.extensions — shared singletons (DB connection helper, CORS, logger).

Phase 1 keeps the legacy `get_db_connection()` semantics (per-request
connection with `row_factory = sqlite3.Row`). Phase 2 will move to a
repository pattern that hides sqlite entirely from blueprints.

P0 fix 2026-08-16 (bug 1+2): adds `make_request_conn()` which sets
PRAGMA foreign_keys=ON + WAL + busy_timeout on every per-request
connection. This module is intentionally **outside** `server.app` so
that blueprints can import it without creating a circular dependency
(blueprints → server.app.extensions → server.app.__init__ → app_factory
→ blueprints).
"""
from __future__ import annotations

import logging
import sqlite3
from typing import Optional

from flask import Flask

LOG = logging.getLogger("sal")

#: Process-wide fallback removed in AR04: DB path is strictly app-scoped
#: (``app.extensions["sal"]["db_path"]`` / ``app.config["_db_path"]``) or
#: explicitly provided by the caller.

# Match the project-wide constant in `server.app.extensions`.
SQLITE_BUSY_TIMEOUT_MS = 30_000


def _validate_nonblank_path(db_path: object, label: str = "db_path") -> str:
    """Validate an explicit DB path is a non-empty, NUL-free string."""
    if not isinstance(db_path, str) or not db_path.strip() or "\0" in db_path:
        raise ValueError(f"{label} must be a non-empty string")
    return db_path


def init_extensions(app: Flask, db_path: str) -> None:
    """Record DB path on the app object (CORS is owned by server.app.cors_policy).

    #99: this helper used to call ``CORS(app)`` here, which installed an
    unrestricted ``after_request`` hook on every app in processes that only
    imported ``server.extensions`` (e.g. via tasks_bp / gacha_bp). CORS is now
    configured once per app by :func:`server.app.cors_policy.configure_cors`.
    """
    validated = _validate_nonblank_path(db_path)
    app.extensions.setdefault("sal", {})
    app.extensions["sal"]["db_path"] = validated
    LOG.info("extensions initialised: db_path=%s", validated)


def get_db_path() -> str:
    """解析「本次操作」应当使用的 DB 绝对路径（严格按当前 Flask app 上下文）。

    无激活上下文、未绑定有效 DB 路径、或绑定值为空串/空白时一律抛
    ``RuntimeError``（**fail closed**，绝不回落进程全局或 CWD 相对路径）。
    """
    from flask import current_app, has_app_context

    if not has_app_context():
        raise RuntimeError(
            "No active Flask app context; DB path cannot be resolved"
        )
    ext = current_app.extensions.get("sal")
    if isinstance(ext, dict) and "db_path" in ext:
        resolved = ext.get("db_path")
        if isinstance(resolved, str) and resolved.strip() and "\0" not in resolved:
            return resolved
        raise RuntimeError("Current Flask app has an invalid sal.db_path")
    cfg_path = current_app.config.get("_db_path")
    if isinstance(cfg_path, str) and cfg_path.strip() and "\0" not in cfg_path:
        return cfg_path
    raise RuntimeError(
        "Current Flask app has no DB path configured; call init_extensions() first"
    )


def get_db_connection() -> sqlite3.Connection:
    """Return a new sqlite3 connection with Row factory (legacy-compatible).

    The connection is closed by the caller (use as a context manager or in
    a `try/finally`). Phase 2 will swap this for a pooled `Repository`
    pattern but the public signature stays identical.

    Note: legacy semantics (no foreign_keys enforcement). Use
    `make_request_conn()` for new code that needs FK enforcement.
    """
    conn = sqlite3.connect(get_db_path())
    conn.row_factory = sqlite3.Row
    return conn


def make_request_conn(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Open a per-request sqlite3 connection with **all** PRAGMA set.

    Fixes bug 1+2 (Phase 1 P0 cleanup 2026-08-16):
    - `PRAGMA foreign_keys=ON`
    - `PRAGMA journal_mode=WAL`
    - `PRAGMA busy_timeout=30000`
    - `conn.row_factory = sqlite3.Row`

    When ``db_path`` is None, resolves from the current Flask app context via
    :func:`get_db_path` (failing closed if absent/unbound). Explicit paths must
    be non-empty strings. Caller is responsible for closing the connection.
    """
    if db_path is None:
        resolved = get_db_path()
    else:
        resolved = _validate_nonblank_path(db_path)
    conn = sqlite3.connect(resolved, timeout=SQLITE_BUSY_TIMEOUT_MS / 1000)
    conn.row_factory = sqlite3.Row
    # Order matters: enable foreign_keys BEFORE any DDL/DML on the connection.
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute(f"PRAGMA busy_timeout={SQLITE_BUSY_TIMEOUT_MS}")
    # WAL is a per-database property, not per-connection; setting it on
    # every connection is harmless (idempotent) and keeps this helper
    # safe to call even when the DB hasn't been `configure_sqlite()`d yet.
    conn.execute("PRAGMA journal_mode=WAL")
    return conn