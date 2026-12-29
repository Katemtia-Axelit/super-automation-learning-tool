"""M03 synthetic characterization tests: schema gate, immutable records, correction chain,
goal contribution isolation, and low-coupling daily / cross-day reads.

Strictly uses TemporaryDirectory / :memory: synthetic SQLite; never touches
production DB, config/config.json, or src/notes/**.
"""

from __future__ import annotations

import sqlite3
import sys
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

SOURCE_ROOT = Path(__file__).resolve().parents[2]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from scripts import check_schema_consistency  # noqa: E402
from server.app import create_app  # noqa: E402
from server.schema import REQUIRED_TABLES, ensure_all  # noqa: E402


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


class M03SchemaGateTests(unittest.TestCase):
    """Schema consistency gate and records ownership alignment."""

    def test_schema_consistency_gate_passes_with_records(self):
        report = check_schema_consistency.run_all()
        self.assertFalse(report.failed, [str(v) for v in report.violations])
        self.assertIn("records", REQUIRED_TABLES)
        self.assertIn("records", check_schema_consistency.CENTRAL_TABLES)
        self.assertEqual(
            check_schema_consistency.DDL_WHITELIST.get("server/schema/records.py"),
            {"records"},
        )
        self.assertEqual(
            check_schema_consistency.DOMAIN_TABLE_MAP.get("server/schema/records.py"),
            {"records"},
        )

    def test_ensure_all_idempotent_and_excludes_dedicated_stores(self):
        conn = sqlite3.connect(":memory:")
        try:
            ensure_all(conn)
            ensure_all(conn)
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            self.assertIn("records", tables)
            self.assertNotIn("free_task_events", tables)
            self.assertNotIn("free_task_session_ownership", tables)
        finally:
            conn.close()


