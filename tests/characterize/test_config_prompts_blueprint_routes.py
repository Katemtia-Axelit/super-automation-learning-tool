"""AR03-ROUTE-G03 / Issue #59-b —— 批次 B-b-1：配置域 + 提示词域的 **行为特征** 测试。

范围
----
配置域（``config_bp``，3 条路由）：

* ``GET  /api/config``          —— 脱敏视图（**绝不** 回显 API key）；
* ``POST /api/config/save``     —— 扁平字段落子对象 + **原子** 写入；
* ``GET  /api/export``          —— 只读快照（表清单固定）。

提示词域（``prompts_bp``，5 条路由）：

* ``GET  /api/prompts``                          —— 列出 ``.md``；
* ``GET  /api/prompts/<name>``                   —— 读取；
* ``PUT  /api/prompts/<name>``                   —— 保存（先备份）；
* ``GET  /api/prompts/<name>/backup/latest``     —— 最新备份；
* ``POST /api/prompts/<name>/restore-latest``    —— 用最新备份恢复。

红线
----
* 合成根（``TemporaryDirectory``）内的 DB / 配置 / 提示词目录；
* **绝不** 触碰 ``data/task_publisher.db*`` / ``src/notes/**`` /
  ``config/config.json``；
* 路径穿越（``..`` / 绝对路径 / 含 ``:``）必须被拒绝。

本文件是 **表征测试**（characterization）：锁定迁移后的 **既有** 行为，
不是新增行为。
"""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

_PROJECT_ROOT = _HERE.parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from sandbox_env import available_port, materialize, seed  # noqa: E402


def _build_sandbox():
    """铺一个合成根：复制 ``server/**`` 源码 + 铺底 schema。

    返回 ``(root, tempdir)`` —— 调用方负责 ``tempdir.cleanup()``。
    """
    temp = TemporaryDirectory(prefix="lt_b_b1_")
    root = materialize(Path(temp.name) / "sandbox", available_port())
    seed(root)
    return root, temp


def _make_cfg(root: Path):
    """构造只指向合成根的配置（``create_app`` 接受显式配置）。"""
    db_path = root / "data" / "synthetic.sqlite3"
    return {
        "server": {"host": "127.0.0.1", "port": 0, "debug": False},
        "obsidian": {"vault_path": "vault", "notes_directory": "vault"},
        "api": {"openai_api_key": "", "claude_api_key": ""},
        "database": {"task_db_path": str(db_path)},
        "_project_root": str(_PROJECT_ROOT),
        "_static_dir": str(root / "static"),
        "_db_path": str(db_path),
        "_notes_dir": str(root / "vault"),
        "_config_path": str(root / "config" / "config.json"),
        "_prompts_dir": str(root / "prompts"),
    }


class ConfigDomainTests(unittest.TestCase):
    """配置域 3 条路由的行为特征。"""

    def setUp(self):
        self.root, self._temp = _build_sandbox()
        self.addCleanup(self._temp.cleanup)
        (self.root / "prompts").mkdir(exist_ok=True)
        from server.app import create_app

        self.app = create_app(_make_cfg(self.root))
        self.client = self.app.test_client()

    def test_config_view_is_redacted(self):
        """``GET /api/config`` 只回布尔值，**绝不** 回显 key 本身。"""
        body = self.client.get("/api/config").get_json(force=True)
        self.assertNotIn("openai_api_key", body)
        self.assertNotIn("claude_api_key", body)
        self.assertIn("has_openai_key", body)
        self.assertIn("has_claude_key", body)
        self.assertIsInstance(body["has_openai_key"], bool)

    def test_config_save_merges_flat_fields_into_subobjects(self):
        """``POST /api/config/save`` 把扁平字段落进正确的子对象。"""
        response = self.client.post(
            "/api/config/save",
            json={"openai_api_key": "sk-b-b1", "bed_time": "23:30"},
        )
        self.assertEqual(response.status_code, 200)
        body = response.get_json(force=True)
        self.assertTrue(body.get("success"), body)

        written = json.loads(
            (self.root / "config" / "config.json").read_text(encoding="utf-8")
        )
        self.assertEqual(written["api"]["openai_api_key"], "sk-b-b1")
        self.assertEqual(written["obsidian"]["bed_time"], "23:30")

    def test_config_save_never_touches_production_config(self):
        """写入必须落在合成根 —— 生产 ``config/config.json`` 零触碰。"""
        self.client.post("/api/config/save", json={"model": "gpt-4o-mini"})
        configured = Path(str(self.app.config["_config_path"])).resolve()
        production = (_PROJECT_ROOT / "config" / "config.json").resolve()
        self.assertNotEqual(configured, production)
        self.assertTrue(
            str(configured).replace("\\", "/").startswith(
                str(self.root.resolve()).replace("\\", "/")
            )
        )

    def test_export_lists_the_fixed_table_set(self):
        """``GET /api/export`` 的表清单固定且是只读快照。"""
        body = self.client.get("/api/export").get_json(force=True)
        self.assertIn("exported_at", body)
        for table in ("tasks", "tags", "task_tags", "task_dependencies"):
            self.assertIn(table, body)

    def test_export_reflects_current_db_state(self):
        """导出反映 **当前** 库状态（写入后能看到新任务）。"""
        self.client.post("/api/tasks", json={"name": "EXPORT_B_B1_PROBE"})
        body = self.client.get("/api/export").get_json(force=True)
        self.assertTrue(
            any(t.get("name") == "EXPORT_B_B1_PROBE" for t in body.get("tasks", []))
        )


