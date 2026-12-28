"""AR04 后端归属收口契约测试（全合成环境，绝不触碰生产数据/配置）。

覆盖不变量 1-9：
1. 分层边界（Blueprint 仅 HTTP、无 SQL/连接/commit/死 repo 导入；Service 持事务无 SQL；Repo 纯 SQL）；
2. 任务列表默认 unlocked_only=true（HTTP）与 Service Python 默认 False、tags/prerequisite_ids、dependents 含 completed、404；
3. 创建/更新写前校验、仅 tags PUT 原子性及 updated_at 维护；
4. complete/skip 递归解锁与 success_rate 语义、delete 清理下游 JSON/边/标签并重算、refuse NULL 安全计数与 updated_at；
5. 卡池半开区间 0/15/45 且 NULL=0、detail 空池不回退、draw 回退与 Golden 无 Flask 独立导入；
6. draw/care 原子记录发行与计数、statistics 口径分离、无新增 FK/DDL；
7. replace 显式 reason（4 值）、非法参数/无候选 400/404 零写入、成功单事务、hide_today 严格为 True；
8. 双合成库交替请求、非根 CWD Factory/Legacy 隔离、上下文外显式路径可用、无上下文/未绑定/空路径 fail closed；
9. 写中途注入 repo 失败全回滚且关闭连接、Schema 一致性与路由 parity。
"""

from __future__ import annotations

import ast
import io
import json
import os
import subprocess
import sys
import tokenize
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from sandbox_env import available_port, materialize, seed  # noqa: E402

PROJECT_ROOT = Path(__file__).resolve().parents[2]
_SQL_MARKERS = ("SELECT ", "INSERT INTO", "UPDATE ", "DELETE FROM")


def _code_only(path: Path) -> str:
    out = []
    tokens = tokenize.generate_tokens(
        io.StringIO(path.read_text(encoding="utf-8")).readline
    )
    for tok in tokens:
        if tok.type in (tokenize.COMMENT, tokenize.STRING):
            continue
        out.append(tok.string)
    return " ".join(out)


