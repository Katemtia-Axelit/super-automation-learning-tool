"""Static-only frontend contract tests for the **retired** multi-draw feature.

AR03-FE-2（#108）历史
--------------------
连抽（multi-draw）在本仓库**从未是可用的功能**：HTML 里没有入口/数量选择器/
结果区，后端没有 ``/api/gacha/multi-draw`` 端点，owner 侧的实现调用的正是那个
不存在的端点。FE-2 把这份不可达实现一并删除。

因此本文件由「期望连抽 DOM 存在」改为**退役断言**：连抽入口不得重新出现，
单抽链不受影响。这比删文件更强 —— 它让「悄悄把连抽接回来」变成红灯。

Static-only contract does not constitute browser E2E.
"""
import json
import re
import unittest
from pathlib import Path

# AR03-FE-0（批次 4）：原此处硬编码本机绝对路径
#   `Path(r'D:\Axelit\.工作\trae\超级自动化学习工具')`
# ⇒ CI（ubuntu runner）上直接不可移植。改为按本文件位置推导仓库根，
#   与同目录其它特征测试（`Path(__file__).resolve().parents[2]`）一致。
PROJECT_ROOT = Path(__file__).resolve().parents[2]


#: 连抽功能的全部标识符。任何一个重新出现在产品源码里都意味着「退役被撤销」。
RETIRED_MULTI_DRAW_TOKENS = (
    "drawGachaMulti",
    "activateMultiCard",
    "renderMultiResults",
    "gachaMultiBtn",
    "gachaMultiCount",
    "gachaMultiResult",
    "gachaMultiSummary",
    "/api/gacha/multi-draw",
)


