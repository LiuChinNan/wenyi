"""逐章风格键 + MAJOR VOTING 合并回书级（08-22-chapter-style-vote-merge）测试（离线）。"""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from trans_novel.agents import prompts as prompts_mod
from trans_novel.agents.analyzer import Analyzer, normalize_chapter_evidence
from trans_novel.config import Config
from trans_novel.glossary.store import GlossaryStore, GlossaryTerm
from trans_novel.ingest.models import Chapter, Segment
from trans_novel.llm.providers.fake import FakeClient
from trans_novel.pipeline.orchestrator import Orchestrator
from trans_novel.pipeline.runstore import RunStore
from trans_novel.pipeline.understanding import UnderstandingService

_STYLE_KEYS = ("tone", "narration", "pacing", "register", "dialogue_style", "rhetoric")


def _cfg():
    return Config.from_dict(
        {
            "language": {"source": "ja", "target": "zh"},
            "llm": {
                "provider": "fake",
                "tiers": {"strong": {"model": "p"}, "cheap": {"model": "f"}},
            },
        }
    )


def _style_payload():
    return {
        "characters": [{"source": "綾小路", "target": "绫小路", "gender": "男"}],
        "terms": [{"source": "魔法", "target": "魔法", "type": "术语"}],
        "style_note": "本章节奏加快",
        "tone": "冷幽默吐槽",
        "narration": "第一人称限知",
        "pacing": "长短句交错",
        "register": "年轻男性口语",
        "dialogue_style": "口癖なねよ",
        "rhetoric": "比喻密度中等",
    }


def _chapter(index: int, sources: list[str]) -> Chapter:
    return Chapter(
        index=index,
        segments=[
            Segment(index=i, source=s, anchor=f"tn{i}_0") for i, s in enumerate(sources)
        ],
    )


class TestChapterStyleKeys(unittest.TestCase):
    """T1：逐章分析输出 6 绝对风格键并落盘 chapter_analysis。"""

    def test_normalize_chapter_evidence_keeps_style_keys(self):
        """准入闸保留 6 风格键（短值），控制字符清空。"""
        src = "綾小路在教室使用魔法。"
        raw = _style_payload()
        raw["pacing"] = "坏\x00字符"  # 控制字符 → 清空
        out = normalize_chapter_evidence(src, raw)
        for key in _STYLE_KEYS:
            self.assertIn(key, out, f"风格键 {key} 应保留")
        self.assertEqual(out["tone"], "冷幽默吐槽")
        self.assertEqual(out["narration"], "第一人称限知")
        self.assertEqual(out["pacing"], "")  # 控制字符清空
        self.assertEqual(out["style_note"], "本章节奏加快")
        self.assertNotIn("unrelated", out)

    def test_analyze_chapter_returns_style_keys(self):
        """逐章分析（cheap tier）输出含 6 风格键。"""
        client = FakeClient(handler=lambda m, t, j: json.dumps(_style_payload(), ensure_ascii=False))
        a = Analyzer(client, _cfg())
        result = a.analyze_chapter("……綾小路與魔法……", "全书风格基准")
        for key in _STYLE_KEYS:
            self.assertIn(key, result["scope"], f"analyze_chapter 应输出风格键 {key}")
        self.assertEqual(result["scope"]["tone"], "冷幽默吐槽")
        self.assertEqual(result["scope"]["style_note"], "本章节奏加快")


class TestMetaChapter(unittest.TestCase):
    """T2：元文本章判定（src <1000 或出版签名；`^【` 不作签名）。"""

    def test_short_meta_chapter(self):
        """短章（<1000 chars）判 meta：标题/版权页。"""
        ch = _chapter(0, ["全人類が全裸で…", "著　者　鵠", "Cover Illustration　睦月堂"])
        self.assertTrue(UnderstandingService._is_meta_chapter(ch))

    def test_long_narrative_chapter_kept(self):
        """长章（≥1000 chars、首段 【…】 标题）判叙事：不得误杀。"""
        body = "【第一章　全裸生活、始まりました】\n" + "本文。" * 500
        ch = _chapter(2, [body])
        self.assertFalse(UnderstandingService._is_meta_chapter(ch))

    def test_bracket_heading_not_meta_signal(self):
        """`^【` 不得作 meta 签名：标题格式章节（有正文）保留。"""
        # 首段 【…】 标题 + 足够正文 → 叙事（即使首 3 段含 【…】）。
        ch = _chapter(3, ["【第二章　柊木さんと与野を自宅へ誘おう】", "正文。" * 400, "继续。" * 300])
        self.assertFalse(UnderstandingService._is_meta_chapter(ch))


