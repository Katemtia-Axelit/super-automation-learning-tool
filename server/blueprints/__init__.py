"""server.blueprints — thin HTTP handlers, one file per business domain.

历史
----
Phase 1 把每个 handler 做成 ``backend_api.py`` 里同名函数的 re-export 壳，
以保证路由表不变（无路由丢失）；Phase 2 把 handler 实体搬进各域文件。

⚠️ P0 FIX 2026-08-16 (bug 3 BOMBSHELL) 仍然有效：
   **不要**在这里急切地 `from . import agent_bp, discard_bp, ...`。
   仍是 stub 的模块在顶层 `from server.backend_api import ...` ⇒ 会强制
   导入整个 3400+ 行的 ``backend_api.py``（Flask app、78 条路由注册、
   schema ensure_*、抽卡算法副作用）。
   ⇒ **真 Blueprint** 直接导出；仍是 stub 的模块保持 PEP 562
   `__getattr__` 惰性加载，只在属性真的被访问时才触发 ``backend_api``。

真 Blueprint 清单（**显式** 的事实，不靠读代码猜）
---------------------------------------------------
* Phase 1：``tasks_bp`` / ``gacha_bp`` / ``tags_bp``
* Phase 2：``state_bp`` / ``schedule_bp`` / ``feedback_bp`` / ``timer_bp`` /
  ``knowledge_bp``
* AR03-ROUTE-G02（#59-a）：``index_bp`` / ``agent_policy_bp``
* AR03-ROUTE-G03（#59-b）：``config_bp`` / ``prompts_bp`` / ``discard_bp``

仍是 stub 的模块（**不得** 注册）：``agent_bp``
"""

from .tasks_bp import tasks_bp
from .gacha_bp import gacha_bp
from .tags_bp import tags_bp
from .state_bp import state_bp
from .schedule_bp import schedule_bp
from .feedback_bp import feedback_bp
from .timer_bp import timer_bp
from .knowledge_bp import knowledge_bp
from .index_bp import index_bp
from .agent_policy_bp import agent_policy_bp
from .config_bp import config_bp
from .prompts_bp import prompts_bp
from .discard_bp import discard_bp

__all__ = [
    # 真 Blueprint（已注册，见 server/app/app_factory.py）
    "tasks_bp",
    "gacha_bp",
    "tags_bp",
    "state_bp",
    "schedule_bp",
    "feedback_bp",
    "timer_bp",
    "knowledge_bp",
    "index_bp",
    "agent_policy_bp",
    "config_bp",
    "prompts_bp",
    "discard_bp",
    # 仍是 stub 的 BP 模块名 —— 通过 __getattr__ 惰性加载。
    # **不要**注册它们：它们没有 Blueprint 实例。
    "agent_bp",
]


# PEP 562 lazy attribute resolution for stub BP modules.
# Importing `server.blueprints` MUST NOT trigger backend_api.py; only
# accessing e.g. `server.blueprints.discard_bp.api_get_discard_pile` will.
_STUB_BP_MODULES = {
    "agent_bp",
}


def __getattr__(name):
    if name in _STUB_BP_MODULES:
        from importlib import import_module
        # Import the sibling submodule — its top-level `from server.backend_api import ...`
        # will fire here, but ONLY when the caller actually touches a stub attribute.
        module = import_module(f".{name}", __name__)
        # Cache on the package namespace so subsequent accesses don't re-import.
        globals()[name] = module
        return module
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__():
    return sorted(list(__all__) + list(_STUB_BP_MODULES))
