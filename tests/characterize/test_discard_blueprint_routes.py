"""AR03-ROUTE-G03 / Issue #59-b —— 批次 B-b-2：弃牌域的 **行为特征** 测试。

范围
----
弃牌域（``discard_bp``，3 条路由）：

* ``GET  /api/discard-pile``                      —— 列出弃牌堆中的任务；
* ``POST /api/discard-pile/<int:task_id>/restore`` —— 从弃牌堆恢复到卡池；
* ``POST /api/tasks/<int:task_id>/move-to-discard`` —— 把任务移入弃牌堆。

语义要点（迁移后 **更严格**，不是更宽松）
------------------------------------------
* 恢复一个 **未到期** 的任务 → ``409``，**零副作用**；
* 恢复一个 **已完成的非周期任务** → ``409``（不能绕过完成状态）；
* 移入弃牌堆是 **幂等** 的 —— 已完成的任务重复移入 **不重复** 增加
  ``completed_count``；
* 恢复 **绝不** 改写 ``completed_count`` / ``last_completed_at``。

红线
----
* 合成根（``TemporaryDirectory``）内的 DB；
* **绝不** 触碰 ``data/task_publisher.db*`` / ``src/notes/**`` /
  ``config/config.json``。

本文件是 **表征测试**（characterization）：锁定迁移后的 **既有** 行为，
不是新增行为。
"""

from __future__ import annotations

import sqlite3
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

from sandbox_env import available_port, materialize, seed  # noqa: E402


def _build_sandbox():
    """铺一个合成根：复制 ``server/**`` 源码 + 铺底 schema。

    返回 ``(root, tempdir)`` —— 调用方负责 ``tempdir.cleanup()``。
    """
    temp = TemporaryDirectory(prefix="lt_b_b2_")
    root = materialize(Path(temp.name) / "sandbox", available_port())
    seed(root)
    return root, temp


def _make_cfg(root: Path):
    """构造只指向合成根的配置（``create_app`` 接受显式配置）。"""
    db_path = root / "data" / "synthetic.sqlite3"
    return {
        "server": {"host": "127.0.0.1", "port": 0, "debug": False},
        "obsidian": {"vault_path": "vault", "notes_directory": "vault"},
        "api": {"openai_api_key": "", "claude_api_key": ""},
        "database": {"task_db_path": str(db_path)},
        "_project_root": str(_PROJECT_ROOT),
        "_static_dir": str(root / "static"),
        "_db_path": str(db_path),
        "_notes_dir": str(root / "vault"),
        "_config_path": str(root / "config" / "config.json"),
        "_prompts_dir": str(root / "prompts"),
    }


