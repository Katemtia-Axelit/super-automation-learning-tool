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
APP_ENTRY_JS = STATIC / "app.entry.js"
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
        """``getActiveSession`` 从 owner / presentation **彻底消失**。

        FE-5 / #123 落地后恢复原断言：
          ① owner 内 **只声明一个** session getter（``getSession``）；
          ② ``getActiveSession`` 在 owner 与 presentation 中 0 命中；
          ③ classic 层 **不** 直接持有 session 副本。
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

        # ② 旧名彻底消失（owner + presentation）
        self.assertNotIn(
            "getActiveSession", owner_text,
            "owner 内不得再出现 getActiveSession（单一 getter 已统一）",
        )
        self.assertNotIn(
            "getActiveSession", presentation_text,
            "presentation 内不得再出现 getActiveSession（统一读 getSession）",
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
        """``presentation.js`` 的依赖键统一为 ``getSession``。"""
        presentation_text = _read(TIMER_PRESENTATION)
        self.assertIn("d.getSession", presentation_text)
        self.assertNotIn(
            "d.getActiveSession", presentation_text,
            "presentation 必须只读 d.getSession（单一 getter 键）",
        )

    def test_both_surfaces_read_the_same_getter(self):
        """Dock / Panel 两个呈现面 **共用同一个 getter 函数**。

        owner 内 ``getSession: getSession`` 必须出现 **两次**（两个呈现面
        都用同一个键注入同一函数）。
        """
        owner_text = _read(TIMER_INDEX)
        self.assertGreaterEqual(
            owner_text.count("getSession: getSession"),
            2,
            "两个呈现面都必须注入 owner 的 getSession",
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
        """owner 闭包内只有 **一个** 主节拍句柄 ``tickHandle`` + 内嵌一个。

        AR03-P3-C 的单一主节拍契约（FE-5 / #123 落地后恢复原断言）。
        """
        text = _read(TIMER_INDEX)
        handles = re.findall(r"var\s+(\w*[Tt]ickHandle)\s*=\s*null", text)
        self.assertEqual(
            sorted(set(handles)),
            ["inlineTickHandle", "tickHandle"],
            "节拍句柄集合异常（只允许主节拍 + 内嵌）：" + repr(sorted(set(handles))),
        )
        self.assertEqual(
            len(handles),
            2,
            "节拍句柄总数异常：%s" % ", ".join(handles),
        )

    def test_main_tick_uses_exactly_one_set_interval(self):
        """``startTick`` 内只有 1 个 ``setInterval``（单一主节拍）。"""
        text = _read(TIMER_INDEX)
        body = _function_body(text, "startTick")
        self.assertTrue(body, "owner 必须提供 startTick")
        self.assertEqual(
            1,
            body.count("setInterval("),
            "startTick 内必须只创建 1 个 interval（单一主节拍）",
        )
        # owner 内 setInterval 总数 = 主节拍 + 内嵌 = 2
        self.assertEqual(
            2,
            text.count("setInterval("),
            "owner 内 setInterval 总数异常（主节拍 + 内嵌各一个）：%d"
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
        """装配根只调用 owner 的 **唯一** 节拍入口 ``startTick``。

        FE-5 / #123 + #125 落地后恢复原断言：``startDockTick`` / ``startPanelTick``
        不得再出现（已被 ``startTick`` 取代），且 classic 层不直接操作
        interval 句柄。
        """
        code = _read(APP_JS)
        entry = _read(APP_ENTRY_JS)
        self.assertNotIn("startDockTick", code)
        self.assertNotIn("startPanelTick", code)
        used = set(re.findall(r"timerOwner\.(\w*Tick\w*)\s*\(", entry))
        self.assertEqual(used, {"startTick"}, "装配根只能用 timerOwner.startTick")
        self.assertIn(
            "def('startTick', function () { return function () { return timerOwner.startTick(); }; });",
            entry,
            "装配根必须暴露唯一节拍入口 startTick",
        )
        # classic 层不直接操作 interval
        self.assertNotIn("clearInterval", code)
        self.assertNotRegex(code, r"var\s+\w*[Tt]ickHandle\s*=")

    def test_owner_exposes_start_stop_has_tick(self):
        """owner 暴露 ``startTick`` / ``stopTick`` / ``hasTick`` 三个入口。"""
        text = _read(TIMER_INDEX)
        for name in ("startTick", "stopTick", "hasTick"):
            self.assertIn("function " + name + "(", text)
            self.assertIn(name + ": " + name, text)
        body = _function_body(text, "startTick")
        self.assertIn(
            "clearInterval",
            body,
            "startTick 必须先清理自己的旧句柄（重复启动不得叠加）",
        )


# ---------------------------------------------------------------------------
# C-3：任务面板编排归位 owner
# ---------------------------------------------------------------------------


class PanelOrchestrationOwnershipTests(unittest.TestCase):
    """C-3：任务面板编排归位 owner，装配根只做 facade。"""

    def test_owner_owns_panel_orchestration(self):
        """面板编排统一归 ``createTimerPanelController``，状态源在 timer owner。

        #125：``startTimer`` / ``stopTimer`` / ``handleTimerOutcome`` 已归位
        ``static/modules/timer/index.js`` 的 ``createTimerPanelController``；
        ``static/app.entry.js`` 只把它们作为同名 facade 暴露。
        不变式：
          ① 三个编排函数必须真实存在于 timer owner 的面板控制器内；
          ② 它们经 timer owner 的公开接口（``getSnapshot`` /
             ``getActualMinutes`` / ``startSession`` / ``completeSession``）
             读写状态与副作用；
          ③ classic 层与面板控制器都不直连计时接口（``/api/timer/`` 只在
             timer owner 的生命周期实现内）。
        """
        panel = _read(TIMER_INDEX)
        code = _read(APP_JS)
        entry = _read(APP_ENTRY_JS)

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
            self.assertIn(name + ": " + name, panel)

        # ① 三个编排函数归位 timer owner 的 createTimerPanelController
        panel_body = _function_body(panel, "createTimerPanelController")
        self.assertTrue(panel_body, "timer owner 必须提供 createTimerPanelController")
        for name in ("startTimer", "handleTimerOutcome"):
            body = _function_body(panel_body, name)
            self.assertTrue(body, "createTimerPanelController 必须实现 " + name)
            self.assertIn("owner.", body, name + " 必须经 owner 的公开接口驱动")
        stop_body = _function_body(panel_body, "stopTimer")
        self.assertTrue(stop_body, "createTimerPanelController 必须实现 stopTimer")
        self.assertIn("getSnapshot()", stop_body, "stopTimer 必须经 owner 的 getSnapshot 读状态")
        self.assertIn("showModal(", stop_body, "stopTimer 只开结论弹窗，不自行结束会话")
        # 装配根只暴露 facade，不重复实现编排
        for name in ("startTimer", "stopTimer", "handleTimerOutcome"):
            self.assertIn(
                "timerPanelController." + name,
                entry,
                "app.entry.js 必须把 " + name + " 转发到 timerPanelController",
            )

        # ③ classic 层不直连计时接口
        self.assertNotIn(
            "/api/timer/",
            code,
            "classic 层不得直连计时接口（生命周期请求只在 owner 内）",
        )

    def test_classic_facades_are_thin_delegations(self):
        """装配根 ``startTimer`` / ``stopTimer`` / ``handleTimerOutcome``
        **只** 转发给 timerPanelController，不得各自实现业务。
        """
        entry = _read(APP_ENTRY_JS)
        for name in ("startTimer", "stopTimer", "handleTimerOutcome"):
            self.assertIn(
                "def('%s', function () { return timerPanelController.%s; });" % (name, name),
                entry,
                "app.entry.js 的 %s 必须是 timerPanelController 的薄门面" % name,
            )
        panel_body = _function_body(_read(TIMER_INDEX), "createTimerPanelController")
        self.assertTrue(panel_body, "timer owner 必须提供 createTimerPanelController")
        for name in ("startTimer", "handleTimerOutcome"):
            body = _function_body(panel_body, name)
            self.assertTrue(body, "timer owner 必须实现 " + name)
            self.assertIn("owner.", body, "timer owner 的 %s 必须经 owner 驱动" % name)
        stop_body = _function_body(panel_body, "stopTimer")
        self.assertIn("getSnapshot()", stop_body, "stopTimer 必须经 owner 快照读状态")
        for name in ("startTimer", "stopTimer", "handleTimerOutcome"):
            body = _function_body(panel_body, name)
            self.assertNotIn("/api/timer/", body, "面板编排不得直连计时接口")

    def test_classic_layer_no_longer_owns_outcome_business_logic(self):
        """结束结论的业务口径由 timer owner 唯一持有，classic 只做转发。

        不变式（#125 已落地）：
          ① 实际分钟数由 owner 的 ``getActualMinutes()`` 计算；
          ② 是否有进行中的 session 由 owner 的 ``getSnapshot()`` 判定；
          ③ 结束写库走 owner 的 ``completeSession``；
          ④ classic 层不得自行计算 elapsed。
        """
        code = _read(APP_JS)
        body = _function_body(_read(TIMER_INDEX), "handleTimerOutcome")
        self.assertTrue(body, "timer owner 必须实现 handleTimerOutcome")

        # ① 实际分钟数由 owner 计算
        self.assertIn("owner.getActualMinutes()", body)
        # ② session 状态由 owner 快照判定
        self.assertIn("owner.getSnapshot()", body)
        # ③ 写库走 owner 的 completeSession
        self.assertIn("owner.completeSession(", body)
        # classic 层不得自行计算 elapsed
        self.assertNotRegex(
            code,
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
// 以验证「主节拍至多一个 interval」。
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

// --- 1) 节拍唯一性（单一主节拍：一个 interval 驱动两个呈现面）-----------
out.live_intervals_after_boot = liveIntervals;
out.has_inline_before = owner.hasInlineTimer();
out.has_tick_before = owner.hasTick();
owner.startTick();
out.live_intervals_after_dock = liveIntervals;
out.has_tick_after = owner.hasTick();
// 幂等：再次启动不叠加 interval（内部先 clear）。
owner.startTick();
out.live_intervals_after_dock_restart = liveIntervals;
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
        """主节拍只创建一个存活 interval（一个 interval 驱动两个呈现面）。"""
        p = self.PROBE
        self.assertEqual(p["live_intervals_after_boot"], 0, p)
        self.assertFalse(p["has_tick_before"], p)
        self.assertEqual(p["live_intervals_after_dock"], 1, p)
        self.assertTrue(p["has_tick_after"], p)
        self.assertEqual(p["live_intervals_after_panel"], 1, p)

    def test_start_tick_is_idempotent(self):
        """重复启动主节拍不产生第二个 **存活** interval。"""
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
# #97：暂停累积（含零值 / 亚秒值）与唯一耗时口径
# ---------------------------------------------------------------------------
_PAUSE_PROBE = r"""
import { createTimerOwner } from './static/modules/timer/index.js';

