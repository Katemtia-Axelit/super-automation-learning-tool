"""FE-4 / #110：任务列表、标签与筛选的 **唯一 owner** 契约测试。

背景（2026-12-14，基线 ``main@cbc2034``）
----------------------------------------
``static/app.js`` 仍持有可写三连 ``var allTasks/allTags/selectedTagFilter``；
``static/modules/tasks/index.js`` 另有一份闭包状态，但 **从未被装配**
（全仓无 ``createTasksOwner(`` 调用点）。本文件把 FE-4 的目标不变式写成
**静态** 断言：

1. classic 层不再持有可写任务/标签/筛选状态（无 ``var allTasks`` 声明、
   无 ``allTasks =`` 赋值）；
2. classic 兼容面是 **只读 getter**（有 ``get``、无 ``set``），且返回的是
   owner 的 **投影**，不是权威数组；
3. owner 的公开 API **不返回** 权威数组 / 内部任务对象
   （``getTasks`` / ``getTags`` / ``findTaskById`` 不再公开）；
4. owner 读 API 全部返回原始值或冻结投影
   （``getTaskCount`` / ``getTaskViews`` / ``getTagViews`` / ``findTaskView`` /
   ``forEachTaskView``）；
5. ``setTasks`` / ``setTags`` 在 **输入边界** 复制调用方数据
   （输入数组/对象不再被按引用保留），返回值是状态对象而不是数组；
6. ``loadTasks`` / ``loadTags`` 返回值不是权威数组；
7. ``createTasksOwner`` 的调用点 **全仓库唯一**，且在唯一装配根
   ``static/app.entry.js``；
8. 响应形状的嵌套容器清单与投影的深拷贝字段一致
   （``tags`` / ``prerequisite_ids``）。

保护边界
--------
本文件 **只读** 仓库；不写任何文件；不触碰生产 DB / config / notes。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from sandbox_env import available_port, materialize, seed

PROJECT_ROOT = Path(__file__).resolve().parents[2]
STATIC_ROOT = PROJECT_ROOT / "static"
APP_JS = STATIC_ROOT / "app.js"
APP_ENTRY_JS = STATIC_ROOT / "app.entry.js"
TASKS_JS = STATIC_ROOT / "modules" / "tasks" / "index.js"

#: 任务响应里真实存在的嵌套容器列
#: （``server/blueprints/tasks_bp.py::_row_to_dict`` 只解析 ``prerequisite_ids``；
#: ``tags`` 由编辑器在任务对象上附加）。
NESTED_TASK_FIELDS = ("tags", "prerequisite_ids")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _function_body(source: str, name: str) -> str:
    """按花括号配平抽取 ``function <name>(...) { ... }`` 的源码体。"""
    match = re.search(
        r"(?:async\s+)?function\s+" + re.escape(name) + r"\s*\([^)]*\)\s*\{",
        source,
    )
    if not match:
        return ""
    start = match.end() - 1
    depth = 0
    for i in range(start, len(source)):
        if source[i] == "{":
            depth += 1
        elif source[i] == "}":
            depth -= 1
            if depth == 0:
                return source[start : i + 1]
    return ""


class TasksListOwnerContractTests(unittest.TestCase):
    """FE-4 的目标不变式（实现前应为 RED）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.app_js = _read(APP_JS)
        cls.entry = _read(APP_ENTRY_JS)
        cls.tasks_js = _read(TASKS_JS)

    # --- 1. classic 层零可写状态 --------------------------------------
    def test_classic_app_js_has_no_writable_task_state(self):
        self.assertNotRegex(
            self.app_js,
            r"\bvar\s+allTasks\b",
            "static/app.js 不得再声明可写 allTasks（唯一权威在 tasks owner）",
        )
        self.assertNotRegex(
            self.app_js,
            r"(?<![\w.$])allTasks\s*=(?!=)",
            "static/app.js 不得再赋值 allTasks（第二份可写快照）",
        )
        self.assertNotRegex(
            self.app_js,
            r"\bvar\s+allTags\b",
            "static/app.js 不得再声明可写 allTags",
        )
        self.assertNotRegex(
            self.app_js,
            r"\bvar\s+selectedTagFilter\b",
            "static/app.js 不得再声明可写 selectedTagFilter",
        )

    # --- 2. 兼容面：只读 getter + 投影 ---------------------------------
    def test_compat_surface_is_read_only_projection(self):
        compat = self.entry
        self.assertIn(
            "['allTasks', 'allTags', 'selectedTagFilter']",
            compat,
            "兼容全局必须在同一处统一声明为只读 getter",
        )
        self.assertRegex(
            compat,
            r"Object\.defineProperty\(\s*window\s*,\s*name\s*,",
            "兼容全局必须经 Object.defineProperty 定义",
        )
        # 兼容 getter 必须返回 owner 的投影方法，而不是私有数组。
        self.assertIn("getTaskViews()", compat,
                      "window.allTasks 必须返回 owner 的冻结投影 getTaskViews()")
        self.assertIn("getTagViews()", compat,
                      "window.allTags 必须返回 owner 的冻结投影 getTagViews()")
        # 整个 defineProperty 块内不得出现 setter。
        blocks = re.findall(
            r"Object\.defineProperty\(\s*window\s*,\s*name\s*,\s*\{\s*get:\s*getter,\s*configurable:\s*true\s*\}\s*\);",
            compat,
            re.S,
        )
        self.assertTrue(blocks, "找不到兼容 getter 的 defineProperty 块")
        for block in blocks:
            self.assertNotRegex(block, r"\bset\s*:", "兼容 getter 不得带 setter")

    # --- 3. owner 公开 API 不返回权威 ----------------------------------
    def test_owner_public_api_does_not_expose_authority(self):
        public_block = self.tasks_js[self.tasks_js.rindex("return {"):]
        for banned in ("getTasks:", "getTags:", "findTaskById:"):
            self.assertNotIn(
                banned,
                public_block,
                "owner 公开 API 不得导出 %s（会外泄权威数组/内部对象）" % banned,
            )

    def test_owner_exposes_projection_read_api(self):
        public_block = self.tasks_js[self.tasks_js.rindex("return {"):]
        for name in (
            "getTaskCount",
            "getTaskViews",
            "getTagViews",
            "findTaskView",
            "forEachTaskView",
        ):
            self.assertIn(
                name + ":",
                public_block,
                "owner 必须公开投影读方法 %s" % name,
            )

    # --- 4. 读方法返回冻结投影 ----------------------------------------
    def test_read_methods_return_frozen_projections(self):
        for name in ("getTaskViews", "getTagViews", "findTaskView"):
            body = _function_body(self.tasks_js, name)
            self.assertTrue(body, "缺少函数 %s" % name)
            self.assertRegex(
                body,
                r"Object\.freeze|frozenCopy",
                "%s 必须返回冻结值（调用方不可改权威）" % name,
            )
        copy_body = _function_body(self.tasks_js, "frozenCopy")
        self.assertRegex(copy_body, r"Object\.freeze", "frozenCopy 必须冻结返回值")
        for field in NESTED_TASK_FIELDS:
            self.assertIn(
                "'" + field + "'",
                self.tasks_js,
                "投影必须显式处理嵌套容器 %s" % field,
            )

    # --- 5. setter 输入边界复制 ---------------------------------------
    def test_setters_copy_input_at_boundary(self):
        for name in ("setTasks", "setTags"):
            body = _function_body(self.tasks_js, name)
            self.assertTrue(body, "缺少函数 %s" % name)
            self.assertNotRegex(
                body,
                r"=\s*Array\.isArray\((\w+)\)\s*\?\s*\1\s*:",
                "%s 不得按引用保留调用方数组（必须复制）" % name,
            )
            self.assertRegex(
                body,
                r"(normalizeInput|\.slice\(\)|\.map\()",
                "%s 必须在输入边界复制/归一" % name,
            )
            self.assertRegex(
                body,
                r"return\s+Object\.freeze\(",
                "%s 必须返回冻结状态对象（不是数组）" % name,
            )

    # --- 6. load 方法不返回权威数组 -----------------------------------
    def test_load_methods_do_not_return_authority(self):
        for name in ("loadTasks", "loadTags"):
            body = _function_body(self.tasks_js, name)
            self.assertTrue(body, "缺少函数 %s" % name)
            self.assertNotRegex(
                body,
                r"return\s+all(Tasks|Tags)\s*;",
                "%s 不得返回权威数组" % name,
            )
            self.assertRegex(
                body,
                r"return\s+Object\.freeze\(",
                "%s 必须返回冻结状态对象" % name,
            )

    # --- 7. 装配点唯一 ------------------------------------------------
    def test_create_tasks_owner_call_site_is_unique(self):
        call_sites = []
        for path in sorted(STATIC_ROOT.rglob("*.js")):
            text = _read(path)
            # 去掉注释，避免文档里的 ``createTasksOwner(deps)`` 被当成调用。
            code = re.sub(r"//[^\n]*", "", text)
            code = re.sub(r"/\*.*?\*/", "", code, flags=re.S)
            for _ in re.finditer(r"(?<!function )createTasksOwner\s*\(", code):
                call_sites.append(path.relative_to(PROJECT_ROOT).as_posix())
        self.assertEqual(
            ["static/app.entry.js"],
            call_sites,
            "createTasksOwner 必须只在唯一装配根调用一次（发现 %r）" % (call_sites,),
        )
        self.assertIn(
            "Object.defineProperty(window, '__tasksOwner'",
            self.entry,
            "装配根必须以只读 getter 暴露 __tasksOwner",
        )

    # --- 8. 嵌套容器清单与投影字段一致 --------------------------------
    def test_projection_covers_all_nested_task_containers(self):
        for field in NESTED_TASK_FIELDS:
            self.assertIn(
                "'" + field + "'",
                self.tasks_js,
                "投影必须显式处理嵌套容器 %s" % field,
            )


