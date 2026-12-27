"""server.app.cors_policy - 本地监听器的共享 CORS 运行时安全默认策略。

#99（local bind + CORS）：Factory 与 Legacy 两个入口共用这一份策略，
不再各自调用无约束的 ``CORS(app)``。

策略要点：
- **同源运行**由浏览器原生允许，不需要 CORS 响应头；因此默认不配置任何
  允许源，响应不携带 ``Access-Control-Allow-Origin``（也不发送 ``*``）。
- 只有配置中 **显式** 列出的可信源（``server.cors_allowed_origins`` 或
  兼容别名 ``server.trusted_origins`` / ``server.allowed_origins`` /
  顶层 ``cors_allowed_origins``）可获得 CORS 响应头。
- 条目的语法为严格的 ``http(s)://host[:port]``（不含路径 / 查询 / 片段 /
  用户信息 / 通配符 / 正则元字符），按归一化后的 origin 精确匹配；
  不启用 ``supports_credentials``，也不发送通配符。
- 显式配置含通配符 / 正则 / 非法语法时 **fail closed**：忽略非法条目，
  绝不退化为 ``*``；若列表中存在任何非法条目，整份配置视为空（拒绝全部
  跨域源），避免半吊子白名单带来意外放行。
"""

from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlsplit

from flask import Flask

__all__ = [
    "CORS_CONFIG_KEYS",
    "normalize_origin",
    "resolve_allowed_origins",
    "configure_cors",
]

#: 服务于同一策略的配置键（按优先级从高到低），兼容历史命名。
CORS_CONFIG_KEYS = (
    ("server", "cors_allowed_origins"),
    ("server", "trusted_origins"),
    ("server", "allowed_origins"),
    (None, "cors_allowed_origins"),
)

_ALLOWED_ORIGINS_KEY = "_cors_allowed_origins"
_ALLOWED_METHODS = frozenset({"GET", "HEAD", "POST", "OPTIONS", "PUT", "PATCH", "DELETE"})

_SCHEME_RE = re.compile(r"^https?$", re.IGNORECASE)
_HOST_RE = re.compile(
    r"^(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)*"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$"
    r"|^[0-9]{1,3}(?:\.[0-9]{1,3}){3}$"
    r"|^[0-9A-Fa-f:]+$"
)
_INVALID_ORIGIN_CHARS = re.compile(r"[*?^$(){}\\|]")
_DEFAULT_PORT = {"http": "80", "https": "443"}


def normalize_origin(value) -> str | None:
    """把单个显式可信源归一化为 ``scheme://host[:port]``；非法即返回 None。

    仅接受 http/https、合法主机名（或 IPv4 / 方括号 IPv6）、可选数字端口；
    拒绝通配符、正则、路径、查询、片段、用户信息与任何非字符串输入。
    """
    if not isinstance(value, str):
        return None
    raw = value.strip().rstrip("/")
    if not raw or _INVALID_ORIGIN_CHARS.search(raw):
        return None
    try:
        parts = urlsplit(raw)
    except ValueError:
        return None
    scheme = (parts.scheme or "").lower()
    if not _SCHEME_RE.match(scheme):
        return None
    if parts.username is not None or parts.password is not None:
        return None
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        return None
    host = parts.hostname
    if not host or not _HOST_RE.match(host):
        return None
    if ":" in host:
        try:
            ipaddress.IPv6Address(host)
        except ValueError:
            return None
    elif all(part.isdigit() for part in host.split(".")):
        try:
            ipaddress.IPv4Address(host)
        except ValueError:
            return None
    try:
        port = parts.port
    except ValueError:
        return None
    if port is not None and not (1 <= port <= 65535):
        return None
    # 严格重建：禁止 netloc 中夹带非规范字符（如 'localhost:80@evil'、
    # 空的 IPv6 方括号内容、Unicode 宿主等）。
    expected_netloc = (
        f"[{host}]:{port}" if ":" in host and port is not None
        else f"[{host}]" if ":" in host
        else f"{host}:{port}" if port is not None
        else host
    )
    if parts.netloc.rstrip(".").casefold() != expected_netloc.casefold():
        return None
    # 重建 canonical origin，统一大小写并省略默认端口。
    host_out = f"[{host}]" if ":" in host else host.lower()
    scheme_out = scheme.lower()
    if port is not None and str(port) != _DEFAULT_PORT[scheme_out]:
        return f"{scheme_out}://{host_out}:{port}"
    return f"{scheme_out}://{host_out}"


def _iter_configured_origins(cfg: dict):
    """按优先级取出第一处显式配置的可信源列表（不合并多个键）。"""
    if not isinstance(cfg, dict):
        return None
    for section, key in CORS_CONFIG_KEYS:
        holder = cfg.get(section) if section is not None else cfg
        if not isinstance(holder, dict) or key not in holder:
            continue
        value = holder[key]
        if value is None:
            return []
        if isinstance(value, str):
            return [item for item in value.split(",")]
        if isinstance(value, (list, tuple, frozenset, set)):
            return list(value)
        # 非字符串 / 非序列的显式配置 ⇒ fail closed，不视为"未配置"。
        return [value]
    return None


def resolve_allowed_origins(cfg: dict) -> tuple[str, ...]:
    """解析显式可信源；无配置 / 非法配置均返回空元组（拒绝跨域）。"""
    raw = _iter_configured_origins(cfg)
    if not raw:
        return ()
    normalized = []
    for item in raw:
        origin = normalize_origin(item)
        if origin is None:
            # 任何非法条目都使整份显式白名单失效（fail closed）。
            return ()
        if origin not in normalized:
            normalized.append(origin)
    return tuple(normalized)


def configure_cors(app, cfg: dict | None = None):
    """为 Flask app 装配共享 CORS 策略（Factory / Legacy 唯一入口）。

    ``cfg`` 省略时回退到 :func:`server.app.config.load_config`；也可直接
    传入合成配置 dict，便于测试注入可信源。

    只登记 app 级 ``after_request`` 钩子：Flask-CORS 的 ``CORS(app)`` 会改写
    进程级 ``Flask.after_request_funcs[None]``，导致同一进程内后续创建的其它
    Flask app 隐式继承宽松 CORS；而且它把含 ``[``/``]`` 的 IPv6 origin 当作
    正则处理，无法做到严格精确匹配。这里用显式源的精确比对替代，同源/未配置/
    敌意源一律不返回 CORS 头，绝不发送 ``*`` 或凭据头。
    """
    if cfg is None:
        from server.app.config import load_config

        cfg = load_config()
    origins = resolve_allowed_origins(cfg)
    app.config[_ALLOWED_ORIGINS_KEY] = frozenset(origin.casefold() for origin in origins)

    def _cors_hook(response):
        from flask import request

        origin = request.headers.get("Origin")
        if not origin or origin.casefold() not in app.config[_ALLOWED_ORIGINS_KEY]:
            return response
        response.headers.add("Access-Control-Allow-Origin", origin)
        response.headers.add("Vary", "Origin")
        response.headers.add("Access-Control-Expose-Headers", "Content-Type")
        if request.method == "OPTIONS":
            requested_method = request.headers.get("Access-Control-Request-Method", "").upper()
            if requested_method in _ALLOWED_METHODS:
                response.headers.add("Access-Control-Allow-Methods", ", ".join(sorted(_ALLOWED_METHODS)))
                response.headers.add(
                    "Access-Control-Allow-Headers",
                    request.headers.get("Access-Control-Request-Headers") or "Content-Type",
                )
        response.headers.add("Access-Control-Allow-Private-Network", "false")
        return response

    app.after_request(_cors_hook)
    return app
