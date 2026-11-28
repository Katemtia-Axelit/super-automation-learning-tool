"""server.services.free_card_suggest — 自由卡「帮我选」的 **服务层**。

AR03-ROUTE-G02 / Issue #59-a。

定位
----
把「从 **已批准** 策略的候选池里取一条活动建议」这件事放在 **服务层**，
让 HTTP 边界（``server/blueprints/gacha_bp.py``）只做协议转换。

前端消费点（**契约来源**）
--------------------------
* ``static/app.js`` L1439
* ``static/modules/free-card/index.js`` L218

两处的消费逻辑 **逐字一致**：

1. 请求 ``GET /api/gacha/free-card/suggestion``；
2. 读 ``data.suggestion.activity``（必须是 **字符串**）；
3. ``activity.trim()`` 后为空 → 提示「暂时没有可用的活动建议」；
4. 长度 > ``FREE_CARD_MAX_ACTIVITY_LENGTH`` → 拒绝；
5. 含控制字符 ``[\\x00-\\x1f\\x7f]`` → 拒绝；
6. 否则 **只** 写入活动输入框（**不** 自动提交、**不** 启动计时、
   **不** 改理由输入框）。

⇒ 成功响应体必须形如::

    {"suggestion": {"activity": "...", "category": "...", "minutes": 25}}

失败语义
--------
**只读**：不写库、不写 vault、不调用模型。

策略缺失 / 非法时，``server/services/free_card_policy.py`` 给出 4 类
稳定的 reason code：

=========================================  ==========================
reason code                                含义
=========================================  ==========================
``free_card_time_options_missing``         策略里没有自由卡时长
``free_card_time_options_invalid``         策略里的时长不合法
``free_card_activity_candidates_missing``  策略里没有候选活动
``free_card_activity_candidates_invalid``  候选活动不合法
=========================================  ==========================

前端对 **任何** 失败都走同一条路径（保留用户输入 + 提示），因此本服务
统一返回 ``(payload, http_status)``，失败时状态码为 **422**，
响应体里带上稳定的 ``reason`` code 供审计。

**绝不** 编造活动、**绝不** 回落内置想象的活动列表、**绝不** 回落
``tasks.estimated_time``。
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from server.services import free_card_policy
from server.services.agent_policy import default_policy_dir

#: 失败时的 HTTP 状态码（前端对 422 与网络失败走同一条降级路径）。
UNPROCESSABLE = 422


def resolve_policy_dir(project_root: Optional[str] = None,
                       override: Optional[str] = None) -> str:
    """解析策略目录。

    优先使用 ``override``（测试可注入合成目录）；否则回退到项目根下的
    默认目录 ``<project_root>/data/agent-policy``。**绝不** 创建目录。
    """
    if override:
        return str(override)
    if project_root:
        return default_policy_dir(str(project_root))
    return default_policy_dir(".")


def suggest_activity(policy_dir: str) -> Tuple[Dict[str, Any], int]:
    """返回 ``(响应体, HTTP 状态码)``。

    成功 → ``200`` + ``{"suggestion": {...}, "candidate_count": N}``。
    失败 → ``422`` + ``{"error": ..., "reason": "<稳定 reason code>"}``。
    """
    try:
        policy = free_card_policy.read_free_card_policy(policy_dir)
    except Exception:  # pragma: no cover - 任何意外都 fail closed
        return (
            {
                "error": "自由卡策略不可用",
                "reason": free_card_policy.REASON_POLICY_NOT_INITIALIZED,
            },
            UNPROCESSABLE,
        )

    if not policy.get("ok"):
        return (
            {
                "error": "自由卡策略不可用",
                "reason": policy.get("reason")
                or free_card_policy.REASON_POLICY_NOT_INITIALIZED,
            },
            UNPROCESSABLE,
        )

    try:
        result = free_card_policy.suggest_free_card_activity(policy)
    except free_card_policy.FreeCardPolicyError as exc:
        return {"error": exc.message, "reason": exc.code}, UNPROCESSABLE
    except Exception:  # pragma: no cover - 任何意外都 fail closed
        return (
            {
                "error": "没有可用的活动建议",
                "reason": free_card_policy.REASON_CANDIDATES_MISSING,
            },
            UNPROCESSABLE,
        )

    return result, 200


__all__ = ["UNPROCESSABLE", "resolve_policy_dir", "suggest_activity"]