globalThis.document = {
  getElementById: function () { return null; },
  querySelector: function () { return null; },
  querySelectorAll: function () { return []; },
  createElement: function () { return { style: {}, classList: { add() {}, remove() {} }, setAttribute() {}, appendChild() {} }; }
};

const out = { pausedSeconds: [] };
let pauseResponse = { paused_seconds: 0 };
const api = async function (url) {
  if (url === '/api/timer/start') {
    return { session_id: 5, task_id: 1, planned_minutes: 10, started_at: new Date(Date.now() - 120000).toISOString() };
  }
  if (url === '/api/timer/pause') {
    return { paused_seconds: pauseResponse.paused_seconds, started_at: new Date().toISOString() };
  }
  if (url === '/api/timer/resume') {
    return { started_at: new Date().toISOString() };
  }
  return { ok: true };
};

for (const value of [0, 0.4, 5, 60]) {
  const owner = createTimerOwner({ api, taskNameById: () => 'T', formatElapsed: (ms) => String(ms) });
  await owner.startSession({ taskId: 1, plannedMinutes: 10, taskName: 'T' });
  pauseResponse = { paused_seconds: value };
  await owner.pauseSession();
  const pausedSnap = owner.getSnapshot();
  // 暂停中：elapsed 口径必须 = 服务端 paused_seconds（零值不得被吞）
  const pausedMinutes = owner.getActualMinutes();
  await owner.resumeSession();
  // 恢复后：历史 paused_seconds 必须继续计入（不得回退到 0）
  const resumedMinutes = owner.getActualMinutes();
  out.pausedSeconds.push({
    value,
    pausedElapsedMs: pausedSnap.pausedElapsedMs,
    sessionPausedSeconds: pausedSnap.session.paused_seconds,
    pausedMinutes,
    resumedMinutes
  });
}
console.log('PROBE_JSON=' + JSON.stringify(out));
"""


class PauseAccumulationTests(unittest.TestCase):
    """#97：paused_seconds 的零值 / 亚秒值绝不被 falsy 吞掉。"""

    PROBE: dict = {}

    @classmethod
    def setUpClass(cls):
        cls.PROBE = _run_node(_PAUSE_PROBE)

    def test_zero_pause_is_not_swallowed(self):
        row = [r for r in self.PROBE["pausedSeconds"] if r["value"] == 0][0]
        self.assertEqual(row["pausedElapsedMs"], 0, row)
        self.assertEqual(row["sessionPausedSeconds"], 0, row)
        self.assertEqual(row["pausedMinutes"], 1, row)
        self.assertEqual(row["resumedMinutes"], 1, row)

    def test_sub_second_pause_is_kept_as_milliseconds(self):
        row = [r for r in self.PROBE["pausedSeconds"] if r["value"] == 0.4][0]
        self.assertEqual(row["pausedElapsedMs"], 400, row)
        self.assertEqual(row["pausedMinutes"], 1, row)
        self.assertEqual(row["resumedMinutes"], 1, row)

    def test_resumed_elapsed_never_goes_backwards(self):
        for row in self.PROBE["pausedSeconds"]:
            self.assertGreaterEqual(
                row["resumedMinutes"], row["pausedMinutes"],
                "resume 后耗时不得回退：" + repr(row),
            )
            self.assertGreaterEqual(
                row["pausedMinutes"], 1, "耗时下限必须为 1 分钟：" + repr(row)
            )


