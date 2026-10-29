"""全书理解预扫 Agent（廉价档）。

翻译开始前通读**源文**，产出：
- 逐章梗概（chapter digest）：每章一段中文梗概，存入 chapter.meta["source_digest"]；
- 全书概览（book synopsis）：把各章梗概 + 前期分析归并成一份全局概览。

二者作为**恒定前缀**注入翻译 prompt（见 prompts.py），让译者翻任意章节前都"对全书有理解"：
把握主线走向、人物弧光、伏笔与谜底，避免早期章节盲译。全局块全程不变，命中前缀缓存近免费复用。
归并对超长书做分组 map-reduce，避免单次 prompt 超长。
"""

from __future__ import annotations

from ..postprocess.glyph import purify_zh_glyphs
from . import prompts
from .base import Agent

# 归并时单次喂入的各章梗概字符预算；超过则分组先归并再合并。
_REDUCE_BUDGET = 12000


class Synopsizer(Agent):
    def digest_chapter(self, source_text: str) -> tuple[str, str]:
        """把单章源文压成（情节梗概, 章节状态）；空文本或失败返回两个空串。

        契约与主产出（analyzer 统扫 `_UNIFIED_DIGEST_FIELD`）同源
        （2026-10-29 chapter-digest-contract-razor）：两栏**各自独立预算**
        `DIGEST_MAX_CHARS` / `DIGEST_STATE_MAX_CHARS`，互不吃篇幅。
        """
        if not source_text.strip():
            return "", ""
        system = prompts.render("chapter_digest_system", src=self.src, tgt=self.tgt)
        # 前缀缓存：内联标注规则恒在 system（规则内含「无标注则忽略」语义），
        # 使 system 前缀逐 token 稳定，vLLM 自动前缀缓存跨章命中。
        system += "\n" + prompts.INLINE_ANNOTATION_RULE
        user = prompts.render(
            "chapter_digest_user",
            src=self.src,
            tgt=self.tgt,
            source=source_text[: prompts.DIGEST_SOURCE_WINDOW],
        )
        # 機械任務走 fast 档；兩欄上限吃單一契約常數，max_tokens 依常數留裕量。
        data = self._ask_json(
            system,
            user,
            tier="fast",
            default={},
            max_tokens=max(600, (prompts.DIGEST_MAX_CHARS + prompts.DIGEST_STATE_MAX_CHARS)),
        )
        raw = data if isinstance(data, dict) else {}
        # 字形純化（主路徑 analyzer 已過；備援曾漏 → 實測輸出「列举」簡體）：截斷後套用
        # （1:1 映射不改長度），冪等。
        digest = purify_zh_glyphs(
            str(raw.get("digest") or "")[: prompts.DIGEST_MAX_CHARS], target=self.tgt
        )
        # state：每個主要角色各自 ≤ DIGEST_STATE_MAX_CHARS（逐項預算，非整章總量）
        raw_state = raw.get("state")
        state: dict[str, str] = {}
        if isinstance(raw_state, dict):
            for name, value in raw_state.items():
                if isinstance(name, str) and isinstance(value, str) and value.strip():
                    state[name.strip()] = purify_zh_glyphs(
                        value.strip()[: prompts.DIGEST_STATE_MAX_CHARS], target=self.tgt
                    )
        elif isinstance(raw_state, str) and raw_state.strip():
            state[""] = purify_zh_glyphs(
                raw_state.strip()[: prompts.DIGEST_STATE_MAX_CHARS], target=self.tgt
            )
        return digest, state

    def book_synopsis(self, digests: list[str], analysis_brief: str) -> str:
        """把各章梗概 + 前期分析归并成全书概览。超长则分组 map-reduce。"""
        items = [d.strip() for d in digests if d and d.strip()]
        if not items:
            return ""
        while True:
            groups = self._group(items, _REDUCE_BUDGET)
            if len(groups) == 1:
                return self._synth(groups[0], analysis_brief)
            # 多组：每组先归并为一段较粗的概览，再进入下一轮归并
            items = [self._synth(g, analysis_brief) for g in groups]
            items = [s for s in items if s.strip()]
            if not items:
                return ""

    # ── 内部 ────────────────────────────────────────────────────────────────
    @staticmethod
    def _group(items: list[str], budget: int) -> list[list[str]]:
        """按字符预算贪心打包成若干组（每组 joined 长度尽量 ≤ budget）。"""
        groups: list[list[str]] = []
        cur: list[str] = []
        size = 0
        for it in items:
            if cur and size + len(it) > budget:
                groups.append(cur)
                cur, size = [], 0
            cur.append(it)
            size += len(it) + 1
        if cur:
            groups.append(cur)
        return groups

    def _synth(self, digests: list[str], analysis_brief: str) -> str:
        """把一组章节梗概与风格分析归并成更高层概览。"""
        numbered = "\n".join(f"[{i}] {d}" for i, d in enumerate(digests))
        system = prompts.render("book_synopsis_system", src=self.src, tgt=self.tgt)
        user = prompts.render(
            "book_synopsis_user",
            src=self.src,
            tgt=self.tgt,
            analysis=analysis_brief or "（无）",
            digests=numbered,
        )
        # 概览 ≤500 字，fast 档 + 上限
        return self._ask_text(system, user, tier="fast", max_tokens=1200)
