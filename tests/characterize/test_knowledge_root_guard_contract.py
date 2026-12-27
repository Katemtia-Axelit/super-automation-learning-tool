"""#142 synthetic guard contract — explicit knowledge_root + Windows drive roots.

Contract under test (synthetic-only, no real config/notes/data touched):
  G1. The isolation guard protects the ``knowledge_root`` explicitly named in
      a synthetic ``config/config.json`` without requiring
      ``SAL_KNOWLEDGE_ROOT`` (config is the single owner, #142).
  G2. Explicitly installed Windows drive-root protection (``C:\\``) covers
      descendants of that drive, while sibling drives and sibling-prefix
      lookalikes for a normal explicit root are not matched.
  G3. The isolation E2E runner installs the resolved knowledge root into the
      guard; legacy ``data`` / ``config`` / ``src/notes`` protections stay intact.

All fixtures live inside ``tempfile.TemporaryDirectory``. Child Node/Python
subprocesses run only against synthetic roots; the test never opens real
``src/notes/**``, ``data/**`` or ``config/config.json``.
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

PROJECT_ROOT = Path(__file__).resolve().parents[2]
GUARD_JS = PROJECT_ROOT / "scripts" / "guard" / "protected_paths_guard.js"
RUNNER_JS = PROJECT_ROOT / "scripts" / "run_e2e_isolated.js"

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# ---------------------------------------------------------------------------
# Shared Node probe: loads the guard in a clean child subprocess and evaluates
# isProtected()/install() against purely synthetic path strings.
# No real protected file is opened.
# ---------------------------------------------------------------------------
_PROBE_INSTALL = r"""
const guard = require(process.argv[2]);
const payload = JSON.parse(process.argv[3]);
const state = guard.install(payload.options || {});
const results = {};
for (const [label, target] of Object.entries(payload.targets || {})) {
  try {
    results[label] = { protected: Boolean(guard.isProtected(target)), error: null };
  } catch (err) {
    results[label] = { protected: null, error: String(err && err.message || err) };
  }
}
process.stdout.write('PROBE=' + JSON.stringify({ blocked: state.blocked || null, results }));
"""

# Sequential public-API probe: install(valid) then install(corrupt) / reinstall.
# Reports each call's result/error plus live isProtected() after each install.
_PROBE_SEQUENCE = r"""
const guard = require(process.argv[2]);
const steps = JSON.parse(process.argv[3]);
const probe = (step) => {
  let installResult = 'OK';
  try {
    const state = guard.install(step.options || {});
    installResult = JSON.stringify({ configError: state.configError, blocked: state.blocked });
  } catch (err) {
    installResult = 'THROW:' + String(err && err.code || 'unknown');
  }
  const checks = {};
  for (const [label, target] of Object.entries(step.targets || {})) {
    checks[label] = Boolean(guard.isProtected(target));
  }
  return { installResult, checks, describe: { configError: guard.describe().configError,
                                             projectRoot: guard.describe().projectRoot } };
};
process.stdout.write('SEQ=' + JSON.stringify(steps.map(probe)));
"""

# Synthetic config resolution: patch config_path to the synthetic file, so
# server.app.config.load_config() never resolves to the real config/config.json.
_PY_CONFIG_PROBE = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from server.app import config as cfgmod
cfgmod.config_path = lambda: sys.argv[2]
cfg = cfgmod.load_config()
print('CFG=' + json.dumps({k: cfg[k] for k in (
    '_knowledge_root', '_knowledge_root_source', '_notes_dir',
    '_prompts_dir', '_raw_dir', '_classified_dir')}, ensure_ascii=False))
"""


def _sep() -> str:
    return "\\" if os.name == "nt" else "/"


def _clean_child_env(extra: dict | None = None) -> dict:
    """Environment with inherited SAL_* / NODE_OPTIONS / PYTHON* stripped."""
    env = {
        k: v for k, v in os.environ.items()
        if not (k.upper().startswith("SAL_")
                or k.upper() in {"NODE_OPTIONS", "PYTHONPATH", "PYTHONHOME"})
    }
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if extra:
        env.update(extra)
    return env