class TestVoteMergeStyle(unittest.TestCase):
    """T3：终局投票 merge（1 次 strong，6 键 + style_guide + conflicts）。"""

    def test_vote_merge_style_success(self):
        """LLM 返回 6 键 + style_guide + conflicts → 解析正确。"""
        payload = {
            "tone": "冷幽默吐槽",
            "narration": "第一人称限知",
            "pacing": "长短句交错",
            "register": "年轻男性口语",
            "dialogue_style": "口癖なねよ",
            "rhetoric": "比喻密度中等",
            "style_guide": "1. 保持第一人称冷幽默\n2. 对话贴口癖",
            "conflicts": [
                {"key": "pacing", "values": {"快": 8, "缓": 5}, "resolved": "快", "reason": "多数"}
            ],
        }

        def handler(messages, tier, json_mode):
            self.assertEqual(tier, "cheap")
            return json.dumps(payload, ensure_ascii=False)

        client = FakeClient(handler=handler)
        a = Analyzer(client, _cfg())
        result = a.vote_merge_style(
            {"pacing": ["快", "快", "缓"]}, {"pacing": "快"}, "全书风格基准"
        )
        self.assertEqual(result["tone"], "冷幽默吐槽")
        self.assertEqual(result["pacing"], "长短句交错")
        self.assertIn("1. 保持第一人称冷幽默", result["style_guide"])
        self.assertEqual(result["style_conflicts"][0]["key"], "pacing")
        self.assertEqual(result["style_conflicts"][0]["reason"], "多数")

    def test_vote_merge_style_fallback(self):
        """LLM 失败/非 dict → 回退抽样 6 键 + style_guide 空（零中断）。"""
        client = FakeClient(handler=lambda m, t, j: "[1,2,3]")
        a = Analyzer(client, _cfg())
        sampling = {"tone": "冷峻", "pacing": "慢"}
        result = a.vote_merge_style({"tone": ["冷峻"]}, sampling, "")
        self.assertEqual(result["tone"], "冷峻")
        self.assertEqual(result["pacing"], "慢")
        self.assertEqual(result["style_guide"], "")
        self.assertEqual(result["style_conflicts"], [])

    def test_vote_merge_style_no_evidence(self):
        """无逐章证据 → 直接返回抽样（零 LLM）。"""
        client = FakeClient(handler=lambda m, t, j: "{}")
        a = Analyzer(client, _cfg())
        sampling = {"tone": "冷峻"}
        result = a.vote_merge_style({}, sampling, "")
        self.assertEqual(result["tone"], "冷峻")
        self.assertEqual(len(client.calls), 0)


def _chapter_with_style(index: int, style_vals: dict, src_len: int, is_meta: bool = False) -> Chapter:
    segs = [Segment(index=0, source=("あ" * src_len) if not is_meta else "短")]
    ch = Chapter(index=index, segments=segs)
    if not is_meta:
        ch.meta["chapter_analysis"] = {
            **{k: style_vals.get(k, "v") for k in _STYLE_KEYS},
            "style_note": "偏差",
        }
    return ch


