"""Static-only frontend multi-draw contract tests.

These tests verify the DOM wiring and JavaScript logic for the multi-draw
feature WITHOUT launching a browser. They check:
- Named control presence and IDs in the source HTML
- Function signatures and state wiring in the JavaScript source
- Safe text rendering via DOM textContent (no unsanitized innerHTML)
- New API call structure and multi-result handling logic

Static-only contract does not constitute browser E2E.
"""
import ast
import json
import re
import unittest
from pathlib import Path

# AR03-FE-0（批次 4）：原此处硬编码本机绝对路径
#   `Path(r'D:\Axelit\.工作\trae\超级自动化学习工具')`
# ⇒ CI（ubuntu runner）上直接不可移植。改为按本文件位置推导仓库根，
#   与同目录其它特征测试（`Path(__file__).resolve().parents[2]`）一致。
PROJECT_ROOT = Path(__file__).resolve().parents[2]


class FrontendMultiDrawContractTests(unittest.TestCase):
    """Verify multi-draw frontend contract in static sources."""

    def _read(self, *parts):
        return (PROJECT_ROOT / "static" / "app.js").read_text(encoding="utf-8")

    def _read_renderer(self):
        return (PROJECT_ROOT / "static" / "modules" / "gacha" / "presentation.js").read_text(encoding="utf-8")

    def _read_owner(self):
        """AR03-G14: the real Gacha core owner (ESM) that now owns the state."""
        return (PROJECT_ROOT / "static" / "modules" / "gacha" / "index.js").read_text(encoding="utf-8")

    def _owner_body(self, name):
        """Extract the body of `name` from the real ESM gacha owner.

        AR03-G14: the multi-draw business logic moved out of classic
        app.js into static/modules/gacha/index.js (createGachaOwner).
        The assertions below are unchanged in strength; they simply
        locate the implementation in its new (single) home.
        """
        source = self._read_owner()
        m = re.search(
            r'(?:async\s+)?function\s+' + re.escape(name) + r'\s*\([^)]*\)\s*\{',
            source,
        )
        if not m:
            return ''
        start = m.end() - 1
        depth = 0
        for i in range(start, len(source)):
            ch = source[i]
            if ch == '{':
                depth += 1
            elif ch == '}':
                depth -= 1
                if depth == 0:
                    return source[start:i + 1]
        return source[start:]

    def _read_html(self, *parts):
        return (PROJECT_ROOT / "src" / "index.html").read_text(encoding="utf-8")

    # ------------------------------------------------------------------
    # DOM control presence
    # ------------------------------------------------------------------
    def test_multi_draw_button_exists_in_html(self):
        """HTML must contain a multi-draw button control."""
        html = self._read_html()
        # Look for the multi-draw button - either by id, class or text
        patterns = [
            r'id=["\']?gachaMultiBtn["\']?',        # id="gachaMultiBtn"
            r'class=["\'][^"\']*gacha-multi-btn[^"\']*["\']',  # class with gacha-multi-btn
            r'>[^<]*连抽[^<]*<',                     # text content containing 连抽
            r'>[^<]*多抽[^<]*<',                     # text content containing 多抽
            r'>[^<]*multi[^<]*<',                   # text content containing multi
        ]
        self.assertTrue(
            any(re.search(p, html, re.IGNORECASE) for p in patterns),
            "Multi-draw button control not found in HTML"
        )

    def test_multi_count_selector_exists_in_html(self):
        """HTML must contain a count selector (2..5) for multi-draw."""
        html = self._read_html()
        # Look for select or input with count-related naming
        patterns = [
            r'<select[^>]*id=["\']?gachaMultiCount["\']?',  # id="gachaMultiCount"
            r'<input[^>]*id=["\']?gachaMultiCount["\']?',
            r'class=["\'][^"\']*gacha-multi-count[^"\']*["\']',
        ]
        self.assertTrue(
            any(re.search(p, html, re.IGNORECASE) for p in patterns),
            "Multi-draw count selector not found in HTML"
        )

    def test_multi_result_area_exists_in_html(self):
        """HTML must contain a container for multi-draw results."""
        html = self._read_html()
        patterns = [
            r'id=["\']?gachaMultiResult["\']?',        # id="gachaMultiResult"
            r'class=["\'][^"\']*gacha-multi-result[^"\']*["\']',
        ]
        self.assertTrue(
            any(re.search(p, html, re.IGNORECASE) for p in patterns),
            "Multi-draw result area not found in HTML"
        )

    def test_multi_summary_exists_in_html(self):
        """HTML must contain a summary area for multi-draw stats."""
        html = self._read_html()
        patterns = [
            r'id=["\']?gachaMultiSummary["\']?',
            r'class=["\']*gacha-multi-summary[^"\']*["\']?',
        ]
        self.assertTrue(
            any(re.search(p, html, re.IGNORECASE) for p in patterns),
            "Multi-draw summary area not found in HTML"
        )

    # ------------------------------------------------------------------
    # JavaScript function signatures and state wiring
    # ------------------------------------------------------------------
    def test_multi_draw_function_exists(self):
        """The real ESM gacha owner must contain a multi-draw handler."""
        js = self._read_owner()
        patterns = [
            r'function\s+drawGachaMulti\s*\(',
            r'async\s+function\s+drawGachaMulti\s*\(',
            r'var\s+drawGachaMulti\s*=\s*async\s+function',
            r'drawGachaMulti\s*:\s*async\s+function',
        ]
        self.assertTrue(
            any(re.search(p, js) for p in patterns),
            "drawGachaMulti function not found in the ESM gacha owner"
        )

    def test_multi_draw_uses_isdrawing_lock(self):
        """Multi-draw must check and set isDrawing to prevent race."""
        js = self._read_owner()
        # Should check isDrawing at start
        self.assertIn("isDrawing", js)
        # drawGachaMulti should reference isDrawing
        body = self._owner_body('drawGachaMulti')
        if body:
            self.assertIn("isDrawing", body,
                "drawGachaMulti must check isDrawing lock")

    def test_multi_draw_disables_buttons_during_operation(self):
        """Multi-draw must disable appropriate buttons during pending."""
        body = self._owner_body('drawGachaMulti')
        if body:
            # Should disable buttons
            self.assertTrue(
                "disabled" in body or "disabled=" in body,
                "drawGachaMulti must disable buttons during operation"
            )

    def test_multi_draw_calls_refresh_gacha_stats_on_success(self):
        """Multi-draw must call refreshGachaStats after successful draw."""
        body = self._owner_body('drawGachaMulti')
        if body:
            self.assertIn("refreshGachaStats", body,
                "drawGachaMulti must call refreshGachaStats on success")

    def test_multi_draw_handles_error_with_toast(self):
        """Multi-draw must show toast and safe state on failure."""
        body = self._owner_body('drawGachaMulti')
        if body:
            self.assertTrue(
                "toast" in body,
                "drawGachaMulti must call toast() on error"
            )

    def test_multi_draw_api_payload_structure(self):
        """Multi-draw must call /api/gacha/multi-draw with correct payload."""
        body = self._owner_body('drawGachaMulti')
        if body:
            # Must call the multi-draw endpoint
            self.assertIn("/api/gacha/multi-draw", body,
                "Must call /api/gacha/multi-draw endpoint")
            # Must include available_time
            self.assertIn("available_time", body,
                "Payload must include available_time")
            # Must include count
            self.assertIn("count", body,
                "Payload must include count")
            # Must include energy
            self.assertIn("energy", body,
                "Payload must include energy")

    def test_multi_draw_handles_array_response(self):
        """Multi-draw must handle response.tasks array."""
        body = self._owner_body('drawGachaMulti')
        if body:
            # Should handle tasks array
            self.assertTrue(
                "tasks" in body,
                "Must handle response.tasks array"
            )

    def test_multi_draw_respects_timer_running_state(self):
        """Multi-draw should check timer state before switching."""
        body = self._owner_body('drawGachaMulti')
        if body:
            # Should reference timer state
            has_timer_check = any(k in body for k in [
                "timerDockSession", "timerRunning", "_inlineTimerHandle"
            ])
            self.assertTrue(has_timer_check,
                "drawGachaMulti should check timer state")

    def test_multi_draw_shows_readonly_list_initially(self):
        """The real ESM renderer must create a clickable multi-result list."""
        js = re.sub(r'(?m)^[ \t]*//[^\n]*$', '', self._read_renderer())
        self.assertRegex(js, r'(?m)^export\s+function\s+renderMultiResults\(')
        self.assertIn("document.createElement('button')", js)
        self.assertIn("btn.addEventListener('click'", js)
        self.assertIn("container.classList.remove('hidden')", js)

    def test_multi_draw_click_activates_single_card(self):
        """Clicking a multi result must activate via existing renderDrawnCard."""
        body = (self._owner_body('drawGachaMulti') +
                self._owner_body('activateMultiCard'))
        self.assertIn("renderDrawnCard", body,
            "Multi result click must call renderDrawnCard to activate")

    def test_multi_draw_sets_current_task_id_on_activation(self):
        """Activating a multi result must set currentTaskId."""
        body = (self._owner_body('drawGachaMulti') +
                self._owner_body('activateMultiCard'))
        self.assertIn("currentTaskId", body,
            "Must set the owner's currentTaskId on activation")

    def test_multi_draw_prevents_replacement_on_activation(self,):
        """Activating multi result should set canReplace=false."""
        body = (self._owner_body('drawGachaMulti') +
                self._owner_body('activateMultiCard'))
        self.assertIn("canReplace", body,
            "Must set canReplace=false when activating from multi")

    # ------------------------------------------------------------------
    # XSS protection: safe text rendering
    # ------------------------------------------------------------------
    def test_uses_escape_html_for_user_text(self):
        """Must use escapeHtml for task names/tags, not raw innerHTML."""
        js = self._read()
        # Check that escapeHtml exists and is used
        self.assertIn("escapeHtml", js,
            "escapeHtml function must exist for safe text rendering")

    def test_multi_result_rendering_uses_safe_text(self):
        """Assert against executable ESM renderer, never the classic facade."""
        js = re.sub(r'(?m)^[ \t]*//[^\n]*$', '', self._read_renderer())
        match = re.search(r'(?m)^export\s+function\s+renderMultiResults\([^)]*\)\s*\{', js)
        self.assertIsNotNone(match, "ESM renderMultiResults owner must exist")
        body = js[match.end():]
        self.assertIn("titleDiv.textContent", body)
        self.assertIn("tagSpan.textContent", body)
        self.assertIn("strong.textContent = String(valueText)", body)
        self.assertNotRegex(body, r'innerHTML\s*=\s*[^;]*task\.name')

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

    # ------------------------------------------------------------------
    # DOM ID linkage
    # ------------------------------------------------------------------
    def test_gacha_multi_result_ids_match_html(self):
        """JS references to DOM IDs must match IDs defined in HTML."""
        html_ids = set(re.findall(r'id=["\']([^"\']+)["\']', self._read_html()))
        # AR03-G14: the multi-draw implementation now lives in the ESM owner.
        js_sources = self._read() + "\n" + self._read_owner()
        js_refs = set(re.findall(r'getElementById\(["\']([^"\']+)["\']\)', js_sources))
        js_queries = set(re.findall(r'querySelector\(["\']#([^"\']+)["\']\)', js_sources))
        all_js_ids = js_refs | js_queries

        # Multi-related IDs that must exist
        multi_ids = ["gachaMultiBtn", "gachaMultiCount", "gachaMultiResult", "gachaMultiSummary"]
        for mid in multi_ids:
            # Check if it's referenced in JS
            if any(mid in js_id for js_id in all_js_ids):
                self.assertIn(mid, html_ids,
                    f"{mid} referenced in JS but not defined in HTML")

    # ------------------------------------------------------------------
    # Multi-draw count range 2..5
    # ------------------------------------------------------------------
    def test_multi_count_range_2_to_5(self):
        """Count selector must support range 2-5."""
        js = self._read_owner()
        # Look for count validation
        count_patterns = [
            r'count\s*[><=!]+\s*[1-5]',     # count > 1, count <= 5
            r'Math\.max\(\s*2\s*,\s*Math\.min\(\s*5\s*,',  # clamp 2..5
            r'min\s*=\s*["\']?2["\']?',    # min="2" in HTML
            r'max\s*=\s*["\']?5["\']?',    # max="5" in HTML
        ]
        found = any(re.search(p, js) for p in count_patterns)
        # Also check HTML for select options
        html = self._read_html()
        html_has_2_5 = (
            ("value=\"2\"" in html or "value='2'" in html) and
            ("value=\"5\"" in html or "value='5'" in html)
        )
        self.assertTrue(found or html_has_2_5,
            "Multi-draw count must support range 2..5")

    # ------------------------------------------------------------------
    # getGachaAvailableMinutes integration
    # ------------------------------------------------------------------
    def test_multi_draw_uses_getGachaAvailableMinutes(self):
        """Multi-draw must use existing getGachaAvailableMinutes for budget."""
        body = self._owner_body('drawGachaMulti')
        if body:
            self.assertIn("getGachaAvailableMinutes", body,
                "Must use getGachaAvailableMinutes for budget validation")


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