# ---------------------------------------------------------------------------
# #97：暂停累积（含零值 / 亚秒值）与唯一耗时口径
# ---------------------------------------------------------------------------
_PAUSE_PROBE = r"""
import { createTimerOwner } from './static/modules/timer/index.js';

globalThis.document = {
  getElementById: function () { return null; },
  querySelector: function () { return null; },
  querySelectorAll: function () { return []; },
  createElement: function () { return { style: {}, classList: { add() {}, remove() {} }, setAttribute() {}, appendChild() {} }; }
};

const out = { pausedSeconds: [] };
let pauseResponse = { paused_seconds: 0 };
const api = async function (url) {
  if (url === '/api/timer/start') {
    return { session_id: 5, task_id: 1, planned_minutes: 10, started_at: new Date(Date.now() - 120000).toISOString() };
  }
  if (url === '/api/timer/pause') {
    return { paused_seconds: pauseResponse.paused_seconds, started_at: new Date().toISOString() };
  }
  if (url === '/api/timer/resume') {
    return { started_at: new Date().toISOString() };
  }
  return { ok: true };
};

for (const value of [0, 0.4, 5, 60]) {
  const owner = createTimerOwner({ api, taskNameById: () => 'T', formatElapsed: (ms) => String(ms) });
  await owner.startSession({ taskId: 1, plannedMinutes: 10, taskName: 'T' });
  pauseResponse = { paused_seconds: value };
  await owner.pauseSession();
  const pausedSnap = owner.getSnapshot();
  // 暂停中：elapsed 口径必须 = 服务端 paused_seconds（零值不得被吞）
  const pausedMinutes = owner.getActualMinutes();
  await owner.resumeSession();
  // 恢复后：历史 paused_seconds 必须继续计入（不得回退到 0）
  const resumedMinutes = owner.getActualMinutes();
  out.pausedSeconds.push({
    value,
    pausedElapsedMs: pausedSnap.pausedElapsedMs,
    sessionPausedSeconds: pausedSnap.session.paused_seconds,
    pausedMinutes,
    resumedMinutes
  });
}
console.log('PROBE_JSON=' + JSON.stringify(out));
"""


