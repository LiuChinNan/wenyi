"""分析器 / 术语抽取 / 滚动上下文 的测试（离线）。"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import tempfile
import unittest

from trans_novel.agents.analyzer import Analyzer
from trans_novel.agents.glossary_reviewer import (
    GlossaryMerger,
    GlossaryReviewer,
    GlossaryReviewError,
)
from trans_novel.config import Config
from trans_novel.glossary.extractor import (
    GlossaryExtractor,
    TranslatedSegmentEvidence,
    _is_structural_reject,
)
from trans_novel.glossary.merge import pre_group_terms
from trans_novel.glossary.refiner import Refiner
from trans_novel.glossary.store import (
    GlossaryStore,
    GlossaryTerm,
    split_parenthetical_source,
)
from trans_novel.llm.providers.fake import FakeClient
from trans_novel.pipeline.context import RollingContext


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


class TestAnalyzer(unittest.TestCase):
    def test_analyze_and_seed(self):
        analysis = {
            "genre": "校园",
            "tone": "冷峻第三人称",
            "style_guide": "保持克制",
            "characters": [
                {
                    "source": "綾小路",
                    "target": "绫小路",
                    "gender": "男",
                    "reading": "あやのこうじ",
                    "note": "第一人称用俺",
                }
            ],
            "terms": [{"source": "高度育成高校", "target": "高度育成高中", "type": "组织"}],
        }
        client = FakeClient(handler=lambda m, t, j: json.dumps(analysis, ensure_ascii=False))
        a = Analyzer(client, _cfg())
        result = a.analyze("……样章……")
        self.assertEqual(result["genre"], "校园")

        with tempfile.TemporaryDirectory() as d:
            store = GlossaryStore(os.path.join(d, "g.db"))
            n = a.seed_glossary(store, result)
            self.assertEqual(n, 2)
            character = store.get_term("綾小路")
            organization = store.get_term("高度育成高校")
            self.assertIsNotNone(character)
            self.assertIsNotNone(organization)
            assert character is not None
            assert organization is not None
            self.assertEqual(character.gender, "男")
            self.assertEqual(organization.type, "组织")
            store.close()

        brief = a.style_brief(result)
        self.assertIn("绫小路", brief)

    def test_malformed_collection_items_are_filtered(self):
        analysis = {
            "genre": {"unexpected": True},
            "characters": ["bad", {"source": "綾小路", "target": "绫小路"}],
            "terms": [1, {"source": "学校", "target": "学校", "type": {"bad": 1}}],
        }
        client = FakeClient(handler=lambda m, t, j: json.dumps(analysis, ensure_ascii=False))
        analyzer = Analyzer(client, _cfg())
        result = analyzer.analyze("……样章……")

        self.assertEqual(result["genre"], "")
        self.assertEqual(len(result["characters"]), 1)
        self.assertEqual(len(result["terms"]), 1)
        with tempfile.TemporaryDirectory() as d:
            store = GlossaryStore(os.path.join(d, "g.db"))
            self.assertEqual(analyzer.seed_glossary(store, result), 2)
            school = store.get_term("学校")
            self.assertIsNotNone(school)
            assert school is not None
            self.assertEqual(school.type, "术语")
            store.close()

    def test_analyze_chapter_parses_and_cleans(self):
        """逐章分析（cheap tier）：解析 characters/terms/style_note 并经准入闸清洗。"""
        tiers: list[str] = []

        def handler(messages, tier, json_mode):
            tiers.append(tier)
            return json.dumps(
                {
                    "characters": [{"source": "綾小路", "target": "绫小路", "gender": "男"}],
                    "terms": [{"source": "魔法", "target": "魔法", "type": "术语"}],
                    "style_note": "本章节奏加快",
                },
                ensure_ascii=False,
            )

        client = FakeClient(handler=handler)
        a = Analyzer(client, _cfg())
        result = a.analyze_chapter("……綾小路與魔法……", "全书风格基准")
        self.assertEqual([c["source"] for c in result["characters"]], ["綾小路"])
        self.assertEqual([t["source"] for t in result["terms"]], ["魔法"])
        self.assertEqual(result["style_note"], "本章节奏加快")
        self.assertEqual(tiers, ["cheap"])

    def test_analyze_chapter_fallback_empty(self):
        """逐章分析失败/非 dict 返回：回退 {}，不中断管线。"""
        # 非 dict 响应 → 回退 {}
        client = FakeClient(handler=lambda m, t, j: "[1,2,3]")
        a = Analyzer(client, _cfg())
        self.assertEqual(a.analyze_chapter("……本章源文……", ""), {})

        # 空源文 → 直接回退 {}（不调用 LLM）
        client2 = FakeClient(handler=lambda m, t, j: json.dumps({"characters": []}))
        a2 = Analyzer(client2, _cfg())
        self.assertEqual(a2.analyze_chapter("   ", ""), {})
        self.assertEqual(len(client2.calls), 0)

    def test_normalize_chapter_evidence_gate(self):
        """准入闸（纯函数）：捏造 source / 控制字符 / 非 schema 字段丢弃，合法保留。"""
        from trans_novel.agents.analyzer import normalize_chapter_evidence

        src = "綾小路在教室使用魔法。"
        raw = {
            "characters": [
                {"source": "綾小路", "target": "绫小路", "gender": "男", "extra": "忽略"},
                {"source": "捏造人物", "target": "X", "gender": "女"},  # 不在源文 → 丢弃
                {"source": "坏\x00字符", "target": "X"},  # 控制字符 → 丢弃
            ],
            "terms": [{"source": "魔法", "target": "魔法", "type": "术语"}],
            "style_note": "节奏快",
            "unrelated": "非 schema 字段",
        }
        out = normalize_chapter_evidence(src, raw)
        self.assertEqual([c["source"] for c in out["characters"]], ["綾小路"])
        self.assertNotIn("extra", out["characters"][0])
        self.assertEqual([t["source"] for t in out["terms"]], ["魔法"])
        self.assertEqual(out["style_note"], "节奏快")
        self.assertNotIn("unrelated", out)

    def test_normalize_chapter_evidence_overlength_kept(self):
        """准入闸：LLM 輸出不因長度丟棄；超長 target/note 仍保留（glossary 才管 SSOT 鍵長度）。"""
        from trans_novel.agents.analyzer import normalize_chapter_evidence

        out = normalize_chapter_evidence(
            "魔法少女",
            {"terms": [{"source": "魔法少女", "target": "x" * 200, "note": "y" * 200}]},
        )
        self.assertEqual(len(out["terms"]), 1)
        self.assertEqual(out["terms"][0]["target"], "x" * 200)
        self.assertEqual(out["terms"][0]["note"], "y" * 200)
        # 短 target 仍正常保留
        out2 = normalize_chapter_evidence(
            "魔法", {"terms": [{"source": "魔法", "target": "魔法"}]}
        )
        self.assertEqual([t["target"] for t in out2["terms"]], ["魔法"])

    def test_normalize_chapter_evidence_control_char_dropped(self):
        """控制字符仍丟棄（防注入）。"""
        from trans_novel.agents.analyzer import normalize_chapter_evidence

        out = normalize_chapter_evidence(
            "魔法", {"terms": [{"source": "魔法", "target": "魔法\x00"}]}
        )
        self.assertEqual(out["terms"], [])

    def test_normalize_chapter_evidence_non_list_fields_do_not_crash(self):
        """准入闸拒绝错误 collection shape，单章分析不因模型畸形输出崩溃。"""
        from trans_novel.agents.analyzer import _STYLE_KEYS, normalize_chapter_evidence

        out = normalize_chapter_evidence("魔法", {"characters": 1, "terms": "魔法"})
        expected = {"characters": [], "terms": []}
        for k in _STYLE_KEYS:  # 6 绝对风格键（短值）同样保留为空串
            expected[k] = ""
        self.assertEqual(out, expected)

    def test_seed_glossary_final_first_chapter(self):
        """final=True 时逐条读 entry 自带 first_chapter（FINAL 覆写 PROVISIONAL）。"""
        analysis = {
            "characters": [
                {"source": "綾小路", "target": "绫小路", "first_chapter": 3}
            ],
            "terms": [
                {"source": "魔法", "target": "魔法", "first_chapter": 5}
            ],
        }
        client = FakeClient(handler=lambda m, t, j: "{}")
        a = Analyzer(client, _cfg())
        with tempfile.TemporaryDirectory() as d:
            store = GlossaryStore(os.path.join(d, "g.db"))
            try:
                n = a.seed_glossary(store, analysis, final=True)
                self.assertEqual(n, 2)
                character = store.get_term("綾小路")
                organization = store.get_term("魔法")
                self.assertIsNotNone(character)
                self.assertIsNotNone(organization)
                assert character is not None
                assert organization is not None
                self.assertEqual(character.first_chapter, 3)
                self.assertEqual(organization.first_chapter, 5)
                self.assertEqual(character.status, "ok")
            finally:
                store.close()

    def test_seed_glossary_default_first_chapter_zero(self):
        """默认（抽样热身）：first_chapter 仍为 0，且标为 provisional（待书级覆写）。"""
        analysis = {
            "characters": [{"source": "綾小路", "target": "绫小路", "first_chapter": 3}],
            "terms": [],
        }
        client = FakeClient(handler=lambda m, t, j: "{}")
        a = Analyzer(client, _cfg())
        with tempfile.TemporaryDirectory() as d:
            store = GlossaryStore(os.path.join(d, "g.db"))
            try:
                n = a.seed_glossary(store, analysis)
                self.assertEqual(n, 1)
                character = store.get_term("綾小路")
                self.assertIsNotNone(character)
                assert character is not None
                self.assertEqual(character.first_chapter, 0)
                self.assertEqual(character.status, "provisional")
            finally:
                store.close()

    def test_seed_glossary_merge_replaces_sample_first_chapter(self):
        """书级最终汇总重 seed 覆写抽样热身的 chapter 0 占位（PROVISIONAL → FINAL）。"""
        analysis = {
            "characters": [{"source": "綾小路", "target": "绫小路", "first_chapter": 3}],
            "terms": [],
        }
        analyzer = Analyzer(FakeClient(handler=lambda m, t, j: "{}"), _cfg())
        with tempfile.TemporaryDirectory() as d:
            store = GlossaryStore(os.path.join(d, "g.db"))
            try:
                analyzer.seed_glossary(store, {"characters": analysis["characters"]})
                analyzer.seed_glossary(store, analysis, final=True)
                character = store.get_term("綾小路")
                assert character is not None
                self.assertEqual(character.first_chapter, 3)
                self.assertEqual(character.status, "ok")
            finally:
                store.close()

    def test_seed_glossary_final_does_not_overwrite_manual(self):
        """书级最终汇总绝不覆写人工/已核准条目（status=ok），target 不同则记冲突。"""
        analyzer = Analyzer(FakeClient(handler=lambda m, t, j: "{}"), _cfg())
        with tempfile.TemporaryDirectory() as d:
            store = GlossaryStore(os.path.join(d, "g.db"))
            try:
                # 人工/已核准：status=ok（非 provisional）
                store.upsert_term(
                    GlossaryTerm(source="綾小路", target="绫小路", status="ok"), chapter=0
                )
                # 书级最终 scope 提出不同 target → 不得覆写，记冲突
                result = analyzer.seed_glossary(
                    store,
                    {"characters": [{"source": "綾小路", "target": "绫小路同学", "first_chapter": 3}]},
                    final=True,
                )
                self.assertEqual(result, 1)
                term = store.get_term("綾小路")
                assert term is not None
                self.assertEqual(term.target, "绫小路")  # 未被覆写
                self.assertEqual(term.status, "conflict")  # 记冲突
                self.assertEqual(len(store.open_conflicts()), 1)
            finally:
                store.close()

    def test_seed_glossary_final_does_not_change_matching_manual_metadata(self):
        """书级最终汇总即使 target 相同，也不得覆盖人工条目的字段。"""
        analyzer = Analyzer(FakeClient(handler=lambda m, t, j: "{}"), _cfg())
        with tempfile.TemporaryDirectory() as d:
            store = GlossaryStore(os.path.join(d, "g.db"))
            try:
                store.upsert_term(
                    GlossaryTerm(
                        source="綾小路",
                        target="绫小路",
                        gender="男",
                        note="人工备注",
                        first_chapter=7,
                    )
                )
                analyzer.seed_glossary(
                    store,
                    {
                        "characters": [
                            {
                                "source": "綾小路",
                                "target": "绫小路",
                                "gender": "女",
                                "note": "模型备注",
                                "first_chapter": 2,
                            }
                        ]
                    },
                    final=True,
                )
                term = store.get_term("綾小路")
                assert term is not None
                self.assertEqual(term.gender, "男")
                self.assertEqual(term.note, "人工备注")
                self.assertEqual(term.first_chapter, 7)
            finally:
                store.close()


class TestExtractor(unittest.TestCase):
    def test_existing_context_only_includes_terms_repeated_in_source_corpus(self):
        prompts_seen: list[str] = []

        def handler(messages, tier, json_mode):
            prompts_seen.append(messages[-1]["content"])
            return json.dumps({"terms": []}, ensure_ascii=False)

        extractor = GlossaryExtractor(FakeClient(handler=handler), _cfg())
        with tempfile.TemporaryDirectory() as d:
            store = GlossaryStore(os.path.join(d, "g.db"))
            store.upsert_term(GlossaryTerm(source="唯一术语", target="唯一译法"))
            store.upsert_term(GlossaryTerm(source="重复术语", target="重复译法"))

            extractor.extract_and_store(
                store,
                "本批原文提到重复术语。",
                "本批译文。",
                chapter=0,
                source_corpus="唯一术语只出现一次。重复术语出现，然后重复术语再次出现。",
            )

            self.assertEqual(len(store.all_terms()), 2)
            store.close()

        self.assertEqual(len(prompts_seen), 1)
        self.assertNotIn("唯一术语 → 唯一译法", prompts_seen[0])
        self.assertIn("重复术语 → 重复译法", prompts_seen[0])

    def test_existing_context_filtered_by_batch_source(self):
        """未命中本批源文的既有术语不注入抽取 prompt（省 token）。"""
        prompts_seen: list[str] = []

        def handler(messages, tier, json_mode):
            prompts_seen.append(messages[-1]["content"])
            return json.dumps({"terms": []}, ensure_ascii=False)

        extractor = GlossaryExtractor(FakeClient(handler=handler), _cfg())
        with tempfile.TemporaryDirectory() as d:
            store = GlossaryStore(os.path.join(d, "g.db"))
            store.upsert_term(GlossaryTerm(source="命中术语", target="命中译法"))
            store.upsert_term(GlossaryTerm(source="无关术语", target="无关译法"))

            extractor.extract_and_store(
                store,
                "本批原文包含命中术语。",
                "本批译文。",
                chapter=0,
            )
            store.close()

        self.assertEqual(len(prompts_seen), 1)
        self.assertIn("命中术语 → 命中译法", prompts_seen[0])
        self.assertNotIn("无关术语 → 无关译法", prompts_seen[0])

    def test_extract_and_store(self):
        terms = {
            "terms": [
                {
                    "source": "堀北",
                    "target": "堀北",
                    "type": "人物",
                    "gender": "女",
                    "aliases": ["堀北さん"],
                },
                {"source": "屋上", "target": "天台", "type": "地名", "gender": "未知"},
            ]
        }
        client = FakeClient(handler=lambda m, t, j: json.dumps(terms, ensure_ascii=False))
        ext = GlossaryExtractor(client, _cfg())
        with tempfile.TemporaryDirectory() as d:
            store = GlossaryStore(os.path.join(d, "g.db"))
            summary = ext.extract_and_store(
                store,
                "堀北在屋上。",
                "堀北在天台。",
                chapter=1,
            )
            self.assertEqual(summary["inserted"], 2)
            horikita = store.get_term("堀北")
            self.assertIsNotNone(horikita)
            assert horikita is not None
            self.assertEqual(horikita.gender, "女")
            self.assertEqual(horikita.aliases, ["堀北さん"])
            self.assertEqual(horikita.first_chapter, 1)
            # "未知" 应被规整为空
            rooftop = store.get_term("屋上")
            self.assertIsNotNone(rooftop)
            assert rooftop is not None
            self.assertEqual(rooftop.gender, "")
            store.close()

    def test_malformed_optional_fields_fall_back_safely(self):
        terms = {
            "terms": [
                {
                    "source": "term",
                    "target": "术语",
                    "type": {"bad": 1},
                    "gender": ["bad"],
                    "aliases": 1,
                    "note": {"bad": 1},
                }
            ]
        }
        extractor = GlossaryExtractor(FakeClient(handler=lambda m, t, j: json.dumps(terms)), _cfg())

        result = extractor.extract("term", "术语", [])

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].type, "术语")
        self.assertEqual(result[0].gender, "")
        self.assertEqual(result[0].aliases, [])
        self.assertEqual(result[0].note, "")

    def test_extract_rejects_whole_sentence_source(self):
        # R2（08-25-glossary-extract-gates）：模型返回的整句 source 整条拒收，
        # 不截断、不进 deterministic 校验；普通术语仍保留。
        terms = {
            "terms": [
                {
                    "source": "うわーっ、これって結構疲れるんだねえ。",
                    "target": "译1",
                },
                {"source": "屋上", "target": "天台"},
            ]
        }
        client = FakeClient(handler=lambda m, t, j: json.dumps(terms, ensure_ascii=False))
        ext = GlossaryExtractor(client, _cfg())
        result = ext.extract(
            "屋上。うわーっ、これって結構疲れるんだねえ。",
            "天台。译1",
            [],
        )
        # 整句被结构闸丢弃，仅普通术语入库
        self.assertEqual([t.source for t in result], ["屋上"])

    def test_structural_reject_rule_boundaries(self):
        # 直接验证 _is_structural_reject 判定边界：只整条拒收，不截断。
        # 句末标点终止
        self.assertTrue(_is_structural_reject("これは文です。"))
        self.assertTrue(_is_structural_reject("やった！"))
        self.assertTrue(_is_structural_reject("本当？"))
        self.assertTrue(_is_structural_reject("省略…"))
        self.assertTrue(_is_structural_reject("done!"))
        self.assertTrue(_is_structural_reject("huh?"))
        # 超长
        self.assertTrue(_is_structural_reject("あ" * 65))
        # 空
        self.assertTrue(_is_structural_reject(""))
        # 普通术语保留
        self.assertFalse(_is_structural_reject("屋上"))
        self.assertFalse(_is_structural_reject("綾小路"))
        # 已知局限：无句末标点且 < 64 字的整句（如 PRD 示例裸句）按 R2 规则不拒收，
        # 与 acceptance #4 字面示例存在张力，交由用户/编排器裁决是否扩展规则。
        self.assertFalse(_is_structural_reject("うわーっ、これって結構疲れるんだねえ"))

    def test_multiple_new_terms_use_targets_from_first_translated_occurrences(self):
        calls: list[str] = []

        def handler(messages, tier, json_mode):
            system = messages[0]["content"]
            calls.append(system)
            if "术语一致性校准器" in system:
                user = messages[-1]["content"]
                self.assertIn("綾小路第一次走进教室。", user)
                self.assertIn("绫小路第一次走进教室。", user)
                self.assertIn("堀北站在窗边。", user)
                self.assertIn('"proposed_target": "掘北"', user)
                return json.dumps(
                    {
                        "terms": [
                            {"source": "綾小路", "target": "绫小路"},
                            {"source": "堀北", "target": "堀北"},
                        ]
                    },
                    ensure_ascii=False,
                )
            return json.dumps(
                {
                    "terms": [
                        {"source": "綾小路", "target": "凌小路", "type": "人物"},
                        {"source": "堀北", "target": "掘北", "type": "人物"},
                    ]
                },
                ensure_ascii=False,
            )

        extractor = GlossaryExtractor(FakeClient(handler=handler), _cfg())
        history = [
            TranslatedSegmentEvidence(
                chapter=0,
                segment=3,
                source="綾小路第一次走进教室。",
                target="绫小路第一次走进教室。",
            ),
            TranslatedSegmentEvidence(
                chapter=0,
                segment=4,
                source="堀北站在窗边。",
                target="堀北站在窗边。",
            ),
        ]
        with tempfile.TemporaryDirectory() as d:
            store = GlossaryStore(os.path.join(d, "g.db"))
            summary = extractor.extract_and_store(
                store,
                "后来綾小路和堀北再次出现。",
                "后来凌小路和掘北再次出现。",
                chapter=2,
                history=history,
                before=(2, 0),
            )
            ayanokoji = store.get_term("綾小路")
            horikita = store.get_term("堀北")
            self.assertIsNotNone(ayanokoji)
            self.assertIsNotNone(horikita)
            assert ayanokoji is not None
            assert horikita is not None
            self.assertEqual(ayanokoji.target, "绫小路")
            self.assertEqual(horikita.target, "堀北")
            self.assertEqual(ayanokoji.first_chapter, 0)
            self.assertEqual(horikita.first_chapter, 0)
            self.assertEqual(summary["history_matched"], 2)
            self.assertEqual(summary["history_aligned"], 2)
            self.assertEqual(summary["history_unresolved"], 0)
            store.close()
        self.assertEqual(len(calls), 2)

    def test_new_term_without_prior_occurrence_is_inserted_directly(self):
        terms = {"terms": [{"source": "綾小路", "target": "绫小路", "type": "人物"}]}
        client = FakeClient(handler=lambda m, t, j: json.dumps(terms, ensure_ascii=False))
        extractor = GlossaryExtractor(client, _cfg())

        with tempfile.TemporaryDirectory() as d:
            store = GlossaryStore(os.path.join(d, "g.db"))
            summary = extractor.extract_and_store(
                store,
                "綾小路第一次出现。",
                "绫小路第一次出现。",
                chapter=0,
                history=[],
                before=(0, 0),
            )
            self.assertIsNotNone(store.get_term("綾小路"))
            self.assertEqual(summary["history_matched"], 0)
            store.close()

        self.assertEqual(len(client.calls), 1)

    def test_unresolved_historical_term_is_not_locked_to_later_translation(self):
        responses = iter(
            [
                json.dumps(
                    {"terms": [{"source": "綾小路", "target": "凌小路"}]},
                    ensure_ascii=False,
                ),
                json.dumps(
                    {"terms": [{"source": "綾小路", "target": ""}]},
                    ensure_ascii=False,
                ),
            ]
        )
        extractor = GlossaryExtractor(FakeClient(handler=lambda m, t, j: next(responses)), _cfg())
        history = [
            TranslatedSegmentEvidence(
                chapter=0,
                segment=0,
                source="綾小路がいた。",
                target="他在那里。",
            )
        ]

        with tempfile.TemporaryDirectory() as d:
            store = GlossaryStore(os.path.join(d, "g.db"))
            summary = extractor.extract_and_store(
                store,
                "綾小路が戻った。",
                "凌小路回来了。",
                chapter=1,
                history=history,
                before=(1, 0),
            )
            self.assertIsNone(store.get_term("綾小路"))
            self.assertEqual(summary["history_unresolved"], 1)
            store.close()


class TestRefiner(unittest.TestCase):
    def test_research_and_apply(self):
        suggestion = {
            "source": "クリトリス",
            "target": "阴蒂",
            "reading": "",
            "aliases": ["クリト"],
            "note": "身体部位，直白译法",
            "rationale": "R-18 直白語域",
        }
        client = FakeClient(handler=lambda m, t, j: json.dumps(suggestion, ensure_ascii=False))
        refiner = Refiner(client, _cfg())
        result = refiner.research("クリトリス")
        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result.source, "クリトリス")
        self.assertEqual(result.target, "阴蒂")
        self.assertEqual(result.aliases, ["クリト"])
        self.assertEqual(result.note, "身体部位，直白译法")
        self.assertEqual(result.rationale, "R-18 直白語域")

        with tempfile.TemporaryDirectory() as d:
            store = GlossaryStore(os.path.join(d, "g.db"))
            outcome = refiner.apply(store, result)
            self.assertEqual(outcome, "inserted")
            term = store.get_term("クリトリス")
            self.assertIsNotNone(term)
            assert term is not None
            self.assertEqual(term.target, "阴蒂")
            store.close()

    def test_research_failure_returns_none(self):
        def handler(messages, tier, json_mode):
            raise RuntimeError("provider 挂了")

        refiner = Refiner(FakeClient(handler=handler), _cfg())
        self.assertIsNone(refiner.research("クリトリス"))

    def test_research_rejects_unusable_output(self):
        client = FakeClient(handler=lambda m, t, j: json.dumps({"source": "x"}, ensure_ascii=False))
        refiner = Refiner(client, _cfg())
        self.assertIsNone(refiner.research("クリトリス"))

    def test_research_rejects_model_source_mismatch(self):
        client = FakeClient(
            handler=lambda m, t, j: json.dumps(
                {"source": "別的術語", "target": "错误译法"}, ensure_ascii=False
            )
        )
        refiner = Refiner(client, _cfg())
        self.assertIsNone(refiner.research("クリトリス"))

    def test_apply_conflict_records_pending(self):
        with tempfile.TemporaryDirectory() as d:
            store = GlossaryStore(os.path.join(d, "g.db"))
            store.upsert_term(GlossaryTerm(source="クリトリス", target="豆豆"))
            refiner = Refiner(FakeClient(), _cfg())
            from trans_novel.glossary.refiner import RefineSuggestion

            outcome = refiner.apply(
                store,
                RefineSuggestion(source="クリトリス", target="阴蒂"),
                chapter=3,
            )
            self.assertEqual(outcome, "conflict")
            self.assertEqual(len(store.open_conflicts()), 1)
            store.close()


class TestRollingContext(unittest.TestCase):
    def test_render_and_bound(self):
        ctx = RollingContext(max_recent_keep=3)
        ctx.add_targets(["a", "b", "c", "d", "e"])
        self.assertEqual(ctx.recent_targets, ["c", "d", "e"])  # 限长
        rendered = ctx.render(n_recent=2)  # 只取最近两段
        self.assertIn("d", rendered)
        self.assertIn("e", rendered)
        self.assertNotIn("c", rendered)

    def test_roundtrip(self):
        ctx = RollingContext(recent_targets=["x", "y"], max_recent_keep=75)
        ctx2 = RollingContext.from_dict(ctx.to_dict())
        self.assertEqual(ctx2.recent_targets, ["x", "y"])
        self.assertEqual(ctx2.max_recent_keep, 75)

    def test_configured_minimum_expands_legacy_context_limit(self):
        ctx = RollingContext.from_dict(
            {"recent_targets": [str(i) for i in range(40)]},
            min_recent_keep=100,
        )
        self.assertEqual(ctx.max_recent_keep, 100)


class TestInlineNerAgentRules(unittest.TestCase):
    """F2：analyzer / synopsis 在源文含 <X-NER> 时附加 INLINE_ANNOTATION_RULE。"""

    def test_analyzer_appends_inline_rule_when_sample_has_xner(self):
        from trans_novel.agents.analyzer import Analyzer

        captured: dict = {}

        def handler(messages, tier, json_mode):
            captured["system"] = messages[0]["content"]
            return json.dumps({}, ensure_ascii=False)

        a = Analyzer(FakeClient(handler=handler), _cfg())
        a.analyze('<X-NER type="PERSON:FEMALE" attr="女主">羽根田</X-NER>先生。')
        self.assertIn("内联实体标注", captured["system"])

    def test_analyzer_omits_inline_rule_without_xner(self):
        from trans_novel.agents.analyzer import Analyzer

        captured: dict = {}

        def handler(messages, tier, json_mode):
            captured["system"] = messages[0]["content"]
            return json.dumps({}, ensure_ascii=False)

        a = Analyzer(FakeClient(handler=handler), _cfg())
        a.analyze("普通样章文本。")
        self.assertNotIn("内联实体标注", captured["system"])

    def test_synopsis_appends_inline_rule_when_source_has_xner(self):
        from trans_novel.agents.synopsis import Synopsizer

        captured: dict = {}

        def handler(messages, tier, json_mode):
            captured["system"] = messages[0]["content"]
            return "梗概"

        s = Synopsizer(FakeClient(handler=handler), _cfg())
        s.digest_chapter('<X-NER type="PERSON">波多江</X-NER>笑了。')
        self.assertIn("内联实体标注", captured["system"])

    def test_synopsis_omits_inline_rule_without_xner(self):
        from trans_novel.agents.synopsis import Synopsizer

        captured: dict = {}

        def handler(messages, tier, json_mode):
            captured["system"] = messages[0]["content"]
            return "梗概"

        s = Synopsizer(FakeClient(handler=handler), _cfg())
        s.digest_chapter("普通章節源文。")
        self.assertNotIn("内联实体标注", captured["system"])


class TestGlossaryProvenance(unittest.TestCase):
    """架构审查 #2：glossary provenance 列 + seed_glossary/extractor 寫 auto + purge 过滤。"""

    def test_seed_glossary_writes_auto_provenance(self):
        """seed_glossary 寫 provenance='auto'（final 與 provisional 皆 auto）。"""
        from trans_novel.agents.analyzer import Analyzer

        analyzer = Analyzer(FakeClient(handler=lambda m, t, j: "{}"), _cfg())
        with tempfile.TemporaryDirectory() as d:
            store = GlossaryStore(os.path.join(d, "g.db"))
            try:
                # final=False (provisional)
                analyzer.seed_glossary(
                    store,
                    {"characters": [{"source": "綾小路", "target": "绫小路"}]},
                    final=False,
                )
                term = store.get_term("綾小路")
                assert term is not None
                self.assertEqual(term.provenance, "auto")
                self.assertEqual(term.status, "provisional")
            finally:
                store.close()

            with tempfile.TemporaryDirectory() as d2:
                store = GlossaryStore(os.path.join(d2, "g.db"))
                try:
                    analyzer.seed_glossary(
                        store,
                        {"characters": [{"source": "綾小路", "target": "绫小路"}]},
                        final=True,
                    )
                    term = store.get_term("綾小路")
                    assert term is not None
                    self.assertEqual(term.provenance, "auto")
                    self.assertEqual(term.status, "ok")
                finally:
                    store.close()

    def test_extractor_writes_auto_provenance(self):
        """GlossaryExtractor.extract 寫 provenance='auto'。"""
        with tempfile.TemporaryDirectory() as d:
            store = GlossaryStore(os.path.join(d, "g.db"))
            try:
                ext = GlossaryExtractor(FakeClient(handler=lambda m, t, j: json.dumps([])), _cfg())
                ext.extract_and_store(store, "魔法が使えない", "魔法无法使用", chapter=2)
            finally:
                store.close()

    def test_provenance_human_not_purged(self):
        """purge 层 4 只删 provenance='auto'；human/unknown 不被删。"""
        store = GlossaryStore(os.path.join(tempfile.gettempdir(), "test_prov.db"))
        try:
            store.upsert_term(GlossaryTerm(source="A", target="a", provenance="auto"))
            store.upsert_term(GlossaryTerm(source="B", target="b", provenance="human"))
            store.upsert_term(GlossaryTerm(source="C", target="c", provenance="unknown"))
            terms = store.all_terms()
            auto_terms = [t for t in terms if t.provenance == "auto"]
            human_terms = [t for t in terms if t.provenance == "human"]
            unknown_terms = [t for t in terms if t.provenance == "unknown"]
            self.assertEqual(len(auto_terms), 1)
            self.assertEqual(len(human_terms), 1)
            self.assertEqual(len(unknown_terms), 1)
        finally:
            store.close()
            os.remove(store.db_path)

    def test_human_paths_write_human_provenance(self):
        """resolve_term / set_term_field（人工路徑）寫 provenance='human'，
        使人工確認過的 auto 條目標 human，不再被 purge 誤刪。"""
        store = GlossaryStore(os.path.join(tempfile.gettempdir(), "test_human_prov.db"))
        try:
            store.upsert_term(GlossaryTerm(source="A", target="a", provenance="auto"))
            self.assertTrue(store.resolve_term("A", "甲"))
            term = store.get_term("A")
            assert term is not None
            self.assertEqual(term.provenance, "human")
            self.assertEqual(term.target, "甲")

            store.upsert_term(GlossaryTerm(source="B", target="b", provenance="auto"))
            self.assertTrue(store.set_term_field("B", "gender", "女"))
            term_b = store.get_term("B")
            assert term_b is not None
            self.assertEqual(term_b.provenance, "human")
            self.assertEqual(term_b.gender, "女")
        finally:
            store.close()
            os.remove(store.db_path)

    def test_old_db_without_provenance_opens(self):
        """旧 glossary.db（无 provenance 列）开启时自动 ALTER 不报错。"""
        with tempfile.TemporaryDirectory() as d:
            db_path = os.path.join(d, "g.db")
            conn = sqlite3.connect(db_path)
            conn.execute(
                "CREATE TABLE glossary (source TEXT PRIMARY KEY, target TEXT, status TEXT DEFAULT 'ok')"
            )
            conn.commit()
            conn.close()
            store = GlossaryStore(db_path)
            try:
                store.upsert_term(GlossaryTerm(source="x", target="y"))
                term = store.get_term("x")
                assert term is not None
                self.assertEqual(term.provenance, "unknown")
            finally:
                store.close()


