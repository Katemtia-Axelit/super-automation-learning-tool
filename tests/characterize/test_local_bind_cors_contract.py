"""#99 — local loopback bind, debug-off and shared restricted CORS contract.

Synthetic-only: every entry point is exercised inside a temporary source-only
copy (`sandbox_env.materialize`) with a synthetic SQLite DB and synthetic
config files. Real `config/config.json`, `data/**` and `src/notes/**` are never
read or modified.

Covers:
1. Defaults: host=127.0.0.1, debug=False, empty trusted-origin set.
2. Explicit config overrides (host/debug/trusted_origins) preserved.
3. Both supported entry points (Factory `create_app()` and Legacy
   `server/backend_api.py`) with the same shared CORS policy:
   - same-origin / no Origin header works without CORS headers,
   - explicitly configured origin receives an exact ACAO echo,
   - hostile origins (wildcard, null, prefix/suffix spoof, unconfigured)
     receive no ACAO and no credential header,
   - no wildcard and no `Access-Control-Allow-Credentials` ever.
4. Malformed/wildcard explicit origin config fails closed.
"""

from __future__ import annotations

import ast
import json
import os
import runpy
import shutil
import signal
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from sandbox_env import available_port, materialize, seed  # noqa: E402

_SOURCE_ROOT = _HERE.parents[1]
if str(_SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(_SOURCE_ROOT))

from server.app.config import DEFAULT_CONFIG, load_config  # noqa: E402
from server.app.cors_policy import (  # noqa: E402
    CORS_CONFIG_KEYS,
    configure_cors,
    normalize_origin,
    resolve_allowed_origins,
)

_ALLOWED = ["http://127.0.0.1:5173", "https://trusted.example.com"]
_HOSTILE = [
    "https://evil.example",
    "http://127.0.0.1:5173.evil.example",
    "https://trusted.example.com.evil.example",
    "https://sub.trusted.example.com",
    "http://127.0.0.1:9999",
    "null",
    "*",
]

_PROBE = r'''
import json, os, runpy, sys
from pathlib import Path

root = Path(sys.argv[1]).resolve()
mode = sys.argv[2]
sys.path.insert(0, str(root))
os.chdir(str(root))

from server.app import config as cfgmod
cfgmod.PROJECT_ROOT = str(root)
cfgmod.config_path = lambda: str(root / "config" / "config.json")

if mode == "legacy":
    app = runpy.run_path(
        str(root / "server" / "backend_api.py"), run_name="legacy_probe"
    )["app"]
else:
    from server.app import create_app
    app = create_app()

client = app.test_client()
allowed = json.loads(sys.argv[3])
hostile = json.loads(sys.argv[4])

def check(headers, method="GET"):
    resp = client.open("/api/health", method=method, headers=headers)
    acao = resp.headers.getlist("Access-Control-Allow-Origin")
    acac = resp.headers.getlist("Access-Control-Allow-Credentials")
    return {
        "status": resp.status_code,
        "acao": acao,
        "acac": acac,
        "vary": resp.headers.get("Vary"),
        "private_network": resp.headers.get("Access-Control-Allow-Private-Network"),
        "allow_methods": resp.headers.get("Access-Control-Allow-Methods"),
    }

out = {
    "same_origin": check({}),
    "allowed": {origin: check({"Origin": origin}) for origin in allowed},
    "hostile": {origin: check({"Origin": origin}) for origin in hostile},
    "preflight_allowed": check({
        "Origin": allowed[0],
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Private-Network": "true",
    }, method="OPTIONS"),
    "preflight_hostile": check({
        "Origin": hostile[0],
        "Access-Control-Request-Method": "GET",
    }, method="OPTIONS"),
}

from server.app.config import DEFAULT_CONFIG
out["default_settings"] = {
    "host": DEFAULT_CONFIG["server"]["host"],
    "debug": DEFAULT_CONFIG["server"]["debug"],
    "cors_allowed_origins": DEFAULT_CONFIG["server"]["cors_allowed_origins"],
}
out["loaded_server"] = dict(cfgmod.load_config()["server"])
out["resolved_origins"] = list(
    __import__("server.app.cors_policy", fromlist=["resolve_allowed_origins"])
    .resolve_allowed_origins(cfgmod.load_config())
)
print("PROBE=" + json.dumps(out, ensure_ascii=False))
'''


