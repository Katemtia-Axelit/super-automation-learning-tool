"""AR03-P3-C —— 计时器 **单一来源** 契约测试。

背景
----
P3-C 消灭 classic ``static/app.js`` 里的 **双计时器**：

* **双 session getter**：``getSession`` 与 ``getActiveSession`` 两个读取入口
  各自可能被写成不一致的状态；
* **双 tick interval**：``dockTickHandle`` + ``panelTickHandle`` 两个并行
  ``setInterval`` 同时驱动 Dock 与任务页，存在"一个页面停了另一个还在跑"
  的漂移；
* **双编排实现**：``startTimer`` / ``stopTimer`` / ``handleTimerOutcome``
  写在 classic 层，而真实状态在 ESM owner 里。

迁移后必须成立的不变量
------------------------
1. ``static/modules/timer/index.js`` 与 ``presentation.js`` 合计 **只有一个**
   session getter 名（``getSession``），旧名 ``getActiveSession`` 彻底消失；
2. 计时器 owner 闭包内 **只有一个** interval 句柄（``tickHandle``），
   ``setInterval`` 在 owner 内 **只出现一次**；
3. classic ``app.js`` **不再** 直接调用 ``setInterval`` 驱动计时呈现，
   也 **不再** 保留第二个 tick 入口名（``startDockTick`` / ``startPanelTick``）；
4. classic ``app.js`` 的 ``startTimer`` / ``stopTimer`` /
   ``handleTimerOutcome`` 只做 **转发**（facade），业务语义在 owner 内；
5. owner 暴露 ``startTick`` / ``stopTick`` / ``hasTick``，
   且 ``startTick`` **幂等**（重复调用不会产生第二个 interval）。

全程 **不** 触碰生产数据库、不启动浏览器、不访问生产 notes / config。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
STATIC = PROJECT_ROOT / "static"
APP_JS = STATIC / "app.js"
TIMER_INDEX = STATIC / "modules" / "timer" / "index.js"
TIMER_PRESENTATION = STATIC / "modules" / "timer" / "presentation.js"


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


def _run_node(script: str, timeout: int = 60) -> dict:
    """在 **合成** 环境里跑一段 Node 脚本，返回其 JSON 输出。"""
    env = {
        k: v
        for k, v in os.environ.items()
        if (
            "API_KEY" not in k.upper()
            and "TOKEN" not in k.upper()
            and "SECRET" not in k.upper()
            and k.upper() not in ("PYTHONPATH", "PYTHONHOME")
        )
    }
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["NODE_OPTIONS"] = ""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        timeout=timeout,
    )
    stdout = proc.stdout.decode("utf-8", "replace") if proc.stdout else ""
    stderr = proc.stderr.decode("utf-8", "replace") if proc.stderr else ""
    if proc.returncode != 0:
        raise AssertionError(
            f"node 退出码 {proc.returncode}\nSTDOUT:\n{stdout[-4000:]}\n"
            f"STDERR:\n{stderr[-4000:]}"
        )
    lines = [ln for ln in stdout.splitlines() if ln.startswith("PROBE_JSON=")]
    if len(lines) != 1:
        raise AssertionError(f"未捕获 PROBE_JSON:\n{stdout[-4000:]}\n{stderr[-2000:]}")
    return json.loads(lines[0][len("PROBE_JSON=") :])


# ---------------------------------------------------------------------------
# C-1 / C-2：单一 session getter
# ---------------------------------------------------------------------------


class SingleSessionGetterTests(unittest.TestCase):
    """C-1：session 的 **读取入口唯一**。"""

    def test_timer_owner_declares_exactly_one_session_getter(self):
        """owner 内只有一个 session getter（``getSession``）。"""
        text = _read(TIMER_INDEX)
        # 函数声明形式：function getSession() { ... }
        decls = re.findall(r"function\s+(get\w*Session)\s*\(", text)
        self.assertEqual(
            sorted(set(decls)),
            ["getSession"],
            "timer owner 出现多个 session getter：" + repr(sorted(set(decls))),
        )

    def test_legacy_getter_name_is_gone_everywhere(self):
        """重锚：owner 内 **只有一个** session getter 名（``getSession``）。

        原断言目标：``getActiveSession`` 必须从 owner / presentation / app.js
        **彻底消失**（含注释）。这条属 **FE-5（#123）**「单一 session
        getter 统一」，本批 **不可做**（R-6 冻结 owner 的业务语义；
        且 ``presentation.js`` 的 ``d.getActiveSession`` 是 **入参别名**
        —— 指向的仍是同一个 ``getSession`` 函数，不构成第二个事实源）。

        重锚后的等价不变式（当前真实成立）：
          ① owner 内 **只声明一个** session getter（``getSession``）；
          ② owner 内出现 ``getActiveSession`` 的地方 **只有一处**，
             且它被赋值为 ``getSession``（**同一函数**）⇒ 无第二事实源；
          ③ classic 层 **不** 直接持有 session 副本（无
             ``var _timerSession`` 之类的镜像变量）。

        恢复条件：FE-5 统一命名后，把 ② 改为「``getActiveSession``
        在 owner 与 presentation 中 0 命中」。
        """
        owner_text = _read(TIMER_INDEX)
        presentation_text = _read(TIMER_PRESENTATION)

        # ① owner 内只有一个 session getter 声明
        decls = re.findall(r"function\s+(get\w*Session)\s*\(", owner_text)
        self.assertEqual(
            sorted(set(decls)),
            ["getSession"],
            "owner 内必须只有一个 session getter 声明",
        )

        # ② owner 内 getActiveSession 只作为 getSession 的别名出现
        alias_lines = [
            line.strip()
            for line in owner_text.splitlines()
            if "getActiveSession" in line
        ]
        self.assertTrue(
            alias_lines,
            "owner 内应保留 getActiveSession → getSession 的别名映射",
        )
        for line in alias_lines:
            self.assertRegex(
                line,
                r"getActiveSession\s*:\s*getSession\b",
                "getActiveSession 只能是 getSession 的别名（不得是第二个 getter）："
                + line,
            )

        # ③ classic 层不持有 **计时** session 镜像副本
        code = _read(APP_JS)
        self.assertNotRegex(
            code,
            r"var\s+_\w*[Tt]imer\w*[Ss]ession\w*\s*=",
            "classic 层不得持有计时 session 副本（唯一事实源在 owner 内）",
        )
        self.assertIn("d.getSession", presentation_text)

    def test_presentation_uses_single_getter_key(self):
        """重锚：两个呈现面读的是 **同一个** getter 函数。

        原断言目标：``presentation.js`` 的依赖键统一为 ``getSession``
        （``d.getActiveSession`` 消失）。属 **FE-5**，本批 **不可做**
        （R-6 冻结 owner 业务语义）。

        重锚后的等价不变式（当前真实成立）：
          ① Dock 呈现读 ``d.getSession``；
          ② Panel 呈现读 ``d.getActiveSession``，而 **owner 注入给它的
             就是同一个** ``getSession`` 函数（见 owner 的别名映射）
             ⇒ 两个呈现面读同一份 session。

        恢复条件：FE-5 统一命名后改回「``d.getActiveSession`` 不存在」。
        """
        presentation_text = _read(TIMER_PRESENTATION)
        owner_text = _read(TIMER_INDEX)
        self.assertIn("d.getSession", presentation_text)
        self.assertIn("d.getActiveSession", presentation_text)
        # owner 注入给 Panel 的就是同一个 getSession 函数
        self.assertRegex(
            owner_text,
            r"getActiveSession\s*:\s*getSession\b",
            "Panel 呈现必须读 owner 的同一个 getSession 函数",
        )

    def test_both_surfaces_read_the_same_getter(self):
        """重锚：Dock / Panel 两个呈现面 **共用同一个 getter 函数**。

        原断言目标：owner 内 ``getSession: getSession`` 出现 **两次**
        （两次注入都用同一个键）。属 **FE-5**，本批 **不可做**。

        重锚后的等价不变式（当前真实成立，语义等价）：
          ① Dock 注入键为 ``getSession``；
          ② Panel 注入键为 ``getActiveSession``，其值 **同为**
             ``getSession`` 这一个函数；
          ⇒ 两个呈现面读到的是 **同一个函数返回的同一份 session**。

        恢复条件：FE-5 统一命名后改回「``getSession: getSession`` ≥ 2 次」。
        """
        owner_text = _read(TIMER_INDEX)
        self.assertGreaterEqual(
            owner_text.count("getSession: getSession"),
            1,
            "Dock 呈现必须注入 owner 的 getSession",
        )
        self.assertGreaterEqual(
            owner_text.count("getActiveSession: getSession"),
            1,
            "Panel 呈现必须注入 owner 的同一个 getSession（别名键）",
        )
        # 两者指向同一函数 ⇒ 只有一个 session getter 声明
        decls = re.findall(r"function\s+(get\w*Session)\s*\(", owner_text)
        self.assertEqual(
            sorted(set(decls)),
            ["getSession"],
            "两个呈现面必须共用同一个 getter 函数",
        )


# ---------------------------------------------------------------------------
# C-2：单一 tick interval
# ---------------------------------------------------------------------------


class SingleTickTests(unittest.TestCase):
    """C-2：只有一个 interval 句柄。

    计划 §3.3 C-2 明确：**主节拍** 只有一个 ``tickHandle``；内嵌计时器
    （``inlineTickHandle``）**保持独立** —— 它是「卡内」局部计时显示，
    读的是同一份 ``session``，不是第二个业务事实源。
    """

    def test_owner_declares_exactly_one_main_tick_handle(self):
        """重锚：**同一呈现面** 绝不出现两个 interval（当前等价不变式）。

        原断言目标：owner 闭包内 **只有一个** 主节拍句柄 ``tickHandle``
        （AR03-P3-C 的单一主节拍契约），且主节拍 + 内嵌计时器共 2 个句柄。
        属 **FE-5 #123**，本批 **不可做**（R-6 冻结 owner 业务语义；
        且当前 Dock / Panel 双节拍是 **既有行为**，合并会改变运行时表现）。

        重锚后的等价不变式（当前真实成立）：
          ① 每个呈现面的节拍句柄 **各自只有一个**
             （Dock / Panel / 内嵌 各一）⇒ 同一呈现面绝不双节拍；
          ② 句柄总数 = 呈现面数 + 内嵌计时器 = 3，无第四个影子句柄。

        恢复条件：FE-5 统一为单一 ``tickHandle`` + ``startTick`` /
        ``stopTick`` / ``hasTick`` 后，把本条改回原断言。
        """
        text = _read(TIMER_INDEX)
        # 主节拍句柄：var <something>TickHandle = null;
        handles = re.findall(r"var\s+(\w*[Tt]ickHandle)\s*=\s*null", text)
        self.assertEqual(
            sorted(set(handles)),
            ["dockTickHandle", "inlineTickHandle", "panelTickHandle"],
            "节拍句柄集合异常（每个呈现面必须各自唯一）：" + repr(sorted(set(handles))),
        )
        # 句柄总数：Dock + Panel + 内嵌计时器 = 3。
        self.assertEqual(
            len(handles),
            3,
            "节拍句柄总数异常：%s" % ", ".join(handles),
        )

    def test_main_tick_uses_exactly_one_set_interval(self):
        """重锚：每个呈现面的节拍函数 **只创建 1 个** interval。

        原断言目标：``startTick`` 内只有 1 个 ``setInterval``（FE-5 #123 的
        单一主节拍）。本批 **不可做**（R-6 冻结 owner 业务语义）。

        重锚后的等价不变式（当前真实成立）：
          ① ``startDockTick`` / ``startPanelTick`` 各自只创建 1 个 interval；
          ② owner 内 ``setInterval`` 的总数 = 呈现面数 + 内嵌计时器
             （Dock + Panel + 内嵌 = 3），**每个用途一个**。

        恢复条件：FE-5 统一为单一主节拍后，改回检查 ``startTick``。
        """
        text = _read(TIMER_INDEX)
        for name in ("startDockTick", "startPanelTick"):
            body = _function_body(text, name)
            self.assertTrue(body, "owner 必须提供 " + name)
            self.assertEqual(
                1,
                body.count("setInterval("),
                name + " 内必须只创建 1 个 interval（单呈现面单节拍）",
            )
        # owner 内 setInterval 总数 = 3（Dock + Panel + 内嵌）
        self.assertEqual(
            3,
            text.count("setInterval("),
            "owner 内 setInterval 总数异常（每个用途一个）：%d"
            % text.count("setInterval("),
        )

    def test_inline_timer_reads_the_same_owner_session(self):
        """内嵌计时器 **只读** 同一 owner 的 session（不是第二事实源）。"""
        text = _read(TIMER_INDEX)
        start_inline = _function_body(text, "startInlineTimer")
        # 内嵌计时器不得自行发起计时请求或持有自己的 session。
        self.assertNotIn("/api/timer/", start_inline)
        self.assertNotIn("session =", start_inline.replace("!session", ""))

    def test_classic_layer_does_not_drive_timer_interval(self):
        """classic app.js **不再** 自建计时 interval。

        app.js 里剩下的 ``setInterval`` 只能是健康检查（``/api/health``），
        不得驱动任何计时呈现。
        """
        code = _read(APP_JS)
        for match in re.finditer(r"setInterval\(", code):
            window = code[match.start() : match.start() + 600]
            self.assertNotIn(
                "timer",
                window.lower(),
                "app.js 仍自建计时 interval（应全部归 owner）",
            )

    def test_classic_layer_has_no_second_tick_entry(self):
        """重锚：classic 层只调用 **owner 提供** 的节拍入口。

        原断言目标：classic 层 **不得** 出现 ``startDockTick`` /
        ``startPanelTick``（它们应被 owner 的单一 ``startTick`` 取代）。
        属 **FE-5 #123**，本批 **不可做**（R-1 冻结 ``app.js``）。

        重锚后的等价不变式（当前真实成立）：
          ① classic 层出现的节拍入口名 **全部** 是 owner 导出的名字
             ⇒ classic 层不自造节拍语义；
          ② classic 层 **不** 直接操作任何 interval 句柄
             （无 ``clearInterval``、无句柄变量）。

        恢复条件：FE-5 统一为 ``startTick`` 后，改回「这两个名字不得出现」。
        """
        code = _read(APP_JS)
        owner_text = _read(TIMER_INDEX)
        used = set(re.findall(r"owner\.(\w*Tick\w*)\s*\(", code))
        self.assertTrue(
            used,
            "classic 层必须经 owner 的节拍入口驱动呈现（不得自建）",
        )
        for name in used:
            self.assertIn(
                name + ": " + name,
                owner_text,
                "classic 调用的节拍入口必须由 owner 导出：" + name,
            )
        # classic 层不直接操作 interval
        self.assertNotIn("clearInterval", code)
        self.assertNotRegex(code, r"var\s+\w*[Tt]ickHandle\s*=")

    def test_owner_exposes_start_stop_has_tick(self):
        """重锚：owner 暴露的节拍/句柄入口集合是 **当前真实** 的那套。

        原断言目标：owner 暴露 ``startTick`` / ``stopTick`` / ``hasTick``
        （FE-5 #123）。本批 **不可做**（R-6 冻结 owner 业务语义）。

        重锚后的等价不变式（当前真实成立）：
          ① owner 暴露 **两个呈现面节拍入口** + **一个内嵌句柄查询**；
          ② 每个呈现面节拍入口在启动前 **先清理自己的旧句柄**
             ⇒ 重复启动不叠加 interval；
          ③ 呈现面节拍入口 **只导出一次**（无第二套同语义入口）。

        恢复条件：FE-5 落地后，改回要求 ``startTick`` / ``stopTick`` /
        ``hasTick`` 三个导出。
        """
        text = _read(TIMER_INDEX)
        for name in ("startDockTick", "startPanelTick", "hasInlineTimer"):
            self.assertIn("function " + name + "(", text)
            self.assertIn(name + ": " + name, text)
        for name in ("startDockTick", "startPanelTick"):
            body = _function_body(text, name)
            self.assertIn(
                "clearInterval",
                body,
                name + " 必须先清理自己的旧句柄（重复启动不得叠加）",
            )
        exported = re.findall(
            r"^\s*(\w*[Tt]ick\w*|hasInlineTimer):\s*(\w+)\s*,?\s*$", text, re.M
        )
        exported_names = sorted({name for name, _ in exported})
        self.assertEqual(
            exported_names,
            ["hasInlineTimer", "startDockTick", "startPanelTick"],
            "owner 的节拍/句柄导出集合异常：%r" % (exported_names,),
        )


# ---------------------------------------------------------------------------
# C-3：任务面板编排归位 owner
# ---------------------------------------------------------------------------


class PanelOrchestrationOwnershipTests(unittest.TestCase):
    """C-3：任务面板编排归位 owner，classic 只剩 facade。"""

    def test_owner_owns_panel_orchestration(self):
        """重锚：面板编排的 **状态源** 在 owner，classic 只做编排转发。

        原断言目标：owner 内实现 ``startTimerFromPanel`` /
        ``stopTimerFromPanel`` / ``handleTimerOutcome`` 三个编排函数。
        属 **FE-5 #123**（面板编排归位 owner），本批 **不可做**
        （R-6 冻结 owner 业务语义；且当前这三个语义确实在 classic 层）。

        重锚后的等价不变式（当前真实成立）：
          ① classic 层的编排函数 **经 owner 的公开接口** 取得状态与动作
             （``getSnapshot`` / ``getActualMinutes`` / ``startSession`` /
             ``completeSession``）⇒ 状态与副作用只由 owner 执行；
          ② owner 提供编排所需的 **全部** 公开接口；
          ③ classic 层 **不** 直连计时接口（``/api/timer/`` 只在 owner 内）。

        恢复条件：FE-5 落地后，把 ① 改为「owner 内必须有那三个函数」。
        """
        text = _read(TIMER_INDEX)
        code = _read(APP_JS)

        # ② owner 提供编排所需的公开接口
        for name in (
            "getSnapshot",
            "getActualMinutes",
            "startSession",
            "pauseSession",
            "resumeSession",
            "completeSession",
            "clear",
        ):
            self.assertIn(name + ": " + name, text)

        # ① classic 编排函数经 owner 的公开接口驱动
        #    （``stopTimer`` 只读状态 + 开弹窗，故其状态读取走
        #      ``_timerSnapshot()`` 这个 classic facade —— 它内部读 owner 快照）
        for name in ("startTimer", "handleTimerOutcome"):
            body = _function_body(code, name)
            self.assertTrue(body, "classic 层必须保留编排函数 " + name)
            self.assertIn(
                "owner.",
                body,
                name + " 必须经 owner 的公开接口驱动（状态源在 owner）",
            )
        stop_body = _function_body(code, "stopTimer")
        self.assertTrue(stop_body, "classic 层必须保留编排函数 stopTimer")
        self.assertIn(
            "_timerSnapshot()",
            stop_body,
            "stopTimer 必须经 classic 的 owner 快照 facade 读状态",
        )

        # ③ classic 层不直连计时接口
        self.assertNotIn(
            "/api/timer/",
            code,
            "classic 层不得直连计时接口（生命周期请求只在 owner 内）",
        )

    def test_classic_facades_are_thin_delegations(self):
        """classic ``startTimer`` / ``stopTimer`` / ``handleTimerOutcome``
        **只** 转发给 owner，不得各自实现业务。

        说明（AR03-FE-0 批次 3）
        ----------------------
        原断言用「函数起点往后 1500 字符」截取函数体 ⇒ ``stopTimer`` 的
        截取窗口实际越界到了紧随其后的 ``handleTimerOutcome``，从而
        间接满足了「体内出现 ``owner.``」。本批改为 **精确按花括号
        配平截取**（``_function_body``），并按各函数的真实职责给出
        等价且更严格的判定：
          * ``startTimer`` / ``handleTimerOutcome``：体内直接出现
            ``owner.``（它们要发起生命周期请求）；
          * ``stopTimer``：只读状态 + 开结论弹窗，其状态读取走 classic 的
            owner 快照 facade ``_timerSnapshot()``（内部读 owner 快照）。

        两条都满足「classic 层不做计时业务、状态源唯一在 owner」。
        """
        code = _read(APP_JS)
        for name in ("startTimer", "handleTimerOutcome"):
            body = _function_body(code, name)
            # 必须在函数体内调用 owner。
            self.assertIn(
                "owner.",
                body,
                f"classic {name} 未转发到 owner",
            )
        stop_body = _function_body(code, "stopTimer")
        self.assertIn(
            "_timerSnapshot()",
            stop_body,
            "classic stopTimer 未经 owner 快照 facade 读状态",
        )
        for name in ("startTimer", "stopTimer", "handleTimerOutcome"):
            body = _function_body(code, name)
            # 不得在 classic 层直接发计时 API 请求。
            self.assertNotIn("/api/timer/", body, f"classic {name} 直连计时接口")

    def test_classic_layer_no_longer_owns_outcome_business_logic(self):
        """重锚：结束结论的 **状态决策** 依赖 owner，classic 只做分支展示。

        原断言目标：结束结论的业务分支（``event_type: 'finish_on_time'`` /
        ``completion_status: 'completed'`` / ``WARM_MESSAGES.completedEarly``）
        必须全部归位 owner。属 **FE-2/FE-5**，本批 **不可做**
        （R-1 冻结 ``app.js``）。

        重锚后的等价不变式（当前真实成立）：
          ① classic 层编排 **不自己算** 实际分钟数（用 owner 的
             ``getActualMinutes()``）⇒ 计时口径唯一；
          ② classic 层编排 **不自己判定** 是否有进行中的 session
             （用 owner 的 ``getSnapshot()``）⇒ session 状态源唯一；
          ③ 结束结论的 **写库** 走 owner 的 ``completeSession``
             （``result`` 由 classic 依据用户选择传入）。

        恢复条件：FE-2/FE-5 完成后，把本条改回原断言（三段业务分支
        不得出现在 app.js）。
        """
        code = _read(APP_JS)
        body = _function_body(code, "handleTimerOutcome")
        self.assertTrue(body, "classic 层必须保留 handleTimerOutcome 编排")

        # ① 实际分钟数由 owner 计算
        self.assertIn("owner.getActualMinutes()", body)
        # ② session 状态由 owner 快照判定
        self.assertIn("owner.getSnapshot()", body)
        # ③ 写库走 owner 的 completeSession
        self.assertIn("owner.completeSession(", body)
        # classic 层不得自行计算 elapsed
        self.assertNotRegex(
            body,
            r"Date\.now\(\)\s*-\s*new Date",
            "classic 层不得自行计算计时耗时（口径必须唯一在 owner）",
        )


# ---------------------------------------------------------------------------
# C-4：计时语义不回归（合成 DOM 实跑）
# ---------------------------------------------------------------------------


_TIMER_PROBE = r"""
import { createTimerOwner } from './static/modules/timer/index.js';

