"""server.ai.llm_client — LLM HTTP 调用的 **唯一** 入口（AR03-ROUTE-G03 / #59-b）。

背景
----
Stage 6 之前，LLM 调用住在 legacy 单体 ``server/backend_api.py`` 的
``call_llm()`` 里。本模块把它抽出来，成为 Agent 域（``agent_bp``）的
**唯一** 依赖 —— BP / Service 都 **不再** import legacy 单体。

为什么单独一个模块
------------------
* ``server/services/agent.py`` 是 **业务编排**（不碰网络）；
* ``server/ai/llm_client.py`` 是 **网络适配**（只管 HTTP 与凭据）；
* 两者分离 ⇒ 业务规则可被 **离线** 测试（不发起真实网络请求）。

安全边界
--------
* **绝不** 在日志 / 异常里回显 API key；
* 缺 key 时抛 :class:`LLMConfigurationError`（fail-closed，不静默降级）；
* 请求体里只有 prompt 与 user message，不含本地文件路径以外的敏感信息。
"""

from __future__ import annotations

import json
import urllib.request
from typing import Any, Dict, Optional

__all__ = [
    "DEFAULT_API_BASE",
    "DEFAULT_MAX_TOKENS",
    "DEFAULT_MODEL",
    "DEFAULT_TEMPERATURE",
    "LLMConfigurationError",
    "build_chat_payload",
    "call_llm",
    "resolve_api_credentials",
]

#: 默认 OpenAI 兼容端点。
DEFAULT_API_BASE = "https://api.openai.com/v1"

#: 默认模型。
DEFAULT_MODEL = "gpt-4o-mini"

#: 默认采样温度（与 legacy ``call_llm`` 一致）。
DEFAULT_TEMPERATURE = 0.7

#: 默认最大输出 token（与 legacy ``call_llm`` 一致）。
DEFAULT_MAX_TOKENS = 4096


class LLMConfigurationError(RuntimeError):
    """LLM 调用缺少必要配置（API key / api_base / model）。

    **fail-closed**：调用方必须把它转成用户可读的错误，**绝不** 静默
    降级为「无输出」。
    """


def resolve_api_credentials(api_config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """从配置子对象解析 LLM 凭据。

    优先级：``openai_api_key`` → ``claude_api_key``（与 legacy 一致）。

    抛 :class:`LLMConfigurationError`：

    * 配置缺失 / 不是字典；
    * 两个 key 都为空。
    """
    if not isinstance(api_config, dict):
        raise LLMConfigurationError("API密钥未配置，请在设置页面填入OpenAI或Claude密钥")
    api_key = api_config.get("openai_api_key") or api_config.get("claude_api_key") or ""
    if not api_key:
        raise LLMConfigurationError("API密钥未配置，请在设置页面填入OpenAI或Claude密钥")
    return {
        "api_key": api_key,
        "api_base": str(api_config.get("api_base") or DEFAULT_API_BASE).rstrip("/"),
        "model": str(api_config.get("model") or DEFAULT_MODEL),
    }


def build_chat_payload(
    system_prompt: str,
    user_message: str,
    model: str,
    *,
    temperature: float = DEFAULT_TEMPERATURE,
    max_tokens: int = DEFAULT_MAX_TOKENS,
) -> bytes:
    """构造 chat/completions 的请求体（UTF-8 编码的 JSON）。

    请求体形状与 legacy ``call_llm`` **逐条一致**（模型 / 消息顺序 /
    temperature / max_tokens），保证迁移后 **不** 改变上游行为。
    """
    body = json.dumps(
        {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
    ).encode("utf-8")
    return body


def call_llm(
    system_prompt: str,
    user_message: str,
    api_config: Optional[Dict[str, Any]],
    *,
    timeout: int = 120,
) -> str:
    """调用 OpenAI 兼容的 chat/completions 端点，返回消息正文。

    失败时抛异常（调用方负责转成 HTTP 500 + ``{"error": str(e)}``）。
    """
    creds = resolve_api_credentials(api_config)
    payload = build_chat_payload(system_prompt, user_message, creds["model"])
    request = urllib.request.Request(
        f"{creds['api_base']}/chat/completions",
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {creds['api_key']}",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = json.loads(response.read())
    return body["choices"][0]["message"]["content"]