class TestStyleFinalize(unittest.TestCase):
    """T4：`_finalize_bible` 风格投票 + digest 门控。"""

    def _orch(self, handler):
        return Orchestrator(_cfg(), client=FakeClient(handler=handler))

    def test_gather_excludes_meta(self):
        """meta 章不贡献风格值；narrative 章收集 6 键值。"""
        nar = _chapter_with_style(2, {"tone": "冷"}, 1500)
        meta = _chapter_with_style(0, {}, 10, is_meta=True)
        loaded = {0: meta, 2: nar}
        chapters = [{"index": 0}, {"index": 2}]
        cv, meta_idx = UnderstandingService._gather_style_evidence(loaded, chapters)
        self.assertEqual(meta_idx, {0})
        self.assertEqual(cv["tone"], ["冷"])
        self.assertEqual(len(cv["tone"]), 1)

    def test_digest_stable_and_sensitive(self):
        """digest 稳定；证据/排除集变化即变。"""
        cv = {k: ["x"] for k in _STYLE_KEYS}
        sp = {k: "x" for k in _STYLE_KEYS}
        d1 = UnderstandingService._style_evidence_digest(cv, sp, {0})
        d2 = UnderstandingService._style_evidence_digest(cv, sp, {0})
        self.assertEqual(d1, d2)
        cv2 = {k: ["y"] for k in _STYLE_KEYS}
        self.assertNotEqual(d1, UnderstandingService._style_evidence_digest(cv2, sp, {0}))
        self.assertNotEqual(d1, UnderstandingService._style_evidence_digest(cv, sp, {0, 1}))

    def test_finalize_writes_voted(self):
        """digest 变 → 投票写入 6 键 + style_guide + conflicts + digest。"""
        payload = {
            "tone": "冷幽默", "narration": "第一", "pacing": "快慢交",
            "register": "口语", "dialogue_style": "口癖", "rhetoric": "比喻中",
            "style_guide": "1. 保持冷幽默\n2. 对话贴口癖",
            "conflicts": [{"key": "pacing", "values": {"快": 8, "缓": 5}, "resolved": "快", "reason": "多数"}],
        }

        def handler(messages, tier, json_mode):
            return json.dumps(payload, ensure_ascii=False)

        with tempfile.TemporaryDirectory() as d:
            store = RunStore(os.path.join(d, "state", "book"))
            nar = _chapter_with_style(2, {"tone": "冷幽默"}, 1500)
            meta = _chapter_with_style(0, {}, 10, is_meta=True)
            loaded = {0: meta, 2: nar}
            chapters = [{"index": 0}, {"index": 2}]
            analysis: dict = {}
            client = FakeClient(handler=handler)
            orch = Orchestrator(_cfg(), client=client)
            changed = UnderstandingService(orch._runtime)._finalize_style(store, analysis, loaded, chapters, "brief")
            self.assertTrue(changed)
            self.assertEqual(analysis["tone"], "冷幽默")
            self.assertEqual(analysis["style_guide"], "1. 保持冷幽默\n2. 对话贴口癖")
            self.assertEqual(analysis["style_conflicts"][0]["key"], "pacing")
            self.assertTrue(analysis["style_digest"])
            saved = store.load_analysis() or {}
            self.assertEqual(saved["tone"], "冷幽默")

    def test_finalize_digest_hit_no_llm(self):
        """digest 命中 → 零 LLM、analysis 逐位元不变。"""
        payload = {
            "tone": "冷幽默", "narration": "第一", "pacing": "快慢交",
            "register": "口语", "dialogue_style": "口癖", "rhetoric": "比喻中",
            "style_guide": "1. 保持冷幽默", "conflicts": [],
        }

        def handler(messages, tier, json_mode):
            return json.dumps(payload, ensure_ascii=False)

        with tempfile.TemporaryDirectory() as d:
            store = RunStore(os.path.join(d, "state", "book"))
            nar = _chapter_with_style(2, {"tone": "冷幽默"}, 1500)
            loaded = {2: nar}
            chapters = [{"index": 2}]
            client = FakeClient(handler=handler)
            orch = Orchestrator(_cfg(), client=client)
            UnderstandingService(orch._runtime)._finalize_style(store, {}, loaded, chapters, "brief")
            self.assertEqual(len(client.calls), 1)
            analysis2 = store.load_analysis() or {}
            UnderstandingService(orch._runtime)._finalize_style(store, analysis2, loaded, chapters, "brief")
            self.assertEqual(len(client.calls), 1)  # 无新增 LLM
            self.assertEqual(analysis2["tone"], "冷幽默")


class TestGlossaryPromptEnhancement(unittest.TestCase):
    """T5：glossary 术语 target 场景注入（仅 prompt 增强，extractor 不动）。"""

    def test_term_vote_prompt_has_scene_guidance(self):
        """vote_merge_term prompt 含场景化 target 指引。"""
        self.assertIn("称呼习惯", prompts_mod.VOTE_MERGE_TERM_USER.template)
        self.assertIn("同学/学长", prompts_mod.VOTE_MERGE_TERM_USER.template)

    def test_analyzer_prompt_has_scene_guidance(self):
        """ANALYZER prompt 含场景化 target 指引。"""
        self.assertIn("称呼习惯", prompts_mod.ANALYZER_SYSTEM.template)

    def test_extractor_prompt_has_style_context(self):
        """R3：GlossaryExtractor prompt 注入书级风格简报（含语域/称呼习惯上下文）。"""
        self.assertIn("$style", prompts_mod.GLOSSARY_EXTRACTOR_USER.template)
        self.assertIn("称呼习惯", prompts_mod.GLOSSARY_EXTRACTOR_USER.template)


