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
from trans_novel.agents.analyzer import Analyzer, _rich_candidates, drop_unknown
from trans_novel.config import Config
from trans_novel.ingest.models import Chapter, Segment
from trans_novel.llm.providers.fake import FakeClient
from trans_novel.pipeline import character_identity
from trans_novel.pipeline.orchestrator import Orchestrator
from trans_novel.pipeline.runstore import RunStore
from trans_novel.pipeline.understanding import UnderstandingRunOptions, UnderstandingService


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

    def test_poc_stable_rerun_zero_rich_votes(self):
        """POC R2：穩定重跑（證據不變）rich vote=0（角色 rich vote + 術語 rich vote 皆 0）。"""
        with tempfile.TemporaryDirectory() as d:
            cfg = _config(os.path.join(d, "state"))
            store = RunStore(os.path.join(d, "state"))
            analysis = {
                "characters": [{"source": "綾小路", "target": "绫小路", "note": "主角"}],
                "terms": [{"source": "魔法", "target": "魔法", "type": "术语"}],
            }
            store.save_analysis(analysis)
            store.save_character_evidence(0, [{"source": "綾小路", "target": "绫小路", "age": "18岁", "first_chapter": 0}])
            # 術語證據跨 ≥2 章 → 觸發術語 rich vote（多章術語走 vote_merge_term）
            store.save_term_evidence(0, [{"source": "魔法", "target": "魔法", "type": "术语", "first_chapter": 0}])
            store.save_term_evidence(1, [{"source": "魔法", "target": "魔法", "type": "术语", "first_chapter": 1}])
            chapters = [{"index": 0}, {"index": 1}]
            loaded = {0: self._chapter_with_analysis(), 1: self._chapter_with_analysis()}

            client = FakeClient(handler=routing_handler)
            orch = Orchestrator(cfg, client=client)
            book_brief = orch.analyzer.style_brief(analysis)
            UnderstandingService(orch._runtime)._finalize_bible(store, analysis, loaded, chapters, book_brief)

            # 首次 rich vote 發生（角色 + 術語各 1 次）
            first_char_votes = len([c for c in client.calls if "角色归并" in c["messages"][0]["content"]])
            first_term_votes = len([c for c in client.calls if "术语多数投票归并" in c["messages"][0]["content"]])
            self.assertGreaterEqual(first_char_votes, 1)
            self.assertGreaterEqual(first_term_votes, 1)

            # 穩定重跑（證據不變）→ rich vote=0
            char_votes_before = len([c for c in client.calls if "角色归并" in c["messages"][0]["content"]])
            term_votes_before = len([c for c in client.calls if "术语多数投票归并" in c["messages"][0]["content"]])
            analysis2 = store.load_analysis() or {}
            UnderstandingService(orch._runtime)._finalize_bible(store, analysis2, loaded, chapters, book_brief)
            char_votes_after = len([c for c in client.calls if "角色归并" in c["messages"][0]["content"]])
            term_votes_after = len([c for c in client.calls if "术语多数投票归并" in c["messages"][0]["content"]])
            self.assertEqual(char_votes_after, char_votes_before)  # 角色 rich vote=0
            self.assertEqual(term_votes_after, term_votes_before)  # 術語 rich vote=0

    def test_poc_final_vote_count_per_canonical(self):
        """POC R2/R3：每個 dirty canonical 至多一次成功 vote；失敗重試另計，不標記已處理。"""
        with tempfile.TemporaryDirectory() as d:
            cfg = _config(os.path.join(d, "state"))
            store = RunStore(os.path.join(d, "state"))
            analysis = {
                "characters": [{"source": "綾小路", "target": "绫小路", "note": "主角"}],
                "terms": [{"source": "魔法", "target": "魔法", "type": "术语"}],
            }
            store.save_analysis(analysis)
            store.save_character_evidence(0, [{"source": "綾小路", "target": "绫小路", "age": "18岁", "first_chapter": 0}])
            store.save_character_evidence(1, [{"source": "綾小路", "target": "绫小路", "age": "18岁", "first_chapter": 1}])
            store.save_term_evidence(0, [{"source": "魔法", "target": "魔法", "type": "术语", "first_chapter": 0}])
            store.save_term_evidence(1, [{"source": "魔法", "target": "魔法", "type": "术语", "first_chapter": 1}])
            chapters = [{"index": 0}, {"index": 1}]
            loaded = {0: self._chapter_with_analysis(), 1: self._chapter_with_analysis()}

            # 角色 vote 恒成功；術語 vote 首次失敗、重試成功。
            term_calls = {"n": 0}

            def handler(messages, tier, json_mode):
                system = messages[0]["content"]
                if "角色归并" in system:
                    return json.dumps(
                        {"source": "綾小路", "target": "绫小路", "gender": "男"},
                        ensure_ascii=False,
                    )
                if "术语多数投票归并" in system:
                    term_calls["n"] += 1
                    if term_calls["n"] == 1:
                        raise RuntimeError("term vote transient failure")
                    return json.dumps(
                        {"source": "魔法", "target": "魔法", "type": "术语"},
                        ensure_ascii=False,
                    )
                return "{}"

            client = FakeClient(handler=handler)
            orch = Orchestrator(cfg, client=client)
            book_brief = orch.analyzer.style_brief(analysis)

            # 首次終局：角色 1 次成功 vote；術語首次失敗（fallback，不寫 digest）
            UnderstandingService(orch._runtime)._finalize_bible(store, analysis, loaded, chapters, book_brief)
            char_votes_first = len([c for c in client.calls if "角色归并" in c["messages"][0]["content"]])
            self.assertEqual(char_votes_first, 1)  # 角色：至多一次成功 vote
            # 術語首次失敗 → fallback，該 canonical 不寫新 digest（保留舊 stored digest）
            analysis_after_first = store.load_analysis() or {}
            self.assertNotIn("魔法", analysis_after_first.get("terms_digest") or {})
            self.assertIn("綾小路", (analysis_after_first.get("characters_digest") or {}))

            # 重試：術語 vote 成功 → 寫 digest，該 canonical 不再 dirty
            UnderstandingService(orch._runtime)._finalize_bible(
                store, analysis_after_first, loaded, chapters, book_brief
            )
            term_votes_total = len([c for c in client.calls if "术语多数投票归并" in c["messages"][0]["content"]])
            self.assertEqual(term_votes_total, 2)  # 首次失敗 + 重試成功 = 2 次請求（重試另計）
            analysis_after_retry = store.load_analysis() or {}
            self.assertIn("魔法", analysis_after_retry.get("terms_digest") or {})  # 重試後 digest 已寫入

    def test_poc_fallback_leaves_digest_unchanged(self):
        """POC R3：錯形/source 不符 fallback 不寫新 digest（保留舊 stored digest），重跑可重試。"""
        with tempfile.TemporaryDirectory() as d:
            cfg = _config(os.path.join(d, "state"))
            store = RunStore(os.path.join(d, "state"))
            analysis = {
                "characters": [{"source": "綾小路", "target": "绫小路", "note": "主角"}],
                "terms": [],
            }
            store.save_analysis(analysis)
            store.save_character_evidence(0, [{"source": "綾小路", "target": "绫小路", "age": "18岁", "first_chapter": 0}])
            store.save_character_evidence(1, [{"source": "綾小路", "target": "绫小路", "age": "18岁", "first_chapter": 1}])
            store.save_term_evidence(0, [])
            chapters = [{"index": 0}, {"index": 1}]
            loaded = {0: self._chapter_with_analysis(), 1: self._chapter_with_analysis()}

            # 角色 vote 回多元素錯形（頂層 {"characters":[x, y]}）→ fallback，不寫 digest。
            # A2（2026-10-21）：单元素壳已解包接受，多元素壳仍 fallback。
            def malformed_handler(messages, tier, json_mode):
                system = messages[0]["content"]
                if "角色归并" in system:
                    return json.dumps(
                        {
                            "characters": [
                                {"source": "綾小路", "target": "绫小路"},
                                {"source": "綾小路", "target": "绫小路"},
                            ]
                        },
                        ensure_ascii=False,
                    )
                return "{}"

            client = FakeClient(handler=malformed_handler)
            orch = Orchestrator(cfg, client=client)
            book_brief = orch.analyzer.style_brief(analysis)
            UnderstandingService(orch._runtime)._finalize_bible(store, analysis, loaded, chapters, book_brief)
            after_first = store.load_analysis() or {}
            # 錯形 fallback → 角色不寫新 digest（保留舊 stored digest）
            self.assertNotIn("綾小路", after_first.get("characters_digest") or {})
            # fallback 條目標 retryable=True（重跑 gating 觸發重 canonicalize + 重 merge）；
            # manual 不降級（R11）。
            rec_first = next(
                c for c in after_first.get("characters", []) if c.get("source") == "綾小路"
            )
            self.assertTrue(rec_first.get("retryable"))

            # 重跑：digest 未變 → 重試（仍 fallback，仍不寫 digest）
            calls_before = len(client.calls)
            UnderstandingService(orch._runtime)._finalize_bible(
                store, after_first, loaded, chapters, book_brief
            )
            self.assertGreater(len(client.calls), calls_before)  # 重試（fallback 未標記已處理）
            after_retry = store.load_analysis() or {}
            self.assertNotIn("綾小路", after_retry.get("characters_digest") or {})  # 仍不寫 digest

    def test_a2_single_shell_unwrapped_writes_digest(self):
        """A2（2026-10-21）：单元素 ``{"characters":[x]}`` 壳解包接受 → 归并成功、写 digest；
        旧契约（POC R3）单元素壳 fallback 不写 digest——A2 根治「100% fallback 每轮全量重做」kill-loop。"""
        with tempfile.TemporaryDirectory() as d:
            cfg = _config(os.path.join(d, "state"))
            store = RunStore(os.path.join(d, "state"))
            analysis = {
                "characters": [{"source": "綾小路", "target": "绫小路", "note": "主角"}],
                "terms": [],
            }
            store.save_analysis(analysis)
            store.save_character_evidence(0, [{"source": "綾小路", "target": "绫小路", "age": "18岁", "first_chapter": 0}])
            store.save_character_evidence(1, [{"source": "綾小路", "target": "绫小路", "age": "18岁", "first_chapter": 1}])
            store.save_term_evidence(0, [])
            chapters = [{"index": 0}, {"index": 1}]
            loaded = {0: self._chapter_with_analysis(), 1: self._chapter_with_analysis()}

            # 角色 vote 回单元素壳 → A2 解包接受（非 fallback）
            def single_shell_handler(messages, tier, json_mode):
                system = messages[0]["content"]
                if "角色归并" in system:
                    return json.dumps(
                        {"characters": [{"source": "綾小路", "target": "绫小路"}]},
                        ensure_ascii=False,
                    )
                return "{}"

            client = FakeClient(handler=single_shell_handler)
            orch = Orchestrator(cfg, client=client)
            book_brief = orch.analyzer.style_brief(analysis)
            UnderstandingService(orch._runtime)._finalize_bible(store, analysis, loaded, chapters, book_brief)
            after_first = store.load_analysis() or {}
            # A2：单元素壳接受 → 归并成功 → 写 digest
            self.assertIn("綾小路", after_first.get("characters_digest") or {})
            # 非 fallback：无 retryable 旗標
            rec = next(c for c in after_first.get("characters", []) if c.get("source") == "綾小路")
            self.assertNotIn("retryable", rec)

            # 重跑：digest 命中 → 零 LLM 重投、无 fallback
            calls_before = len(client.calls)
            UnderstandingService(orch._runtime)._finalize_bible(
                store, after_first, loaded, chapters, book_brief
            )
            self.assertEqual(len(client.calls), calls_before)  # 零 LLM 调用
            after_retry = store.load_analysis() or {}
            self.assertIn("綾小路", after_retry.get("characters_digest") or {})

    def test_b2_character_remerge_capped_after_repeat_fallbacks(self):
        """B2（2026-10-21）：角色证据 digest 未变连续 ≥2 次归并失败 → 第 3 轮零 LLM，
        复用上轮 fallback 结果（R3 digest 不写语义不变，retryable 人工闭环保留）。"""
        with tempfile.TemporaryDirectory() as d:
            cfg = _config(os.path.join(d, "state"))
            store = RunStore(os.path.join(d, "state"))
            analysis = {
                "characters": [{"source": "綾小路", "target": "绫小路", "note": "主角"}],
                "terms": [],
            }
            store.save_analysis(analysis)
            store.save_character_evidence(0, [{"source": "綾小路", "target": "绫小路", "age": "18岁", "first_chapter": 0}])
            store.save_character_evidence(1, [{"source": "綾小路", "target": "绫小路", "age": "18岁", "first_chapter": 1}])
            store.save_term_evidence(0, [])
            chapters = [{"index": 0}, {"index": 1}]
            loaded = {0: self._chapter_with_analysis(), 1: self._chapter_with_analysis()}

            char_calls: list[int] = []
            cap_events: list[str] = []

            # 角色 vote 回错误 source → 系统性 fallback（触发 digest 不写）
            def wrong_source_handler(messages, tier, json_mode):
                system = messages[0]["content"]
                if "角色归并" in system:
                    char_calls.append(1)
                    return json.dumps({"source": "无关角色"}, ensure_ascii=False)
                return "{}"

            client = FakeClient(handler=wrong_source_handler)
            orch = Orchestrator(cfg, client=client)
            svc = UnderstandingService(orch._runtime)
            book_brief = orch.analyzer.style_brief(analysis)

            # 第 1 轮：fallback → streak=1，digest 不写
            svc._finalize_bible(store, analysis, loaded, chapters, book_brief)
            first = store.load_analysis() or {}
            self.assertNotIn("綾小路", first.get("characters_digest") or {})
            rec1 = next(c for c in first.get("characters", []) if c.get("source") == "綾小路")
            self.assertEqual(rec1.get("merge_fail_streak"), 1)

            # 第 2 轮：digest 仍不写 → 重投 → 再 fallback → streak=2
            svc._finalize_bible(store, first, loaded, chapters, book_brief)
            second = store.load_analysis() or {}
            rec2 = next(c for c in second.get("characters", []) if c.get("source") == "綾小路")
            self.assertEqual(rec2.get("merge_fail_streak"), 2)
            self.assertEqual(len(char_calls), 2)

            # 第 3 轮：证据未变 → 封顶零 LLM，复用既有 fallback 结果
            orig_log = store.log_event

            def recording_log(event, **data):
                if event == "bible_remerge_capped":
                    cap_events.append(data.get("kind", ""))
                return orig_log(event, **data)

            store.log_event = recording_log
            try:
                svc._finalize_bible(store, second, loaded, chapters, book_brief)
            finally:
                store.log_event = orig_log
            self.assertEqual(len(char_calls), 2)  # 第 3 轮零 LLM 角色归并
            self.assertEqual(cap_events, ["character"])
            capped = store.load_analysis() or {}
            rec3 = next(c for c in capped.get("characters", []) if c.get("source") == "綾小路")
            self.assertEqual(rec3.get("merge_fail_streak"), 2)  # 未再递增（复用）
            self.assertNotIn("綾小路", capped.get("characters_digest") or {})  # digest 仍不写

    def test_accept_path_source_form_convergence_dedups_legacy_drift_row(self):
        """2026-10-22 主上定案：接受合併時 source 正名回章源文字面 form。

        實證狀態遷移：本書 analysis 同時有 legacy 繁體 master 行（source=丁家的司機、
        target=null、aliases=[簡體]）與簡體 raw 行——接受合併後 canon 產物 source
        回歸證據字面（簡體），legacy 繁體行丟棄，且 rebuild 不得產生同 source 重複。
        """
        with tempfile.TemporaryDirectory() as d:
            cfg = _config(os.path.join(d, "state"))
            store = RunStore(os.path.join(d, "state"))
            analysis = {
                "characters": [
                    {"source": "丁家的司机", "target": "丁家的司機", "gender": "男"},
                    {"source": "丁家的司機", "target": None, "aliases": ["丁家的司机"]},
                ],
                "terms": [],
            }
            store.save_analysis(analysis)
            store.save_character_evidence(0, [{"source": "丁家的司机", "target": "丁家的司機", "age": "中年", "first_chapter": 0}])
            store.save_term_evidence(0, [])
            chapters = [{"index": 0}]
            loaded = {0: self._chapter_with_analysis()}

            accept_shell = json.dumps(
                {
                    "characters": [
                        {
                            "source": "丁家的司机",  # LLM echo 簡體字形
                            "reading": "",
                            "target": "丁家的司機",
                            "gender": "男",
                            "human": "人類",
                            "age": "中年",
                            "note": "司機",
                        }
                    ],
                    "terms": [],
                    "conflicts": [],
                },
                ensure_ascii=False,
            )

            def accept_variant_handler(messages, tier, json_mode):
                system = messages[0]["content"]
                if "角色归并" in system:
                    return accept_shell
                return "{}"

            client = FakeClient(handler=accept_variant_handler)
            orch = Orchestrator(cfg, client=client)
            svc = UnderstandingService(orch._runtime)
            book_brief = orch.analyzer.style_brief(analysis)

            svc._finalize_bible(store, analysis, loaded, chapters, book_brief)
            result = store.load_analysis() or {}
            rows = [c for c in result.get("characters", []) if "丁家" in str(c.get("source"))]
            # 恰一條：legacy 繁體行丟棄、簡體行不重複
            self.assertEqual(len(rows), 1, f"expect single converged row, got: {rows}")
            rec = rows[0]
            self.assertEqual(rec["source"], "丁家的司机")  # 源文本字面（簡體）
            self.assertEqual(rec.get("target"), "丁家的司機")
            # digest 以當輪 canon（繁體 master）記錄為允許的中間態：下一輪
            # canon 重映射為簡體後自然齊平；本斷言只鎖記錄層收斂。

    def test_variant_sample_seed_collapsed_into_current_master(self):
        """2026-10-22 字形收束：stale sampling raw（繁體）與既有 master（簡體）
        僅字形差異 → 併入 master，不自成平行 canon——否則每輪雙軌 digest、
        半收斂持續燒 merge（run6/run7 實證 26 條繁體孤兒 key）。"""
        with tempfile.TemporaryDirectory() as d:
            cfg = _config(os.path.join(d, "state"))
            store = RunStore(os.path.join(d, "state"))
            analysis = {
                "characters": [{"source": "刘若英", "target": "劉若英", "gender": "女"}],
                "terms": [],
                # 舊 cycles 殘留的繁體 sampling seed
                "sampling_characters": {"劉若英": {"source": "劉若英", "target": "劉若英"}},
            }
            store.save_analysis(analysis)
            store.save_character_evidence(0, [{"source": "刘若英", "target": "劉若英", "age": "四十", "first_chapter": 0}])
            store.save_term_evidence(0, [])
            chapters = [{"index": 0}]
            loaded = {0: self._chapter_with_analysis()}

            accept_shell = json.dumps(
                {
                    "characters": [
                        {"source": "刘若英", "reading": "", "target": "劉若英", "gender": "女", "age": "四十", "note": "歌手"}
                    ],
                    "terms": [],
                    "conflicts": [],
                },
                ensure_ascii=False,
            )

            def accept_handler(messages, tier, json_mode):
                if "角色归并" in messages[0]["content"]:
                    return accept_shell
                return "{}"

            client = FakeClient(handler=accept_handler)
            orch = Orchestrator(cfg, client=client)
            svc = UnderstandingService(orch._runtime)
            svc._finalize_bible(store, analysis, loaded, chapters, orch.analyzer.style_brief(analysis))
            result = store.load_analysis() or {}

            canons = set((result.get("characters_digest") or {}).keys())
            self.assertEqual(canons, {"刘若英"}, f"canon keys not collapsed: {canons}")
            rows = [c for c in result.get("characters", []) if "若英" in str(c.get("source"))]
            self.assertEqual(len(rows), 1, f"expect single collapsed row, got: {rows}")
            self.assertEqual(rows[0]["source"], "刘若英")
            # stale sampling seed 維持原儲存（digest 種子不動），但不再產生第二 canon
            self.assertIn("sampling_characters", result)

    def test_canonicalize_proposal_variant_master_merged_into_existing(self):
        """2026-10-22 附錄五：canonicalize LLM 自挑繁體 canonical 名（孫燕姿）→
        accept 路徑不得新建平行 master row，須併入既有簡體 master（aliases ∪），
        否則 digest key 漂擺 kill-loop 永不收斂。"""
        with tempfile.TemporaryDirectory() as d:
            cfg = _config(os.path.join(d, "state"))
            store = RunStore(os.path.join(d, "state"))
            analysis = {
                "characters": [
                    {"source": "孙燕姿", "target": "孫燕姿", "gender": "女", "note": "歌手"}
                ],
                "terms": [],
                # 舊 cycles 殘留的繁體 sampling seed誘發 LLM 提案繁體名
                "sampling_characters": {"孫燕姿": {"source": "孫燕姿", "target": "孫燕姿"}},
            }
            store.save_analysis(analysis)
            store.save_character_evidence(0, [{"source": "孙燕姿", "gender": "女", "first_chapter": 0}])
            store.save_term_evidence(0, [])
            chapters = [{"index": 0}]
            loaded = {0: self._chapter_with_analysis()}

            proposal = json.dumps(
                {
                    "characters": {
                        # LLM 自挑繁體名，把簡體既有 master 名放進 aliases
                        "孫燕姿": {"aliases": ["孙燕姿"]}
                    },
                    "terms": {},
                },
                ensure_ascii=False,
            )

            def proposal_handler(messages, tier, json_mode):
                system = messages[0]["content"]
                if "canonical 归一提案" in system:
                    return proposal
                if "角色归并" in system:
                    return json.dumps(
                        {
                            "characters": [
                                {"source": "孙燕姿", "reading": "", "target": "孫燕姿", "gender": "女", "note": "歌手"}
                            ],
                            "terms": [],
                            "conflicts": [],
                        },
                        ensure_ascii=False,
                    )
                return "{}"

            orch = Orchestrator(cfg, client=FakeClient(handler=proposal_handler))
            svc = UnderstandingService(orch._runtime)
            svc._finalize_bible(store, analysis, loaded, chapters, orch.analyzer.style_brief(analysis))
            result = store.load_analysis() or {}

            idx = character_identity.load_character_index(result)
            self.assertNotIn(
                "孫燕姿", idx, f"平行繁體 master row 不應存在: {sorted(idx)}"
            )
            rec = idx.get("孙燕姿") or {}
            self.assertIn(
                "孫燕姿", rec.get("aliases") or [], f"提案名應併為別名: {rec}"
            )
            canons = set((result.get("characters_digest") or {}).keys())
            self.assertEqual(canons, {"孙燕姿"}, f"digest 應收束於簡體 master: {canons}")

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


