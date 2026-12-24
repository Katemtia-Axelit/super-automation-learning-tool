"""server.app.config - 配置加载（Phase 1 收紧版）.

设计：
- 返回 dict 而非 module-level CONFIG（避免循环 import + 便于测试 override）
- 路径全部基于 `项目根`（config/config.json 所在目录）
- 保持与原 backend_api.py 行为一致：端口 5000 / 路径 src/notes/...
"""

import copy
import json
import os

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))

#: 配置的默认值（缺文件 / 缺段时的权威兜底）。
#: BE-6（#117）：``server/config.py`` 曾是第二份加载器并自带同名常量；
#: 现在它只再导出这里的一份，两个入口不会再各持一套默认值。
DEFAULT_CONFIG = {
    "server": {"port": 5000, "host": "0.0.0.0", "debug": True},
    "obsidian": {
        "vault_path": "src/notes/vault",
        "notes_directory": "src/notes/vault",
    },
    "api": {"openai_api_key": "", "claude_api_key": ""},
    "database": {"task_db_path": "data/task_publisher.db"},
}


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


def load_config():
    """Read config/config.json; fall back to defaults on missing/unreadable.

    Returns a dict augmented with derived keys:
    - _project_root: absolute path
    - _static_dir: absolute path of /static
    - _db_path: absolute path of sqlite db
    - _notes_dir: absolute path of obsidian notes dir
    - _config_path: absolute path of config/config.json
    """
    cfg = _default_config()
    if os.path.isfile(config_path()):
        try:
            with open(config_path(), "r", encoding="utf-8") as f:
                loaded = json.load(f)
            # 浅合并：仅覆盖提供的 key
            for top in loaded:
                if isinstance(loaded[top], dict) and isinstance(cfg.get(top), dict):
                    cfg[top].update(loaded[top])
                else:
                    cfg[top] = loaded[top]
        except (json.JSONDecodeError, OSError):
            pass  # 用默认

    cfg["_project_root"] = PROJECT_ROOT
    cfg["_static_dir"] = os.path.join(PROJECT_ROOT, "static")
    cfg["_db_path"] = os.path.join(
        PROJECT_ROOT, cfg["database"].get("task_db_path", "data/task_publisher.db")
    )
    cfg["_notes_dir"] = cfg["obsidian"].get(
        "notes_directory", "src/notes/vault"
    )
    cfg["_config_path"] = config_path()
    cfg["_prompts_dir"] = os.path.join(PROJECT_ROOT, "src", "notes", "prompts")
    # AR03-ROUTE-G03（#59-b）：raw / 已分类 目录 **独立于** vault 目录 ——
    # legacy ``backend_api.py`` 的 ``RAW_DIR`` / ``CLASSIFIED_DIR`` 是
    # ``<project_root>/src/notes/{未分类,已分类}``（**不**在 vault 之下）。
    # 迁移到 ``agent_bp`` 时若把它们挂在 vault 之下，会读错目录 ⇒
    # 显式派生并允许 cfg 覆盖（合成环境注入自己的路径）。
    cfg["_raw_dir"] = os.path.join(PROJECT_ROOT, "src", "notes", "未分类")
    cfg["_classified_dir"] = os.path.join(PROJECT_ROOT, "src", "notes", "已分类")
    return cfg


__all__ = ["DEFAULT_CONFIG", "config_path", "load_config", "PROJECT_ROOT"]
