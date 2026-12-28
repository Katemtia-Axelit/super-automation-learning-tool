"""server.app.extensions - 单例资源（DB connection）。

设计：
- `get_db_connection(config)` 创建新连接（每次调用独立；避免跨线程共享）
- `configure_sqlite(conn)` 强制 WAL + busy_timeout，与 backend_api.py 一致
- `make_request_conn(db_path)` 统一请求级连接：WAL + foreign_keys=ON
  + busy_timeout + row_factory（修复 bug 1+2）。实际实现位于
  `server.extensions.make_request_conn` 以避免 blueprints ⇄ app_factory
  循环依赖；本模块做 re-export 保持向后兼容。
- `SQLITE_BUSY_TIMEOUT_MS` 暴露常量（30 秒，与原代码一致）
- Phase 1 不引入 ORM / connection pool
"""

import os
import sqlite3

from server.extensions import (
    SQLITE_BUSY_TIMEOUT_MS,
    make_request_conn,
)

__all__ = [
    "SQLITE_BUSY_TIMEOUT_MS",
    "make_request_conn",
]


def _resolve_startup_db_path(config) -> str:
    """Resolve startup DB path from config; fail closed on missing or relative-without-root."""
    if not isinstance(config, dict):
        raise ValueError("config must be a mapping")
    if "_db_path" in config:
        raw = config.get("_db_path")
        if not isinstance(raw, str) or not raw.strip() or "\0" in raw:
            raise ValueError("config['_db_path'] must be a non-empty string")
        if os.path.isabs(raw):
            return raw
        project_root = config.get("_project_root")
        if not isinstance(project_root, str) or not project_root.strip():
            raise ValueError("Relative _db_path requires _project_root")
        return os.path.abspath(os.path.join(project_root, raw))

    db_cfg = config.get("database")
    raw = db_cfg.get("task_db_path") if isinstance(db_cfg, dict) else None
    if not isinstance(raw, str) or not raw.strip() or "\0" in raw:
        raise ValueError("Missing or invalid database.task_db_path")
    if os.path.isabs(raw):
        return raw
    project_root = config.get("_project_root")
    if not isinstance(project_root, str) or not project_root.strip():
        raise ValueError("Relative database.task_db_path requires _project_root")
    return os.path.abspath(os.path.join(project_root, raw))


def get_db_connection(config):
    """Open a new sqlite3 connection with row dict factory + busy timeout.

    `config` is the dict returned by `load_config()`.
    Caller is responsible for closing the connection.

    Note: this is used by `create_app()` and startup migrations for one-shot
    schema bootstrapping (configure_sqlite + ensure_all). For per-request
    connections inside services/repositories, use `make_request_conn()` instead.
    """
    db_path = _resolve_startup_db_path(config)
    conn = sqlite3.connect(db_path, timeout=SQLITE_BUSY_TIMEOUT_MS / 1000)
    conn.execute(f"PRAGMA busy_timeout={SQLITE_BUSY_TIMEOUT_MS}")
    conn.row_factory = sqlite3.Row
    return conn


def configure_sqlite(conn):
    """Enable WAL journal mode (idempotent); raise if not enabled.

    Matches original `configure_sqlite` in backend_api.py line 3439-3443.
    """
    journal_mode = conn.execute("PRAGMA journal_mode=WAL").fetchone()[0]
    if str(journal_mode).lower() != "wal":
        raise RuntimeError(f"Failed to enable SQLite WAL mode: {journal_mode}")
    print(
        f"[DB] journal_mode={journal_mode}, "
        f"busy_timeout={SQLITE_BUSY_TIMEOUT_MS}ms"
    )