class PauseAccumulationTests(unittest.TestCase):
    """#97：paused_seconds 的零值 / 亚秒值绝不被 falsy 吞掉。"""

    PROBE: dict = {}

    @classmethod
    def setUpClass(cls):
        cls.PROBE = _run_node(_PAUSE_PROBE)

    def test_zero_pause_is_not_swallowed(self):
        row = [r for r in self.PROBE["pausedSeconds"] if r["value"] == 0][0]
        self.assertEqual(row["pausedElapsedMs"], 0, row)
        self.assertEqual(row["sessionPausedSeconds"], 0, row)
        self.assertEqual(row["pausedMinutes"], 1, row)
        self.assertEqual(row["resumedMinutes"], 1, row)

    def test_sub_second_pause_is_kept_as_milliseconds(self):
        row = [r for r in self.PROBE["pausedSeconds"] if r["value"] == 0.4][0]
        self.assertEqual(row["pausedElapsedMs"], 400, row)
        self.assertEqual(row["pausedMinutes"], 1, row)
        self.assertEqual(row["resumedMinutes"], 1, row)

    def test_resumed_elapsed_never_goes_backwards(self):
        for row in self.PROBE["pausedSeconds"]:
            self.assertGreaterEqual(
                row["resumedMinutes"], row["pausedMinutes"],
                "resume 后耗时不得回退：" + repr(row),
            )
            self.assertGreaterEqual(
                row["pausedMinutes"], 1, "耗时下限必须为 1 分钟：" + repr(row)
            )