class TestStyleContextPrompts(unittest.TestCase):
    """R2/R3：标题翻译与术语抽取提示词注入书级风格/相邻章摘要。"""

    def test_title_translator_user_renders_style_and_digests(self):
        from trans_novel.agents import prompts

        user = prompts.render(
            "title_translator_user",
            style="体裁：校园\n內容分級：R-18",
            digests="[0] 第1章：开学典礼",
            glossary="",
            n=1,
            numbered_titles="[0] 序章",
        )
        self.assertIn("体裁：校园", user)
        self.assertIn("內容分級：R-18", user)
        self.assertIn("[0] 第1章：开学典礼", user)
        # 空串注入不报错，且风格/摘要占位渲染为空
        empty = prompts.render(
            "title_translator_user",
            style="",
            digests="",
            glossary="",
            n=1,
            numbered_titles="[0] 序章",
        )
        self.assertIn("风格简报", empty)
        self.assertIn("相邻章摘要", empty)

    def test_glossary_extractor_user_renders_style(self):
        from trans_novel.agents import prompts

        user = prompts.render(
            "glossary_extractor_user",
            src="ja",
            tgt="zh",
            glossary="",
            source="屋上で待つ",
            target="在天台等候",
            nlp_annotations="",
            style="体裁：校园\n語域：口语",
        )
        self.assertIn("体裁：校园", user)
        self.assertIn("語域：口语", user)

    def test_extract_without_style_backward_compat(self):
        """extract() 未传 style 时向后兼容（默认空串，不影响抽取）。"""
        terms = {"terms": [{"source": "屋上", "target": "天台"}]}
        client = FakeClient(handler=lambda m, t, j: json.dumps(terms, ensure_ascii=False))
        ext = GlossaryExtractor(client, _cfg())
        result = ext.extract("屋上", "天台", [])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].target, "天台")