class TestChapterAnalysisWaveConcurrency(unittest.TestCase):
    """wave 并行：chapter_analysis_concurrency>1 时，wave 内 LLM 并发 + wave 末归并 + 下一 wave known_context 推进。"""

    def test_wave_reconcile_propagates_feedback(self):
        with tempfile.TemporaryDirectory() as d:
            state_dir = os.path.join(d, "state")
            cfg = _config(state_dir)
            cfg.pipeline.chapter_analysis_concurrency = 2
            store = RunStore(state_dir)
            store.save_analysis({"characters": [], "terms": []})
            chapters = [{"index": 0}, {"index": 1}, {"index": 2}, {"index": 3}]
            # 源文须 >= 1000 字，避免 _is_meta_chapter 跳过
            src = "綾小路は教室で本を読み、窓の外には雨が降っていた。" * 45

            def _ch(ci):
                return Chapter(
                    index=ci,
                    title="",
                    segments=[Segment(index=0, source=src)],
                    meta={},
                )

            loaded = {ci: _ch(ci) for ci in (0, 1, 2, 3)}
            client = FakeClient(handler=routing_handler)
            orch = Orchestrator(cfg, client=client)
            svc = UnderstandingService(orch._runtime)
            svc._map_chapter_evidence(loaded, chapters, store)

            # 全部 4 章都落 chapter_analysis + source_digest
            for ci in (0, 1, 2, 3):
                self.assertIn("chapter_analysis", loaded[ci].meta)
                self.assertTrue(loaded[ci].meta.get("source_digest"))
            # 暂存 4 章
            self.assertEqual(set(store.load_character_evidence()), {"0", "1", "2", "3"})

            # wave 边界：wave-1（ch 0,1）known_context 为「（无）」；
            # wave-2（ch 2,3）known_context 含 wave-1 归并的「綾小路」。
            # 精确抽取 known_context 区块（「已累积…」与「本章原文…」标记之间），
            # 避免 book_brief 等其他栏位的「（无）」干扰。
            chapter_calls = [
                c for c in client.calls if "逐章分析师" in c["messages"][0]["content"]
            ]
            self.assertEqual(len(chapter_calls), 4)
            blocks = [self._known_context_block(c["messages"][-1]["content"]) for c in chapter_calls]
            empty_ctx = [b for b in blocks if "（无）" in b]
            fed_ctx = [b for b in blocks if "綾小路" in b]
            self.assertEqual(len(empty_ctx), 2)  # wave-1（ch 0,1）
            self.assertEqual(len(fed_ctx), 2)  # wave-2（ch 2,3）

    def test_concurrency_one_sequential_feedback(self):
        """concurrency=1：逐章回饋（每章讀到全部前序章歸併結果），等價舊循序語義。

        wave=1 時章 0 空回饋、章 1..3 皆含前章歸併的「綾小路」——與 wave>1
        （wave 內各章共用同一快照）可區分。
        """
        with tempfile.TemporaryDirectory() as d:
            state_dir = os.path.join(d, "state")
            cfg = _config(state_dir)
            cfg.pipeline.chapter_analysis_concurrency = 1
            store = RunStore(state_dir)
            store.save_analysis({"characters": [], "terms": []})
            chapters = [{"index": 0}, {"index": 1}, {"index": 2}, {"index": 3}]
            # 源文须 >= 1000 字，避免 _is_meta_chapter 跳过
            src = "綾小路は教室で本を読み、窓の外には雨が降っていた。" * 45

            def _ch(ci):
                return Chapter(
                    index=ci,
                    title="",
                    segments=[Segment(index=0, source=src)],
                    meta={},
                )

            loaded = {ci: _ch(ci) for ci in (0, 1, 2, 3)}
            client = FakeClient(handler=routing_handler)
            orch = Orchestrator(cfg, client=client)
            svc = UnderstandingService(orch._runtime)
            svc._map_chapter_evidence(loaded, chapters, store)

            # R4 byte-identical：每章 meta 含 chapter_analysis + source_digest
            for ci in (0, 1, 2, 3):
                self.assertIn("chapter_analysis", loaded[ci].meta)
                self.assertTrue(loaded[ci].meta.get("source_digest"))

            # 暂存 4 章 character evidence
            self.assertEqual(set(store.load_character_evidence()), {"0", "1", "2", "3"})

            # 事件章序：book_understanding_chapter_analysis_saved 的 chapter 依序 [0,1,2,3]
            events_path = store.event_log_path
            if os.path.isfile(events_path):
                saved_events = []
                with open(events_path, encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        row = json.loads(line)
                        if row.get("event") == "book_understanding_chapter_analysis_saved":
                            saved_events.append(row.get("chapter"))
                self.assertEqual(saved_events, [0, 1, 2, 3])

            # prompt 回饋断言（保留）
            chapter_calls = [
                c for c in client.calls if "逐章分析师" in c["messages"][0]["content"]
            ]
            self.assertEqual(len(chapter_calls), 4)
            blocks = [self._known_context_block(c["messages"][-1]["content"]) for c in chapter_calls]
            self.assertEqual(sum(1 for b in blocks if "（无）" in b), 1)  # 仅章 0
            self.assertEqual(sum(1 for b in blocks if "綾小路" in b), 3)  # 章 1..3

    @staticmethod
    def _known_context_block(user: str) -> str:
        """抽取 known_context 区块：介於「已累积…知识」与「本章原文」标记之间。"""
        start_marker = "【已累积的角色/术语知识"
        end_marker = "【本章原文"
        start = user.find(start_marker)
        end = user.find(end_marker)
        if start < 0 or end < 0 or end < start:
            return ""
        return user[start:end]


class TestBuildStepGating(unittest.TestCase):
    """build() 三步開關（09-07-understand-rerunnable-xner）：skip 事件 + 零 LLM + 部分組合。

    R5：跳過的步驟記事件（extract_skipped/dialog_skipped/reduce_skipped）；
    單關任一步，其餘步驟正常跑；被跳過步驟零 LLM 請求。
    """

    SRC = "綾小路は教室で本を読み、窓の外には雨が降っていた。" * 45

    def _make(self, d: str):
        state_dir = os.path.join(d, "state")
        cfg = _config(state_dir)
        store = RunStore(state_dir)
        store.save_analysis({"characters": [], "terms": []})
        store.save_manifest({"chapters": [{"index": 0}]})
        # 源文 >= 1000 字，避免 _is_meta_chapter 跳過
        store.save_chapter(
            Chapter(index=0, title="", segments=[Segment(index=0, source=self.SRC)], meta={})
        )
        client = FakeClient(handler=routing_handler)
        orch = Orchestrator(cfg, client=client)
        svc = UnderstandingService(orch._runtime)
        return svc, store, client

    @staticmethod
    def _event_names(store: RunStore) -> list[str]:
        path = store.event_log_path
        if not os.path.isfile(path):
            return []
        names = []
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                names.append(json.loads(line).get("event"))
        return names

    def test_all_off_logs_three_skip_events_and_zero_llm(self):
        """三步全關：三個 skip 事件 + 零 LLM 請求 + 回傳既有 synopsis（空）。"""
        with tempfile.TemporaryDirectory() as d:
            svc, store, client = self._make(d)
            options = UnderstandingRunOptions(
                retry_empty_confirmed=True,
                run_extract=False,
                run_dialog=False,
                run_reduce=False,
            )
            synopsis = svc.build(store, options=options)
            events = self._event_names(store)
            for name in ("extract_skipped", "dialog_skipped", "reduce_skipped"):
                self.assertIn(name, events)
            self.assertEqual(client.calls, [])  # 零 LLM
            self.assertEqual(synopsis, "")

    def test_dialog_only_skips_extract_and_reduce(self):
        """只 dialog：extract/reduce 跳過（skip 事件 + 無 analyzer 呼叫），dialog 照跑。"""
        with tempfile.TemporaryDirectory() as d:
            svc, store, client = self._make(d)
            options = UnderstandingRunOptions(
                retry_empty_confirmed=True,
                run_extract=False,
                run_dialog=True,
                run_reduce=False,
            )
            svc.build(store, options=options)
            events = self._event_names(store)
            self.assertIn("extract_skipped", events)
            self.assertIn("reduce_skipped", events)
            self.assertIn("dialog_prefill", events)  # dialog 照跑
            # 零 analyzer 統掃呼叫（extract 被跳過）
            self.assertEqual(
                [c for c in client.calls if "逐章分析师" in c["messages"][0]["content"]], []
            )

    def test_extract_only_skips_dialog_and_reduce(self):
        """只 extract：dialog/reduce 跳過（skip 事件 + 無 dialog_prefill），統掃照跑。"""
        with tempfile.TemporaryDirectory() as d:
            svc, store, client = self._make(d)
            options = UnderstandingRunOptions(
                retry_empty_confirmed=True,
                run_extract=True,
                run_dialog=False,
                run_reduce=False,
            )
            svc.build(store, options=options)
            events = self._event_names(store)
            self.assertIn("dialog_skipped", events)
            self.assertIn("reduce_skipped", events)
            self.assertIn("book_understanding_chapter_analysis_saved", events)  # extract 照跑
            self.assertNotIn("dialog_prefill", events)
            # 統掃呼叫存在
            self.assertTrue(
                [c for c in client.calls if "逐章分析师" in c["messages"][0]["content"]]
            )


class TestRichCandidates(unittest.TestCase):
    """_rich_candidates 純 Python 高熵候選提取。"""

    def test_flat_rich_fields(self):
        evidence = [
            {"source": "綾小路", "human": "日本人", "age": "18岁", "note": "冷静"},
            {"source": "綾小路", "human": "日本人", "age": "19岁"},
            {"source": "綾小路", "human": "日本人", "age": "不明"},
        ]
        result = _rich_candidates(evidence)
        # human: "日本人" 出現 3 章
        self.assertEqual(result["human"][0]["value"], "日本人")
        self.assertEqual(result["human"][0]["count"], 3)
        self.assertEqual(result["human"][0]["chapters"], [0, 1, 2])
        # age: "18岁" 1 章, "19岁" 1 章, "不明" 被過濾
        self.assertEqual(len(result["age"]), 2)
        self.assertEqual(result["age"][0]["value"], "18岁")  # 同 count/specificity 時按 value asc
        self.assertEqual(result["age"][1]["value"], "19岁")

    def test_nested_rich_fields(self):
        evidence = [
            {"source": "堀北", "illustrate_reference": {"hair": "長髮", "skin": "白皙"}},
            {"source": "堀北", "illustrate_reference": {"hair": "長髮", "skin": "白皙"}},
            {"source": "堀北", "illustrate_reference": {"hair": "短髮"}},
        ]
        result = _rich_candidates(evidence)
        # illustrate_reference.hair: "長髮" 2 章, "短髮" 1 章
        self.assertEqual(result["illustrate_reference"]["hair"][0]["value"], "長髮")
        self.assertEqual(result["illustrate_reference"]["hair"][0]["count"], 2)
        self.assertEqual(result["illustrate_reference"]["skin"][0]["value"], "白皙")
        self.assertEqual(result["illustrate_reference"]["skin"][0]["count"], 2)

    def test_empty_evidence(self):
        result = _rich_candidates([])
        # 空證據：平鋪欄位為空清單，巢狀欄位為空 dict
        self.assertEqual(result["human"], [])
        self.assertEqual(result["illustrate_reference"], {})
        self.assertEqual(result["sexual_desire_and_arousal"], {})

    def test_unknown_values_filtered(self):
        evidence = [
            {"source": "綾小路", "age": "不明", "note": "未詳述"},
            {"source": "綾小路", "age": "18岁", "note": "冷静"},
        ]
        result = _rich_candidates(evidence)
        self.assertEqual(len(result["age"]), 1)
        self.assertEqual(result["age"][0]["value"], "18岁")
        self.assertEqual(len(result["note"]), 1)
        self.assertEqual(result["note"][0]["value"], "冷静")

    def test_first_chapter_used_as_chapter_ref(self):
        # 證據條目帶真實章序（understanding.py setdefault first_chapter）：
        # chapters 必須用真實章序而非清單位置，且同章去重。
        evidence = [
            {"source": "綾小路", "age": "18岁", "first_chapter": 7},
            {"source": "綾小路", "age": "18岁", "first_chapter": 7},
            {"source": "綾小路", "age": "19岁", "first_chapter": 12},
        ]
        result = _rich_candidates(evidence)
        self.assertEqual(result["age"][0]["value"], "18岁")
        self.assertEqual(result["age"][0]["count"], 2)
        self.assertEqual(result["age"][0]["chapters"], [7])
        self.assertEqual(result["age"][1]["chapters"], [12])


if __name__ == "__main__":
    unittest.main()
