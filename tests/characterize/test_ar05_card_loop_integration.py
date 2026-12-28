# -*- coding: utf-8 -*-
"""AR05: Synthetic tempfile-only Factory/Legacy card-loop integration characterization.

Covers:
1. Full standard card loop on both Factory (``run_app.py``) and Legacy
   (``server/backend_api.py``) entrypoints:
   create -> draw -> timer start/pause/resume/complete -> task complete ->
   move-to-discard -> completion feedback & event feedback -> discard pile view.
2. Skip / replace / manual discard & restore contracts (including 409 guard on
   completed non-recurring restore and 400 guard on missing replace reason).
3. Distinct free-card vs standard-card behavior:
   - policy fail-closed 422 without approved policy, 200 suggestion with
     synthetic approved policy in tempfile sandbox;
   - interrupted free card (``result='abandoned'``) MUST NOT mark the task
     completed or move it to discard pile;
   - smooth free-card completion contrasts cleanly with interruption.
4. SQLite transaction & instance isolation (separate temp sandboxes do not leak
   state; invalid payloads fail closed without partial DB mutations).

Redline: uses ONLY ``tests.characterize.sandbox_env`` inside ``tempfile``
directories; never touches ``data/``, ``config/config.json``, or ``src/notes/``.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tests.characterize import sandbox_env  # noqa: E402


class _CardLoopIntegrationBase(unittest.TestCase):
    """Shared HTTP + SQLite helpers over isolated synthetic sandboxes."""

    def _new_sandbox(self, *, with_policy: bool = False):
        tmp = Path(tempfile.mkdtemp(prefix="lt_ar05_card_loop_"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        port = sandbox_env.available_port()
        root = sandbox_env.materialize(tmp / "root", port)
        sandbox_env.seed(root)
        if with_policy:
            self._write_synthetic_policy(root)
        return root, port, root / "data" / "synthetic.sqlite3"

    def _write_synthetic_policy(self, root: Path) -> None:
        policy_dir = root / "data" / "agent-policy"
        policy_dir.mkdir(parents=True, exist_ok=True)
        now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        policy = {
            "schema_version": 1,
            "version": "2026-12-28.1",
            "approved_by_user": True,
            "approved_at": now_utc,
            "free_task_time_strategy": {"options": [25, 55]},
            "free_task_activity_candidates": [
                {"activity": "合成自由阅读", "category": "study", "minutes": 25}
            ],
        }
        (policy_dir / "latest.json").write_text(
            json.dumps(policy, ensure_ascii=False), encoding="utf-8"
        )

    def _req(self, base: str, method: str, path: str, body=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = Request(base + path, data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urlopen(req, timeout=10) as resp:
                raw = resp.read().decode("utf-8", "replace")
                return resp.status, (json.loads(raw) if raw else None)
        except HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace")
            try:
                parsed = json.loads(raw) if raw else None
            except ValueError:
                parsed = raw
            return exc.code, parsed

    def _run_full_standard_loop(self, mode: str) -> None:
        root, port, db = self._new_sandbox()
        with sandbox_env.server(root, mode, port) as base:
            # 1. Create a standard task in fragment range [0, 15) for deterministic draw
            status, created = self._req(
                base,
                "POST",
                "/api/tasks",
                {
                    "name": "AR05-Standard-Loop",
                    "category": "study",
                    "task_type": "standard",
                    "estimated_time": 10,
                    "repeat_type": "daily",
                    "priority": 9,
                    "tags": ["ar05-std"],
                },
            )
            self.assertEqual(201, status, created)
            task_id = created["id"]

            status, fetched = self._req(base, "GET", f"/api/tasks/{task_id}")
            self.assertEqual(200, status)
            self.assertEqual("standard", fetched["task_type"])

            # 2. Draw card
            status, drawn = self._req(
                base,
                "POST",
                "/api/gacha/draw",
                {"pool": "fragment", "energy": "medium", "preferred_tag": "ar05-std"},
            )
            self.assertEqual(200, status, drawn)
            self.assertEqual(task_id, drawn["task"]["id"])
            self.assertEqual("standard", drawn["task"]["task_type"])
            self.assertTrue(drawn["can_replace"])

            # 3. Timer start -> active -> pause -> resume -> complete
            status, started = self._req(
                base,
                "POST",
                "/api/timer/start",
                {"task_id": task_id, "planned_minutes": 10},
            )
            self.assertEqual(200, status, started)
            session_id = started["session_id"]
            self.assertIsInstance(session_id, int)

            status, active = self._req(base, "GET", "/api/timer/active")
            self.assertEqual(200, status)
            self.assertEqual(session_id, active["id"])
            self.assertFalse(active["is_paused"])

            status, paused = self._req(base, "POST", "/api/timer/pause", {})
            self.assertEqual(200, status, paused)
            self.assertTrue(paused["is_paused"])

            status, resumed = self._req(base, "POST", "/api/timer/resume", {})
            self.assertEqual(200, status, resumed)
            self.assertFalse(resumed["is_paused"])

            status, ended = self._req(
                base,
                "POST",
                "/api/timer/complete",
                {"session_id": session_id, "actual_minutes": 8, "result": "completed"},
            )
            self.assertEqual(200, status, ended)
            self.assertTrue(ended["ended"])
            self.assertEqual((200, None), self._req(base, "GET", "/api/timer/active"))

            # 4. Complete task + move to discard + record both feedbacks
            status, comp = self._req(base, "POST", f"/api/tasks/{task_id}/complete", {})
            self.assertEqual(200, status, comp)
            self.assertIn("unlocked_tasks", comp)

            status, disc = self._req(base, "POST", f"/api/tasks/{task_id}/move-to-discard", {})
            self.assertEqual(200, status, disc)

            status, fb_comp = self._req(
                base,
                "POST",
                f"/api/tasks/{task_id}/feedback",
                {"energy_after": 7, "mood_after": 3},
            )
            self.assertEqual(200, status, fb_comp)
            self.assertTrue(fb_comp["feedback_recorded"])

            status, fb_evt = self._req(
                base,
                "POST",
                "/api/task-feedback",
                {
                    "task_id": task_id,
                    "event_type": "finish_on_time",
                    "planned_minutes": 10,
                    "actual_minutes": 8,
                    "completion_status": "completed",
                    "reason_category": "other",
                    "reason_detail": "按时完成",
                    "note": None,
                },
            )
            self.assertEqual(201, status, fb_evt)
            self.assertTrue(fb_evt["saved"])

            # 5. Discard pile & SQLite persistence check
            status, pile = self._req(base, "GET", "/api/discard-pile")
            self.assertEqual(200, status)
            pile_ids = [item["id"] for item in pile]
            self.assertIn(task_id, pile_ids)

            conn = sqlite3.connect(str(db))
            try:
                row = conn.execute(
                    "SELECT completed, in_discard_pile, completed_count, draw_count_today "
                    "FROM tasks WHERE id=?",
                    (task_id,),
                ).fetchone()
                self.assertEqual((1, 1, 1, 1), row)
                sess = conn.execute(
                    "SELECT status, result, actual_minutes FROM timer_sessions WHERE id=?",
                    (session_id,),
                ).fetchone()
                self.assertEqual(("ended", "completed", 8), sess)
                evt_cnt = conn.execute(
                    "SELECT COUNT(*) FROM task_feedback_events "
                    "WHERE task_id=? AND event_type='finish_on_time'",
                    (task_id,),
                ).fetchone()[0]
                self.assertEqual(1, evt_cnt)
                comp_cnt = conn.execute(
                    "SELECT COUNT(*) FROM task_completion_feedback WHERE task_id=?",
                    (task_id,),
                ).fetchone()[0]
                self.assertEqual(1, comp_cnt)
            finally:
                conn.close()

    def _run_skip_replace_restore_loop(self, mode: str) -> None:
        root, port, db = self._new_sandbox()
        with sandbox_env.server(root, mode, port) as base:
            _, t1_res = self._req(
                base,
                "POST",
                "/api/tasks",
                {
                    "name": "AR05-Replace-1",
                    "category": "study",
                    "task_type": "standard",
                    "estimated_time": 10,
                    "repeat_type": "none",
                    "priority": 10,
                },
            )
            _, t2_res = self._req(
                base,
                "POST",
                "/api/tasks",
                {
                    "name": "AR05-Replace-2",
                    "category": "work",
                    "task_type": "standard",
                    "estimated_time": 10,
                    "repeat_type": "daily",
                    "priority": 9,
                },
            )
            _, t3_res = self._req(
                base,
                "POST",
                "/api/tasks",
                {
                    "name": "AR05-Skip-Target",
                    "category": "study",
                    "task_type": "standard",
                    "estimated_time": 12,
                    "repeat_type": "none",
                    "priority": 8,
                },
            )
            t1, t2, t3 = t1_res["id"], t2_res["id"], t3_res["id"]

            # Replace without reason -> 400 fail closed
            status, bad_rep = self._req(
                base, "POST", "/api/gacha/replace", {"task_id": t1, "pool": "fragment"}
            )
            self.assertEqual(400, status, bad_rep)

            # Valid replace -> returns another fragment task and logs rejection
            status, rep = self._req(
                base,
                "POST",
                "/api/gacha/replace",
                {
                    "task_id": t1,
                    "reason": "low_energy",
                    "pool": "fragment",
                    "replaced_task_ids": [],
                    "allow_repeat_replaced": False,
                    "hide_today": False,
                },
            )
            self.assertEqual(200, status, rep)
            self.assertNotEqual(t1, rep["task"]["id"])

            # Manual discard + restore on uncompleted task t2
            status, _ = self._req(base, "POST", f"/api/tasks/{t2}/move-to-discard", {})
            self.assertEqual(200, status)
            status, pile = self._req(base, "GET", "/api/discard-pile")
            self.assertEqual(200, status)
            t2_entry = next(x for x in pile if x["id"] == t2)
            self.assertIsNone(t2_entry["restore_block_reason"])

            status, restored = self._req(base, "POST", f"/api/discard-pile/{t2}/restore", {})
            self.assertEqual(200, status, restored)
            _, t2_after = self._req(base, "GET", f"/api/tasks/{t2}")
            self.assertEqual(0, t2_after["in_discard_pile"])
            self.assertEqual(0, t2_after["completed"])

            # Completed non-recurring task t1 cannot be restored (409)
            self.assertEqual(200, self._req(base, "POST", f"/api/tasks/{t1}/complete", {})[0])
            self.assertEqual(200, self._req(base, "POST", f"/api/tasks/{t1}/move-to-discard", {})[0])
            status, blocked_restore = self._req(
                base, "POST", f"/api/discard-pile/{t1}/restore", {}
            )
            self.assertEqual(409, status, blocked_restore)

            # Skip flow: feedback event + /skip
            status, _ = self._req(
                base,
                "POST",
                "/api/task-feedback",
                {
                    "task_id": t3,
                    "event_type": "skip_task",
                    "planned_minutes": 12,
                    "completion_status": "skipped",
                    "reason_category": "state_issue",
                    "reason_detail": "精力不足",
                },
            )
            self.assertEqual(201, status)
            status, skipped = self._req(base, "POST", f"/api/tasks/{t3}/skip", {})
            self.assertEqual(200, status, skipped)
            _, t3_after = self._req(base, "GET", f"/api/tasks/{t3}")
            self.assertEqual(1, t3_after["completed"])

            conn = sqlite3.connect(str(db))
            try:
                rej = conn.execute(
                    "SELECT COUNT(*) FROM task_rejection_log WHERE task_id=?", (t1,)
                ).fetchone()[0]
                self.assertEqual(1, rej)
            finally:
                conn.close()

    def _run_free_vs_standard_and_interrupt(self, mode: str) -> None:
        # 1. Without approved policy -> /api/gacha/free-card/suggestion fails closed (422)
        root_no_policy, port_np, _ = self._new_sandbox(with_policy=False)
        with sandbox_env.server(root_no_policy, mode, port_np) as base_np:
            status, err = self._req(base_np, "GET", "/api/gacha/free-card/suggestion")
            self.assertEqual(422, status, err)

        # 2. With synthetic approved policy -> suggestion works, free vs standard distinct,
        #    and interrupted free card NEVER completes.
        root, port, db = self._new_sandbox(with_policy=True)
        with sandbox_env.server(root, mode, port) as base:
            status, sug = self._req(base, "GET", "/api/gacha/free-card/suggestion")
            self.assertEqual(200, status, sug)
            self.assertEqual("合成自由阅读", sug["suggestion"]["activity"])

            _, free_res = self._req(
                base,
                "POST",
                "/api/tasks",
                {
                    "name": "AR05-Free-Card",
                    "category": "other",
                    "task_type": "free",
                    "estimated_time": 25,
                },
            )
            _, std_res = self._req(
                base,
                "POST",
                "/api/tasks",
                {
                    "name": "AR05-Std-Card",
                    "category": "study",
                    "task_type": "standard",
                    "estimated_time": 25,
                },
            )
            free_id = free_res["id"]
            std_id = std_res["id"]

            _, free_view = self._req(base, "GET", f"/api/tasks/{free_id}")
            _, std_view = self._req(base, "GET", f"/api/tasks/{std_id}")
            self.assertEqual("free", free_view["task_type"])
            self.assertEqual("standard", std_view["task_type"])

            # Accept free card -> start timer + write accept_task
            status, s_free = self._req(
                base, "POST", "/api/timer/start", {"task_id": free_id, "planned_minutes": 25}
            )
            self.assertEqual(200, status, s_free)
            free_sid = s_free["session_id"]

            status, acc = self._req(
                base,
                "POST",
                "/api/task-feedback",
                {
                    "task_id": free_id,
                    "event_type": "accept_task",
                    "planned_minutes": 25,
                    "completion_status": "accepted",
                    "reason_category": "other",
                    "reason_detail": "没有什么理由，我就是想。",
                    "note": json.dumps(
                        {"schema_version": 1, "session_id": free_sid, "activity": "合成自由阅读"}
                    ),
                },
            )
            self.assertEqual(201, status, acc)

            # Interrupt free card -> abandoned timer ONLY; task MUST NOT complete or discard
            status, ab = self._req(
                base,
                "POST",
                "/api/timer/complete",
                {
                    "session_id": free_sid,
                    "actual_minutes": 3,
                    "result": "abandoned",
                    "reason": "early_finish",
                },
            )
            self.assertEqual(200, status, ab)
            self.assertEqual("abandoned", ab["result"])

            _, free_after_interrupt = self._req(base, "GET", f"/api/tasks/{free_id}")
            self.assertEqual(0, free_after_interrupt["completed"])
            self.assertEqual(0, free_after_interrupt["in_discard_pile"])
            self.assertEqual(0, free_after_interrupt["completed_count"])

            _, free_events = self._req(base, "GET", f"/api/task-feedback?task_id={free_id}")
            event_types = [e["event_type"] for e in free_events]
            self.assertIn("accept_task", event_types)
            self.assertIn("abandon_task", event_types)
            self.assertNotIn("finish_early", event_types)
            self.assertNotIn("finish_on_time", event_types)

            # Standard card completion succeeds independently
            status, s_std = self._req(
                base, "POST", "/api/timer/start", {"task_id": std_id, "planned_minutes": 25}
            )
            self.assertEqual(200, status, s_std)
            self.assertEqual(
                200,
                self._req(
                    base,
                    "POST",
                    "/api/timer/complete",
                    {"session_id": s_std["session_id"], "actual_minutes": 25, "result": "completed"},
                )[0],
            )
            self.assertEqual(200, self._req(base, "POST", f"/api/tasks/{std_id}/complete", {})[0])
            self.assertEqual(
                200, self._req(base, "POST", f"/api/tasks/{std_id}/move-to-discard", {})[0]
            )

            _, std_after = self._req(base, "GET", f"/api/tasks/{std_id}")
            _, free_still = self._req(base, "GET", f"/api/tasks/{free_id}")
            self.assertEqual(1, std_after["completed"])
            self.assertEqual(1, std_after["in_discard_pile"])
            self.assertEqual(0, free_still["completed"])
            self.assertEqual(0, free_still["in_discard_pile"])

            # Smooth free card completion explicitly marks completed + discard
            status, s_free2 = self._req(
                base, "POST", "/api/timer/start", {"task_id": free_id, "planned_minutes": 25}
            )
            self.assertEqual(200, status, s_free2)
            self.assertEqual(
                200,
                self._req(
                    base,
                    "POST",
                    "/api/timer/complete",
                    {"session_id": s_free2["session_id"], "actual_minutes": 15, "result": "completed"},
                )[0],
            )
            self.assertEqual(
                201,
                self._req(
                    base,
                    "POST",
                    "/api/task-feedback",
                    {
                        "task_id": free_id,
                        "event_type": "finish_early",
                        "planned_minutes": 25,
                        "actual_minutes": 15,
                        "completion_status": "completed",
                        "reason_category": "other",
                        "reason_detail": "顺利完成",
                    },
                )[0],
            )
            self.assertEqual(200, self._req(base, "POST", f"/api/tasks/{free_id}/complete", {})[0])
            self.assertEqual(
                200, self._req(base, "POST", f"/api/tasks/{free_id}/move-to-discard", {})[0]
            )

            conn = sqlite3.connect(str(db))
            try:
                f_row = conn.execute(
                    "SELECT completed, in_discard_pile, completed_count FROM tasks WHERE id=?",
                    (free_id,),
                ).fetchone()
                self.assertEqual((1, 1, 1), f_row)
            finally:
                conn.close()


class Ar05FactoryIntegrationTests(_CardLoopIntegrationBase):
    def test_factory_full_standard_card_loop(self):
        self._run_full_standard_loop("factory")

    def test_factory_skip_replace_discard_restore_loop(self):
        self._run_skip_replace_restore_loop("factory")

    def test_factory_free_vs_standard_and_interrupted_must_not_complete(self):
        self._run_free_vs_standard_and_interrupt("factory")


class Ar05LegacyIntegrationTests(_CardLoopIntegrationBase):
    def test_legacy_full_standard_card_loop(self):
        self._run_full_standard_loop("legacy")

    def test_legacy_skip_replace_discard_restore_loop(self):
        self._run_skip_replace_restore_loop("legacy")

    def test_legacy_free_vs_standard_and_interrupted_must_not_complete(self):
        self._run_free_vs_standard_and_interrupt("legacy")


class Ar05IsolationAndTransactionTests(_CardLoopIntegrationBase):
    def test_instance_and_transaction_fail_closed_isolation(self):
        root_a, port_a, db_a = self._new_sandbox()
        root_b, port_b, db_b = self._new_sandbox()
        with sandbox_env.server(root_a, "factory", port_a) as base_a, sandbox_env.server(
            root_b, "legacy", port_b
        ) as base_b:
            # Invalid writes fail closed without mutating DB
            bad_task_status, _ = self._req(
                base_a,
                "POST",
                "/api/tasks",
                {"name": "bad-type", "task_type": "invalid_type"},
            )
            self.assertEqual(400, bad_task_status)

            bad_fb_status, _ = self._req(
                base_a,
                "POST",
                "/api/task-feedback",
                {"task_id": 1, "event_type": "bogus_event", "reason_category": "other"},
            )
            self.assertEqual(400, bad_fb_status)

            bad_timer_status, _ = self._req(
                base_a,
                "POST",
                "/api/timer/complete",
                {"session_id": 999999, "actual_minutes": 1, "result": "completed"},
            )
            self.assertEqual(404, bad_timer_status)

            # Mutation in instance A does not leak into instance B
            status, created = self._req(
                base_a,
                "POST",
                "/api/tasks",
                {"name": "ONLY_IN_INSTANCE_A", "category": "study", "task_type": "standard"},
            )
            self.assertEqual(201, status)
            status, s_a = self._req(
                base_a,
                "POST",
                "/api/timer/start",
                {"task_id": created["id"], "planned_minutes": 15},
            )
            self.assertEqual(200, status, s_a)

            _, b_tasks = self._req(base_b, "GET", "/api/tasks?unlocked_only=false")
            self.assertFalse(any(t["name"] == "ONLY_IN_INSTANCE_A" for t in b_tasks))
            self.assertEqual((200, None), self._req(base_b, "GET", "/api/timer/active"))

            conn_a = sqlite3.connect(str(db_a))
            conn_b = sqlite3.connect(str(db_b))
            try:
                self.assertEqual(
                    0,
                    conn_a.execute(
                        "SELECT COUNT(*) FROM tasks WHERE name='bad-type'"
                    ).fetchone()[0],
                )
                self.assertEqual(
                    0,
                    conn_b.execute(
                        "SELECT COUNT(*) FROM timer_sessions WHERE status IN ('running', 'paused')"
                    ).fetchone()[0],
                )
            finally:
                conn_a.close()
                conn_b.close()

    def test_replace_strict_bool_and_timer_abandon_rollback_fail_closed(self):
        root, port, db = self._new_sandbox()
        with sandbox_env.server(root, "factory", port) as base:
            _, t1 = self._req(
                base,
                "POST",
                "/api/tasks",
                {"name": "Rollback-T1", "category": "study", "task_type": "standard", "estimated_time": 10},
            )
            _, t2 = self._req(
                base,
                "POST",
                "/api/tasks",
                {"name": "Rollback-T2", "category": "study", "task_type": "standard", "estimated_time": 10},
            )
            for bad_field in (
                {"hide_today": 0},
                {"hide_today": "true"},
                {"hide_today": None},
                {"allow_repeat_replaced": 1},
                {"allow_repeat_replaced": "false"},
                {"allow_repeat_replaced": None},
            ):
                payload = {"task_id": t1["id"], "pool": "fragment", "reason": "other"}
                payload.update(bad_field)
                status, err = self._req(base, "POST", "/api/gacha/replace", payload)
                self.assertEqual(400, status, (bad_field, err))

            ab_status, _ = self._req(
                base,
                "POST",
                "/api/timer/complete",
                {"session_id": 999999, "actual_minutes": 1, "result": "abandoned", "reason": "bad"},
            )
            self.assertEqual(404, ab_status)

            conn = sqlite3.connect(str(db))
            try:
                self.assertEqual(0, conn.execute("SELECT COUNT(*) FROM task_rejection_log").fetchone()[0])
                self.assertEqual(0, conn.execute("SELECT COUNT(*) FROM gacha_records").fetchone()[0])
                self.assertEqual(0, conn.execute("SELECT COUNT(*) FROM task_feedback_events").fetchone()[0])
                self.assertEqual(0, conn.execute("SELECT in_discard_pile FROM tasks WHERE id=?", (t1["id"],)).fetchone()[0])
                self.assertEqual(0, conn.execute("SELECT draw_count_today FROM tasks WHERE id=?", (t2["id"],)).fetchone()[0])
            finally:
                conn.close()


class _FreePolicyAndStatsMixin:
    """Shared Factory/Legacy verification of policy enrichment, interruption persistence, and explicit stats."""

    def _run_free_policy_outcomes_and_stats(self, mode: str) -> None:
        # 1. Fail-closed on draw / care-draw / replace when policy is absent
        root_np, port_np, _ = self._new_sandbox(with_policy=False)
        with sandbox_env.server(root_np, mode, port_np) as base_np:
            _, f_np = self._req(
                base_np,
                "POST",
                "/api/tasks",
                {"name": "NP-Free", "category": "other", "task_type": "free", "estimated_time": 10},
            )
            _, s_np = self._req(
                base_np,
                "POST",
                "/api/tasks",
                {"name": "NP-Std", "category": "study", "task_type": "standard", "estimated_time": 10, "tags": ["np-free-src"]},
            )
            # Filter to free card via tag
            free_id_np = f_np["id"]
            self._req(base_np, "PUT", f"/api/tasks/{free_id_np}", {"tags": ["np-free-only"]})

            st, d_res = self._req(base_np, "POST", "/api/gacha/draw", {"pool": "fragment", "preferred_tag": "np-free-only"})
            self.assertEqual(200, st, d_res)
            self.assertFalse(d_res["task"]["free_card_dispatchable"])
            self.assertIsNone(d_res["task"]["effective_minutes"])

            st, c_res = self._req(base_np, "POST", "/api/gacha/care-draw", {"pool": "fragment", "preferred_tag": "np-free-only"})
            self.assertEqual(200, st, c_res)
            self.assertFalse(c_res["task"]["free_card_dispatchable"])
            self.assertIsNone(c_res["task"]["effective_minutes"])

            st, r_res = self._req(
                base_np,
                "POST",
                "/api/gacha/replace",
                {"task_id": s_np["id"], "reason": "other", "pool": "fragment", "preferred_tag": "np-free-only"},
            )
            self.assertEqual(200, st, r_res)
            self.assertFalse(r_res["task"]["free_card_dispatchable"])
            self.assertIsNone(r_res["task"]["effective_minutes"])

        # 2. Approved policy + explicit study vs entertainment + interrupted persistence + retries + legacy malformed isolation
        root, port, db = self._new_sandbox(with_policy=True)
        with sandbox_env.server(root, mode, port) as base:
            _, f1_res = self._req(
                base,
                "POST",
                "/api/tasks",
                {"name": "P-Free-1", "category": "other", "task_type": "free", "estimated_time": 10, "tags": ["p-free"]},
            )
            _, f2_res = self._req(
                base,
                "POST",
                "/api/tasks",
                {"name": "P-Free-2", "category": "other", "task_type": "free", "estimated_time": 10, "tags": ["p-free-2"]},
            )
            _, std_work = self._req(
                base,
                "POST",
                "/api/tasks",
                {"name": "Std-Work", "category": "work", "task_type": "standard", "estimated_time": 10},
            )
            f1_id, f2_id, work_id = f1_res["id"], f2_res["id"], std_work["id"]

            # draw / care-draw / replace all resolve free_card_dispatchable=True & effective_minutes in (25, 55)
            st, d_ok = self._req(base, "POST", "/api/gacha/draw", {"pool": "fragment", "preferred_tag": "p-free"})
            self.assertEqual(200, st, d_ok)
            self.assertTrue(d_ok["task"]["free_card_dispatchable"])
            self.assertIn(d_ok["task"]["effective_minutes"], (25, 55))

            st, c_ok = self._req(base, "POST", "/api/gacha/care-draw", {"pool": "fragment", "preferred_tag": "p-free"})
            self.assertEqual(200, st, c_ok)
            self.assertTrue(c_ok["task"]["free_card_dispatchable"])
            self.assertIn(c_ok["task"]["effective_minutes"], (25, 55))

            st, r_ok = self._req(
                base,
                "POST",
                "/api/gacha/replace",
                {"task_id": work_id, "reason": "low_energy", "pool": "fragment", "preferred_tag": "p-free"},
            )
            self.assertEqual(200, st, r_ok)
            self.assertTrue(r_ok["task"]["free_card_dispatchable"])
            self.assertIn(r_ok["task"]["effective_minutes"], (25, 55))

            # Interrupted entertainment free card: versioned JSON in timer complete reason, retry idempotent
            st, s1 = self._req(base, "POST", "/api/timer/start", {"task_id": f1_id, "planned_minutes": 25})
            self.assertEqual(200, st, s1)
            sid1 = s1["session_id"]
            self._req(
                base,
                "POST",
                "/api/task-feedback",
                {
                    "task_id": f1_id,
                    "event_type": "accept_task",
                    "planned_minutes": 25,
                    "completion_status": "accepted",
                    "reason_category": "other",
                    "note": json.dumps({"schema_version": 1, "session_id": sid1, "activity": "看纪录片", "category": "entertainment"}),
                },
            )
            interrupted_reason = json.dumps(
                {
                    "schema_version": 1,
                    "source": "free_card_end",
                    "outcome": "interrupted",
                    "interrupted": True,
                    "session_id": sid1,
                    "task_id": f1_id,
                    "activity": "看纪录片",
                    "reason": "快递敲门",
                    "category": "entertainment",
                },
                ensure_ascii=False,
            )
            st, ab1 = self._req(
                base,
                "POST",
                "/api/timer/complete",
                {"session_id": sid1, "actual_minutes": 4, "result": "abandoned", "reason": interrupted_reason},
            )
            self.assertEqual(200, st, ab1)
            # Retry complete on ended session -> 404, no duplicate abandon_task
            st_retry, _ = self._req(
                base,
                "POST",
                "/api/timer/complete",
                {"session_id": sid1, "actual_minutes": 4, "result": "abandoned", "reason": interrupted_reason},
            )
            self.assertEqual(404, st_retry)

            # Free card must NOT be completed or discarded
            _, f1_view = self._req(base, "GET", f"/api/tasks/{f1_id}")
            self.assertEqual(0, f1_view["completed"])
            self.assertEqual(0, f1_view["in_discard_pile"])

            # Smooth study free card
            st, s2 = self._req(base, "POST", "/api/timer/start", {"task_id": f2_id, "planned_minutes": 55})
            self.assertEqual(200, st, s2)
            sid2 = s2["session_id"]
            self.assertEqual(
                200,
                self._req(
                    base,
                    "POST",
                    "/api/timer/complete",
                    {"session_id": sid2, "actual_minutes": 40, "result": "completed"},
                )[0],
            )
            self.assertEqual(
                201,
                self._req(
                    base,
                    "POST",
                    "/api/task-feedback",
                    {
                        "task_id": f2_id,
                        "event_type": "finish_early",
                        "planned_minutes": 55,
                        "actual_minutes": 40,
                        "completion_status": "completed",
                        "reason_category": "other",
                        "note": json.dumps(
                            {
                                "schema_version": 1,
                                "source": "free_card_end",
                                "outcome": "smooth",
                                "interrupted": False,
                                "session_id": sid2,
                                "activity": "精读论文",
                                "category": "study",
                            },
                            ensure_ascii=False,
                        ),
                    },
                )[0],
            )
            self.assertEqual(200, self._req(base, "POST", f"/api/tasks/{f2_id}/complete", {})[0])
            self.assertEqual(200, self._req(base, "POST", f"/api/tasks/{f2_id}/move-to-discard", {})[0])

            # Non-study standard card completion + malformed/untrusted legacy feedback rows
            conn = sqlite3.connect(str(db))
            try:
                conn.execute(
                    "INSERT INTO task_feedback_events "
                    "(task_id, event_type, completion_status, reason_category, note) VALUES (?, ?, ?, ?, ?)",
                    (work_id, "finish_on_time", "completed", "other", None),
                )
                conn.execute(
                    "INSERT INTO task_feedback_events "
                    "(task_id, event_type, completion_status, reason_category, note) VALUES (?, ?, ?, ?, ?)",
                    (work_id, "finish_on_time", "completed", "other", "{malformed-json"),
                )
                conn.execute(
                    "INSERT INTO task_feedback_events "
                    "(task_id, event_type, completion_status, reason_category, note) VALUES (?, ?, ?, ?, ?)",
                    (work_id, "finish_early", "completed", "other", json.dumps({"schema_version": 1, "source": "forged", "category": "study"})),
                )
                conn.execute(
                    "INSERT INTO task_feedback_events "
                    "(task_id, event_type, completion_status, reason_category, note) VALUES (?, ?, ?, ?, ?)",
                    (work_id, "abandon_task", "abandoned", "other", json.dumps({"schema_version": 1, "source": "free_card_end", "category": "gaming"})),
                )
                conn.commit()
            finally:
                conn.close()

            st, stats = self._req(base, "GET", "/api/gacha/statistics")
            self.assertEqual(200, st, stats)
            # Existing issuance/rejection keys remain intact (2 issuances from draw+care-draw, 1 rejection from replace)
            self.assertEqual(2, stats["total_draws"], stats)
            self.assertEqual(2, stats["accepted"], stats)
            self.assertEqual(1, stats["rejections"], stats)
            self.assertEqual(100.0, stats["acceptance_rate"], stats)

            outcomes = stats["outcome_stats"]
            self.assertEqual({"completed": 1, "interrupted": 0, "total": 1}, outcomes["study"], stats)
            self.assertEqual({"completed": 0, "interrupted": 1, "total": 1}, outcomes["entertainment"], stats)
            self.assertEqual({"completed": 3, "interrupted": 1, "total": 4}, outcomes["unclassified"], stats)

            conn = sqlite3.connect(str(db))
            try:
                abandon_cnt = conn.execute(
                    "SELECT COUNT(*) FROM task_feedback_events WHERE task_id=? AND event_type='abandon_task'",
                    (f1_id,),
                ).fetchone()[0]
                self.assertEqual(1, abandon_cnt)
                stored_reason = conn.execute(
                    "SELECT result, reason FROM timer_sessions WHERE id=?",
                    (sid1,),
                ).fetchone()
                self.assertEqual("abandoned", stored_reason[0])
                parsed_reason = json.loads(stored_reason[1])
                self.assertEqual("看纪录片", parsed_reason["activity"])
                self.assertEqual("快递敲门", parsed_reason["reason"])
                self.assertEqual("entertainment", parsed_reason["category"])
            finally:
                conn.close()


class Ar05FactoryPolicyAndStatsTests(_FreePolicyAndStatsMixin, _CardLoopIntegrationBase):
    def test_factory_free_policy_outcomes_and_stats(self):
        self._run_free_policy_outcomes_and_stats("factory")


class Ar05LegacyPolicyAndStatsTests(_FreePolicyAndStatsMixin, _CardLoopIntegrationBase):
    def test_legacy_free_policy_outcomes_and_stats(self):
        self._run_free_policy_outcomes_and_stats("legacy")


if __name__ == "__main__":
    unittest.main()
