"""#142 知识根外置 —— 合成外部根 / 新旧字段优先级 / 双入口一致性契约。

全程只用 ``tempfile.TemporaryDirectory`` 与 ``sandbox_env`` 合成根；
**绝不** 读取真实 ``src/notes/**``、``data/**`` 或 ``config/config.json``，
**绝不** 复制、移动、上传或删除真实资料。

覆盖：
1. ``server.app.config`` 是唯一解析 owner；显式 ``knowledge_root`` 优先且不追加
   第二层 ``vault``；旧 ``notes_directory`` / ``vault_path`` 保持原路径语义；
   显式/默认合并分离；相对/绝对路径；无效显式配置明确报错（fail closed）。
2. 项目内无 ``src/notes`` 时，Factory / Legacy 同一合成配置下解析结果与
   知识列表/图谱/笔记、Agent 分类与提示词、prompts 读写、越界拒绝完全一致。
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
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

from server.app import config as kr_config
from server.app.config import (  # noqa: E402
    ConfigPathError,
    DEFAULT_CONFIG,
    PROJECT_ROOT,
    load_config,
    resolve_knowledge_root,
)


def _external_cfg(external_root: Path, db_path: Path) -> dict:
    """构造只指向合成外部根与合成 DB 的显式配置（不调用 load_config）。"""
    return {
        "server": {"host": "127.0.0.1", "port": 0, "debug": False},
        "knowledge_root": str(external_root),
        "obsidian": {
            "vault_path": "legacy/vault",
            "notes_directory": "legacy/notes",
        },
        "api": {"openai_api_key": "", "claude_api_key": ""},
        "database": {"task_db_path": str(db_path)},
        "_project_root": str(_PROJECT_ROOT),
        "_static_dir": str(_PROJECT_ROOT / "static"),
        "_db_path": str(db_path),
        "_config_path": str(external_root.parent / "config.json"),
        "_knowledge_root": str(external_root),
        "_knowledge_root_source": "knowledge_root",
        "_notes_dir": str(external_root / "vault"),
        "_prompts_dir": str(external_root / "prompts"),
        "_raw_dir": str(external_root / "未分类"),
        "_classified_dir": str(external_root / "已分类"),
    }


def _seed_external_root(root: Path) -> None:
    """铺合成外部知识根内容（全部 synthetic-only）。"""
    vault = root / "vault"
    prompts = root / "prompts"
    raw = root / "未分类"
    classified = root / "已分类"
    for directory in (vault, prompts, raw, classified):
        directory.mkdir(parents=True, exist_ok=True)
    (vault / "知识点").mkdir(parents=True, exist_ok=True)
    (vault / "知识点" / "数学").mkdir(parents=True, exist_ok=True)
    (vault / "知识点" / "数学" / "极限.md").write_text(
        "# 合成极限笔记\nSYNTHETIC_NOTE_BODY", encoding="utf-8"
    )
    (vault / "README.md").write_text("SYNTHETIC_VAULT_ROOT", encoding="utf-8")
    (prompts / "AI_assistant_prompt.md").write_text(
        "SYNTHETIC_PROMPT_BODY", encoding="utf-8"
    )
    (raw / "raw.txt").write_text("SYNTHETIC_RAW_BODY", encoding="utf-8")
    (classified / "done.txt").write_text("SYNTHETIC_CLASSIFIED_BODY", encoding="utf-8")
    # 越界诱饵：位于知识根之外，任何越界读取都不得命中它。
    (root.parent / "outside_secret.md").write_text(
        "SYNTHETIC_OUTSIDE_SECRET", encoding="utf-8"
    )


def _default_config():
    """返回干净的 DEFAULT_CONFIG 深拷贝（避免单测间共享 dict 污染）。"""
    return copy.deepcopy(DEFAULT_CONFIG)


class KnowledgeRootResolutionTests(unittest.TestCase):
    """``server.app.config`` 唯一解析 owner 的字段优先级与 fail-closed 行为。"""

    def test_explicit_knowledge_root_wins_and_does_not_append_vault_twice(self):
        with TemporaryDirectory(prefix="lt_kr_explicit_") as tmp:
            root = Path(tmp) / "ext_knowledge"
            loaded = {
                "knowledge_root": str(root),
                "obsidian": {
                    "notes_directory": "legacy/notes",
                    "vault_path": "legacy/vault",
                },
            }
            cfg = _default_config()
            cfg.update(loaded)
            derived = resolve_knowledge_root(cfg, loaded)
            self.assertEqual(derived["_knowledge_root"], str(root))
            self.assertEqual(derived["_knowledge_root_source"], "knowledge_root")
            self.assertEqual(derived["_notes_dir"], str(root / "vault"))
            self.assertNotEqual(derived["_notes_dir"], str(root / "vault" / "vault"))
            self.assertEqual(derived["_prompts_dir"], str(root / "prompts"))
            self.assertEqual(derived["_raw_dir"], str(root / "未分类"))
            self.assertEqual(derived["_classified_dir"], str(root / "已分类"))

    def test_explicit_knowledge_root_relative_path_resolves_from_project_root(self):
        loaded = {"knowledge_root": "ai_workspace/synthetic_knowledge"}
        cfg = _default_config()
        cfg.update(loaded)
        derived = resolve_knowledge_root(cfg, loaded)
        root = os.path.join(PROJECT_ROOT, "ai_workspace", "synthetic_knowledge")
        self.assertEqual(derived["_knowledge_root"], root)
        self.assertEqual(derived["_notes_dir"], os.path.join(root, "vault"))
        self.assertEqual(derived["_knowledge_root_source"], "knowledge_root")

    def test_legacy_notes_directory_wins_over_vault_path_without_appending_vault(self):
        loaded = {"obsidian": {
            "notes_directory": "custom/notes",
            "vault_path": "custom/vault",
        }}
        cfg = _default_config()
        cfg["obsidian"].update(loaded["obsidian"])
        derived = resolve_knowledge_root(cfg, loaded)
        self.assertEqual(derived["_knowledge_root_source"], "obsidian")
        self.assertEqual(
            derived["_notes_dir"], os.path.join(PROJECT_ROOT, "custom", "notes")
        )
        self.assertFalse(derived["_notes_dir"].endswith(os.path.join("notes", "vault")))
        self.assertEqual(
            derived["_prompts_dir"], os.path.join(PROJECT_ROOT, "src", "notes", "prompts")
        )

    def test_legacy_vault_path_and_default_keep_existing_semantics(self):
        only_vault = {"obsidian": {"vault_path": "src/notes/vault"}}
        cfg = _default_config()
        cfg["obsidian"].update(only_vault["obsidian"])
        derived = resolve_knowledge_root(cfg, only_vault)
        self.assertEqual(
            derived["_notes_dir"], os.path.join(PROJECT_ROOT, "src", "notes", "vault")
        )
        self.assertEqual(derived["_knowledge_root_source"], "obsidian")

        defaults = resolve_knowledge_root(_default_config(), {})
        self.assertEqual(
            defaults["_notes_dir"], os.path.join(PROJECT_ROOT, "src", "notes", "vault")
        )
        self.assertEqual(defaults["_knowledge_root_source"], "default")
        self.assertEqual(
            defaults["_prompts_dir"], os.path.join(PROJECT_ROOT, "src", "notes", "prompts")
        )

    def test_explicit_null_knowledge_root_raises_config_path_error(self):
        """显式 null 不等于缺字段：必须 fail closed，绝不回落 src/notes。"""
        loaded = {"knowledge_root": None}
        cfg = _default_config()
        cfg["knowledge_root"] = None
        with self.assertRaises(ConfigPathError):
            resolve_knowledge_root(cfg, loaded)
        with self.assertRaises(ConfigPathError):
            resolve_knowledge_root(cfg)

        original_path = kr_config.config_path
        with TemporaryDirectory(prefix="lt_kr_null_") as tmp:
            cfg_file = Path(tmp) / "config.json"
            cfg_file.write_text(
                json.dumps({"knowledge_root": None}, ensure_ascii=False),
                encoding="utf-8",
            )
            kr_config.config_path = lambda: str(cfg_file)
            try:
                with self.assertRaises(ConfigPathError):
                    load_config()
            finally:
                kr_config.config_path = original_path

    def test_invalid_explicit_paths_fail_closed(self):
        cases = [
            ("knowledge_root", None),
            ("knowledge_root", ""),
            ("knowledge_root", "   "),
            ("knowledge_root", 123),
            ("knowledge_root", []),
            ("knowledge_root", "http://remote.example/notes"),
            ("knowledge_root", "file://C:/notes"),
            ("knowledge_root", "//remote-host/share/notes"),
            ("knowledge_root", r"\\?\C:\notes"),
            ("knowledge_root", "C:notes"),
            ("knowledge_root", "../outside_root"),
            ("knowledge_root", "bad\0path"),
            ("obsidian.notes_directory", "//remote-host/share/vault"),
            ("obsidian.vault_path", r"..\outside_vault"),
        ]
        for field, bad_value in cases:
            with self.subTest(field=field, value=bad_value):
                loaded = {}
                if field == "knowledge_root":
                    loaded["knowledge_root"] = bad_value
                else:
                    loaded["obsidian"] = {field.split(".", 1)[1]: bad_value}
                cfg = _default_config()
                for top, value in loaded.items():
                    if isinstance(value, dict):
                        cfg[top].update(value)
                    else:
                        cfg[top] = value
                with self.assertRaises(ConfigPathError):
                    resolve_knowledge_root(cfg, loaded)
                with self.assertRaises(ConfigPathError):
                    resolve_knowledge_root(cfg)

    def test_missing_knowledge_root_uses_legacy_priority(self):
        """缺字段才回落旧字段/默认优先级，且保持原有路径语义。"""
        notes_wins = {
            "obsidian": {
                "notes_directory": "custom/notes",
                "vault_path": "custom/vault",
            }
        }
        cfg = _default_config()
        cfg["obsidian"].update(notes_wins["obsidian"])
        derived = resolve_knowledge_root(cfg, notes_wins)
        self.assertEqual(derived["_knowledge_root_source"], "obsidian")
        self.assertEqual(
            derived["_notes_dir"], os.path.join(PROJECT_ROOT, "custom", "notes")
        )
        self.assertEqual(
            derived["_knowledge_root"], os.path.join(PROJECT_ROOT, "src", "notes")
        )
        self.assertEqual(
            derived["_prompts_dir"], os.path.join(PROJECT_ROOT, "src", "notes", "prompts")
        )
        self.assertEqual(
            derived["_raw_dir"], os.path.join(PROJECT_ROOT, "src", "notes", "未分类")
        )

        defaults = resolve_knowledge_root(_default_config(), {})
        self.assertEqual(defaults["_knowledge_root_source"], "default")
        self.assertEqual(
            defaults["_notes_dir"], os.path.join(PROJECT_ROOT, "src", "notes", "vault")
        )

    def test_load_config_invalid_explicit_value_does_not_fallback(self):
        original_path = kr_config.config_path
        with TemporaryDirectory(prefix="lt_kr_badval_") as tmp:
            cfg_file = Path(tmp) / "config.json"
            for bad in (None, "", "../outside", "http://remote.example/notes"):
                with self.subTest(value=bad):
                    cfg_file.write_text(
                        json.dumps({"knowledge_root": bad}, ensure_ascii=False),
                        encoding="utf-8",
                    )
                    kr_config.config_path = lambda: str(cfg_file)
                    try:
                        with self.assertRaises(ConfigPathError):
                            load_config()
                    finally:
                        kr_config.config_path = original_path

    def test_load_config_missing_file_keeps_default_compatibility(self):
        """配置文件不存在时保留默认兼容（缺字段语义）。"""
        original_path = kr_config.config_path
        with TemporaryDirectory(prefix="lt_kr_missing_") as tmp:
            missing = Path(tmp) / "nonexistent.json"
            kr_config.config_path = lambda: str(missing)
            try:
                cfg = load_config()
            finally:
                kr_config.config_path = original_path
        self.assertFalse(missing.exists())
        self.assertEqual(cfg["_knowledge_root_source"], "default")
        self.assertEqual(
            cfg["_notes_dir"], os.path.join(PROJECT_ROOT, "src", "notes", "vault")
        )
        self.assertEqual(
            cfg["_knowledge_root"], os.path.join(PROJECT_ROOT, "src", "notes")
        )

    def test_load_config_existing_directory_fails_closed(self):
        """存在但不是普通文件（目录）→ ConfigPathError，绝不回落默认。"""
        original_path = kr_config.config_path
        with TemporaryDirectory(prefix="lt_kr_nonregular_") as tmp:
            dir_cfg = Path(tmp) / "config_dir.json"
            dir_cfg.mkdir()
            kr_config.config_path = lambda: str(dir_cfg)
            try:
                with self.assertRaises(ConfigPathError) as ctx:
                    load_config()
                self.assertNotIn("SYNTHETIC", str(ctx.exception))
            finally:
                kr_config.config_path = original_path

    def test_load_config_unreadable_corrupt_and_non_object_fail_closed(self):
        """存在但不可读 / 坏 JSON / 顶层非对象 → ConfigPathError，不泄露配置正文。"""
        import builtins

        sentinel = "SYNTHETIC_SECRET_SENTINEL_DO_NOT_LEAK"
        original_path = kr_config.config_path
        original_open = builtins.open
        with TemporaryDirectory(prefix="lt_kr_badcfg_") as tmp:
            cfg_file = Path(tmp) / "config.json"
            # 1) 存在但不可读（替身模拟 OSError，避免 Windows chmod 不可靠）
            cfg_file.write_text(
                json.dumps({"knowledge_root": sentinel}, ensure_ascii=False),
                encoding="utf-8",
            )
            kr_config.config_path = lambda: str(cfg_file)
            cfg_path_str = str(cfg_file)

            def _deny_open(file, *args, **kwargs):
                if str(file) == cfg_path_str:
                    raise OSError("synthetic unreadable config")
                return original_open(file, *args, **kwargs)

            builtins.open = _deny_open
            try:
                with self.assertRaises(ConfigPathError) as ctx:
                    load_config()
                self.assertNotIn(sentinel, str(ctx.exception))
            finally:
                builtins.open = original_open

            # 2) 坏 JSON
            cfg_file.write_text("{not json " + sentinel, encoding="utf-8")
            try:
                with self.assertRaises(ConfigPathError) as ctx:
                    load_config()
                self.assertNotIn(sentinel, str(ctx.exception))
            finally:
                kr_config.config_path = original_path

            # 3) 顶层非对象
            for raw in ("[1, 2, 3]", '"' + sentinel + '"'):
                with self.subTest(raw=raw):
                    cfg_file.write_text(raw, encoding="utf-8")
                    kr_config.config_path = lambda: str(cfg_file)
                    try:
                        with self.assertRaises(ConfigPathError) as ctx:
                            load_config()
                        self.assertNotIn(sentinel, str(ctx.exception))
                    finally:
                        kr_config.config_path = original_path

    def test_load_config_reads_synthetic_config_file_only(self):
        """``load_config`` 的子对象与派生路径来自同一 owner（不触碰真实 config）。"""
        original_path = kr_config.config_path
        with TemporaryDirectory(prefix="lt_kr_loadcfg_") as tmp:
            cfg_file = Path(tmp) / "config.json"
            cfg_file.write_text(
                json.dumps({
                    "knowledge_root": str(Path(tmp) / "external"),
                    "obsidian": {"notes_directory": "ignored/notes"},
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            kr_config.config_path = lambda: str(cfg_file)
            try:
                cfg = load_config()
            finally:
                kr_config.config_path = original_path
        self.assertEqual(cfg["_knowledge_root"], str(Path(tmp) / "external"))
        self.assertEqual(cfg["_knowledge_root_source"], "knowledge_root")
        self.assertEqual(cfg["_notes_dir"], str(Path(tmp) / "external" / "vault"))
        self.assertEqual(cfg["obsidian"]["notes_directory"], "ignored/notes")
        for derived in ("_knowledge_root", "_notes_dir", "_prompts_dir",
                        "_raw_dir", "_classified_dir"):
            self.assertTrue(os.path.isabs(cfg[derived]), derived)


class ExternalRootDualEntrypointTests(unittest.TestCase):
    """无 ``src/notes`` 时 Factory / Legacy 同一外部根配置的行为一致性。"""

    @classmethod
    def setUpClass(cls):
        cls._tmp = TemporaryDirectory(prefix="lt_kr_dual_")
        cls.base = Path(cls._tmp.name)
        cls.external_root = cls.base / "external_knowledge"
        cls.external_root.mkdir()
        _seed_external_root(cls.external_root)
        cls.port = available_port()
        cls.sandbox = materialize(cls.base / "runtime", cls.port)
        seed(cls.sandbox)
        cls.app_cfg = _external_cfg(cls.external_root, cls.sandbox / "data" / "synthetic.sqlite3")

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _install_external_config_into_sandbox(self, mode: str):
        cfg = json.loads((self.sandbox / "config" / "config.json").read_text(encoding="utf-8"))
        cfg["knowledge_root"] = str(self.external_root)
        (self.sandbox / "config" / "config.json").write_text(
            json.dumps(cfg, ensure_ascii=False), encoding="utf-8"
        )
        # 复制解析后的 server 源码到合成根（只复制 .py，不触碰生产数据）。
        import shutil
        source_server = _PROJECT_ROOT / "server"
        target_server = self.sandbox / "server"
        for py in source_server.rglob("*.py"):
            rel = py.relative_to(source_server)
            dest = target_server / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(py, dest, follow_symlinks=False)

    def test_factory_and_legacy_agree_on_all_knowledge_and_prompt_surfaces(self):
        from flask import Flask
        import runpy

        self._install_external_config_into_sandbox("both")
        probes = [
            ("GET", "/api/knowledge/categories", None),
            ("GET", "/api/knowledge/points", None),
            ("GET", "/api/knowledge/graph", None),
            ("GET", "/api/knowledge/notes", None),
            ("GET", "/api/knowledge/note/README.md", None),
            ("GET", "/api/knowledge/note-content/README.md", None),
            ("GET", "/api/knowledge/point-detail/数学/极限", None),
            ("POST", "/api/knowledge/open-in-obsidian", {"file_path": "../outside_secret.md"}),
            ("GET", "/api/agent/agents", None),
            ("GET", "/api/agent/agents/task_publisher/prompt", None),
            ("GET", "/api/agent/files/raw", None),
            ("GET", "/api/agent/files/raw/content?path=raw.txt", None),
            ("GET", "/api/agent/files/raw?subdir=已分类", None),
            ("GET", "/api/agent/files/raw/content?path=已分类/done.txt", None),
            ("GET", "/api/agent/files/vault", None),
            ("GET", "/api/agent/files/vault/content?path=README.md", None),
            ("GET", "/api/prompts", None),
            ("GET", "/api/prompts/AI_assistant_prompt.md", None),
        ]
        results = {}
        for mode in ("factory", "legacy"):
            with self.subTest(mode=mode):
                # 每个模式独立子进程：隔离 Flask 全局与配置加载状态。
                scanner = r'''
import json, os, runpy, sys
from flask import Flask
Flask.run = lambda self, *args, **kwargs: None
root = sys.argv[1]
mode = sys.argv[2]
probes = json.loads(sys.argv[3])
sys.path.insert(0, root)
if mode == "legacy":
    app = runpy.run_path(os.path.join(root, "server", "backend_api.py"),
                         run_name="legacy_probe")["app"]
else:
    from server.app import create_app
    app = create_app()
derived = {k: app.config.get(k) for k in (
    "_knowledge_root", "_knowledge_root_source", "_notes_dir",
    "_prompts_dir", "_raw_dir", "_classified_dir")}
client = app.test_client()
out = []
for method, path, body in probes:
    if method == "GET":
        r = client.get(path)
    else:
        r = client.post(path, json=body)
    try:
        payload = r.get_json()
    except Exception:
        payload = None
    if payload is None:
        payload = {"__text__": r.get_data(as_text=True)}
    out.append([method, path, r.status_code, payload])
print("PROBE=" + json.dumps({"derived": derived, "responses": out}, ensure_ascii=False))
'''
                import subprocess
                env = {
                    k: v for k, v in os.environ.items()
                    if k.upper() not in {"PYTHONPATH", "PYTHONHOME"}
                }
                env["PYTHONUTF8"] = "1"
                env["PYTHONIOENCODING"] = "utf-8"
                env["PYTHONDONTWRITEBYTECODE"] = "1"
                proc = subprocess.run(
                    [sys.executable, "-c", scanner, str(self.sandbox), mode,
                     json.dumps(probes, ensure_ascii=False)],
                    cwd=str(self.sandbox), env=env, capture_output=True,
                    text=True, encoding="utf-8", timeout=60,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
                line = next(
                    l for l in proc.stdout.splitlines() if l.startswith("PROBE=")
                )
                results[mode] = json.loads(line[len("PROBE="):])

        self.assertEqual(results["factory"]["derived"], results["legacy"]["derived"])
        derived = results["factory"]["derived"]
        self.assertEqual(derived["_knowledge_root"], str(self.external_root))
        self.assertEqual(derived["_knowledge_root_source"], "knowledge_root")
        self.assertEqual(derived["_notes_dir"], str(self.external_root / "vault"))
        self.assertEqual(derived["_prompts_dir"], str(self.external_root / "prompts"))
        self.assertEqual(results["factory"]["responses"], results["legacy"]["responses"])

        # 关键正向断言：列表 / 图谱 / 分类 / 笔记 / 提示词确实来自外部根，
        # 且越界请求被拒绝。
        responses = {
            (m, p): (status, payload)
            for m, p, status, payload in results["factory"]["responses"]
        }
        self.assertEqual(
            responses[("GET", "/api/knowledge/note/README.md")][1]["content"],
            "SYNTHETIC_VAULT_ROOT",
        )
        self.assertIn(
            "SYNTHETIC_NOTE_BODY",
            responses[("GET", "/api/knowledge/point-detail/数学/极限")][1]["content"],
        )
        self.assertIn(
            "SYNTHETIC_RAW_BODY",
            responses[("GET", "/api/agent/files/raw/content?path=raw.txt")][1]["content"],
        )
        self.assertIn(
            "SYNTHETIC_CLASSIFIED_BODY",
            responses[("GET", "/api/agent/files/raw/content?path=已分类/done.txt")][1]["content"],
        )
        self.assertIn(
            "SYNTHETIC_VAULT_ROOT",
            responses[("GET", "/api/agent/files/vault/content?path=README.md")][1]["content"],
        )
        self.assertIn(
            "SYNTHETIC_PROMPT_BODY",
            responses[("GET", "/api/prompts/AI_assistant_prompt.md")][1]["content"],
        )
        self.assertEqual(
            responses[("GET", "/api/knowledge/graph")][0], 200
        )
        self.assertEqual(
            responses[("GET", "/api/knowledge/categories")][0], 200
        )
        self.assertIn(
            responses[("POST", "/api/knowledge/open-in-obsidian")][0], (400, 404)
        )
        self.assertNotIn(
            "SYNTHETIC_OUTSIDE_SECRET",
            json.dumps(results["factory"]["responses"], ensure_ascii=False),
        )

    def test_negative_paths_and_prompt_writes_are_contained_to_external_root(self):
        from server.app import create_app

        app = create_app(self.app_cfg)
        client = app.test_client()
        negative = [
            ("GET", "/api/agent/files/raw/content?path=../outside_secret.md", 400),
            ("GET", "/api/agent/files/raw/content?path=../../outside_secret.md", 400),
            ("GET", "/api/agent/files/vault/content?path=../outside_secret.md", 400),
            ("GET", "/api/agent/files/vault/content?path=C:\\Windows\\win.ini", 400),
            ("GET", "/api/agent/files/raw?subdir=../", 200),
            ("GET", "/api/agent/files/vault?subject=../", 200),
            ("GET", "/api/prompts/..%2Foutside_secret.md", (400, 404)),
            ("PUT", "/api/prompts/..%2Foutside_secret.md", (400, 404)),
            ("GET", "/api/knowledge/note/..%2Foutside_secret.md", (400, 404)),
        ]
        for method, path, expected in negative:
            with self.subTest(method=method, path=path):
                if method == "GET":
                    response = client.get(path)
                else:
                    response = client.put(path, json={"content": "SHOULD_NOT_WRITE"})
                allowed = expected if isinstance(expected, tuple) else (expected,)
                self.assertIn(response.status_code, allowed)
                self.assertNotIn(
                    "SYNTHETIC_OUTSIDE_SECRET", response.get_data(as_text=True)
                )

        # 已知越界诱饵文件未被写入/读取。
        self.assertEqual(
            (self.external_root.parent / "outside_secret.md").read_text(encoding="utf-8"),
            "SYNTHETIC_OUTSIDE_SECRET",
        )
        # save-note 恒 403 且外部根零写入。
        response = client.post(
            "/api/agent/save-note", json={"filename": "pwn.md", "content": "NOPE"}
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse((self.external_root / "vault" / "pwn.md").exists())

        # prompts 读写与备份/恢复只落外部根。
        put = client.put(
            "/api/prompts/AI_assistant_prompt.md", json={"content": "SYNTHETIC_PROMPT_V2"}
        )
        self.assertEqual(put.status_code, 200)
        self.assertEqual(
            (self.external_root / "prompts" / "AI_assistant_prompt.md").read_text(encoding="utf-8"),
            "SYNTHETIC_PROMPT_V2",
        )
        latest = client.get("/api/prompts/AI_assistant_prompt.md/backup/latest")
        self.assertEqual(latest.status_code, 200)
        restored = client.post("/api/prompts/AI_assistant_prompt.md/restore-latest")
        self.assertEqual(restored.status_code, 200)
        self.assertEqual(
            (self.external_root / "prompts" / "AI_assistant_prompt.md").read_text(encoding="utf-8"),
            "SYNTHETIC_PROMPT_BODY",
        )


# Child-process probe: real Factory and Legacy entrypoints against a pure
# source-only synthetic fixture.  Every config file touched lives under the
# sandbox's cases/ directory; no real config/notes/data is ever opened.
_DUAL_SAVE_PROBE = r'''
import json, os, runpy, sys
from pathlib import Path

root = sys.argv[1]
mode = sys.argv[2]
cases = json.loads(sys.argv[3])
sys.path.insert(0, root)
from server.app import config as cfgmod
cfgmod.PROJECT_ROOT = root
cfgmod.config_path = lambda: os.path.join(root, "config", "config.json")
if mode == "legacy":
    app = runpy.run_path(
        os.path.join(root, "server", "backend_api.py"), run_name="legacy_probe"
    )["app"]
else:
    from server.app import create_app
    app = create_app()
endpoint = None
for rule in app.url_map.iter_rules():
    if rule.rule == "/api/config/save" and "POST" in rule.methods:
        endpoint = rule.endpoint
client = app.test_client()
original_config_path = cfgmod.config_path
results = []
for case in cases:
    cfg_path = Path(case["case_path"]) / "config.json"
    app.config["_config_path"] = str(cfg_path)
    before = None if case["setup"] == "directory" or not cfg_path.is_file() else cfg_path.read_bytes()
    if case.get("raw_body") is not None:
        response = client.post(
            "/api/config/save",
            data=case["raw_body"],
            content_type="application/json",
        )
    else:
        response = client.post("/api/config/save", json=case["payload"])
    after = None if case["setup"] == "directory" or not cfg_path.is_file() else cfg_path.read_bytes()
    derived = None
    if before is None and after is not None or (after is not None and response.get_json(silent=True) or {}).get("success"):
        cfgmod.config_path = lambda p=str(cfg_path): p
        try:
            loaded = cfgmod.load_config()
            derived = {k: loaded.get(k) for k in (
                "_knowledge_root", "_knowledge_root_source", "_notes_dir")}
        except Exception as exc:
            derived = {"error": type(exc).__name__}
        finally:
            cfgmod.config_path = original_config_path
    results.append({
        "name": case["name"],
        "status": response.status_code,
        "body": response.get_json(silent=True),
        "before": None if before is None else before.decode("utf-8", "replace"),
        "after": None if after is None else after.decode("utf-8", "replace"),
        "is_dir": cfg_path.is_dir(),
        "derived": derived,
    })
print("PROBE=" + json.dumps({"endpoint": endpoint, "results": results}, ensure_ascii=False))
'''


class ConfigSaveValidationTests(unittest.TestCase):
    """#142 config integration: pre-write validation + dual entrypoint agreement."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = TemporaryDirectory(prefix="lt_kr_cfg_save_")
        cls.base = Path(cls._tmp.name)
        cls.sandbox = materialize(cls.base / "sandbox", available_port())
        seed(cls.sandbox)
        cls.port = available_port()

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _cases(self, salt: str) -> list[dict]:
        root = self.sandbox / "fixtures"
        external_a = str(root / "external_a")
        external_b = str(root / "external_b")
        legacy_base = (
            '{"obsidian": {"notes_directory": "custom/notes", '
            '"vault_path": "custom/vault"}, "api": {"model": "old"}}'
        )
        explicit_base = json.dumps(
            {"knowledge_root": external_a, "api": {"model": "old"}},
            ensure_ascii=False,
        )
        raw_cases = [
            ("valid_partial_legacy", legacy_base, {"model": "new", "bed_time": "23:30"}),
            ("valid_explicit_root_retained", explicit_base, {"bed_time": "22:45"}),
            ("valid_explicit_root_updated", explicit_base, {"knowledge_root": external_b}),
            ("valid_missing_file", None, {"model": "new"}),
            ("invalid_null_root", explicit_base, {"knowledge_root": None}),
            ("invalid_empty_root", explicit_base, {"knowledge_root": ""}),
            ("invalid_whitespace_root", explicit_base, {"knowledge_root": "   "}),
            ("invalid_traversal_root", explicit_base, {"knowledge_root": "../outside_root"}),
            ("invalid_remote_root", explicit_base, {"knowledge_root": "http://remote.example/notes"}),
            ("invalid_unc_root", explicit_base, {"knowledge_root": r"\\?\C:\notes"}),
            ("invalid_type_root", explicit_base, {"knowledge_root": 123}),
            ("invalid_legacy_notes_dir", legacy_base, {"obsidian": {"notes_directory": "../escape"}}),
            ("invalid_legacy_vault_path", legacy_base, {"obsidian": {"vault_path": "../escape"}}),
            ("invalid_top_notes_directory", legacy_base, {"notes_directory": "../escape"}),
            ("existing_array", "[]", {"model": "x"}),
            ("existing_corrupt_json", "{not json SYNTHETIC_CORRUPT", {"model": "x"}),
            ("existing_top_string", '"SYNTHETIC_ARRAY_STRING"', {"model": "x"}),
            ("shape_list", legacy_base, ["not", "an", "object"]),
            ("shape_string", legacy_base, "not an object"),
        ]
        cases = [
            {"name": name, "setup": "missing" if raw is None else "bytes",
             "raw": raw, "payload": payload}
            for name, raw, payload in raw_cases
        ]
        cases.append({"name": "existing_directory", "setup": "directory",
                      "raw": None, "payload": {"model": "x"}})
        cases.append({"name": "shape_malformed_json", "setup": "bytes",
                      "raw": legacy_base, "raw_body": "{bad json"})
        for case in cases:
            case_dir = root / "cases" / case["name"]
            if case["setup"] != "bytes":
                shutil.rmtree(case_dir, ignore_errors=True)
            else:
                case_dir.mkdir(parents=True, exist_ok=True)
            cfg_path = case_dir / "config.json"
            if cfg_path.is_file():
                cfg_path.unlink()
            elif cfg_path.is_dir():
                shutil.rmtree(cfg_path)
            if case["setup"] == "directory":
                cfg_path.mkdir(parents=True)
            elif case["setup"] == "bytes":
                cfg_path.write_bytes(case["raw"].encode("utf-8"))
        return cases

    def _run_dual_probe(self, mode: str, cases: list[dict]) -> dict:
        # Each entrypoint gets its own isolated copy of the case fixtures:
        # saving valid cases mutates files, so running both against one tree
        # would make the second entrypoint see the first one's post-save bytes.
        base = self.sandbox / ("probe_" + mode)
        shutil.copytree(self.sandbox / "fixtures", base)
        for fixture_dir in (base / "cases").iterdir():
            shutil.move(str(fixture_dir), str(base / "cases" / (mode + "_" + fixture_dir.name)))
        cases = [
            dict(case, name=mode + "/" + case["name"],
                 case_path=str(base / "cases" / (mode + "_" + case["name"])))
            for case in cases
        ]
        scanner = _DUAL_SAVE_PROBE
        env = {
            k: v for k, v in os.environ.items()
            if k.upper() not in {"PYTHONPATH", "PYTHONHOME"}
        }
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run(
            [sys.executable, "-c", scanner, str(self.sandbox), mode,
             json.dumps(cases, ensure_ascii=False)],
            cwd=str(self.sandbox), env=env, capture_output=True,
            text=True, encoding="utf-8", timeout=90,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
        line = next(l for l in proc.stdout.splitlines() if l.startswith("PROBE="))
        return json.loads(line[len("PROBE="):])

    def test_factory_and_legacy_share_config_bp_and_save_contract(self):
        cases = self._cases(self.id())
        results = {}
        for mode in ("factory", "legacy"):
            probe = self._run_dual_probe(mode, cases)
            for item in probe["results"]:
                item["name"] = item["name"].split("/", 1)[1]
            results[mode] = probe
        for mode, probe in results.items():
            with self.subTest(entrypoint=mode, endpoint="shared BP"):
                self.assertEqual(probe["endpoint"], "config.save_config")
        self.assertEqual(results["factory"], results["legacy"])

        by_name = {item["name"]: item for item in results["factory"]["results"]}
        valid = {"valid_partial_legacy", "valid_explicit_root_retained",
                 "valid_explicit_root_updated", "valid_missing_file"}
        for name, item in by_name.items():
            with self.subTest(case=name):
                self.assertEqual(item["status"], 200)
                self.assertIsInstance(item["body"], dict)
                self.assertIn("success", item["body"])
                if name in valid:
                    self.assertTrue(item["body"]["success"], item)
                    self.assertIsNotNone(item["after"])
                else:
                    self.assertFalse(item["body"]["success"], item)
                    self.assertEqual(item["after"], item["before"],
                                     f"original bytes changed: {name}")
                    self.assertEqual(item["is_dir"], name == "existing_directory")

        self.assertEqual(
            by_name["valid_partial_legacy"]["derived"]["_notes_dir"],
            os.path.join(self.sandbox, "custom", "notes"),
        )
        self.assertEqual(
            by_name["valid_partial_legacy"]["derived"]["_knowledge_root_source"],
            "obsidian",
        )
        self.assertEqual(
            by_name["valid_explicit_root_retained"]["derived"]["_knowledge_root"],
            str(self.sandbox / "fixtures" / "external_a"),
        )
        self.assertEqual(
            by_name["valid_explicit_root_retained"]["derived"]["_notes_dir"],
            str(self.sandbox / "fixtures" / "external_a" / "vault"),
        )
        self.assertEqual(
            by_name["valid_explicit_root_updated"]["derived"]["_knowledge_root"],
            str(self.sandbox / "fixtures" / "external_b"),
        )
        written = json.loads(by_name["valid_partial_legacy"]["after"])
        self.assertEqual(written["api"]["model"], "new")
        self.assertEqual(written["obsidian"]["bed_time"], "23:30")
        self.assertEqual(written["obsidian"]["notes_directory"], "custom/notes")

    def test_save_config_direct_fail_closed_preserves_original_bytes(self):
        from server.services import config as config_service

        with TemporaryDirectory(prefix="lt_cfg_direct_") as tmp:
            cfg_file = Path(tmp) / "config.json"
            original = b'{"obsidian": {"notes_directory": "custom/notes"}, "api": {"model": "old"}}'
            invalid_payloads = [
                {"knowledge_root": None},
                {"knowledge_root": ""},
                {"knowledge_root": "   "},
                {"knowledge_root": "../outside_root"},
                {"knowledge_root": "http://remote.example/notes"},
                {"knowledge_root": r"\\?\C:\notes"},
                {"obsidian": {"notes_directory": "../escape"}},
                {"notes_directory": "../escape"},
                ["not", "an", "object"],
            ]
            for payload in invalid_payloads:
                with self.subTest(payload=payload):
                    cfg_file.write_bytes(original)
                    with self.assertRaises((ConfigPathError, ValueError)):
                        config_service.save_config(str(cfg_file), payload)
                    self.assertEqual(cfg_file.read_bytes(), original)

            for raw in (b"[]", b"{not json", b'"SYNTHETIC_STRING"'):
                with self.subTest(existing=raw):
                    cfg_file.write_bytes(raw)
                    with self.assertRaises(ConfigPathError):
                        config_service.save_config(str(cfg_file), {"model": "new"})
                    self.assertEqual(cfg_file.read_bytes(), raw)

            cfg_file.unlink()
            self.assertTrue(
                config_service.save_config(str(cfg_file), {"model": "new"})["success"]
            )
            self.assertEqual(
                json.loads(cfg_file.read_text(encoding="utf-8")),
                {"api": {"model": "new"}},
            )


if __name__ == "__main__":
    unittest.main()
