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
* AR03-ROUTE-G03（#59-b）：``config_bp`` / ``prompts_bp`` / ``discard_bp`` /
  ``agent_bp``

⇒ **B-b-3 之后，``server/blueprints`` 里 **没有** stub 模块了。**
"""

from . import agent_bp
from . import agent_policy_bp
from . import config_bp
from . import discard_bp
from . import exam_bank_bp
from . import feedback_bp
from . import gacha_bp
from . import health_bp
from . import index_bp
from . import knowledge_bp
from . import prompts_bp
from . import records_bp
from . import schedule_bp
from . import state_bp
from . import tags_bp
from . import tasks_bp
from . import timer_bp

__all__ = [
    # 真 Blueprint（已注册，见 server/app/app_factory.py）
    "tasks_bp",
    "gacha_bp",
    "health_bp",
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
    "agent_bp",
    "records_bp",
    "exam_bank_bp",
]

# PEP 562 lazy attribute resolution for stub BP modules.
# Importing `server.blueprints` MUST NOT trigger backend_api.py.
#
# AR03-ROUTE-G03（#59-b）B-b-3 起 **没有** stub 模块了 ⇒ 本集合为空。
# 保留本机制（而非删掉 ``__getattr__``）是为了让「将来若再引入 stub」
# 有唯一、已被测试覆盖的入口。
_STUB_BP_MODULES: set[str] = set()


def blueprint(name: str):
    """返回该域已注册的 **Blueprint 实例**。

    契约（``tests/characterize/test_stage6_prompts_agent.py`` 锁定）：

    * 返回的 **就是** :data:`server.app.app_factory.REGISTERED_BLUEPRINTS`
      里注册的那一个实例（``id()`` 相同）；
    * Blueprint 的 ``name``（``tasks`` / ``gacha`` / …）**不**必等于模块名
      （``tasks_bp`` / ``gacha_bp`` / …）。

    AR03-ROUTE-G03（#59-b）B-b-3 起，14 个域全部是 **真 Blueprint** ⇒
    本助手可以直接从包属性解析，**不需要** 再走 PEP 562 惰性路径。
    """
    if name in _STUB_BP_MODULES:
        from importlib import import_module

        module = import_module(f".{name}", __name__)
        instance = getattr(module, name, None)
        if instance is not None:
            return instance
    value = globals().get(name)
    if value is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    # 包属性是 **子模块** ⇒ 实例在 ``<module>.<name>`` 上。
    instance = getattr(value, name, None)
    if instance is None:
        raise AttributeError(
            f"module {__name__!r} has no Blueprint instance named {name!r}"
        )
    return instance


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