class DiscardDomainTests(unittest.TestCase):
    """弃牌域 3 条路由的行为特征。"""

    def setUp(self):
        self.root, self._temp = _build_sandbox()
        self.addCleanup(self._temp.cleanup)
        from server.app import create_app

        self.app = create_app(_make_cfg(self.root))
        self.client = self.app.test_client()
        self.db_path = self.root / "data" / "synthetic.sqlite3"

    # -- helpers ---------------------------------------------------------

    def _insert_task(self, **columns):
        defaults = {
            "name": "discard-probe",
            "completed": 0,
            "in_discard_pile": 0,
            "repeat_type": "none",
            "completed_count": 0,
        }
        defaults.update(columns)
        conn = sqlite3.connect(str(self.db_path))
        try:
            keys = list(defaults.keys())
            placeholders = ", ".join("?" for _ in keys)
            cursor = conn.execute(
                f"INSERT INTO tasks ({', '.join(keys)}) VALUES ({placeholders})",
                [defaults[key] for key in keys],
            )
            conn.commit()
            return cursor.lastrowid
        finally:
            conn.close()

    def _fetch(self, task_id):
        conn = sqlite3.connect(str(self.db_path))
        try:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM tasks WHERE id = ?", (task_id,)
            ).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    # -- GET /api/discard-pile ------------------------------------------

    def test_list_returns_empty_array_when_pile_is_empty(self):
        """弃牌堆为空 → 空数组（不是 ``null``，也不是 404）。"""
        response = self.client.get("/api/discard-pile")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(force=True), [])

    def test_list_only_returns_tasks_in_the_discard_pile(self):
        """只有 ``in_discard_pile=1`` 的任务出现在列表里。"""
        inside = self._insert_task(name="inside", in_discard_pile=1)
        self._insert_task(name="outside", in_discard_pile=0)

        body = self.client.get("/api/discard-pile").get_json(force=True)
        names = [item["name"] for item in body]
        self.assertEqual(names, ["inside"])
        self.assertEqual(body[0]["id"], inside)

    def test_list_explains_exactly_which_cards_restore_will_block(self):
        completed = self._insert_task(completed=1, in_discard_pile=1)
        future = self._insert_task(in_discard_pile=1, next_available_at="2090-01-01T00:00:00")
        due = self._insert_task(completed=1, in_discard_pile=1, repeat_type="daily",
                                last_completed_at="2020-01-01T08:00:00")
        manual = self._insert_task(in_discard_pile=1)
        ids = (completed, future, due, manual)
        before = {tid: self._fetch(tid) for tid in ids}
        items = {item["id"]: item for item in self.client.get("/api/discard-pile").get_json()}
        self.assertEqual({tid: self._fetch(tid) for tid in ids}, before)
        for tid in (completed, future):
            response = self.client.post(f"/api/discard-pile/{tid}/restore")
            self.assertEqual(response.status_code, 409)
            self.assertEqual(items[tid]["restore_block_reason"], response.get_json()["error"])
            self.assertEqual(self._fetch(tid), before[tid])
        for tid in (due, manual):
            self.assertIsNone(items[tid]["restore_block_reason"])
            self.assertEqual(self.client.post(f"/api/discard-pile/{tid}/restore").status_code, 200)

    # -- POST /api/tasks/<id>/move-to-discard ---------------------------

    def test_move_to_discard_marks_the_task(self):
        """移入弃牌堆 → ``in_discard_pile=1``。"""
        task_id = self._insert_task(name="manual-discard")
        response = self.client.post(f"/api/tasks/{task_id}/move-to-discard")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json(force=True),
            {"message": "Task moved to discard pile"},
        )
        self.assertEqual(self._fetch(task_id)["in_discard_pile"], 1)

    def test_move_to_discard_of_manual_task_keeps_completion_fields(self):
        """**未完成** 的任务手动弃牌 → 不改 ``completed_count``。"""
        task_id = self._insert_task(name="manual", completed=0, completed_count=3)
        self.client.post(f"/api/tasks/{task_id}/move-to-discard")
        row = self._fetch(task_id)
        self.assertEqual(row["in_discard_pile"], 1)
        self.assertEqual(row["completed_count"], 3)

    def test_move_to_discard_of_completed_task_counts_once(self):
        """已完成任务首次弃牌 → ``completed_count + 1``。"""
        task_id = self._insert_task(name="done", completed=1, completed_count=0)
        self.client.post(f"/api/tasks/{task_id}/move-to-discard")
        row = self._fetch(task_id)
        self.assertEqual(row["in_discard_pile"], 1)
        self.assertEqual(row["completed_count"], 1)
        self.assertIsNotNone(row["last_completed_at"])

    def test_move_to_discard_is_idempotent_for_completed_task(self):
        """已完成任务重复弃牌 → **不重复** 计数（幂等）。"""
        task_id = self._insert_task(name="done-twice", completed=1, completed_count=0)
        self.client.post(f"/api/tasks/{task_id}/move-to-discard")
        self.client.post(f"/api/tasks/{task_id}/move-to-discard")
        self.assertEqual(self._fetch(task_id)["completed_count"], 1)

    def test_move_to_discard_of_unknown_task_is_a_noop(self):
        """任务不存在 → 200（幂等的空操作），**不** 500。"""
        response = self.client.post("/api/tasks/999999/move-to-discard")
        self.assertEqual(response.status_code, 200)

    # -- POST /api/discard-pile/<id>/restore -----------------------------

    def test_restore_unknown_task_returns_404(self):
        """任务不存在 → 404。"""
        response = self.client.post("/api/discard-pile/999999/restore")
        self.assertEqual(response.status_code, 404)
        self.assertIn("error", response.get_json(force=True))

    def test_restore_task_not_in_pile_returns_400(self):
        """不在弃牌堆 → 400。"""
        task_id = self._insert_task(name="not-piled")
        response = self.client.post(f"/api/discard-pile/{task_id}/restore")
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.get_json(force=True))

    def test_restore_manual_task_moves_it_back_to_the_pile(self):
        """未完成的手动弃牌 → 恢复成功（200）。"""
        task_id = self._insert_task(name="restorable", in_discard_pile=1)
        response = self.client.post(f"/api/discard-pile/{task_id}/restore")
        self.assertEqual(response.status_code, 200)
        body = response.get_json(force=True)
        self.assertTrue(body["restored"])
        self.assertEqual(body["task_id"], task_id)
        self.assertEqual(self._fetch(task_id)["in_discard_pile"], 0)

    def test_restore_future_blocked_task_returns_409(self):
        """**未到期** 的任务 → 409，且 **零副作用**。"""
        task_id = self._insert_task(
            name="shielded", in_discard_pile=1, next_available_at="2999-01-01T00:00:00"
        )
        response = self.client.post(f"/api/discard-pile/{task_id}/restore")
        self.assertEqual(response.status_code, 409)
        row = self._fetch(task_id)
        self.assertEqual(row["in_discard_pile"], 1)
        self.assertEqual(row["next_available_at"], "2999-01-01T00:00:00")

    def test_restore_completed_non_recurring_task_returns_409(self):
        """已完成的 **非周期** 任务 → 409（不能绕过完成状态）。"""
        task_id = self._insert_task(
            name="once-done", completed=1, repeat_type="none", in_discard_pile=1
        )
        response = self.client.post(f"/api/discard-pile/{task_id}/restore")
        self.assertEqual(response.status_code, 409)
        row = self._fetch(task_id)
        self.assertEqual(row["completed"], 1)
        self.assertEqual(row["in_discard_pile"], 1)

    def test_restore_due_recurring_task_succeeds_without_rewriting_counters(self):
        """已到期的 **周期** 任务 → 恢复成功，且 **不改写** 计数。"""
        task_id = self._insert_task(
            name="daily-due",
            completed=1,
            repeat_type="daily",
            in_discard_pile=1,
            completed_count=5,
            last_completed_at="2000-01-01T12:00:00",
        )
        response = self.client.post(f"/api/discard-pile/{task_id}/restore")
        self.assertEqual(response.status_code, 200)
        row = self._fetch(task_id)
        self.assertEqual(row["in_discard_pile"], 0)
        self.assertEqual(row["completed"], 0)
        # 计数与最后完成时间 **绝不** 被恢复动作改写。
        self.assertEqual(row["completed_count"], 5)
        self.assertEqual(row["last_completed_at"], "2000-01-01T12:00:00")