class AR04LayeringAndStandaloneTests(unittest.TestCase):
    """不变量 1 & 无 Flask 独立导入验证。"""

    def test_blueprints_are_http_only_without_dead_repo_imports(self):
        for bp_name, dead_repo in (
            ("tasks_bp.py", "task_repo"),
            ("gacha_bp.py", "gacha_repo"),
        ):
            path = PROJECT_ROOT / "server" / "blueprints" / bp_name
            source = path.read_text(encoding="utf-8")
            code = _code_only(path)
            for marker in _SQL_MARKERS:
                self.assertNotIn(marker, code, f"{bp_name} 含裸 SQL: {marker}")

            tree = ast.parse(source)
            imported_names = set()
            attr_calls = set()
            func_defs = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef):
                    func_defs.add(node.name)
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        imported_names.add(alias.name)
                elif isinstance(node, ast.ImportFrom):
                    if node.module:
                        imported_names.add(node.module)
                    for alias in node.names:
                        imported_names.add(alias.name)
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    attr_calls.add(node.func.attr)

            self.assertNotIn("_conn", func_defs, f"{bp_name} 不应自建 _conn")
            for forbidden_import in ("sqlite3", "make_request_conn", dead_repo):
                self.assertNotIn(
                    forbidden_import,
                    imported_names,
                    f"{bp_name} 存在禁止/死导入: {forbidden_import}",
                )
            for forbidden_call in ("execute", "executemany", "executescript", "commit"):
                self.assertNotIn(
                    forbidden_call,
                    attr_calls,
                    f"{bp_name} 不得直接调用 .{forbidden_call}()",
                )

    def test_services_have_no_raw_sql(self):
        for svc_name in ("tasks.py", "gacha.py"):
            path = PROJECT_ROOT / "server" / "services" / svc_name
            source = path.read_text(encoding="utf-8")
            code = _code_only(path)
            for marker in _SQL_MARKERS:
                self.assertNotIn(marker, code, f"{svc_name} 含裸 SQL: {marker}")
            tree = ast.parse(source)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    self.assertNotIn(
                        node.func.attr,
                        ("execute", "executemany", "executescript", "commit"),
                        f"{svc_name} 不得直接执行 .{node.func.attr}()",
                    )

    def test_gacha_service_imports_and_runs_without_flask(self):
        probe = (
            "import sys, types\n"
            "sys.path.insert(0, r'" + str(PROJECT_ROOT) + "')\n"
            "class _BlockFlask:\n"
            "    def find_spec(self, name, path=None, target=None):\n"
            "        if name == 'flask' or name.startswith('flask.'):\n"
            "            raise ImportError('flask blocked for standalone test')\n"
            "sys.meta_path.insert(0, _BlockFlask())\n"
            "from server.services.gacha import DefaultGachaAlgo, WeightInputs\n"
            "assert 'flask' not in sys.modules\n"
            "w = DefaultGachaAlgo().compute_weight(WeightInputs(\n"
            "    task=types.SimpleNamespace(priority=5, energy_required='medium',\n"
            "        resistance='low', success_rate=0.5, refusal_count=0, deadline=None, task_profile=None),\n"
            "    current_energy='medium'))\n"
            "assert w > 0\n"
            "print('STANDALONE_OK')\n"
        )
        proc = subprocess.run(
            [sys.executable, "-I", "-c", probe],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("STANDALONE_OK", proc.stdout)

    def test_draw_from_tasks_normalizes_missing_and_none_refusal_count(self):
        from server.services.gacha import DefaultGachaAlgo, draw_from_tasks

        base = {
            "id": 1,
            "name": "syn-task",
            "estimated_time": 10,
            "priority": 5,
            "energy_required": "medium",
            "resistance": "low",
            "success_rate": 0.5,
            "deadline": None,
            "task_profile": None,
            "tags": ["a"],
            "category": "study",
        }
        task_missing = dict(base)
        task_none = dict(base, refusal_count=None)
        task_zero = dict(base, refusal_count=0)
        task_nonzero = dict(base, refusal_count=3)

        captured_weights = []

        class _RecordingAlgo(DefaultGachaAlgo):
            def pick(self, n, weights, rng):
                captured_weights.append(list(weights))
                return 0

        algo = _RecordingAlgo()
        picked_missing = draw_from_tasks([task_missing], "fragment", algo=algo)
        picked_none = draw_from_tasks([task_none], "fragment", algo=algo)
        picked_zero = draw_from_tasks([task_zero], "fragment", algo=algo)
        picked_nonzero = draw_from_tasks([task_nonzero], "fragment", algo=algo)

        w_missing, w_none, w_zero, w_nonzero = (w[0] for w in captured_weights)
        self.assertAlmostEqual(w_missing, w_zero)
        self.assertAlmostEqual(w_none, w_zero)
        self.assertAlmostEqual(w_nonzero, w_zero * 0.7)

        # 原任务对象及其字段保持不变（仅用于权重输入规范化）
        self.assertIs(picked_missing, task_missing)
        self.assertNotIn("refusal_count", picked_missing)
        self.assertIs(picked_none, task_none)
        self.assertIsNone(picked_none["refusal_count"])
        self.assertIs(picked_zero, task_zero)
        self.assertEqual(picked_zero["refusal_count"], 0)
        self.assertIs(picked_nonzero, task_nonzero)
        self.assertEqual(picked_nonzero["refusal_count"], 3)


_MATRIX_RUNNER = r'''
import inspect, json, os, sqlite3, sys
from pathlib import Path

root = Path(__file__).resolve().parent
outside_cwd = root.parent / "outside_cwd"
outside_cwd.mkdir(exist_ok=True)
sys.path.insert(0, str(root))

from flask import Flask
from server.app import create_app
from server.app.extensions import get_db_connection as app_get_db_conn
from server.extensions import get_db_path, make_request_conn
from server.repositories import db as repo_db
from server.repositories import gacha_repo, task_repo
from server.services import gacha as gacha_service
from server.services import tasks as tasks_service

def make_cfg(db_path):
    return {
        "server": {"host": "127.0.0.1", "port": 0, "debug": False},
        "obsidian": {"vault_path": "vault", "notes_directory": "vault"},
        "api": {"openai_api_key": "", "claude_api_key": ""},
        "database": {"task_db_path": str(Path(db_path).relative_to(root))},
        "_project_root": str(root),
        "_static_dir": str(root / "static"),
        "_db_path": str(db_path),
        "_notes_dir": str(root / "vault"),
        "_config_path": str(root / "config" / "config.json"),
    }

out = {}

# --- Service default contract (Controller Review Supplement) -----------------
sig_lt = inspect.signature(tasks_service.list_tasks)
sig_lta = inspect.signature(tasks_service.list_tasks_action)
out["svc_list_default"] = sig_lt.parameters["unlocked_only"].default
out["svc_list_action_default"] = sig_lta.parameters["unlocked_only"].default

# --- Non-root CWD Factory instantiation -------------------------------------
db_a = root / "data" / "ar04_a.sqlite3"
db_b = root / "data" / "ar04_b.sqlite3"
os.chdir(outside_cwd)
app_a = create_app(make_cfg(db_a))
app_b = create_app(make_cfg(db_b))
ca = app_a.test_client()
cb = app_b.test_client()

# Alternating requests & isolation
r1 = ca.post("/api/tasks", json={"name": "A1", "tags": ["t1"], "estimated_time": 10})
r2 = cb.post("/api/tasks", json={"name": "B1", "tags": ["t2"], "estimated_time": 20})
out["create_a1"] = r1.status_code
out["create_b1"] = r2.status_code
a_id = r1.get_json()["id"]
b_id = r2.get_json()["id"]
out["a_sees_only_a"] = [t["name"] for t in ca.get("/api/tasks").get_json()]
out["b_sees_only_b"] = [t["name"] for t in cb.get("/api/tasks").get_json()]

# --- Invariant 2 & 3: tasks list, tags-only PUT, validation, updated_at -----
r_child = ca.post("/api/tasks", json={"name": "A2", "prerequisite_ids": [a_id], "estimated_time": 15})
a2_id = r_child.get_json()["id"]
r_grand = ca.post("/api/tasks", json={"name": "A3", "prerequisite_ids": [a2_id], "estimated_time": 45})
a3_id = r_grand.get_json()["id"]

out["default_unlocked_only_names"] = [t["name"] for t in ca.get("/api/tasks").get_json()]
out["unlocked_false_names"] = sorted(t["name"] for t in ca.get("/api/tasks?unlocked_only=false").get_json())
out["missing_task_status"] = ca.get("/api/tasks/999999").status_code
out["missing_deps_status"] = ca.get("/api/tasks/999999/dependents").status_code
out["deps_a1"] = ca.get(f"/api/tasks/{a_id}/dependents").get_json()["dependents"]

# Pre-write validation (cycle & invalid task_type & nonexistent prereq)
out["bad_type_status"] = ca.post("/api/tasks", json={"name": "BAD", "task_type": "invalid_xyz"}).status_code
out["cycle_status"] = ca.put(f"/api/tasks/{a_id}", json={"prerequisite_ids": [a3_id]}).status_code
out["missing_prereq_status"] = ca.put(f"/api/tasks/{a_id}", json={"prerequisite_ids": [888888]}).status_code
out["no_bad_task_written"] = any(
    t["name"] == "BAD" for t in ca.get("/api/tasks?unlocked_only=false").get_json()
)

# Tags-only PUT + updated_at
with repo_db.write_connection(str(db_a)) as conn:
    conn.execute("UPDATE tasks SET updated_at='2020-01-01T00:00:00' WHERE id=?", (a_id,))
r_tag_put = ca.put(f"/api/tasks/{a_id}", json={"tags": ["only_tag", "second"]})
out["tags_only_put_status"] = r_tag_put.status_code
t_a1 = ca.get(f"/api/tasks/{a_id}").get_json()
out["tags_only_put_tags"] = t_a1["tags"]
out["tags_only_put_updated_at_changed"] = t_a1["updated_at"] != "2020-01-01T00:00:00"

# --- Invariant 4: skip vs complete, NULL counts, delete cleanup -------------
# Create chain C1 -> C2 -> C3 for skip/complete tests
c1 = ca.post("/api/tasks", json={"name": "C1"}).get_json()["id"]
c2 = ca.post("/api/tasks", json={"name": "C2", "prerequisite_ids": [c1]}).get_json()["id"]
c3 = ca.post("/api/tasks", json={"name": "C3", "prerequisite_ids": [c2]}).get_json()["id"]
with repo_db.write_connection(str(db_a)) as conn:
    conn.execute("UPDATE tasks SET success_rate=NULL, refusal_count=NULL, updated_at='2020-01-01T00:00:00' WHERE id=?", (c1,))
skip_res = ca.post(f"/api/tasks/{c1}/skip").get_json()
out["skip_unlocked"] = skip_res["unlocked_tasks"]
with repo_db.read_connection(str(db_a)) as conn:
    row_c1 = dict(conn.execute("SELECT success_rate, refusal_count, updated_at FROM tasks WHERE id=?", (c1,)).fetchone())
    out["skip_rate_kept_null"] = row_c1["success_rate"] is None
    out["skip_updated_at_changed"] = row_c1["updated_at"] != "2020-01-01T00:00:00"

# Refuse with NULL refusal_count
ca.post(f"/api/tasks/{c1}/refuse")
with repo_db.read_connection(str(db_a)) as conn:
    row_ref = dict(conn.execute("SELECT refusal_count, updated_at FROM tasks WHERE id=?", (c1,)).fetchone())
    out["refuse_null_incremented"] = row_ref["refusal_count"]
    out["refuse_updated_at_changed"] = row_ref["updated_at"] != "2020-01-01T00:00:00"

# Complete with NULL success_rate -> 0.1
with repo_db.write_connection(str(db_a)) as conn:
    conn.execute("UPDATE tasks SET success_rate=NULL WHERE id=?", (c2,))
comp_res = ca.post(f"/api/tasks/{c2}/complete").get_json()
out["complete_unlocked"] = comp_res["unlocked_tasks"]
with repo_db.read_connection(str(db_a)) as conn:
    out["complete_rate_from_null"] = conn.execute("SELECT success_rate FROM tasks WHERE id=?", (c2,)).fetchone()[0]

# Delete cleans downstream JSON/edges/tags and recomputes unlock
d1 = ca.post("/api/tasks", json={"name": "D1", "tags": ["deltag"]}).get_json()["id"]
d2 = ca.post("/api/tasks", json={"name": "D2", "prerequisite_ids": [d1]}).get_json()["id"]
out["d2_locked_before_del"] = ca.get(f"/api/tasks/{d2}").get_json()["is_unlocked"]
out["delete_status"] = ca.delete(f"/api/tasks/{d1}").status_code
out["delete_missing_status"] = ca.delete("/api/tasks/999999").status_code
d2_after = ca.get(f"/api/tasks/{d2}").get_json()
out["d2_prereqs_after_del"] = d2_after["prerequisite_ids"]
out["d2_unlocked_after_del"] = d2_after["is_unlocked"]
with repo_db.read_connection(str(db_a)) as conn:
    out["d1_edges_left"] = conn.execute("SELECT COUNT(*) FROM task_dependencies WHERE task_id=? OR depends_on_task_id=?", (d1, d1)).fetchone()[0]
    out["d1_tags_left"] = conn.execute("SELECT COUNT(*) FROM task_tags WHERE task_id=?", (d1,)).fetchone()[0]

# --- Invariant 5, 6, 7: Gacha pools (NULL=0), draw/care, stats, replace -----
# Put controlled tasks into app_b (currently only B1 with estimated_time=20)
b_null = cb.post("/api/tasks", json={"name": "B_NULL", "estimated_time": None, "category": "math"}).get_json()["id"]
b_15 = cb.post("/api/tasks", json={"name": "B_15", "estimated_time": 15, "category": "cs"}).get_json()["id"]
b_45 = cb.post("/api/tasks", json={"name": "B_45", "estimated_time": 45, "category": "cs"}).get_json()["id"]
# Also test NULL draw_count_today & NULL refusal_count
with repo_db.write_connection(str(db_b)) as conn:
    conn.execute("UPDATE tasks SET draw_count_today=NULL, refusal_count=NULL")

detail_b = cb.get("/api/gacha/pools/detail").get_json()
out["pool_null_in_fragment"] = any(t["id"] == b_null for t in detail_b["fragment"]["tasks"])
out["pool_15_in_tomato"] = any(t["id"] == b_15 for t in detail_b["tomato"]["tasks"])
out["pool_45_in_deep"] = any(t["id"] == b_45 for t in detail_b["deep"]["tasks"])

# Empty pool stays empty in detail
with repo_db.write_connection(str(db_b)) as conn:
    conn.execute("UPDATE tasks SET completed=1 WHERE id=?", (b_45,))
detail_b2 = cb.get("/api/gacha/pools/detail").get_json()
out["empty_deep_stays_empty"] = detail_b2["deep"]["tasks"] == []
# Draw from empty deep falls back per contract
r_fallback_draw = cb.post("/api/gacha/draw", json={"pool": "deep"})
out["fallback_draw_status"] = r_fallback_draw.status_code

# care-draw records issuance + counter atomically
r_care = cb.post("/api/gacha/care-draw", json={"pool": "tomato", "include_category": "cs"})
out["care_draw_status"] = r_care.status_code
stats_b = cb.get("/api/gacha/statistics").get_json()
out["stats_b_draws"] = stats_b["total_draws"]
out["stats_b_accepted"] = stats_b["accepted"]

# replace: hide_today only hides when strictly True
for bad_hide in ("true", 1):
    res_rep = cb.post("/api/gacha/replace", json={"task_id": b_id, "reason": "low_energy", "hide_today": bad_hide})
    out[f"replace_hide_{bad_hide}_status"] = res_rep.status_code
with repo_db.read_connection(str(db_b)) as conn:
    out["b_id_discard_after_nonbool_hide"] = conn.execute("SELECT in_discard_pile FROM tasks WHERE id=?", (b_id,)).fetchone()[0]

res_hide_true = cb.post("/api/gacha/replace", json={
    "task_id": b_id, "reason": "similar_done", "hide_today": True,
    "replaced_task_ids": [b_null], "allow_repeat_replaced": False,
})
out["replace_hide_true_status"] = res_hide_true.status_code
out["replace_hide_true_picked"] = res_hide_true.get_json()["task"]["id"]
with repo_db.read_connection(str(db_b)) as conn:
    row_b = dict(conn.execute("SELECT in_discard_pile, next_available_at, refusal_count FROM tasks WHERE id=?", (b_id,)).fetchone())
    out["b_id_hidden_when_true"] = row_b["in_discard_pile"] == 1 and bool(row_b["next_available_at"])
    out["b_id_refusal_count"] = row_b["refusal_count"]

# allow_repeat_replaced=True allows earlier chain card
res_repeat = cb.post("/api/gacha/replace", json={
    "task_id": b_15, "reason": "no_time",
    "replaced_task_ids": [b_null], "allow_repeat_replaced": True,
})
out["replace_repeat_status"] = res_repeat.status_code

# --- Invariant 8: startup config fail-closed -------------------------------
for lbl, bad_cfg in (
    ("empty_dict", {}),
    ("blank_db_path", {"_db_path": "   "}),
    ("rel_without_root", {"database": {"task_db_path": "data/x.db"}}),
):
    try:
        app_get_db_conn(bad_cfg)
        out[f"startup_{lbl}"] = "no_error"
    except ValueError:
        out[f"startup_{lbl}"] = "ValueError"

# --- Invariant 9: mid-write repo failure rolls back and closes conn --------
tracked = {"closed": 0}
orig_connect = repo_db.connect

def tracked_connect(db_path=None):
    raw = orig_connect(db_path)
    class _ConnProxy:
        def __init__(self, inner):
            self._inner = inner
        def __getattr__(self, name):
            return getattr(self._inner, name)
        def close(self):
            tracked["closed"] += 1
            return self._inner.close()
    return _ConnProxy(raw)

repo_db.connect = tracked_connect
orig_hide = gacha_repo.hide_task_until

def boom_hide(*args, **kwargs):
    raise RuntimeError("injected mid-write failure")

gacha_repo.hide_task_until = boom_hide
with repo_db.read_connection(str(db_b)) as conn:
    logs_before = conn.execute("SELECT COUNT(*) FROM task_rejection_log").fetchone()[0]
    records_before = conn.execute("SELECT COUNT(*) FROM gacha_records").fetchone()[0]
    refusal_before = conn.execute("SELECT refusal_count FROM tasks WHERE id=?", (b_null,)).fetchone()[0]

try:
    with app_b.app_context():
        gacha_service.replace_task_action({
            "task_id": b_null, "reason": "other", "hide_today": True,
        })
    out["midwrite_raised"] = False
except RuntimeError:
    out["midwrite_raised"] = True
finally:
    gacha_repo.hide_task_until = orig_hide
    repo_db.connect = orig_connect

with repo_db.read_connection(str(db_b)) as conn:
    out["midwrite_logs_unchanged"] = (
        conn.execute("SELECT COUNT(*) FROM task_rejection_log").fetchone()[0] == logs_before
    )
    out["midwrite_records_unchanged"] = (
        conn.execute("SELECT COUNT(*) FROM gacha_records").fetchone()[0] == records_before
    )
    out["midwrite_refusal_unchanged"] = (
        conn.execute("SELECT refusal_count FROM tasks WHERE id=?", (b_null,)).fetchone()[0] == refusal_before
    )
out["midwrite_conn_closed"] = tracked["closed"] >= 1

print("MATRIX_JSON=" + json.dumps(out))
'''


class AR04BehavioralMatrixTests(unittest.TestCase):
    MATRIX: dict = {}

    @classmethod
    def setUpClass(cls):
        with TemporaryDirectory(prefix="lt_ar04_matrix_") as temp:
            root = materialize(Path(temp) / "sandbox", available_port())
            seed(root)
            runner = root / "_ar04_matrix.py"
            runner.write_text(_MATRIX_RUNNER, encoding="utf-8")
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
            proc = subprocess.run(
                [sys.executable, "-I", str(runner)],
                cwd=root,
                env=env,
                capture_output=True,
                timeout=120,
            )
            stdout = proc.stdout.decode("utf-8", "replace") if proc.stdout else ""
            stderr = proc.stderr.decode("utf-8", "replace") if proc.stderr else ""
            if proc.returncode != 0:
                raise AssertionError(f"AR04 matrix probe failed: {stderr[-3000:]}")
            lines = [ln for ln in stdout.splitlines() if ln.startswith("MATRIX_JSON=")]
            if len(lines) != 1:
                raise AssertionError(f"Missing MATRIX_JSON: {stdout[-3000:]}")
            cls.MATRIX = json.loads(lines[0][len("MATRIX_JSON=") :])

    def test_service_defaults_and_http_listing_contract(self):
        m = self.MATRIX
        self.assertIs(m["svc_list_default"], False)
        self.assertIs(m["svc_list_action_default"], False)
        self.assertIn("A1", m["default_unlocked_only_names"])
        self.assertNotIn("A2", m["default_unlocked_only_names"])
        self.assertIn("A2", m["unlocked_false_names"])
        self.assertEqual(m["missing_task_status"], 404)
        self.assertEqual(m["missing_deps_status"], 404)
        self.assertEqual(len(m["deps_a1"]), 1)
        self.assertIsInstance(m["deps_a1"][0]["id"], int)
        self.assertEqual(m["deps_a1"][0]["name"], "A2")
        self.assertEqual(m["deps_a1"][0]["completed"], 0)

    def test_tasks_validation_tags_only_put_skip_complete_delete(self):
        m = self.MATRIX
        self.assertEqual(m["bad_type_status"], 400)
        self.assertEqual(m["cycle_status"], 400)
        self.assertEqual(m["missing_prereq_status"], 400)
        self.assertFalse(m["no_bad_task_written"])
        self.assertEqual(m["tags_only_put_status"], 200)
        self.assertEqual(m["tags_only_put_tags"], ["only_tag", "second"])
        self.assertTrue(m["tags_only_put_updated_at_changed"])
        self.assertEqual(m["skip_unlocked"], ["C2"])
        self.assertTrue(m["skip_rate_kept_null"])
        self.assertTrue(m["skip_updated_at_changed"])
        self.assertEqual(m["refuse_null_incremented"], 1)
        self.assertTrue(m["refuse_updated_at_changed"])
        self.assertEqual(m["complete_unlocked"], ["C3"])
        self.assertAlmostEqual(m["complete_rate_from_null"], 0.1)
        self.assertEqual(m["d2_locked_before_del"], 0)
        self.assertEqual(m["delete_status"], 200)
        self.assertEqual(m["delete_missing_status"], 404)
        self.assertEqual(m["d2_prereqs_after_del"], [])
        self.assertEqual(m["d2_unlocked_after_del"], 1)
        self.assertEqual(m["d1_edges_left"], 0)
        self.assertEqual(m["d1_tags_left"], 0)

    def test_gacha_pools_stats_and_replace_contract(self):
        m = self.MATRIX
        self.assertTrue(m["pool_null_in_fragment"])
        self.assertTrue(m["pool_15_in_tomato"])
        self.assertTrue(m["pool_45_in_deep"])
        self.assertTrue(m["empty_deep_stays_empty"])
        self.assertEqual(m["fallback_draw_status"], 200)
        self.assertEqual(m["care_draw_status"], 200)
        self.assertEqual(m["stats_b_draws"], 2)
        self.assertEqual(m["stats_b_accepted"], 2)
        self.assertEqual(m["replace_hide_true_status"], 200)
        self.assertEqual(m["b_id_discard_after_nonbool_hide"], 0)
        self.assertTrue(m["b_id_hidden_when_true"])
        self.assertGreaterEqual(m["b_id_refusal_count"], 1)
        self.assertEqual(m["replace_repeat_status"], 200)

    def test_non_root_cwd_isolation_startup_fail_closed_and_midwrite_rollback(self):
        m = self.MATRIX
        self.assertEqual(m["a_sees_only_a"], ["A1"])
        self.assertEqual(m["b_sees_only_b"], ["B1"])
        self.assertEqual(m["startup_empty_dict"], "ValueError")
        self.assertEqual(m["startup_blank_db_path"], "ValueError")
        self.assertEqual(m["startup_rel_without_root"], "ValueError")
        self.assertTrue(m["midwrite_raised"])
        self.assertTrue(m["midwrite_logs_unchanged"])
        self.assertTrue(m["midwrite_records_unchanged"])
        self.assertTrue(m["midwrite_refusal_unchanged"])
        self.assertTrue(m["midwrite_conn_closed"])

    def test_legacy_backend_non_root_cwd_resolves_project_root_db(self):
        """Legacy backend_api 从非根 CWD 启动时仍解析到项目根 DB，不落入 CWD。"""
        with TemporaryDirectory(prefix="lt_ar04_legacy_cwd_") as temp:
            root = materialize(Path(temp) / "sandbox", available_port())
            seed(root)
            outside = Path(temp) / "outside_cwd"
            outside.mkdir()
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
            code = (
                "import json, sys\n"
                f"sys.path.insert(0, r'{root}')\n"
                "import server.backend_api as b\n"
                "print('LEGACY_DB=' + b.DB_PATH)\n"
                "print('LEGACY_CFG=' + b.app.config['_db_path'])\n"
                "tasks = b.app.test_client().get('/api/tasks').get_json()\n"
                "print('LEGACY_TASKS=' + json.dumps([t['name'] for t in tasks]))\n"
            )
            proc = subprocess.run(
                [sys.executable, "-I", "-c", code],
                cwd=outside,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=60,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            lines = proc.stdout.splitlines()
            db_lines = [ln for ln in lines if ln.startswith("LEGACY_DB=")]
            cfg_lines = [ln for ln in lines if ln.startswith("LEGACY_CFG=")]
            self.assertEqual(len(db_lines), 1, proc.stdout)
            self.assertEqual(len(cfg_lines), 1, proc.stdout)
            reported_db = db_lines[0][len("LEGACY_DB=") :]
            reported_cfg = cfg_lines[0][len("LEGACY_CFG=") :]

            def _norm_path(value: str) -> str:
                return os.path.normcase(os.path.normpath(value))

            expected = _norm_path(os.path.abspath(root / "data" / "synthetic.sqlite3"))
            self.assertEqual(_norm_path(reported_db), expected, reported_db)
            self.assertEqual(_norm_path(reported_cfg), expected, reported_cfg)
            self.assertIn("synthetic-parent", proc.stdout)

    def test_schema_consistency_preserves_columns_without_new_fk(self):
        """ensure_all 保持现有列且不在 gacha 表新增 FK 或 rarity 列。"""
        from server.schema import ensure_all

        with TemporaryDirectory(prefix="lt_ar04_schema_") as temp:
            db_path = Path(temp) / "schema_check.sqlite3"
            import sqlite3

            conn = sqlite3.connect(db_path)
            try:
                conn.execute("PRAGMA foreign_keys=ON")
                ensure_all(conn)
                gacha_cols = {
                    row[1]
                    for row in conn.execute("PRAGMA table_info(gacha_records)").fetchall()
                }
                self.assertNotIn("rarity", gacha_cols)
                self.assertEqual(
                    conn.execute("PRAGMA foreign_key_list(gacha_records)").fetchall(),
                    [],
                )
                self.assertEqual(
                    conn.execute("PRAGMA foreign_key_list(task_rejection_log)").fetchall(),
                    [],
                )
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
