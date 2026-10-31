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
from .digest_state import normalize_state

# 归并时单次喂入的各章梗概字符预算；超过则分组先归并再合并。
_REDUCE_BUDGET = 12000


class Synopsizer(Agent):
    def digest_chapter(
        self, source_text: str, book_setting: str = ""
    ) -> tuple[str, dict[str, str], list[str]]:
        """把单章源文压成（情节梗概, 章节状态）；空文本或失败返回空值。

        契约与主产出（analyzer 统扫 `_UNIFIED_DIGEST_FIELD`）同源
        （2026-10-29 chapter-digest-contract-razor / prompt-contract-p0）：
        两栏**各自独立预算**——`DIGEST_MAX_CHARS`（情节一项）、
        `DIGEST_STATE_MAX_CHARS`（**每个主要角色各自**，整章不设总量）；
        state 形状经 `normalize_state` 与主产出对齐，且**不截断**。
        """
        if not source_text.strip():
            return "", {}, []
        system = prompts.render("chapter_digest_system", src=self.src, tgt=self.tgt)
        # 前缀缓存：内联标注规则恒在 system（规则内含「无标注则忽略」语义），
        # 使 system 前缀逐 token 稳定，vLLM 自动前缀缓存跨章命中。
        system += "\n" + prompts.INLINE_ANNOTATION_RULE
        user = prompts.render(
            "chapter_digest_user",
            src=self.src,
            tgt=self.tgt,
            source=source_text[: prompts.DIGEST_SOURCE_WINDOW],
            # 世界設定（book scope）：摘要的規範落差子欄位要靠它才不會亂猜
            # （例：公開全裸社會／群交常態 vs 一般社會）。
            book_setting=book_setting or "（未提供）",
        )
        # 機械任務走 fast 档；max_tokens 依「情節一項＋每角色各自」預算（不再以單角色封頂，
        # 否則多角色 JSON 會被截斷 → _ask_json 回 {} → digest/state 同時靜默全失）。
        data = self._ask_json(
            system,
            user,
            tier="fast",
            default={},
            max_tokens=(
                prompts.DIGEST_MAX_CHARS + prompts.DIGEST_STATE_MAX_CHARS * 4
            ),
        )
        raw = data if isinstance(data, dict) else {}
        # 字形純化（主路徑 analyzer 已過；備援曾漏 → 實測輸出「列举」簡體）：冪等。
        # 不截斷（llm-output-preservation）：400 是 prompt 契約，不是准出閘。
        digest = purify_zh_glyphs(str(raw.get("digest") or ""), target=self.tgt)
        state, over_cap = normalize_state(raw.get("state"))
        state = {k: purify_zh_glyphs(v, target=self.tgt) for k, v in state.items()}
        return digest, state, over_cap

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