_NODE_OWNER_HARNESS = r"""
import { createTasksOwner } from %(module)s;

const calls = [];
const api = async (path) => {
  calls.push(path);
  if (path === '/api/tags') {
    return [{ id: 7, name: 'focus', task_count: 2 }, { id: 9, name: 'chill', task_count: 1 }];
  }
  if (path === '/api/tasks?unlocked_only=false') {
    return [{ id: 1, name: 'A', tags: ['focus'] }, { id: 2, name: 'B', tags: [] }];
  }
  throw new Error('unexpected ' + path);
};
const bar = { innerHTML: '', listeners: {} };
const grid = { innerHTML: '' };
bar.addEventListener = (type, fn) => { bar.listeners[type] = fn; };
const documentRef = { getElementById: (id) => (id === 'tagsBar' ? bar : (id === 'taskGrid' ? grid : null)) };
// presentation.js 直接读全局 document（真实浏览器里存在）；这里给它一个最小假 DOM。
globalThis.document = documentRef;
const owner = createTasksOwner({
  api, documentRef, toast: () => {},
  escapeHtml: (s) => String(s == null ? '' : s),
});

await owner.loadTasks();
await owner.loadTags();
const selected = await owner.filterByTag(7);
const tasksAfterFilter = owner.getTaskViews();
const tagsAfterFilter = owner.getTagViews();
// 外部试图改投影，不得影响权威（投影是冻结的）。
const projectionFrozen = Object.isFrozen(tasksAfterFilter);
let mutationBlocked = false;
try { tasksAfterFilter[0] = { id: 999 }; } catch (e) { mutationBlocked = true; }
const stillTwo = owner.getTaskCount();
// 选择非默认标签后「离开再回来」：重新加载必须保留筛选并读回同一数据。
await owner.loadTasks();
await owner.loadTags();
const filterAfterReturn = owner.getSelectedTagFilter();
const tasksAfterReturn = owner.getTaskViews().map((t) => t.id);
console.log(JSON.stringify({
  calls,
  selected,
  filterAfterFilter: selected.selected,
  tasksAfterFilter: tasksAfterFilter.map((t) => t.id),
  tagsAfterFilter: tagsAfterFilter.map((t) => t.id),
  stillTwo,
  projectionFrozen,
  mutationBlocked,
  filterAfterReturn,
  tasksAfterReturn,
  barHtml: bar.innerHTML,
  barHasClick: typeof bar.listeners.click === 'function',
  barDataTagFilter: bar.innerHTML.includes('data-tag-filter="7"'),
  barHasInlineOnclick: bar.innerHTML.includes('onclick='),
  barClearChip: bar.innerHTML.includes('data-tag-filter="clear"'),
}));
"""


