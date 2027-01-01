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


if __name__ == "__main__":
    unittest.main()
