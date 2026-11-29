"""AR03-ROUTE-G03 / Issue #59-b —— 批次 B-b-3：Agent 域的 **行为特征** 测试。

范围
----
Agent 域（``agent_bp``，9 条路由）：

* ``GET  /api/agent/agents``                        —— 列出可用 Agent；
* ``GET  /api/agent/agents/<agent_id>/prompt``       —— 读取提示词；
* ``GET  /api/agent/files/raw``                     —— 列出 raw 域 ``.txt``；
* ``GET  /api/agent/files/raw/content``             —— 读取 raw ``.txt``；
* ``GET  /api/agent/files/vault``                   —— 列出 vault ``.md``；
* ``GET  /api/agent/files/vault/content``           —— 读取 vault ``.md``；
* ``POST /api/agent/process``                       —— 服务端直调 LLM（可选能力）；
* ``POST /api/agent/save-note``                     —— 🔒 **恒 403**；
* ``POST /api/agent/import-tasks``                  —— 解析产出并导入任务。

语义要点（迁移后 **更严格**，不是更宽松）
------------------------------------------
* ``save-note`` 的 403 禁令 **内建** 在 Blueprint 里（不再由兼容桥注入）
  ⇒ 桥退役后禁令依然成立；
* 路径穿越（``..`` / 绝对路径 / 越界扩展名）必须被拒绝；
* 无效 Agent → 404；提示词文件缺失 → 200 + ``exists: False``；
* ``import-tasks`` 解析失败 → 400；成功 → 写入任务。

红线
----
* 合成根（``TemporaryDirectory``）内的 DB / vault / prompts 目录；
* **绝不** 触碰 ``data/task_publisher.db*`` / ``src/notes/**`` /
  ``config/config.json``。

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
    temp = TemporaryDirectory(prefix="lt_b_b3_")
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
        "_raw_dir": str(root / "未分类"),
        "_classified_dir": str(root / "已分类"),
        "_config_path": str(root / "config" / "config.json"),
        "_prompts_dir": str(root / "prompts"),
    }


def _write_prompt(root: Path, name: str, body: str) -> Path:
    """在合成根的 prompts 目录里铺一个提示词文件。"""
    prompts = root / "prompts"
    prompts.mkdir(exist_ok=True)
    target = prompts / name
    target.write_text(body, encoding="utf-8")
    return target


class AgentVocabularyTests(unittest.TestCase):
    """``GET /api/agent/agents`` 的词表行为。"""

    def setUp(self):
        self.root, self._temp = _build_sandbox()
        self.addCleanup(self._temp.cleanup)
        from server.app import create_app

        self.app = create_app(_make_cfg(self.root))
        self.client = self.app.test_client()

    def test_agents_list_exposes_the_five_known_agents(self):
        """词表里至少有任务发布 Agent，且每项字段齐全。"""
        body = self.client.get("/api/agent/agents").get_json(force=True)
        self.assertIsInstance(body, list)
        ids = {item["id"] for item in body}
        self.assertIn("task_publisher", ids)
        for item in body:
            for key in ("id", "name", "desc", "input_type", "actions"):
                self.assertIn(key, item)

    def test_write_actions_are_labelled_as_unavailable(self):
        """写动作标签必须标明"本模式不可用"（AI 不得写 vault）。"""
        body = self.client.get("/api/agent/agents").get_json(force=True)
        publisher = next(
            item for item in body if item["id"] == "task_publisher"
        )
        labels = publisher["action_labels"]
        self.assertTrue(labels)
        for label in labels:
            self.assertIn("不可用", label)


class AgentPromptTests(unittest.TestCase):
    """``GET /api/agent/agents/<agent_id>/prompt`` 的行为。"""

    def setUp(self):
        self.root, self._temp = _build_sandbox()
        self.addCleanup(self._temp.cleanup)
        _write_prompt(self.root, "AI_assistant_prompt.md", "PROMPT BODY")
        from server.app import create_app

        self.app = create_app(_make_cfg(self.root))
        self.client = self.app.test_client()

    def test_unknown_agent_returns_404(self):
        """无效 Agent → 404 + ``error``。"""
        response = self.client.get("/api/agent/agents/no_such_agent/prompt")
        self.assertEqual(response.status_code, 404)
        self.assertIn("error", response.get_json(force=True))

    def test_missing_prompt_file_is_not_an_error(self):
        """提示词文件缺失 → 200 + ``exists: False``（**不是** 404）。"""
        response = self.client.get(
            "/api/agent/agents/knowledge_extractor/prompt"
        )
        self.assertEqual(response.status_code, 200)
        body = response.get_json(force=True)
        self.assertFalse(body["exists"])
        self.assertEqual(body["content"], "")

    def test_existing_prompt_file_is_returned(self):
        """提示词文件存在 → 200 + 正文。"""
        response = self.client.get("/api/agent/agents/task_publisher/prompt")
        self.assertEqual(response.status_code, 200)
        body = response.get_json(force=True)
        self.assertTrue(body["exists"])
        self.assertIn("PROMPT BODY", body["content"])


class AgentFileListingTests(unittest.TestCase):
    """raw / vault 文件清单与读取。"""

    def setUp(self):
        self.root, self._temp = _build_sandbox()
        self.addCleanup(self._temp.cleanup)
        vault = self.root / "vault"
        vault.mkdir(parents=True, exist_ok=True)
        raw = self.root / "未分类"
        classified = self.root / "已分类"
        raw.mkdir(parents=True, exist_ok=True)
        classified.mkdir(parents=True, exist_ok=True)
        (raw / "a.txt").write_text("RAW A", encoding="utf-8")
        (classified / "b.txt").write_text("RAW B", encoding="utf-8")
        (vault / "note.md").write_text("VAULT NOTE", encoding="utf-8")
        from server.app import create_app

        self.app = create_app(_make_cfg(self.root))
        self.client = self.app.test_client()

    def test_raw_listing_returns_txt_files(self):
        """raw 清单只列 ``.txt``。"""
        body = self.client.get("/api/agent/files/raw").get_json(force=True)
        names = [item["name"] for item in body["files"]]
        self.assertEqual(names, ["a.txt"])

    def test_raw_content_is_readable(self):
        """raw 正文可读。"""
        response = self.client.get(
            "/api/agent/files/raw/content?path=a.txt"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(force=True)["content"], "RAW A")

    def test_raw_content_rejects_path_traversal(self):
        """路径穿越 → 400，**绝不** 读到目录外的文件。"""
        response = self.client.get(
            "/api/agent/files/raw/content?path=../../config/config.json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.get_json(force=True))

    def test_raw_content_rejects_non_txt_extension(self):
        """越界扩展名（``.md``）→ 400。"""
        response = self.client.get(
            "/api/agent/files/raw/content?path=note.md"
        )
        self.assertEqual(response.status_code, 400)

    def test_vault_listing_returns_markdown_files(self):
        """vault 清单只列 ``.md``。"""
        body = self.client.get("/api/agent/files/vault").get_json(force=True)
        names = [item["name"] for item in body["files"]]
        self.assertEqual(names, ["note.md"])

    def test_vault_content_is_readable(self):
        """vault 正文可读。"""
        response = self.client.get(
            "/api/agent/files/vault/content?path=note.md"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json(force=True)["content"], "VAULT NOTE"
        )

    def test_vault_content_rejects_path_traversal(self):
        """vault 路径穿越 → 400。"""
        response = self.client.get(
            "/api/agent/files/vault/content?path=../config/config.json"
        )
        self.assertEqual(response.status_code, 400)

    def test_absolute_path_is_rejected(self):
        """绝对路径 → 400（不泄露本机路径）。"""
        response = self.client.get(
            "/api/agent/files/vault/content?path=C:\\Windows\\win.ini"
        )
        self.assertEqual(response.status_code, 400)


class SaveNoteProhibitionTests(unittest.TestCase):
    """🔒 ``POST /api/agent/save-note`` 的 403 禁令。"""

    def setUp(self):
        self.root, self._temp = _build_sandbox()
        self.addCleanup(self._temp.cleanup)
        from server.app import create_app

        self.app = create_app(_make_cfg(self.root))
        self.client = self.app.test_client()

    def test_save_note_returns_403(self):
        """写笔记 → **恒 403** + ``error``。"""
        response = self.client.post(
            "/api/agent/save-note", json={"content": "AI WROTE THIS"}
        )
        self.assertEqual(response.status_code, 403)
        self.assertIn("error", response.get_json(force=True))

    def test_save_note_writes_nothing(self):
        """禁令 **零副作用** —— vault 里不出现任何新文件。"""
        vault = self.root / "vault"
        before = sorted(p.name for p in vault.rglob("*")) if vault.exists() else []
        self.client.post(
            "/api/agent/save-note",
            json={"content": "AI WROTE THIS", "path": "note.md"},
        )
        after = sorted(p.name for p in vault.rglob("*")) if vault.exists() else []
        self.assertEqual(before, after)

    def test_save_note_prohibition_is_builtin_in_the_blueprint(self):
        """禁令 **内建** 在 Blueprint 里（不依赖兼容桥注入）。"""
        source = (
            _PROJECT_ROOT / "server" / "blueprints" / "agent_bp.py"
        ).read_text(encoding="utf-8")
        self.assertIn("save_note_blocked", source)

    def test_compat_bridge_no_longer_injects_the_prohibition(self):
        """兼容桥 **不得** 再注入该禁令（否则双实现）。"""
        compat = (
            _PROJECT_ROOT / "server" / "app" / "legacy_compat.py"
        ).read_text(encoding="utf-8")
        self.assertNotIn("/api/agent/save-note", compat)


class ImportTasksTests(unittest.TestCase):
    """``POST /api/agent/import-tasks`` 的导入行为。"""

    def setUp(self):
        self.root, self._temp = _build_sandbox()
        self.addCleanup(self._temp.cleanup)
        from server.app import create_app

        self.app = create_app(_make_cfg(self.root))
        self.client = self.app.test_client()

    def test_unparsable_output_returns_400(self):
        """产出不是 JSON → 400 + ``error``。"""
        response = self.client.post(
            "/api/agent/import-tasks", json={"output": "not json at all"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.get_json(force=True))

    def test_import_creates_tasks(self):
        """合法产出 → 导入任务并返回计数。"""
        payload = {
            "tasks": [
                {"name": "IMPORTED_BY_B_B3", "difficulty": "低"},
            ]
        }
        response = self.client.post(
            "/api/agent/import-tasks",
            json={"output": "```json\n" + json.dumps(payload) + "\n```"},
        )
        self.assertEqual(response.status_code, 200)
        body = response.get_json(force=True)
        self.assertEqual(body["imported"], 1)

        listing = self.client.get("/api/tasks").get_json(force=True)
        self.assertTrue(
            any(t.get("name") == "IMPORTED_BY_B_B3" for t in listing)
        )


class AgentProcessTests(unittest.TestCase):
    """``POST /api/agent/process`` 的参数校验（**不** 触发真实网络调用）。"""

    def setUp(self):
        self.root, self._temp = _build_sandbox()
        self.addCleanup(self._temp.cleanup)
        _write_prompt(self.root, "AI_assistant_prompt.md", "PROMPT BODY")
        from server.app import create_app

        self.app = create_app(_make_cfg(self.root))
        self.client = self.app.test_client()

    def test_invalid_agent_returns_400(self):
        """无效 Agent → 400。"""
        response = self.client.post(
            "/api/agent/process", json={"agent": "nope", "text": "x"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.get_json(force=True))

    def test_text_agent_requires_text(self):
        """``text`` 型 Agent 缺文本 → 400。"""
        response = self.client.post(
            "/api/agent/process", json={"agent": "task_publisher", "text": ""}
        )
        self.assertEqual(response.status_code, 400)

    def test_missing_api_key_fails_closed(self):
        """无 API key → fail-closed（**不** 发起网络调用）。"""
        response = self.client.post(
            "/api/agent/process",
            json={"agent": "task_publisher", "text": "创建三个学习任务"},
        )
        self.assertGreaterEqual(response.status_code, 400)
        self.assertIn("error", response.get_json(force=True))


class SingleProviderTests(unittest.TestCase):
    """单一路由提供者：Agent 域 **不得** 有第二个挂载点。"""

    def test_agent_routes_are_owned_by_the_blueprint(self):
        """Agent 域的路由 endpoint 必须属于 ``agent`` BP。"""
        root, temp = _build_sandbox()
        self.addCleanup(temp.cleanup)

        from server.app import create_app

        app = create_app(_make_cfg(root))
        owners = {}
        for rule in app.url_map.iter_rules():
            for method in rule.methods - {"HEAD", "OPTIONS"}:
                owners[(rule.rule, method)] = rule.endpoint

        for key in (
            ("/api/agent/agents", "GET"),
            ("/api/agent/agents/<agent_id>/prompt", "GET"),
            ("/api/agent/files/raw", "GET"),
            ("/api/agent/files/raw/content", "GET"),
            ("/api/agent/files/vault", "GET"),
            ("/api/agent/files/vault/content", "GET"),
            ("/api/agent/process", "POST"),
            ("/api/agent/save-note", "POST"),
            ("/api/agent/import-tasks", "POST"),
        ):
            self.assertIn(key, owners, key)
            self.assertTrue(
                owners[key].startswith("agent."),
                f"{key} 的 endpoint 是 {owners[key]}（期望由 agent BP 提供）",
            )

    def test_legacy_backend_api_no_longer_owns_agent_routes(self):
        """legacy 单体 **不得** 再持有这 9 条路由。"""
        source = (
            _PROJECT_ROOT / "server" / "backend_api.py"
        ).read_text(encoding="utf-8")
        for rule in (
            "/api/agent/agents",
            "/api/agent/files/raw",
            "/api/agent/files/vault",
            "/api/agent/process",
            "/api/agent/save-note",
            "/api/agent/import-tasks",
        ):
            self.assertNotIn(f"@app.route('{rule}'", source)

    def test_compat_bridge_no_longer_lists_the_agent_prefix(self):
        """兼容桥的白名单 **不得** 再含 ``/api/agent/``（否则双挂载）。"""
        compat = (
            _PROJECT_ROOT / "server" / "app" / "legacy_compat.py"
        ).read_text(encoding="utf-8")
        self.assertNotIn('"/api/agent/"', compat)

    def test_llm_client_does_not_import_the_legacy_monolith(self):
        """``llm_client`` **不得** import legacy ``backend_api``（避免循环依赖）。"""
        source = (
            _PROJECT_ROOT / "server" / "ai" / "llm_client.py"
        ).read_text(encoding="utf-8")
        self.assertNotIn("import backend_api", source)
        self.assertNotIn("from server import backend_api", source)
        self.assertNotIn("from server.backend_api", source)

    def test_agent_service_does_not_import_the_legacy_monolith(self):
        """``services.agent`` **不得** import legacy ``backend_api``。"""
        source = (
            _PROJECT_ROOT / "server" / "services" / "agent.py"
        ).read_text(encoding="utf-8")
        self.assertNotIn("import backend_api", source)
        self.assertNotIn("from server import backend_api", source)
        self.assertNotIn("from server.backend_api", source)

    def test_agent_blueprint_does_not_import_the_legacy_monolith(self):
        """``blueprints.agent_bp`` **不得** import legacy ``backend_api``。"""
        source = (
            _PROJECT_ROOT / "server" / "blueprints" / "agent_bp.py"
        ).read_text(encoding="utf-8")
        self.assertNotIn("import backend_api", source)
        self.assertNotIn("from server import backend_api", source)
        self.assertNotIn("from server.backend_api", source)

    def test_synthetic_root_is_isolated_from_production_data(self):
        """合成根 **绝不** 落在生产数据路径上。"""
        root, temp = _build_sandbox()
        self.addCleanup(temp.cleanup)
        production = (_PROJECT_ROOT / "data").resolve()
        self.assertNotEqual(str(root.resolve()), str(production))
        self.assertFalse(
            str(root.resolve()).startswith(str(production))
        )


if __name__ == "__main__":
    unittest.main()