def _copy_current_server_into(sandbox: Path) -> None:
    """Refresh the synthetic root's server/*.py from the current source tree."""
    source_server = _SOURCE_ROOT / "server"
    target_server = sandbox / "server"
    for py in source_server.rglob("*.py"):
        rel = py.relative_to(source_server)
        dest = target_server / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(py, dest, follow_symlinks=False)


def _write_synthetic_config(sandbox: Path, server_section: dict, top_level: dict | None = None) -> None:
    cfg = json.loads((sandbox / "config" / "config.json").read_text(encoding="utf-8"))
    # Clear previous CORS keys (server and top-level) so alias probes test one
    # explicit configuration at a time.
    for _, key in CORS_CONFIG_KEYS:
        cfg["server"].pop(key, None)
        cfg.pop(key, None)
    cfg["server"].update(server_section)
    if top_level:
        cfg.update(top_level)
    (sandbox / "config" / "config.json").write_text(
        json.dumps(cfg, ensure_ascii=False), encoding="utf-8"
    )


def _run_entrypoint_probe(sandbox: Path, mode: str, allowed: list[str], hostile: list[str]) -> dict:
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper() not in {"PYTHONPATH", "PYTHONHOME"}
    }
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run(
        [
            sys.executable, "-I", "-c", _PROBE,
            str(sandbox), mode, json.dumps(allowed), json.dumps(hostile),
        ],
        cwd=str(sandbox),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=90,
    )
    if proc.returncode != 0:
        raise AssertionError(f"{mode} probe failed: {proc.stderr[-2500:]}")
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("PROBE=")]
    if len(lines) != 1:
        raise AssertionError(f"{mode} probe missing PROBE: {proc.stdout[-2500:]}")
    return json.loads(lines[0][len("PROBE="):])


