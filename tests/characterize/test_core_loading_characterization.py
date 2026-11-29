"""AR03-FE-G04（批次 C）—— C-0 行为特征测试（**硬前置**）。

为什么需要它
------------
``src/index.html`` 是 **单点故障**：加错一个 ``<script>`` 标签 = 全站白屏。
批次 C 要恢复 ``static/core/*`` 的加载链、改 ``app.js`` 的 5 个 helper 委托、
清理白名单 —— 每一项都会动到 **加载期** 的求值顺序。

按计划 §3 批次 C 的 C-0 要求，**在动 ``src/index.html`` 之前**先补一组
行为特征测试，把「当前页面可用性」固定下来：

* 首页能加载（``GET /`` → 200 + 含关键 DOM id）；
* 核心面板能渲染（关键容器存在）；
* 5 个 helper 的行为 **不变**（``api`` / ``toast`` / ``showModal`` /
  ``closeModal`` / ``escapeHtml``）。

本文件 **只读** 生产文件，不修改任何生产文件。

「行为不变」怎么判
-----------------
特征测试断言的是 **不变量**，不是「实现在哪一行」：

* 5 个 helper 必须 **全局可见**（inline handler 与 ``modules/*`` 依赖它们）；
* 每个 helper 必须 **恰好有一个** 权威实现（core 层），
  且 classic 层要么自己实现、要么 **纯委托** 给该权威 ——
  两种形态都合法（**行为不变**），但 **两份实现** 不合法（行为可能漂移）。

⇒ 这组测试在 C-2（委托改造）**前后都是绿的** —— 这正是特征测试的意义。

安全边界
--------
全部为 **静态分析**；**绝不**读写生产
``data/task_publisher.db*``、``src/notes/**``、``config/config.json``。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_PROJECT_ROOT = _HERE.parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

INDEX_HTML = _PROJECT_ROOT / "src" / "index.html"
APP_JS = _PROJECT_ROOT / "static" / "app.js"
APP_ENTRY_JS = _PROJECT_ROOT / "static" / "app.entry.js"
SHARED_DIR = _PROJECT_ROOT / "static" / "shared"
STATIC_DIR = _PROJECT_ROOT / "static"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 特征 1：首页能加载（关键 DOM id 存在）
# ---------------------------------------------------------------------------

#: 首页必须存在的关键 DOM id（缺一个 = 页面结构被破坏）。
REQUIRED_DOM_IDS = (
    "toastContainer",
    "taskGrid",
    "taskSearch",
    "taskFilter",
    "careModal",
    "cardFlyLayer",
)


def test_index_html_contains_required_dom_ids():
    """``src/index.html`` 必须含全部关键 DOM id。"""
    source = _read(INDEX_HTML)
    for dom_id in REQUIRED_DOM_IDS:
        assert f'id="{dom_id}"' in source, f"index.html 缺少关键 DOM id：{dom_id}"


def test_index_html_has_exactly_one_app_js_script_tag():
    """``app.js`` 只能被加载 **一次**（重复加载 = 双份全局 = 状态分裂）。"""
    source = _read(INDEX_HTML)
    matches = re.findall(r'<script[^>]*\bsrc="[^"]*app\.js[^"]*"', source)
    assert len(matches) == 1, f"app.js 必须恰好加载一次，实际 {len(matches)} 次：{matches}"


# ---------------------------------------------------------------------------
# 特征 2：核心面板能渲染（容器存在）
# ---------------------------------------------------------------------------

#: 各核心面板的容器 id。
PANEL_CONTAINER_IDS = (
    "taskGrid",
    "catList",
    "activityList",
    "agentRawList",
    "agentVaultList",
    "agentRoList",
)


def test_index_html_contains_core_panel_containers():
    """核心面板容器必须存在（否则「面板能渲染」无从谈起）。"""
    source = _read(INDEX_HTML)
    for dom_id in PANEL_CONTAINER_IDS:
        assert f'id="{dom_id}"' in source, f"index.html 缺少核心面板容器：{dom_id}"


# ---------------------------------------------------------------------------
# 特征 3：5 个 helper —— 权威唯一 + 全局可见
# ---------------------------------------------------------------------------

#: helper 名 → (权威实现文件, 行为锚点)。
#:
#: 「行为锚点」是 **必须出现在权威实现里** 的语义关键词 ——
#: 它保证「委托到别处」不会悄悄变成「另一种行为」。
HELPER_AUTHORITY = {
    "escapeHtml": ("core/ui/xss.js", ("&amp;", "&lt;", "&gt;", "&quot;", "&#39;")),
    "toast": ("core/ui/toast.js", ("toastContainer",)),
    "showModal": ("core/ui/modal.js", ("hidden",)),
    "closeModal": ("core/ui/modal.js", ("hidden",)),
}

#: ``api`` 的权威实现文件 + 行为锚点。
API_AUTHORITY = ("core/api.js", ("fetch",))


def _function_body(source: str, name: str) -> str | None:
    """取顶层 ``function name(...) { ... }`` 的函数体（花括号配平）。"""
    match = re.search(
        r"(?:async\s+)?function\s+" + re.escape(name) + r"\s*\([^)]*\)\s*\{",
        source,
    )
    if match is None:
        return None
    brace = source.index("{", match.start())
    depth = 0
    for i in range(brace, len(source)):
        if source[i] == "{":
            depth += 1
        elif source[i] == "}":
            depth -= 1
            if depth == 0:
                return source[brace + 1 : i]
    return None


def _is_delegating(body: str) -> bool:
    """函数体是否是 **纯委托** 给 ``SAL.core.*``。"""
    return bool(re.search(r"SAL\s*\.\s*core", body))


@pytest.mark.parametrize(
    "name", sorted(HELPER_AUTHORITY), ids=sorted(HELPER_AUTHORITY)
)
def test_core_layer_owns_the_helper_implementation(name):
    """core 层必须持有权威实现（缺一个 ⇒ 委托会 fail closed）。"""
    rel, anchors = HELPER_AUTHORITY[name]
    source = _read(STATIC_DIR / rel)
    body = _function_body(source, name)
    assert body is not None, f"{rel} 必须持有 '{name}' 的实现"
    for anchor in anchors:
        assert anchor in body, (
            f"{rel} 的 '{name}' 丢失行为锚点 '{anchor}' —— "
            f"权威实现的 **可观察行为** 变了"
        )


def test_core_api_owns_the_api_implementation():
    """``core/api.js`` 必须持有 ``api`` 的权威实现。"""
    rel, anchors = API_AUTHORITY
    source = _read(STATIC_DIR / rel)
    body = _function_body(source, "api")
    assert body is not None, f"{rel} 必须持有 'api' 的实现"
    for anchor in anchors:
        assert anchor in body, f"{rel} 的 'api' 丢失行为锚点 '{anchor}'"


@pytest.mark.parametrize(
    "name", sorted(HELPER_AUTHORITY), ids=sorted(HELPER_AUTHORITY)
)
def test_app_js_helper_is_visible_and_not_duplicated(name):
    """``app.js`` 的 helper 必须 **全局可见**，且 **不得** 自带第二份实现。

    两种合法形态：自己实现（权威在 classic 层）或 **纯委托** 给 core 层。
    非法形态：既委托又自带实现（双源漂移）。
    """
    source = _read(APP_JS)
    assert re.search(
        r"(?:async\s+)?function\s+" + re.escape(name) + r"\s*\(",
        source,
    ), f"app.js 的 '{name}' 不是顶层函数声明（会破坏全局可见性）"

    body = _function_body(source, name)
    assert body is not None
    if _is_delegating(body):
        # 委托形态：函数体 **不得** 再出现权威实现的转义 / DOM 细节
        # （出现即说明「委托 + 自带实现」并存 = 双源）。
        if name == "escapeHtml":
            for anchor in HELPER_AUTHORITY[name][1]:
                assert anchor not in body, (
                    f"app.js 的 '{name}' 既委托又自带实现（出现 '{anchor}'）"
                )


def test_app_js_api_is_visible_and_not_duplicated():
    """``app.js`` 的 ``api`` 必须全局可见，且不得「委托 + 自带实现」并存。"""
    source = _read(APP_JS)
    assert re.search(
        r"(?:async\s+)?function\s+api\s*\(", source
    ), "app.js 的 'api' 不是顶层函数声明（会破坏全局可见性）"
    body = _function_body(source, "api")
    assert body is not None
    if _is_delegating(body):
        assert "fetch(" not in body, (
            "app.js 的 'api' 既委托又自带 fetch 实现（双源）"
        )


def test_app_entry_js_reads_classic_helpers_from_window():
    """``app.entry.js`` 从 ``window.*`` 读取 classic helper。

    ⇒ classic 层必须 **同步** 建立这些全局（ESM 入口在 classic 之后执行）。
    """
    source = _read(APP_ENTRY_JS)
    for name in ("api", "toast", "showModal", "closeModal", "escapeHtml"):
        assert f"window.{name}" in source, (
            f"app.entry.js 必须从 window.{name} 读取 classic helper"
        )


def test_shared_xss_only_delegates():
    """``shared/xss.js`` 只委托，**不得** 自带第二份转义实现。

    第二份转义实现 = 安全边界漂移。
    """
    source = _read(SHARED_DIR / "xss.js")
    body = _function_body(source, "escapeHtml")
    if body is None:
        pytest.skip("shared/xss.js 未声明 escapeHtml —— 由别名形态承载")
    for anchor in HELPER_AUTHORITY["escapeHtml"][1]:
        assert anchor not in body, (
            f"shared/xss.js 的 escapeHtml **不得** 自带转义实现（出现 '{anchor}'）"
        )