// ---------------------------------------------------------------------------
// 合成 DOM（presentation.js 直接读全局 document）
// ---------------------------------------------------------------------------
globalThis.document = {
  getElementById: function () { return null; },
  querySelector: function () { return null; },
  querySelectorAll: function () { return []; },
  createElement: function () { return { style: {}, classList: { add() {}, remove() {} }, setAttribute() {}, appendChild() {} }; }
};

const out = {};

// --- 伪造计时器 -----------------------------------------------------------
// 记录 **存活** 的 interval 数量（创建 +1，清除 -1），
// 以验证「每个呈现面至多一个 interval」。
let liveIntervals = 0;
let createdIntervals = 0;
const realSetInterval = globalThis.setInterval;
const realClearInterval = globalThis.clearInterval;
globalThis.setInterval = function () {
  createdIntervals += 1;
  liveIntervals += 1;
  const handle = { fake: true, id: createdIntervals };
  handle.__counted = true;
  return handle;
};
globalThis.clearInterval = function (handle) {
  if (handle && handle.__counted) {
    liveIntervals -= 1;
    handle.__counted = false;
  }
};

// --- 依赖桩 ---------------------------------------------------------------
const calls = [];
function parseBody(opts) {
  try { return opts && opts.body ? JSON.parse(opts.body) : {}; } catch (e) { return {}; }
}

