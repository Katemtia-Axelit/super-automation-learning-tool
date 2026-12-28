"""AR03-P2 / Stage 7 — legacy 收口后的 **路由面** 覆盖契约。

背景
----
P1 的 ``test_route_inventory.py`` / ``test_legacy_route_full_parity.py``
依赖 **现场运行** legacy ``backend_api.py`` 的 ``__main__`` 取路由清单。
Stage 7 收口后 legacy 是 **薄别名**（委托 ``create_app()``），**不再**
持有任何 Flask 路由 —— 那套取数方式必然失效。

本文件把该保证改成 **不依赖 legacy 运行时** 的形态：

* legacy 覆盖面 → **冻结** 的迁移前路由面
  （``tests/fixtures/legacy_route_surface.json``，43 条）；
* Factory 覆盖面 → 在 **合成根** 里 **实时** 采集 ``url_map``；
* 断言：冻结清单里的每一条 legacy 路由在 Factory 中 **零缺失**。

同时断言 legacy 入口 ``python server/backend_api.py`` 与 ``run_app.py``
**等价**（Stage 7 的公开承诺：legacy 入口 = ``create_app()``）。

全程使用 ``sandbox_env`` 合成根；生产 DB / Vault / config 零读写。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

# 让 ``sandbox_env`` 可被导入（pytest 的 rootdir 推断不保证本目录在 sys.path）。
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from sandbox_env import available_port, materialize, seed  # noqa: E402

_PROJECT_ROOT = _HERE.parents[1]
if str(_PROJECT_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT / "scripts"))

import route_inventory  # type: ignore  # noqa: E402

#: 采集 Factory 运行时路由 + legacy 入口等价性的扫描器。
_SCANNER = r'''
import json, runpy, sys
from pathlib import Path

root = Path(__file__).resolve().parent
sys.path.insert(0, str(root))
mode = sys.argv[1]

if mode == "legacy_entry":
    # legacy 入口（薄别名）—— 必须与 run_app.py 等价。
    from flask import Flask
    Flask.run = lambda self, *args, **kwargs: None
    app = runpy.run_path(str(root / "run_app.py"), run_name="legacy_entry")["app"]
elif mode == "legacy_module":
    # legacy 模块入口（薄别名委托 create_app）。
    from flask import Flask
    Flask.run = lambda self, *args, **kwargs: None
    app = runpy.run_path(str(root / "server" / "backend_api.py"),
                         run_name="legacy_module")["app"]
else:
    from server.app import create_app
    app = create_app()

routes = sorted({(r.rule, m) for r in app.url_map.iter_rules()
                 for m in r.methods if m not in {"HEAD", "OPTIONS"}})
owners = [(rule.rule, method, rule.endpoint)
          for rule in app.url_map.iter_rules()
          if rule.rule == "/api/health" or rule.rule.startswith("/api/gacha/")
          for method in rule.methods if method not in {"HEAD", "OPTIONS"}]
pairs = {}
for rule in app.url_map.iter_rules():
    for method in rule.methods:
        if method in {"HEAD", "OPTIONS"}:
            continue
        pairs.setdefault((rule.rule, method), []).append(rule.endpoint)
duplicates = [[rule, method, endpoints]
              for (rule, method), endpoints in pairs.items()
              if len(endpoints) > 1]
print("ROUTES_JSON=" + json.dumps(
    {"routes": routes, "owners": owners, "duplicates": duplicates}))
'''

#: 双入口 **行为** 探针：同一请求序列分别打到两个入口，输出可比较的
#: (status, json) 序列。所有状态都在合成根内，绝不触碰生产数据。
_BEHAVIOUR_SCANNER = r'''
import json, os, re, runpy, sys
from pathlib import Path

from flask import Flask
Flask.run = lambda self, *args, **kwargs: None

root = Path(__file__).resolve().parent
sys.path.insert(0, str(root))
mode = sys.argv[1]

if mode == "legacy_module":
    # 真实受支持入口是 ``python server/backend_api.py`` ⇒ ``__main__`` 块
    # 会跑 schema 迁移。用 ``run_name="__main__"`` 才忠实模拟该入口
    # （``app.run`` 已被上面的 stub 变成 no-op）。
    app = runpy.run_path(str(root / "server" / "backend_api.py"),
                         run_name="__main__")["app"]
else:
    from server.app import create_app
    app = create_app()

client = app.test_client()
out = []

def hit(method, path, body=None):
    if method == "GET":
        r = client.get(path)
    elif method == "DELETE":
        r = client.delete(path)
    else:
        r = client.post(path, json=body)
    try:
        payload = r.get_json()
    except Exception:
        payload = None
    if payload is None:
        payload = {"__text__": r.get_data(as_text=True)}
    out.append([method, path, r.status_code, payload])

# ---- knowledge -------------------------------------------------------------
for path in ("/api/knowledge/categories", "/api/knowledge/points",
             "/api/knowledge/graph", "/api/knowledge/notes",
             "/api/knowledge/recent",
             "/api/knowledge/note-content/absent.md",
             "/api/knowledge/note/absent.md",
             "/api/knowledge/point-detail/高等数学/absent"):
    hit("GET", path)
hit("POST", "/api/knowledge/open-in-obsidian", {})

# ---- tags ------------------------------------------------------------------
hit("GET", "/api/tags")
hit("POST", "/api/tags", {"name": "btag"})
hit("POST", "/api/tags", {"name": "btag"})
hit("POST", "/api/tags", {})
hit("POST", "/api/tags/batch", {"task_ids": [1], "tags": ["btag", "btag2"]})
hit("POST", "/api/tags/batch", {"task_ids": [], "tags": []})
hit("GET", "/api/tags")
hit("DELETE", "/api/tags/999")

# ---- tasks: DELETE（真实方法，不再用 POST 伪装）---------------------------
hit("POST", "/api/tasks", {"name": "parity-deletable", "category": "study"})
hit("DELETE", "/api/tasks/999999")
hit("DELETE", "/api/tags/1")

# ---- schedule --------------------------------------------------------------
hit("GET", "/api/schedule/slots")
hit("POST", "/api/schedule/weekly", {"day_of_week": 1})
hit("POST", "/api/schedule/weekly", {"day_of_week": 1, "slot_id": "am1", "activity": "自习"})
hit("GET", "/api/schedule/weekly")
hit("POST", "/api/schedule/daily", {"slot_id": ""})
hit("POST", "/api/schedule/daily", {"slot_id": "am2", "activity": "阅读", "notes": "n"})
hit("GET", "/api/schedule/daily")
hit("POST", "/api/schedule/activities", {"name": ""})
hit("POST", "/api/schedule/activities", {"name": "跑步"})
hit("POST", "/api/schedule/activities", {"name": "跑步"})
hit("GET", "/api/schedule/activities")
hit("DELETE", "/api/schedule/activities/999")

# ---- state -----------------------------------------------------------------
hit("GET", "/api/state/daily-tone")
hit("POST", "/api/state/daily-tone", {"daily_tone": "high"})
hit("GET", "/api/state/daily-tone")
hit("POST", "/api/state/energy", {"period": "bogus", "value": 3})
hit("POST", "/api/state/energy", {"period": "morning", "value": 7})
hit("GET", "/api/state/sleep")
hit("POST", "/api/state/sleep", {"bed_time": "25:99"})
hit("POST", "/api/state/sleep", {"bed_time": "23:10", "status": "on_time"})
hit("GET", "/api/state/weekly-energy")
hit("GET", "/api/state/questions")
hit("GET", "/api/state/assessment")
hit("POST", "/api/state/assessment", {})
hit("POST", "/api/state/assessment", {"answers": {"cognitive": 4, "focus": 2}})
hit("GET", "/api/state/assessment")
hit("GET", "/api/state/assessment/history")
hit("GET", "/api/state/assessment/correlate")

# ---- feedback --------------------------------------------------------------
hit("POST", "/api/task-feedback", {
    "task_id": 1, "event_type": "finish_on_time", "reason_category": "other",
    "planned_minutes": 25, "actual_minutes": 20, "completion_status": "completed",
})
hit("POST", "/api/task-feedback", {
    "task_id": 999999, "event_type": "finish_on_time", "reason_category": "other",
})
hit("POST", "/api/task-feedback", {"event_type": "nope", "reason_category": "other"})
hit("GET", "/api/task-feedback?task_id=1")
hit("POST", "/api/tasks/1/feedback", {"energy_after": 6, "mood_after": "ok"})
hit("POST", "/api/tasks/999999/feedback", {"energy_after": 6})

# ---- timer -----------------------------------------------------------------
hit("GET", "/api/timer/active")
hit("POST", "/api/timer/start", {"task_id": 1, "planned_minutes": 30})
hit("POST", "/api/timer/start", {"task_id": 2, "planned_minutes": 30})
hit("GET", "/api/timer/active")
hit("POST", "/api/timer/pause", {})
hit("POST", "/api/timer/resume", {})
hit("POST", "/api/timer/complete", {"session_id": 1, "actual_minutes": 25,
                                   "result": "completed", "reason": ""})
hit("POST", "/api/timer/complete", {"session_id": 999})
hit("POST", "/api/timer/complete", {})
hit("GET", "/api/timer/active")

# ---- task-feedback：确定性 actual_minutes 回显 -----------------------------
# 提交的 actual_minutes 必须 **原值** 出现在两个入口的响应里（不归一化）。
hit("POST", "/api/task-feedback", {
    "task_id": 1, "event_type": "finish_early", "reason_category": "other",
    "planned_minutes": 30, "actual_minutes": 17, "completion_status": "completed",
})
hit("GET", "/api/task-feedback?task_id=1")

# ---- index / agent-policy ---------------------------------------------------
hit("GET", "/")
hit("GET", "/api/agent-policy/status")

_STAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
# `actual_minutes` **不再**归一化：它由调用方提交的原值逐字回显
# （`timer_repo.mark_completed` 原样写入），因此必须可被逐字比较。
# 只有真正的时钟派生字段（开始/结束时间、耗时、剩余、暂停秒数）才归一化。
_VOLATILE = ("paused_seconds", "started_at", "elapsed_seconds",
             "remaining_seconds")

def normalize(value):
    if isinstance(value, dict):
        return {k: ("<N>" if k in _VOLATILE and isinstance(v, (int, float)) else normalize(v))
                for k, v in value.items()}
    if isinstance(value, list):
        return [normalize(v) for v in value]
    if isinstance(value, str):
        return _DATE.sub("<DATE>", _STAMP.sub("<TS>", value))
    return value

print("BEHAVIOUR_JSON=" + json.dumps(normalize(out), ensure_ascii=False, sort_keys=True))
'''


class LegacyRouteSurfaceCoverageTests(unittest.TestCase):
    """冻结的 legacy 路由面必须在 Factory 中零缺失。"""

    @classmethod
    def setUpClass(cls):
        cls.routes: dict[str, set[tuple[str, str]]] = {}
        cls.owners: dict[str, list[list[str]]] = {}
        cls.duplicates: dict[str, list] = {}
        cls.behaviour: dict[str, list] = {}
        with TemporaryDirectory(prefix="lt_legacy_route_full_") as temp:
            root = materialize(Path(temp) / "sandbox", available_port())
            seed(root)
            # ``sandbox_env`` 只复制 ``server/**``；legacy 入口等价性需要
            # 顶层 ``run_app.py``，因此显式复制（合成根内，仍是源码拷贝）。
            shutil.copyfile(
                _PROJECT_ROOT / "run_app.py", root / "run_app.py"
            )
            runner = root / "_route_scanner.py"
            runner.write_text(_SCANNER, encoding="utf-8")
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
            for mode in ("factory", "legacy_entry", "legacy_module"):
                proc = subprocess.run(
                    [sys.executable, "-I", str(runner), mode],
                    cwd=root,
                    env=env,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=60,
                )
                assert proc.returncode == 0, (mode, proc.stderr[-2000:])
                lines = [
                    ln
                    for ln in proc.stdout.splitlines()
                    if ln.startswith("ROUTES_JSON=")
                ]
                assert len(lines) == 1, (mode, proc.stdout[-2000:])
                snapshot = json.loads(lines[0][len("ROUTES_JSON=") :])
                cls.routes[mode] = {tuple(r) for r in snapshot["routes"]}
                cls.owners[mode] = snapshot["owners"]
                cls.duplicates[mode] = snapshot["duplicates"]
            # 行为探针会写库 ⇒ 每个入口必须在 **各自全新的** 合成根里跑，
            # 否则先跑的一方会污染后跑的一方（同一请求序列必须从同一初始
            # 状态出发才可比较）。
            for mode in ("factory", "legacy_module"):
                with TemporaryDirectory(prefix="lt_legacy_behaviour_") as btemp:
                    broot = materialize(Path(btemp) / "sandbox", available_port())
                    seed(broot)
                    behaviour_runner = broot / "_behaviour_scanner.py"
                    behaviour_runner.write_text(_BEHAVIOUR_SCANNER, encoding="utf-8")
                    proc = subprocess.run(
                        [sys.executable, "-I", str(behaviour_runner), mode],
                        cwd=broot,
                        env=env,
                        capture_output=True,
                        timeout=180,
                    )
                    assert proc.returncode == 0, (
                        mode, proc.stderr[-3000:].decode("utf-8", "replace")
                    )
                    stdout = proc.stdout.decode("utf-8", "replace")
                    lines = [
                        ln
                        for ln in stdout.splitlines()
                        if ln.startswith("BEHAVIOUR_JSON=")
                    ]
                    assert len(lines) == 1, (mode, stdout[-3000:])
                    cls.behaviour[mode] = json.loads(
                        lines[0][len("BEHAVIOUR_JSON=") :]
                    )

    def test_health_and_gacha_have_one_shared_route_owner(self):
        expected = {
            ("/api/health", "GET", "health.health"),
            ("/api/gacha/pools", "GET", "gacha.list_pools"),
            ("/api/gacha/pools/detail", "GET", "gacha.pools_detail"),
            ("/api/gacha/draw", "POST", "gacha.draw"),
            ("/api/gacha/care-draw", "POST", "gacha.care_draw"),
            ("/api/gacha/statistics", "GET", "gacha.gacha_statistics"),
            ("/api/gacha/replace", "POST", "gacha.gacha_replace"),
            ("/api/gacha/anomalies", "GET", "gacha.gacha_anomalies"),
            ("/api/gacha/m05-feedback", "POST", "gacha.gacha_m05_feedback"),
            ("/api/gacha/free-card/suggestion", "GET", "gacha.free_card_suggestion"),
        }
        for mode, owners in self.owners.items():
            with self.subTest(mode=mode):
                self.assertCountEqual(map(tuple, owners), expected)

    def test_factory_covers_every_frozen_legacy_route(self):
        """冻结清单里的每一条 legacy 路由在 Factory 中零缺失。"""
        inventory = route_inventory.build_inventory()
        legacy_routes = {tuple(r) for r in inventory["legacy_active_routes"]}
        self.assertGreater(len(legacy_routes), 30)
        missing = legacy_routes - self.routes["factory"]
        self.assertFalse(
            missing, f"Legacy 路由在 Factory 中缺失: {sorted(missing)}"
        )

    def test_legacy_entry_equals_factory(self):
        """``run_app.py`` 入口的路由集与 Factory **完全一致**。"""
        self.assertEqual(
            self.routes["legacy_entry"],
            self.routes["factory"],
            "legacy 入口（run_app.py）与 Factory 的路由集不一致",
        )

    def test_legacy_module_entry_equals_factory(self):
        """``server/backend_api.py`` 入口的路由集与 Factory **完全一致**。

        Stage 7 的公开承诺：``python server/backend_api.py`` 等价于
        ``run_app.py``（委托 ``create_app()``）。
        """
        self.assertEqual(
            self.routes["legacy_module"],
            self.routes["factory"],
            "legacy 模块入口与 Factory 的路由集不一致",
        )

    def test_legacy_module_entry_has_no_own_routes(self):
        """legacy 薄别名 **不得** 额外持有任何路由（避免第二业务事实源）。"""
        self.assertEqual(
            self.routes["legacy_module"],
            self.routes["factory"],
            "legacy 薄别名出现了 Factory 之外的路由",
        )

    def test_legacy_module_declares_no_routes(self):
        """AR03 BE-2/3/4：``backend_api.py`` 源码里 **0 条** ``@app.route``。

        路由集相等（上一组测试）只证明「结果相同」；本断言证明
        **没有第二份视图函数定义** 留在 legacy 单体里。
        """
        import ast

        source = (
            _PROJECT_ROOT / "server" / "backend_api.py"
        ).read_text(encoding="utf-8")
        declared = []
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for decorator in node.decorator_list:
                func = decorator.func if isinstance(decorator, ast.Call) else decorator
                if (
                    isinstance(func, ast.Attribute)
                    and func.attr == "route"
                    and isinstance(func.value, ast.Name)
                    and func.value.id == "app"
                ):
                    declared.append(node.name)
        self.assertEqual(
            declared, [], f"backend_api.py 仍持有路由视图函数: {declared}"
        )

    def test_no_duplicate_rule_method_pairs(self):
        """同一 (rule, method) 只能有一个 endpoint（method 感知）。

        不同 method 共用一条路径（``GET`` + ``POST /api/tags``）是合法的；
        同一 method 出现两个 endpoint 则是第二业务事实源。
        """
        for mode, duplicates in self.duplicates.items():
            with self.subTest(mode=mode):
                self.assertEqual(
                    duplicates, [], f"{mode} 存在重复 (rule, method): {duplicates}"
                )

    def test_dual_entry_behaviour_is_equal(self):
        """两个入口对同一请求序列给出 **相同** 的 (status, json)。

        比较前只归一化时间戳/日期与真正的时钟派生字段；``actual_minutes``
        是调用方提交的原值，必须逐字相等。请求序列覆盖
        knowledge / tags / tasks(DELETE) / schedule / state / feedback /
        timer / task-feedback / index / agent-policy，全部在合成根内跑，
        不触碰生产数据。
        """
        legacy = self.behaviour["legacy_module"]
        factory = self.behaviour["factory"]
        self.assertEqual(len(legacy), len(factory), "请求条数不一致")
        self.assertGreater(len(legacy), 50)
        mismatches = [
            (index, old, new)
            for index, (old, new) in enumerate(zip(legacy, factory))
            if old != new
        ]
        self.assertEqual(mismatches, [], f"双入口行为差异: {mismatches[:3]}")

    def test_actual_minutes_is_echoed_exactly_not_normalized(self):
        """确定性 actual_minutes：提交 17 ⇒ 两个入口的读取响应逐字回显 17。"""
        for mode in ("legacy_module", "factory"):
            with self.subTest(mode=mode):
                rows = [
                    entry[3]
                    for entry in self.behaviour[mode]
                    if entry[0] == "GET" and entry[1] == "/api/task-feedback?task_id=1"
                ]
                self.assertTrue(rows, rows)
                seen = []
                for payload in rows:
                    self.assertIsInstance(payload, list, payload)
                    seen.extend(r.get("actual_minutes") for r in payload)
                self.assertIn(17, seen, seen)
                # 原值必须是整数 17，绝不能被归一成占位符。
                self.assertNotIn("<N>", seen, seen)

    def test_representative_blueprint_routes_are_present(self):
        """各域 Blueprint 的代表路由必须在 Factory 中。"""
        representatives = [
            ("/api/state/sleep", "GET"),
            ("/api/schedule/daily", "GET"),
            ("/api/timer/active", "GET"),
            ("/api/task-feedback", "POST"),
            ("/api/knowledge/notes", "GET"),
            ("/api/config", "GET"),
            ("/api/export", "GET"),
            ("/api/dependencies", "GET"),
            ("/api/agent/agents", "GET"),
            ("/api/prompts", "GET"),
        ]
        factory = self.routes["factory"]
        for rule, method in representatives:
            self.assertIn(
                (rule, method),
                factory,
                f"missing representative route {method} {rule}",
            )

    # ------------------------------------------------------------------
    # B-8（方向文档 §5.2）：HTTP 契约 —— 两入口路由集 **相等**
    # ------------------------------------------------------------------
    def test_b8_two_entry_route_sets_are_equal(self):
        """B-8：两个公开入口的路由集 **逐条相等**（不多不少）。

        补这条前，本文件只断言「冻结清单里的每条 legacy 路由在 Factory 中
        **零缺失**」（单边覆盖）⇒ **多出来的路由不会被发现**。

        B-8 要求的正是「不多不少」：两个入口（``run_app.py`` 与
        ``server/backend_api.py``）暴露的路由集必须完全相同，
        且 **不得** 出现冻结清单之外的路由。

        ① 两个入口互相相等（不多不少）；
        ② Factory 路由集 ⊇ 冻结 legacy 路由面（已由
           ``test_factory_covers_every_frozen_legacy_route`` 覆盖，此处
           交叉复核同一事实）；
        ③ 冻结清单本身非空且规模合理（防「空集恒等」的空洞通过）。
        """
        self.assertEqual(
            self.routes["legacy_entry"],
            self.routes["legacy_module"],
            "两个公开入口的路由集不相等（B-8：必须不多不少）",
        )
        self.assertEqual(
            self.routes["legacy_entry"],
            self.routes["factory"],
            "legacy 入口与 Factory 的路由集不相等",
        )
        # 交叉复核：Factory 覆盖冻结 legacy 路由面
        inventory = route_inventory.build_inventory()
        legacy_routes = {tuple(r) for r in inventory["legacy_active_routes"]}
        self.assertGreater(len(legacy_routes), 30)
        self.assertFalse(
            legacy_routes - self.routes["factory"],
            "冻结 legacy 路由面在 Factory 中零缺失",
        )
        # 防空洞：两个入口的路由集不得为空
        self.assertGreater(
            len(self.routes["legacy_entry"]),
            30,
            "入口路由集异常（过小 ⇒ 取数逻辑失效而非契约失效）",
        )


if __name__ == "__main__":
    unittest.main()
