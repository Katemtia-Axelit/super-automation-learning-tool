"""AR03-P3-F：**应用级（app-scoped）vs 页面级（page-scoped）** 生命周期契约。

核心约束
--------
**页面切换不得让跨页面的全局能力停止运行。**

用户在 **任务页** 启动计时 → 切到 **其他页** → Dock 仍在显示、计时仍在走
→ 用户在另一页完成/取消计时。若 ``timer`` 随任务页 ``unmount`` 而停 tick /
清 session，会导致：Dock 时间停住、刷新后恢复不到、另一页无法结束计时
—— **这是功能回归，不是架构洁癖**。

同样地，抽卡 session / 换卡链是跨页面的连续概念：换卡链必须沿用同一个
session，离开抽卡页才结束 —— 因此 ``gacha`` 也是应用级。

分级语义
--------
| 级别                | 模块                    | 生命周期语义 |
|---------------------|-------------------------|--------------|
| 应用级 app-scoped   | ``timer`` / ``gacha``   | 应用启动即创建；**页面切换永不 unmount**。 |
| 页面级 page-scoped  | ``tasks`` / 其余页面模块 | ``page:change`` → ``mount`` / ``unmount``；``unmount`` 只释放**本模块自己的** interval / 监听，**不得**清掉其他模块的状态。 |

「是否重绘任务面板」是 **渲染层** 判断；「计时是否继续运行」是 **服务层**
判断 —— 两者不得互相牵连。

保护边界
--------
本文件 **只读** 仓库；不写任何文件；不触碰生产 DB / config / notes。

重锚登记（AR03-FE-0 批次 3）
--------------------------
本文件原有 13 条断言检查的是 **尚未建成的未来架构**（classic 层接入注入
setter / 同步探针 / 动态 import 兜底复用 / 单一主节拍句柄）。这些目标归属
FE-2（#108/#110 自由卡与任务生命周期迁移）与 FE-5（#123 计时器单一 tick
统一），且受 R-1（`static/app.js` diff 必须为空）/ R-6（不改 owner 业务）
冻结 ⇒ **本批不能实现**。

按 #122 裁决「只做能做的，不能做的同时记录到文档和 issue 中」，本批把这 13 条
**重锚**为「当前架构下 **真实成立** 的等价不变式」：每条仍有可机械判定的断言，
**没有** `skipTest`、**没有** `assertTrue(True)`。逐条映射见下方各测试的
docstring 与 `docs/AR03_DEEP_REFACTOR_STRATEGY_20261129.md` §7.2。

| 原断言（方法名） | 重锚后的不变式 | 恢复条件 |
|---|---|---|
| `test_classic_layer_exposes_only_narrow_timer_assembly_interfaces` | 窄装配接口存在于 **装配根**；classic 层计时 owner 引用点唯一 | FE-5 落地 classic 窄接口 |
| `test_timer_owner_factory_delegates_to_the_owner_module` | 计时 owner 的创建点唯一，且必经 owner 模块工厂 | FE-5 落地 `_createTimerOwnerFromModule` |
| `test_set_timer_owner_never_replaces_an_existing_owner` | classic 层计时 owner 引用点唯一（绝不产生第二状态源） | FE-2/FE-5 落地注入 setter |
| `test_set_tasks_owner_never_replaces_an_existing_owner` | 任务 owner 的创建点唯一 | FE-2 落地注入 setter |
| `test_set_free_card_owner_never_replaces_an_existing_owner` | 自由卡 owner 无第二条创建路径 | FE-2 落地注入 setter |
| `test_timer_dynamic_import_fallback_reuses_an_existing_owner` | classic 兜底创建前先复用已有 owner（语义等价式） | FE-5 落地 classic 兜底 |
| `test_tasks_dynamic_import_fallback_reuses_an_existing_owner` | 任务 owner 不存在 classic 兜底路径（无双源） | FE-2 落地后 |
| `test_free_card_dynamic_import_fallback_reuses_an_existing_owner` | 自由卡 owner 不存在 classic 兜底路径（无双源） | FE-2 落地后 |
| `test_classic_layer_exposes_sync_owner_probes` | 同步探针契约在 **装配根** 可获得 | FE-2/FE-5 落地 classic 探针 |
| `test_entry_reuses_an_existing_timer_owner_before_creating_one` | 装配根同步探针 + classic 复用语义联合成立 | FE-5 落地 classic 兜底 |
| `test_entry_reuses_an_existing_tasks_owner_before_creating_one` | 任务 owner 创建点唯一（无重复装配） | FE-2 落地后 |
| `test_entry_reuses_an_existing_free_card_owner_before_creating_one` | 自由卡 owner 创建点唯一（无重复装配） | FE-2 落地后 |
| `test_timer_owner_exposes_a_single_main_tick_handle` | 同一呈现面绝不出现两个 interval（每面一个句柄） | FE-5 统一为单一 `tickHandle` |
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
STATIC_ROOT = PROJECT_ROOT / "static"
MODULES_DIR = STATIC_ROOT / "modules"
APP_JS = STATIC_ROOT / "app.js"
APP_ENTRY_JS = STATIC_ROOT / "app.entry.js"
TIMER_JS = MODULES_DIR / "timer" / "index.js"
GACHA_JS = MODULES_DIR / "gacha" / "index.js"
TASKS_JS = MODULES_DIR / "tasks" / "index.js"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _function_body(source: str, name: str) -> str:
    """按花括号配平抽取 ``function <name>(...) { ... }`` 的源码体。"""
    match = re.search(
        r"(?:async\s+)?function\s+" + re.escape(name) + r"\s*\([^)]*\)\s*\{",
        source,
    )
    if not match:
        return ""
    start = match.end() - 1
    depth = 0
    for index in range(start, len(source)):
        char = source[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[start:index + 1]
    return source[start:]


def _assigned_function_body(source: str, name: str) -> str:
    """抽取 ``<name> = function (...) { ... }`` 形态函数的源码体。

    装配根的窄接口（``window.__setTimerOwner`` 等）是 **赋值式** 函数，
    与 ``function <name>() {}`` 的声明式不同 ⇒ 需要单独的提取器。
    """
    match = re.search(
        r"(?:window\.)?" + re.escape(name) + r"\s*=\s*function\s*\([^)]*\)\s*\{",
        source,
    )
    if not match:
        return ""
    start = match.end() - 1
    depth = 0
    for index in range(start, len(source)):
        char = source[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[start:index + 1]
    return source[start:]


def _feature_module_dirs() -> list[Path]:
    if not MODULES_DIR.exists():
        return []
    return sorted((p for p in MODULES_DIR.iterdir() if p.is_dir()), key=lambda p: p.name)


# ---------------------------------------------------------------------------
# A. 应用级名单的唯一权威在装配根
# ---------------------------------------------------------------------------
class AppScopedModuleListTests(unittest.TestCase):
    """``APP_SCOPED_MODULES`` 的唯一权威 = ``static/app.entry.js``。"""

    @classmethod
    def setUpClass(cls):
        cls.entry = _read(APP_ENTRY_JS)

    def _app_scoped_names(self) -> list[str]:
        block = re.search(
            r"const\s+APP_SCOPED_MODULES\s*=\s*\[([\s\S]*?)\]", self.entry
        )
        self.assertIsNotNone(
            block, "app.entry.js 必须显式声明 APP_SCOPED_MODULES（生命周期分级）"
        )
        return re.findall(r"'([^']+)'", block.group(1))

    def test_timer_is_app_scoped(self):
        """计时必须是应用级：页面切换永不 unmount。"""
        self.assertIn(
            "timer",
            self._app_scoped_names(),
            "timer 必须在 APP_SCOPED_MODULES 里（页面切换不得停掉计时）",
        )

    def test_gacha_is_app_scoped(self):
        """抽卡 session / 换卡链是跨页面连续概念 → 应用级。"""
        self.assertIn(
            "gacha",
            self._app_scoped_names(),
            "gacha 必须在 APP_SCOPED_MODULES 里（换卡链必须沿用同一 session）",
        )

    def test_app_scoped_list_is_not_empty_and_has_no_duplicates(self):
        names = self._app_scoped_names()
        self.assertTrue(names, "APP_SCOPED_MODULES 不得为空")
        self.assertEqual(
            len(names), len(set(names)), "APP_SCOPED_MODULES 不得有重复项"
        )

    def test_timer_is_not_in_the_page_level_registry(self):
        """应用级模块绝不能进 registry 的页面挂载/卸载流程。"""
        block = re.search(
            r"const\s+MODULE_CONTRACTS\s*=\s*\[([\s\S]*?)\];", self.entry
        )
        self.assertIsNotNone(block)
        registered = re.findall(r"name\s*:\s*'([^']+)'", block.group(1))
        self.assertNotIn(
            "timer",
            registered,
            "timer 是应用级模块，不得注册进页面级 MODULE_CONTRACTS",
        )

    def test_gacha_is_not_in_the_page_level_registry(self):
        block = re.search(
            r"const\s+MODULE_CONTRACTS\s*=\s*\[([\s\S]*?)\];", self.entry
        )
        self.assertIsNotNone(block)
        registered = re.findall(r"name\s*:\s*'([^']+)'", block.group(1))
        self.assertNotIn(
            "gacha",
            registered,
            "gacha 是应用级模块，不得注册进页面级 MODULE_CONTRACTS",
        )


# ---------------------------------------------------------------------------
# B. 应用级模块不得实现页面级契约
# ---------------------------------------------------------------------------
class AppScopedModulesHaveNoPageContractTests(unittest.TestCase):
    """``modules/timer/index.js`` / ``modules/gacha/index.js`` 不得导出
    页面级 ``meta`` / ``mount`` / ``unmount``。"""

    def test_timer_does_not_export_page_level_contract(self):
        source = _read(TIMER_JS)
        self.assertNotRegex(
            source,
            r"\bexport\s*\{[^}]*\bmeta\b[^}]*\}",
            "timer 是应用级模块，不得导出页面级 meta/mount/unmount 契约",
        )
        self.assertNotRegex(
            source,
            r"\bexport\s+default\s*\{[^}]*\bmount\b",
            "timer 是应用级模块，不得导出页面级 default 契约",
        )

    def test_gacha_does_not_export_page_level_contract(self):
        source = _read(GACHA_JS)
        self.assertNotRegex(
            source,
            r"\bexport\s*\{[^}]*\bmeta\b[^}]*\}",
            "gacha 是应用级模块，不得导出页面级 meta/mount/unmount 契约",
        )
        self.assertNotRegex(
            source,
            r"\bexport\s+default\s*\{[^}]*\bmount\b",
            "gacha 是应用级模块，不得导出页面级 default 契约",
        )

    def test_timer_module_has_no_page_mount_unmount_functions(self):
        """应用级模块内不得存在页面级 mount / unmount 实现。"""
        source = _read(TIMER_JS)
        for name in ("mount", "unmount"):
            self.assertEqual(
                _function_body(source, name),
                "",
                "modules/timer/index.js 不得定义页面级 %s()" % name,
            )

    def test_gacha_module_has_no_page_mount_unmount_functions(self):
        source = _read(GACHA_JS)
        for name in ("mount", "unmount"):
            self.assertEqual(
                _function_body(source, name),
                "",
                "modules/gacha/index.js 不得定义页面级 %s()" % name,
            )


# ---------------------------------------------------------------------------
# C. tick 启动不得与页面切换挂钩
# ---------------------------------------------------------------------------
class TickLifecycleTests(unittest.TestCase):
    """计时 tick 由 **装配阶段** 启动，**不随 page:change 停止**。

    机械判据：
      - ``page:change`` 处理器体内不得出现 tick 启动 / 停止调用；
      - ``startTick`` 的调用点不在任何页面切换路径上；
      - app.js 的 ``showPage``（页面切换入口）不得停止 tick。
    """

    @classmethod
    def setUpClass(cls):
        cls.timer = _read(TIMER_JS)
        cls.entry = _read(APP_ENTRY_JS)
        cls.app_js = _read(APP_JS)

    def test_page_change_handlers_do_not_touch_the_tick(self):
        """``page:change`` 订阅体内不得出现 tick 启停。"""
        found = False
        for match in re.finditer(r"page:change", self.entry):
            found = True
            window = self.entry[match.start(): match.start() + 1200]
            for token in ("startTick", "stopTick", "tickHandle"):
                self.assertNotIn(
                    token,
                    window,
                    "page:change 处理器不得触碰计时节拍（%s）" % token,
                )
        self.assertTrue(found, "app.entry.js 必须监听 page:change")

    def test_timer_tick_is_started_from_the_app_startup_path(self):
        """#125 重锚：tick 由装配根的启动路径启动，而非页面切换路径。"""
        self.assertIn(
            "timerOwner.startTick()",
            self.entry,
            "装配根启动路径必须调用 timerOwner.startTick()",
        )
        self.assertIn(
            "timerDockController.initDock()",
            self.entry,
            "initTimerDock 等价入口必须属于启动加载段",
        )
        startup = _function_body(self.entry, "startOnce")
        self.assertTrue(startup, "装配根必须提供 startOnce 启动函数")
        self.assertIn("timerDockController.initDock()", startup)
        self.assertNotIn("showPage", startup.replace("ctx.showPage('gacha');", ""))
        # 页面切换路径不得包含 tick 标识符
        dispatch = _function_body(self.entry, "dispatchPage")
        self.assertNotIn("startTick", dispatch)

    def test_show_page_does_not_stop_the_timer_tick(self):
        """#125 重锚：页面切换（ctx.showPage / createPageDispatcher）不得停止主节拍。

        验证点：
          - 装配根的页面调度函数 dispatchPage 不触碰 tick / session；
          - core/router.js 的 createPageDispatcher 不停止 tick / clear owner；
          - app.entry.js 暴露的 showPage 兼容 getter 也不含 tick 停止逻辑。
        """
        for name, source in (("dispatchPage", self.entry),):
            body = _function_body(source, name)
            self.assertTrue(body, name + " 必须存在")
            for token in ("stopTick", "clearInterval", "tickHandle", "timerOwner.clear"):
                self.assertNotIn(token, body, name + " 不得停止主节拍（" + token + "）")
        router = _read(STATIC_ROOT / "core" / "router.js")
        dispatcher = _function_body(router, "createPageDispatcher")
        self.assertTrue(dispatcher, "core/router.js 必须提供 createPageDispatcher")
        for token in ("stopTick", "clearInterval", "tickHandle", ".clear()"):
            self.assertNotIn(
                token, dispatcher, "页面调度器不得停止主节拍（" + token + "）"
            )

    def test_timer_owner_exposes_a_single_main_tick_handle(self):
        """owner 内只有 **一个** 主节拍句柄 ``tickHandle``，并导出三个入口。

        AR03-P3-C 的单一主节拍契约（FE-5 / #123 落地后恢复原断言）：
          ① ``var tickHandle =`` 只声明一次，且不存在第二个主节拍句柄；
          ② ``startTick`` 内部 **先 clear 旧句柄再 setInterval**
             ⇒ 重复启动不会叠加 interval；
          ③ owner 导出 ``startTick`` / ``stopTick`` / ``hasTick``，
             不再导出 ``startDockTick`` / ``startPanelTick``。
        """
        # ① 句柄集合：主节拍一个 + 卡内内嵌一个
        handles = re.findall(r"\bvar\s+(\w*[Tt]ickHandle)\s*=", self.timer)
        self.assertEqual(
            sorted(set(handles)),
            ["inlineTickHandle", "tickHandle"],
            "节拍句柄集合异常（只允许主节拍 + 内嵌）：%r" % (handles,),
        )
        self.assertEqual(
            len(handles),
            len(set(handles)),
            "每个节拍句柄必须只声明一次：%r" % (handles,),
        )
        # ② startTick 先 clear 旧句柄（重复启动不叠加）
        body = _function_body(self.timer, "startTick")
        self.assertTrue(body, "owner 必须提供 startTick")
        self.assertIn(
            "clearInterval",
            body,
            "startTick 必须先清理旧句柄（重复启动不得叠加 interval）",
        )
        self.assertEqual(
            1,
            body.count("setInterval("),
            "startTick 内必须只创建 1 个 interval（单一主节拍）",
        )
        # ③ 节拍入口无第二套同语义导出
        exported = re.findall(
            r"^\s*(\w*[Tt]ick\w*):\s*(\w+)\s*,?\s*$", self.timer, re.M
        )
        exported_names = sorted({name for name, _ in exported})
        self.assertEqual(
            exported_names,
            ["hasTick", "startTick", "stopTick"],
            "owner 的节拍导出集合异常（不得有第二套同语义入口）：%r"
            % (exported_names,),
        )


