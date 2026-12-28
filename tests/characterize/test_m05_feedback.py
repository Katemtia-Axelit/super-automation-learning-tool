"""M05 Phase 1 synthetic characterization tests (API, idempotency, privacy, zero-write).

Uses disposable %TEMP% synthetic SQLite, synthetic policy directories, and
Flask Factory only. Never reads or writes real notes, data/, or config/config.json.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
sys.path.append(str(Path(__file__).resolve().parent))

from sandbox_env import available_port, server  # noqa: E402
from test_http_characterization import make_fixture, request_json  # noqa: E402

from server.app import create_app  # noqa: E402
from server.app.config import load_config  # noqa: E402
from server.services import agent as agent_service  # noqa: E402


def _seed_tasks(db_path: Path, tasks):
    with closing(sqlite3.connect(db_path)) as db:
        db.execute("DELETE FROM task_dependencies")
        db.execute("DELETE FROM task_tags")
        db.execute("DELETE FROM tasks")
        for tbl in (
            "task_rejection_log",
            "gacha_records",
            "m05_anomaly_events",
            "m05_feedback_prompts",
            "task_feedback_events",
        ):
            exists = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tbl,)
            ).fetchone()
            if exists:
                db.execute(f"DELETE FROM {tbl}")
        db.executemany(
            """INSERT INTO tasks (id, name, estimated_time, category, task_type,
                       priority, is_unlocked, completed, in_discard_pile)
                   VALUES (?, ?, ?, ?, 'standard', 5, 1, 0, 0)""",
            tasks,
        )
        db.commit()


def _make_inprocess_app(tmp_dir: Path, *, with_policy: bool = False):
    data_dir = tmp_dir / "data"
    vault_dir = tmp_dir / "vault"
    policy_dir = data_dir / "agent-policy"
    data_dir.mkdir(parents=True, exist_ok=True)
    vault_dir.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "synthetic.sqlite3"

    # Seed base tables required by ensure_all + tasks domain.
    import sandbox_env

    sandbox_env.seed(tmp_dir)
    if with_policy:
        policy_dir.mkdir(parents=True, exist_ok=True)
        (policy_dir / "latest.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "version": "2026-10-21.1",
                    "approved_by_user": True,
                    "approved_at": "2026-10-21T12:00:00Z",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    cfg = load_config()
    cfg["_db_path"] = str(db_path)
    cfg["_notes_dir"] = str(vault_dir)
    cfg["_project_root"] = str(tmp_dir)
    cfg["_agent_policy_dir"] = str(policy_dir)
    cfg["api"] = {"openai_api_key": "", "claude_api_key": ""}
    app = create_app(config=cfg)
    app.config["TESTING"] = True
    return app, db_path, policy_dir


class M05BackendCharacterizationTests(unittest.TestCase):
    def test_replace_dont_know_just_unwilling_accepted_and_invalid_zero_writes(self):
        with TemporaryDirectory(prefix="lt_m05_replace_") as temp:
            port = available_port()
            root = make_fixture(Path(temp), port)
            db_path = root / "data" / "synthetic.sqlite3"
            _seed_tasks(
                db_path,
                [
                    (10, "task-a", 25, "study"),
                    (11, "task-b", 25, "work"),
                ],
            )
            with server(root, "factory", port) as base:
                # 1) Invalid/missing reasons -> 400 and zero DB writes.
                for bad_reason in (None, "", "   ", "unknown_reason", 123):
                    payload = {"task_id": 10, "pool": "tomato"}
                    if bad_reason is not None:
                        payload["reason"] = bad_reason
                    code, body = request_json(base, "/api/gacha/replace", payload)
                    self.assertEqual(code, 400, (bad_reason, body))
                with closing(sqlite3.connect(db_path)) as db:
                    self.assertEqual(
                        db.execute("SELECT COUNT(*) FROM task_rejection_log").fetchone()[0],
                        0,
                    )
                    self.assertEqual(
                        db.execute("SELECT COUNT(*) FROM m05_feedback_prompts").fetchone()[0],
                        0,
                    )

                # 2) Valid explicit dont_know_just_unwilling -> 200 and persisted.
                code, body = request_json(
                    base,
                    "/api/gacha/replace",
                    {
                        "task_id": 10,
                        "pool": "tomato",
                        "reason": "dont_know_just_unwilling",
                    },
                )
                self.assertEqual(code, 200, body)
                self.assertEqual(body["reason"], "dont_know_just_unwilling")
                self.assertEqual(body["task"]["id"], 11)

                # 3) Exhausted chain -> 404 and zero extra writes.
                code404, body404 = request_json(
                    base,
                    "/api/gacha/replace",
                    {
                        "task_id": 11,
                        "pool": "tomato",
                        "reason": "dont_know_just_unwilling",
                        "replaced_task_ids": [10],
                        "allow_repeat_replaced": False,
                    },
                )
                self.assertEqual(code404, 404, body404)

            with closing(sqlite3.connect(db_path)) as db:
                rejs = db.execute(
                    "SELECT task_id, reason FROM task_rejection_log ORDER BY id"
                ).fetchall()
                prompts = db.execute(
                    "SELECT task_id, event_type, selected_reason, reason_category "
                    "FROM m05_feedback_prompts ORDER BY id"
                ).fetchall()
            self.assertEqual(rejs, [(10, "dont_know_just_unwilling")])
            self.assertEqual(
                prompts,
                [(10, "replace", "dont_know_just_unwilling", "no_explicit_reason")],
            )

    def test_repeated_replacement_creates_single_idempotent_anomaly(self):
        with TemporaryDirectory(prefix="lt_m05_repeat_") as temp:
            app, db_path, _policy_dir = _make_inprocess_app(Path(temp))
            _seed_tasks(
                db_path,
                [
                    (1, "t1", 25, "study"),
                    (2, "t2", 25, "work"),
                    (3, "t3", 25, "exercise"),
                ],
            )
            client = app.test_client()

            # 1st replace: no repeated_replacement yet.
            r1 = client.post(
                "/api/gacha/replace",
                json={
                    "task_id": 1,
                    "pool": "tomato",
                    "reason": "low_energy",
                    "replaced_task_ids": [],
                    "session_id": "sess-chain-1",
                },
            )
            self.assertEqual(r1.status_code, 200)
            d1 = r1.get_json()
            self.assertNotIn("anomaly_hint", d1)

            # 2nd replace in same chain: triggers repeated_replacement & anomaly_hint.
            second_id = d1["task"]["id"]
            r2 = client.post(
                "/api/gacha/replace",
                json={
                    "task_id": second_id,
                    "pool": "tomato",
                    "reason": "dont_know_just_unwilling",
                    "replaced_task_ids": [1],
                    "session_id": "sess-chain-1",
                },
            )
            self.assertEqual(r2.status_code, 200)
            d2 = r2.get_json()
            self.assertIn("anomaly_hint", d2)
            self.assertEqual(d2["anomaly_hint"]["anomaly_type"], "repeated_replacement")

            # 3rd replace in same chain (retry/continuation) does NOT duplicate repeated_replacement.
            third_id = d2["task"]["id"]
            r3 = client.post(
                "/api/gacha/replace",
                json={
                    "task_id": third_id,
                    "pool": "tomato",
                    "reason": "no_time",
                    "replaced_task_ids": [1, second_id],
                    "allow_repeat_replaced": True,
                    "session_id": "sess-chain-1",
                },
            )
            self.assertEqual(r3.status_code, 200)

            anom_resp = client.get("/api/gacha/anomalies?days=7")
            self.assertEqual(anom_resp.status_code, 200)
            anom_data = anom_resp.get_json()
            repeated = [
                a
                for a in anom_data["anomalies"]
                if a["anomaly_type"] == "repeated_replacement"
            ]
            self.assertEqual(len(repeated), 1, repeated)
            self.assertIn("不是诊断", repeated[0]["summary"])
            self.assertEqual(anom_data["statistics"]["total_rejections"], 3)

    def test_same_day_refusal_spike_detection(self):
        with TemporaryDirectory(prefix="lt_m05_spike_") as temp:
            app, db_path, _policy_dir = _make_inprocess_app(Path(temp))
            _seed_tasks(
                db_path,
                [
                    (1, "study-a", 25, "study"),
                    (2, "study-b", 25, "study"),
                    (3, "work-c", 25, "work"),
                ],
            )
            client = app.test_client()

            # Replace task 1 twice (allow_repeat_replaced=True) and skip task 2 once -> total 3.
            r1 = client.post(
                "/api/gacha/replace",
                json={
                    "task_id": 1,
                    "pool": "tomato",
                    "reason": "low_energy",
                    "allow_repeat_replaced": True,
                },
            )
            self.assertEqual(r1.status_code, 200)
            # Also record a skip_task feedback event for task 1 & task 2.
            fb1 = client.post(
                "/api/task-feedback",
                json={
                    "task_id": 1,
                    "event_type": "skip_task",
                    "reason_category": "other",
                    "reason_detail": "dont_know_just_unwilling",
                },
            )
            self.assertEqual(fb1.status_code, 201)
            fb2 = client.post(
                "/api/task-feedback",
                json={
                    "task_id": 2,
                    "event_type": "skip_task",
                    "reason_category": "state_issue",
                    "reason_detail": "精力不足",
                },
            )
            self.assertEqual(fb2.status_code, 201)

            # Trigger another replace so anomalies are persisted.
            r2 = client.post(
                "/api/gacha/replace",
                json={
                    "task_id": 3,
                    "pool": "tomato",
                    "reason": "no_time",
                },
            )
            self.assertEqual(r2.status_code, 200)

            anom_data = client.get("/api/gacha/anomalies?days=7").get_json()
            keys = {a["anomaly_key"] for a in anom_data["anomalies"]}
            self.assertTrue(any(k.endswith("|task:1") for k in keys), keys)
            self.assertTrue(any(k.endswith("|category:study") for k in keys), keys)
            self.assertTrue(any(k.endswith("|total") for k in keys), keys)

    def test_m05_feedback_endpoint_persists_idempotently_and_rejects_invalid(self):
        with TemporaryDirectory(prefix="lt_m05_fb_") as temp:
            app, db_path, _policy_dir = _make_inprocess_app(Path(temp))
            _seed_tasks(db_path, [(10, "t10", 25, "study")])
            client = app.test_client()

            bad_payloads = [
                {"task_id": 0, "event_type": "skip", "selected_reason": "dont_know_just_unwilling"},
                {"task_id": 10, "event_type": "bad_evt", "selected_reason": "dont_know_just_unwilling"},
                {"task_id": 10, "event_type": "skip", "selected_reason": "invalid_reason"},
                {"task_id": 10, "event_type": "refuse"},
            ]
            for bad in bad_payloads:
                resp = client.post("/api/gacha/m05-feedback", json=bad)
                self.assertEqual(resp.status_code, 400, (bad, resp.get_json()))

            good = {
                "event_id": 9001,
                "task_id": 10,
                "event_type": "skip",
                "selected_reason": "dont_know_just_unwilling",
                "note": "就是不想开始",
                "prompt_context": {"surface": "skip_modal"},
            }
            first = client.post("/api/gacha/m05-feedback", json=good)
            self.assertEqual(first.status_code, 201, first.get_json())
            d_first = first.get_json()
            self.assertTrue(d_first["saved"])
            self.assertFalse(d_first["duplicate"])

            # Duplicate event_id is idempotent and does not insert a second row.
            second = client.post("/api/gacha/m05-feedback", json=good)
            self.assertEqual(second.status_code, 200, second.get_json())
            d_second = second.get_json()
            self.assertTrue(d_second["saved"])
            self.assertTrue(d_second["duplicate"])
            self.assertEqual(d_second["id"], d_first["id"])

            with closing(sqlite3.connect(db_path)) as db:
                count = db.execute(
                    "SELECT COUNT(*) FROM m05_feedback_prompts WHERE event_id = 9001"
                ).fetchone()[0]
            self.assertEqual(count, 1)

    def test_agent_policy_context_empty_and_populated_privacy(self):
        with TemporaryDirectory(prefix="lt_m05_ctx_") as temp:
            tmp_path = Path(temp)
            app, db_path, policy_dir = _make_inprocess_app(tmp_path, with_policy=False)
            _seed_tasks(db_path, [(10, "secret-note-title-not-leaked", 25, "study")])
            client = app.test_client()

            # Empty DB -> empty=True with inquiry guidance and zero paths/secrets.
            empty_resp = client.get("/api/agent-policy/context?days=7")
            self.assertEqual(empty_resp.status_code, 200)
            empty_ctx = empty_resp.get_json()
            self.assertTrue(empty_ctx["empty"])
            self.assertIn("不得虚构", empty_ctx.get("guidance", ""))
            serialized_empty = json.dumps(empty_ctx, ensure_ascii=False)
            self.assertNotIn(str(tmp_path), serialized_empty)

            # Create a replacement event and approved policy, then verify populated context.
            _seed_tasks(db_path, [(10, "alpha", 25, "study"), (11, "beta", 25, "work")])
            policy_dir.mkdir(parents=True, exist_ok=True)
            (policy_dir / "latest.json").write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "version": "2026-12-29.1",
                        "approved_by_user": True,
                        "approved_at": "2026-12-29T01:00:00Z",
                    }
                ),
                encoding="utf-8",
            )
            client.post(
                "/api/gacha/replace",
                json={"task_id": 10, "pool": "tomato", "reason": "dont_know_just_unwilling"},
            )
            pop_resp = client.get("/api/agent-policy/context?days=7")
            self.assertEqual(pop_resp.status_code, 200)
            pop_ctx = pop_resp.get_json()
            self.assertFalse(pop_ctx["empty"])
            self.assertEqual(pop_ctx["policy"]["version"], "2026-12-29.1")
            self.assertEqual(len(pop_ctx["recent_events"]["rejections"]), 1)
            self.assertEqual(len(pop_ctx["recent_events"]["m05_feedback"]), 1)
            serialized_pop = json.dumps(pop_ctx, ensure_ascii=False)
            self.assertNotIn(str(tmp_path), serialized_pop)
            self.assertNotIn("openai_api_key", serialized_pop)

    def test_agent_policy_preview_valid_and_invalid_zero_writes(self):
        with TemporaryDirectory(prefix="lt_m05_preview_") as temp:
            tmp_path = Path(temp)
            app, _db_path, policy_dir = _make_inprocess_app(tmp_path, with_policy=False)
            client = app.test_client()

            valid_proposal = {
                "schema_version": 1,
                "version": "2026-12-29.2",
                "effect_summary": "保留自由卡为基准并适度降低高阻力任务权重",
                "weights": {"card_type:free": 1.0, "category:work": 0.5},
                "policy": {"free_task_time_strategy": {"options": [25, 55]}},
            }
            resp = client.post("/api/agent-policy/preview", json=valid_proposal)
            self.assertEqual(resp.status_code, 200, resp.get_json())
            data = resp.get_json()
            self.assertTrue(data["ok"])
            self.assertFalse(data["authorized"])
            self.assertEqual(data["effect_summary"], valid_proposal["effect_summary"])
            self.assertEqual(len(data["weight_changes"]), 2)
            self.assertFalse((policy_dir / "latest.json").exists())

            invalid_proposals = [
                {
                    "schema_version": 1,
                    "version": "2026-12-29.3",
                    "effect_summary": "非法权重大于1应被拒绝",
                    "weights": {"card_type:free": 1.5},
                },
                {
                    "schema_version": 2,
                    "version": "2026-12-29.3",
                    "effect_summary": "非法 schema 版本",
                },
                {
                    "schema_version": 1,
                    "version": "2026-12-29.3",
                    "weights": {"card_type:free": 1.0},
                },
                {
                    "schema_version": 1,
                    "version": "2026-12-29.3",
                    "effect_summary": "尝试覆盖保留字段应 fail closed",
                    "policy": {"approved_by_user": True},
                },
            ]
            for bad in invalid_proposals:
                r = client.post("/api/agent-policy/preview", json=bad)
                self.assertEqual(r.status_code, 400, (bad, r.get_json()))
                self.assertFalse(r.get_json().get("authorized", True))

            self.assertFalse(policy_dir.exists())

    def test_agent_policy_status_and_rollback_info_readonly(self):
        with TemporaryDirectory(prefix="lt_m05_status_") as temp:
            tmp_path = Path(temp)
            app, _db_path, policy_dir = _make_inprocess_app(tmp_path, with_policy=False)
            client = app.test_client()

            s1 = client.get("/api/agent-policy/status")
            self.assertEqual(s1.status_code, 200)
            self.assertEqual(
                s1.get_json(),
                {
                    "initialized": False,
                    "version": None,
                    "status": "missing",
                    "reason": "latest_json_absent",
                },
            )

            rb = client.get("/api/agent-policy/rollback-info")
            self.assertEqual(rb.status_code, 200)
            rb_data = rb.get_json()
            self.assertFalse(rb_data["auto_rollback"])
            self.assertEqual(rb_data["rollback_candidates"], [])
            self.assertFalse(policy_dir.exists())

    def test_steward_prompt_metadata_readonly(self):
        meta = agent_service.load_steward_prompt(str(REPO_ROOT))
        self.assertTrue(meta["exists"])
        self.assertEqual(meta["source"], "static/bootstrap-steward-prompt.txt")
        self.assertGreater(meta["line_count"], 50)
        self.assertTrue(len(meta["sections"]) >= 3)
        self.assertEqual(len(meta["scenarios"]), 3)

    def test_repeated_skip_task_persists_anomaly_without_replace(self):
        with TemporaryDirectory(prefix="lt_m05_skip_only_") as temp:
            app, db_path, _policy_dir = _make_inprocess_app(Path(temp))
            _seed_tasks(
                db_path,
                [
                    (1, "skip-study", 25, "study"),
                    (2, "skip-work", 25, "work"),
                    (3, "skip-exercise", 25, "exercise"),
                    (4, "skip-life", 25, "life"),
                ],
            )
            client = app.test_client()

            # Invalid payload -> 400 and zero writes/anomalies.
            bad = client.post(
                "/api/task-feedback",
                json={"task_id": 1, "event_type": "skip_task", "reason_category": "bad_cat"},
            )
            self.assertEqual(bad.status_code, 400)
            self.assertEqual(
                client.get("/api/gacha/anomalies?days=7").get_json()["statistics"]["total_anomalies"],
                0,
            )

            # 1st & 2nd skip_task across distinct tasks/categories: 201, no anomaly yet.
            for tid in (1, 2):
                resp = client.post(
                    "/api/task-feedback",
                    json={
                        "task_id": tid,
                        "event_type": "skip_task",
                        "reason_category": "other",
                        "reason_detail": "dont_know_just_unwilling",
                    },
                )
                self.assertEqual(resp.status_code, 201)
                body = resp.get_json()
                self.assertTrue(body["saved"])
                self.assertIsInstance(body["id"], int)
                self.assertNotIn("anomaly_hint", body)

            before_third = client.get("/api/gacha/anomalies?days=7").get_json()
            self.assertEqual(before_third["statistics"]["total_anomalies"], 0)
            self.assertEqual(before_third["statistics"]["total_rejections"], 0)
            self.assertEqual(before_third["statistics"]["total_refusal_feedbacks"], 2)

            # 3rd skip_task: persists same_day_refusal_spike immediately WITHOUT any /api/gacha/replace.
            r3 = client.post(
                "/api/task-feedback",
                json={
                    "task_id": 3,
                    "event_type": "skip_task",
                    "reason_category": "other",
                    "reason_detail": "dont_know_just_unwilling",
                },
            )
            self.assertEqual(r3.status_code, 201)
            d3 = r3.get_json()
            self.assertTrue(d3["saved"])
            self.assertIn("anomaly_hint", d3)
            self.assertEqual(d3["anomaly_hint"]["anomaly_type"], "same_day_refusal_spike")
            self.assertIn("想聊聊", d3["anomaly_hint"]["message"])

            after_third = client.get("/api/gacha/anomalies?days=7").get_json()
            self.assertEqual(after_third["statistics"]["total_rejections"], 0)
            self.assertEqual(after_third["statistics"]["total_refusal_feedbacks"], 3)
            total_spikes = [
                a
                for a in after_third["anomalies"]
                if a["anomaly_type"] == "same_day_refusal_spike"
                and a["anomaly_key"].endswith("|total")
            ]
            self.assertEqual(len(total_spikes), 1, after_third["anomalies"])
            self.assertIn("不是诊断", total_spikes[0]["summary"])

            # 4th skip_task does NOT duplicate the existing |total anomaly or re-hint it.
            r4 = client.post(
                "/api/task-feedback",
                json={
                    "task_id": 4,
                    "event_type": "skip_task",
                    "reason_category": "state_issue",
                    "reason_detail": "精力不足",
                },
            )
            self.assertEqual(r4.status_code, 201)
            d4 = r4.get_json()
            self.assertTrue(d4["saved"])
            self.assertNotIn("anomaly_hint", d4)

            after_fourth = client.get("/api/gacha/anomalies?days=7").get_json()
            self.assertEqual(after_fourth["statistics"]["total_refusal_feedbacks"], 4)
            total_spikes_after = [
                a
                for a in after_fourth["anomalies"]
                if a["anomaly_type"] == "same_day_refusal_spike"
                and a["anomaly_key"].endswith("|total")
            ]
            self.assertEqual(len(total_spikes_after), 1)

    def test_same_task_skip_and_m05_feedback_do_not_double_count(self):
        with TemporaryDirectory(prefix="lt_m05_nodouble_") as temp:
            app, db_path, _policy_dir = _make_inprocess_app(Path(temp))
            _seed_tasks(db_path, [(10, "single-task", 25, "study")])
            client = app.test_client()

            # One user action: m05-feedback + single task-feedback skip_task -> count is 1, no spike yet.
            m05_r = client.post(
                "/api/gacha/m05-feedback",
                json={
                    "task_id": 10,
                    "event_type": "skip",
                    "selected_reason": "dont_know_just_unwilling",
                    "reason_category": "no_explicit_reason",
                },
            )
            self.assertEqual(m05_r.status_code, 201)
            fb1 = client.post(
                "/api/task-feedback",
                json={
                    "task_id": 10,
                    "event_type": "skip_task",
                    "reason_category": "other",
                    "reason_detail": "dont_know_just_unwilling",
                },
            )
            self.assertEqual(fb1.status_code, 201)
            self.assertNotIn("anomaly_hint", fb1.get_json())
            snap1 = client.get("/api/gacha/anomalies?days=7").get_json()
            self.assertEqual(snap1["statistics"]["total_anomalies"], 0)
            self.assertEqual(snap1["statistics"]["total_refusal_feedbacks"], 1)

            # Second skip_task on same task triggers task:10 and category:study immediately.
            fb2 = client.post(
                "/api/task-feedback",
                json={
                    "task_id": 10,
                    "event_type": "skip_task",
                    "reason_category": "other",
                    "reason_detail": "dont_know_just_unwilling",
                },
            )
            self.assertEqual(fb2.status_code, 201)
            self.assertIn("anomaly_hint", fb2.get_json())
            snap2 = client.get("/api/gacha/anomalies?days=7").get_json()
            keys = {a["anomaly_key"] for a in snap2["anomalies"]}
            self.assertEqual(snap2["statistics"]["total_rejections"], 0)
            self.assertEqual(snap2["statistics"]["total_refusal_feedbacks"], 2)
            self.assertTrue(any(k.endswith("|task:10") for k in keys), keys)
            self.assertTrue(any(k.endswith("|category:study") for k in keys), keys)

    def test_skip_task_anomaly_failure_rolls_back_atomically(self):
        with TemporaryDirectory(prefix="lt_m05_atomic_fb_") as temp:
            app, db_path, _policy_dir = _make_inprocess_app(Path(temp))
            _seed_tasks(db_path, [(1, "atomic-study", 25, "study")])
            client = app.test_client()

            # 1st skip_task: 201, below spike threshold (no anomaly written yet).
            first = client.post(
                "/api/task-feedback",
                json={
                    "task_id": 1,
                    "event_type": "skip_task",
                    "reason_category": "other",
                    "reason_detail": "dont_know_just_unwilling",
                },
            )
            self.assertEqual(first.status_code, 201, first.get_json())
            with closing(sqlite3.connect(db_path)) as db:
                self.assertEqual(
                    db.execute("SELECT COUNT(*) FROM task_feedback_events").fetchone()[0],
                    1,
                )
                self.assertEqual(
                    db.execute("SELECT COUNT(*) FROM m05_anomaly_events").fetchone()[0],
                    0,
                )
                db.execute(
                    "CREATE TRIGGER fail_m05_anomaly_insert "
                    "BEFORE INSERT ON m05_anomaly_events "
                    "BEGIN SELECT RAISE(ABORT, 'forced_anomaly_failure'); END;"
                )
                db.commit()

            # 2nd skip_task triggers same_day_refusal_spike -> anomaly INSERT fails -> 500
            # and BOTH task_feedback_events and m05_anomaly_events roll back (zero new rows).
            failed = client.post(
                "/api/task-feedback",
                json={
                    "task_id": 1,
                    "event_type": "skip_task",
                    "reason_category": "other",
                    "reason_detail": "dont_know_just_unwilling",
                },
            )
            self.assertEqual(failed.status_code, 500, failed.get_json())
            self.assertIn("保存反馈失败", failed.get_json()["error"])

            with closing(sqlite3.connect(db_path)) as db:
                self.assertEqual(
                    db.execute("SELECT COUNT(*) FROM task_feedback_events").fetchone()[0],
                    1,
                )
                self.assertEqual(
                    db.execute("SELECT COUNT(*) FROM m05_anomaly_events").fetchone()[0],
                    0,
                )
                db.execute("DROP TRIGGER fail_m05_anomaly_insert")
                db.commit()

            # Retry after clearing failure -> 201 with both feedback and anomaly committed.
            recovered = client.post(
                "/api/task-feedback",
                json={
                    "task_id": 1,
                    "event_type": "skip_task",
                    "reason_category": "other",
                    "reason_detail": "dont_know_just_unwilling",
                },
            )
            self.assertEqual(recovered.status_code, 201, recovered.get_json())
            body = recovered.get_json()
            self.assertTrue(body["saved"])
            self.assertIn("anomaly_hint", body)
            self.assertEqual(body["anomaly_hint"]["anomaly_type"], "same_day_refusal_spike")

            with closing(sqlite3.connect(db_path)) as db:
                self.assertEqual(
                    db.execute("SELECT COUNT(*) FROM task_feedback_events").fetchone()[0],
                    2,
                )
                self.assertGreaterEqual(
                    db.execute("SELECT COUNT(*) FROM m05_anomaly_events").fetchone()[0],
                    1,
                )


if __name__ == "__main__":
    unittest.main()
