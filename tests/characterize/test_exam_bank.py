"""Characterization & contract tests for authorized local exam bank.

Uses strictly temporary / sandboxed SQLite (:memory: / TemporaryDirectory) and
synthetic fixtures; never touches data/task_publisher.db*, src/notes/**, or
config/config.json.
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

SOURCE_ROOT = Path(__file__).resolve().parents[2]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from sandbox_env import available_port, materialize, seed  # noqa: E402
from scripts import check_schema_consistency  # noqa: E402
from server.app import create_app  # noqa: E402
from server.blueprints.exam_bank_bp import exam_bank_bp  # noqa: E402
from server.repositories import exam_bank_repo  # noqa: E402
from server.schema import REQUIRED_TABLES, ensure_all  # noqa: E402
from server.services import exam_bank as exam_bank_service  # noqa: E402
from server.services import records as records_service  # noqa: E402


def _make_cfg(root: Path, db_path: Path) -> dict:
    for sub in ("static", "vault", "prompts", "未分类", "已分类", "config", "data"):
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


def _synthetic_batch() -> list[dict]:
    return [
        {
            "namespace": "synthetic.math",
            "external_id": "q-single-1",
            "version": 1,
            "chapter": "Ch1",
            "question_type": "single",
            "stem": "Synthetic single: 2 + 2 = ?",
            "options": [
                {"key": "A", "text": "3"},
                {"key": "B", "text": "4"},
            ],
            "reference_answer": "B",
            "explanation": "2 + 2 equals 4.",
            "provenance": {"source_type": "local_synthetic", "source_ref": "syn://1"},
            "rights_status": "self_authored",
            "visibility": "workspace",
            "tags": ["arithmetic", "basics"],
        },
        {
            "namespace": "synthetic.math",
            "external_id": "q-multi-1",
            "version": 1,
            "chapter": "Ch1",
            "question_type": "multiple",
            "stem": "Synthetic multiple: primes <= 3?",
            "options": [
                {"key": "A", "text": "2"},
                {"key": "B", "text": "3"},
                {"key": "C", "text": "4"},
            ],
            "reference_answer": ["B", "A"],
            "explanation": "2 and 3 are primes.",
            "provenance": {"source_type": "local_synthetic", "source_ref": "syn://2"},
            "rights_status": "authorized",
            "tags": ["primes", "basics"],
        },
        {
            "namespace": "synthetic.math",
            "external_id": "q-bool-1",
            "version": 1,
            "chapter": "Ch1",
            "question_type": "boolean",
            "stem": "Synthetic boolean: 1 > 0?",
            "reference_answer": True,
            "explanation": "1 is greater than 0.",
            "provenance": {"source_type": "local_synthetic", "source_ref": "syn://3"},
            "rights_status": "public_domain",
            "tags": ["logic"],
        },
        {
            "namespace": "synthetic.math",
            "external_id": "q-missing-ref",
            "version": 1,
            "chapter": "Ch1",
            "question_type": "single",
            "stem": "Synthetic single without reference?",
            "options": ["opt1", "opt2"],
            "reference_answer": None,
            "provenance": {"source_type": "local_synthetic", "source_ref": "syn://4"},
            "rights_status": "unknown",
            "visibility": "shared",  # must be forced private
            "tags": ["unverified"],
        },
        {
            "namespace": "synthetic.math",
            "external_id": "q-short-1",
            "version": 1,
            "chapter": "Ch2",
            "question_type": "short_answer",
            "stem": "Synthetic short answer: explain monotonicity.",
            "reference_answer": "Preserves order.",
            "explanation": "Rubric note only.",
            "provenance": {"source_type": "local_synthetic", "source_ref": "syn://5"},
            "rights_status": "self_authored",
            "tags": ["analysis"],
        },
        {
            "namespace": "synthetic.math",
            "external_id": "q-essay-1",
            "version": 1,
            "chapter": "Ch2",
            "question_type": "essay",
            "stem": "Synthetic essay prompt.",
            "reference_answer": "Rubric points.",
            "provenance": {"source_type": "local_synthetic", "source_ref": "syn://6"},
            "rights_status": "self_authored",
            "tags": ["analysis"],
        },
        {
            "namespace": "synthetic.math",
            "external_id": "q-material-1",
            "version": 1,
            "chapter": "Ch2",
            "question_type": "material",
            "stem": "Synthetic material analysis prompt.",
            "provenance": {"source_type": "local_synthetic", "source_ref": "syn://7"},
            "rights_status": "self_authored",
            "tags": ["material"],
        },
    ]


class ExamBankSchemaAndParityTests(unittest.TestCase):
    """Schema gate + Factory/Legacy Blueprint parity."""

    def test_schema_consistency_gate_and_idempotency(self):
        report = check_schema_consistency.run_all()
        self.assertFalse(report.failed, [str(v) for v in report.violations])
        expected_tables = {
            "exam_questions",
            "exam_question_tags",
            "exam_practice_sessions",
            "exam_attempts",
            "exam_bank_events",
        }
        self.assertTrue(expected_tables.issubset(REQUIRED_TABLES))
        self.assertEqual(
            check_schema_consistency.DDL_WHITELIST.get("server/schema/exam_bank.py"),
            expected_tables,
        )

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
            self.assertTrue(expected_tables.issubset(tables))
            self.assertNotIn("free_task_events", tables)
            self.assertNotIn("free_task_session_ownership", tables)
        finally:
            conn.close()

    def test_factory_and_legacy_register_same_blueprint_and_routes(self):
        with TemporaryDirectory(prefix="lt_exam_parity_") as tmp:
            root = materialize(Path(tmp) / "sandbox", available_port())
            seed(root)
            cfg = _make_cfg(root, root / "data" / "synthetic.sqlite3")
            factory_app = create_app(cfg)
            self.assertIs(factory_app.blueprints.get("exam_bank"), exam_bank_bp)

            probe_code = """
import json, runpy, sys
from pathlib import Path
from flask import Flask
Flask.run = lambda self, *args, **kwargs: None
root = Path(__file__).resolve().parent
sys.path.insert(0, str(root))
from server.app import create_app
from server.blueprints.exam_bank_bp import exam_bank_bp
f_app = create_app()
l_ns = runpy.run_path(str(root / "server" / "backend_api.py"), run_name="parity_probe")
l_app = l_ns["app"]
def routes_of(app):
    return sorted(
        [r.rule, m]
        for r in app.url_map.iter_rules()
        if r.rule.startswith("/api/exam-bank")
        for m in r.methods
        if m not in {"HEAD", "OPTIONS"}
    )