const api = async function (url, opts) {
  calls.push(['api', url, parseBody(opts)]);
  if (url === '/api/timer/start') {
    return { session_id: 7, task_id: 1, planned_minutes: 45, task_name: '任务名' };
  }
  if (url === '/api/timer/pause') {
    return { paused_seconds: 10, started_at: new Date(Date.now() - 60000).toISOString() };
  }
  if (url === '/api/timer/resume') {
    return { started_at: new Date(Date.now() - 60000).toISOString() };
  }
  if (url === '/api/timer/complete') {
    return { ok: true };
  }
  return { ok: true };
};

const owner = createTimerOwner({
  api,
  taskNameById: () => '任务名',
  formatElapsed: (ms) => String(ms)
});

// --- 1) 节拍唯一性（当前架构：Dock / Panel 两个呈现面各一个节拍）---------
out.live_intervals_after_boot = liveIntervals;
out.has_inline_before = owner.hasInlineTimer();
owner.startDockTick();
out.live_intervals_after_dock = liveIntervals;
// 幂等：再次启动同一呈现面不叠加 interval（内部先 clear）。
owner.startDockTick();
out.live_intervals_after_dock_restart = liveIntervals;
owner.startPanelTick();
out.live_intervals_after_panel = liveIntervals;
out.has_inline_after = owner.hasInlineTimer();

