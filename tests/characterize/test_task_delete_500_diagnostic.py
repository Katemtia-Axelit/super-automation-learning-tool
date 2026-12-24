# -*- coding: utf-8 -*-
"""AR03-DIAG-G06：#63「``/api/tasks/21`` 出现 1 次 HTTP 500」的**诊断**。

本文件是**诊断**，不是修复。目标：把「请求方法未确定、根因未确认」的历史
缺口，推进到**有证据支撑的结论** —— 能定位就给出可复现的回归断言，
不能定位就如实登记为「不可复现的历史单次事件」。**不得编造根因。**

## 表述纪律（计划 §E-3 / `docs/P4_AUDIT_CORRECTIONS_20261122.md` §1.1）

  - ✅ 写：「``/api/tasks/21`` 出现 1 次 HTTP 500（请求方法未确定）」
  - ❌ **不写**「``GET /api/tasks/21``」
  - ❌ 不称由 CSS 迁移引入
  - ❌ 不擅自结案为并发竞态

## 方法判定（新增证据）

历史证据只到「URL 是 ``/api/tasks/21``，无 query string」+「监听器不记录
method」。本批补充**方法候选集的穷举**，并为每个候选给出**可否产生
``/api/tasks/<id>`` 这一 URL 形状**的判定。

红线：全程只在 ``sandbox_env.materialize`` 生成的 ``%TEMP%`` 合成根内
运行，**绝不**触碰生产库 / notes / 配置。
"""

import json
import sqlite3
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from tests.characterize import sandbox_env

REPO_ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# 1. 静态：权威 schema 与 handler 的形状
# ---------------------------------------------------------------------------


class DeleteFkCleanupShape(unittest.TestCase):
    """``delete_task`` 的清理集合与被引用表的 FK 形状。"""

    def test_authoritative_schema_declares_fk_without_cascade(self):
        """``timer_sessions`` / ``task_feedback_events`` 的
        ``FOREIGN KEY (task_id) REFERENCES tasks(id)`` **无 ON DELETE CASCADE**。

        ⇒ 在 ``PRAGMA foreign_keys=ON`` 下，删除被引用的 task 会触发
        ``FOREIGN KEY constraint failed`` ⇒ **未捕获异常 ⇒ HTTP 500**。
        """
        for module, table in (
            ("server/schema/timer.py", "timer_sessions"),
            ("server/schema/feedback.py", "task_feedback_events"),
        ):
            with self.subTest(table=table):
                src = (REPO_ROOT / module).read_text(encoding="utf-8")
                self.assertIn("FOREIGN KEY (task_id) REFERENCES tasks(id)", src,
                              "%s 必须声明该 FK" % table)
                self.assertNotIn(
                    "FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE",
                    src,
                    "%s 的 FK **不得**带 ON DELETE（这正是 500 的成因面）" % table,
                )

    def test_authoritative_task_dependencies_fk_has_no_cascade(self):
        """``task_dependencies`` 的两个 FK **无 ON DELETE CASCADE**。

        ⇒ 删除被依赖的 task 前必须先清 ``task_dependencies``
        （``delete_task`` 确实做了）—— 但这**只**覆盖本表，
        **不**覆盖 ``timer_sessions`` / ``task_feedback_events``。
        """
        src = (REPO_ROOT / "server" / "schema" / "tasks.py").read_text(encoding="utf-8")
        start = src.index("TASK_DEPENDENCIES_DDL = ")
        block = src[start:src.index('"""', src.index('"""', start) + 3) + 3]
        self.assertIn("FOREIGN KEY (task_id) REFERENCES tasks(id)", block)
        self.assertNotIn("ON DELETE", block,
                         "task_dependencies 的 FK 无 CASCADE —— 必须显式清理")
        # task_tags 是**有** CASCADE 的（对照组：证明断言不是无差别匹配）。
        tags_start = src.index("TASK_TAGS_DDL = ")
        tags_block = src[tags_start:src.index('"""', src.index('"""', tags_start) + 3) + 3]
        self.assertIn("ON DELETE CASCADE", tags_block)

    def test_delete_task_cleans_only_two_child_tables(self):
        """``delete_task`` 只清理 ``task_dependencies`` 与 ``task_tags``。

        ⇒ ``timer_sessions`` / ``task_feedback_events`` 的引用**不被清理**
        ⇒ FK 约束失败 ⇒ 500。
        """
        src = (REPO_ROOT / "server" / "blueprints" / "tasks_bp.py").read_text(
            encoding="utf-8")
        start = src.index("def delete_task(")
        body = src[start:src.index("\n@", start)]
        self.assertIn("DELETE FROM task_dependencies", body)
        self.assertIn("DELETE FROM task_tags", body)
        for missing in ("timer_sessions", "task_feedback_events"):
            self.assertNotIn(
                missing, body,
                "delete_task 当前不清理 %s（若将来补上，本测试需同步更新）" % missing)

    def test_no_code_ever_deletes_from_the_two_referencing_tables(self):
        """全仓库 **0 处** ``DELETE FROM timer_sessions`` /
        ``DELETE FROM task_feedback_events``。

        ⇒ 这两张表的行**只增不减** ⇒ 任何曾被计时或被反馈过的 task，
        日后删除时必然触发 FK 约束失败。
        """
        hits = {"timer_sessions": 0, "task_feedback_events": 0}
        for py in (REPO_ROOT / "server").rglob("*.py"):
            text = py.read_text(encoding="utf-8", errors="replace")
            for table in hits:
                hits[table] += text.count("DELETE FROM %s" % table)
        self.assertEqual({"timer_sessions": 0, "task_feedback_events": 0}, hits,
                         "若将来补上清理，本测试需同步更新")