print("PARITY=" + json.dumps({
    "factory_same_bp": f_app.blueprints.get("exam_bank") is exam_bank_bp,
    "legacy_same_bp": l_app.blueprints.get("exam_bank") is exam_bank_bp,
    "factory_routes": routes_of(f_app),
    "legacy_routes": routes_of(l_app),
}))
"""
            probe_path = root / "_exam_parity_probe.py"
            probe_path.write_text(probe_code, encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-I", str(probe_path)],
                cwd=root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=60,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("PARITY=")]
            self.assertEqual(len(lines), 1, proc.stdout)
            snap = json.loads(lines[0][len("PARITY="):])
            self.assertTrue(snap["factory_same_bp"])
            self.assertTrue(snap["legacy_same_bp"])
            self.assertEqual(snap["factory_routes"], snap["legacy_routes"])
            self.assertGreaterEqual(len(snap["factory_routes"]), 9)


class ExamBankWorkflowTests(unittest.TestCase):
    """Import, versioning, redaction, hint transitions, M03 rollback, dedup & corrections."""

    def setUp(self):
        self.tmp = TemporaryDirectory(prefix="lt_exam_bank_")
        self.root = Path(self.tmp.name)
        self.db_path = self.root / "data" / "synthetic_exam.sqlite3"
        self.cfg = _make_cfg(self.root, self.db_path)
        self.app = create_app(self.cfg)
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def _import_default(self):
        resp = self.client.post(
            "/api/exam-bank/import", json={"items": _synthetic_batch()}
        )
        self.assertEqual(resp.status_code, 201, resp.get_json())
        return resp.get_json()

    def test_import_rights_tags_idempotency_and_version_conflict_rollback(self):
        res = self._import_default()
        self.assertEqual(res["created_count"], 7)

        # Unknown rights must force private visibility even when visibility="shared"
        listed = self.client.get("/api/exam-bank/questions").get_json()
        by_key = {q["question_key"]: q for q in listed["items"]}
        self.assertEqual(by_key["synthetic.math:q-missing-ref"]["rights_status"], "unknown")
        self.assertEqual(by_key["synthetic.math:q-missing-ref"]["visibility"], "private")
        self.assertEqual(
            by_key["synthetic.math:q-single-1"]["tags"], ["arithmetic", "basics"]
        )

        # Idempotent re-import -> 200 unchanged
        dup = self.client.post(
            "/api/exam-bank/import", json={"items": _synthetic_batch()}
        )
        self.assertEqual(dup.status_code, 200)
        self.assertEqual(dup.get_json()["unchanged_count"], 7)

        # Batch containing a new item + conflicting same (key, version) -> 409 and full batch rollback
        conflict_batch = [
            {
                "namespace": "synthetic.math",
                "external_id": "q-should-rollback",
                "version": 1,
                "chapter": "Ch9",
                "question_type": "boolean",
                "stem": "Should roll back on conflict",
                "reference_answer": True,
                "provenance": {"source_type": "local_synthetic", "source_ref": "syn://rb"},
                "rights_status": "self_authored",
                "tags": ["rb"],
            },
            {
                **_synthetic_batch()[0],
                "stem": "Mutated v1 stem causing version conflict",
            },
        ]
        conflict = self.client.post("/api/exam-bank/import", json={"items": conflict_batch})
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(conflict.get_json()["code"], "version_conflict")

        after_conflict = self.client.get("/api/exam-bank/questions").get_json()
        keys_after = {q["question_key"] for q in after_conflict["items"]}
        self.assertNotIn("synthetic.math:q-should-rollback", keys_after)

        # Importing v2 succeeds without mutating v1
        v2_item = {**_synthetic_batch()[0], "version": 2, "stem": "Synthetic v2 stem"}
        v2_resp = self.client.post("/api/exam-bank/import", json={"items": [v2_item]})
        self.assertEqual(v2_resp.status_code, 201)
        all_vers = self.client.get("/api/exam-bank/questions?all_versions=true").get_json()
        v1_v2 = [
            q for q in all_vers["items"] if q["question_key"] == "synthetic.math:q-single-1"
        ]
        self.assertEqual([q["version"] for q in v1_v2], [1, 2])

    def test_no_answer_leakage_before_submit_across_list_session_and_hint(self):
        self._import_default()

        q_list = self.client.get("/api/exam-bank/questions").get_json()["items"]
        for q in q_list:
            self.assertNotIn("reference_answer", q)
            self.assertNotIn("explanation", q)

        sess_resp = self.client.post(
            "/api/exam-bank/sessions",
            json={"mode": "chapter", "chapter": "Ch1", "count": 10},
        )
        self.assertEqual(sess_resp.status_code, 201)
        sess = sess_resp.get_json()
        sid = sess["session_id"]
        self.assertEqual(sess["hint_state"], "independent")
        for q in sess["questions"]:
            self.assertNotIn("reference_answer", q)
            self.assertNotIn("explanation", q)

        # GET session before submit must also redact
        sess_get = self.client.get(f"/api/exam-bank/sessions/{sid}").get_json()
        for q in sess_get["questions"]:
            self.assertNotIn("reference_answer", q)
            self.assertNotIn("explanation", q)

        # Hint endpoint must never leak answer or explanation
        q_single = next(
            q for q in sess["questions"] if q["question_key"] == "synthetic.math:q-single-1"
        )
        hint_resp = self.client.post(
            f"/api/exam-bank/sessions/{sid}/hint",
            json={"question_id": q_single["id"]},
        )
        self.assertEqual(hint_resp.status_code, 200)
        hint_body = hint_resp.get_json()
        self.assertEqual(hint_body["hint_state"], "hinted")
        self.assertNotIn("reference_answer", hint_body)
        self.assertNotIn("explanation", hint_body)
        self.assertNotIn("equals 4", json.dumps(hint_body))

        # Submit ONLY q_single -> q_single revealed, other questions in session stay redacted
        sub = self.client.post(
            "/api/exam-bank/attempts",
            json={
                "session_id": sid,
                "question_id": q_single["id"],
                "answer": "B",
                "idempotency_key": "att-leak-1",
            },
        )
        self.assertEqual(sub.status_code, 201)
        self.assertEqual(sub.get_json()["question"]["reference_answer"], "B")
        self.assertEqual(sub.get_json()["question"]["explanation"], "2 + 2 equals 4.")

        sess_after = self.client.get(f"/api/exam-bank/sessions/{sid}").get_json()
        for q in sess_after["questions"]:
            if q["id"] == q_single["id"]:
                self.assertEqual(q["reference_answer"], "B")
            else:
                self.assertNotIn("reference_answer", q)
                self.assertNotIn("explanation", q)

    def test_grading_objective_vs_pending_review_and_trusted_hint_transitions(self):
        self._import_default()
        questions = {
            q["question_key"]: q
            for q in self.client.get("/api/exam-bank/questions").get_json()["items"]
        }

        # Ch1 session: starts independent
        ch1 = self.client.post(
            "/api/exam-bank/sessions", json={"mode": "chapter", "chapter": "Ch1", "count": 10}
        ).get_json()
        sid1 = ch1["session_id"]

        # 1) Objective single wrong (independent)
        r_single = self.client.post(
            "/api/exam-bank/attempts",
            json={
                "session_id": sid1,
                "question_id": questions["synthetic.math:q-single-1"]["id"],
                "answer": "A",
                "idempotency_key": "k-single-wrong",
            },
        ).get_json()
        self.assertEqual(r_single["attempt"]["effective_grading_status"], "graded")
        self.assertEqual(r_single["attempt"]["effective_is_correct"], 0)
        self.assertEqual(r_single["hint_state_snapshot"], "independent")
        self.assertEqual(r_single["session_trust_snapshot"], "trusted")

        # 2) Request hint -> session transitions to hinted
        h = self.client.post(
            f"/api/exam-bank/sessions/{sid1}/hint",
            json={"question_id": questions["synthetic.math:q-multi-1"]["id"]},
        )
        self.assertEqual(h.status_code, 200)
        self.assertEqual(h.get_json()["hint_state"], "hinted")

        # 3) Multiple choice right (hinted)
        r_multi = self.client.post(
            "/api/exam-bank/attempts",
            json={
                "session_id": sid1,
                "question_id": questions["synthetic.math:q-multi-1"]["id"],
                "answer": ["A", "B"],
                "idempotency_key": "k-multi-right",
            },
        ).get_json()
        self.assertEqual(r_multi["attempt"]["effective_grading_status"], "graded")
        self.assertEqual(r_multi["attempt"]["effective_is_correct"], 1)
        self.assertEqual(r_multi["hint_state_snapshot"], "hinted")

        # 4) Missing reference objective -> pending_review (never graded)
        r_missing_ref = self.client.post(
            "/api/exam-bank/attempts",
            json={
                "session_id": sid1,
                "question_id": questions["synthetic.math:q-missing-ref"]["id"],
                "answer": "opt1",
                "idempotency_key": "k-missing-ref",
            },
        ).get_json()
        self.assertEqual(r_missing_ref["attempt"]["effective_grading_status"], "pending_review")
        self.assertIsNone(r_missing_ref["attempt"]["effective_is_correct"])
        self.assertIsNone(r_missing_ref["attempt"]["effective_score"])

        # 5) Subjective / essay / material -> always pending_review
        ch2 = self.client.post(
            "/api/exam-bank/sessions", json={"mode": "chapter", "chapter": "Ch2", "count": 10}
        ).get_json()
        sid2 = ch2["session_id"]
        for key in (
            "synthetic.math:q-short-1",
            "synthetic.math:q-essay-1",
            "synthetic.math:q-material-1",
        ):
            res = self.client.post(
                "/api/exam-bank/attempts",
                json={
                    "session_id": sid2,
                    "question_id": questions[key]["id"],
                    "answer": "My synthetic written answer",
                    "idempotency_key": f"k-{key}",
                },
            ).get_json()
            self.assertEqual(res["attempt"]["effective_grading_status"], "pending_review")
            self.assertIsNone(res["attempt"]["effective_is_correct"])

        # 6) Missing session -> hint_state_snapshot="unknown", NEVER "independent"
        r_no_sess = self.client.post(
            "/api/exam-bank/attempts",
            json={
                "question_id": questions["synthetic.math:q-bool-1"]["id"],
                "answer": True,
                "idempotency_key": "k-no-sess",
            },
        ).get_json()
        self.assertEqual(r_no_sess["hint_state_snapshot"], "unknown")
        self.assertEqual(r_no_sess["session_trust_snapshot"], "missing")

        # Unknown session_id -> also fail-closed to unknown / missing
        r_bad_sess = self.client.post(
            "/api/exam-bank/attempts",
            json={
                "session_id": "nonexistent-session-xyz",
                "question_id": questions["synthetic.math:q-bool-1"]["id"],
                "answer": True,
                "idempotency_key": "k-bad-sess",
            },
        ).get_json()
        self.assertEqual(r_bad_sess["hint_state_snapshot"], "unknown")
        self.assertEqual(r_bad_sess["session_trust_snapshot"], "missing")

        # 7) Forged client independence rejected (400, zero writes)
        for forged_body in (
            {
                "question_id": questions["synthetic.math:q-bool-1"]["id"],
                "answer": True,
                "hint_state": "independent",
                "idempotency_key": "k-forged-1",
            },
            {
                "session_id": sid1,
                "question_id": questions["synthetic.math:q-bool-1"]["id"],
                "answer": True,
                "independent": True,
                "idempotency_key": "k-forged-2",
            },
        ):
            forged_resp = self.client.post("/api/exam-bank/attempts", json=forged_body)
            self.assertEqual(forged_resp.status_code, 400)
            self.assertEqual(forged_resp.get_json()["code"], "forged_hint_state_assertion")

        forged_sess = self.client.post(
            "/api/exam-bank/sessions",
            json={"mode": "random", "count": 2, "hint_state": "independent"},
        )
        self.assertEqual(forged_sess.status_code, 400)

        # Restart persistence on same temp SQLite: new app instance sees all state
        restarted_app = create_app(self.cfg)
        restarted_client = restarted_app.test_client()
        restored_sess = restarted_client.get(f"/api/exam-bank/sessions/{sid1}").get_json()
        self.assertEqual(restored_sess["hint_state"], "hinted")
        self.assertEqual(restored_sess["hint_count"], 1)

        # Mistake practice picks up q-single-1
        mistakes = restarted_client.get("/api/exam-bank/mistakes").get_json()
        self.assertEqual(
            [m["question_key"] for m in mistakes["items"]],
            ["synthetic.math:q-single-1"],
        )
        mistake_sess = restarted_client.post(
            "/api/exam-bank/sessions", json={"mode": "mistake", "count": 5}
        )
        self.assertEqual(mistake_sess.status_code, 201)
        self.assertEqual(
            [q["question_key"] for q in mistake_sess.get_json()["questions"]],
            ["synthetic.math:q-single-1"],
        )

    def test_m03_record_linkage_dedup_correction_chain_and_atomic_rollback(self):
        self._import_default()
        sess = self.client.post(
            "/api/exam-bank/sessions",
            json={"mode": "chapter", "chapter": "Ch1", "count": 10},
        ).get_json()
        sid = sess["session_id"]
        q = next(
            item
            for item in sess["questions"]
            if item["question_key"] == "synthetic.math:q-single-1"
        )
        self.assertIn(q["id"], sess["question_ids"])

        # Submit attempt -> creates exam_attempts + exam_bank_events + M03 self_reported record
        sub = self.client.post(
            "/api/exam-bank/attempts",
            json={
                "session_id": sid,
                "question_id": q["id"],
                "answer": "A",
                "idempotency_key": "idem-m03-1",
                "event_id": "ev-m03-1",
            },
        )
        self.assertEqual(sub.status_code, 201)
        body = sub.get_json()
        m03_id = body["m03_record_id"]
        attempt_id = body["attempt"]["attempt_id"]
        self.assertIsNotNone(m03_id)

        # Verify M03 record has self_reported status (never confirmed) and unique provenance_ref
        m03_rec = self.client.get(f"/api/records/{m03_id}").get_json()
        self.assertEqual(m03_rec["record_type"], "task_behavior")
        self.assertEqual(m03_rec["contribution_status"], "self_reported")
        self.assertEqual(m03_rec["provenance_source"], "exam_bank")
        self.assertEqual(m03_rec["provenance_ref"], f"exam_attempt:{attempt_id}")

        # Dedup: same idempotency_key + same payload -> 200 duplicate=True, zero extra rows
        dup = self.client.post(
            "/api/exam-bank/attempts",
            json={
                "session_id": sid,
                "question_id": q["id"],
                "answer": "A",
                "idempotency_key": "idem-m03-1",
            },
        )
        self.assertEqual(dup.status_code, 200)
        self.assertTrue(dup.get_json()["duplicate"])

        # Same idempotency_key + different payload -> 409
        conflict = self.client.post(
            "/api/exam-bank/attempts",
            json={
                "session_id": sid,
                "question_id": q["id"],
                "answer": "B",
                "idempotency_key": "idem-m03-1",
            },
        )
        self.assertEqual(conflict.status_code, 409)

        # Immutability triggers on exam_attempts & exam_bank_events
        conn = sqlite3.connect(self.db_path)
        try:
            with self.assertRaises(sqlite3.DatabaseError):
                conn.execute("UPDATE exam_attempts SET is_correct = 1")
            with self.assertRaises(sqlite3.DatabaseError):
                conn.execute("DELETE FROM exam_bank_events")
            before_counts = {
                "attempts": conn.execute("SELECT COUNT(*) FROM exam_attempts").fetchone()[0],
                "events": conn.execute("SELECT COUNT(*) FROM exam_bank_events").fetchone()[0],
                "records": conn.execute("SELECT COUNT(*) FROM records").fetchone()[0],
            }
        finally:
            conn.close()
        self.assertEqual(before_counts, {"attempts": 1, "events": 1, "records": 1})

        # Unique correction-linked event + M03 correct_record
        corr = self.client.post(
            "/api/exam-bank/events/correct",
            json={
                "correction_of_event_id": "ev-m03-1",
                "event_id": "ev-corr-1",
                "correction_reason": "manual key override",
                "corrected_grading_status": "graded",
                "corrected_is_correct": 1,
                "review_note": "accepted equivalent option",
            },
        )
        self.assertEqual(corr.status_code, 201, corr.get_json())
        corr_body = corr.get_json()
        self.assertEqual(corr_body["attempt"]["effective_is_correct"], 1)
        self.assertEqual(corr_body["attempt"]["original_is_correct"], 0)
        self.assertEqual(corr_body["attempt"]["correction_count"], 1)

        # M03 chain has length 2, still self_reported
        chain = self.client.get(f"/api/records/{m03_id}/chain").get_json()
        self.assertEqual(chain["length"], 2)
        self.assertEqual(chain["effective_record"]["contribution_status"], "self_reported")

        # Second correction targeting the SAME ev-m03-1 must fail 409 (unique correction link)
        dup_corr = self.client.post(
            "/api/exam-bank/events/correct",
            json={
                "correction_of_event_id": "ev-m03-1",
                "event_id": "ev-corr-branch",
                "correction_reason": "duplicate branch",
                "corrected_grading_status": "graded",
                "corrected_is_correct": 0,
            },
        )
        self.assertEqual(dup_corr.status_code, 409)
        self.assertEqual(dup_corr.get_json()["code"], "duplicate_correction")

        # Rollback check 1: M03 append_record failure rolls back everything
        with mock.patch.object(
            records_service,
            "append_record",
            return_value=(None, "simulated m03 failure", 500),
        ):
            rb1 = self.client.post(
                "/api/exam-bank/attempts",
                json={
                    "session_id": sid,
                    "question_id": q["id"],
                    "answer": "B",
                    "idempotency_key": "idem-rb-1",
                },
            )
            self.assertEqual(rb1.status_code, 500)

        # Rollback check 2: failure AFTER records.append_record & exam_attempts insert
        # (inside exam_bank_repo.insert_event) must roll back BOTH M03 records AND exam_attempts
        with self.app.app_context():
            with mock.patch.object(
                exam_bank_repo,
                "insert_event",
                side_effect=RuntimeError("simulated event write crash"),
            ):
                with self.assertRaises(RuntimeError):
                    exam_bank_service.submit_attempt_action(
                        {
                            "session_id": sid,
                            "question_id": q["id"],
                            "answer": "B",
                            "idempotency_key": "idem-rb-2",
                        }
                    )

        conn = sqlite3.connect(self.db_path)
        try:
            after_rb = {
                "attempts": conn.execute("SELECT COUNT(*) FROM exam_attempts").fetchone()[0],
                "events": conn.execute("SELECT COUNT(*) FROM exam_bank_events").fetchone()[0],
                "records": conn.execute("SELECT COUNT(*) FROM records").fetchone()[0],
            }
        finally:
            conn.close()
        self.assertEqual(after_rb, {"attempts": 1, "events": 2, "records": 2})

    def test_list_mistakes_tracks_latest_effective_corrections_and_dedup(self):
        self._import_default()
        sess = self.client.post(
            "/api/exam-bank/sessions",
            json={"mode": "chapter", "chapter": "Ch1", "count": 10},
        ).get_json()
        sid = sess["session_id"]
        by_key = {q["question_key"]: q for q in sess["questions"]}
        q_single = by_key["synthetic.math:q-single-1"]
        q_multi = by_key["synthetic.math:q-multi-1"]

        # Two wrong attempts on q-single-1 -> appears once with latest attempt fields and no leaked answer
        att1 = self.client.post(
            "/api/exam-bank/attempts",
            json={
                "session_id": sid,
                "question_id": q_single["id"],
                "answer": "A",
                "idempotency_key": "mistake-s1-a1",
                "event_id": "ev-mistake-s1-a1",
            },
        )
        self.assertEqual(att1.status_code, 201)
        att2 = self.client.post(
            "/api/exam-bank/attempts",
            json={
                "session_id": sid,
                "question_id": q_single["id"],
                "answer": "A",
                "idempotency_key": "mistake-s1-a2",
                "event_id": "ev-mistake-s1-a2",
            },
        )
        self.assertEqual(att2.status_code, 201)
        att2_id = att2.get_json()["attempt"]["attempt_id"]

        mistakes_initial = self.client.get("/api/exam-bank/mistakes").get_json()
        self.assertEqual(mistakes_initial["count"], 1)
        item0 = mistakes_initial["items"][0]
        self.assertEqual(item0["question_key"], "synthetic.math:q-single-1")
        self.assertNotIn("reference_answer", item0)
        self.assertNotIn("explanation", item0)
        self.assertEqual(item0["latest_attempt"]["attempt_id"], att2_id)
        self.assertEqual(item0["latest_attempt"]["session_id"], sid)
        self.assertEqual(item0["latest_attempt"]["submitted_answer"], "A")
        self.assertEqual(item0["latest_attempt"]["effective_is_correct"], 0)
        self.assertEqual(item0["latest_attempt"]["correction_count"], 0)

        # Right attempt on q-multi-1 -> not a mistake yet
        att_multi = self.client.post(
            "/api/exam-bank/attempts",
            json={
                "session_id": sid,
                "question_id": q_multi["id"],
                "answer": ["A", "B"],
                "idempotency_key": "mistake-m1-a1",
                "event_id": "ev-mistake-m1-a1",
            },
        )
        self.assertEqual(att_multi.status_code, 201)
        self.assertEqual(
            [m["question_key"] for m in self.client.get("/api/exam-bank/mistakes").get_json()["items"]],
            ["synthetic.math:q-single-1"],
        )

        # Correct q-single-1 latest attempt from wrong -> right: removed from mistakes
        corr_s1 = self.client.post(
            "/api/exam-bank/events/correct",
            json={
                "correction_of_event_id": "ev-mistake-s1-a2",
                "event_id": "ev-corr-mistake-s1-a2",
                "correction_reason": "rubric accepted A",
                "corrected_grading_status": "graded",
                "corrected_is_correct": 1,
            },
        )
        self.assertEqual(corr_s1.status_code, 201)
        self.assertEqual(self.client.get("/api/exam-bank/mistakes").get_json()["count"], 0)
        att2_after = self.client.get(f"/api/exam-bank/attempts/{att2_id}").get_json()
        self.assertEqual(att2_after["effective_is_correct"], 1)
        self.assertEqual(att2_after["original_is_correct"], 0)
        self.assertEqual(att2_after["correction_count"], 1)

        # Correct q-multi-1 from right -> wrong: now appears in mistakes with full fields
        corr_m1 = self.client.post(
            "/api/exam-bank/events/correct",
            json={
                "correction_of_event_id": "ev-mistake-m1-a1",
                "event_id": "ev-corr-mistake-m1-a1",
                "correction_reason": "review marked wrong",
                "corrected_grading_status": "graded",
                "corrected_is_correct": 0,
            },
        )
        self.assertEqual(corr_m1.status_code, 201)
        mistakes_after = self.client.get("/api/exam-bank/mistakes").get_json()
        self.assertEqual(mistakes_after["count"], 1)
        m_item = mistakes_after["items"][0]
        self.assertEqual(m_item["question_key"], "synthetic.math:q-multi-1")
        self.assertEqual(m_item["latest_attempt"]["session_id"], sid)
        self.assertEqual(m_item["latest_attempt"]["submitted_answer"], ["A", "B"])
        self.assertEqual(m_item["latest_attempt"]["original_is_correct"], 1)
        self.assertEqual(m_item["latest_attempt"]["effective_is_correct"], 0)
        self.assertEqual(m_item["latest_attempt"]["correction_count"], 1)


class ExamBankMetadataTests(unittest.TestCase):
    """Attempt metadata closure: boundaries, null/0/false, migration, replay, rollback, parity."""

    def setUp(self):
        self.tmp = TemporaryDirectory(prefix="lt_exam_meta_")
        self.root = Path(self.tmp.name)
        self.db_path = self.root / "data" / "synthetic_exam_meta.sqlite3"
        self.cfg = _make_cfg(self.root, self.db_path)
        self.app = create_app(self.cfg)
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def _import_and_start_ch1(self):
        imp = self.client.post("/api/exam-bank/import", json={"items": _synthetic_batch()})
        self.assertEqual(imp.status_code, 201, imp.get_json())
        sess = self.client.post(
            "/api/exam-bank/sessions",
            json={"mode": "chapter", "chapter": "Ch1", "count": 10},
        )
        self.assertEqual(sess.status_code, 201, sess.get_json())
        return sess.get_json()

    def test_metadata_validation_boundaries_and_forged_score_rejection(self):
        sess = self._import_and_start_ch1()
        sid = sess["session_id"]
        q_single = next(
            q for q in sess["questions"] if q["question_key"] == "synthetic.math:q-single-1"
        )

        # Invalid confidence values (out of range, bool, string, non-finite)
        for idx, bad_conf in enumerate((-0.01, 1.01, True, False, "0.5", ["0.5"], {})):
            resp = self.client.post(
                "/api/exam-bank/attempts",
                json={
                    "session_id": sid,
                    "question_id": q_single["id"],
                    "answer": "B",
                    "confidence": bad_conf,
                    "idempotency_key": f"bad-conf-{idx}",
                },
            )
            self.assertEqual(resp.status_code, 400, (bad_conf, resp.get_json()))
            self.assertIn(
                resp.get_json()["code"],
                ("confidence_invalid", "confidence_out_of_range"),
            )

        # Non-finite floats tested at service layer (JSON cannot encode NaN/Inf strictly)
        with self.app.app_context():
            for bad_nf in (float("nan"), float("inf"), float("-inf")):
                with self.assertRaises(exam_bank_service.ExamBankError) as ctx:
                    exam_bank_service.submit_attempt_action(
                        {
                            "session_id": sid,
                            "question_id": q_single["id"],
                            "answer": "B",
                            "confidence": bad_nf,
                            "idempotency_key": f"bad-nf-{bad_nf}",
                        }
                    )
                self.assertEqual(ctx.exception.code, "confidence_out_of_range")

        # Invalid self_evaluation values (int 0/1, string, list)
        for idx, bad_se in enumerate((0, 1, "true", "false", "correct", [])):
            resp = self.client.post(
                "/api/exam-bank/attempts",
                json={
                    "session_id": sid,
                    "question_id": q_single["id"],
                    "answer": "B",
                    "self_evaluation": bad_se,
                    "idempotency_key": f"bad-se-{idx}",
                },
            )
            self.assertEqual(resp.status_code, 400, (bad_se, resp.get_json()))
            self.assertEqual(resp.get_json()["code"], "self_evaluation_invalid")

        # Invalid error_reason (too long, control chars, non-string)
        for idx, bad_reason in enumerate(("a" * 501, "bad\x00text", 123)):
            resp = self.client.post(
                "/api/exam-bank/attempts",
                json={
                    "session_id": sid,
                    "question_id": q_single["id"],
                    "answer": "B",
                    "error_reason": bad_reason,
                    "idempotency_key": f"bad-reason-{idx}",
                },
            )
            self.assertEqual(resp.status_code, 400, resp.get_json())
            self.assertIn(
                resp.get_json()["code"],
                ("error_reason_invalid", "error_reason_too_long"),
            )

        # Forged score/grading/confirmed fields rejected with zero writes
        for forged_field, forged_val in (
            ("score", 1.0),
            ("is_correct", 1),
            ("grading_status", "graded"),
            ("contribution_status", "confirmed"),
            ("confirmed", True),
            ("hint_state", "independent"),
        ):
            resp = self.client.post(
                "/api/exam-bank/attempts",
                json={
                    "session_id": sid,
                    "question_id": q_single["id"],
                    "answer": "A",
                    forged_field: forged_val,
                    "idempotency_key": f"forged-{forged_field}",
                },
            )
            self.assertEqual(resp.status_code, 400, (forged_field, resp.get_json()))

        # Valid boundary values: confidence=0, confidence=1, self_evaluation=False, max 500 chars
        max_reason = "r" * 500
        ok0 = self.client.post(
            "/api/exam-bank/attempts",
            json={
                "session_id": sid,
                "question_id": q_single["id"],
                "answer": "A",  # wrong; self_report MUST NOT alter grading/score
                "confidence": 0,
                "self_evaluation": True,
                "error_reason": max_reason,
                "idempotency_key": "ok-bound-0",
            },
        )
        self.assertEqual(ok0.status_code, 201, ok0.get_json())
        att0 = ok0.get_json()["attempt"]
        self.assertEqual(att0["effective_grading_status"], "graded")
        self.assertEqual(att0["effective_is_correct"], 0)
        self.assertEqual(att0["effective_score"], 0.0)
        self.assertEqual(att0["confidence"], 0.0)
        self.assertIs(att0["self_evaluation"], True)
        self.assertEqual(att0["error_reason"], max_reason)

        ok1 = self.client.post(
            "/api/exam-bank/attempts",
            json={
                "session_id": sid,
                "question_id": q_single["id"],
                "answer": "B",  # right; self_evaluation=False MUST NOT alter grading/score
                "confidence": 1,
                "self_evaluation": False,
                "error_reason": "   ",  # whitespace normalized to None
                "idempotency_key": "ok-bound-1",
            },
        )
        self.assertEqual(ok1.status_code, 201, ok1.get_json())
        att1 = ok1.get_json()["attempt"]
        self.assertEqual(att1["effective_is_correct"], 1)
        self.assertEqual(att1["effective_score"], 1.0)
        self.assertEqual(att1["confidence"], 1.0)
        self.assertIs(att1["self_evaluation"], False)
        self.assertIsNone(att1["error_reason"])

        # M03 records remain self_reported and carry metadata
        m03_1 = self.client.get(f"/api/records/{att1['m03_record_id']}").get_json()
        self.assertEqual(m03_1["contribution_status"], "self_reported")
        self.assertEqual(m03_1["payload"]["confidence"], 1.0)
        self.assertIs(m03_1["payload"]["self_evaluation"], False)
        self.assertIsNone(m03_1["payload"]["error_reason"])

    def test_null_vs_zero_vs_false_idempotency_and_correction_provenance(self):
        sess = self._import_and_start_ch1()
        sid = sess["session_id"]
        q_single = next(
            q for q in sess["questions"] if q["question_key"] == "synthetic.math:q-single-1"
        )

        # Submit with explicit 0 and False
        r1 = self.client.post(
            "/api/exam-bank/attempts",
            json={
                "session_id": sid,
                "question_id": q_single["id"],
                "answer": "A",
                "confidence": 0,
                "self_evaluation": False,
                "error_reason": "misread <tag>",
                "idempotency_key": "meta-idem-1",
                "event_id": "ev-meta-1",
            },
        )
        self.assertEqual(r1.status_code, 201, r1.get_json())
        att_id = r1.get_json()["attempt"]["attempt_id"]

        # Replay with 0.0 (equivalent normalized float) -> 200 duplicate
        r_dup = self.client.post(
            "/api/exam-bank/attempts",
            json={
                "session_id": sid,
                "question_id": q_single["id"],
                "answer": "A",
                "confidence": 0.0,
                "self_evaluation": False,
                "error_reason": " misread <tag> ",
                "idempotency_key": "meta-idem-1",
            },
        )
        self.assertEqual(r_dup.status_code, 200)
        self.assertTrue(r_dup.get_json()["duplicate"])

        # Replay omitting confidence (None != 0.0) -> 409 conflict
        r_conflict_conf = self.client.post(
            "/api/exam-bank/attempts",
            json={
                "session_id": sid,
                "question_id": q_single["id"],
                "answer": "A",
                "self_evaluation": False,
                "error_reason": "misread <tag>",
                "idempotency_key": "meta-idem-1",
            },
        )
        self.assertEqual(r_conflict_conf.status_code, 409)
        self.assertEqual(r_conflict_conf.get_json()["code"], "idempotency_conflict")

        # Replay omitting self_evaluation (None != False) -> 409 conflict
        r_conflict_se = self.client.post(
            "/api/exam-bank/attempts",
            json={
                "session_id": sid,
                "question_id": q_single["id"],
                "answer": "A",
                "confidence": 0,
                "error_reason": "misread <tag>",
                "idempotency_key": "meta-idem-1",
            },
        )
        self.assertEqual(r_conflict_se.status_code, 409)

        # GET attempt & GET session preserve 0.0, False, exact error_reason
        att_get = self.client.get(f"/api/exam-bank/attempts/{att_id}").get_json()
        self.assertEqual(att_get["confidence"], 0.0)
        self.assertIs(att_get["self_evaluation"], False)
        self.assertEqual(att_get["error_reason"], "misread <tag>")

        # Correction appends original_attempt_metadata provenance without altering original
        corr = self.client.post(
            "/api/exam-bank/events/correct",
            json={
                "correction_of_event_id": "ev-meta-1",
                "event_id": "ev-meta-corr-1",
                "correction_reason": "override to correct",
                "corrected_grading_status": "graded",
                "corrected_is_correct": 1,
            },
        )
        self.assertEqual(corr.status_code, 201, corr.get_json())
        corr_att = corr.get_json()["attempt"]
        self.assertEqual(corr_att["confidence"], 0.0)
        self.assertIs(corr_att["self_evaluation"], False)
        self.assertEqual(corr_att["error_reason"], "misread <tag>")
        self.assertEqual(
            corr_att["corrections"][0]["original_attempt_metadata"],
            {
                "confidence": 0.0,
                "self_evaluation": False,
                "error_reason": "misread <tag>",
            },
        )
        m03_corr_id = corr.get_json()["m03_record_id"]
        m03_corr = self.client.get(f"/api/records/{m03_corr_id}").get_json()
        self.assertEqual(
            m03_corr["payload"]["original_attempt_metadata"],
            {
                "confidence": 0.0,
                "self_evaluation": False,
                "error_reason": "misread <tag>",
            },
        )
        self.assertEqual(m03_corr["contribution_status"], "self_reported")

    def test_legacy_migration_and_safe_legacy_hash_replay(self):
        # Build a pre-metadata legacy SQLite schema lacking the 3 columns
        legacy_db = self.root / "data" / "legacy_exam.sqlite3"
        conn = sqlite3.connect(legacy_db)
        conn.row_factory = sqlite3.Row
        try:
            ensure_all(conn)
            conn.executescript(
                """
                DROP TRIGGER IF EXISTS trg_exam_attempts_no_update;
                DROP TRIGGER IF EXISTS trg_exam_attempts_no_delete;
                CREATE TABLE exam_attempts_old (
                    attempt_id TEXT PRIMARY KEY,
                    session_id TEXT,
                    question_id INTEGER NOT NULL,
                    question_key TEXT NOT NULL,
                    question_version INTEGER NOT NULL,
                    submitted_answer_json TEXT NOT NULL,
                    grading_status TEXT NOT NULL,
                    is_correct INTEGER,
                    score REAL,
                    hint_state_snapshot TEXT NOT NULL,
                    session_trust_snapshot TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    payload_hash TEXT NOT NULL,
                    m03_record_id INTEGER,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                DROP TABLE exam_attempts;
                ALTER TABLE exam_attempts_old RENAME TO exam_attempts;
                """
            )
            conn.commit()
            # Idempotent migration adds nullable columns twice cleanly
            ensure_all(conn)
            ensure_all(conn)
            cols = {
                r[1] for r in conn.execute("PRAGMA table_info(exam_attempts)").fetchall()
            }
            self.assertTrue({"confidence", "self_evaluation", "error_reason"}.issubset(cols))
        finally:
            conn.close()

        legacy_cfg = _make_cfg(self.root, legacy_db)
        legacy_app = create_app(legacy_cfg)
        legacy_client = legacy_app.test_client()
        legacy_client.post("/api/exam-bank/import", json={"items": _synthetic_batch()})
        q_list = legacy_client.get("/api/exam-bank/questions").get_json()["items"]
        q_single = next(q for q in q_list if q["question_key"] == "synthetic.math:q-single-1")

        # Insert an old-hash attempt directly with NULL metadata
        old_hash = exam_bank_service._sha256_json(
            {"session_id": None, "question_id": q_single["id"], "answer": "B"}
        )
        conn = sqlite3.connect(legacy_db)
        try:
            conn.execute(
                """
                INSERT INTO exam_attempts (
                    attempt_id, session_id, question_id, question_key, question_version,
                    submitted_answer_json, grading_status, is_correct, score,
                    hint_state_snapshot, session_trust_snapshot, idempotency_key,
                    payload_hash, m03_record_id
                ) VALUES (?, NULL, ?, ?, 1, '"B"', 'graded', 1, 1.0, 'unknown', 'missing', 'legacy-k1', ?, NULL)
                """,
                ("legacy-att-1", q_single["id"], q_single["question_key"], old_hash),
            )
            conn.execute(
                """
                INSERT INTO exam_bank_events (
                    event_id, event_type, attempt_id, session_id, correction_of_event_id,
                    m03_record_id, payload_hash, payload_json
                ) VALUES ('legacy-ev-1', 'attempt_submitted', 'legacy-att-1', NULL, NULL, NULL, ?, '{}')
                """,
                (old_hash,),
            )
            conn.commit()
        finally:
            conn.close()

        # Legacy replay with ALL metadata omitted -> 200 duplicate
        replay_ok = legacy_client.post(
            "/api/exam-bank/attempts",
            json={
                "question_id": q_single["id"],
                "answer": "B",
                "idempotency_key": "legacy-k1",
            },
        )
        self.assertEqual(replay_ok.status_code, 200, replay_ok.get_json())
        self.assertTrue(replay_ok.get_json()["duplicate"])
        self.assertIsNone(replay_ok.get_json()["attempt"]["confidence"])
        self.assertIsNone(replay_ok.get_json()["attempt"]["self_evaluation"])
        self.assertIsNone(replay_ok.get_json()["attempt"]["error_reason"])

        # Legacy replay adding confidence=0, self_evaluation=False, or error_reason -> 409
        for extra in (
            {"confidence": 0},
            {"self_evaluation": False},
            {"error_reason": "late note"},
        ):
            conflict = legacy_client.post(
                "/api/exam-bank/attempts",
                json={
                    "question_id": q_single["id"],
                    "answer": "B",
                    "idempotency_key": "legacy-k1",
                    **extra,
                },
            )
            self.assertEqual(conflict.status_code, 409, (extra, conflict.get_json()))
            self.assertEqual(conflict.get_json()["code"], "idempotency_conflict")

    def test_subjective_unscored_and_atomic_rollback_with_metadata(self):
        self.client.post("/api/exam-bank/import", json={"items": _synthetic_batch()})
        ch2 = self.client.post(
            "/api/exam-bank/sessions",
            json={"mode": "chapter", "chapter": "Ch2", "count": 10},
        ).get_json()
        q_short = next(
            q for q in ch2["questions"] if q["question_key"] == "synthetic.math:q-short-1"
        )

        # Rollback when insert_event crashes after M03 append + attempt insert
        with self.app.app_context():
            with mock.patch.object(
                exam_bank_repo,
                "insert_event",
                side_effect=RuntimeError("simulated event crash"),
            ):
                with self.assertRaises(RuntimeError):
                    exam_bank_service.submit_attempt_action(
                        {
                            "session_id": ch2["session_id"],
                            "question_id": q_short["id"],
                            "answer": "draft",
                            "confidence": 0.25,
                            "self_evaluation": False,
                            "error_reason": "unsure",
                            "idempotency_key": "meta-rb-1",
                        }
                    )

        conn = sqlite3.connect(self.db_path)
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM exam_attempts").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM exam_bank_events").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM records").fetchone()[0], 0)
        finally:
            conn.close()

        # Subjective submission with metadata remains pending_review / unscored
        sub = self.client.post(
            "/api/exam-bank/attempts",
            json={
                "session_id": ch2["session_id"],
                "question_id": q_short["id"],
                "answer": "Monotonic preserves order.",
                "confidence": 0.0,
                "self_evaluation": False,
                "error_reason": "forgot proof",
                "idempotency_key": "meta-subj-1",
            },
        )
        self.assertEqual(sub.status_code, 201, sub.get_json())
        att = sub.get_json()["attempt"]
        self.assertEqual(att["effective_grading_status"], "pending_review")
        self.assertIsNone(att["effective_is_correct"])
        self.assertIsNone(att["effective_score"])
        self.assertEqual(att["confidence"], 0.0)
        self.assertIs(att["self_evaluation"], False)
        self.assertEqual(att["error_reason"], "forgot proof")

    def test_both_entry_points_return_consistent_metadata(self):
        with TemporaryDirectory(prefix="lt_exam_meta_parity_") as tmp:
            root = materialize(Path(tmp) / "sandbox", available_port())
            seed(root)
            probe_code = """
import json, runpy, sys
from pathlib import Path
from flask import Flask
Flask.run = lambda self, *args, **kwargs: None
root = Path(__file__).resolve().parent
sys.path.insert(0, str(root))
from server.app import create_app

f_app = create_app()
f_cli = f_app.test_client()
l_ns = runpy.run_path(str(root / "server" / "backend_api.py"), run_name="meta_parity_probe")
l_cli = l_ns["app"].test_client()

item = {
    "namespace": "synthetic.parity",
    "external_id": "p-1",
    "version": 1,
    "chapter": "P1",
    "question_type": "single",
    "stem": "Parity 1+1=?",
    "options": [{"key": "A", "text": "2"}, {"key": "B", "text": "3"}],
    "reference_answer": "A",
    "provenance": {"source_type": "local_synthetic", "source_ref": "syn://p1"},
    "rights_status": "self_authored",
}
imp = f_cli.post("/api/exam-bank/import", json={"items": [item]}).get_json()
qid = imp["items"][0]["id"]
sub = f_cli.post("/api/exam-bank/attempts", json={
    "question_id": qid,
    "answer": "B",
    "confidence": 0,
    "self_evaluation": False,
    "error_reason": "parity <check>",
    "idempotency_key": "parity-meta-1",
}).get_json()
aid = sub["attempt"]["attempt_id"]
f_get = f_cli.get(f"/api/exam-bank/attempts/{aid}").get_json()
l_get = l_cli.get(f"/api/exam-bank/attempts/{aid}").get_json()
print("META_PARITY=" + json.dumps({
    "factory": {k: f_get[k] for k in ("confidence", "self_evaluation", "error_reason", "effective_is_correct", "effective_score", "hint_state_snapshot")},
    "legacy": {k: l_get[k] for k in ("confidence", "self_evaluation", "error_reason", "effective_is_correct", "effective_score", "hint_state_snapshot")},
}))
"""
            probe_path = root / "_exam_meta_parity_probe.py"
            probe_path.write_text(probe_code, encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-I", str(probe_path)],
                cwd=root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=60,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("META_PARITY=")]
            self.assertEqual(len(lines), 1, proc.stdout)
            snap = json.loads(lines[0][len("META_PARITY="):])
            self.assertEqual(snap["factory"], snap["legacy"])
            self.assertEqual(snap["factory"]["confidence"], 0.0)
            self.assertIs(snap["factory"]["self_evaluation"], False)
            self.assertEqual(snap["factory"]["error_reason"], "parity <check>")


if __name__ == "__main__":
    unittest.main()