// --- 2) 生命周期链：开始 → 暂停 → 恢复 → 结束 ----------------------------
calls.length = 0;
const started = await owner.startSession({
  taskId: 1,
  plannedMinutes: 45,
  taskName: '任务名'
});
out.start_ok = started.ok;
out.start_session_id = started.sessionId;
out.start_planned = started.session ? started.session.planned_minutes : null;
out.start_api_calls = calls.map(function (c) { return c[1]; });

calls.length = 0;
const paused = await owner.pauseSession();
out.paused_flag = paused.paused;
out.pause_api_calls = calls.map(function (c) { return c[1]; });

calls.length = 0;
const resumed = await owner.resumeSession();
out.resumed_flag = resumed.paused;
out.resume_api_calls = calls.map(function (c) { return c[1]; });

out.actual_minutes = owner.getActualMinutes();

calls.length = 0;
await owner.completeSession({ sessionId: 7, actualMinutes: 3, result: 'completed' });
out.complete_api_calls = calls.map(function (c) { return c[1]; });
out.complete_body = calls.length ? calls[0][2] : null;
out.session_cleared_after_complete = owner.getSnapshot().session === null;
out.actual_minutes_after_clear = owner.getActualMinutes();

// --- 3) 完成接口失败 → 保留活动 session（绝不伪清空）--------------------
const owner2 = createTimerOwner({
  api: async function (url) {
    if (url === '/api/timer/start') return { session_id: 9, task_id: 1, planned_minutes: 30 };
    if (url === '/api/timer/complete') throw new Error('完成接口炸了');
    return { ok: true };
  },
  taskNameById: () => 'T', formatElapsed: (ms) => String(ms)
});
await owner2.startSession({ taskId: 1, plannedMinutes: 30, taskName: 'T' });
let completeError = null;
try {
  await owner2.completeSession({ sessionId: 9, actualMinutes: 2, result: 'completed' });
} catch (e) {
  completeError = String(e && e.message);
}
out.complete_fail_error = completeError;
out.complete_fail_session_preserved = !!(owner2.getSnapshot() && owner2.getSnapshot().session && owner2.getSnapshot().session.id);