class PromptsDomainTests(unittest.TestCase):
    """提示词域 5 条路由的行为特征。"""

    def setUp(self):
        self.root, self._temp = _build_sandbox()
        self.addCleanup(self._temp.cleanup)
        self.prompts_dir = self.root / "prompts"
        self.prompts_dir.mkdir(exist_ok=True)
        (self.prompts_dir / "alpha.md").write_text("ALPHA BODY", encoding="utf-8")
        (self.prompts_dir / "beta.md").write_text("BETA BODY", encoding="utf-8")
        (self.prompts_dir / "ignore.txt").write_text("NOPE", encoding="utf-8")

        from server.app import create_app

        self.app = create_app(_make_cfg(self.root))
        self.client = self.app.test_client()

    def test_list_returns_only_markdown_files(self):
        """只列出 ``.md``（隐藏文件 / 非 ``.md`` 一律排除）。"""
        body = self.client.get("/api/prompts").get_json(force=True)
        names = sorted(item["name"] for item in body)
        self.assertEqual(names, ["alpha.md", "beta.md"])

    def test_read_returns_content(self):
        """``GET /api/prompts/<name>`` 返回内容。"""
        body = self.client.get("/api/prompts/alpha.md").get_json(force=True)
        self.assertEqual(body["name"], "alpha.md")
        self.assertEqual(body["content"], "ALPHA BODY")

    def test_read_missing_file_returns_404(self):
        """文件不存在 → 404。"""
        response = self.client.get("/api/prompts/nope.md")
        self.assertEqual(response.status_code, 404)

    def test_path_traversal_is_rejected(self):
        """路径穿越（``..``）→ 400，**绝不** 读到目录外的文件。"""
        response = self.client.get("/api/prompts/..%2F..%2Fconfig%2Fconfig.json")
        self.assertIn(response.status_code, (400, 404))

    def test_save_creates_a_backup(self):
        """``PUT`` 先备份再写。"""
        response = self.client.put(
            "/api/prompts/alpha.md", json={"content": "ALPHA V2"}
        )
        self.assertEqual(response.status_code, 200)
        body = response.get_json(force=True)
        self.assertTrue(body.get("saved"), body)
        self.assertIn("backup", body)

        backups = self.client.get(
            "/api/prompts/alpha.md/backup/latest"
        ).get_json(force=True)
        self.assertTrue(backups.get("exists"), backups)

        content = self.client.get("/api/prompts/alpha.md").get_json(force=True)
        self.assertEqual(content["content"], "ALPHA V2")

    def test_restore_latest_reverts_the_content(self):
        """``POST .../restore-latest`` 用最新备份还原内容。"""
        self.client.put("/api/prompts/alpha.md", json={"content": "ALPHA V2"})
        response = self.client.post("/api/prompts/alpha.md/restore-latest")
        self.assertEqual(response.status_code, 200)
        content = self.client.get("/api/prompts/alpha.md").get_json(force=True)
        self.assertEqual(content["content"], "ALPHA BODY")

    def test_restore_without_backup_returns_404(self):
        """没有备份 → 404（``无可用备份``）。"""
        response = self.client.post("/api/prompts/beta.md/restore-latest")
        self.assertEqual(response.status_code, 404)

    def test_prompts_writes_stay_inside_the_synthetic_root(self):
        """提示词写入只落在合成根内。"""
        self.client.put("/api/prompts/alpha.md", json={"content": "X"})
        prompts_dir = Path(str(self.app.config["_prompts_dir"])).resolve()
        self.assertTrue(
            str(prompts_dir).replace("\\", "/").startswith(
                str(self.root.resolve()).replace("\\", "/")
            )
        )
        self.assertFalse(
            os.path.exists(str(self.root / "prompts" / "alpha.md.tmp"))
        )


class SingleProviderTests(unittest.TestCase):
    """单一路由提供者：迁移后的域 **不得** 有第二个挂载点。"""

    def test_config_and_prompts_routes_are_owned_by_the_blueprints(self):
        """配置域 / 提示词域的路由 endpoint 必须属于对应 BP。"""
        root, temp = _build_sandbox()
        self.addCleanup(temp.cleanup)
        (root / "prompts").mkdir(exist_ok=True)

        from server.app import create_app

        app = create_app(_make_cfg(root))
        owners = {}
        for rule in app.url_map.iter_rules():
            for method in rule.methods - {"HEAD", "OPTIONS"}:
                owners[(rule.rule, method)] = rule.endpoint

        for key in (
            ("/api/config", "GET"),
            ("/api/config/save", "POST"),
            ("/api/export", "GET"),
            ("/api/prompts", "GET"),
            ("/api/prompts/<path:name>", "GET"),
            ("/api/prompts/<path:name>", "PUT"),
            ("/api/prompts/<path:name>/backup/latest", "GET"),
            ("/api/prompts/<path:name>/restore-latest", "POST"),
        ):
            self.assertIn(key, owners, key)
            endpoint = owners[key]
            self.assertTrue(
                endpoint.startswith(("config.", "prompts.")),
                f"{key} 的 endpoint 是 {endpoint}（期望由 config/prompts BP 提供）",
            )

    def test_compat_bridge_no_longer_lists_the_migrated_routes(self):
        """兼容桥的白名单 **不得** 再含已迁移的路由（否则会双挂载）。"""
        compat = (
            _PROJECT_ROOT / "server" / "app" / "legacy_compat.py"
        ).read_text(encoding="utf-8")
        self.assertNotIn('"/api/config"', compat)
        self.assertNotIn('"/api/export"', compat)
        self.assertNotIn('"/api/prompts"', compat)


if __name__ == "__main__":
    unittest.main()
