"""逐章证据分层归并（character.json/term.json 暂存 + 终局逐角色 LLM merge + digest 稳定重跑）。

覆盖：
- ``drop_unknown`` 纯函数（「不明」/空值预滤波，递归巢状）。
- RunStore character.json/term.json 暂存 round-trip（原子写）。
- ``_accumulate_evidence`` 纯 Python derive（first-wins identity + rich 收集非「不明」）。
- ``merge_character_bible``（fake LLM）：rich 欄位保留、失败回退抽样 entry、source 身份绑定。
- ``_finalize_bible`` digest 驱动：证据不变 → 不重 merge、逐位元不变；证据变 → 只重 merge 受影响角色。
- 翻译 prompt 注入 rich 角色圣经（age/sexual cues/illustrate_reference）。
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from tests.fake_llm import routing_handler
from tests.sample_data import write_sample_txt
from trans_novel.agents.analyzer import Analyzer, drop_unknown
from trans_novel.config import Config
from trans_novel.ingest.models import Chapter
from trans_novel.llm.providers.fake import FakeClient
from trans_novel.pipeline.orchestrator import Orchestrator
from trans_novel.pipeline.runstore import RunStore
from trans_novel.pipeline.understanding import UnderstandingService


def _config(state_dir: str) -> Config:
    return Config.from_dict(
        {
            "language": {"source": "ja", "target": "zh"},
            "llm": {
                "provider": "fake",
                "tiers": {"strong": {"model": "p"}, "cheap": {"model": "f"}},
            },
            "segment": {"max_chars_per_batch": 1800},
            "pipeline": {
                "review": True,
                "backtranslate_sample": 0.0,
                "consistency_qa": True,
            },
            "paths": {"state_dir": state_dir},
        }
    )


class TestDropUnknown(unittest.TestCase):
    """「不明」/空值预滤波纯函数。"""

    def test_drops_unknown_and_empty(self):
        self.assertIsNone(drop_unknown("不明"))
        self.assertIsNone(drop_unknown("   "))
        self.assertIsNone(drop_unknown(""))
        self.assertIsNone(drop_unknown(None))
        self.assertEqual(drop_unknown(" 有值 "), "有值")

    def test_recursive_nested(self):
        value = {
            "hair": "不明",
            "face": "五官端正",
            "body": {"height": "不明", "weight": "60kg"},
            "tags": ["不明", "男", ""],
        }
        out = drop_unknown(value)
        self.assertEqual(
            out,
            {"face": "五官端正", "body": {"weight": "60kg"}, "tags": ["男"]},
        )

    def test_nested_all_unknown_returns_none(self):
        self.assertIsNone(drop_unknown({"hair": "不明", "body": {"x": "不明"}}))

    def test_scalar_preserved(self):
        self.assertEqual(drop_unknown(0), 0)
        self.assertEqual(drop_unknown(1.5), 1.5)
        self.assertEqual(drop_unknown(False), False)


class TestRunStoreStaging(unittest.TestCase):
    """character.json / term.json 暂存 round-trip。"""

    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            store = RunStore(os.path.join(d, "state"))
            self.assertEqual(store.load_character_evidence(), {})
            self.assertEqual(store.load_term_evidence(), {})
            store.save_character_evidence(0, [{"source": "綾小路", "target": "绫小路"}])
            store.save_character_evidence(1, [{"source": "堀北", "target": "堀北"}])
            store.save_term_evidence(0, [{"source": "魔法", "target": "魔法"}])
            data = store.load_character_evidence()
            self.assertEqual(set(data), {"0", "1"})
            self.assertEqual(data["0"][0]["source"], "綾小路")
            self.assertEqual(store.load_term_evidence()["0"][0]["source"], "魔法")
            # 幂等覆写该章
            store.save_character_evidence(0, [{"source": "新角色", "target": "新"}])
            self.assertEqual(store.load_character_evidence()["0"][0]["source"], "新角色")
            self.assertEqual(store.load_character_evidence()["1"][0]["source"], "堀北")


class TestAccumulateEvidence(unittest.TestCase):
    """纯 Python derive 累积 merged {character/term}（零 LLM）。"""

    def test_accumulate_characters_and_terms(self):
        character_data = {
            "0": [
                {"source": "綾小路", "target": "绫小路", "gender": "男", "age": "不明"},
                {"source": "堀北", "target": "堀北", "gender": "女", "note": "冷靜"},
            ],
            "1": [
                {"source": "綾小路", "target": "绫小路", "note": "主角", "age": "18岁"},
            ],
        }
        term_data = {
            "0": [{"source": "魔法", "target": "魔法", "type": "术语"}],
        }
        chars, terms = UnderstandingService._accumulate_evidence(character_data, term_data)
        by_source = {c["source"]: c for c in chars}
        # identity first-wins + rich 收集非「不明」值
        self.assertEqual(by_source["綾小路"]["gender"], "男")
        self.assertEqual(by_source["綾小路"]["age"], "18岁")  # 跳过「不明」，取有值者
        self.assertEqual(by_source["綾小路"]["note"], "主角")
        self.assertEqual(by_source["堀北"]["gender"], "女")
        self.assertEqual({t["source"] for t in terms}, {"魔法"})

    def test_empty_no_crash(self):
        chars, terms = UnderstandingService._accumulate_evidence({}, {})
        self.assertEqual(chars, [])
        self.assertEqual(terms, [])


class TestMergeCharacterBible(unittest.TestCase):
    """逐角色 strong LLM 归并。"""

    def test_merge_populates_rich_fields(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = _config(os.path.join(d, "state"))
            client = FakeClient(handler=routing_handler)
            analyzer = Analyzer(client, cfg)
            sampling = {"source": "綾小路", "target": "绫小路", "gender": "男", "note": "主角"}
            chapter_evidence = [
                {"source": "綾小路", "target": "绫小路", "age": "18岁"},
            ]
            merged = analyzer.merge_character_bible("綾小路", sampling, chapter_evidence)
            self.assertEqual(merged["source"], "綾小路")  # 身份绑定
            self.assertEqual(merged["gender"], "男")
            self.assertEqual(merged["age"], "18岁")
            self.assertEqual(merged["sexual_excitation_cues"], "视觉刺激")
            self.assertEqual(merged["illustrate_reference"]["hair"], "长发")

    def test_no_evidence_returns_sampling(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = _config(os.path.join(d, "state"))
            analyzer = Analyzer(FakeClient(handler=routing_handler), cfg)
            sampling = {"source": "綾小路", "target": "绫小路", "note": "主角"}
            merged = analyzer.merge_character_bible("綾小路", sampling, [])
            self.assertEqual(merged, sampling)

    def test_failure_falls_back_to_sampling(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = _config(os.path.join(d, "state"))

            def fail_merge(messages, tier, json_mode):
                if "逐角色" in messages[0]["content"]:
                    raise RuntimeError("merge failure")
                return routing_handler(messages, tier, json_mode)

            analyzer = Analyzer(FakeClient(handler=fail_merge), cfg)
            sampling = {"source": "綾小路", "target": "绫小路", "note": "主角"}
            merged = analyzer.merge_character_bible(
                "綾小路", sampling, [{"source": "綾小路", "age": "18岁"}]
            )
            self.assertEqual(merged, sampling)  # 回退抽样 entry，不中断

    def test_unknown_does_not_overwrite_sampling_value(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = _config(os.path.join(d, "state"))

            def unknown_merge(messages, tier, json_mode):
                if "逐角色" in messages[0]["content"]:
                    return json.dumps(
                        {
                            "source": "綾小路",
                            "target": "绫小路",
                            "age": "不明",
                            "sexual_excitation_cues": "不明",
                        },
                        ensure_ascii=False,
                    )
                return routing_handler(messages, tier, json_mode)

            analyzer = Analyzer(FakeClient(handler=unknown_merge), cfg)
            sampling = {
                "source": "綾小路",
                "target": "绫小路",
                "age": "17岁",
                "sexual_excitation_cues": "視覺刺激",
            }
            merged = analyzer.merge_character_bible("綾小路", sampling, [{"source": "綾小路"}])
            # 「不明」视为 absence，优先保留抽样有值者
            self.assertEqual(merged["age"], "17岁")
            self.assertEqual(merged["sexual_excitation_cues"], "視覺刺激")

    def test_llm_omission_preserves_chapter_evidence(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = _config(os.path.join(d, "state"))

            def sparse_merge(messages, tier, json_mode):
                if "逐角色" in messages[0]["content"]:
                    return json.dumps({"source": "綾小路", "target": "绫小路"}, ensure_ascii=False)
                return routing_handler(messages, tier, json_mode)

            analyzer = Analyzer(FakeClient(handler=sparse_merge), cfg)
            merged = analyzer.merge_character_bible(
                "綾小路",
                {"source": "綾小路", "target": "绫小路"},
                [{"source": "綾小路", "age": "18岁", "illustrate_reference": {"hair": "黑发"}}],
            )
            self.assertEqual(merged["age"], "18岁")
            self.assertEqual(merged["illustrate_reference"], {"hair": "黑发"})


class TestFinalizeBibleDigest(unittest.TestCase):
    """终局 digest 驱动：稳定重跑逐位元不变、证据变只重 merge 受影响角色。"""

    def test_stable_rerun_byte_identical_no_merge(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = _config(os.path.join(d, "state"))
            store = RunStore(os.path.join(d, "state"))
            # 抽样圣经 + 章节证据
            analysis = {
                "characters": [{"source": "綾小路", "target": "绫小路", "note": "主角"}],
                "terms": [],
            }
            store.save_analysis(analysis)
            store.save_character_evidence(
                0, [{"source": "綾小路", "target": "绫小路", "age": "18岁"}]
            )
            store.save_term_evidence(0, [])
            chapters = [{"index": 0}]
            loaded = {0: self._chapter_with_analysis()}

            client = FakeClient(handler=routing_handler)
            orch = Orchestrator(cfg, client=client)
            book_brief = orch.analyzer.style_brief(analysis)
            UnderstandingService(orch._runtime)._finalize_bible(store, analysis, loaded, chapters, book_brief)
            first = store.load_analysis() or {}

            # 稳定重跑：digest 命中 → 不重 merge、analysis.json 逐位元不变
            calls_before = len(client.calls)
            analysis2 = store.load_analysis() or {}
            UnderstandingService(orch._runtime)._finalize_bible(store, analysis2, loaded, chapters, book_brief)
            self.assertEqual(len(client.calls), calls_before)  # 零 LLM
            self.assertEqual(store.load_analysis(), first)  # 逐位元不变

    def test_evidence_change_remerges_affected_character(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = _config(os.path.join(d, "state"))
            store = RunStore(os.path.join(d, "state"))
            analysis = {
                "characters": [{"source": "綾小路", "target": "绫小路", "note": "主角"}],
                "terms": [],
            }
            store.save_analysis(analysis)
            store.save_character_evidence(
                0, [{"source": "綾小路", "target": "绫小路", "age": "18岁"}]
            )
            store.save_term_evidence(0, [])
            chapters = [{"index": 0}]
            loaded = {0: self._chapter_with_analysis()}

            client = FakeClient(handler=routing_handler)
            orch = Orchestrator(cfg, client=client)
            book_brief = orch.analyzer.style_brief(analysis)
            UnderstandingService(orch._runtime)._finalize_bible(store, analysis, loaded, chapters, book_brief)

            # 证据变更（新章证据加入）→ digest 异 → 重 merge
            store.save_character_evidence(
                1, [{"source": "綾小路", "target": "绫小路", "age": "19岁"}]
            )
            calls_before = len(client.calls)
            analysis2 = store.load_analysis() or {}
            UnderstandingService(orch._runtime)._finalize_bible(store, analysis2, loaded, chapters, book_brief)
            self.assertGreater(len(client.calls), calls_before)  # 重 merge

    def test_removed_evidence_character_is_removed_from_bible(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = _config(os.path.join(d, "state"))
            store = RunStore(os.path.join(d, "state"))
            analysis = {
                "characters": [
                    {"source": "綾小路", "target": "绫小路"},
                    {"source": "堀北", "target": "堀北"},
                ],
                "terms": [],
            }
            store.save_analysis(analysis)
            store.save_character_evidence(0, [{"source": "綾小路", "target": "绫小路"}])
            store.save_term_evidence(0, [])
            orch = Orchestrator(cfg, client=FakeClient(handler=routing_handler))
            loaded = {0: self._chapter_with_analysis()}
            UnderstandingService(orch._runtime)._finalize_bible(store, analysis, loaded, [{"index": 0}], "")
            saved = store.load_analysis() or {}
            self.assertEqual([c["source"] for c in saved["characters"]], ["綾小路", "堀北"])

            saved["sampling_characters"] = {"綾小路": {"source": "綾小路", "target": "绫小路"}}
            store.save_analysis(saved)
            UnderstandingService(orch._runtime)._finalize_bible(store, store.load_analysis() or {}, loaded, [{"index": 0}], "")
            self.assertEqual(
                [c["source"] for c in (store.load_analysis() or {})["characters"]], ["綾小路"]
            )

    def test_staging_chapter_key_sets_final_first_chapter(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = _config(os.path.join(d, "state"))
            store = RunStore(os.path.join(d, "state"))
            analysis = {"characters": [], "terms": []}
            store.save_character_evidence(3, [{"source": "綾小路", "target": "绫小路"}])
            store.save_term_evidence(4, [{"source": "魔法", "target": "魔法", "type": "术语"}])
            orch = Orchestrator(cfg, client=FakeClient(handler=routing_handler))
            loaded = {3: self._chapter_with_analysis()}
            UnderstandingService(orch._runtime)._finalize_bible(store, analysis, loaded, [{"index": 3}], "")
            saved = store.load_analysis() or {}
            self.assertEqual(saved["characters"][0]["first_chapter"], 3)
            self.assertEqual(saved["terms"][0]["first_chapter"], 4)

    def _chapter_with_analysis(self) -> Chapter:
        return Chapter(
            index=0,
            title="",
            source="",
            segments=[],
            meta={"chapter_analysis": {"characters": [], "terms": [], "style_note": ""}},
        )


class TestEndToEnd(unittest.TestCase):
    """端到端：跑完整管线，验证暂存文件、digest、rich 圣经注入翻译。"""

    def test_pipeline_stages_and_injects_rich_bible(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = _config(os.path.join(d, "state"))
            client = FakeClient(handler=routing_handler)
            store = Orchestrator(cfg, client=client).run(txt)

            # character.json / term.json 暂存存在
            self.assertTrue(os.path.isfile(store.character_path))
            self.assertTrue(os.path.isfile(store.term_path))
            self.assertTrue(store.load_character_evidence())

            # analysis.json 含 digest 与 rich 圣经
            analysis = store.load_analysis() or {}
            self.assertIn("characters_digest", analysis)
            self.assertIn("terms_digest", analysis)
            self.assertTrue(analysis.get("characters"))

            # 翻译 prompt 注入 rich 角色圣经
            user = self._translate_user(client.calls)
            self.assertIn("【角色圣经（rich）】", user)

    def _translate_user(self, calls) -> str:
        for c in reversed(calls):
            if "文学翻译" in c["messages"][0]["content"]:
                return c["messages"][-1]["content"]
        return ""


if __name__ == "__main__":
    unittest.main()