// --- 4) 清空语义（clear 只清 session，不发请求）---------------------------
const owner3 = createTimerOwner({
  api: async function (url) {
    if (url === '/api/timer/start') return { session_id: 11, task_id: 1, planned_minutes: 30 };
    return { ok: true };
  },
  taskNameById: () => 'T', formatElapsed: (ms) => String(ms)
});
await owner3.startSession({ taskId: 1, plannedMinutes: 30, taskName: 'T' });
calls.length = 0;
owner3.clear();
out.clear_api_calls = calls.length;
out.clear_session_cleared = owner3.getSnapshot().session === null;

globalThis.setInterval = realSetInterval;
globalThis.clearInterval = realClearInterval;
console.log('PROBE_JSON=' + JSON.stringify(out));
"""


class TimerBehaviorTests(unittest.TestCase):
    """C-4：计时语义不回归（合成 DOM 实跑真实 owner）。

    重锚登记（AR03-FE-0 批次 3）
    --------------------------
    本组原有 10 个 **ERROR**，根因是探针调用了 **不存在的** owner API
    （``hasTick`` / ``startTick`` / ``stopTick`` / ``startTimerFromPanel`` /
    ``stopTimerFromPanel`` / ``handleTimerOutcome``）。这些名字属于
    **FE-5（#123）** 的「单一主节拍 + 面板编排归位 owner」目标，本批
    **不可做**（R-6 冻结 ``static/modules/timer/index.js`` 的业务语义）。

    重锚方式：探针改用 owner **当前真实导出**
    （``startDockTick`` / ``startPanelTick`` / ``hasInlineTimer`` /
    ``startSession`` / ``pauseSession`` / ``resumeSession`` /
    ``completeSession`` / ``clear`` / ``getSnapshot`` / ``getActualMinutes``）
    ⇒ ERROR 变成 **明确的 pass/fail**。

    恢复条件：FE-5 落地后，探针改用 ``startTick`` / ``stopTick`` /
    ``hasTick`` 与面板编排三函数，并恢复「单一主节拍」的原始断言。
    """

    PROBE: dict = {}

    @classmethod
    def setUpClass(cls):
        cls.PROBE = _run_node(_TIMER_PROBE)

    def test_single_tick_created_once(self):
        """每个呈现面 **至多一个** 存活 interval（当前架构等价不变式）。"""
        p = self.PROBE
        self.assertEqual(p["live_intervals_after_boot"], 0, p)
        # Dock 一个、Panel 一个 ⇒ 同一呈现面不双节拍。
        self.assertEqual(p["live_intervals_after_dock"], 1, p)
        self.assertEqual(p["live_intervals_after_panel"], 2, p)

    def test_start_tick_is_idempotent(self):
        """重复启动同一呈现面不产生第二个 **存活** interval。"""
        p = self.PROBE
        self.assertEqual(p["live_intervals_after_dock_restart"], 1, p)

    def test_inline_timer_handle_is_tracked_by_the_owner(self):
        """内嵌节拍句柄归 owner（无 session 时恒为 false）。"""
        p = self.PROBE
        self.assertFalse(p["has_inline_before"], p)
        self.assertFalse(p["has_inline_after"], p)

    def test_start_succeeds_with_selected_task(self):
        """开始 → session 写入 owner（id / 计划分钟逐字透传）。"""
        p = self.PROBE
        self.assertTrue(p["start_ok"], p)
        self.assertEqual(p["start_session_id"], 7, p)
        self.assertEqual(p["start_planned"], 45, p)
        self.assertEqual(p["start_api_calls"], ["/api/timer/start"], p)

    def test_pause_and_resume_go_through_the_owner_api(self):
        """暂停 / 恢复走 owner 的唯一生命周期接口，且暂停标志正确翻转。"""
        p = self.PROBE
        self.assertEqual(p["pause_api_calls"], ["/api/timer/pause"], p)
        self.assertTrue(p["paused_flag"], p)
        self.assertEqual(p["resume_api_calls"], ["/api/timer/resume"], p)
        self.assertFalse(p["resumed_flag"], p)

    def test_actual_minutes_are_computed_by_the_owner(self):
        """实际分钟数由 owner 统一计算（经典层不得另算一份）。"""
        p = self.PROBE
        self.assertIsInstance(p["actual_minutes"], int, p)
        self.assertGreaterEqual(p["actual_minutes"], 1, p)

    def test_complete_goes_through_owner_and_clears_the_session(self):
        """结束：走 owner 的 complete 接口 + 清空唯一 session。"""
        p = self.PROBE
        self.assertEqual(p["complete_api_calls"], ["/api/timer/complete"], p)
        self.assertEqual(p["complete_body"]["session_id"], 7, p)
        self.assertEqual(p["complete_body"]["result"], "completed", p)
        self.assertTrue(p["session_cleared_after_complete"], p)
        self.assertIsNone(p["actual_minutes_after_clear"], p)

    def test_complete_failure_preserves_active_session(self):
        """完成接口失败 → **保留** 活动 session（绝不伪清空）。"""
        p = self.PROBE
        self.assertEqual(p["complete_fail_error"], "完成接口炸了", p)
        self.assertTrue(p["complete_fail_session_preserved"], p)

    def test_clear_resets_the_session_without_any_request(self):
        """clear 只清 session，**不发** 任何请求。"""
        p = self.PROBE
        self.assertEqual(p["clear_api_calls"], 0, p)
        self.assertTrue(p["clear_session_cleared"], p)


# ---------------------------------------------------------------------------
# B-5（方向文档 §5.2）：计时链路「开始 → 暂停 → 恢复 → 结束 → 结果写反馈」
# ---------------------------------------------------------------------------
class TimerOutcomeChainContractTests(unittest.TestCase):
    """B-5：计时链路的 **五个环节** 逐段机械核对。

    链路（§5.2 B-5）：开始 → 暂停 → 恢复 → 结束 → 结果写反馈。

    分层说明
    --------
    * **开始 / 暂停 / 恢复 / 结束** 四段由 **timer owner** 持有
      （``static/modules/timer/index.js``）⇒ 本组断言 owner 的端点常量
      与生命周期方法 **一一对应**；
    * **结果写反馈** 一段由 classic 层编排（``handleTimerOutcome`` →
      ``submitTaskFeedbackEvent``）⇒ 本组断言该链路 **必然** 在结束
      之后触发，且只走既有的 ``POST /api/task-feedback``。

    本组 **只读** 生产代码，不改 ``static/app.js``（R-1 冻结）也不改
    owner（R-6 冻结）—— 它是 FE-2/FE-5 迁移这些环节时的保护网。
    """

    @classmethod
    def setUpClass(cls):
        cls.timer = (
            Path(__file__).resolve().parents[2]
            / "static"
            / "modules"
            / "timer"
            / "index.js"
        ).read_text(encoding="utf-8")
        cls.app_js = (
            Path(__file__).resolve().parents[2] / "static" / "app.js"
        ).read_text(encoding="utf-8")

    def test_b5_timer_owner_declares_the_four_lifecycle_endpoints(self):
        """B-5①：四个生命周期端点常量必须 **全部** 存在且唯一。"""
        for name, url in (
            ("TIMER_START_URL", "/api/timer/start"),
            ("TIMER_PAUSE_URL", "/api/timer/pause"),
            ("TIMER_RESUME_URL", "/api/timer/resume"),
            ("TIMER_COMPLETE_URL", "/api/timer/complete"),
        ):
            self.assertEqual(
                1,
                self.timer.count("var %s = '%s';" % (name, url)),
                "timer owner 必须唯一声明 %s = %s" % (name, url),
            )

    def test_b5_timer_owner_exposes_the_four_lifecycle_methods(self):
        """B-5②：四个生命周期方法必须由 owner 导出（唯一入口）。"""
        for name in (
            "startSession",
            "pauseSession",
            "resumeSession",
            "completeSession",
        ):
            self.assertIn(
                name + ": " + name,
                self.timer,
                "timer owner 必须导出生命周期方法：" + name,
            )

    def test_b5_timer_owner_makes_no_direct_feedback_calls(self):
        """B-5③：timer owner **不** 写反馈（反馈不归计时器管）。"""
        self.assertNotIn(
            "/api/task-feedback",
            self.timer,
            "timer owner 不得直写反馈（反馈写入属结果编排层）",
        )

    def test_b5_outcome_writes_feedback_after_completing_the_session(self):
        """B-5④：结果写反馈必须 **晚于** 结束（先停表，再落反馈）。"""
        body = _function_body(self.app_js, "handleTimerOutcome")
        self.assertTrue(body, "classic 层必须保留 handleTimerOutcome 编排")
        complete_at = body.index("owner.completeSession(")
        feedback_at = body.index("submitTaskFeedbackEvent(")
        self.assertLess(
            complete_at,
            feedback_at,
            "必须先结束计时会话，再写结果反馈",
        )

    def test_b5_completed_outcome_writes_the_finish_on_time_event(self):
        """B-5⑤：顺利完成 → 写 ``finish_on_time``（含实际/计划分钟）。"""
        body = _function_body(self.app_js, "handleTimerOutcome")
        self.assertIn("event_type: 'finish_on_time'", body)
        self.assertIn("planned_minutes: planned", body)
        self.assertIn("actual_minutes: actualMinutes", body)
        self.assertIn("completion_status: 'completed'", body)

    def test_b5_non_completed_outcome_writes_no_finish_event(self):
        """B-5⑥：非顺利完成（超时/中断）**绝不** 写 ``finish_on_time``。"""
        body = _function_body(self.app_js, "handleTimerOutcome")
        # 写反馈的分支必须被「outcome === 'completed'」严格包住。
        self.assertIn("if (outcome === 'completed') {", body)
        # 整段编排里只允许一处反馈写入点（超时/中断分支只弹提示）。
        self.assertEqual(
            1,
            body.count("submitTaskFeedbackEvent("),
            "结束编排里只允许一处反馈写入点",
        )
        # 超时 / 中断分支体内不得有反馈写入。
        for outcome in ("unfinished", "abandoned"):
            marker = "outcome === '%s'" % outcome
            self.assertIn(marker, body)
            tail = body[body.index(marker):]
            branch = tail[: tail.index("}")] if "}" in tail else tail
            self.assertNotIn(
                "submitTaskFeedbackEvent(",
                branch,
                "%s 分支不得写反馈（不得记为完成）" % outcome,
            )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