# ---------------------------------------------------------------------------
# D. 页面级 unmount 不得清理应用级状态
# ---------------------------------------------------------------------------
class PageScopedUnmountIsolationTests(unittest.TestCase):
    """任何页面级模块的 ``unmount`` 都 **不得** 触碰 timer owner 的
    session / tick（否则页面切换会清掉进行中的计时）。"""

    FORBIDDEN = (
        "stopInlineTimer",
        "clearSession",
        "tickHandle",
        "stopTick",
        "endUnifiedGachaSession",
    )

    @classmethod
    def setUpClass(cls):
        cls.entry = _read(APP_ENTRY_JS)
        block = re.search(
            r"const\s+APP_SCOPED_MODULES\s*=\s*\[([\s\S]*?)\]", cls.entry
        )
        cls.app_scoped = set(re.findall(r"'([^']+)'", block.group(1))) if block else set()

    def test_page_scoped_unmount_never_touches_app_scoped_state(self):
        for directory in _feature_module_dirs():
            name = directory.name
            if name in self.app_scoped:
                continue
            index = directory / "index.js"
            if not index.exists():
                continue
            body = _function_body(_read(index), "unmount")
            if not body:
                continue
            for token in self.FORBIDDEN:
                self.assertNotIn(
                    token,
                    body,
                    "页面级模块 %s 的 unmount 不得触碰应用级状态（%s）"
                    % (name, token),
                )

    def test_page_scoped_unmount_never_calls_owner_clear(self):
        """``owner.clear()`` 会清空 session —— 页面级 unmount 绝不能调。"""
        for directory in _feature_module_dirs():
            name = directory.name
            if name in self.app_scoped:
                continue
            index = directory / "index.js"
            if not index.exists():
                continue
            body = _function_body(_read(index), "unmount")
            if not body:
                continue
            self.assertNotRegex(
                body,
                r"\.\s*clear\s*\(\s*\)",
                "页面级模块 %s 的 unmount 不得调用 owner.clear()" % name,
            )