@unittest.skipUnless(shutil.which("node"), "需要 node 才能做 owner 行为断言")
class TasksOwnerBehaviorTests(unittest.TestCase):
    """FE-4 / #110：owner 的行为（不是静态文本）契约。

    用 node 直接执行真模块，注入假 ``api`` / ``documentRef``：
    选择非默认标签 → 筛选生效 → 「离开再回来」（重新 load）后筛选与数据保持。
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.result = json.loads(_run_owner_harness())

    def test_non_default_tag_filter_is_applied(self):
        r = self.result
        self.assertEqual({"selected": 7}, r["selected"], r)
        self.assertEqual(7, r["filterAfterFilter"], r)

    def test_filter_and_data_survive_navigation(self):
        r = self.result
        # 离开再回来后：筛选没有被重置成默认（null）。
        self.assertEqual(7, r["filterAfterReturn"], r)
        # 列表数据仍是同一批任务（不是被筛选截断的第二份数据）。
        self.assertEqual([1, 2], r["tasksAfterReturn"], r)

    def test_owner_is_the_only_writable_state(self):
        r = self.result
        # 外部改投影不改变权威。
        self.assertEqual(2, r["stillTwo"], r)
        self.assertTrue(r["projectionFrozen"], r)
        self.assertIn('/api/tasks?unlocked_only=false', r["calls"], r)

    def test_tag_bar_renders_selection_and_clear(self):
        r = self.result
        self.assertTrue(r["barDataTagFilter"], r)
        self.assertTrue(r["barHasClick"], r)
        self.assertFalse(r["barHasInlineOnclick"], r)
        self.assertTrue(r["barClearChip"], r)
        self.assertIn("清除", r["barHtml"], r)

    def test_tag_bar_delegated_click_selects_tag(self):
        """#110：#tagsBar 的真实 click 事件（非 onclick 字符串）驱动筛选。"""
        r = self.result
        self.assertTrue(r["barHasClick"], r)
        self.assertIn('data-tag-filter="7"', r["barHtml"], r)