class M03RecordsBehaviorTests(unittest.TestCase):
    """Append-only immutability, correction chain, provenance, and named reads."""

    def setUp(self):
        self.tmp = TemporaryDirectory(prefix="lt_m03_records_")
        self.root = Path(self.tmp.name)
        (self.root / "data").mkdir(parents=True, exist_ok=True)
        self.db_path = self.root / "data" / "synthetic_m03.sqlite3"
        self.app = create_app(_make_cfg(self.root, self.db_path))
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def test_records_are_immutable_in_sqlite_and_http(self):
        resp = self.client.post(
            "/api/records",
            json={
                "record_date": "2026-12-29",
                "record_type": "water",
                "contribution_status": "self_reported",
                "numeric_value": 250,
                "unit": "ml",
                "provenance_source": "user_ui",
                "provenance_actor": "tester",
            },
        )
        self.assertEqual(resp.status_code, 201, resp.get_json())
        rid = resp.get_json()["id"]

        # Direct SQL UPDATE and DELETE must be aborted by triggers
        conn = sqlite3.connect(self.db_path)
        try:
            with self.assertRaises(sqlite3.DatabaseError):
                conn.execute(
                    "UPDATE records SET numeric_value = 999 WHERE id = ?", (rid,)
                )
            with self.assertRaises(sqlite3.DatabaseError):
                conn.execute("DELETE FROM records WHERE id = ?", (rid,))
        finally:
            conn.close()

        # HTTP has no PUT/DELETE endpoints on records
        self.assertEqual(
            self.client.put(f"/api/records/{rid}", json={"numeric_value": 999}).status_code,
            405,
        )
        self.assertEqual(self.client.delete(f"/api/records/{rid}").status_code, 405)

    def test_correction_chain_linear_lineage_and_provenance(self):
        r1 = self.client.post(
            "/api/records",
            json={
                "record_date": "2026-12-29",
                "record_type": "water",
                "contribution_status": "self_reported",
                "numeric_value": 500,
                "unit": "ml",
                "provenance_source": "user_ui",
                "provenance_actor": "student_a",
                "provenance_ref": "ui-1",
            },
        )
        self.assertEqual(r1.status_code, 201)
        id1 = r1.get_json()["id"]

        # Missing correction_reason -> 400
        bad = self.client.post(
            f"/api/records/{id1}/correct",
            json={
                "numeric_value": 600,
                "provenance_source": "litorbit",
                "provenance_actor": "cli",
            },
        )
        self.assertEqual(bad.status_code, 400)

        # First correction succeeds
        r2 = self.client.post(
            f"/api/records/{id1}/correct",
            json={
                "numeric_value": 750,
                "contribution_status": "confirmed",
                "correction_reason": "measured bottle volume",
                "provenance_source": "litorbit",
                "provenance_actor": "litorbit_cli",
                "provenance_ref": "cmd-2",
            },
        )
        self.assertEqual(r2.status_code, 201, r2.get_json())
        id2 = r2.get_json()["id"]
        self.assertEqual(r2.get_json()["supersedes_id"], id1)
        self.assertEqual(r2.get_json()["chain_id"], r1.get_json()["chain_id"])

        # Branching correction on already-superseded id1 -> 409 Conflict
        branch = self.client.post(
            f"/api/records/{id1}/correct",
            json={
                "numeric_value": 900,
                "correction_reason": "attempt fork",
                "provenance_source": "user_ui",
                "provenance_actor": "student_a",
            },
        )
        self.assertEqual(branch.status_code, 409)

        # Chaining onto latest id2 succeeds
        r3 = self.client.post(
            f"/api/records/{id2}/correct",
            json={
                "numeric_value": 800,
                "correction_reason": "second refill included",
                "provenance_source": "user_ui",
                "provenance_actor": "student_a",
            },
        )
        self.assertEqual(r3.status_code, 201)
        id3 = r3.get_json()["id"]

        # Lineage chain retains all 3 immutable entries
        chain = self.client.get(f"/api/records/{id1}/chain").get_json()
        self.assertEqual(chain["length"], 3)
        self.assertEqual([c["id"] for c in chain["chain"]], [id1, id2, id3])
        self.assertEqual(chain["effective_record"]["id"], id3)
        self.assertTrue(chain["chain"][0]["is_superseded"])
        self.assertEqual(chain["chain"][0]["superseded_by_id"], id2)
        self.assertFalse(chain["chain"][2]["is_superseded"])

        # Effective query returns only latest, include_superseded returns all 3
        eff = self.client.get("/api/records?date=2026-12-29").get_json()
        self.assertEqual(eff["count"], 1)
        self.assertEqual(eff["items"][0]["id"], id3)
        full = self.client.get(
            "/api/records?date=2026-12-29&include_superseded=true"
        ).get_json()
        self.assertEqual(full["count"], 3)

    def test_goal_contributions_distinguish_planned_self_reported_confirmed(self):
        # Planned -> corrected from 10 to 15
        p1 = self.client.post(
            "/api/records",
            json={
                "record_date": "2026-12-29",
                "record_type": "goal_contribution",
                "contribution_status": "planned",
                "subject_key": "math_ch1",
                "numeric_value": 10,
                "unit": "pages",
                "provenance_source": "user_ui",
                "provenance_actor": "student",
            },
        ).get_json()
        self.client.post(
            f"/api/records/{p1['id']}/correct",
            json={
                "numeric_value": 15,
                "correction_reason": "adjusted target",
                "provenance_source": "user_ui",
                "provenance_actor": "student",
            },
        )
        # Self-reported 20
        self.client.post(
            "/api/records",
            json={
                "record_date": "2026-12-29",
                "record_type": "goal_contribution",
                "contribution_status": "self_reported",
                "subject_key": "math_ch1",
                "numeric_value": 20,
                "unit": "pages",
                "provenance_source": "user_ui",
                "provenance_actor": "student",
            },
        )
        # Confirmed 30
        self.client.post(
            "/api/records",
            json={
                "record_date": "2026-12-29",
                "record_type": "goal_contribution",
                "contribution_status": "confirmed",
                "subject_key": "math_ch1",
                "numeric_value": 30,
                "unit": "pages",
                "provenance_source": "timer_sync",
                "provenance_actor": "system",
            },
        )

        res = self.client.get(
            "/api/records/reads/goal-contributions?date=2026-12-29"
        )
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertEqual(body["planned"]["total_value"], 15.0)
        self.assertEqual(body["self_reported"]["total_value"], 20.0)
        self.assertEqual(body["confirmed"]["total_value"], 30.0)
        self.assertEqual(body["superseded_count"], 1)
        self.assertEqual(body["by_goal"]["math_ch1"]["planned"]["total_value"], 15.0)
        self.assertEqual(body["by_goal"]["math_ch1"]["self_reported"]["total_value"], 20.0)
        self.assertEqual(body["by_goal"]["math_ch1"]["confirmed"]["total_value"], 30.0)

    def test_daily_and_cross_day_named_reads_across_domains(self):
        # Seed schedule/course, sleep, water, activity, task/timer behavior
        self.client.post(
            "/api/schedule/weekly",
            json={"day_of_week": 1, "slot_id": "am1", "activity": "Linear Algebra"},
        )
        self.client.post(
            "/api/schedule/daily",
            json={
                "date": "2026-12-29",
                "slot_id": "am2",
                "activity": "Physics Lab",
                "notes": "room 201",
            },
        )
        self.client.post(
            "/api/state/sleep",
            json={"bed_time": "23:15", "status": "on_time"},
        )
        task_resp = self.client.post(
            "/api/tasks",
            json={"name": "Read chapter 3", "category": "study", "estimated_time": 25},
        ).get_json()
        tid = task_resp["id"]
        sess = self.client.post(
            "/api/timer/start", json={"task_id": tid, "planned_minutes": 25}
        ).get_json()
        self.client.post(
            "/api/timer/complete",
            json={
                "session_id": sess["session_id"],
                "actual_minutes": 22,
                "result": "completed",
            },
        )
        self.client.post(
            "/api/task-feedback",
            json={
                "task_id": tid,
                "event_type": "finish_on_time",
                "reason_category": "other",
                "planned_minutes": 25,
                "actual_minutes": 22,
                "completion_status": "completed",
            },
        )

        # Multi-day records (2026-12-28 .. 2026-12-30)
        for day, ml in (("2026-12-28", 400), ("2026-12-29", 600), ("2026-12-30", 500)):
            self.client.post(
                "/api/records",
                json={
                    "record_date": day,
                    "record_type": "water",
                    "contribution_status": "confirmed",
                    "numeric_value": ml,
                    "unit": "ml",
                    "provenance_source": "user_ui",
                    "provenance_actor": "student",
                },
            )
        self.client.post(
            "/api/records",
            json={
                "record_date": "2026-12-29",
                "record_type": "activity",
                "contribution_status": "self_reported",
                "subject_key": "jogging",
                "numeric_value": 30,
                "unit": "minutes",
                "provenance_source": "user_ui",
                "provenance_actor": "student",
            },
        )

        # Named reads
        sc = self.client.get(
            "/api/records/reads/schedule-course?date=2026-12-29"
        ).get_json()
        self.assertEqual(sc["schedule"]["daily_entries"][0]["activity"], "Physics Lab")
        self.assertEqual(sc["schedule"]["weekly_template"][0]["activity"], "Linear Algebra")

        slp = self.client.get(
            "/api/records/reads/sleep?start_date=2026-12-28&end_date=2026-12-30"
        ).get_json()
        self.assertIn("state_sleep", slp)

        wa = self.client.get(
            "/api/records/reads/water-activity?start_date=2026-12-28&end_date=2026-12-30"
        ).get_json()
        self.assertEqual(wa["water"]["totals_by_status"]["confirmed"], 1500.0)
        self.assertEqual(wa["activity"]["count"], 1)

        today = datetime.now().strftime("%Y-%m-%d")
        beh = self.client.get(
            f"/api/records/reads/behavior?date={today}"
        ).get_json()
        self.assertGreaterEqual(beh["timer"]["completed_count"], 1)
        self.assertGreaterEqual(beh["task"]["feedback_event_count"], 1)

        # Daily & cross-day summaries
        daily = self.client.get("/api/records/daily?date=2026-12-29").get_json()
        self.assertEqual(daily["date"], "2026-12-29")
        self.assertEqual(daily["water_activity"]["water"]["totals_by_status"]["confirmed"], 600.0)

        rng = self.client.get(
            "/api/records/range?start_date=2026-12-28&end_date=2026-12-30"
        ).get_json()
        self.assertEqual(rng["day_count"], 3)
        self.assertEqual(len(rng["daily_breakdown"]), 3)

        # Inverted range rejected
        bad_rng = self.client.get(
            "/api/records/range?start_date=2026-12-30&end_date=2026-12-28"
        )
        self.assertEqual(bad_rng.status_code, 400)


if __name__ == "__main__":
    unittest.main()