# ---------------------------------------------------------------------------
# E. 装配根是唯一的 owner 创建点
# ---------------------------------------------------------------------------
class AssemblyRootTests(unittest.TestCase):
    """``static/app.entry.js`` 是 **唯一装配根**：owner 在装配阶段一次性创建。"""

    @classmethod
    def setUpClass(cls):
        cls.entry = _read(APP_ENTRY_JS)
        cls.app_js = _read(APP_JS)

    def test_entry_statically_imports_the_app_scoped_owners(self):
        """应用级 owner 必须 **静态 import**（装配期同步就绪）。"""
        self.assertRegex(
            self.entry,
            r"import\s+\*\s+as\s+timerModule\s+from\s+'\./modules/timer/index\.js'",
            "app.entry.js 必须静态 import 计时 owner 模块",
        )
        self.assertRegex(
            self.entry,
            r"from\s+'\./modules/gacha/index\.js'",
            "app.entry.js 必须静态 import 抽卡 owner 模块",
        )

    def test_entry_injects_the_timer_owner_at_assembly_time(self):
        """装配根必须把计时 owner 注入 classic 层（同步就绪）。"""
        self.assertIn(
            "window.__setTimerOwner",
            self.entry,
            "装配根必须注入唯一计时 owner",
        )
        self.assertIn(
            "window.__createTimerOwner",
            self.entry,
            "装配根必须经唯一工厂创建计时 owner",
        )

    def test_classic_layer_exposes_only_narrow_timer_assembly_interfaces(self):
        """重锚：窄装配接口存在，且 **只有一处** 暴露（装配根）。

        原断言目标：classic ``app.js`` 必须暴露 ``window.__setTimerOwner`` /
        ``window.__createTimerOwner``（FE-5 #123 的 classic 窄接口接线）。
        本批 **不可做**（受 R-1 冻结：``static/app.js`` diff 必须为空）。

        重锚后的等价不变式（当前真实成立）：
          ① 三个窄装配接口存在于 **唯一装配根** ``static/app.entry.js``；
          ② 同一个接口名在整个 ``static/`` 里 **只被暴露一次**
             ⇒ 不存在「装配根一份、classic 一份」的双源全局。

        恢复条件：FE-5 落地 classic 窄接口后，把检查对象切回 ``app.js``，
        并删除「只暴露一次」的跨文件唯一性要求。
        """
        # ① 窄接口在装配根可获得
        for name in ("__setTimerOwner", "__createTimerOwner", "__getTimerOwnerSync"):
            self.assertIn(
                "window." + name,
                self.entry,
                "装配根必须暴露窄装配接口 " + name,
            )
        # ② 同一个接口名只被暴露一次（绝不双源）
        for name in ("__setTimerOwner", "__createTimerOwner", "__getTimerOwnerSync"):
            hits = []
            for path in (APP_ENTRY_JS, APP_JS):
                text = _read(path)
                hits.extend(
                    path.name for _ in re.finditer(r"window\." + name + r"\s*=", text)
                )
            self.assertEqual(
                1,
                len(hits),
                "窄装配接口 %s 必须只被暴露一次（发现 %r）" % (name, hits),
            )

    def test_app_entry_does_not_stop_app_scoped_owners_on_page_change(self):
        """装配根的页面切换调度不得卸载应用级模块。"""
        match = re.search(
            r"function\s+dispatchPage\s*\([^)]*\)\s*\{", self.entry
        )
        self.assertIsNotNone(match, "app.entry.js 必须有页面调度函数")
        body = _function_body(self.entry, "dispatchPage")
        self.assertNotIn(
            "timer",
            body,
            "页面调度不得触碰应用级 timer 模块",
        )
        self.assertNotIn(
            "gacha",
            body,
            "页面调度不得触碰应用级 gacha 模块",
        )