class LocalBindDefaultsTests(unittest.TestCase):
    def test_defaults_are_loopback_debug_off_and_no_wildcard_cors(self):
        self.assertEqual(DEFAULT_CONFIG["server"]["host"], "127.0.0.1")
        self.assertIs(DEFAULT_CONFIG["server"]["debug"], False)
        self.assertEqual(DEFAULT_CONFIG["server"]["cors_allowed_origins"], [])
        self.assertEqual(resolve_allowed_origins(DEFAULT_CONFIG), ())
        self.assertNotIn("0.0.0.0", json.dumps(DEFAULT_CONFIG, ensure_ascii=False))

    def test_load_config_without_file_keeps_secure_defaults(self):
        original_path = __import__("server.app.config", fromlist=["config_path"]).config_path
        import server.app.config as cfgmod

        with TemporaryDirectory(prefix="lt_cors_defaults_") as tmp:
            missing = Path(tmp) / "missing.json"
            cfgmod.config_path = lambda: str(missing)
            try:
                cfg = load_config()
            finally:
                cfgmod.config_path = original_path
        self.assertEqual(cfg["server"]["host"], "127.0.0.1")
        self.assertIs(cfg["server"]["debug"], False)
        self.assertEqual(resolve_allowed_origins(cfg), ())

    def test_explicit_host_debug_and_trusted_origins_are_preserved(self):
        import server.app.config as cfgmod

        original_path = cfgmod.config_path
        with TemporaryDirectory(prefix="lt_cors_explicit_") as tmp:
            cfg_file = Path(tmp) / "config.json"
            cfg_file.write_text(
                json.dumps({
                    "server": {
                        "host": "127.0.0.2",
                        "debug": True,
                        "cors_allowed_origins": _ALLOWED,
                    },
                    "obsidian": {"notes_directory": str(Path(tmp) / "vault")},
                    "database": {"task_db_path": str(Path(tmp) / "synthetic.sqlite3")},
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            cfgmod.config_path = lambda: str(cfg_file)
            try:
                cfg = load_config()
            finally:
                cfgmod.config_path = original_path
        self.assertEqual(cfg["server"]["host"], "127.0.0.2")
        self.assertIs(cfg["server"]["debug"], True)
        self.assertEqual(
            resolve_allowed_origins(cfg),
            ("http://127.0.0.1:5173", "https://trusted.example.com"),
        )

    def test_explicit_cors_aliases_survive_default_merge(self):
        import server.app.config as cfgmod

        original_path = cfgmod.config_path
        try:
            for section, key in CORS_CONFIG_KEYS:
                with self.subTest(section=section, key=key):
                    with TemporaryDirectory(prefix="lt_cors_alias_") as tmp:
                        cfg_file = Path(tmp) / "config.json"
                        explicit = (
                            {"server": {key: _ALLOWED}}
                            if section == "server"
                            else {key: _ALLOWED}
                        )
                        cfg_file.write_text(
                            json.dumps({
                                **explicit,
                                "obsidian": {"notes_directory": str(Path(tmp) / "vault")},
                                "database": {"task_db_path": str(Path(tmp) / "synthetic.sqlite3")},
                            }, ensure_ascii=False),
                            encoding="utf-8",
                        )
                        cfgmod.config_path = lambda p=str(cfg_file): p
                        cfg = load_config()
                        holder = cfg if section is None else cfg[section]
                        self.assertEqual(holder[key], _ALLOWED)
                        self.assertEqual(resolve_allowed_origins(cfg), tuple(_ALLOWED))
                        if key == "cors_allowed_origins" and section == "server":
                            self.assertEqual(cfg["server"]["cors_allowed_origins"], _ALLOWED)
                        elif key == "cors_allowed_origins":
                            # Explicit top-level alias is not shadowed by the
                            # default server.cors_allowed_origins=[] placeholder.
                            self.assertNotIn("cors_allowed_origins", cfg["server"])
                        else:
                            self.assertNotIn("cors_allowed_origins", cfg["server"])
        finally:
            cfgmod.config_path = original_path

    def test_canonical_cors_key_beats_explicit_aliases(self):
        import server.app.config as cfgmod

        original_path = cfgmod.config_path
        with TemporaryDirectory(prefix="lt_cors_precedence_") as tmp:
            cfg_file = Path(tmp) / "config.json"
            cfg_file.write_text(
                json.dumps({
                    "server": {
                        "cors_allowed_origins": [_ALLOWED[0]],
                        "trusted_origins": [_ALLOWED[1]],
                        "allowed_origins": ["https://ignored.example"],
                    },
                    "obsidian": {"notes_directory": str(Path(tmp) / "vault")},
                    "database": {"task_db_path": str(Path(tmp) / "synthetic.sqlite3")},
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            cfgmod.config_path = lambda: str(cfg_file)
            try:
                cfg = load_config()
            finally:
                cfgmod.config_path = original_path
        self.assertEqual(resolve_allowed_origins(cfg), (_ALLOWED[0],))

    def test_top_level_cors_alias_yields_to_explicit_server_keys(self):
        import server.app.config as cfgmod

        original_path = cfgmod.config_path
        cases = (
            ({"cors_allowed_origins": _ALLOWED,
              "server": {"cors_allowed_origins": [_ALLOWED[0]]}}, (_ALLOWED[0],)),
            ({"cors_allowed_origins": _ALLOWED,
              "server": {"trusted_origins": [_ALLOWED[1]]}}, (_ALLOWED[1],)),
            ({"cors_allowed_origins": _ALLOWED,
              "server": {"allowed_origins": [_ALLOWED[1]]}}, (_ALLOWED[1],)),
            ({"cors_allowed_origins": [_ALLOWED[0]],
              "server": {"cors_allowed_origins": ["*"]}}, ()),
            ({"cors_allowed_origins": ["*"]}, ()),
        )
        try:
            for loaded, expected in cases:
                with self.subTest(loaded=loaded):
                    with TemporaryDirectory(prefix="lt_cors_top_prec_") as tmp:
                        cfg_file = Path(tmp) / "config.json"
                        cfg_file.write_text(
                            json.dumps({
                                **loaded,
                                "obsidian": {"notes_directory": str(Path(tmp) / "vault")},
                                "database": {"task_db_path": str(Path(tmp) / "synthetic.sqlite3")},
                            }, ensure_ascii=False),
                            encoding="utf-8",
                        )
                        cfgmod.config_path = lambda p=str(cfg_file): p
                        cfg = load_config()
                        self.assertEqual(resolve_allowed_origins(cfg), expected)
        finally:
            cfgmod.config_path = original_path

    def test_explicit_wildcard_alias_loads_and_fails_closed(self):
        import server.app.config as cfgmod

        original_path = cfgmod.config_path
        with TemporaryDirectory(prefix="lt_cors_alias_wild_") as tmp:
            cfg_file = Path(tmp) / "config.json"
            cfg_file.write_text(
                json.dumps({
                    "server": {"trusted_origins": [_ALLOWED[0], "*"]},
                    "obsidian": {"notes_directory": str(Path(tmp) / "vault")},
                    "database": {"task_db_path": str(Path(tmp) / "synthetic.sqlite3")},
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            cfgmod.config_path = lambda: str(cfg_file)
            try:
                cfg = load_config()
            finally:
                cfgmod.config_path = original_path
        self.assertEqual(cfg["server"]["trusted_origins"], [_ALLOWED[0], "*"])
        self.assertEqual(resolve_allowed_origins(cfg), ())


class InitExtensionsContractTests(unittest.TestCase):
    def test_init_extensions_installs_no_cors_and_preserves_db_init(self):
        from flask import Flask
        from server.extensions import get_db_path, init_extensions

        src = (_HERE.parents[1] / "server" / "extensions.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        cors_calls = [
            node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and (
                (isinstance(node.func, ast.Name) and node.func.id == "CORS")
                or (isinstance(node.func, ast.Attribute) and node.func.attr == "CORS")
            )
        ]
        self.assertEqual(cors_calls, [], "server.extensions must not call CORS(app)")
        self.assertNotIn("flask_cors", src)
        with TemporaryDirectory(prefix="lt_init_ext_") as tmp:
            db_path = str(Path(tmp) / "synthetic.sqlite3")
            app = Flask("init_extensions_probe")
            init_extensions(app, db_path)
            self.assertEqual(app.extensions["sal"]["db_path"], db_path)
            with app.app_context():
                self.assertEqual(get_db_path(), db_path)
            self.assertEqual(app.after_request_funcs, {})
            client = app.test_client()
            for origin in ("http://127.0.0.1:5173", "https://evil.example", "*"):
                with self.subTest(origin=origin):
                    resp = client.get("/missing", headers={"Origin": origin})
                    self.assertEqual(resp.headers.getlist("Access-Control-Allow-Origin"), [])
                    self.assertIsNone(resp.headers.get("Access-Control-Allow-Credentials"))

    def test_init_extensions_does_not_leak_cors_to_other_apps(self):
        from flask import Flask
        from server.app.cors_policy import configure_cors
        from server.extensions import init_extensions

        strict = Flask("strict")
        configure_cors(strict, {"server": {"cors_allowed_origins": [_ALLOWED[0]]}})
        other = Flask("other")
        init_extensions(other, ":memory:")
        resp = other.test_client().get("/missing", headers={"Origin": "https://evil.example"})
        self.assertEqual(resp.headers.getlist("Access-Control-Allow-Origin"), [])
        self.assertEqual(other.after_request_funcs, {})


class CorsPolicyUnitTests(unittest.TestCase):
    def test_normalize_origin_accepts_exact_origins_and_rejects_wildcards(self):
        self.assertEqual(normalize_origin("http://127.0.0.1:5173"), "http://127.0.0.1:5173")
        self.assertEqual(normalize_origin("https://TRUSTED.example.com:443/"), "https://trusted.example.com")
        self.assertEqual(normalize_origin("http://[::1]:8080"), "http://[::1]:8080")
        for bad in (
            "*", "https://*.example.com", "http://example.com/*", "null",
            "file:///C:/x", "https://trusted.example.com/steal",
            "https://trusted.example.com?q=1", "http://user:pass@evil.example",
            "http://localhost:80@evil.example", "https://a..b",
            "http://127.0.0.999:80", "http://127.0.0.1:0", "", 123, None,
        ):
            with self.subTest(bad=bad):
                self.assertIsNone(normalize_origin(bad))

    def test_wildcard_or_malformed_explicit_config_fails_closed(self):
        for bad in (
            ["*"], ["https://*.example.com"], [_ALLOWED[0], "*"],
            [_ALLOWED[0], "https://evil.example/path"], "https://*.example.com", 123,
        ):
            with self.subTest(bad=bad):
                cfg = {"server": {"cors_allowed_origins": bad}}
                self.assertEqual(resolve_allowed_origins(cfg), ())

    def test_compat_keys_are_honoured_without_wildcards(self):
        for key in ("cors_allowed_origins", "trusted_origins", "allowed_origins"):
            with self.subTest(key=key):
                self.assertEqual(
                    resolve_allowed_origins({"server": {key: _ALLOWED}}),
                    tuple(_ALLOWED),
                )
        self.assertEqual(resolve_allowed_origins({"cors_allowed_origins": _ALLOWED}), tuple(_ALLOWED))

    def test_shared_policy_has_no_credentials_and_no_wildcard(self):
        from flask import Flask

        app = Flask(__name__)

        @app.route("/ping")
        def ping():
            return "pong"

        configure_cors(app, {"server": {"cors_allowed_origins": _ALLOWED}})
        client = app.test_client()
        resp = client.get("/ping", headers={"Origin": _ALLOWED[0]})
        self.assertEqual(resp.headers.get("Access-Control-Allow-Origin"), _ALLOWED[0])
        self.assertIsNone(resp.headers.get("Access-Control-Allow-Credentials"))
        self.assertNotEqual(resp.headers.get("Access-Control-Allow-Origin"), "*")


class DualEntrypointCorsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = TemporaryDirectory(prefix="lt_cors_dual_")
        cls.base = Path(cls._tmp.name)
        cls.port = available_port()
        cls.sandbox = materialize(cls.base / "sandbox", cls.port)
        seed(cls.sandbox)
        _copy_current_server_into(cls.sandbox)
        _write_synthetic_config(
            cls.sandbox,
            {"host": "127.0.0.1", "port": cls.port, "debug": False,
             "cors_allowed_origins": _ALLOWED},
        )
        cls.probes = {
            mode: _run_entrypoint_probe(cls.sandbox, mode, _ALLOWED, _HOSTILE)
            for mode in ("factory", "legacy")
        }

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_both_entrypoints_share_the_same_runtime_config_and_cors_results(self):
        self.assertEqual(self.probes["factory"], self.probes["legacy"])

    def test_defaults_seen_by_both_entrypoints(self):
        for mode in ("factory", "legacy"):
            with self.subTest(mode=mode):
                self.assertEqual(self.probes[mode]["default_settings"], {
                    "host": "127.0.0.1",
                    "debug": False,
                    "cors_allowed_origins": [],
                })
                self.assertEqual(self.probes[mode]["loaded_server"]["host"], "127.0.0.1")
                self.assertIs(self.probes[mode]["loaded_server"]["debug"], False)

    def test_same_origin_and_explicit_origins(self):
        for mode in ("factory", "legacy"):
            with self.subTest(mode=mode):
                probe = self.probes[mode]
                self.assertEqual(probe["same_origin"]["status"], 200)
                self.assertEqual(probe["same_origin"]["acao"], [])
                self.assertEqual(probe["same_origin"]["acac"], [])
                for origin in _ALLOWED:
                    result = probe["allowed"][origin]
                    self.assertEqual(result["status"], 200)
                    self.assertEqual(result["acao"], [origin])
                    self.assertEqual(result["acac"], [])

    def test_hostile_origins_are_rejected_without_wildcard_or_credentials(self):
        for mode in ("factory", "legacy"):
            with self.subTest(mode=mode):
                probe = self.probes[mode]
                for origin in _HOSTILE:
                    result = probe["hostile"][origin]
                    self.assertEqual(result["status"], 200)
                    self.assertEqual(result["acao"], [], f"{mode} allowed hostile {origin}")
                    self.assertEqual(result["acac"], [])
                self.assertEqual(probe["preflight_hostile"]["acao"], [])
                self.assertIsNone(probe["preflight_hostile"]["allow_methods"])
                self.assertEqual(probe["preflight_allowed"]["acao"], [_ALLOWED[0]])
                self.assertEqual(probe["preflight_allowed"]["private_network"], "false")
                self.assertEqual(probe["preflight_allowed"]["acac"], [])

    def test_alias_configs_on_both_real_entrypoints(self):
        """Every explicit alias is honoured by Factory and Legacy, with hostile origins blocked."""
        for section, key in CORS_CONFIG_KEYS:
            with self.subTest(section=section, key=key):
                canonical_wins = key == "cors_allowed_origins" and section == "server"
                expected = (_ALLOWED[0],) if canonical_wins else tuple(_ALLOWED)
                explicit = [_ALLOWED[0]] if canonical_wins else _ALLOWED
                _write_synthetic_config(self.sandbox, {key: explicit})
                try:
                    probes = {
                        mode: _run_entrypoint_probe(self.sandbox, mode, _ALLOWED, _HOSTILE)
                        for mode in ("factory", "legacy")
                    }
                    self.assertEqual(probes["factory"], probes["legacy"])
                    for mode, probe in probes.items():
                        self.assertEqual(probe["resolved_origins"], list(expected))
                        for origin in expected:
                            self.assertEqual(probe["allowed"][origin]["acao"], [origin])
                            self.assertEqual(probe["allowed"][origin]["acac"], [])
                        for origin in _HOSTILE + [o for o in _ALLOWED if o not in expected]:
                            result = probe["allowed"].get(origin, probe["hostile"].get(origin))
                            self.assertEqual(result["acao"], [], f"{mode} allowed {origin}")
                            self.assertEqual(result["acac"], [])
                        self.assertEqual(probe["preflight_allowed"]["acao"], [_ALLOWED[0]])
                        self.assertEqual(probe["preflight_hostile"]["acao"], [])
                finally:
                    _write_synthetic_config(self.sandbox, {"cors_allowed_origins": _ALLOWED})

    def test_top_level_alias_with_server_precedence_on_both_real_entrypoints(self):
        """Top-level alias works; explicit server keys beat it; hostile origins fail closed."""
        cases = (
            ({}, {}, []),
            ({}, {"cors_allowed_origins": _ALLOWED}, list(_ALLOWED)),
            ({"cors_allowed_origins": [_ALLOWED[1]]},
             {"cors_allowed_origins": [_ALLOWED[0]]}, [_ALLOWED[1]]),
            ({"trusted_origins": [_ALLOWED[1]]},
             {"cors_allowed_origins": _ALLOWED}, [_ALLOWED[1]]),
            ({"allowed_origins": [_ALLOWED[1]]},
             {"cors_allowed_origins": _ALLOWED}, [_ALLOWED[1]]),
            ({"cors_allowed_origins": ["*"]},
             {"cors_allowed_origins": _ALLOWED}, []),
            ({"trusted_origins": ["*"]},
             {"cors_allowed_origins": _ALLOWED}, []),
            ({}, {"cors_allowed_origins": ["*", _ALLOWED[0]]}, []),
        )
        for server_section, top_level, expected in cases:
            with self.subTest(server=server_section, top=top_level):
                _write_synthetic_config(self.sandbox, server_section, top_level)
                try:
                    probes = {
                        mode: _run_entrypoint_probe(self.sandbox, mode, _ALLOWED, _HOSTILE)
                        for mode in ("factory", "legacy")
                    }
                    self.assertEqual(probes["factory"], probes["legacy"])
                    for mode, probe in probes.items():
                        self.assertEqual(probe["resolved_origins"], expected)
                        for origin in expected:
                            self.assertEqual(probe["allowed"][origin]["acao"], [origin])
                            self.assertEqual(probe["allowed"][origin]["acac"], [])
                        for origin in _HOSTILE + [o for o in _ALLOWED if o not in expected]:
                            result = probe["allowed"].get(origin, probe["hostile"].get(origin))
                            self.assertEqual(result["acao"], [], f"{mode} allowed {origin}")
                            self.assertEqual(result["acac"], [])
                        self.assertEqual(
                            probe["preflight_allowed"]["acao"],
                            [_ALLOWED[0]] if _ALLOWED[0] in expected else [],
                        )
                        self.assertEqual(probe["preflight_hostile"]["acao"], [])
                finally:
                    _write_synthetic_config(self.sandbox, {"cors_allowed_origins": _ALLOWED})

    def test_canonical_key_precedence_on_both_real_entrypoints(self):
        _write_synthetic_config(
            self.sandbox,
            {"cors_allowed_origins": [_ALLOWED[0]], "trusted_origins": [_ALLOWED[1]],
             "allowed_origins": ["https://ignored.example"]},
        )
        try:
            probes = {
                mode: _run_entrypoint_probe(self.sandbox, mode, _ALLOWED, _HOSTILE)
                for mode in ("factory", "legacy")
            }
            self.assertEqual(probes["factory"], probes["legacy"])
            for probe in probes.values():
                self.assertEqual(probe["resolved_origins"], [_ALLOWED[0]])
                self.assertEqual(probe["allowed"][_ALLOWED[0]]["acao"], [_ALLOWED[0]])
                self.assertEqual(probe["allowed"][_ALLOWED[1]]["acao"], [])
        finally:
            _write_synthetic_config(self.sandbox, {"cors_allowed_origins": _ALLOWED})

    def test_default_cors_when_no_explicit_origin_key_on_real_entrypoints(self):
        _write_synthetic_config(self.sandbox, {})
        try:
            probes = {
                mode: _run_entrypoint_probe(self.sandbox, mode, _ALLOWED, _HOSTILE)
                for mode in ("factory", "legacy")
            }
            self.assertEqual(probes["factory"], probes["legacy"])
            for probe in probes.values():
                self.assertEqual(probe["resolved_origins"], [])
                self.assertEqual(probe["same_origin"]["acao"], [])
                for origin in _ALLOWED + _HOSTILE:
                    result = probe["allowed"].get(origin, probe["hostile"].get(origin))
                    self.assertEqual(result["acao"], [], f"default allowed {origin}")
                    self.assertEqual(result["acac"], [])
                self.assertEqual(probe["preflight_allowed"]["acao"], [])
        finally:
            _write_synthetic_config(self.sandbox, {"cors_allowed_origins": _ALLOWED})

    def test_wildcard_config_on_real_entrypoints_fails_closed(self):
        _write_synthetic_config(self.sandbox, {"cors_allowed_origins": ["*"]})
        try:
            for mode in ("factory", "legacy"):
                with self.subTest(mode=mode):
                    probe = _run_entrypoint_probe(self.sandbox, mode, _ALLOWED, _HOSTILE)
                    for origin in _ALLOWED + _HOSTILE:
                        self.assertEqual(probe["allowed"].get(origin, probe["hostile"].get(origin))["acao"], [])
                    self.assertEqual(probe["preflight_allowed"]["acao"], [])
        finally:
            _write_synthetic_config(self.sandbox, {"cors_allowed_origins": _ALLOWED})

    def test_loopback_bind_and_debug_false_on_live_synthetic_server(self):
        """Real launcher binds loopback only and does not enable debug reloader."""
        import time
        from urllib.request import urlopen

        port = available_port()
        with TemporaryDirectory(prefix="lt_cors_bind_") as tmp:
            root = materialize(Path(tmp) / "sandbox", port)
            seed(root)
            _copy_current_server_into(root)
            _write_synthetic_config(
                root,
                {"host": "127.0.0.1", "port": port, "debug": False,
                 "cors_allowed_origins": _ALLOWED},
            )
            scripts = root / "scripts"
            scripts.mkdir()
            shutil.copyfile(_SOURCE_ROOT / "scripts" / "launch_server.py", scripts / "launch_server.py")
            shutil.copyfile(_SOURCE_ROOT / "run_app.py", root / "run_app.py")
            env = {
                k: v for k, v in os.environ.items()
                if k.upper() not in {"PYTHONPATH", "PYTHONHOME"}
            }
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            env["LEARNING_TOOL_BACKEND"] = "factory"
            launched = subprocess.run(
                [sys.executable, "-I", str(scripts / "launch_server.py")],
                cwd=str(root), env=env, capture_output=True, text=True, timeout=20,
            )
            self.assertEqual(launched.returncode, 0, launched.stderr)
            pid = int((root / ".run" / "server.pid").read_text().strip())
            try:
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    try:
                        with urlopen(f"http://127.0.0.1:{port}/api/health", timeout=0.5) as resp:
                            if resp.status == 200:
                                break
                    except (OSError, TimeoutError):
                        time.sleep(0.15)
                else:
                    log = (root / ".run" / "server.log").read_text(
                        encoding="utf-8", errors="replace"
                    )
                    self.fail(f"synthetic launcher did not serve health: {log[-700:]}")
                log = (root / ".run" / "server.log").read_text(
                    encoding="utf-8", errors="replace"
                )
                self.assertIn("Running on http://127.0.0.1:", log)
                self.assertNotIn("0.0.0.0", log)
                self.assertNotIn("Debug mode: on", log)
            finally:
                try:
                    os.kill(pid, 15 if os.name == "posix" else signal.SIGTERM)
                except (ProcessLookupError, OSError):
                    pass
                time.sleep(0.3)


if __name__ == "__main__":
    unittest.main()