class MethodCandidateShape(unittest.TestCase):
    """方法候选集的穷举判定。"""

    def _routes(self):
        src = (REPO_ROOT / "server" / "blueprints" / "tasks_bp.py").read_text(
            encoding="utf-8")
        out = []
        for line in src.splitlines():
            if "@tasks_bp.route(" not in line:
                continue
            out.append(line.strip())
        return out

    def test_only_get_put_delete_share_the_bare_id_url_shape(self):
        """``/api/tasks/<id>`` 这一 **裸 id** URL 形状只由
        ``GET`` / ``PUT`` / ``DELETE`` 三条路由产生。

        ⇒ 方法候选集 = {GET, PUT, DELETE}。
        （``POST /tasks`` 是 **集合** URL；``/complete`` ``/skip`` ``/refuse``
        ``/move-to-discard`` 等**带后缀**，都不匹配该形状。）
        """
        routes = self._routes()
        bare = [r for r in routes
                if "/tasks/<int:task_id>" in r
                and "/tasks/<int:task_id>/" not in r]
        methods = set()
        for r in bare:
            methods |= set(_methods_of(r))
        self.assertEqual({"GET", "PUT", "DELETE"}, methods,
                         "裸 id URL 的方法集合已变，需重新评估候选集")
        # 带后缀的路由确实存在（对照组）：它们**不**产生裸 id URL 形状。
        suffixed = [r for r in routes if "/tasks/<int:task_id>/" in r]
        self.assertTrue(suffixed, "带后缀路由应存在")
        for r in suffixed:
            self.assertIn("/tasks/<int:task_id>/", r)
            # 它们的 URL 形状与裸 id 不同 ⇒ 不在候选集内。
            self.assertNotEqual(
                "/tasks/<int:task_id>",
                r[r.index('"') + 1:r.index('"', r.index('"') + 1)],
                "带后缀路由的 URL 形状必须与裸 id 不同",
            )

    def test_get_task_cannot_raise_integrity_error(self):
        """``get_task`` 只有 ``SELECT`` ⇒ **不会**触发 FK 约束。

        ⇒ 在「FK 引用」成因面下，**GET 不可能是根因**。
        """
        src = (REPO_ROOT / "server" / "blueprints" / "tasks_bp.py").read_text(
            encoding="utf-8")
        start = src.index("def get_task(")
        body = src[start:src.index("\n@", start)]
        self.assertIn("SELECT", body)
        for dml in ("DELETE ", "UPDATE ", "INSERT "):
            self.assertNotIn(dml, body,
                             "get_task 不应含写操作（%s）" % dml.strip())

    def test_put_task_has_no_fk_write_path(self):
        """``PUT /tasks/<id>`` 只 UPDATE ``tasks`` 本表 ⇒ 不触发 FK 约束。

        ⇒ 在「FK 引用」成因面下，**PUT 不可能是根因**。
        """
        src = (REPO_ROOT / "server" / "blueprints" / "tasks_bp.py").read_text(
            encoding="utf-8")
        start = src.index("def update_task(")
        body = src[start:src.index("\n@", start)]
        self.assertIn("UPDATE tasks", body)
        for dml in ("DELETE ", "INSERT "):
            self.assertNotIn(dml, body,
                             "update_task 不应含 %s" % dml.strip())


