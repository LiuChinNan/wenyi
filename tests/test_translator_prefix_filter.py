"""批級 grep 過濾 + 重試拆半 + 對齊失敗事件測試（10-22-batch-grep-prefix）。

只測確定性邏輯（prompt 模板無專門單測，靠既有迴歸測試守衛）：
- R1：術語批級 grep 三態（source 命中 / alias 命中 / 未命中）+ provisional 跳過 +
  同批 byte 確定 + 真實書規模量測（過濾後術語塊 ≤ 章級快照 5%）。
- R2：角色章級提及 grep 三態（source/alias，**不含 target**）+ 零提及空集 +
  章內跨批 rich/lock 區塊 byte 相同。
- R4：拆半回填下標；未成功半進逐段兜底。
- R5：事件回調恰一筆、欄位齊；未注入時靜默（向後相容）。
"""

from __future__ import annotations

import json
import re
import unittest

from trans_novel.agents import prompts
from trans_novel.agents.translator import Translator
from trans_novel.config import Config
from trans_novel.glossary.store import GlossaryTerm
from trans_novel.ingest.models import Segment
from trans_novel.llm.providers.fake import FakeClient
from trans_novel.pipeline.translation import _chapter_mentioned_characters


def _count_segments(user_content: str) -> int:
    return len(re.findall(r"^\[(\d+)\]", user_content, re.MULTILINE))


def _config(align_retry_limit: int = 1) -> Config:
    return Config.from_dict(
        {
            "language": {"source": "ja", "target": "zh"},
            "llm": {
                "provider": "fake",
                "tiers": {
                    "strong": {"model": "deepseek-v4-pro"},
                },
            },
            "pipeline": {"align_retry_limit": align_retry_limit},
        }
    )


class TestBatchTermGrep(unittest.TestCase):
    """R1：_filter_batch_terms 三態 + provisional + 確定性 + 量測。"""

    def _terms(self) -> list[GlossaryTerm]:
        return [
            GlossaryTerm(source="柊木", target="柊木"),
            GlossaryTerm(source="波多江", target="波多江", aliases=["波多江さん"]),
            GlossaryTerm(source="未現詞", target="未現譯"),
            GlossaryTerm(source="草稿詞", target="草稿譯", status="provisional"),
        ]

    def test_source_alias_notin_three_states(self):
        t = Translator(FakeClient(), _config())
        sources = ["柊木が言った。", "波多江さんが来た。", "草稿詞がある。"]
        filtered = t._filter_batch_terms(self._terms(), sources)
        self.assertEqual([x.source for x in filtered], ["柊木", "波多江"])

    def test_same_batch_deterministic(self):
        """同批兩次過濾輸出 byte 相同；批變集 → 集變（grep-driven）。"""
        t = Translator(FakeClient(), _config())
        terms = self._terms()
        sources = ["柊木が言った。", "波多江さんが来た。"]
        r1 = t._filter_batch_terms(terms, sources)
        r2 = t._filter_batch_terms(terms, sources)
        self.assertEqual(r1, r2)
        r3 = t._filter_batch_terms(terms, ["未現詞を言う。"])
        self.assertNotEqual([x.source for x in r1], [x.source for x in r3])

    def test_filtered_block_le_5pct_of_chapter_snapshot(self):
        """量測：真實書規模（2,900 條級）過濾後術語塊 ≤ 章級快照 5%。"""
        t = Translator(FakeClient(), _config())
        n_total = 2900
        n_hit = 116  # ≈4%
        terms = []
        for i in range(n_total):
            if i < n_hit:
                terms.append(GlossaryTerm(source=f"名詞{i:03d}", target=f"譯名{i:03d}"))
            else:
                terms.append(GlossaryTerm(source=f"未現詞{i:03d}", target=f"譯未現{i:03d}"))
        batch = [f"名詞{i:03d} 出現了。" for i in range(n_hit)]
        filtered = t._filter_batch_terms(terms, batch)
        full_block = prompts.render_glossary(terms)
        filtered_block = prompts.render_glossary(filtered)
        self.assertEqual(len(filtered), n_hit)
        self.assertLessEqual(len(filtered_block) / len(full_block), 0.05)


