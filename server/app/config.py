"""server.app.config - 配置加载（Phase 1 收紧版 / #142 知识根唯一解析 owner）。

设计：
- 返回 dict 而非 module-level CONFIG（避免循环 import + 便于测试 override）
- 路径全部基于 `项目根`（config/config.json 所在目录）
- 保持与原 backend_api.py 行为一致：端口 5000 / 路径 src/notes/...
- #142：本模块是 ``knowledge_root`` / 旧 ``obsidian`` 路径的**唯一**解析 owner；
  Factory 与 Legacy 两个真实入口共用 :func:`load_config` 的派生结果。
"""

import ast
import copy
import json
import os
import re
import stat

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))

#: 配置的默认值（缺文件 / 缺段时的权威兜底）。
#: BE-6（#117）：``server/config.py`` 曾是第二份加载器并自带同名常量；
#: 现在它只再导出这里的一份，两个入口不会再各持一套默认值。
#:
#: #99：默认只监听 loopback、关闭 debug、不放开任何跨域源（同源使用
#: 浏览器原生策略，不经 CORS；跨域须显式配置可信源）。
DEFAULT_CONFIG = {
    "server": {
        "port": 5000,
        "host": "127.0.0.1",
        "debug": False,
        "cors_allowed_origins": [],
    },
    "obsidian": {
        "vault_path": "src/notes/vault",
        "notes_directory": "src/notes/vault",
    },
    "api": {"openai_api_key": "", "claude_api_key": ""},
    "database": {"task_db_path": "data/task_publisher.db"},
}

#: 旧布局下与 vault 平行的三个目录（``src/notes/{prompts,未分类,已分类}``）。
_LEGACY_SIBLING_DIR = {
    "_prompts_dir": "prompts",
    "_raw_dir": "未分类",
    "_classified_dir": "已分类",
}

_REMOTE_URL_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://|^//|^\\\\", re.IGNORECASE)


class ConfigPathError(ValueError):
    """显式配置的路径无效 —— fail closed，禁止回落旧库或继续写入。"""


def _default_config():
    return copy.deepcopy(DEFAULT_CONFIG)


def config_path() -> str:
    """返回项目根下 ``config/config.json`` 的绝对路径。

    AR03-ROUTE-G03（#59-b）：``server.services.config.resolve_config_path``
    需要一个 **不依赖 app 上下文** 的兜底解析路径。合成环境通过
    ``app.config["_config_path"]`` 注入自己的路径 ⇒ 这里的返回值只在
    「没有 app 上下文」时被使用。
    """
    return os.path.join(PROJECT_ROOT, "config", "config.json")


def _validate_explicit_path(value, field_name: str) -> str:
    """校验显式配置的路径字符串；非法即抛 :class:`ConfigPathError`。

    允许本地绝对路径与项目相对路径；拒绝空串、NUL、远端 URL / UNC、
    以及越出 ``PROJECT_ROOT`` 的项目相对路径（``..``）。
    """
    if not isinstance(value, str) or not value.strip():
        raise ConfigPathError(f"{field_name}: 路径必须是非空字符串")
    raw = value.strip()
    if "\0" in raw:
        raise ConfigPathError(f"{field_name}: 路径含 NUL 字符")
    if _REMOTE_URL_RE.match(raw):
        raise ConfigPathError(f"{field_name}: 拒绝远端 URL / UNC 路径 {raw!r}")
    # Windows 盘符形式（C:\... / C:/...）只接受本地盘符，不接受设备/远端形式。
    if re.match(r"^[a-zA-Z]:", raw) and not re.match(r"^[a-zA-Z]:[\\/]", raw):
        raise ConfigPathError(f"{field_name}: 非法盘符路径 {raw!r}")
    if os.path.isabs(raw):
        return os.path.abspath(raw)
    root_abs = os.path.abspath(PROJECT_ROOT)
    candidate = os.path.abspath(os.path.join(root_abs, raw))
    if candidate != root_abs and not candidate.startswith(root_abs + os.sep):
        raise ConfigPathError(f"{field_name}: 项目相对路径越出项目根 {raw!r}")
    return candidate