# ---------------------------------------------------------------------------
# #97：同一时刻只允许一个可见的活动 session（跨任务阻断）
# ---------------------------------------------------------------------------
_SYNTH_TIMER_SCHEMA = """
CREATE TABLE tasks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  category TEXT DEFAULT 'study',
  estimated_time INTEGER DEFAULT 30
);
CREATE TABLE timer_sessions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id INTEGER NOT NULL,
  started_at TEXT NOT NULL,
  planned_minutes INTEGER DEFAULT 30,
  paused_seconds INTEGER DEFAULT 0,
  status TEXT DEFAULT 'running',
  ended_at TEXT,
  actual_minutes INTEGER,
  result TEXT,
  reason TEXT
);
"""


class SingleActiveSessionTests(unittest.TestCase):
    """#97：跨任务启动必须被阻断并给出明确错误（策略：阻断）。"""

    def setUp(self):
        import sqlite3
        import tempfile
        from pathlib import Path

        from flask import Flask

        from server.blueprints.timer_bp import timer_bp

        self._tmp = tempfile.TemporaryDirectory(
            prefix="lt_timer_97_", ignore_cleanup_errors=True
        )
        self.db_path = Path(self._tmp.name) / "synthetic.sqlite3"
        with sqlite3.connect(self.db_path) as db:
            db.executescript(_SYNTH_TIMER_SCHEMA)
            db.execute("INSERT INTO tasks (id, name) VALUES (1, 'A')")
            db.execute("INSERT INTO tasks (id, name) VALUES (2, 'B')")
            db.commit()
        app = Flask(__name__)
        app.config["_db_path"] = str(self.db_path)
        app.register_blueprint(timer_bp)
        self.client = app.test_client()

    def tearDown(self):
        self._tmp.cleanup()

    def _start(self, task_id):
        return self.client.post("/api/timer/start", json={"task_id": task_id, "planned_minutes": 30})

    def _active(self):
        return self.client.get("/api/timer/active").get_json()

    def test_second_task_is_blocked_while_one_session_is_active(self):
        self.assertEqual(self._start(1).status_code, 200)
        blocked = self._start(2)
        self.assertEqual(blocked.status_code, 400, blocked.get_json())
        self.assertEqual(
            blocked.get_json()["error"],
            "已有进行中的计时任务，请先结束",
            blocked.get_json(),
        )
        active = self._active()
        self.assertEqual(active["task_id"], 1, active)

    def test_same_task_reentry_keeps_the_existing_message(self):
        self.assertEqual(self._start(1).status_code, 200)
        again = self._start(1)
        self.assertEqual(again.status_code, 400, again.get_json())
        self.assertEqual(again.get_json()["error"], "该任务已有进行中的计时")

    def test_paused_session_also_blocks_another_task(self):
        self.assertEqual(self._start(1).status_code, 200)
        self.assertEqual(self.client.post("/api/timer/pause").status_code, 200)
        before = self._active()
        blocked = self._start(2)
        self.assertEqual(blocked.status_code, 400, blocked.get_json())
        self.assertEqual(blocked.get_json()["error"], "已有进行中的计时任务，请先结束")
        # 原会话必须原样保留：同一身份、仍为暂停态，未被暂停/结束/隐藏。
        after = self._active()
        self.assertEqual(after["id"], before["id"], after)
        self.assertEqual(after["task_id"], 1, after)
        self.assertEqual(after["status"], "paused", after)
        self.assertTrue(after["is_paused"], after)

    def test_after_completion_another_task_can_start(self):
        started = self._start(1).get_json()
        done = self.client.post(
            "/api/timer/complete",
            json={"session_id": started["session_id"], "actual_minutes": 1, "result": "completed"},
        )
        self.assertEqual(done.status_code, 200, done.get_json())
        self.assertEqual(self._start(2).status_code, 200)