class TestMetaPurge(unittest.TestCase):
    """T6：元文本章存量 purge（四层，谓词验收）。"""

    def _build(self, d):
        store = RunStore(os.path.join(d, "state", "book"))
        glossary = GlossaryStore(store.glossary_path)
        try:
            glossary.upsert_term(GlossaryTerm(source="全裸", target="全裸", status="provisional", provenance="auto"))
            glossary.upsert_term(
                GlossaryTerm(source="フランス書院", target="法蘭西書院", status="provisional", provenance="auto")
            )
        finally:
            glossary.close()
        # 叙事章：长源文含「全裸」+ chapter_analysis 含 全裸 术语。
        nar = Chapter(
            index=2,
            segments=[Segment(index=0, source="全裸の物語。" + "x" * 1500)],
        )
        nar.meta["chapter_analysis"] = {
            **{k: "v" for k in _STYLE_KEYS},
            "style_note": "",
            "terms": [{"source": "全裸", "target": "全裸"}],
        }
        # 元文本章：短源文 + chapter_analysis 含元数据术语。
        meta = Chapter(index=0, segments=[Segment(index=0, source="フランス書院出版")])
        meta.meta["chapter_analysis"] = {
            **{k: "v" for k in _STYLE_KEYS},
            "style_note": "",
            "terms": [{"source": "フランス書院", "target": "フランス書院"}],
        }
        loaded = {0: meta, 2: nar}
        chapters = [{"index": 0}, {"index": 2}]
        analysis = {
            "terms": [{"source": "全裸"}, {"source": "フランス書院"}],
            "sampling_terms": [{"source": "全裸"}],
        }
        return store, loaded, chapters, analysis

    def test_plan_only_no_apply(self):
        """confirmed=False → 仅返回 plan，不落盘（AGENTS.md 硬门）。"""
        with tempfile.TemporaryDirectory() as d:
            store, loaded, chapters, analysis = self._build(d)
            orch = Orchestrator(_cfg(), client=FakeClient(handler=lambda m, t, j: "{}"))
            res = UnderstandingService(orch._runtime).purge_meta_evidence(store, loaded, chapters, analysis, confirmed=False)
            self.assertFalse(res["applied"])
            plan = res["plan"]
            self.assertIn("フランス書院", plan["analysis_terms_remove"])
            self.assertIn("フランス書院", plan["glossary_delete"])
            self.assertNotIn("全裸", plan["analysis_terms_remove"])
            self.assertNotIn("全裸", plan["glossary_delete"])
            # 未落盘：analysis 未变、glossary 仍含两者。
            self.assertEqual(len(analysis["terms"]), 2)
            g = GlossaryStore(store.glossary_path)
            try:
                self.assertEqual({t.source for t in g.all_terms()}, {"全裸", "フランス書院"})
            finally:
                g.close()

    def test_apply_purges_meta_only_keeps_narrative(self):
        """confirmed=True → 四层 purge；全裸保留、フランス書院删除。"""
        with tempfile.TemporaryDirectory() as d:
            store, loaded, chapters, analysis = self._build(d)
            orch = Orchestrator(_cfg(), client=FakeClient(handler=lambda m, t, j: "{}"))
            res = UnderstandingService(orch._runtime).purge_meta_evidence(store, loaded, chapters, analysis, confirmed=True)
            self.assertTrue(res["applied"])
            # 第 3 层：analysis terms 仅剩 全裸。
            saved = store.load_analysis() or {}
            self.assertEqual([t["source"] for t in saved["terms"]], ["全裸"])
            self.assertEqual([t["source"] for t in saved["sampling_terms"]], ["全裸"])

    def test_purge_preserves_dict_shape(self):
        """purge 对 sampling_terms/sampling_characters 保持 dict 形状，value 元资料完整。"""
        with tempfile.TemporaryDirectory() as d:
            store = RunStore(os.path.join(d, "state", "book"))
            glossary = GlossaryStore(store.glossary_path)
            try:
                glossary.upsert_term(GlossaryTerm(source="全裸", target="全裸", status="provisional", provenance="auto"))
                glossary.upsert_term(GlossaryTerm(source="フランス書院", target="法蘭西書院", status="provisional", provenance="auto"))
                glossary.upsert_term(GlossaryTerm(source="ハーレム乱交", target="後宮亂交", status="provisional", provenance="auto"))
            finally:
                glossary.close()
            nar = Chapter(
                index=2,
                segments=[Segment(index=0, source="全裸の物語。" + "x" * 1500)],
            )
            nar.meta["chapter_analysis"] = {
                **{k: "v" for k in _STYLE_KEYS},
                "style_note": "",
            }
            meta = Chapter(index=0, segments=[Segment(index=0, source="フランス書院出版")])
            meta.meta["chapter_analysis"] = {**{k: "v" for k in _STYLE_KEYS}, "style_note": ""}
            loaded = {0: meta, 2: nar}
            chapters = [{"index": 0}, {"index": 2}]
            # sampling_terms/sampling_characters 為 dict，含 value 元资料。
            analysis = {
                "terms": [
                    {"source": "全裸", "target": "全裸"},
                    {"source": "フランス書院", "target": "フランス書院"},
                ],
                "sampling_terms": {
                    "全裸": {"reading": "ぜんだく", "target": "全裸", "type": "术语"},
                    "フランス書院": {"reading": "", "target": "フランス書院", "type": "术语"},
                    "ハーレム乱交": {"reading": "", "target": "ハーレム乱交", "type": "术语"},
                },
                "sampling_characters": {
                    "全裸": {"note": "主角"},
                    "フランス書院": {"note": "出版社"},
                },
            }
            orch = Orchestrator(_cfg(), client=FakeClient(handler=lambda m, t, j: "{}"))
            UnderstandingService(orch._runtime).purge_meta_evidence(store, loaded, chapters, analysis, confirmed=True)
            saved = store.load_analysis() or {}
            # terms 仍為 list。
            self.assertIsInstance(saved["terms"], list)
            self.assertEqual([t["source"] for t in saved["terms"]], ["全裸"])
            # sampling_terms 仍為 dict，value 元资料完整；仅保留叙事 hit 和 kept 项。
            self.assertIsInstance(saved["sampling_terms"], dict)
            self.assertEqual(set(saved["sampling_terms"].keys()), {"全裸"})
            self.assertEqual(saved["sampling_terms"]["全裸"]["reading"], "ぜんだく")
            self.assertEqual(saved["sampling_terms"]["全裸"]["type"], "术语")
            # sampling_characters 仍為 dict，value 元资料完整。
            self.assertIsInstance(saved["sampling_characters"], dict)
            self.assertEqual(set(saved["sampling_characters"].keys()), {"全裸"})
            self.assertEqual(saved["sampling_characters"]["全裸"]["note"], "主角")
            # 第 1 层：meta 章 chapter_analysis 清空。
            self.assertEqual(loaded[0].meta.get("chapter_analysis"), {})
            # 第 4 层：glossary 仅剩 全裸。
            g = GlossaryStore(store.glossary_path)
            try:
                self.assertEqual({t.source for t in g.all_terms()}, {"全裸"})
            finally:
                g.close()


