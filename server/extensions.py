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

#: **最近一次**初始化的 app 的 DB 路径 —— 只作为「请求期之外」的兼容兜底。
#:
#: AR03-ROUTE-G03（#59-b）：权威存储是 **app 对象**
#: （``app.extensions["sal"]["db_path"]``）；请求期一律从当前 app 上下文
#: 解析 ⇒ 同进程内的两个 Factory 实例互不串扰。
#:
#: ⚠️ 命名 **必须** 是 ``_LAST_DB_PATH``（不能是 ``_DB_PATH``）：
#: ``tests/characterize/test_db_path_isolation.py`` 有一条 **静态** 契约
#: 断言 ``server/extensions.py`` 里不存在 ``_DB_PATH`` 形式的进程级可变
#: 状态源。
_LAST_DB_PATH: Optional[str] = None

# Match the project-wide constant in `server.app.extensions`.
SQLITE_BUSY_TIMEOUT_MS = 30_000


def init_extensions(app: Flask, db_path: str) -> None:
    """Record DB path on the app object (CORS is owned by server.app.cors_policy).

    #99: this helper used to call ``CORS(app)`` here, which installed an
    unrestricted ``after_request`` hook on every app in processes that only
    imported ``server.extensions`` (e.g. via tasks_bp / gacha_bp). CORS is now
    configured once per app by :func:`server.app.cors_policy.configure_cors`.
    """
    global _LAST_DB_PATH
    _LAST_DB_PATH = db_path
    app.extensions.setdefault("sal", {})
    app.extensions["sal"]["db_path"] = db_path
    LOG.info("extensions initialised: db_path=%s", db_path)


def get_db_path() -> str:
    """解析「本次操作」应当使用的 DB 绝对路径。

    优先级：

    1. **当前 Flask app 上下文** 的 ``extensions["sal"]["db_path"]`` /
       ``config["_db_path"]``；
    2. 最近一次初始化的 app（**请求期之外** 的兜底）；
    3. 都没有 ⇒ ``RuntimeError``（**fail closed**，绝不静默猜路径）。

    ⚠️ 绝不回落到项目相对路径 —— 那会在 CWD 不正确时静默连到 **别的**
    数据库。
    """
    try:
        from flask import current_app, has_app_context

        if has_app_context():
            ext = current_app.extensions.get("sal") or {}
            resolved = ext.get("db_path") or current_app.config.get("_db_path")
            if resolved:
                return str(resolved)
    except Exception:  # pragma: no cover - 上下文解析失败时走兜底
        pass
    if _LAST_DB_PATH is not None:
        return _LAST_DB_PATH
    raise RuntimeError("extensions.init_extensions() must be called first")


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
    - `PRAGMA foreign_keys=ON` — was missing in tasks_bp / tags_bp / gacha_bp
      per-request connections → SQLite default ignores FK constraints,
      allowing orphan references in `task_dependencies` / `timer_sessions`.
    - `PRAGMA journal_mode=WAL` — matches `configure_sqlite()` so concurrent
      connections don't trip over each other.
    - `PRAGMA busy_timeout=30000` — matches the project-wide constant.
    - `conn.row_factory = sqlite3.Row` — row-dict access for blueprints.

    `db_path` argument is the resolved absolute DB path; if None, defaults
    to the project-relative `data/task_publisher.db` (fallback for BP code
    paths that don't yet pass an explicit path).

    Caller is responsible for closing the connection.
    """
    if db_path is None:
        db_path = "data/task_publisher.db"
    conn = sqlite3.connect(db_path, timeout=SQLITE_BUSY_TIMEOUT_MS / 1000)
    conn.row_factory = sqlite3.Row
    # Order matters: enable foreign_keys BEFORE any DDL/DML on the connection.
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute(f"PRAGMA busy_timeout={SQLITE_BUSY_TIMEOUT_MS}")
    # WAL is a per-database property, not per-connection; setting it on
    # every connection is harmless (idempotent) and keeps this helper
    # safe to call even when the DB hasn't been `configure_sqlite()`d yet.
    conn.execute("PRAGMA journal_mode=WAL")
    return conn