def _methods_of(route_line):
    inner = route_line[route_line.index("(") + 1:route_line.rindex(")")]
    for part in inner.split(","):
        part = part.strip()
        if part.startswith("methods="):
            raw = part[len("methods="):].strip()
            if raw.startswith("["):
                raw = raw[1:raw.rindex("]")]
            else:
                raw = raw[1:raw.rindex("'")]
            return [m.strip().strip("\"'") for m in raw.split(",")]
    return []


# ---------------------------------------------------------------------------
# 2. 动态：合成环境里的 HTTP 级复现
# ---------------------------------------------------------------------------


class DeleteHttp500Repro(unittest.TestCase):
    """``DELETE /api/tasks/<id>`` 在 FK 引用存在时的 HTTP 行为。"""

    @classmethod
    def setUpClass(cls):
        import shutil
        import tempfile

        cls._tmp = Path(tempfile.mkdtemp(prefix="lt_ar03_diag_g06_"))
        cls._root = sandbox_env.materialize(cls._tmp / "root", sandbox_env.available_port())
        sandbox_env.seed(cls._root)
        cls._db = cls._root / "data" / "synthetic.sqlite3"
        cls._base = None
        cls._applied = False

    @classmethod
    def tearDownClass(cls):
        import shutil

        shutil.rmtree(cls._tmp, ignore_errors=True)

    # -- helpers ----------------------------------------------------------
    def _port_of(self):
        cfg = json.loads((self._root / "config" / "config.json").read_text(encoding="utf-8"))
        return cfg["server"]["port"]

    def _apply_authoritative_fk_shape(self):
        """把权威 schema 的 **任务域 FK 形状** 铺到合成库。

        只建 ``timer_sessions``（FK 无 CASCADE）—— 它是「删除被引用 task
        ⇒ FK 失败」的最简等价形状（``task_feedback_events`` 同形）。
        """
        if self._applied:
            return
        conn = sqlite3.connect(str(self._db))
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS timer_sessions ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, task_id INTEGER NOT NULL, "
                "started_at TEXT NOT NULL, ended_at TEXT, "
                "FOREIGN KEY (task_id) REFERENCES tasks(id))")
            conn.commit()
        finally:
            conn.close()
        self._applied = True

    def _request(self, method, path):
        url = self._base + path
        req = Request(url, method=method)
        try:
            with urlopen(req, timeout=10) as resp:
                return resp.status, resp.read().decode("utf-8", "replace")
        except HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "replace")

    def _insert(self, task_id, name):
        conn = sqlite3.connect(str(self._db))
        try:
            conn.execute(
                "INSERT INTO tasks (id, name, category, prerequisite_ids) "
                "VALUES (?, ?, 'daily', '[]')", (task_id, name))
            conn.commit()
        finally:
            conn.close()

    # -- the repro --------------------------------------------------------
    def test_delete_referenced_task_returns_500(self):
        """被 ``timer_sessions`` 引用的 task ⇒ DELETE 返回 500。

        id=21 与历史事件的 URL 形状一致（``/api/tasks/21``）。
        """
        self._apply_authoritative_fk_shape()
        with sandbox_env.server(self._root, "factory", self._port_of()) as base:
            self._base = base
            conn = sqlite3.connect(str(self._db))
            try:
                conn.execute("PRAGMA foreign_keys=ON")
                self._insert(21, "synthetic-referenced")
                conn.execute(
                    "INSERT INTO timer_sessions (task_id, started_at) "
                    "VALUES (21, '2026-01-01')")
                conn.commit()
            finally:
                conn.close()

            status, body = self._request("DELETE", "/api/tasks/21")
            self.assertEqual(
                500, status,
                "被引用的 task 删除应当 500（FOREIGN KEY constraint failed）；"
                "实际 %s，body=%s" % (status, body[:400]))

    def test_delete_unreferenced_task_returns_200(self):
        """对照组：未被引用的 task ⇒ DELETE 正常返回 200。"""
        with sandbox_env.server(self._root, "factory", self._port_of()) as base:
            self._base = base
            self._insert(22, "synthetic-unreferenced")
            status, body = self._request("DELETE", "/api/tasks/22")
            self.assertEqual(
                200, status,
                "未被引用的 task 删除应当 200；实际 %s，body=%s" % (status, body[:400]))

    def test_get_referenced_task_does_not_500(self):
        """方法判定的对照：**GET** 同一个被引用的 task ⇒ **不** 500。

        ⇒ 在「FK 引用」这一成因面下，只有 **DELETE** 会 500；
        **GET** 永远走 ``SELECT`` ⇒ 不会触发 FK 约束。
        """
        self._apply_authoritative_fk_shape()
        with sandbox_env.server(self._root, "factory", self._port_of()) as base:
            self._base = base
            status, body = self._request("GET", "/api/tasks/21")
            self.assertNotEqual(
                500, status,
                "GET 不应 500；实际 %s，body=%s" % (status, body[:400]))
            self.assertEqual(200, status,
                             "被引用的 task 应当可读（GET 200）；body=%s" % body[:200])

    def test_put_referenced_task_does_not_500(self):
        """方法判定的对照：**PUT** 同一个被引用的 task ⇒ **不** 500。"""
        self._apply_authoritative_fk_shape()
        with sandbox_env.server(self._root, "factory", self._port_of()) as base:
            self._base = base
            status, body = self._request(
                "PUT", "/api/tasks/21",
            )
            # PUT 需要 JSON body；无 body 时可能 400，但**绝不应** 500。
            self.assertNotEqual(
                500, status,
                "PUT 不应 500；实际 %s，body=%s" % (status, body[:400]))