class FrontendMultiDrawRetirementTests(unittest.TestCase):
    """连抽已退役：入口、实现、端点均不得重新出现。"""

    @staticmethod
    def _strip_comments(text: str) -> str:
        """去掉 // 与 /* */ 注释：退役断言只看**可执行代码**，不看说明文字。

        为什么要剥注释：退役说明本身需要点名那些标识符（例如「连抽已退役
        （drawGachaMulti 已删除）」）。若不剥注释，正当的墓志铭会让断言转红。
        """
        text = re.sub(r"/\*[\s\S]*?\*/", "", text)
        return re.sub(r"(?m)^[ \t]*//[^\n]*$", "", text)

    def _read(self, *parts):
        return self._strip_comments(
            (PROJECT_ROOT / "static" / "app.js").read_text(encoding="utf-8")
        )

    def _read_owner(self):
        """AR03-G14：抽卡单一实现（ESM owner）。"""
        return self._strip_comments(
            (PROJECT_ROOT / "static" / "modules" / "gacha" / "index.js").read_text(
                encoding="utf-8"
            )
        )

    def _read_renderer(self):
        """FE-2：卡面渲染器（唯一实现）。"""
        return self._strip_comments(
            (PROJECT_ROOT / "static" / "modules" / "gacha" / "card-renderer.js").read_text(
                encoding="utf-8"
            )
        )

    def _read_drawn_cache(self):
        """#124：multiDrawResults 的唯一权威 = free-card 的 createDrawnTaskCache。"""
        return self._strip_comments(
            (PROJECT_ROOT / "static" / "modules" / "free-card" / "index.js").read_text(
                encoding="utf-8"
            )
        )

    def _read_html(self, *parts):
        return (PROJECT_ROOT / "src" / "index.html").read_text(encoding="utf-8")

    def _read_app_entry(self):
        return self._strip_comments(
            (PROJECT_ROOT / "static" / "app.entry.js").read_text(encoding="utf-8")
        )

    # ------------------------------------------------------------------
    # 退役：不得重新出现
    # ------------------------------------------------------------------
    def test_owner_no_longer_implements_multi_draw(self):
        """owner 不得再有连抽实现（它们调用不存在的端点与 DOM）。"""
        owner = self._read_owner()
        for token in ("drawGachaMulti", "activateMultiCard"):
            self.assertNotIn(
                token,
                owner,
                "连抽已退役，owner 不得重新引入 " + token,
            )

    def test_no_multi_draw_endpoint_anywhere_in_frontend(self):
        """前端任何文件都不得调用 /api/gacha/multi-draw。"""
        for name in ("app.js", "app.entry.js"):
            text = self._strip_comments(
                (PROJECT_ROOT / "static" / name).read_text(encoding="utf-8")
            )
            self.assertNotIn("/api/gacha/multi-draw", text, name + " 不得调用连抽端点")
        self.assertNotIn("/api/gacha/multi-draw", self._read_owner())
        self.assertNotIn("/api/gacha/multi-draw", self._read_renderer())

    def test_html_has_no_multi_draw_controls(self):
        """HTML 不得出现连抽入口 / 数量选择器 / 结果区 / 汇总区。

        迁移前的失败断言要求这些节点**存在**；它们从未存在过，因此改为
        反向断言：一旦被悄悄加回来（例如为了复活连抽），本用例转红。
        """
        html = self._read_html()
        for token in ("gachaMultiBtn", "gachaMultiCount", "gachaMultiResult",
                      "gachaMultiSummary"):
            self.assertNotIn(
                token,
                html,
                "连抽已退役，index.html 不得出现 " + token,
            )

    def test_renderer_has_no_multi_result_list(self):
        """卡面渲染器只渲染单张卡，不得重新引入多结果列表。"""
        renderer = self._read_renderer()
        self.assertNotIn("renderMultiResults", renderer)

    def test_app_entry_does_not_wire_multi_draw(self):
        """装配根不得为连抽接线（无入口名、无注入）。"""
        entry = self._read_app_entry()
        for token in RETIRED_MULTI_DRAW_TOKENS:
            self.assertNotIn(token, entry, "app.entry.js 不得接线连抽：" + token)

    def test_classic_layer_has_no_multi_draw_implementation(self):
        """classic app.js 与 app.entry.js 不得有连抽实现；空缓存归 owner。"""
        for name in ("app.js", "app.entry.js"):
            js = self._strip_comments(
                (PROJECT_ROOT / "static" / name).read_text(encoding="utf-8")
            )
            for token in ("drawGachaMulti", "activateMultiCard", "renderMultiResults",
                          "/api/gacha/multi-draw"):
                self.assertNotIn(token, js, "static/%s 不得有连抽实现：" % name + token)
        # `multiDrawResults` 仍被 findDrawnTask / startTask 当作只读回退路径引用。
        # 退役后**只允许写空**：唯一权威是 free-card owner 的 createDrawnTaskCache
        # （`var multi = [];` + 窄 setter 的 `Array.isArray(list) ? list : []`；
        # app.entry.js 的 _setMultiDrawResults 只转发到 drawnCache.setMulti）。
        cache = self._read_drawn_cache()
        self.assertIn("var multi = [];", cache)
        self.assertIn(
            "setMulti: function (list) { multi = Array.isArray(list) ? list : []; }",
            cache,
        )
        assignments = [a.strip() for a in re.findall(r"\bmulti\s*=(?!=)([^;]*);", cache)]
        self.assertEqual(
            ["[]", "Array.isArray(list) ? list : []"],
            assignments,
            "multiDrawResults 只允许被写空（退役后不得写入真实抽卡结果）",
        )

    # ------------------------------------------------------------------
    # 单抽主链不受影响
    # ------------------------------------------------------------------
    def test_single_draw_chain_still_owns_the_endpoints(self):
        """单抽 / 关怀抽的端点在 owner 内唯一存在。"""
        owner = self._read_owner()
        for endpoint in ("/api/gacha/draw", "/api/gacha/care-draw"):
            self.assertEqual(
                1,
                owner.count("'" + endpoint + "'"),
                "端点 %s 必须在 owner 内唯一出现" % endpoint,
            )

    def test_gacha_button_is_bound_exactly_once(self):
        """全前端 `#gachaBtn` 的 addEventListener 调用恰好 1 处（FE-2 契约 A）。"""
        hits = []
        for path in (PROJECT_ROOT / "static").rglob("*.js"):
            text = path.read_text(encoding="utf-8", errors="replace")
            for m in re.finditer(
                r"getElementById\(\s*['\"]gachaBtn['\"]\s*\)[\s\S]{0,120}?addEventListener",
                text,
            ):
                hits.append(str(path.relative_to(PROJECT_ROOT)) + ":" + str(
                    text[: m.start()].count("\n") + 1
                ))
        self.assertEqual(
            1,
            len(hits),
            "`#gachaBtn` 必须恰好绑定一次，实际命中：" + json.dumps(hits, ensure_ascii=False),
        )

    # ------------------------------------------------------------------
    # XSS / 转义（与连抽无关，属既有安全合同）
    # ------------------------------------------------------------------
    def test_uses_escape_html_for_user_text(self):
        """Must use escapeHtml for task names/tags, not raw innerHTML."""
        js = self._read()
        self.assertIn("escapeHtml", js,
            "escapeHtml function must exist for safe text rendering")

    def test_renderer_escapes_task_name_and_card_type(self):
        """卡面渲染器必须转义任务名与卡类型标注。"""
        renderer = self._read_renderer()
        self.assertIn("escapeHtml(task.name)", renderer)
        self.assertIn("escapeHtml(cardType)", renderer)

    def test_no_unsanitized_task_name_in_innerHTML(self):
        """Task names from API must not be spliced into unsanitized innerHTML."""
        js = self._read()
        # Parse JS to find innerHTML assignments with task.name
        # Pattern: element.innerHTML = ... something .name ...
        # This is a heuristic check
        unsafe_pattern = r'innerHTML\s*=\s*["\'].*?(\\{name\\}|" \+ .*? \+ "|\\.name)'
        matches = list(re.finditer(unsafe_pattern, js))
        # We expect safe patterns like: escapeHtml(task.name)
        # or: div.textContent = task.name
        # If unsafe innerHTML with .name is found, flag it
        for m in matches:
            context = js[max(0, m.start()-50):m.end()+50]
            # Check if escapeHtml is used
            if "escapeHtml" not in context:
                self.fail(f"Potential unsafe innerHTML with task name: {context[:100]}")