# ---------------------------------------------------------------------------
# #97：legacy Flask 入口（server/backend_api.py）也必须是同一口径
# ---------------------------------------------------------------------------
class LegacyFlaskEntrySingleActiveSessionTests(unittest.TestCase):
    """#97：真实启动 legacy 入口，跨任务（running / paused）必须阻断。

    使用 ``tests/characterize/sandbox_env`` 的合成根：源码拷贝 + 合成
    SQLite + 随机端口，真实运行 ``python -I server/backend_api.py``，
    经真实 HTTP 断言。绝不读写生产 DB / notes / config。
    """

    @classmethod
    def setUpClass(cls):
        import sys
        import tempfile

        from pathlib import Path

        here = str(Path(__file__).resolve().parent)
        if here not in sys.path:
            sys.path.insert(0, here)
        import sandbox_env

        cls._sandbox = sandbox_env
        cls._tmp = tempfile.TemporaryDirectory(
            prefix="lt_timer_97_legacy_", ignore_cleanup_errors=True
        )
        cls.port = sandbox_env.available_port()
        cls.root = sandbox_env.materialize(Path(cls._tmp.name) / "sandbox", cls.port)
        sandbox_env.seed(cls.root)
        cls._server_cm = sandbox_env.server(cls.root, "legacy", cls.port)
        cls.base = cls._server_cm.__enter__()

    @classmethod
    def tearDownClass(cls):
        try:
            cls._server_cm.__exit__(None, None, None)
        finally:
            cls._tmp.cleanup()

    # -- real HTTP helpers ---------------------------------------------------
    def _request(self, method, path, payload=None):
        import json as _json
        import urllib.error
        import urllib.request

        body = None
        if payload is not None:
            body = _json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.base + path, data=body, method=method
        )
        if body is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, _json.loads(resp.read().decode("utf-8") or "null")
        except urllib.error.HTTPError as exc:
            return exc.code, _json.loads(exc.read().decode("utf-8") or "null")

    def _start(self, task_id):
        return self._request("POST", "/api/timer/start", {"task_id": task_id, "planned_minutes": 30})

    def _active(self):
        return self._request("GET", "/api/timer/active")[1]

    def _complete_active(self):
        active = self._active()
        if active:
            self._request(
                "POST",
                "/api/timer/complete",
                {"session_id": active["id"], "actual_minutes": 1, "result": "abandoned"},
            )

    def setUp(self):
        self._complete_active()

    def test_running_session_blocks_another_task(self):
        self.assertEqual(self._start(1)[0], 200)
        before = self._active()
        status, body = self._start(2)
        self.assertEqual(status, 400, body)
        self.assertEqual(body["error"], "已有进行中的计时任务，请先结束")
        after = self._active()
        self.assertEqual(after["id"], before["id"], after)
        self.assertEqual(after["task_id"], 1, after)
        self.assertEqual(after["status"], "running", after)

    def test_paused_session_blocks_another_task_and_is_preserved(self):
        self.assertEqual(self._start(1)[0], 200)
        self.assertEqual(self._request("POST", "/api/timer/pause")[0], 200)
        before = self._active()
        self.assertEqual(before["status"], "paused", before)
        status, body = self._start(2)
        self.assertEqual(status, 400, body)
        self.assertEqual(body["error"], "已有进行中的计时任务，请先结束")
        after = self._active()
        self.assertEqual(after["id"], before["id"], after)
        self.assertEqual(after["task_id"], 1, after)
        self.assertEqual(after["status"], "paused", after)
        self.assertTrue(after["is_paused"], after)

    def test_after_completion_another_task_can_start(self):
        started = self._start(1)
        self.assertEqual(started[0], 200, started[1])
        self.assertEqual(
            self._request(
                "POST",
                "/api/timer/complete",
                {"session_id": started[1]["session_id"], "actual_minutes": 1, "result": "completed"},
            )[0],
            200,
        )
        self.assertEqual(self._start(2)[0], 200)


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
        body = _function_body(_read(TIMER_INDEX), "handleTimerOutcome")
        self.assertTrue(body, "timer owner 必须实现 handleTimerOutcome 编排")
        complete_at = body.index("owner.completeSession(")
        feedback_at = body.index("submitTaskFeedbackEvent(")
        self.assertLess(
            complete_at,
            feedback_at,
            "必须先结束计时会话，再写结果反馈",
        )

    def test_b5_completed_outcome_writes_the_finish_on_time_event(self):
        """B-5⑤：顺利完成 → 写 ``finish_on_time``（含实际/计划分钟）。"""
        body = _function_body(_read(TIMER_INDEX), "handleTimerOutcome")
        self.assertIn("event_type: 'finish_on_time'", body)
        self.assertIn("planned_minutes: planned", body)
        self.assertIn("actual_minutes: actualMinutes", body)
        self.assertIn("completion_status: 'completed'", body)

    def test_b5_non_completed_outcome_writes_no_finish_event(self):
        """B-5⑥：非顺利完成（超时/中断）**绝不** 写 ``finish_on_time``。"""
        body = _function_body(_read(TIMER_INDEX), "handleTimerOutcome")
        # 写反馈的分支必须被「outcome === 'completed'」严格包住。
        self.assertIn("if (outcome === 'completed') {", body)
        # 整段编排里只允许一处 finish_on_time 反馈写入点（另两处是任务状态
        # 更新端点 /api/tasks/<id>/complete 与 /move-to-discard）。
        self.assertEqual(
            1,
            body.count("event_type: 'finish_on_time'"),
            "结束编排里只允许一处 finish_on_time 反馈写入点",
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