def _run_guard_probe(options: dict, targets: dict, *, env_extra: dict | None = None) -> dict:
    with TemporaryDirectory(prefix="lt_guard_contract_") as tmp:
        probe = Path(tmp) / "probe.js"
        probe.write_text(_PROBE_INSTALL, encoding="utf-8")
        payload = {
            "options": {**(options or {}), "internalProbe": True},
            "targets": targets,
        }
        proc = subprocess.run(
            ["node", str(probe), str(GUARD_JS), json.dumps(payload)],
            cwd=tmp, env=_clean_child_env(env_extra),
            capture_output=True, text=True, encoding="utf-8", timeout=60,
        )
    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
    line = next(l for l in proc.stdout.splitlines() if l.startswith("PROBE="))
    return json.loads(line[len("PROBE="):])


def _run_public_api_sequence(steps: list[dict], *, env_extra: dict | None = None) -> list[dict]:
    """Run sequential public ``guard.install()`` calls in one clean Node process."""
    with TemporaryDirectory(prefix="lt_guard_sequence_") as tmp:
        probe = Path(tmp) / "sequence.js"
        probe.write_text(_PROBE_SEQUENCE, encoding="utf-8")
        proc = subprocess.run(
            ["node", str(probe), str(GUARD_JS), json.dumps(steps)],
            cwd=tmp, env=_clean_child_env(env_extra),
            capture_output=True, text=True, encoding="utf-8", timeout=60,
        )
    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
    line = next(l for l in proc.stdout.splitlines() if l.startswith("SEQ="))
    return json.loads(line[len("SEQ="):])


def _synthetic_config_with_explicit_root(tmp: Path) -> tuple[Path, Path, Path]:
    """Create a synthetic project with config/config.json naming an external root."""
    project = tmp / "synthetic_project"
    (project / "config").mkdir(parents=True)
    external = tmp / "external_knowledge"
    external.mkdir()
    cfg_file = project / "config" / "config.json"
    cfg_file.write_text(
        json.dumps({"knowledge_root": str(external)}, ensure_ascii=False),
        encoding="utf-8",
    )
    return project, cfg_file, external


def _write_synthetic_config(project: Path, doc: dict) -> Path:
    (project / "config").mkdir(parents=True, exist_ok=True)
    cfg_file = project / "config" / "config.json"
    cfg_file.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return cfg_file