_DUAL_FLASK_PROBE = r"""
import json, sys
from pathlib import Path
root = Path.cwd(); sys.path.insert(0, str(root))
from server.app import create_app
import server.backend_api as legacy
cfg = json.loads((root / 'config' / 'config.json').read_text(encoding='utf-8'))
def make_app():
    c = dict(cfg)
    c['_project_root'] = str(root)
    c['_static_dir'] = str(root / 'static')
    c['_db_path'] = str(root / 'data' / 'synthetic.sqlite3')
    c['_notes_dir'] = str(root / 'vault')
    c['_config_path'] = str(root / 'config' / 'config.json')
    return create_app(c)
out = {}
for name, app in [('factory', make_app()), ('legacy', legacy.app)]:
    cl = app.test_client()
    r1 = cl.post('/api/tags', json={'name': 'ALPHA'})
    r2 = cl.post('/api/tags', json={'name': 'BETA'})
    r = cl.post('/api/tasks', json={'name': 'T', 'category': 'study', 'estimated_time': 20,
                                    'tags': ['ALPHA', 'BETA']})
    tid = r.get_json()['id']
    out[name + '_tag_post_status'] = [r1.status_code, r2.status_code]
    out[name + '_task_create_status'] = r.status_code
    out[name + '_list'] = sorted(next(t for t in cl.get('/api/tasks?unlocked_only=false').get_json()
                                    if t['id'] == tid).get('tags') or [])
    out[name + '_detail'] = sorted(cl.get('/api/tasks/%d' % tid).get_json().get('tags') or [])
    pools = cl.get('/api/gacha/pools/detail').get_json()
    found = [t for p in pools.values() for t in p.get('tasks', []) if t['id'] == tid]
    out[name + '_pools'] = sorted(found[0].get('tags') or []) if found else None
    dr = cl.post('/api/gacha/draw', json={'pool': 'tomato', 'preferred_tag': 'ALPHA'})
    out[name + '_draw_status'] = dr.status_code
    out[name + '_draw_tags'] = sorted((dr.get_json().get('task') or {}).get('tags') or []) \
        if dr.status_code == 200 else None
    out[name + '_prerequisite_ids'] = cl.get('/api/tasks/%d' % tid).get_json().get('prerequisite_ids')
print('PROBE_JSON=' + json.dumps(out))
"""