class SingleProviderTests(unittest.TestCase):
    """单一路由提供者：弃牌域 **不得** 有第二个挂载点。"""

    def test_discard_routes_are_owned_by_the_blueprint(self):
        """弃牌域的路由 endpoint 必须属于 ``discard`` BP。"""
        root, temp = _build_sandbox()
        self.addCleanup(temp.cleanup)

        from server.app import create_app

        app = create_app(_make_cfg(root))
        owners = {}
        for rule in app.url_map.iter_rules():
            for method in rule.methods - {"HEAD", "OPTIONS"}:
                owners[(rule.rule, method)] = rule.endpoint

        for key in (
            ("/api/discard-pile", "GET"),
            ("/api/discard-pile/<int:task_id>/restore", "POST"),
            ("/api/tasks/<int:task_id>/move-to-discard", "POST"),
        ):
            self.assertIn(key, owners, key)
            self.assertTrue(
                owners[key].startswith("discard."),
                f"{key} 的 endpoint 是 {owners[key]}（期望由 discard BP 提供）",
            )

    def test_legacy_backend_api_no_longer_owns_discard_routes(self):
        """legacy 单体 **不得** 再持有这三条路由（单一路由提供者）。"""
        source = (
            _PROJECT_ROOT / "server" / "backend_api.py"
        ).read_text(encoding="utf-8")
        self.assertNotIn("@app.route('/api/discard-pile'", source)
        self.assertNotIn("@app.route('/api/discard-pile/<int:task_id>/restore'", source)
        self.assertNotIn("@app.route('/api/tasks/<int:task_id>/move-to-discard'", source)

    def test_compat_bridge_no_longer_lists_the_discard_routes(self):
        """兼容桥的白名单 **不得** 再含弃牌路由（否则会双挂载）。"""
        compat = (
            _PROJECT_ROOT / "server" / "app" / "legacy_compat.py"
        ).read_text(encoding="utf-8")
        self.assertNotIn('"/api/discard-pile"', compat)
        self.assertNotIn('"/api/tasks/<int:task_id>/move-to-discard"', compat)


if __name__ == "__main__":
    unittest.main()