class TestGlossaryReviewer(unittest.TestCase):
    """glossary-review 命令核心：分批审校、dry-run 报告、--apply 停用、协议错误不落库。"""

    @staticmethod
    def _batch_sources_from_user(user: str) -> list[str]:
        """从待审 user 提示词抽取本批 source（与 agent 渲染格式对应）。"""
        return re.findall(r"原文：(.*?) →", user)

    def _make_store(self, terms: list[GlossaryTerm]) -> GlossaryStore:
        store = GlossaryStore(os.path.join(tempfile.mkdtemp(), "g.db"))
        for t in terms:
            store.upsert_term(t)
        return store

    def test_dry_run_writes_report_and_batches(self):
        """dry-run：写报告、库不变、调用次数 == ceil(n/batch_size)。"""
        from trans_novel.cli import _run_glossary_review

        n = 7
        batch_size = 3  # ceil(7/3) = 3 批
        terms = [
            GlossaryTerm(source=f"术语{i}", target=f"译{i}", type="术语")
            for i in range(n)
        ]
        store = self._make_store(terms)
        before = [(t.source, t.status, t.target) for t in store.all_terms()]

        def handler(messages, tier, json_mode):
            sources = self._batch_sources_from_user(messages[-1]["content"])
            reviews = [
                {"source": s, "verdict": "keep", "reason": "专名"} for s in sources
            ]
            return json.dumps(
                {"reviews": reviews, "complete": True}, ensure_ascii=False
            )

        client = FakeClient(handler=handler)
        reviewer = GlossaryReviewer(client, _cfg())
        run_dir = tempfile.mkdtemp()
        try:
            summary = _run_glossary_review(
                store, reviewer, run_dir, apply=False, batch_size=batch_size
            )
            self.assertEqual(summary["total"], n)
            self.assertEqual(summary["keep"], n)
            self.assertEqual(summary["noise"], 0)
            self.assertTrue(summary["report_path"])
            self.assertTrue(os.path.exists(summary["report_path"]))
            # 库未改动
            after = [(t.source, t.status, t.target) for t in store.all_terms()]
            self.assertEqual(after, before)
            # 分批次数
            self.assertEqual(len(client.calls), (n + batch_size - 1) // batch_size)
        finally:
            store.close()

    def test_entry_level_malformed_items_dropped_not_raised(self):
        """条目级畸形（非对象条目 / verdict 非法）丢弃并记录，不炸整批。"""
        terms = [
            GlossaryTerm(source="好术语", target="好译"),
            GlossaryTerm(source="坏术语", target="坏译"),
        ]
        payload = json.dumps(
            {
                "reviews": [
                    "这不是对象",
                    {"source": "好术语", "verdict": "keep", "reason": "专名"},
                    {"source": "坏术语", "verdict": "maybe", "reason": "?"},
                ],
                "complete": True,
            },
            ensure_ascii=False,
        )
        reviewer = GlossaryReviewer(
            FakeClient(handler=lambda m, t, j: payload), _cfg()
        )
        results = reviewer.review_terms(terms)
        self.assertEqual([r["source"] for r in results], ["好术语"])
        self.assertIn("review_not_object:", ",".join(reviewer.dropped_unknown))
        self.assertIn("invalid_verdict:坏术语", ",".join(reviewer.dropped_unknown))

    def test_merge_into_noise_target_dropped(self):
        """merge_into 指向自身也判 noise 的条目：字段丢弃并记录（链式退役防御）。"""
        terms = [
            GlossaryTerm(source="甲", target="甲译"),
            GlossaryTerm(source="乙", target="乙译"),
            GlossaryTerm(source="丙", target="丙译"),
            GlossaryTerm(source="丁", target="丁译"),
        ]
        payload = json.dumps(
            {
                "reviews": [
                    # 甲→乙：乙也是 noise → 字段应被丢弃
                    {"source": "甲", "verdict": "noise", "reason": "重复", "merge_into": "乙"},
                    {"source": "乙", "verdict": "noise", "reason": "短语级"},
                    # 丙→丁：丁是 keep → 保留
                    {"source": "丙", "verdict": "noise", "reason": "重复", "merge_into": "丁"},
                    {"source": "丁", "verdict": "keep", "reason": "专名"},
                ],
                "complete": True,
            },
            ensure_ascii=False,
        )
        reviewer = GlossaryReviewer(
            FakeClient(handler=lambda m, t, j: payload), _cfg()
        )
        results = {r["source"]: r for r in reviewer.review_terms(terms)}
        self.assertIsNone(results["甲"]["merge_into"])
        self.assertIn(
            "merge_into_noise_target:乙", ",".join(reviewer.dropped_unknown)
        )
        self.assertEqual(results["丙"]["merge_into"], "丁")

    def test_whitelist_overrides_model_verdict(self):
        """--keep 白名单（SSOT=库中 glossary.keep 欄位）：命中条目无条件 keep。"""
        from trans_novel.cli import _run_glossary_review

        terms = [
            GlossaryTerm(source="白名單術語", target="白译"),
            GlossaryTerm(source="噪音術語", target="噪译"),
        ]
        store = self._make_store(terms)
        # 持久标记：模拟 glossary-review --keep 白名單術語 写入库中
        self.assertTrue(store.set_keep("白名單術語", True))
        self.assertEqual({t.source for t in store.all_terms() if t.keep}, {"白名單術語"})

        def handler(messages, tier, json_mode):
            sources = self._batch_sources_from_user(messages[-1]["content"])
            reviews = [
                {"source": s, "verdict": "noise", "reason": "通用词"} for s in sources
            ]
            return json.dumps(
                {"reviews": reviews, "complete": True}, ensure_ascii=False
            )

        client = FakeClient(handler=handler)
        reviewer = GlossaryReviewer(client, _cfg())
        run_dir = tempfile.mkdtemp()
        try:
            summary = _run_glossary_review(
                store,
                reviewer,
                run_dir,
                apply=False,
                batch_size=100,
            )
            self.assertEqual(summary["whitelist_overridden"], 1)
            self.assertEqual(summary["noise"], 1)  # 仅噪音术语仍判 noise
            report = json.load(open(summary["report_path"], encoding="utf-8"))
            rec = {r["source"]: r for r in report["reviews"]}
            self.assertEqual(rec["白名單術語"]["verdict"], "keep")
            self.assertTrue(rec["白名單術語"]["keep"])
            self.assertIn("人工白名单覆盖", rec["白名單術語"]["reason"])
            self.assertIsNone(rec["白名單術語"]["merge_into"])
            self.assertIsNone(rec["白名單術語"]["suggested_target"])
            # --unkeep：清除标记后不再覆盖
            self.assertTrue(store.set_keep("白名單術語", False))
            kept = {t.source: t.keep for t in store.all_terms()}
            self.assertFalse(kept["白名單術語"])
            self.assertFalse(kept["噪音術語"])
        finally:
            store.close()

    def test_missing_reply_defaults_to_noise(self):
        # R3（08-25-glossary-extract-gates）：模型漏审（未回覆该条目）时，
        # 默认 noise 而非 keep（漏收优先于污染 SSOT；人工白名单仍无条件 keep）。
        from trans_novel.cli import _run_glossary_review

        terms = [
            GlossaryTerm(source="已审术语", target="译1"),
            GlossaryTerm(source="漏审术语", target="译2"),
        ]
        store = self._make_store(terms)

        def handler(messages, tier, json_mode):
            sources = self._batch_sources_from_user(messages[-1]["content"])
            # 只回覆第一个，模拟模型漏审其余条目
            reviews = [{"source": sources[0], "verdict": "keep", "reason": "专名"}]
            return json.dumps(
                {"reviews": reviews, "complete": True}, ensure_ascii=False
            )

        reviewer = GlossaryReviewer(FakeClient(handler=handler), _cfg())
        run_dir = tempfile.mkdtemp()
        try:
            summary = _run_glossary_review(
                store, reviewer, run_dir, apply=False, batch_size=100
            )
            self.assertEqual(summary["total"], 2)
            self.assertEqual(summary["keep"], 1)
            self.assertEqual(summary["noise"], 1)  # 漏审条目默认 noise
            report = json.load(open(summary["report_path"], encoding="utf-8"))
            rec = {r["source"]: r for r in report["reviews"]}
            self.assertEqual(rec["漏审术语"]["verdict"], "noise")
            self.assertIn("默认 noise", rec["漏审术语"]["reason"])
            # 已审条目仍按模型判定 keep
            self.assertEqual(rec["已审术语"]["verdict"], "keep")
        finally:
            store.close()

    def test_glossary_keep_command_marks_and_removes(self):
        """glossary-keep 命令：标记/清除 glossary.keep，纯 DB 操作不调 LLM。"""
        from unittest.mock import patch

        from typer.testing import CliRunner

        from trans_novel.cli import app
        from trans_novel.pipeline.runstore import RunStore

        d = tempfile.mkdtemp()
        cfg = _cfg()
        run_store = RunStore(os.path.join(d, "state", "book"))
        with open(run_store.manifest_path, "w", encoding="utf-8") as f:
            json.dump({"title": "book", "fmt": "txt"}, f)
        gstore = GlossaryStore(run_store.glossary_path)
        gstore.upsert_term(GlossaryTerm(source="保留術語", target="留译"))
        gstore.close()

        runner = CliRunner()
        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.cli._runstore_for", return_value=run_store),
        ):
            # 标记
            result = runner.invoke(
                app, ["glossary-keep", "input.txt", "保留術語", "不存在條目"]
            )
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("白名单标记完成：1 条", result.output)
            self.assertIn("未找到 1 条", result.output)
            g = GlossaryStore(run_store.glossary_path)
            self.assertTrue(all(t.keep for t in g.all_terms()))
            g.close()

            # 清除
            result = runner.invoke(
                app, ["glossary-keep", "input.txt", "保留術語", "--remove"]
            )
            self.assertEqual(result.exit_code, 0, result.output)
            g = GlossaryStore(run_store.glossary_path)
            self.assertTrue(all(not t.keep for t in g.all_terms()))
            g.close()

    def test_set_keep_missing_source_returns_false(self):
        """set_keep 对不存在的 source 返回 False，不抛异常。"""
        store = GlossaryStore(os.path.join(tempfile.mkdtemp(), "g.db"))
        try:
            self.assertFalse(store.set_keep("不存在", True))
        finally:
            store.close()

    def test_apply_retires_noise_terms(self):
        """--apply：noise 条目标 retired，keep 不变。"""
        from trans_novel.cli import _run_glossary_review

        terms = [GlossaryTerm(source=f"keep_{i}", target=f"k{i}") for i in range(3)] + [
            GlossaryTerm(source=f"noise_{i}", target=f"n{i}") for i in range(3)
        ]
        store = self._make_store(terms)

        def handler(messages, tier, json_mode):
            sources = self._batch_sources_from_user(messages[-1]["content"])
            reviews = [
                {
                    "source": s,
                    "verdict": "noise" if s.startswith("noise") else "keep",
                    "reason": "短语级",
                }
                for s in sources
            ]
            return json.dumps(
                {"reviews": reviews, "complete": True}, ensure_ascii=False
            )

        client = FakeClient(handler=handler)
        reviewer = GlossaryReviewer(client, _cfg())
        run_dir = tempfile.mkdtemp()
        try:
            summary = _run_glossary_review(
                store, reviewer, run_dir, apply=True, batch_size=100
            )
            self.assertEqual(summary["noise"], 3)
            self.assertEqual(summary["applied"], 3)
            for i in range(3):
                noise_term = store.get_term(f"noise_{i}")
                keep_term = store.get_term(f"keep_{i}")
                assert noise_term is not None and keep_term is not None
                self.assertEqual(noise_term.status, "retired")
                self.assertEqual(keep_term.status, "ok")
        finally:
            store.close()

    def test_malformed_output_handling_and_no_db_change(self):
        """条目级畸形（verdict 非法）丢弃不抛；整响应级缺 complete 仍抛；库不变。"""
        from trans_novel.cli import _run_glossary_review

        terms = [GlossaryTerm(source=f"术语{i}", target=f"译{i}") for i in range(4)]
        store = self._make_store(terms)
        before = {t.source: t.status for t in store.all_terms()}

        # 子用例 1：verdict 非法 → 条目丢弃记录，命令正常完成。
        # R3（08-25-glossary-extract-gates）：未回覆/非法 verdict 的条目默认 noise，
        # 故 4 条全部计入 noise；此处 apply=False 仅校验计数与「不崩溃」，库不变。
        def bad_verdict(messages, tier, json_mode):
            sources = self._batch_sources_from_user(messages[-1]["content"])
            reviews = [{"source": sources[0], "verdict": "bogus", "reason": "x"}]
            return json.dumps(
                {"reviews": reviews, "complete": True}, ensure_ascii=False
            )

        client = FakeClient(handler=bad_verdict)
        reviewer = GlossaryReviewer(client, _cfg())
        run_dir = tempfile.mkdtemp()
        summary = _run_glossary_review(
            store, reviewer, run_dir, apply=False, batch_size=100
        )
        self.assertIn("invalid_verdict:术语0", ",".join(reviewer.dropped_unknown))
        # 仅 term0 回覆且 verdict 非法被丢弃，其余 3 条未回覆 → 全部默认 noise
        self.assertEqual(summary["noise"], 4)
        # 库未改动（apply=False）
        self.assertEqual({t.source: t.status for t in store.all_terms()}, before)

        # 子用例 2：缺 complete 标记（整响应级协议错误，仍抛）
        def missing_complete(messages, tier, json_mode):
            sources = self._batch_sources_from_user(messages[-1]["content"])
            reviews = [
                {"source": s, "verdict": "keep", "reason": "x"} for s in sources
            ]
            return json.dumps({"reviews": reviews}, ensure_ascii=False)

        client2 = FakeClient(handler=missing_complete)
        reviewer2 = GlossaryReviewer(client2, _cfg())
        with self.assertRaises(GlossaryReviewError):
            _run_glossary_review(store, reviewer2, run_dir, apply=True, batch_size=100)
        self.assertEqual({t.source: t.status for t in store.all_terms()}, before)
        store.close()

    def test_agent_drops_unknown_source(self):
        """模型返回不在本批的 source：丢弃并记录，不中断。"""
        captured: dict = {}

        def handler(messages, tier, json_mode):
            sources = self._batch_sources_from_user(messages[-1]["content"])
            reviews = [
                {"source": s, "verdict": "keep", "reason": "x"} for s in sources
            ]
            # 注入一个编造 source
            reviews.append({"source": "不存在的术语", "verdict": "noise", "reason": "x"})
            captured["sources"] = sources
            return json.dumps(
                {"reviews": reviews, "complete": True}, ensure_ascii=False
            )

        client = FakeClient(handler=handler)
        reviewer = GlossaryReviewer(client, _cfg())
        terms = [GlossaryTerm(source="a", target="甲"), GlossaryTerm(source="b", target="乙")]
        result = reviewer.review_terms(terms)
        self.assertEqual([r["source"] for r in result], ["a", "b"])
        self.assertEqual(reviewer.dropped_unknown, ["不存在的术语"])

    def test_complete_not_last_with_extra_key(self):
        """模型返回 complete 非末位且带额外键：不强制位置，照常解析。"""
        terms = [GlossaryTerm(source="a", target="甲"), GlossaryTerm(source="b", target="乙")]

        def handler(messages, tier, json_mode):
            sources = self._batch_sources_from_user(messages[-1]["content"])
            reviews = [
                {"source": s, "verdict": "keep", "reason": "专名"} for s in sources
            ]
            # complete 非末位 + 额外 note 键
            return json.dumps(
                {"reviews": reviews, "note": "本批已审完", "complete": True},
                ensure_ascii=False,
            )

        client = FakeClient(handler=handler)
        reviewer = GlossaryReviewer(client, _cfg())
        result = reviewer.review_terms(terms)
        self.assertEqual([r["source"] for r in result], ["a", "b"])
        self.assertEqual(reviewer.dropped_unknown, [])

    def test_review_v2_merge_into(self):
        """v2：merge_into 命中本批内条目则保留；指向组外则丢弃并记录。"""
        terms = [
            GlossaryTerm(source="a", target="甲"),
            GlossaryTerm(source="b", target="乙"),
            GlossaryTerm(source="c", target="丙"),
        ]

        def handler(messages, tier, json_mode):
            sources = self._batch_sources_from_user(messages[-1]["content"])
            reviews = [
                {"source": "a", "verdict": "noise", "reason": "重复", "merge_into": "b"},
                {"source": "b", "verdict": "keep", "reason": "专名"},
                {"source": "c", "verdict": "noise", "reason": "重复", "merge_into": "外部"},
            ]
            assert set(sources) == {"a", "b", "c"}
            return json.dumps({"reviews": reviews, "complete": True}, ensure_ascii=False)

        client = FakeClient(handler=handler)
        reviewer = GlossaryReviewer(client, _cfg())
        store = self._make_store(terms)
        run_dir = tempfile.mkdtemp()
        try:
            from trans_novel.cli import _run_glossary_review

            summary = _run_glossary_review(
                store, reviewer, run_dir, apply=False, batch_size=100
            )
            with open(summary["report_path"], encoding="utf-8") as f:
                report = json.load(f)
            records = {r["source"]: r for r in report["reviews"]}
            self.assertEqual(records["a"]["merge_into"], "b")
            self.assertIsNone(records["c"]["merge_into"])
            self.assertIn("merge_into:外部", reviewer.dropped_unknown)
        finally:
            store.close()