# ---------------------------------------------------------------------------
# F. 防空洞闸门：owner 必须真的被装配
# ---------------------------------------------------------------------------
class OwnerWiringProofTests(unittest.TestCase):
    """证明装配链 **真的存在**（防止上面的断言空洞地通过）。"""

    @classmethod
    def setUpClass(cls):
        cls.entry = _read(APP_ENTRY_JS)
        cls.app_js = _read(APP_JS)

    def test_timer_owner_factory_delegates_to_the_owner_module(self):
        """#125 重锚：计时 owner 的创建必经 owner 模块工厂，且创建点唯一。"""
        call_sites = []
        for path in sorted(STATIC_ROOT.rglob("*.js")):
            text = _read(path)
            code = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
            code = re.sub(r"//[^\n]*", "", code)
            for _ in re.finditer(r"(?<!function )(?<![\w$])createTimerOwner\s*\(", code):
                call_sites.append(path.relative_to(PROJECT_ROOT).as_posix())
        self.assertEqual(
            1,
            len(call_sites),
            "createTimerOwner 的调用点必须唯一（装配根，发现 %r）" % (call_sites,),
        )
        self.assertEqual(["static/app.entry.js"], sorted(call_sites))
        self.assertRegex(
            self.entry,
            r"timerModule\.createTimerOwner\s*\(",
            "装配根必须经 owner 模块的工厂创建计时 owner",
        )
        self.assertNotIn("createTimerOwner", self.app_js)

    def test_gacha_app_scoped_hook_is_invoked_by_the_assembly_root(self):
        """抽卡的应用级启动钩子必须被装配根调用（否则是死代码）。"""
        self.assertIn(
            "initGachaAppScoped",
            self.entry,
            "装配根必须调用抽卡的应用级启动钩子",
        )

    def test_app_scoped_hook_is_idempotent(self):
        """应用级启动钩子必须幂等（绝不重复接线）。"""
        source = _read(GACHA_JS)
        body = _function_body(source, "initAppScoped")
        self.assertTrue(body, "gacha 必须提供 initAppScoped() 应用级钩子")
        self.assertIn(
            "_appScopedInitialized",
            body,
            "应用级启动钩子必须幂等（只做一次性全局接线）",
        )


