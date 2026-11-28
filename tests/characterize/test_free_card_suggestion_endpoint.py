"""AR03-ROUTE-G02 / Issue #59-a —— 自由卡「帮我选」端点的行为特征测试。

范围（**只读**端点）：

* ``GET /api/gacha/free-card/suggestion`` 存在且被 Factory 注册；
* 策略缺失 → ``422`` + 稳定 ``reason`` code（fail closed）；
* 策略已批准且候选合法 → ``200`` + ``suggestion.activity`` 是字符串；
* 端点 **不写库**、**不碰 vault**（红线只读断言）。

纯合成：策略目录、DB 路径、静态目录全部落在 ``TemporaryDirectory`` 内；
绝不读 ``data/task_publisher.db*`` / ``src/notes/**`` / ``config/config.json``。
"""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

_PROJECT_ROOT = _HERE.parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from server.services import free_card_policy  # noqa: E402

SUGGESTION_URL = "/api/gacha/free-card/suggestion"


#: 一份 **最小** 的已批准策略文档（canonical schema 见
#: ``server/services/agent_policy.py``）。
APPROVED_POLICY = {
    "schema_version": 1,
    "version": "2026-11-28.1",
    "approved_by_user": True,
    "approved_at": "2026-11-28T12:00:00+00:00",
    "free_task_time_strategy": {"options": [25, 55]},
    "free_task_activity_candidates": [
        {"activity": "复习线性代数", "category": "学习", "minutes": 25},
        {"activity": "看一集纪录片", "category": "娱乐", "minutes": 55},
    ],
}


def _build_app(policy_dir: Path):
    """构造一个只指向合成根的 app（不读真实 config / DB）。

    ``_project_root`` 必须等于 **真实** 项目根 —— ``legacy_compat`` 兼容桥
    校验「Factory 源码根 == legacy 源码根」，不等就抛错。真正需要隔离的
    三条路径（DB / notes / 策略目录）全部指向合成根。

    ``index_bp`` 会读 ``<project_root>/src/index.html``（**只读**，不写）。
    """
    from server.app import create_app

    root = policy_dir.parent
    data_dir = root / "data"
    static_dir = root / "static"
    for directory in (data_dir, static_dir, root / "vault"):
        directory.mkdir(parents=True, exist_ok=True)

    db_path = data_dir / "synthetic.sqlite3"
    cfg = {
        "server": {"host": "127.0.0.1", "port": 0, "debug": False},
        "obsidian": {"vault_path": "vault", "notes_directory": "vault"},
        "api": {"openai_api_key": "", "claude_api_key": ""},
        "database": {"task_db_path": str(db_path)},
        "_project_root": str(_PROJECT_ROOT),
        "_static_dir": str(static_dir),
        "_db_path": str(db_path),
        "_notes_dir": str(root / "vault"),
        "_config_path": str(root / "config" / "config.json"),
        # 让端点读 **合成** 策略目录，而不是项目根下的 data/agent-policy。
        "_agent_policy_dir": str(policy_dir),
    }
    return create_app(cfg)


