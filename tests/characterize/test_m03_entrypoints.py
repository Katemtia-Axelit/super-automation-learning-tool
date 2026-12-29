"""M03 & #95 entrypoint parity, blueprint registry, Agent context, and thin Litorbit tests.

All tests run in isolated synthetic sandboxes / TemporaryDirectory; never read or
write production DB, config/config.json, or src/notes/**.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

SOURCE_ROOT = _HERE.parents[1]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from sandbox_env import available_port, materialize, seed  # noqa: E402
from server import blueprints as bp_pkg  # noqa: E402
from server.app import create_app  # noqa: E402
from server.app.app_factory import REGISTERED_BLUEPRINTS  # noqa: E402

_PARITY_SCANNER = r'''
import json, re, runpy, sys
from pathlib import Path

from flask import Flask
Flask.run = lambda self, *args, **kwargs: None

root = Path(__file__).resolve().parent
sys.path.insert(0, str(root))
mode = sys.argv[1]

if mode == "legacy_module":
    app = runpy.run_path(
        str(root / "server" / "backend_api.py"), run_name="__main__"
    )["app"]
else:
    from server.app import create_app
    app = create_app()

routes = sorted({
    (r.rule, m)
    for r in app.url_map.iter_rules()
    for m in r.methods
    if m not in {"HEAD", "OPTIONS"}
})

client = app.test_client()
seq = []

def hit(method, path, body=None):
    if method == "GET":
        resp = client.get(path)
    else:
        resp = client.post(path, json=body)
    seq.append([method, path, resp.status_code, resp.get_json(silent=True)])

# Seed & exercise M03 + #95 + Litorbit + Agent context identically
hit("POST", "/api/tasks", {"name": "parity-prereq", "estimated_time": 10})
hit("POST", "/api/tasks", {"name": "parity-child", "prerequisite_ids": [5]})
hit("POST", "/api/tasks/5/archive", {"reason": "parity-done"})
hit("GET", "/api/tasks/archived")
hit("GET", "/api/tasks/6")
hit("POST", "/api/records", {
    "record_date": "2026-12-29",
    "record_type": "goal_contribution",
    "contribution_status": "planned",
    "subject_key": "eng",
    "numeric_value": 12,
    "unit": "min",
    "provenance_source": "user_ui",
    "provenance_actor": "tester",
})
hit("POST", "/api/records/1/correct", {
    "numeric_value": 18,
    "contribution_status": "confirmed",
    "correction_reason": "unbacked confirmed must fail",
    "provenance_source": "litorbit",
    "provenance_actor": "cli",
})
hit("POST", "/api/records/1/correct", {
    "numeric_value": 18,
    "contribution_status": "self_reported",
    "correction_reason": "self reported log",
    "provenance_source": "litorbit",
    "provenance_actor": "cli",
})
hit("GET", "/api/records/1/chain")
hit("GET", "/api/records/daily?date=2026-12-29")
hit("GET", "/api/records/range?start_date=2026-12-28&end_date=2026-12-30")
hit("GET", "/api/records/reads/schedule-course?date=2026-12-29")
hit("GET", "/api/records/reads/sleep?date=2026-12-29")
hit("GET", "/api/records/reads/water-activity?date=2026-12-29")
hit("GET", "/api/records/reads/behavior?date=2026-12-29")
hit("GET", "/api/records/reads/goal-contributions?date=2026-12-29")
hit("GET", "/api/agent/context?date=2026-12-29")
hit("GET", "/api/agent/litorbit/read?scope=daily&date=2026-12-29")
hit("POST", "/api/agent/litorbit/command", {
    "command": "append_record",
    "actor": "litorbit_user",
    "args": {
        "record_date": "2026-12-29",
        "record_type": "water",
        "contribution_status": "confirmed",
        "numeric_value": 300,
        "unit": "ml",
    },
})
hit("POST", "/api/agent/litorbit/command", {"command": "save_note", "args": {}})

_STAMP = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(\.\d+)?")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_HEX32 = re.compile(r"^[0-9a-f]{32}$")

def norm(val):
    if isinstance(val, dict):
        return {k: norm(v) for k, v in val.items()}
    if isinstance(val, list):
        return [norm(v) for v in val]
    if isinstance(val, str):
        if _HEX32.match(val):
            return "<UID>"
        return _DATE.sub("<DATE>", _STAMP.sub("<TS>", val))
    return val

print("PARITY_JSON=" + json.dumps(
    {"routes": routes, "seq": norm(seq)}, ensure_ascii=False, sort_keys=True
))
'''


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


class M03BlueprintAndAgentTests(unittest.TestCase):
    """Blueprint registry, Agent M03 context, and thin Litorbit commands/reads."""

    def test_records_bp_registered_and_aligned(self):
        self.assertIn("records_bp", bp_pkg.__all__)
        self.assertEqual(bp_pkg._STUB_BP_MODULES, set())
        inst = bp_pkg.blueprint("records_bp")
        self.assertEqual(inst.name, "records")
        self.assertIn(id(inst), {id(bp) for bp in REGISTERED_BLUEPRINTS})

    def test_agent_context_and_thin_litorbit_commands_reads(self):
        with TemporaryDirectory(prefix="lt_m03_agent_") as tmp:
            root = Path(tmp)
            (root / "data").mkdir(parents=True, exist_ok=True)
            db_path = root / "data" / "synthetic_agent.sqlite3"
            app = create_app(_make_cfg(root, db_path))
            client = app.test_client()

            t_active = client.post(
                "/api/tasks", json={"name": "ACTIVE_CTX_TASK"}
            ).get_json()["id"]
            t_arch = client.post(
                "/api/tasks", json={"name": "ARCHIVED_CTX_TASK"}
            ).get_json()["id"]

            # Archive via Litorbit thin command
            cmd_arch = client.post(
                "/api/agent/litorbit/command",
                json={"command": "archive_task", "args": {"task_id": t_arch, "reason": "done"}},
            )
            self.assertEqual(cmd_arch.status_code, 200, cmd_arch.get_json())

            # Append & correct record via Litorbit thin commands
            cmd_add = client.post(
                "/api/records/litorbit/command",
                json={
                    "command": "append_record",
                    "actor": "litorbit_cli",
                    "args": {
                        "record_date": "2026-12-29",
                        "record_type": "water",
                        "contribution_status": "self_reported",
                        "numeric_value": 250,
                        "unit": "ml",
                    },
                },
            )
            self.assertEqual(cmd_add.status_code, 201, cmd_add.get_json())
            rid = cmd_add.get_json()["result"]["id"]

            cmd_cor = client.post(
                "/api/agent/litorbit/command",
                json={
                    "command": "correct_record",
                    "actor": "litorbit_cli",
                    "args": {
                        "record_id": rid,
                        "numeric_value": 350,
                        "contribution_status": "confirmed",
                        "correction_reason": "synced cup size",
                    },
                },
            )
            self.assertEqual(cmd_cor.status_code, 201, cmd_cor.get_json())

            # Forbidden vault write via Litorbit must return 403 and write nothing
            forbid = client.post(
                "/api/agent/litorbit/command",
                json={"command": "save_note", "args": {"path": "x.md", "content": "bad"}},
            )
            self.assertEqual(forbid.status_code, 403)
            self.assertEqual(list((root / "vault").iterdir()), [])

            # Existing Agent context excludes archived task and includes M03 summary
            ctx = client.get("/api/agent/context?date=2026-12-29")
            self.assertEqual(ctx.status_code, 200, ctx.get_json())
            ctx_body = ctx.get_json()
            self.assertIn("ACTIVE_CTX_TASK", ctx_body["task_context"])
            self.assertNotIn("ARCHIVED_CTX_TASK", ctx_body["task_context"])
            self.assertEqual(
                ctx_body["m03"]["water_activity"]["water"]["totals_by_status"]["confirmed"],
                350.0,
            )
            serialized = json.dumps(ctx_body, ensure_ascii=False)
            self.assertNotIn(str(root), serialized)
            self.assertIn(f"ID={t_active}", ctx_body["task_context"])

            # Litorbit thin reads return matching domain views on both endpoints
            r_agent = client.get(
                "/api/agent/litorbit/read?scope=water_activity&date=2026-12-29"
            )
            r_rec = client.get(
                "/api/records/litorbit/read?scope=water_activity&date=2026-12-29"
            )
            self.assertEqual(r_agent.status_code, 200)
            self.assertEqual(r_agent.get_json(), r_rec.get_json())


class M03EntrypointParityTests(unittest.TestCase):
    """Factory (create_app) vs Legacy (server/backend_api.py) route & behavior parity."""

    def test_factory_and_legacy_have_identical_m03_routes_and_behavior(self):
        env = {
            k: v
            for k, v in os.environ.items()
            if (
                "API_KEY" not in k.upper()
                and "TOKEN" not in k.upper()
                and "SECRET" not in k.upper()
                and k.upper() not in ("PYTHONPATH", "PYTHONHOME")
            )
        }
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"

        snapshots = {}
        for mode in ("factory", "legacy_module"):
            with TemporaryDirectory(prefix=f"lt_m03_parity_{mode}_") as tmp:
                root = materialize(Path(tmp) / "sandbox", available_port())
                seed(root)
                scanner = root / "_m03_parity_scanner.py"
                scanner.write_text(_PARITY_SCANNER, encoding="utf-8")
                proc = subprocess.run(
                    [sys.executable, "-I", str(scanner), mode],
                    cwd=root,
                    env=env,
                    capture_output=True,
                    timeout=120,
                )
                self.assertEqual(
                    proc.returncode,
                    0,
                    f"{mode} failed: {proc.stderr.decode('utf-8', 'replace')[-2000:]}",
                )
                stdout = proc.stdout.decode("utf-8", "replace")
                lines = [
                    ln for ln in stdout.splitlines() if ln.startswith("PARITY_JSON=")
                ]
                self.assertEqual(len(lines), 1, stdout[-2000:])
                snapshots[mode] = json.loads(lines[0][len("PARITY_JSON="):])

        self.assertEqual(
            snapshots["factory"]["routes"],
            snapshots["legacy_module"]["routes"],
        )
        self.assertIn(["/api/records/daily", "GET"], snapshots["factory"]["routes"])
        self.assertIn(
            ["/api/tasks/<int:task_id>/archive", "POST"],
            snapshots["factory"]["routes"],
        )
        self.assertIn(["/api/agent/context", "GET"], snapshots["factory"]["routes"])
        self.assertEqual(
            snapshots["factory"]["seq"],
            snapshots["legacy_module"]["seq"],
        )


if __name__ == "__main__":
    unittest.main()