class TestChapterCharacterMentionGrep(unittest.TestCase):
    """R2：章級角色提及 grep（OQ1：source+alias，不含 target）。"""

    def test_mention_grep_three_states(self):
        chars = [
            {"source": "与野", "target": "与野"},
            {"source": "柊木", "target": "柊木", "aliases": ["柊木さん"]},
            {"source": "静香", "target": "静香", "aliases": []},
            # target 命中章文、source/alias 未命中 → 不入選（OQ1：提及匹配不含 target）。
            {"source": "Olivia", "target": "奧莉薇亞", "aliases": ["Ollie"]},
        ]
        segs = [
            Segment(index=0, source="与野が来た。", kind="text"),
            Segment(index=1, source="柊木さんが笑った。", kind="text"),
            Segment(index=2, source="奧莉薇亞が言った。", kind="text"),
        ]
        mentioned = _chapter_mentioned_characters(chars, segs)
        self.assertEqual([c["source"] for c in mentioned], ["与野", "柊木"])

    def test_zero_mention_empty(self):
        chars = [{"source": "静香", "target": "静香", "aliases": []}]
        segs = [Segment(index=0, source="誰もいなかった。", kind="text")]
        self.assertEqual(_chapter_mentioned_characters(chars, segs), [])

    def test_cross_batch_rich_lock_byte_identical(self):
        """同章不同批 → rich/lock 區塊 byte 相同（章級集合固定，護前綴快取）。"""
        captured: list[str] = []

        def handler(messages, tier, json_mode):
            captured.append(messages[-1]["content"])
            n = _count_segments(messages[-1]["content"])
            return json.dumps({"translations": [f"译{i}" for i in range(n)]}, ensure_ascii=False)

        chars = [
            {
                "source": "与野",
                "target": "与野",
                "gender": "male",
                "pragmatics": {"target_voice": "自然口語"},
            },
            {
                "source": "柊木",
                "target": "柊木",
                "gender": "female",
                "pragmatics": {"target_voice": "自然口語"},
            },
        ]
        segs = [
            Segment(index=0, source="与野が言った。", kind="text"),
            Segment(index=1, source="柊木が笑った。", kind="text"),
            Segment(index=2, source="部屋は静かだった。", kind="text"),
        ]
        chapter_chars = _chapter_mentioned_characters(chars, segs)
        self.assertEqual([c["source"] for c in chapter_chars], ["与野", "柊木"])

        t = Translator(FakeClient(handler=handler), _config())
        t.translate_batch(
            ["与野が言った。"], characters=chapter_chars, speakers=["与野"], statuses=["auto"]
        )
        t.translate_batch(
            ["部屋は静かだった。"], characters=chapter_chars, speakers=[None], statuses=[None]
        )

        def _stable_region(user: str) -> str:
            """跨批穩定區：rich 角色檔 + 角色語用檔案（章級固定）；
            逐段說話人行為批內動態，比較時切掉。"""
            start = user.index("【說話人角色檔（rich）】")
            end = user.index("【前文译文（最近）】")
            region = user[start:end]
            cut = region.find("逐段說話人")
            if cut != -1:
                region = region[:cut]
            return region

        self.assertEqual(_stable_region(captured[0]), _stable_region(captured[1]))


class TestAlignSplitHalf(unittest.TestCase):
    """R4：重試拆半（attempt 3 按中點拆兩半各呼一次；成功半 zip 回填原下標）。"""

    def _sources(self):
        return ["あ", "い", "う", "え", "お", "か"]

    def test_split_half_success_backfill(self):
        calls: list[int] = []
        state = {"n": 0}

        def handler(messages, tier, json_mode):
            n = _count_segments(messages[-1]["content"])
            calls.append(n)
            if n == 6:
                # 整批故意少一段 → AlignmentError
                return json.dumps({"translations": [f"译{i}" for i in range(5)]}, ensure_ascii=False)
            if n == 3:
                state["n"] += 1
                base = 0 if state["n"] == 1 else 3
                return json.dumps(
                    {"translations": [f"译{i}" for i in range(base, base + n)]}, ensure_ascii=False
                )
            return json.dumps({"translations": [f"译{i}" for i in range(n)]}, ensure_ascii=False)

        t = Translator(FakeClient(handler=handler), _config(align_retry_limit=2))
        out = t.translate_batch(self._sources())
        self.assertEqual(calls, [6, 6, 3, 3])
        self.assertEqual(out, ["译0", "译1", "译2", "译3", "译4", "译5"])

    def test_failed_half_falls_back_per_segment(self):
        calls: list[int] = []
        half_state = {"n": 0}

        def handler(messages, tier, json_mode):
            n = _count_segments(messages[-1]["content"])
            calls.append(n)
            if n == 6:
                return json.dumps({"translations": [f"译{i}" for i in range(5)]}, ensure_ascii=False)
            if n == 3:
                half_state["n"] += 1
                if half_state["n"] == 2:
                    # 第二半對齊失敗 → 未成功半進逐段兜底
                    return json.dumps({"translations": [f"译{i}" for i in range(2)]}, ensure_ascii=False)
                return json.dumps({"translations": [f"译{i}" for i in range(n)]}, ensure_ascii=False)
            return json.dumps({"translations": ["单段译"]}, ensure_ascii=False)

        t = Translator(FakeClient(handler=handler), _config(align_retry_limit=2))
        out = t.translate_batch(self._sources())
        self.assertEqual(calls, [6, 6, 3, 3, 1, 1, 1])
        self.assertEqual(out, ["译0", "译1", "译2", "单段译", "单段译", "单段译"])


class TestAlignFallbackEvent(unittest.TestCase):
    """R5：進逐段兜底前事件回調恰一筆、欄位齊；未注入時靜默。"""

    def _fail_full_handler(self):
        def handler(messages, tier, json_mode):
            n = _count_segments(messages[-1]["content"])
            if n > 1:
                return json.dumps({"translations": []}, ensure_ascii=False)
            return json.dumps({"translations": ["单段译"]}, ensure_ascii=False)

        return handler

    def test_event_called_exactly_once_with_fields(self):
        events: list[dict] = []
        t = Translator(FakeClient(handler=self._fail_full_handler()), _config())
        out = t.translate_batch(
            ["あ", "い", "う"], on_align_fallback=lambda p: events.append(p)
        )
        self.assertEqual(len(events), 1)
        p = events[0]
        self.assertEqual(p["start_index"], 0)
        self.assertEqual(p["count"], 3)
        self.assertEqual(p["attempts"], 2)
        self.assertIn("不匹配", p["reason"])
        self.assertEqual(out, ["单段译", "单段译", "单段译"])

    def test_no_callback_no_crash(self):
        t = Translator(FakeClient(handler=self._fail_full_handler()), _config())
        out = t.translate_batch(["あ", "い"])
        self.assertEqual(out, ["单段译", "单段译"])


if __name__ == "__main__":
    unittest.main()