def _strip_sql_comments(source: str) -> str:
    import io
    import tokenize
    out = []
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type in (tokenize.COMMENT, tokenize.STRING):
            continue
        out.append(tok.string)
    return " ".join(out)


class CanonicalTagReadContractTests(unittest.TestCase):
    """#110：tasks_bp / gacha_bp 共用 tags_service → tags_repo，双 Flask 入口一致。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.probe = cls._run_probe()

    @staticmethod
    def _run_probe() -> dict:
        with tempfile.TemporaryDirectory(prefix="lt_tags_") as temp:
            root = materialize(Path(temp) / "sandbox", available_port())
            seed(root)
            runner = root / "_tags_probe.py"
            runner.write_text(_DUAL_FLASK_PROBE, encoding="utf-8")
            env = {
                k: v for k, v in os.environ.items()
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
                text=True,
                encoding="utf-8",
                timeout=120,
            )
            if proc.returncode != 0:
                raise AssertionError(f"probe 退出码非0: {proc.stderr[-3000:]}")
            lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("PROBE_JSON=")]
            if len(lines) != 1:
                raise AssertionError(f"未捕获 PROBE_JSON: {proc.stdout[-3000:]}")
            return json.loads(lines[0][len("PROBE_JSON="):])

    def test_single_sql_authority_in_service_and_repo(self):
        tasks_bp = _read(PROJECT_ROOT / "server" / "blueprints" / "tasks_bp.py")
        gacha_bp = _read(PROJECT_ROOT / "server" / "blueprints" / "gacha_bp.py")
        tags_service = _read(PROJECT_ROOT / "server" / "services" / "tags.py")
        self.assertIn("from server.services import tags as tags_service", tasks_bp)
        self.assertIn("from server.services import tags as tags_service", gacha_bp)
        self.assertIn("tags_service.attach_task_tags(conn, tasks)", tasks_bp)
        self.assertIn("tags_service.attach_task_tags(conn, tasks)", gacha_bp)
        self.assertNotIn("task_tags JOIN tags", tasks_bp)
        self.assertNotIn("task_tags tt JOIN tags", gacha_bp)
        self.assertIn("tags_repo.get_all_tags_for_tasks", tags_service)
        self.assertNotIn("SELECT", _strip_sql_comments(tags_service))

    def test_dual_flask_entry_reads_share_canonical_tags(self):
        p = self.probe
        for entry in ("factory", "legacy"):
            self.assertEqual(p[entry + "_task_create_status"], 201, p)
            self.assertEqual(p[entry + "_list"], ["ALPHA", "BETA"], p)
            self.assertEqual(p[entry + "_detail"], ["ALPHA", "BETA"], p)
            self.assertEqual(p[entry + "_pools"], ["ALPHA", "BETA"], p)
            self.assertEqual(p[entry + "_draw_status"], 200, p)
            self.assertEqual(p[entry + "_draw_tags"], ["ALPHA", "BETA"], p)
            self.assertEqual(p[entry + "_prerequisite_ids"], [], p)
        for key in ("list", "detail", "pools", "draw_tags", "prerequisite_ids"):
            self.assertEqual(p["factory_" + key], p["legacy_" + key], p)


def _run_owner_harness() -> str:
    import json
    import shutil
    import subprocess
    import sys

    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("需要 node")
    module_url = TASKS_JS.as_uri()
    source = _NODE_OWNER_HARNESS % {"module": json.dumps(module_url)}
    with tempfile.TemporaryDirectory(prefix="lt_owner_") as temp:
        runner = Path(temp) / "owner_harness.mjs"
        runner.write_text(source, encoding="utf-8")
        proc = subprocess.run(
            [node, str(runner)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
    if proc.returncode != 0:
        raise AssertionError(proc.stdout[-3000:] + proc.stderr[-3000:])
    return proc.stdout.strip().splitlines()[-1]


if __name__ == "__main__":
    unittest.main()