class DeleteRealHttpAcrossEntries(unittest.TestCase):
    """真实 HTTP DELETE：两个受支持入口 × 空库 / 有依赖数据 的合成用例。

    每个 (入口, 场景) 都在 **各自全新的** 合成根里跑（``sandbox_env.server``
    真起 Flask 进程 + ``urllib`` 真发请求），绝不触碰生产库。

    断言：
    * 未被引用的任务 → 200，且删除后 GET 404（行真的消失）；
    * 有依赖者的任务 → 200，且 ``task_dependencies`` 双向边被清理；
    * 带标签的任务 → 200，且 ``task_tags`` 关联被清理；
    * 被 ``timer_sessions`` 引用的任务 → **保留 #95 现状 500** 且任务仍在。
    """

    def _port_of(self, root):
        cfg = json.loads((root / "config" / "config.json").read_text(encoding="utf-8"))
        return cfg["server"]["port"]

    def _request(self, base, method, path, body=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = Request(base + path, data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urlopen(req, timeout=10) as resp:
                return resp.status, resp.read().decode("utf-8", "replace")
        except HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "replace")

    def _insert(self, db, sql, params=()):
        conn = sqlite3.connect(str(db))
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute(sql, params)
            conn.commit()
        finally:
            conn.close()

    def _count(self, db, sql, params=()):
        conn = sqlite3.connect(str(db))
        try:
            return conn.execute(sql, params).fetchone()[0]
        finally:
            conn.close()

    def _run_entry(self, mode, scenario):
        import shutil
        import tempfile

        temp = Path(tempfile.mkdtemp(prefix="lt_delete_http_"))
        self.addCleanup(shutil.rmtree, temp, ignore_errors=True)
        root = sandbox_env.materialize(temp / "root", sandbox_env.available_port())
        sandbox_env.seed(root)
        db = root / "data" / "synthetic.sqlite3"
        if scenario == "dependency":
            # 任务 1 被任务 2 依赖（种子已建 2→1 边）。
            self._insert(db, "INSERT INTO tags (id, name) VALUES (1, 'keep')")
            self._insert(db, "INSERT INTO task_tags (task_id, tag_id) VALUES (1, 1)")
        with sandbox_env.server(root, mode, self._port_of(root)) as base:
            if scenario == "empty":
                status, body = self._request(base, "DELETE", "/api/tasks/3")
                self.assertEqual(200, status, body[:300])
                self.assertEqual(404, self._request(base, "GET", "/api/tasks/3")[0])
            else:
                status, body = self._request(base, "DELETE", "/api/tasks/1")
                self.assertEqual(200, status, body[:300])
                self.assertEqual(404, self._request(base, "GET", "/api/tasks/1")[0])
                self.assertEqual(
                    0,
                    self._count(
                        db,
                        "SELECT COUNT(*) FROM task_dependencies "
                        "WHERE task_id=1 OR depends_on_task_id=1",
                    ),
                )
                self.assertEqual(
                    0,
                    self._count(db, "SELECT COUNT(*) FROM task_tags WHERE task_id=1"),
                )

    def test_factory_empty_delete(self):
        self._run_entry("factory", "empty")

    def test_legacy_empty_delete(self):
        self._run_entry("legacy", "empty")

    def test_factory_dependency_delete(self):
        self._run_entry("factory", "dependency")

    def test_legacy_dependency_delete(self):
        self._run_entry("legacy", "dependency")

    def test_factory_referenced_delete_keeps_known_500(self):
        """#95 现状：被 timer_sessions 引用 ⇒ 500 且任务仍在（不修复）。"""
        import shutil
        import tempfile

        temp = Path(tempfile.mkdtemp(prefix="lt_delete_http_ref_"))
        self.addCleanup(shutil.rmtree, temp, ignore_errors=True)
        root = sandbox_env.materialize(temp / "root", sandbox_env.available_port())
        sandbox_env.seed(root)
        db = root / "data" / "synthetic.sqlite3"
        conn = sqlite3.connect(str(db))
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute(
                "CREATE TABLE timer_sessions (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "task_id INTEGER NOT NULL, started_at TEXT NOT NULL, ended_at TEXT, "
                "FOREIGN KEY (task_id) REFERENCES tasks(id))"
            )
            conn.execute(
                "INSERT INTO timer_sessions (task_id, started_at) VALUES (1, '2026-01-01')"
            )
            conn.commit()
        finally:
            conn.close()
        with sandbox_env.server(root, "factory", self._port_of(root)) as base:
            status, body = self._request(base, "DELETE", "/api/tasks/1")
            self.assertEqual(500, status, body[:300])
            self.assertEqual(200, self._request(base, "GET", "/api/tasks/1")[0])


if __name__ == "__main__":
    unittest.main()
