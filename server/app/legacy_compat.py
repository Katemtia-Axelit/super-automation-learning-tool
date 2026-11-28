"""server.app.legacy_compat — **退役墓碑**（AR03-ROUTE-G03 / #59-b · B-b-4）。

状态
----
**RETIRED**。本模块 **不再** 注册任何路由、**不再** import legacy 单体。

退役日期：2026-11-28（批次 B-b-4，证书 ``AR03-ROUTE-G03-4``）。

退役原因
--------
兼容桥的存在意味着 **同一条业务逻辑有两个挂载点**（真 Blueprint + 桥转发）。
AR03-ROUTE-G03 把全部 14 个域迁成真 Blueprint 后，桥已无任何白名单条目：

| 域 | 真 Blueprint | 迁移批次 |
|---|---|---|
| 配置域（3 条） | ``config_bp`` | B-b-1 |
| 提示词域（5 条） | ``prompts_bp`` | B-b-1 |
| 弃牌域（3 条） | ``discard_bp`` | B-b-2 |
| Agent 域（9 条） | ``agent_bp`` | B-b-3 |
| 首页（1 条） | ``index_bp`` | B-a |
| 依赖图（1 条） | ``tasks_bp`` | B-b-4 |

替代者清单
----------
* ``server/blueprints/config_bp.py`` —— ``/api/config`` / ``/api/config/save`` / ``/api/export``
* ``server/blueprints/prompts_bp.py`` —— ``/api/prompts*``（5 条）
* ``server/blueprints/discard_bp.py`` —— ``/api/discard-pile*`` + ``move-to-discard``
* ``server/blueprints/agent_bp.py`` —— ``/api/agent/*``（9 条）
* ``server/blueprints/index_bp.py`` —— ``GET /``
* ``server/blueprints/tasks_bp.py`` —— ``GET /api/dependencies``

🔒 save-note 禁令的归属
----------------------
Agent 域的「写 Obsidian」端点恒 **403**。该禁令 **内建** 在
``server/blueprints/agent_bp.py``（``agent_service.save_note_blocked()``）
⇒ **不再** 依赖本桥注入的视图函数（那种「打补丁式」护栏在桥被删除时即失效）。

⚠️ 本文件 **不得** 再出现该端点的 URL 字面量 —— 本文件必须对
「谁提供哪条路由」保持 **零知识**。

墓碑不变量
----------
* ``EXACT_ROUTES`` 空集；
* ``PREFIX_ROUTES`` 空元组；
* ``RETIRED`` 为 ``True``；
* ``register_legacy_compat(app, config)`` 返回 **0**、**不** 注册任何路由、
  **不** import ``server.backend_api``、**不** 有任何副作用。

以上四条由 ``tests/characterize/test_legacy_surface_inventory.py`` 机械锁定。
"""

from __future__ import annotations

__all__ = ["EXACT_ROUTES", "PREFIX_ROUTES", "RETIRED", "register_legacy_compat"]


#: AR03-ROUTE-G03（#59-b）B-b-4：全部路由已归真 Blueprint ⇒ 白名单 **空集**。
EXACT_ROUTES: set[str] = set()

#: 同上：桥 **不再** 挂载任何前缀路由。
PREFIX_ROUTES: tuple[str, ...] = ()

#: 本桥已退役（墓碑标记）。
RETIRED = True


def register_legacy_compat(app, config):
    """**墓碑函数** —— 不挂载任何路由，返回 0。

    保留这个签名是为了让 **曾经** 调用过它的旧代码拿到明确的「不再挂载」
    语义，而不是 ``ImportError``。新代码 **不得** 再调用它。

    副作用契约：**零** 路由注册、**零** import；
    唯一的写操作是把 ``_compat_route_count`` 记为 ``0``
    （让调用方能读到「本桥挂了 0 条路由」这一事实，而不是读不到键）。
    """
    try:
        app.config["_compat_route_count"] = 0
    except Exception:  # pragma: no cover - 配置对象不可写时静默降级
        pass
    return 0