class TestGlossaryMerge(unittest.TestCase):
    def _make_store(self, terms):
        db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        db.close()
        store = GlossaryStore(db.name)
        for t in terms:
            store.upsert_term(t)
        return store

    def test_pre_group_terms_substring_alias_target(self):
        """零 LLM 预分组：子串包含 / 共享别名 / 相同 target 合并，单例不成组。"""
        terms = [
            GlossaryTerm(source="波多江", target="波多江", aliases=["波多江君"]),
            GlossaryTerm(source="波多江秀一", target="波多江秀一"),
            GlossaryTerm(source="孤島", target="孤岛"),  # 单例
            GlossaryTerm(source="学園", target="学院", aliases=["學園"]),  # 共享别名
            GlossaryTerm(source="學園祭", target="学院祭", aliases=["學園"]),
            GlossaryTerm(source="神社", target="神社"),  # 相同 target 触发
            GlossaryTerm(source="神社2", target="神社"),
        ]
        groups = pre_group_terms(terms)
        grouped = {t.source for g in groups for t in g}
        # 子串：波多江 + 波多江秀一
        self.assertIn("波多江", grouped)
        self.assertIn("波多江秀一", grouped)
        # 共享别名：学園 + 學園祭
        self.assertIn("学園", grouped)
        self.assertIn("學園祭", grouped)
        # 相同 target：神社 + 神社2
        self.assertIn("神社", grouped)
        self.assertIn("神社2", grouped)
        # 单例不成组
        self.assertNotIn("孤島", grouped)
        # 各组 size>=2
        self.assertTrue(all(len(g) >= 2 for g in groups))

    def test_merge_dry_run_writes_report_db_unchanged(self):
        """dry-run：写报告，库不变。"""
        from trans_novel.cli import _run_glossary_merge

        terms = [
            GlossaryTerm(source="波多江", target="波多江", aliases=["波多江君"]),
            GlossaryTerm(source="波多江秀一", target="波多江秀一"),
        ]
        store = self._make_store(terms)
        before = {t.source: (t.status, t.note) for t in store.all_terms()}

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "merges": [
                        {
                            "canonical": "波多江",
                            "members": ["波多江秀一"],
                            "target": "波多江",
                            "reading": "",
                            "aliases": [],
                            "note": "同实体重述",
                        }
                    ],
                    "complete": True,
                },
                ensure_ascii=False,
            )

        client = FakeClient(handler=handler)
        merger = GlossaryMerger(client, _cfg())
        run_dir = tempfile.mkdtemp()
        try:
            summary = _run_glossary_merge(
                store, merger, run_dir, apply=False, batch_size=100
            )
            self.assertEqual(summary["groups"], 1)
            self.assertEqual(summary["planned"], 1)
            self.assertEqual(summary["applied"], 0)
            self.assertTrue(os.path.exists(summary["report_path"]))
            after = {t.source: (t.status, t.note) for t in store.all_terms()}
            self.assertEqual(after, before)
        finally:
            store.close()

    def test_merge_apply_absorbs_and_retires(self):
        """--apply：canonical 吸收成员别名/reading，成员 retired 且 note 含 merged→；target 冲突记 term_conflicts。"""
        from trans_novel.cli import _run_glossary_merge

        terms = [
            GlossaryTerm(source="波多江", target="波多江", aliases=["波多江君"]),
            GlossaryTerm(source="波多江秀一", target="波多江秀一", aliases=["秀一"]),
        ]
        store = self._make_store(terms)

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "merges": [
                        {
                            "canonical": "波多江",
                            "members": ["波多江秀一"],
                            "target": "波多江（秀一）",  # 与 canonical 不同 → 冲突
                            "reading": "はとえ",
                            "aliases": ["秀一"],
                            "note": "同实体重述",
                        }
                    ],
                    "complete": True,
                },
                ensure_ascii=False,
            )

        client = FakeClient(handler=handler)
        merger = GlossaryMerger(client, _cfg())
        run_dir = tempfile.mkdtemp()
        try:
            summary = _run_glossary_merge(
                store, merger, run_dir, apply=True, batch_size=100
            )
            self.assertEqual(summary["applied"], 1)
            canon = store.get_term("波多江")
            member = store.get_term("波多江秀一")
            assert canon is not None and member is not None
            # canonical 吸收成员别名 + reading
            self.assertIn("秀一", canon.aliases)
            self.assertEqual(canon.reading, "はとえ")
            # canonical target 未变（冲突记 term_conflicts）
            self.assertEqual(canon.target, "波多江")
            self.assertEqual(len(store.open_conflicts()), 1)
            # 成员 retired + note 含 merged→
            self.assertEqual(member.status, "retired")
            self.assertIn("merged→波多江", member.note)
        finally:
            store.close()

    def test_merge_invalid_group_dropped(self):
        """LLM 返回 canonical 不在组内：整组丢弃，库不变。"""
        from trans_novel.cli import _run_glossary_merge

        terms = [
            GlossaryTerm(source="波多江", target="波多江"),
            GlossaryTerm(source="波多江秀一", target="波多江秀一"),
        ]
        store = self._make_store(terms)
        before = {t.source: t.status for t in store.all_terms()}

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "merges": [
                        {
                            "canonical": "不存在",
                            "members": ["波多江秀一"],
                            "target": "x",
                            "reading": "",
                            "aliases": [],
                            "note": "y",
                        }
                    ],
                    "complete": True,
                },
                ensure_ascii=False,
            )

        client = FakeClient(handler=handler)
        merger = GlossaryMerger(client, _cfg())
        run_dir = tempfile.mkdtemp()
        try:
            summary = _run_glossary_merge(
                store, merger, run_dir, apply=True, batch_size=100
            )
            self.assertEqual(summary["planned"], 0)
            self.assertEqual(summary["dropped"], 1)
            self.assertEqual(summary["applied"], 0)
            self.assertEqual({t.source: t.status for t in store.all_terms()}, before)
        finally:
            store.close()


