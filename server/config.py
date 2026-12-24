"""server.config - thin re-export of the single configuration owner.

BE-6（#117）：配置的唯一实现是 :mod:`server.app.config`。本模块此前另持
一份加载器（``DEFAULT_CONFIG`` + ``load_config``），与 ``server.app.config``
构成双事实源，两个入口的默认值可能分叉。现在这里只做再导出，保留历史
导入路径 ``from server.config import load_config`` 的兼容性。
"""
from __future__ import annotations

from server.app.config import (  # noqa: F401
    DEFAULT_CONFIG,
    PROJECT_ROOT,
    config_path,
    load_config,
)

__all__ = ["DEFAULT_CONFIG", "PROJECT_ROOT", "config_path", "load_config"]