def _resolve_knowledge_paths(cfg: dict, loaded: dict) -> dict:
    """解析知识根并派生全部绝对路径（纯函数，供合成配置单测直接调用）。

    ``loaded`` 是用户配置文件中的**显式**顶层/子对象内容（缺文件时为 ``{}``）；
    ``cfg`` 是已完成默认合并的配置 dict。二者分离，使默认值不会与显式字段
    混同判定优先级。

    优先级：
    1. 显式 ``knowledge_root`` —— 直接作为根本身，**不**追加 ``vault``；
       派生 ``vault`` / ``prompts`` / ``未分类`` / ``已分类`` 于其下。
    2. 显式 ``obsidian.notes_directory``  > 显式 ``obsidian.vault_path`` ——
       按各自原路径语义直接作为 ``_notes_dir``，**不**再追加 ``vault``；
       平行目录保持旧布局 ``<project_root>/src/notes/...``。
    3. 缺文件 / 缺显式字段 —— 默认 ``src/notes/vault`` 与其平行目录。

    任何**显式**路径非法时抛 :class:`ConfigPathError`，绝不回落到旧库。
    """
    explicit_obsidian = loaded.get("obsidian")
    if not isinstance(explicit_obsidian, dict):
        explicit_obsidian = {}
    explicit_notes_dir = explicit_obsidian.get("notes_directory")
    explicit_vault_path = explicit_obsidian.get("vault_path")

    derived = {}
    if "knowledge_root" in loaded:
        root = _validate_explicit_path(loaded["knowledge_root"], "knowledge_root")
        derived["_knowledge_root"] = root
        derived["_knowledge_root_source"] = "knowledge_root"
        derived["_notes_dir"] = os.path.join(root, "vault")
        derived["_prompts_dir"] = os.path.join(root, "prompts")
        derived["_raw_dir"] = os.path.join(root, "未分类")
        derived["_classified_dir"] = os.path.join(root, "已分类")
        return derived

    # 任何显式提供的旧字段都先校验（含与 obsidian 并存的顶层冗余字段），
    # 避免因非法配置被静默忽略而继续写入默认位置。
    for field_name, value in (
        ("notes_directory", loaded.get("notes_directory")),
        ("vault_path", loaded.get("vault_path")),
        ("obsidian.notes_directory", explicit_notes_dir),
        ("obsidian.vault_path", explicit_vault_path),
    ):
        if value is not None:
            _validate_explicit_path(value, field_name)

    obsidian = cfg.get("obsidian")
    if not isinstance(obsidian, dict):
        obsidian = {}
    raw_notes_dir = (
        explicit_notes_dir
        if explicit_notes_dir is not None
        else explicit_vault_path
    )
    if raw_notes_dir is not None:
        notes_dir = _validate_explicit_path(
            raw_notes_dir,
            "obsidian.notes_directory" if explicit_notes_dir is not None
            else "obsidian.vault_path",
        )
        source = "obsidian"
    else:
        notes_dir = os.path.abspath(
            os.path.join(
                PROJECT_ROOT,
                DEFAULT_CONFIG["obsidian"]["notes_directory"],
            )
        )
        source = "default"

    legacy_knowledge_root = os.path.join(PROJECT_ROOT, "src", "notes")
    derived["_knowledge_root"] = legacy_knowledge_root
    derived["_knowledge_root_source"] = source
    derived["_notes_dir"] = notes_dir
    for key, name in _LEGACY_SIBLING_DIR.items():
        derived[key] = os.path.join(legacy_knowledge_root, name)
    return derived


def resolve_knowledge_root(cfg: dict, loaded=None) -> dict:
    """对外暴露的唯一知识根解析入口；返回派生绝对路径 dict。

    ``loaded`` 省略时把 ``cfg`` 视为显式配置（便于合成单测直接传入配置 dict）。
    """
    return _resolve_knowledge_paths(cfg, loaded if loaded is not None else cfg)