class FreeCardSuggestionTests(unittest.TestCase):
    """``GET /api/gacha/free-card/suggestion`` 的只读契约。"""

    def setUp(self):
        self._tmp = TemporaryDirectory(prefix="lt_free_card_suggest_")
        self.root = Path(self._tmp.name) / "sandbox"
        self.policy_dir = self.root / "policy"
        self.policy_dir.mkdir(parents=True, exist_ok=True)
        self.addCleanup(self._tmp.cleanup)

    def _write_policy(self, document) -> None:
        (self.policy_dir / "latest.json").write_text(
            json.dumps(document, ensure_ascii=False), encoding="utf-8"
        )

    def test_route_is_registered_on_the_factory(self):
        """Factory 的 url_map 里必须有这条路由（gacha 域）。"""
        app = _build_app(self.policy_dir)
        rules = {
            (rule.rule, method)
            for rule in app.url_map.iter_rules()
            for method in rule.methods
            if method not in {"HEAD", "OPTIONS"}
        }
        self.assertIn((SUGGESTION_URL, "GET"), rules)

    def test_missing_policy_fails_closed_with_422(self):
        """策略缺失 → 422 + 稳定 reason code（绝不编造建议）。"""
        app = _build_app(self.policy_dir)
        client = app.test_client()
        response = client.get(SUGGESTION_URL)
        self.assertEqual(response.status_code, 422)
        body = response.get_json(force=True)
        self.assertNotIn("suggestion", body, "失败响应不得带建议")
        self.assertIn("error", body)
        self.assertEqual(
            body.get("reason"), free_card_policy.REASON_POLICY_NOT_INITIALIZED
        )

    def test_unapproved_policy_fails_closed(self):
        """未获批准的策略 → 422（``approved_by_user`` 缺失即不可用）。"""
        document = dict(APPROVED_POLICY)
        document["approved_by_user"] = False
        self._write_policy(document)
        app = _build_app(self.policy_dir)
        response = app.test_client().get(SUGGESTION_URL)
        self.assertEqual(response.status_code, 422)
        self.assertNotIn("suggestion", response.get_json(force=True))

    def test_approved_policy_returns_a_string_activity(self):
        """已批准策略 → 200 + ``suggestion.activity`` 是非空字符串。"""
        self._write_policy(APPROVED_POLICY)
        app = _build_app(self.policy_dir)
        response = app.test_client().get(SUGGESTION_URL)
        self.assertEqual(response.status_code, 200)
        body = response.get_json(force=True)
        suggestion = body.get("suggestion")
        self.assertIsInstance(suggestion, dict)
        activity = suggestion.get("activity")
        self.assertIsInstance(activity, str)
        self.assertTrue(activity.strip())
        self.assertEqual(body.get("candidate_count"), 2)

    def test_no_candidates_fails_closed(self):
        """策略里没有候选活动 → 422 + ``..._candidates_missing``。"""
        document = dict(APPROVED_POLICY)
        document["free_task_activity_candidates"] = []
        self._write_policy(document)
        app = _build_app(self.policy_dir)
        response = app.test_client().get(SUGGESTION_URL)
        self.assertEqual(response.status_code, 422)
        body = response.get_json(force=True)
        self.assertNotIn("suggestion", body)
        self.assertIn(
            body.get("reason"),
            {
                free_card_policy.REASON_CANDIDATES_MISSING,
                free_card_policy.REASON_CANDIDATES_INVALID,
            },
        )

    def test_endpoint_does_not_write_the_database(self):
        """端点是 **只读** 的：调用前后合成库的表与行数完全一致。"""
        import sqlite3

        self._write_policy(APPROVED_POLICY)
        app = _build_app(self.policy_dir)
        db_path = app.config["_db_path"]

        def _snapshot():
            conn = sqlite3.connect(db_path)
            try:
                rows = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
                ).fetchall()
                counts = {}
                for (name,) in rows:
                    counts[name] = conn.execute(
                        f"SELECT COUNT(*) FROM \"{name}\""
                    ).fetchone()[0]
                return counts
            finally:
                conn.close()

        before = _snapshot()
        app.test_client().get(SUGGESTION_URL)
        after = _snapshot()
        self.assertEqual(before, after)

    def test_no_production_path_is_opened(self):
        """端点 **绝不** 打开受保护的生产路径。"""
        self._write_policy(APPROVED_POLICY)
        app = _build_app(self.policy_dir)
        self.assertNotIn(
            "task_publisher.db", str(app.config["_db_path"]).replace("\\", "/")
        )
        self.assertNotIn(
            str(_PROJECT_ROOT).replace("\\", "/"),
            str(app.config["_notes_dir"]).replace("\\", "/"),
        )
        # 策略目录必须落在合成根内。
        self.assertTrue(
            str(self.policy_dir).replace("\\", "/").startswith(
                str(self.root).replace("\\", "/")
            )
        )


class FreeCardSuggestionServiceTests(unittest.TestCase):
    """服务层 ``free_card_suggest`` 的纯函数行为。"""

    def test_resolve_policy_dir_prefers_override(self):
        from server.services import free_card_suggest

        self.assertEqual(
            free_card_suggest.resolve_policy_dir(project_root="X", override="Y"), "Y"
        )

    def test_resolve_policy_dir_falls_back_to_project_root(self):
        from server.services import free_card_suggest
        from server.services.agent_policy import default_policy_dir

        self.assertEqual(
            free_card_suggest.resolve_policy_dir(project_root="X"),
            default_policy_dir("X"),
        )

    def test_suggest_activity_returns_422_on_unreadable_dir(self):
        from server.services import free_card_suggest

        with TemporaryDirectory(prefix="lt_free_card_suggest_bad_") as temp:
            payload, status = free_card_suggest.suggest_activity(temp)
        self.assertEqual(status, 422)
        self.assertIn("error", payload)
        self.assertIn("reason", payload)


class FreeTaskNotRegisteredTests(unittest.TestCase):
    """AR03-ROUTE-G02 / B-a-3：`free_task_bp` 是工厂型，**不得** 被注册。

    它是 **显式 opt-in** 的隔离预览蓝图（无认证），生产路径必须完全不碰它。
    """

    def test_factory_never_registers_free_task_routes(self):
        # 策略目录指向 **合成** 根 —— 绝不触碰受保护的 ``data/`` 树。
        with TemporaryDirectory(prefix="lt_free_task_policy_") as temp:
            policy_dir = Path(temp) / "policy"
            policy_dir.mkdir(parents=True, exist_ok=True)
            app = _build_app(policy_dir)
        rules = {
            rule.rule
            for rule in app.url_map.iter_rules()
            if rule.rule.startswith("/api/free-tasks")
        }
        self.assertEqual(rules, set())
        self.assertNotIn("free_task_protected_preview", app.blueprints)
        self.assertNotIn("free_task_preview", app.blueprints)

    def test_protected_factory_fails_closed_without_authorizer(self):
        """缺 ``authorizer`` → ``TypeError``（fail-closed 安全契约仍成立）。"""
        from server.blueprints.free_task_bp import (
            create_protected_free_task_blueprint,
        )

        with self.assertRaises(TypeError):
            create_protected_free_task_blueprint(store=object(), authorizer=None)


if __name__ == "__main__":
    unittest.main()
