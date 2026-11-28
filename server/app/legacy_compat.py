"""Compatibility routes for the Factory cutover.

Only mounts old endpoints not yet independently migrated to Blueprints.
Native Factory BPs take priority. This is temporary migration infrastructure,
not evidence that Agent/Prompts/Config business logic has been rewritten.

AR03-ROUTE-G03（#59-b）—— 批次 B-b-1
------------------------------------
配置域（``/api/config`` / ``/api/config/save`` / ``/api/export``）与提示词域
（``/api/prompts*``）已迁成 **真 Blueprint**（``config_bp`` / ``prompts_bp``）
⇒ 它们已从本桥的白名单里 **移除**（单一路由提供者：同一份业务实现，
不许出现第二个挂载点）。

剩余由本桥接管的路由（尚未迁移的域）：

* ``/`` —— 首页（``index_bp`` 已在 B-a 注册，但 legacy 的 ``serve_index``
  与它的实现不同 ⇒ 暂由本桥保留 legacy 版本，B-b-4 统一）；
* ``/api/dependencies`` —— 依赖图（归属 tasks 域，尚未迁）；
* ``/api/discard-pile*`` —— 弃牌域（B-b-2 迁）；
* ``/api/tasks/<int:task_id>/move-to-discard`` —— 弃牌域（B-b-2 迁）；
* ``/api/agent/*`` —— Agent 域（B-b-3 迁，含 403 禁令）。
"""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path

from flask import jsonify


#: AR03-ROUTE-G03（#59-b）：``/api/config`` / ``/api/config/save`` /
#: ``/api/export`` 已由 ``config_bp`` 提供 ⇒ 从桥的白名单移除。
EXACT_ROUTES = {
    "/",
    "/api/dependencies",
    "/api/discard-pile",
    "/api/discard-pile/<int:task_id>/restore",
    "/api/tasks/<int:task_id>/move-to-discard",
}
#: AR03-ROUTE-G03（#59-b）：``/api/prompts`` 前缀已由 ``prompts_bp`` 提供
#: ⇒ 从桥的前缀白名单移除。``/api/agent/`` 仍待 B-b-3 迁移。
PREFIX_ROUTES = ("/api/agent/",)


def register_legacy_compat(app, config):
    """Bind remaining Legacy routes to the same resolved Factory DB and root."""
    project_root = Path(config["_project_root"]).resolve(strict=True)
    spec = importlib.util.find_spec("server.backend_api")
    if not spec or not spec.origin:
        raise RuntimeError("Legacy code was not found")
    module_root = Path(spec.origin).resolve(strict=True).parent.parent
    if module_root != project_root:
        raise RuntimeError("Factory and Legacy source roots disagree")

    from server import backend_api as legacy

    # Legacy handler functions use global DB_PATH instead of Flask app config.
    # Binding the absolute path avoids a cwd-based DB mismatch.
    legacy.DB_PATH = str(Path(config["_db_path"]).resolve(strict=False))
    legacy.NOTES_DIR = config["_notes_dir"]
    existing = {(r.rule, method) for r in app.url_map.iter_rules()
                for method in r.methods - {"HEAD", "OPTIONS"}}
    count = 0
    for rule in legacy.app.url_map.iter_rules():
        if not (rule.rule in EXACT_ROUTES or
                any(rule.rule.startswith(p) for p in PREFIX_ROUTES)):
            continue
        view = legacy.app.view_functions[rule.endpoint]
        if rule.rule == "/api/agent/save-note":
            # User policy: AI may modify regular tasks, not Obsidian notes.
            def blocked_note_write(**_kwargs):
                return jsonify({"error": "AI knowledge-base writes are disabled"}), 403
            view = blocked_note_write
        methods = sorted(set(rule.methods) - {"HEAD", "OPTIONS"})
        remaining = [method for method in methods
                     if (rule.rule, method) not in existing]
        if not remaining:
            continue
        app.add_url_rule(
            rule.rule,
            endpoint="compat_" + rule.endpoint,
            view_func=view,
            methods=remaining,
        )
        count += 1
        existing.update((rule.rule, method) for method in remaining)
    app.config["_compat_route_count"] = count
    return count