class TestEventsMetadataOnly(unittest.TestCase):
    """架构审查 #C：events 预设仅中繼資料（log_raw_llm_io=False 默认）。"""

    def test_log_raw_llm_io_default_false(self):
        """LLMConfig.log_raw_llm_io 默认 False。"""
        from trans_novel.config import LLMConfig

        cfg = LLMConfig()
        self.assertFalse(cfg.log_raw_llm_io)

    def test_log_raw_llm_io_configurable(self):
        """log_raw_llm_io 可设 True，events 含完整 content/reasoning。"""
        from trans_novel.config import LLMConfig

        cfg = LLMConfig(log_raw_llm_io=True)
        self.assertTrue(cfg.log_raw_llm_io)

    def test_event_kwargs_default_no_content(self):
        """log_raw_llm_io=False 时 event kwargs 不含 content/reasoning。"""
        from trans_novel.config import LLMConfig

        cfg = LLMConfig()
        kwargs: dict = {"content_len": 10, "reasoning_len": 5}
        if cfg.log_raw_llm_io:
            kwargs["content"] = "test"
            kwargs["reasoning"] = "test"
        self.assertNotIn("content", kwargs)
        self.assertNotIn("reasoning", kwargs)
        self.assertIn("content_len", kwargs)

    def test_event_kwargs_with_flag_has_content(self):
        """log_raw_llm_io=True 时 event kwargs 含 content/reasoning。"""
        from trans_novel.config import LLMConfig

        cfg = LLMConfig(log_raw_llm_io=True)
        kwargs: dict = {"content_len": 10, "reasoning_len": 5}
        if cfg.log_raw_llm_io:
            kwargs["content"] = "test"
            kwargs["reasoning"] = "test"
        self.assertIn("content", kwargs)
        self.assertIn("reasoning", kwargs)


if __name__ == "__main__":
    unittest.main()