# ---------------------------------------------------------------------------
# B-3 / B-11（方向文档 §5.2）：抽卡主链路 + 换卡链运行时 DOM 可达
# ---------------------------------------------------------------------------
class GachaMainChainContractTests(unittest.TestCase):
    """B-3：抽卡主链路（抽卡 → 渲染 → 换卡 → 关怀抽卡 → 弃牌 → 恢复）。

    为什么用 **源码级** 断言
    ----------------------
    多抽功能（``gachaMultiBtn`` / ``renderMultiResults``）在 main 上 **从未
    实现** ⇒ 那些 DOM 断言必然为红，且它们属 FE-2 之后的功能建设范围。
    本批（AR03-FE-0）只补「**当前真实存在** 的主链路环节」的断言 ——
    即便功能未实现，也必须能指出「主链路的哪一段缺了」。

    B-11：换卡链的运行时 DOM（``replaceReasonBar`` / ``rr_allow_repeat`` /
    ``rr_hide_today`` / ``doReplace``）**由运行时生成** ⇒ 断言的是
    **生成点**（owner 源码），而不是静态 HTML（否则会误报 N-11）。
    """

    def _owner(self) -> str:
        return (PROJECT_ROOT / "static" / "modules" / "gacha" / "index.js").read_text(
            encoding="utf-8"
        )

    def _lifecycle(self) -> str:
        return (
            PROJECT_ROOT / "static" / "modules" / "tasks" / "lifecycle.js"
        ).read_text(encoding="utf-8")

    # --- B-11：换卡链运行时 DOM 生成点 ---------------------------------

    def test_b11_replace_reason_bar_is_generated_at_runtime(self):
        """B-11：``replaceReasonBar`` 由 **运行时** 生成（不是静态 HTML）。"""
        owner = self._owner()
        self.assertIn(
            "replaceReasonBar",
            owner,
            "换卡理由栏必须由 gacha owner 在运行时生成",
        )
        # 生成点必须伴随「创建元素 + 设 id」的完整形态。
        self.assertRegex(
            owner,
            r"createElement\(\s*['\"]div['\"]\s*\)[\s\S]{0,200}?\.id\s*=\s*['\"]replaceReasonBar['\"]",
            "换卡理由栏必须在运行时被创建并赋 id",
        )

    def test_b11_replace_toggles_and_submit_entry_are_generated(self):
        """B-11：``rr_allow_repeat`` / ``rr_hide_today`` / ``doReplace`` 入口
        由运行时生成的表单提供。"""
        owner = self._owner()
        for token in ("rr_allow_repeat", "rr_hide_today", "doReplace()"):
            self.assertIn(
                token,
                owner,
                "换卡链运行时 DOM 缺少：" + token,
            )
        # 「我今天内不想再看到这张卡」开关每次打开必须默认不勾选。
        self.assertRegex(
            owner,
            r"hideEl\s*\.\s*checked\s*=\s*false",
            "rr_hide_today 每次打开必须默认不勾选（不得替用户选择）",
        )

    def test_b11_replace_reason_has_no_default_selection(self):
        """B-11：换卡理由 **没有** 默认选中项（必须用户显式选择）。"""
        owner = self._owner()
        # 表单里只有 radio 的创建，不得有 radio 的 `checked` 预置。
        form_block = owner[
            owner.index("bar.innerHTML =") : owner.index("async function doReplace")
        ]
        form_html = form_block[: form_block.index("';")]
        self.assertIn('name="reason"', form_html)
        self.assertNotIn(
            "checked",
            form_html,
            "换卡理由表单不得预置任何 checked（必须用户显式选择）",
        )

    # --- B-3：主链路各环节的端点存在性 ---------------------------------

    def test_b3_draw_replace_and_care_endpoints_exist_in_owner(self):
        """B-3：抽卡 / 换卡 / 关怀抽卡三个端点在 owner 内 **唯一** 出现。"""
        owner = self._owner()
        for endpoint in (
            "/api/gacha/draw",
            "/api/gacha/replace",
            "/api/gacha/care-draw",
        ):
            self.assertEqual(
                1,
                owner.count("'" + endpoint + "'"),
                "端点 %s 必须在 owner 内唯一出现（不得有第二处调用点）" % endpoint,
            )

    def test_b3_discard_and_restore_endpoints_exist_in_lifecycle_owner(self):
        """B-3：弃牌与恢复两段的端点在 lifecycle owner 内。"""
        lifecycle = self._lifecycle()
        self.assertIn(
            "/move-to-discard",
            lifecycle,
            "弃牌段必须调 move-to-discard 端点",
        )
        self.assertIn(
            "/api/discard-pile/",
            lifecycle,
            "恢复段必须调 discard-pile restore 端点",
        )

    def test_b3_main_chain_stages_are_owned_by_their_owners(self):
        """B-3：主链路各阶段各有 **唯一** 事实源，不得双份实现。"""
        owner = self._owner()
        lifecycle = self._lifecycle()
        # 换卡链状态只由 gacha owner 持有。
        self.assertEqual(
            1,
            owner.count("var state = ") + owner.count("var state="),
            "gacha owner 必须只有一个状态容器",
        )
        # 弃牌 / 恢复由 lifecycle owner 持有。
        for name in ("moveToDiscard", "restoreFromDiscard", "loadDiscardPileList"):
            self.assertIn(
                name + ": " + name,
                lifecycle,
                "lifecycle owner 必须导出弃牌链方法：" + name,
            )


if __name__ == "__main__":
    unittest.main()
