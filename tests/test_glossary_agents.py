"""分析器 / 术语抽取 / 滚动上下文 的测试（离线）。"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unittest

from trans_novel.agents.analyzer import Analyzer
from trans_novel.config import Config
from trans_novel.glossary.extractor import (
    GlossaryExtractor,
    TranslatedSegmentEvidence,
)
from trans_novel.glossary.refiner import Refiner
from trans_novel.glossary.store import GlossaryStore, GlossaryTerm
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
                "本批原文。",
                "本批译文。",
                chapter=0,
                source_corpus="唯一术语只出现一次。重复术语出现，然后重复术语再次出现。",
            )

            self.assertEqual(len(store.all_terms()), 2)
            store.close()

        self.assertEqual(len(prompts_seen), 1)
        self.assertNotIn("唯一术语 → 唯一译法", prompts_seen[0])
        self.assertIn("重复术语 → 重复译法", prompts_seen[0])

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


if __name__ == "__main__":
    unittest.main()