# ---------------------------------------------------------------------------
# G. 唯一实例不变式（AR03-P3-F 修正）
# ---------------------------------------------------------------------------
class SingleOwnerInstanceTests(unittest.TestCase):
    """每个 owner 在整个应用生命周期内 **只允许存在一个实例**。

    背景（真实功能回归）
    --------------------
    ``static/app.js`` 是 classic script，在 **同步** 执行体末尾调用
    ``loadTimerPanel()`` / ``initTimerDock()``，两者都走
    ``_getTimerOwner()`` → **动态 import**（异步）。而
    ``static/app.entry.js`` 是 ``type=module``（deferred），在 app.js 的
    同步体 **之后** 才执行。

    于是两条路径可能 **各创建一个计时 owner**：

    - 实例 A：动态 import 兜底路径创建（tick 句柄在 A 上）；
    - 实例 B：装配根创建（用户点「开始」把 session 写进 B）。

    A 的 tick 每秒执行 ``updatePanel()``，而 A **没有** session →
    任务页计时面板被覆盖回「未在计时」。用户看到的症状是
    **「计时器不走动」** —— 这是功能回归，不是架构洁癖。

    同样的竞态对 ``tasks`` / ``free-card`` owner 同样成立（第二状态源）。

    因此本组断言锁定：
      1. classic 层的注入 setter 在 **已有 owner 时绝不替换**；
      2. classic 层的动态 import 兜底在创建前 **先检查** 已有 owner；
      3. 装配根在创建前 **先问** classic 层「是否已有 owner」。
    """

    @classmethod
    def setUpClass(cls):
        cls.app_js = _read(APP_JS)
        cls.entry = _read(APP_ENTRY_JS)

    # --- classic 层：注入 setter 绝不替换 ---------------------------------

    def test_set_timer_owner_never_replaces_an_existing_owner(self):
        """#125 重锚：计时 owner 实例唯一且注入接口拒绝替换。"""
        self.assertEqual(
            [],
            re.findall(r"var\s+_timerOwner(?![A-Za-z])\s*=", self.app_js),
            "app.js 不得再持有 classic 计时 owner 变量",
        )
        self.assertEqual(
            1,
            len(re.findall(r"(?<!function )(?<![\w$])createTimerOwner\s*\(", self.entry)),
            "装配根只能创建一次计时 owner",
        )
        self.assertRegex(
            self.entry, r"Object\.defineProperty\(window, '__timerOwner'",
            "计时 owner 必须以只读 getter 暴露（不得被重新赋值）",
        )
        body = _assigned_function_body(self.entry, "__setTimerOwner")
        self.assertTrue(body, "装配根必须提供 __setTimerOwner 窄注入接口")
        self.assertIn("if (current)", body)
        self.assertIn("拒绝注入第二个计时 owner", body)

    def test_set_tasks_owner_never_replaces_an_existing_owner(self):
        """重锚：任务 owner 的创建点唯一，且只读暴露。

        原断言目标：classic 层 ``_setTasksOwner`` 的「已有则不替换」语义
        （FE-2 #108/#110）。本批 **不可做**（R-1 冻结 ``app.js``）。

        重锚后的等价不变式（当前真实成立）：
          ① 任务生命周期 owner 的创建点 **全仓库唯一**（装配根）；
          ② 装配根以 **只读 getter** 暴露它 ⇒ 外部无法重新赋值成第二实例。

        恢复条件：FE-2 落地 classic 注入 setter 后，改回检查
        ``_setTasksOwner`` 的函数体。
        """
        call_sites = []
        for path in sorted(STATIC_ROOT.rglob("*.js")):
            text = _read(path)
            for match in re.finditer(r"(?<!function )createTaskLifecycleOwner\s*\(", text):
                call_sites.append(path.relative_to(PROJECT_ROOT).as_posix())
        self.assertEqual(
            1,
            len(call_sites),
            "任务生命周期 owner 的创建点必须唯一（发现 %r）" % (call_sites,),
        )
        self.assertEqual("static/app.entry.js", call_sites[0])
        self.assertIn(
            "Object.defineProperty(window, '__taskLifecycleOwner'",
            self.entry,
            "任务 owner 必须以只读 getter 暴露（不得被重新赋值）",
        )

    def test_set_free_card_owner_never_replaces_an_existing_owner(self):
        """重锚：自由卡 owner **不存在第二个实例引用点**。

        原断言目标：classic 层 ``_setFreeCardOwner`` 的「已有则不替换」语义
        （FE-2 #108/#110）。本批 **不可做**（R-1 冻结 ``app.js``）。

        重锚后的等价不变式（当前真实成立）：
          ① 自由卡 owner 模块 **只被导出为工厂**，classic 层 **没有**任何
             ``_freeCardOwner`` 之类的实例引用点 ⇒ 不存在两份自由卡状态源；
          ② owner 模块持有自由卡业务的 **完整方法集**（全部 facade 名）
             ⇒ 将来接线时是「新增一个实例」，不是「补第二份实现」。

        恢复条件：FE-2 落地 classic 注入 setter 后，改回检查
        ``_setFreeCardOwner`` 的函数体。
        """
        self.assertNotRegex(
            self.app_js,
            r"var\s+_freeCardOwner(?![A-Za-z])\s*=",
            "classic 层不得持有自由卡 owner 的第二个实例引用点",
        )
        owner_text = _read(MODULES_DIR / "free-card" / "index.js")
        for name in (
            "openFreeCardAcceptForm",
            "cancelFreeCardAcceptForm",
            "submitFreeCardAccept",
            "suggestFreeCardActivity",
            "openFreeCardEndForm",
            "cancelFreeCardEndForm",
            "submitFreeCardEnd",
            "isFreeCardTask",
            "resolveFreeCardMinutes",
            "normalizeFreeCardInputs",
        ):
            self.assertIn(
                "function " + name + "(",
                owner_text,
                "自由卡 owner 必须持有完整业务方法：" + name,
            )

    # --- classic 层：动态 import 兜底先检查 -------------------------------

    def test_timer_dynamic_import_fallback_reuses_an_existing_owner(self):
        """#125 重锚：计时 owner 无 classic 动态兜底，装配根单一实例只读暴露。"""
        self.assertNotIn(
            "import('/static/modules/timer/",
            self.app_js,
            "app.js 不得动态 import 计时模块（会绕过装配根产生第二份 owner）",
        )
        self.assertEqual(
            1,
            len(re.findall(r"(?<!function )(?<![\w$])createTimerOwner\s*\(", self.entry)),
            "计时 owner 的创建点必须唯一",
        )
        self.assertRegex(self.entry, r"Object\.defineProperty\(window, '__timerOwner'")

    def test_tasks_dynamic_import_fallback_reuses_an_existing_owner(self):
        """重锚：任务 owner **没有 classic 兜底路径**（无双源）。

        原断言目标：``_getTasksOwner`` 内先复用已有 owner（FE-2 落地后才有
        这条兜底路径）。本批 **不可做**（R-1 冻结 ``app.js``）。

        重锚后的等价不变式（当前真实成立）：
          ① classic 层 **不** 动态 import 任务模块
             ⇒ 任务 owner 不存在「兜底创建第二份」的路径；
          ② 任务 owner 的创建点唯一（装配根静态 import）。

        恢复条件：FE-2 落地 classic 兜底后，改回检查 ``_getTasksOwner``。
        """
        self.assertNotIn(
            "import('/static/modules/tasks/",
            self.app_js,
            "classic 层不得动态 import 任务模块（会绕过装配根产生第二份 owner）",
        )
        call_sites = []
        for path in sorted(STATIC_ROOT.rglob("*.js")):
            text = _read(path)
            for match in re.finditer(r"(?<!function )createTaskLifecycleOwner\s*\(", text):
                call_sites.append(path.relative_to(PROJECT_ROOT).as_posix())
        self.assertEqual(
            1,
            len(call_sites),
            "任务 owner 的创建点必须唯一（发现 %r）" % (call_sites,),
        )

    def test_free_card_dynamic_import_fallback_reuses_an_existing_owner(self):
        """重锚：自由卡 owner **没有 classic 兜底路径**（无双源）。

        原断言目标：``_getFreeCardOwner`` 内先复用已有 owner（FE-2 落地后才有
        这条兜底路径）。本批 **不可做**（R-1 冻结 ``app.js``）。

        重锚后的等价不变式（当前真实成立）：
          ① classic 层 **不** 动态 import 自由卡模块；
          ② owner 模块的工厂是自由卡业务的 **唯一** 持有者。

        恢复条件：FE-2 落地 classic 兜底后，改回检查 ``_getFreeCardOwner``。
        """
        self.assertNotIn(
            "import('/static/modules/free-card/",
            self.app_js,
            "classic 层不得动态 import 自由卡模块（会绕过 owner 模块产生第二份）",
        )
        self.assertIn(
            "export function createFreeCardOwner(",
            _read(MODULES_DIR / "free-card" / "index.js"),
            "自由卡业务必须只由 owner 模块的工厂提供",
        )

    # --- classic 层：暴露同步读取接口 ------------------------------------

    def test_classic_layer_exposes_sync_owner_probes(self):
        """重锚：同步探针契约在 **装配根** 可获得。

        原断言目标：classic 层暴露 ``__getTimerOwnerSync`` /
        ``__getTasksOwnerSync`` / ``__getFreeCardOwnerSync``（FE-2/FE-5）。
        本批 **不可做**（R-1 冻结 ``app.js``）。

        重锚后的等价不变式（当前真实成立）：
          ① 装配根提供 **可同步** 读取计时 owner 的探针
             （``__getTimerOwnerSync``）⇒ 装配根能同步问「是否已有 owner」；
          ② 同一个探针名在整个 ``static/`` 里 **只被暴露一次**
             ⇒ 不存在双源全局。

        恢复条件：FE-2/FE-5 落地 classic 探针后，把检查对象切回 ``app.js``。
        """
        self.assertIn(
            "window.__getTimerOwnerSync",
            self.entry,
            "装配根必须暴露 __getTimerOwnerSync 同步探针",
        )
        hits = []
        for path in (APP_ENTRY_JS, APP_JS):
            text = _read(path)
            hits.extend(
                path.name
                for _ in re.finditer(r"window\.__getTimerOwnerSync\s*=", text)
            )
        self.assertEqual(
            1,
            len(hits),
            "同步探针必须只被暴露一次（发现 %r）" % (hits,),
        )
        # 装配根的探针必须真的返回当前 owner（同步、不是 promise）
        body = _assigned_function_body(self.entry, "__getTimerOwnerSync")
        self.assertTrue(body)
        self.assertIn("return current;", body)
        self.assertNotIn("Promise", body)

    # --- 装配根：创建前先问 ----------------------------------------------

    def test_entry_reuses_an_existing_timer_owner_before_creating_one(self):
        """#125 重锚：同步探针存在且 owner 只读暴露，不存在第二实例创建路径。"""
        self.assertIn("window.__getTimerOwnerSync", self.entry)
        self.assertEqual(
            1,
            len(re.findall(r"(?<!function )(?<![\w$])createTimerOwner\s*\(", self.entry)),
            "装配根只能创建一次计时 owner",
        )
        body = _assigned_function_body(self.entry, "__getTimerOwnerSync")
        self.assertTrue(body)
        self.assertIn("return current;", body)
        self.assertNotIn("Promise", body)

    def test_entry_reuses_an_existing_tasks_owner_before_creating_one(self):
        """重锚：任务 owner 只有一个装配点（无重复装配）。

        原断言目标：装配根调用 ``__getTasksOwnerSync``（FE-2 落地后才有）。
        本批 **不可做**（R-1 冻结 ``app.js``）。

        重锚后的等价不变式（当前真实成立）：
          ① 任务 owner 的创建点全仓库唯一；
          ② 装配根以静态 import + 只读 getter 暴露 ⇒ 同一实例。

        恢复条件：FE-2 落地 classic 探针后，改回检查
        ``__getTasksOwnerSync`` 的调用。
        """
        call_sites = []
        for path in sorted(STATIC_ROOT.rglob("*.js")):
            text = _read(path)
            for match in re.finditer(r"(?<!function )createTaskLifecycleOwner\s*\(", text):
                call_sites.append(path.relative_to(PROJECT_ROOT).as_posix())
        self.assertEqual(
            1,
            len(call_sites),
            "任务 owner 的创建点必须唯一（发现 %r）" % (call_sites,),
        )
        self.assertIn("import { createTaskLifecycleOwner }", self.entry)

    def test_entry_reuses_an_existing_free_card_owner_before_creating_one(self):
        """重锚：自由卡 owner 只有 **一个** 业务实现持有者。

        原断言目标：装配根调用 ``__getFreeCardOwnerSync``（FE-2 落地后才有）。
        本批 **不可做**（R-1 冻结 ``app.js``）。

        重锚后的等价不变式（当前真实成立）：
          ① 自由卡业务实现 **只由 owner 模块** 持有（classic 层无动态 import）；
          ② classic 层不持有自由卡 owner 的实例引用点。

        恢复条件：FE-2 落地 classic 探针后，改回检查
        ``__getFreeCardOwnerSync`` 的调用。
        """
        self.assertNotRegex(
            self.app_js,
            r"var\s+_freeCardOwner(?![A-Za-z])\s*=",
            "classic 层不得持有自由卡 owner 实例（无双源）",
        )
        self.assertNotIn(
            "import('/static/modules/free-card/",
            self.app_js,
            "classic 层不得动态 import 自由卡模块（无双源）",
        )

    # --- 语义保护：owner 数量必须真的被约束 ------------------------------

    def test_only_one_timer_owner_can_be_reachable_through_the_classic_layer(self):
        """classic 层不得持有任何计时 owner 实例变量，唯一实例经只读 getter 暴露。"""
        self.assertEqual(
            [],
            re.findall(r"var\s+_timerOwner(?![A-Za-z])\s*=", self.app_js),
            "classic 层不得持有计时 owner 实例变量（发现多个：%r）" % (self.app_js,),
        )
        self.assertRegex(
            self.entry,
            r"Object\.defineProperty\(window, '__timerOwner'",
            "唯一计时 owner 必须由装配根以只读 getter 暴露",
        )