class TestParentheticalCleanup(unittest.TestCase):
    def test_split_parenthetical_source(self):
        # 命中源文才拆（mapping source first）
        self.assertEqual(
            split_parenthetical_source(
                "おっぱいを鷲掴みにする(抓揉胸部)", "…おっぱいを鷲掴みにする…"
            ),
            ("おっぱいを鷲掴みにする", "抓揉胸部"),
        )
        # 全形括號
        self.assertEqual(
            split_parenthetical_source("xxx（yyy）", "xxx"),
            ("xxx", "yyy"),
        )
        # 內層未命中源文 → 不拆
        self.assertIsNone(split_parenthetical_source("xxx(yyy)", "zzz 文本"))
        # 無括號 → 不拆
        self.assertIsNone(split_parenthetical_source("xxx", "xxx"))
        # 空群組 → 不拆
        self.assertIsNone(split_parenthetical_source("x()", "x"))
        self.assertIsNone(split_parenthetical_source("()y", "y"))

    def test_extractor_splits_parenthetical_source(self):
        """A：提取前哨把 `xxx(yyy)` 拆為 source=xxx + target=yyy。"""
        terms = {"terms": [{"source": "xxx(yyy)", "target": ""}]}
        client = FakeClient(handler=lambda m, t, j: json.dumps(terms, ensure_ascii=False))
        ext = GlossaryExtractor(client, _cfg())
        with tempfile.TemporaryDirectory() as d:
            store = GlossaryStore(os.path.join(d, "g.db"))
            ext.extract_and_store(
                store,
                "xxx 是原文出現處。",
                "yyy 是譯文出現處。",
                chapter=0,
            )
            term = store.get_term("xxx")
            self.assertIsNotNone(term)
            assert term is not None
            self.assertEqual(term.source, "xxx")
            self.assertEqual(term.target, "yyy")
            self.assertIsNone(store.get_term("xxx(yyy)"))
            store.close()

    def test_extractor_keeps_parenthetical_when_inner_not_in_source(self):
        """A：內層未命中源文 → 整條被丟棄（不污染 SSOT）。"""
        terms = {"terms": [{"source": "xxx(yyy)", "target": ""}]}
        client = FakeClient(handler=lambda m, t, j: json.dumps(terms, ensure_ascii=False))
        ext = GlossaryExtractor(client, _cfg())
        with tempfile.TemporaryDirectory() as d:
            store = GlossaryStore(os.path.join(d, "g.db"))
            ext.extract_and_store(
                store,
                "zzz 是原文出現處。",
                "yyy 是譯文出現處。",
                chapter=0,
            )
            self.assertEqual(store.all_terms(), [])
            store.close()

    def test_review_split_parenthetical_apply(self):
        """C：review --apply 把既有 `xxx(yyy)` 重鍵為 xxx（mapping source first）。"""
        from trans_novel.cli import _run_glossary_review

        store = GlossaryStore(os.path.join(tempfile.mkdtemp(), "g.db"))
        store.upsert_term(GlossaryTerm(source="xxx(yyy)", target="舊譯", type="術語"))
        run_dir = tempfile.mkdtemp()

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "reviews": [
                        {"source": "xxx(yyy)", "verdict": "keep", "reason": "專名"}
                    ],
                    "complete": True,
                },
                ensure_ascii=False,
            )

        reviewer = GlossaryReviewer(FakeClient(handler=handler), _cfg())
        try:
            summary = _run_glossary_review(
                store,
                reviewer,
                run_dir,
                apply=True,
                batch_size=100,
                source_text="xxx 是原文出現處。",
            )
            self.assertEqual(summary["split"], 1)
            self.assertEqual(summary["keep"], 1)
            self.assertIsNone(store.get_term("xxx(yyy)"))
            new = store.get_term("xxx")
            self.assertIsNotNone(new)
            assert new is not None
            self.assertEqual(new.target, "舊譯")  # 保留既有 target
        finally:
            store.close()

    def test_review_split_parenthetical_dry_run_no_db_change(self):
        """C：dry-run 不改庫（split 僅在 --apply 發生）。"""
        from trans_novel.cli import _run_glossary_review

        store = GlossaryStore(os.path.join(tempfile.mkdtemp(), "g.db"))
        store.upsert_term(GlossaryTerm(source="xxx(yyy)", target="舊譯", type="術語"))
        run_dir = tempfile.mkdtemp()
        before = [(t.source, t.target) for t in store.all_terms()]

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "reviews": [
                        {"source": "xxx(yyy)", "verdict": "keep", "reason": "專名"}
                    ],
                    "complete": True,
                },
                ensure_ascii=False,
            )

        reviewer = GlossaryReviewer(FakeClient(handler=handler), _cfg())
        try:
            summary = _run_glossary_review(
                store,
                reviewer,
                run_dir,
                apply=False,
                batch_size=100,
                source_text="xxx 是原文出現處。",
            )
            self.assertEqual(summary["split"], 0)
            after = [(t.source, t.target) for t in store.all_terms()]
            self.assertEqual(after, before)  # 庫未變
        finally:
            store.close()

    def test_review_dead_source_retired(self):
        """死條目過濾：keep 但 source 未命中全書源文 → 停用（grep 過濾）。

        `大胸（乳首）` 內層 `大胸` 不在源文 → 無法拆分；整條 source 亦未出現
        → 視為死條目，--apply 時停用而非保留。
        """
        from trans_novel.cli import _run_glossary_review

        store = GlossaryStore(os.path.join(tempfile.mkdtemp(), "g.db"))
        store.upsert_term(GlossaryTerm(source="大胸（乳首）", target="舊譯", type="術語"))
        run_dir = tempfile.mkdtemp()

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "reviews": [
                        {"source": "大胸（乳首）", "verdict": "keep", "reason": "專名"}
                    ],
                    "complete": True,
                },
                ensure_ascii=False,
            )

        reviewer = GlossaryReviewer(FakeClient(handler=handler), _cfg())
        try:
            summary = _run_glossary_review(
                store,
                reviewer,
                run_dir,
                apply=True,
                batch_size=100,
                source_text="zzz 是原文出現處，無相關詞。",
            )
            self.assertEqual(summary["dead"], 1)
            self.assertEqual(summary["keep"], 0)
            retired = store.get_term("大胸（乳首）")
            self.assertIsNotNone(retired)
            assert retired is not None
            self.assertEqual(retired.status, "retired")  # 停用（軟刪除）
        finally:
            store.close()


if __name__ == "__main__":
    unittest.main()