def _assert_config_path_is_regular_file(path: str) -> None:
    """校验已存在的配置路径是普通文件（非目录 / 设备 / symlink / junction）。

    只检查路径本身，不读取内容、不回显配置正文；失败即抛
    :class:`ConfigPathError`，绝不回落默认配置。
    """
    is_link = os.path.islink(path)
    is_junction = getattr(os.path, "isjunction", None)
    junction = bool(is_junction(path)) if is_junction is not None else False
    try:
        info = os.lstat(path)
    except OSError as exc:
        raise ConfigPathError("config/config.json: 配置文件不可读") from exc
    if is_link or junction or not stat.S_ISREG(info.st_mode):
        raise ConfigPathError("config/config.json: 配置路径不是普通文件")


def _merge_explicit_config(cfg: dict, loaded: dict) -> None:
    """Merge only **explicitly** configured keys over defaults.

    Default sections are merged key-by-key; the four CORS keys in
    :data:`server.app.cors_policy.CORS_CONFIG_KEYS` are mutually exclusive
    aliases (canonical ``server.cors_allowed_origins`` first). If any of them
    is explicitly provided at top level or in ``server``, remove the default
    ``server.cors_allowed_origins`` placeholder so it cannot shadow the
    explicit configuration. Explicit ``server`` keys still win over top-level
    aliases by alias order; canonical precedence is enforced by
    :func:`server.app.cors_policy.resolve_allowed_origins`.
    """
    from server.app.cors_policy import CORS_CONFIG_KEYS

    if any(
        key in (loaded if section is None else loaded.get(section, {}))
        for section, key in CORS_CONFIG_KEYS
        if section is None or isinstance(loaded.get(section), dict)
    ):
        cfg["server"].pop("cors_allowed_origins", None)
    for top in loaded:
        if isinstance(loaded[top], dict) and isinstance(cfg.get(top), dict):
            cfg[top].update(loaded[top])
        else:
            cfg[top] = loaded[top]


def load_config():
    """Read config/config.json; fail closed on invalid existing config.

    缺文件时沿用默认配置；路径已存在但不是普通文件 / 不可读 / JSON 损坏 /
    顶层非对象 / 显式路径非法时抛 :class:`ConfigPathError`，绝不回落默认
    （避免外部根保护被绕过）。

    Returns a dict augmented with derived keys:
    - _project_root: absolute path
    - _static_dir: absolute path of /static
    - _db_path: absolute path of sqlite db
    - _notes_dir: absolute path of obsidian notes dir
    - _config_path: absolute path of config/config.json
    - _knowledge_root / _knowledge_root_source: #142 知识根与来源
    - _prompts_dir / _raw_dir / _classified_dir: 派生目录绝对路径
    """
    cfg = _default_config()
    loaded = {}
    path = config_path()
    if os.path.lexists(path):
        _assert_config_path_is_regular_file(path)
        try:
            with open(path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
        except (json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
            raise ConfigPathError(
                "config/config.json: 配置文件不可读或 JSON 损坏"
            ) from exc
        if not isinstance(loaded, dict):
            raise ConfigPathError("config/config.json: 配置顶层必须是 JSON 对象")
        # 浅合并：仅覆盖提供的 key（CORS 别名不被默认空键遮蔽）
        _merge_explicit_config(cfg, loaded)

    cfg["_project_root"] = PROJECT_ROOT
    cfg["_static_dir"] = os.path.join(PROJECT_ROOT, "static")
    cfg["_db_path"] = os.path.join(
        PROJECT_ROOT, cfg["database"].get("task_db_path", "data/task_publisher.db")
    )
    cfg["_config_path"] = config_path()
    cfg.update(_resolve_knowledge_paths(cfg, loaded))
    return cfg


__all__ = [
    "DEFAULT_CONFIG",
    "ConfigPathError",
    "config_path",
    "load_config",
    "resolve_knowledge_root",
    "PROJECT_ROOT",
]
