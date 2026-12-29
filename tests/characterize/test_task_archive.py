"""#95 Task archive synthetic characterization tests.

Covers:
- Archiving retains full task & cross-table history;
- Excludes archived tasks from active list, pools, draw, care-draw, and replace;
- Distinct from discard/restore;
- Preserves JSON prerequisite_ids cleanup and dependent unlock recomputation;
- Atomic transaction rollback when unlock recomputation fails mid-archive.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

SOURCE_ROOT = Path(__file__).resolve().parents[2]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from server.app import create_app  # noqa: E402
from server.repositories import task_repo  # noqa: E402
from server.services import tasks as tasks_service  # noqa: E402


def _make_cfg(root: Path, db_path: Path) -> dict:
    for sub in ("static", "vault", "prompts", "未分类", "已分类", "config"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    return {
        "server": {"host": "127.0.0.1", "port": 0, "debug": False},
        "obsidian": {"vault_path": "vault", "notes_directory": "vault"},
        "api": {"openai_api_key": "", "claude_api_key": ""},
        "database": {"task_db_path": str(db_path.relative_to(root))},
        "_project_root": str(root),
        "_static_dir": str(root / "static"),
        "_db_path": str(db_path),
        "_notes_dir": str(root / "vault"),
        "_prompts_dir": str(root / "prompts"),
        "_raw_dir": str(root / "未分类"),
        "_classified_dir": str(root / "已分类"),
        "_config_path": str(root / "config" / "config.json"),
    }


class TaskArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory(prefix="lt_task_archive_")
        self.root = Path(self.tmp.name)
        (self.root / "data").mkdir(parents=True, exist_ok=True)
        self.db_path = self.root / "data" / "synthetic_archive.sqlite3"
        self.app = create_app(_make_cfg(self.root, self.db_path))
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def test_archive_retains_history_and_excludes_from_active_draw_replace(self):
        # Create one fragment task P to archive, and one tomato task B
        p = self.client.post(
            "/api/tasks",
            json={
                "name": "Archive Target",
                "category": "study",
                "estimated_time": 10,
                "priority": 10,
            },
        ).get_json()
        pid = p["id"]
        b = self.client.post(
            "/api/tasks",
            json={
                "name": "Active Task",
                "category": "study",
                "estimated_time": 25,
                "priority": 5,
            },
        ).get_json()
        bid = b["id"]

        # Create history tied to P: timer session, feedback, gacha draw
        sess = self.client.post(
            "/api/timer/start", json={"task_id": pid, "planned_minutes": 10}
        ).get_json()
        self.client.post(
            "/api/timer/complete",
            json={"session_id": sess["session_id"], "actual_minutes": 9, "result": "completed"},
        )
        self.client.post(
            "/api/task-feedback",
            json={
                "task_id": pid,
                "event_type": "finish_on_time",
                "reason_category": "other",
                "planned_minutes": 10,
                "actual_minutes": 9,
                "completion_status": "completed",
            },
        )
        draw_p = self.client.post("/api/gacha/draw", json={"pool": "fragment"})
        self.assertEqual(draw_p.status_code, 200)
        self.assertEqual(draw_p.get_json()["task"]["id"], pid)

        # Archive P
        arch = self.client.post(
            f"/api/tasks/{pid}/archive", json={"reason": "course finished"}
        )
        self.assertEqual(arch.status_code, 200, arch.get_json())
        arch_body = arch.get_json()
        self.assertTrue(arch_body["archived"])
        self.assertEqual(arch_body["archive_reason"], "course finished")

        # Excluded from active lists (even with include_completed=true)
        active = self.client.get(
            "/api/tasks?include_completed=true&unlocked_only=false"
        ).get_json()
        self.assertNotIn(pid, [t["id"] for t in active])
        self.assertIn(bid, [t["id"] for t in active])

        # Visible in archive list & single-task history lookup
        archived_list = self.client.get("/api/tasks/archived").get_json()
        self.assertEqual([t["id"] for t in archived_list], [pid])
        single = self.client.get(f"/api/tasks/{pid}").get_json()
        self.assertEqual(single["is_archived"], 1)
        self.assertEqual(single["archive_reason"], "course finished")

        # History rows preserved in SQLite
        conn = sqlite3.connect(self.db_path)
        try:
            self.assertEqual(
                conn.execute(
                    "SELECT COUNT(*) FROM timer_sessions WHERE task_id = ?", (pid,)
                ).fetchone()[0],
                1,
            )
            self.assertEqual(
                conn.execute(
                    "SELECT COUNT(*) FROM task_feedback_events WHERE task_id = ?", (pid,)
                ).fetchone()[0],
                1,
            )
            self.assertEqual(
                conn.execute(
                    "SELECT COUNT(*) FROM gacha_records WHERE task_id = ?", (pid,)
                ).fetchone()[0],
                1,
            )
        finally:
            conn.close()

        # Excluded from pools/detail, draw, care-draw, and replace
        pools = self.client.get("/api/gacha/pools/detail").get_json()
        all_pool_ids = [
            t["id"] for pdata in pools.values() for t in pdata.get("tasks", [])
        ]
        self.assertNotIn(pid, all_pool_ids)

        for _ in range(5):
            d = self.client.post("/api/gacha/draw", json={"pool": "fragment"})
            if d.status_code == 200:
                self.assertNotEqual(d.get_json()["task"]["id"], pid)
            cd = self.client.post("/api/gacha/care-draw", json={"pool": "tomato"})
            if cd.status_code == 200:
                self.assertNotEqual(cd.get_json()["task"]["id"], pid)

        # Replace cannot target archived task, nor draw it as replacement for B
        rep_archived = self.client.post(
            "/api/gacha/replace",
            json={"task_id": pid, "reason": "other", "pool": "tomato"},
        )
        self.assertEqual(rep_archived.status_code, 400)
        rep_b = self.client.post(
            "/api/gacha/replace",
            json={"task_id": bid, "reason": "other", "pool": "fragment"},
        )
        # B is the only non-archived task, so excluding B leaves 0 eligible candidates -> 404
        self.assertEqual(rep_b.status_code, 404)

    def test_archive_is_distinct_from_discard_and_restore(self):
        p = self.client.post("/api/tasks", json={"name": "ArchivedOnly"}).get_json()
        d = self.client.post("/api/tasks", json={"name": "DiscardedOnly"}).get_json()
        pid, did = p["id"], d["id"]

        self.client.post(f"/api/tasks/{pid}/archive", json={"reason": "done"})
        self.client.post(f"/api/tasks/{did}/move-to-discard")

        discard_pile = self.client.get("/api/discard-pile").get_json()
        discard_ids = [t["id"] for t in discard_pile]
        self.assertIn(did, discard_ids)
        self.assertNotIn(pid, discard_ids)

        # Cannot restore an archived task via discard-pile restore
        restore_resp = self.client.post(f"/api/discard-pile/{pid}/restore")
        self.assertEqual(restore_resp.status_code, 400)

        archived_ids = [t["id"] for t in self.client.get("/api/tasks/archived").get_json()]
        self.assertIn(pid, archived_ids)
        self.assertNotIn(did, archived_ids)

    def test_archive_cleans_json_prerequisites_and_recomputes_unlock(self):
        p1 = self.client.post("/api/tasks", json={"name": "Prereq 1"}).get_json()["id"]
        p2 = self.client.post("/api/tasks", json={"name": "Prereq 2"}).get_json()["id"]
        c1 = self.client.post(
            "/api/tasks",
            json={"name": "Child Single", "prerequisite_ids": [p1]},
        ).get_json()["id"]
        c2 = self.client.post(
            "/api/tasks",
            json={"name": "Child Dual", "prerequisite_ids": [p1, p2]},
        ).get_json()["id"]
        c3 = self.client.post(
            "/api/tasks",
            json={"name": "Child Json Only", "prerequisite_ids": [p1]},
        ).get_json()["id"]

        # Drop task_dependencies row for c3 to verify JSON fallback cleanup
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute(
                "DELETE FROM task_dependencies WHERE task_id = ?", (c3,)
            )
            conn.commit()
        finally:
            conn.close()

        # Verify initially locked
        self.assertEqual(self.client.get(f"/api/tasks/{c1}").get_json()["is_unlocked"], 0)
        self.assertEqual(self.client.get(f"/api/tasks/{c2}").get_json()["is_unlocked"], 0)
        self.assertEqual(self.client.get(f"/api/tasks/{c3}").get_json()["is_unlocked"], 0)

        # Archive p1 -> c1 and c3 unlock, c2 keeps [p2] and stays locked
        resp = self.client.post(f"/api/tasks/{p1}/archive")
        self.assertEqual(resp.status_code, 200)
        c1_after = self.client.get(f"/api/tasks/{c1}").get_json()
        c2_after = self.client.get(f"/api/tasks/{c2}").get_json()
        c3_after = self.client.get(f"/api/tasks/{c3}").get_json()

        self.assertEqual(c1_after["prerequisite_ids"], [])
        self.assertEqual(c1_after["is_unlocked"], 1)
        self.assertEqual(c3_after["prerequisite_ids"], [])
        self.assertEqual(c3_after["is_unlocked"], 1)
        self.assertEqual(c2_after["prerequisite_ids"], [p2])
        self.assertEqual(c2_after["is_unlocked"], 0)

    def test_archive_transaction_rolls_back_on_error(self):
        p = self.client.post("/api/tasks", json={"name": "Rollback Parent"}).get_json()["id"]
        c = self.client.post(
            "/api/tasks",
            json={"name": "Rollback Child", "prerequisite_ids": [p]},
        ).get_json()["id"]

        with self.app.app_context():
            with mock.patch.object(
                task_repo,
                "recompute_task_unlock",
                side_effect=RuntimeError("simulated unlock failure"),
            ):
                with self.assertRaises(RuntimeError):
                    tasks_service.archive_task_action(p, reason="should rollback")

        # Verify zero partial state committed
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            p_row = conn.execute("SELECT * FROM tasks WHERE id = ?", (p,)).fetchone()
            c_row = conn.execute("SELECT * FROM tasks WHERE id = ?", (c,)).fetchone()
            deps = conn.execute(
                "SELECT * FROM task_dependencies WHERE task_id = ? AND depends_on_task_id = ?",
                (c, p),
            ).fetchall()
            self.assertEqual(p_row["is_archived"] or 0, 0)
            self.assertIsNone(p_row["archived_at"])
            self.assertEqual(json.loads(c_row["prerequisite_ids"]), [p])
            self.assertEqual(c_row["is_unlocked"], 0)
            self.assertEqual(len(deps), 1)
        finally:
            conn.close()

    def test_delete_endpoint_archives_atomically_retains_history_and_is_idempotent(self):
        p = self.client.post(
            "/api/tasks",
            json={
                "name": "Delete Target",
                "category": "study",
                "estimated_time": 10,
                "priority": 10,
                "tags": ["history-tag"],
            },
        ).get_json()
        pid = p["id"]
        c_edge = self.client.post(
            "/api/tasks",
            json={"name": "Dependent Edge", "prerequisite_ids": [pid]},
        ).get_json()["id"]
        c_json = self.client.post(
            "/api/tasks",
            json={"name": "Dependent JSON Only", "prerequisite_ids": [pid]},
        ).get_json()["id"]
        other = self.client.post(
            "/api/tasks",
            json={"name": "Remaining Active", "estimated_time": 25},
        ).get_json()["id"]

        # Remove task_dependencies row for c_json to verify JSON-only detach/unlock
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute("DELETE FROM task_dependencies WHERE task_id = ?", (c_json,))
            conn.commit()
        finally:
            conn.close()

        # Attach history: timer session, feedback event, gacha draw
        sess = self.client.post(
            "/api/timer/start", json={"task_id": pid, "planned_minutes": 10}
        ).get_json()
        self.client.post(
            "/api/timer/complete",
            json={"session_id": sess["session_id"], "actual_minutes": 10, "result": "completed"},
        )
        self.client.post(
            "/api/task-feedback",
            json={
                "task_id": pid,
                "event_type": "finish_on_time",
                "reason_category": "other",
                "planned_minutes": 10,
                "actual_minutes": 10,
                "completion_status": "completed",
            },
        )
        self.client.post("/api/gacha/draw", json={"pool": "fragment"})

        # Missing task -> 404
        self.assertEqual(self.client.delete("/api/tasks/999999").status_code, 404)

        # Rollback on mid-archive error via DELETE
        with self.app.app_context():
            with mock.patch.object(
                task_repo,
                "recompute_task_unlock",
                side_effect=RuntimeError("simulated delete unlock failure"),
            ):
                fail_resp = self.client.delete(f"/api/tasks/{pid}")
                self.assertEqual(fail_resp.status_code, 500)

        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            p_mid = conn.execute("SELECT * FROM tasks WHERE id = ?", (pid,)).fetchone()
            c_mid = conn.execute("SELECT * FROM tasks WHERE id = ?", (c_edge,)).fetchone()
            self.assertEqual(p_mid["is_archived"] or 0, 0)
            self.assertEqual(json.loads(c_mid["prerequisite_ids"]), [pid])
            self.assertEqual(c_mid["is_unlocked"], 0)
        finally:
            conn.close()

        # Real HTTP DELETE archives atomically
        del_resp = self.client.delete(f"/api/tasks/{pid}")
        self.assertEqual(del_resp.status_code, 200, del_resp.get_json())
        del_body = del_resp.get_json()
        self.assertTrue(del_body["archived"])
        self.assertFalse(del_body["already_archived"])
        first_archived_at = del_body["archived_at"]
        first_reason = del_body["archive_reason"]
        self.assertEqual(first_reason, "deleted")

        # Dependents detached & unlocked
        c_edge_after = self.client.get(f"/api/tasks/{c_edge}").get_json()
        c_json_after = self.client.get(f"/api/tasks/{c_json}").get_json()
        self.assertEqual(c_edge_after["prerequisite_ids"], [])
        self.assertEqual(c_edge_after["is_unlocked"], 1)
        self.assertEqual(c_json_after["prerequisite_ids"], [])
        self.assertEqual(c_json_after["is_unlocked"], 1)

        # Excluded from active list and gacha pools/draw
        active_ids = [
            t["id"]
            for t in self.client.get(
                "/api/tasks?include_completed=true&unlocked_only=false"
            ).get_json()
        ]
        self.assertNotIn(pid, active_ids)
        self.assertIn(other, active_ids)
        pools = self.client.get("/api/gacha/pools/detail").get_json()
        all_pool_ids = [
            t["id"] for pdata in pools.values() for t in pdata.get("tasks", [])
        ]
        self.assertNotIn(pid, all_pool_ids)

        # History & task row preserved in SQLite
        conn = sqlite3.connect(self.db_path)
        try:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM tasks WHERE id = ?", (pid,)).fetchone()[0],
                1,
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM task_tags WHERE task_id = ?", (pid,)).fetchone()[0],
                1,
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM timer_sessions WHERE task_id = ?", (pid,)).fetchone()[0],
                1,
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM task_feedback_events WHERE task_id = ?", (pid,)).fetchone()[0],
                1,
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM gacha_records WHERE task_id = ?", (pid,)).fetchone()[0],
                1,
            )
        finally:
            conn.close()

        # Repeated DELETE is idempotent and preserves original archive metadata
        del_again = self.client.delete(f"/api/tasks/{pid}")
        self.assertEqual(del_again.status_code, 200)
        again_body = del_again.get_json()
        self.assertTrue(again_body["archived"])
        self.assertTrue(again_body["already_archived"])
        self.assertEqual(again_body["archived_at"], first_archived_at)
        self.assertEqual(again_body["archive_reason"], first_reason)

        # Direct service delete_task_action also archives rather than physically deleting
        with self.app.app_context():
            self.assertTrue(tasks_service.delete_task_action(other))
        conn = sqlite3.connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT is_archived FROM tasks WHERE id = ?", (other,)
            ).fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row[0], 1)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