def _run_preload_probe(project: Path, *, env_extra: dict | None = None) -> dict:
    """Load the guard through --require with SAL_GUARD_ROOT=<synthetic project>."""
    env = _clean_child_env({
        "SAL_GUARD_ROOT": str(project),
        "NODE_OPTIONS": "--require " + str(GUARD_JS),
    })
    if env_extra:
        env.update(env_extra)
    script = "process.stdout.write('STATUS=OK');"
    proc = subprocess.run(
        ["node", "-e", script],
        cwd=str(project), env=env,
        capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    if proc.returncode == 0 and "STATUS=OK" in proc.stdout:
        return {"ok": True, "returncode": 0, "stdout": proc.stdout, "stderr": proc.stderr}
    return {"ok": False, "returncode": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}


def _load_synthetic_config(cfg_file: Path) -> dict:
    env = _clean_child_env()
    assert "SAL_KNOWLEDGE_ROOT" not in env
    proc = subprocess.run(
        [sys.executable, "-c", _PY_CONFIG_PROBE, str(PROJECT_ROOT), str(cfg_file)],
        cwd=str(cfg_file.parent.parent), env=env,
        capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    line = next(l for l in proc.stdout.splitlines() if l.startswith("CFG="))
    return json.loads(line[len("CFG="):])


class ExplicitKnowledgeRootContract(unittest.TestCase):
    """G1 — explicit config knowledge_root protects without SAL_KNOWLEDGE_ROOT."""

    def test_explicit_config_knowledge_root_is_protected_without_env(self):
        with TemporaryDirectory(prefix="lt_kr_guard_") as tmp:
            project, cfg_file, external = _synthetic_config_with_explicit_root(Path(tmp))
            derived = _load_synthetic_config(cfg_file)
            self.assertEqual(derived["_knowledge_root_source"], "knowledge_root")
            self.assertEqual(derived["_knowledge_root"], str(external))
            self.assertEqual(derived["_notes_dir"], str(external / "vault"))

            targets = {
                "root": str(external),
                "vault_note": str(external / "vault" / "note.md"),
                "prompts": str(external / "prompts" / "AI_assistant_prompt.md"),
                "sibling": str(external) + "_2" + os.sep + "note.md",
                "project_data": str(project / "data" / "task_publisher.db"),
                "project_config": str(project / "config" / "config.json"),
                "project_notes": str(project / "src" / "notes" / "vault" / "a.md"),
                "project_tests": str(project / "tests" / "e2e-manual.js"),
            }
            result = _run_guard_probe(
                {"projectRoot": str(project), "knowledgeRoot": derived["_knowledge_root"]},
                targets,
            )
            for key in ("root", "vault_note", "prompts", "project_data",
                        "project_config", "project_notes"):
                with self.subTest(must_protect=key):
                    self.assertTrue(result["results"][key]["protected"], key)
            for key in ("sibling", "project_tests"):
                with self.subTest(must_allow=key):
                    self.assertFalse(result["results"][key]["protected"], key)
            self.assertIn("<knowledgeRoot>/**", result["blocked"])

    def test_runner_installs_config_knowledge_root_without_env(self):
        """Integration: runner preload must install the explicit config root."""
        source = RUNNER_JS.read_text(encoding="utf-8")
        self.assertIn("GUARD.install", source)
        has_integration = "knowledgeRoot" in source
        self.assertTrue(
            has_integration,
            "missing integration: run_e2e_isolated.js calls "
            "GUARD.install({projectRoot: PROJECT_ROOT}) only; it never resolves "
            "the explicit config knowledge_root (server.app.config.load_config) "
            "and never passes knowledgeRoot to GUARD.install, nor does the "
            "guard's --require preload read it. Without SAL_KNOWLEDGE_ROOT the "
            "external root is unprotected.",
        )

    def test_preloaded_guard_blocks_explicit_config_root(self):
        """Behavioral integration: --require preload with synthetic config only."""
        with TemporaryDirectory(prefix="lt_kr_guard_preload_") as tmp:
            project, cfg_file, external = _synthetic_config_with_explicit_root(Path(tmp))
            knowledge_root = _load_synthetic_config(cfg_file)["_knowledge_root"]
            note = external / "vault" / "synthetic_secret.md"
            note.parent.mkdir(parents=True)
            note.write_text("SYNTHETIC_SECRET", encoding="utf-8")
            script = (
                "try { require('fs').readFileSync(process.argv[1], 'utf8'); "
                "process.stdout.write('ALLOWED'); } "
                "catch (e) { process.stdout.write(e && e.code === 'SAL_ISOLATION_VIOLATION' "
                "? 'BLOCKED' : 'OTHER:' + (e && e.message)); }"
            )
            env = _clean_child_env({
                "SAL_GUARD_ROOT": str(project),
                "NODE_OPTIONS": "--require " + str(GUARD_JS),
            })
            self.assertNotIn("SAL_KNOWLEDGE_ROOT", env)
            proc = subprocess.run(
                ["node", "-e", script, str(note)],
                cwd=tmp, env=env, capture_output=True,
                text=True, encoding="utf-8", timeout=60,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
            self.assertEqual(
                proc.stdout.strip(), "BLOCKED",
                "missing integration: preloaded guard knows only SAL_GUARD_ROOT="
                + str(project) + " and cannot protect explicit config "
                "knowledge_root=" + knowledge_root + " without SAL_KNOWLEDGE_ROOT",
            )
            self.assertEqual(note.read_text(encoding="utf-8"), "SYNTHETIC_SECRET")

    def test_fs_read_is_blocked_for_explicit_knowledge_root(self):
        """Real fs.readFileSync attempt against external root throws violation."""
        with TemporaryDirectory(prefix="lt_kr_guard_fs_") as tmp:
            project, cfg_file, external = _synthetic_config_with_explicit_root(Path(tmp))
            knowledge_root = _load_synthetic_config(cfg_file)["_knowledge_root"]
            note = external / "vault" / "synthetic_secret.md"
            note.parent.mkdir(parents=True)
            note.write_text("SYNTHETIC_SECRET", encoding="utf-8")
            script = (
                "const g = require(process.argv[1]);"
                "g.install({projectRoot: process.argv[2], knowledgeRoot: process.argv[3]});"
                "try { require('fs').readFileSync(process.argv[4], 'utf8'); "
                "process.stdout.write('ALLOWED'); } "
                "catch (e) { process.stdout.write(e && e.code === 'SAL_ISOLATION_VIOLATION' "
                "? 'BLOCKED' : 'OTHER:' + (e && e.message)); }"
            )
            proc = subprocess.run(
                ["node", "-e", script, str(GUARD_JS), str(project),
                 knowledge_root, str(note)],
                cwd=tmp, env=_clean_child_env(), capture_output=True,
                text=True, encoding="utf-8", timeout=60,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
            self.assertEqual(proc.stdout.strip(), "BLOCKED")
            self.assertEqual(note.read_text(encoding="utf-8"), "SYNTHETIC_SECRET")

    def test_legacy_behavior_without_explicit_knowledge_root(self):
        """Without knowledgeRoot, legacy protected areas still hold."""
        with TemporaryDirectory(prefix="lt_kr_legacy_") as tmp:
            project = Path(tmp) / "synthetic_project"
            targets = {
                "data": str(project / "data" / "task_publisher.db"),
                "config": str(project / "config" / "config.json"),
                "notes": str(project / "src" / "notes" / "vault" / "a.md"),
                "tests": str(project / "tests" / "e2e-manual.js"),
                "outside": str(Path(tmp) / "external_knowledge" / "vault" / "a.md"),
            }
            result = _run_guard_probe({"projectRoot": str(project)}, targets)
            self.assertEqual(result["blocked"], ["data/**", "config/**", "src/notes/**"])
            for key in ("data", "config", "notes"):
                with self.subTest(must_protect=key):
                    self.assertTrue(result["results"][key]["protected"], key)
            for key in ("tests", "outside"):
                with self.subTest(must_allow=key):
                    self.assertFalse(result["results"][key]["protected"], key)

    def test_preload_fails_closed_on_invalid_explicit_knowledge_root(self):
        """REPRO 1: explicit knowledge_root=null must not preload with legacy-only blocks."""
        with TemporaryDirectory(prefix="lt_kr_preload_fail_") as tmp:
            project = Path(tmp) / "synthetic_project"
            cfg = _write_synthetic_config(project, {"knowledge_root": None})
            # owner raises ConfigPathError on explicit null; guard must fail closed on preload
            outcome = _run_preload_probe(project)
            self.assertFalse(outcome["ok"], "preload must fail closed on invalid explicit knowledge_root=null")
            self.assertIn("SAL_CONFIG_RESOLUTION_FAILED", outcome["stderr"])

    def test_preload_fails_closed_on_corrupt_config_without_leaking_content(self):
        """Corrupt synthetic config also fails closed, never leaking config text."""
        with TemporaryDirectory(prefix="lt_kr_preload_corrupt_") as tmp:
            project = Path(tmp) / "synthetic_project"
            sentinel = "SYNTHETIC_GUARD_CORRUPT_SENTINEL"
            _write_synthetic_config(project, {})
            (project / "config" / "config.json").write_text(
                "{not json " + sentinel, encoding="utf-8"
            )
            outcome = _run_preload_probe(project)
            self.assertFalse(outcome["ok"])
            self.assertIn("SAL_CONFIG_RESOLUTION_FAILED", outcome["stderr"])
            self.assertNotIn(sentinel, outcome["stderr"])

    def test_preload_allows_missing_config_as_valid_default(self):
        """Missing config remains the valid default per owner."""
        with TemporaryDirectory(prefix="lt_kr_preload_default_") as tmp:
            project = Path(tmp) / "synthetic_project"
            (project / "config").mkdir(parents=True)
            outcome = _run_preload_probe(project)
            self.assertTrue(outcome["ok"], outcome["stderr"][-2000:])

    def test_preload_protects_external_legacy_notes_directory(self):
        """REPRO 2 guard side: obsidian.notes_directory outside project must be blocked."""
        with TemporaryDirectory(prefix="lt_kr_legacy_ext_") as tmp:
            project = Path(tmp) / "synthetic_project"
            legacy_notes = Path(tmp) / "external_legacy_notes"
            legacy_notes.mkdir()
            cfg = _write_synthetic_config(
                project, {"obsidian": {"notes_directory": str(legacy_notes)}}
            )
            derived = _load_synthetic_config(cfg)
            self.assertEqual(derived["_knowledge_root_source"], "obsidian")
            self.assertEqual(derived["_notes_dir"], str(legacy_notes))
            script = (
                "const g = require(process.argv[1]);"
                "const targets = JSON.parse(process.argv[2]);"
                "const out = {};"
                "for (const [k, v] of Object.entries(targets)) out[k] = g.isProtected(v);"
                "process.stdout.write('PROBE=' + JSON.stringify(out));"
            )
            targets = {
                "legacy_notes": str(legacy_notes),
                "legacy_child": str(legacy_notes / "a.md"),
                "sibling": str(legacy_notes) + "_2" + os.sep + "a.md",
                "project_tests": str(project / "tests" / "e2e-manual.js"),
            }
            env = _clean_child_env({
                "SAL_GUARD_ROOT": str(project),
                "NODE_OPTIONS": "--require " + str(GUARD_JS),
            })
            proc = subprocess.run(
                ["node", "-e", script, str(GUARD_JS), json.dumps(targets)],
                cwd=tmp, env=env, capture_output=True,
                text=True, encoding="utf-8", timeout=60,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
            line = next(l for l in proc.stdout.splitlines() if l.startswith("PROBE="))
            result = json.loads(line[len("PROBE="):])
            for key in ("legacy_notes", "legacy_child"):
                with self.subTest(must_protect=key):
                    self.assertTrue(result[key], key)
            for key in ("sibling", "project_tests"):
                with self.subTest(must_allow=key):
                    self.assertFalse(result[key], key)


class IsolatedRunnerInitContract(unittest.TestCase):
    """G3 runner: initialization on a fully synthetic source-only fixture."""

    def test_runner_initialization_guards_synthetic_external_root_without_real_e2e(self):
        """Exercise actual run_e2e_isolated.js guard-install prefix; no E2E run."""
        source = RUNNER_JS.read_text(encoding="utf-8")
        prefix = source[:source.index("function startSandboxServer()")]
        self.assertIn("GUARD.install", prefix)
        with TemporaryDirectory(prefix="lt_kr_runner_init_") as tmp:
            base = Path(tmp)
            project = base / "source_only"
            (project / "config").mkdir(parents=True)
            (project / "data").mkdir()
            (project / "src" / "notes").mkdir(parents=True)
            external = base / "external_knowledge"
            external.mkdir()
            cfg = _write_synthetic_config(project, {"knowledge_root": str(external)})
            self.assertNotIn(str(PROJECT_ROOT / "config"), str(cfg))

            guard_path = str(GUARD_JS).replace("\\", "/")
            init = prefix.replace(
                "const PROJECT_ROOT = path.resolve(__dirname, '..');",
                "const PROJECT_ROOT = " + json.dumps(str(project)) + ";",
            ).replace(
                "require('./guard/protected_paths_guard.js')",
                "require(" + json.dumps(guard_path) + ")",
            )
            init += (
                "\nprocess.stdout.write('RUNNER_INIT=' + JSON.stringify({"
                "blocked: guardState.blocked, configError: guardState.configError, "
                "projectRoot: guardState.projectRoot}));\n"
            )
            script = project / "runner_init.js"
            script.write_text(init, encoding="utf-8")
            env = _clean_child_env({"SAL_GUARD_ROOT": str(project)})
            proc = subprocess.run(
                ["node", str(script)], cwd=str(project), env=env,
                capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
            line = next(l for l in proc.stdout.splitlines() if l.startswith("RUNNER_INIT="))
            state = json.loads(line[len("RUNNER_INIT="):])
            self.assertEqual(state["projectRoot"], str(project))
            self.assertIsNone(state["configError"])
            self.assertIn("<knowledgeRoot>/**", state["blocked"])
            self.assertEqual(state["blocked"][:3],
                             ["data/**", "config/**", "src/notes/**"])
            # Real fs.readFileSync against synthetic external root must be blocked.
            note = external / "vault" / "synthetic_secret.md"
            note.parent.mkdir(parents=True)
            note.write_text("SYNTHETIC_SECRET", encoding="utf-8")
            fs_probe = (
                "const g=require(" + json.dumps(guard_path) + ");"
                "try { require('fs').readFileSync(process.argv[1], 'utf8'); "
                "process.stdout.write('ALLOWED'); } "
                "catch (e) { process.stdout.write(e && e.code === "
                "'SAL_ISOLATION_VIOLATION' ? 'BLOCKED' : 'OTHER'); }"
            )
            fs_proc = subprocess.run(
                ["node", "-e", fs_probe, str(note)], cwd=str(project), env=env,
                capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            self.assertEqual(fs_proc.returncode, 0, fs_proc.stderr[-2000:])
            self.assertEqual(fs_proc.stdout.strip(), "BLOCKED")
            self.assertEqual(note.read_text(encoding="utf-8"), "SYNTHETIC_SECRET")

    def test_runner_source_only_sandbox_server_initialization(self):
        """Exercise a copied synthetic source-only server via sandbox_env."""
        sys.path.insert(0, str(PROJECT_ROOT / "tests" / "characterize"))
        from sandbox_env import materialize, seed

        with TemporaryDirectory(prefix="lt_kr_runner_server_") as tmp:
            sandbox = materialize(Path(tmp) / "sandbox", 51999)
            seed(sandbox)
            from server.app import config as cfgmod
            original_path = cfgmod.config_path
            original_root = cfgmod.PROJECT_ROOT
            sandbox_cfg = sandbox / "config" / "config.json"
            cfgmod.config_path = lambda: str(sandbox_cfg)
            cfgmod.PROJECT_ROOT = str(sandbox)
            try:
                cfg = cfgmod.load_config()
            finally:
                cfgmod.config_path = original_path
                cfgmod.PROJECT_ROOT = original_root
            self.assertEqual(
                os.path.normpath(cfg["_db_path"]),
                os.path.normpath(str(sandbox / "data" / "synthetic.sqlite3")),
            )
            self.assertTrue(str(cfg["_notes_dir"]).startswith(str(sandbox)))
            self.assertFalse(str(cfg["_db_path"]).startswith(str(PROJECT_ROOT / "data")))


class InstallResolverFailClosedContract(unittest.TestCase):
    """#142 safety correction: public install() must fail closed on resolver errors."""

    def test_install_with_changed_corrupt_root_throws_and_unprotects_external_paths(self):
        """Exact reproduction: valid install then install({projectRoot: corrupt_config})."""
        with TemporaryDirectory(prefix="lt_guard_failclosed_") as tmp:
            base = Path(tmp)
            valid, bad, external = base / "valid", base / "bad", base / "external_knowledge"
            (valid / "config").mkdir(parents=True)
            (bad / "config").mkdir(parents=True)
            external.mkdir()
            sentinel = "SYNTHETIC_GUARD_CORRUPT_SENTINEL"
            (valid / "config" / "config.json").write_text(
                json.dumps({"knowledge_root": str(external)}, ensure_ascii=False),
                encoding="utf-8",
            )
            (bad / "config" / "config.json").write_text(
                "{not json " + sentinel, encoding="utf-8"
            )
            env_extra = {"PYTHON": sys.executable}
            targets = {
                "external_root": str(external),
                "external_note": str(external / "vault" / "note.md"),
                "valid_data": str(valid / "data" / "task_publisher.db"),
                "valid_config": str(valid / "config" / "config.json"),
                "valid_notes": str(valid / "src" / "notes" / "vault" / "a.md"),
                "valid_tests": str(valid / "tests" / "e2e-manual.js"),
                "bad_data": str(bad / "data" / "task_publisher.db"),
                "bad_config": str(bad / "config" / "config.json"),
                "bad_notes": str(bad / "src" / "notes" / "vault" / "a.md"),
                "bad_tests": str(bad / "tests" / "e2e-manual.js"),
            }
            steps = [
                {"options": {"projectRoot": str(valid)}, "targets": targets},
                {"options": {"projectRoot": str(bad)}, "targets": targets},
            ]
            first, second = _run_public_api_sequence(steps, env_extra=env_extra)

            # Valid-root control: resolver succeeds, external root protected.
            self.assertEqual(json.loads(first["installResult"])["configError"], None)
            self.assertIn("<knowledgeRoot>/**", json.loads(first["installResult"])["blocked"])
            for key in ("external_root", "external_note", "valid_data",
                        "valid_config", "valid_notes"):
                with self.subTest(valid_root_protect=key):
                    self.assertTrue(first["checks"][key], key)
            for key in ("valid_tests", "bad_data", "bad_config", "bad_notes", "bad_tests"):
                with self.subTest(valid_root_allow=key):
                    self.assertFalse(first["checks"][key], key)

            # Changed projectRoot with corrupt config: must throw, not return configError.
            self.assertEqual(second["installResult"], "THROW:SAL_CONFIG_RESOLUTION_FAILED")
            self.assertEqual(second["describe"]["configError"], "resolver_exit:1")
            self.assertEqual(second["describe"]["projectRoot"], str(bad))
            self.assertNotIn(sentinel, json.dumps(second))
            # External paths of the failed install are unprotected; legacy blocks still hold.
            for key in ("external_root", "external_note", "bad_tests"):
                with self.subTest(failed_root_allow=key):
                    self.assertFalse(second["checks"][key], key)
            for key in ("bad_data", "bad_config", "bad_notes"):
                with self.subTest(failed_root_legacy_protect=key):
                    self.assertTrue(second["checks"][key], key)

    def test_reinstall_on_corrupt_root_fails_closed(self):
        """Repeated install() on a corrupt root must keep throwing, never silently pass."""
        with TemporaryDirectory(prefix="lt_guard_reinstall_") as tmp:
            bad = Path(tmp) / "corrupt_project"
            (bad / "config").mkdir(parents=True)
            (bad / "config" / "config.json").write_text(
                "{corrupt synthetic config", encoding="utf-8"
            )
            targets = {
                "data": str(bad / "data" / "task_publisher.db"),
                "tests": str(bad / "tests" / "e2e-manual.js"),
            }
            steps = [
                {"options": {"projectRoot": str(bad)}, "targets": targets},
                {"options": {"projectRoot": str(bad)}, "targets": targets},
            ]
            for index, outcome in enumerate(
                _run_public_api_sequence(steps, env_extra={"PYTHON": sys.executable})
            ):
                with self.subTest(reinstall_step=index):
                    self.assertEqual(outcome["installResult"], "THROW:SAL_CONFIG_RESOLUTION_FAILED")
                    self.assertEqual(outcome["describe"]["configError"], "resolver_exit:1")
                    self.assertTrue(outcome["checks"]["data"])
                    self.assertFalse(outcome["checks"]["tests"])

    def test_missing_config_default_and_explicit_root_still_succeed(self):
        """Valid missing-config default and explicit knowledgeRoot controls stay green."""
        with TemporaryDirectory(prefix="lt_guard_controls_") as tmp:
            base = Path(tmp)
            default_project = base / "default_project"
            (default_project / "config").mkdir(parents=True)
            external = base / "external_knowledge"
            external.mkdir()
            targets = {
                "external_note": str(external / "vault" / "note.md"),
                "project_data": str(default_project / "data" / "task_publisher.db"),
                "project_tests": str(default_project / "tests" / "e2e-manual.js"),
            }
            steps = [
                {"options": {"projectRoot": str(default_project)}, "targets": targets},
                {"options": {"projectRoot": str(default_project),
                             "knowledgeRoot": str(external)}, "targets": targets},
            ]
            default_state, explicit_state = _run_public_api_sequence(
                steps, env_extra={"PYTHON": sys.executable}
            )
            self.assertEqual(json.loads(default_state["installResult"])["configError"], None)
            self.assertTrue(default_state["checks"]["project_data"])
            self.assertFalse(default_state["checks"]["external_note"])
            self.assertFalse(default_state["checks"]["project_tests"])
            self.assertEqual(json.loads(explicit_state["installResult"])["configError"], None)
            self.assertIn("<knowledgeRoot>/**", json.loads(explicit_state["installResult"])["blocked"])
            self.assertTrue(explicit_state["checks"]["external_note"])
            self.assertTrue(explicit_state["checks"]["project_data"])
            self.assertFalse(explicit_state["checks"]["project_tests"])


class WindowsDriveRootContract(unittest.TestCase):
    """G2 — drive-root descendants covered; sibling prefixes not over-matched."""

    def test_drive_root_covers_descendants_and_excludes_sibling_drive(self):
        sep = _sep()
        # Pure synthetic Windows drive paths; no file is opened.
        targets = {
            "drive_root": "C:" + sep,
            "direct_child": "C:" + sep + "ext_knowledge" + sep + "vault" + sep + "note.md",
            "deep_descendant": "C:" + sep + "ext_knowledge" + sep + "agent-policy" + sep + "latest.json",
            "sibling_drive": "D:" + sep + "ext_knowledge" + sep + "vault" + sep + "note.md",
        }
        result = _run_guard_probe(
            {"projectRoot": "C:" + sep + "synthetic_project",
             "knowledgeRoot": "C:" + sep},
            targets,
        )
        for key in ("drive_root", "direct_child", "deep_descendant"):
            with self.subTest(must_protect=key):
                self.assertTrue(result["results"][key]["protected"], key)
        with self.subTest(must_allow="sibling_drive"):
            self.assertFalse(result["results"]["sibling_drive"]["protected"])

    def test_normal_explicit_root_and_legacy_behavior_remain_intact(self):
        sep = _sep()
        root = "C:" + sep + "ext_knowledge"
        project = "C:" + sep + "synthetic_project"
        targets = {
            "root": root,
            "child": root + sep + "vault" + sep + "a.md",
            "sibling_prefix": root + "2" + sep + "a.md",
            "sibling_extra": root + "_extra" + sep + "a.md",
            "legacy_data": project + sep + "data" + sep + "task_publisher.db",
            "legacy_config": project + sep + "config" + sep + "config.json",
            "legacy_notes": project + sep + "src" + sep + "notes" + sep + "vault" + sep + "a.md",
            "unrelated": project + sep + "tests" + sep + "e2e-manual.js",
        }
        result = _run_guard_probe(
            {"projectRoot": project, "knowledgeRoot": root}, targets
        )
        for key in ("root", "child", "legacy_data", "legacy_config", "legacy_notes"):
            with self.subTest(must_protect=key):
                self.assertTrue(result["results"][key]["protected"], key)
        for key in ("sibling_prefix", "sibling_extra", "unrelated"):
            with self.subTest(must_allow=key):
                self.assertFalse(result["results"][key]["protected"], key)

    def test_explicit_drive_root_helper_normalizes_separator_and_siblings(self):
        """Drive-root helper must not double separators; normal roots exclude siblings."""
        sys.path.insert(0, str(PROJECT_ROOT))
        from scripts import agent_policy_publisher as publisher  # noqa: E402

        sep = _sep()
        drive = "C:/" if os.name == "nt" else "/"
        normalized_drive = publisher._normalized_protected_root(drive)
        self.assertFalse(normalized_drive.endswith(os.sep + os.sep))
        for child in ("C:" + sep + "ext_knowledge",
                      "C:" + sep + "ext_knowledge" + sep + "vault",
                      "C:" + sep + "ext_knowledge2"):
            with self.subTest(drive_descendant=child):
                self.assertTrue(
                    publisher._is_under_protected_root(child, [normalized_drive])
                )
        self.assertFalse(
            publisher._is_under_protected_root("D:" + sep + "note.md", [normalized_drive])
        )

        normal_root = publisher._normalized_protected_root("C:/ext_knowledge")
        self.assertTrue(
            publisher._is_under_protected_root(
                "C:" + sep + "ext_knowledge" + sep + "vault", [normal_root]
            )
        )
        for sibling in ("C:" + sep + "ext_knowledge2" + sep + "vault",
                        "C:" + sep + "ext_knowledge_extra" + sep + "note.md",
                        "C:" + sep + "ext_knowledg"):
            with self.subTest(sibling_prefix=sibling):
                self.assertFalse(
                    publisher._is_under_protected_root(sibling, [normal_root])
                )


if __name__ == "__main__":
    unittest.main()