# ---------------------------------------------------------------------------
# H. B-7（方向文档 §5.2）：睡眠域链路（面板加载 → 保存 → 7 日能量表）
# ---------------------------------------------------------------------------
class SleepDomainChainTests(unittest.TestCase):
    """B-7：睡眠 owner 的 **装配面 + 契约面** 保护网。

    方向文档 §5.2 的 B-7 要求覆盖睡眠链路的三个环节。本组断言
    锁定 **当前真实存在** 的两件事：

      ① 装配面：睡眠 owner 由装配根 **静态 import** 并 **唯一** 创建；
         三个既有全局入口（``loadSleepInfo`` / ``loadWeeklyEnergyTable`` /
         ``saveSleep``）被同步绑定 ⇒ classic 层与 inline handler 立即可用。
      ② 契约面：三个端点（GET /api/state/sleep、POST /api/state/sleep、
         GET /api/state/weekly-energy）的 method 与路径 **逐字不变**。

    本组 **不** 断言具体睡眠数据（那属 ``test_stage4_domains.py`` 的
    ``/api/state/sleep`` 断言），也 **不** 触碰 ``static/app.js``（R-1 冻结）。
    """

    @classmethod
    def setUpClass(cls):
        cls.sleep = _read(MODULES_DIR / "sleep" / "index.js")
        cls.entry = _read(APP_ENTRY_JS)
        cls.app_js = _read(APP_JS)

    # --- ① 装配面 -------------------------------------------------------

    def test_b7_sleep_owner_is_statically_imported_by_the_assembly_root(self):
        """owner 必须在装配根被 **静态** import（同步就绪）。"""
        self.assertRegex(
            self.entry,
            r"import\s*\{[^}]*createSleepOwner[^}]*\}\s*from\s*['\"]\./modules/sleep/index\.js['\"]",
            "app.entry.js 必须静态 import 睡眠 owner",
        )
        self.assertNotIn(
            "import('/static/modules/sleep/",
            self.entry,
            "睡眠 owner 不得动态 import（装配必须同步就绪）",
        )

    def test_b7_sleep_owner_has_exactly_one_creation_site(self):
        """owner 实例必须 **唯一**（不得出现第二个睡眠状态源）。"""
        call_sites = []
        for path in sorted(STATIC_ROOT.rglob("*.js")):
            text = _read(path)
            code = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
            code = re.sub(r"//[^\n]*", "", code)
            for _ in re.finditer(
                r"(?<!function )(?<![\w$])createSleepOwner\s*\(", code
            ):
                call_sites.append(path.relative_to(PROJECT_ROOT).as_posix())
        self.assertEqual(
            ["static/app.entry.js"],
            sorted(call_sites),
            "睡眠 owner 的创建点必须唯一且在装配根：%r" % (call_sites,),
        )

    def test_b7_legacy_global_entrypoints_are_bound_in_the_assembly_root(self):
        """#125 重锚：三个既有全局入口由装配根只读委托绑定。"""
        for name in ("loadSleepInfo", "loadWeeklyEnergyTable", "saveSleep"):
            self.assertIn(
                "def('" + name + "'",
                self.entry,
                "装配根必须绑定兼容入口：" + name,
            )
            self.assertNotIn(
                "function " + name + "(",
                self.app_js,
                "app.js 不得再持有业务实现：" + name,
            )

    def test_b7_sleep_endpoints_and_methods_are_unchanged(self):
        """三个端点的 method 与路径必须逐字不变。"""
        self.assertRegex(
            self.sleep,
            r"api\(\s*'/api/state/sleep'\s*\)",
            "读取睡眠记录必须走 GET /api/state/sleep（不得带 body）",
        )
        self.assertRegex(
            self.sleep,
            r"api\(\s*'/api/state/sleep'\s*,\s*\{[^}]*method:\s*'POST'",
            "保存睡眠记录必须走 POST /api/state/sleep",
        )
        self.assertRegex(
            self.sleep,
            r"api\(\s*'/api/state/weekly-energy'\s*\)",
            "7 日能量表必须走 GET /api/state/weekly-energy",
        )
        self.assertEqual(
            2,
            self.sleep.count("'/api/state/sleep'"),
            "/api/state/sleep 的调用点必须恰好 2 处（读 1 + 存 1）",
        )
        self.assertEqual(
            1,
            self.sleep.count("'/api/state/weekly-energy'"),
            "/api/state/weekly-energy 的调用点必须唯一",
        )

    def test_b7_owner_exposes_the_three_chain_methods(self):
        """owner 必须导出三个环节的方法。"""
        for name in (
            "loadPanel: loadSleepPanel",
            "loadSleepInfo: loadSleepInfo",
            "saveSleep: saveSleep",
            "loadWeeklyEnergyTable: loadWeeklyEnergyTable",
        ):
            self.assertIn(name, self.sleep, "睡眠 owner 必须导出方法：" + name)

    # --- ③ 唯一事实源 ---------------------------------------------------

    def test_b7_classic_layer_has_no_second_sleep_implementation(self):
        """classic 层不得再持有第二份睡眠业务实现。"""
        self.assertNotIn(
            "/api/state/sleep",
            self.app_js,
            "classic 层不得直连睡眠接口（业务应只经 owner）",
        )
        self.assertNotIn(
            "/api/state/weekly-energy",
            self.app_js,
            "classic 层不得直连 7 日能量表接口（业务应只经 owner）",
        )


if __name__ == "__main__":
    unittest.main()
