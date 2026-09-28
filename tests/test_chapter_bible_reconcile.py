"""逐章证据增量归并回 book-scope bible（option C）单元测试。

覆盖 design §7：
- 增量归并仅对「新 source / 证据变化 source」触发 LLM merge（digest 门控）。
- 既有 bible 条目 rich 字段不被覆写（保留既有 canonical / gender 等）。
- `_render_accumulated` 优先渲染归并后的 bible，bible 为空时退化为 raw 证据。
- 证据不变时幂等（无额外 merge 调用）。
"""

from __future__ import annotations

import os
import tempfile
import unittest

from tests.fake_llm import routing_handler
from trans_novel.config import Config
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


class TestChapterBibleReconcile(unittest.TestCase):
    def _orch_and_store(self):
        d = tempfile.mkdtemp()
        cfg = _config(os.path.join(d, "state"))
        orch = Orchestrator(cfg, client=FakeClient(handler=routing_handler))
        store = RunStore(os.path.join(d, "state", "book"))
        return orch, store

    def test_incremental_reconcile_only_merges_new_sources(self):
        """digest 门控：既有 source 证据不变 → 不 merge；仅新 source 触发一次 merge。"""
        orch, store = self._orch_and_store()

        sampling_a = {"source": "A", "target": "甲", "gender": "男"}
        store.save_analysis(
            {
                "characters": [sampling_a],
                "characters_digest": {},
                "sampling_characters": {"A": sampling_a},
                "terms": [],
            }
        )
        # 第 0 章证据：仅 A
        store.save_character_evidence(0, [{"source": "A", "target": "甲"}])

        calls: list[str] = []

        def fake_canonicalize(
            sampling_chars,
            sampling_terms,
            char_sources,
            term_sources,
            glossary_aliases,
            existing,
            book_brief="",
            drop_speech_marks=False,
        ):
            return {
                "characters": {s: {"aliases": []} for s in char_sources},
                "terms": {s: {"aliases": []} for s in term_sources},
            }

        def fake_merge(source, sampling_entry, chapter_evidence, aliases, book_brief="", fallback_out=None):
            calls.append(source)
            return (
                {
                    "source": source,
                    "target": {"A": "甲", "B": "乙"}[source],
                    "gender": {"A": "男", "B": "女"}[source],
                },
                [],
            )

        orch.analyzer.canonicalize_sources = fake_canonicalize
        orch.analyzer.vote_merge_character = fake_merge
        # 第一轮：仅 A 证据 → A 为新 source，merge 一次（并落盘正确 digest）
        UnderstandingService(orch._runtime)._incremental_reconcile(store, "（无）")
        self.assertEqual(calls, ["A"])

        # 第二轮：新增 B 证据 → 仅 B 触发 merge；A 证据未变被 digest 门控跳过
        store.save_character_evidence(1, [{"source": "B", "target": "乙"}])
        UnderstandingService(orch._runtime)._incremental_reconcile(store, "（无）")
        second_new = calls[1:]
        self.assertEqual(second_new, ["B"])

        analysis = store.load_analysis() or {}
        chars = {c["source"]: c for c in analysis.get("characters", [])}
        self.assertIn("A", chars)
        self.assertIn("B", chars)
        # 既有 A 的 rich 字段（gender 男）未被覆写
        self.assertEqual(chars["A"]["gender"], "男")
        self.assertEqual(chars["B"]["gender"], "女")
        # digest 已记录新 source
        self.assertIn("B", analysis.get("characters_digest", {}))

    def test_incremental_reconcile_idempotent_on_unchanged_evidence(self):
        """证据不变时二次调用不产生额外 merge（digest 命中）。"""
        orch, store = self._orch_and_store()
        store.save_analysis(
            {
                "characters": [{"source": "A", "target": "甲", "gender": "男"}],
                "characters_digest": {},
                "sampling_characters": {"A": {"source": "A", "target": "甲", "gender": "男"}},
                "terms": [],
            }
        )
        store.save_character_evidence(0, [{"source": "A", "target": "甲"}])

        calls: list[str] = []

        def fake_canonicalize(
            sampling_chars,
            sampling_terms,
            char_sources,
            term_sources,
            glossary_aliases,
            existing,
            book_brief="",
            drop_speech_marks=False,
        ):
            return {
                "characters": {s: {"aliases": []} for s in char_sources},
                "terms": {s: {"aliases": []} for s in term_sources},
            }

        def fake_merge(source, sampling_entry, chapter_evidence, aliases, book_brief="", fallback_out=None):
            calls.append(source)
            return ({"source": source, "target": "甲", "gender": "男"}, [])

        orch.analyzer.canonicalize_sources = fake_canonicalize
        orch.analyzer.vote_merge_character = fake_merge
        UnderstandingService(orch._runtime)._incremental_reconcile(store, "（无）")
        first = list(calls)
        UnderstandingService(orch._runtime)._incremental_reconcile(store, "（无）")
        # 第二次证据未变 → 零额外 merge
        self.assertEqual(calls, first)

    def test_render_accumulated_prefers_bible_over_raw_evidence(self):
        """有 bible 时渲染 bible（身份映射，无 gender）；bible 为空时退化为 raw 证据。"""
        orch, store = self._orch_and_store()

        # 无 bible → 退化 raw 证据
        store.save_character_evidence(0, [{"source": "A", "target": "甲"}])
        out_fallback = UnderstandingService(orch._runtime)._render_accumulated(store)
        self.assertIn("甲", out_fallback)

        # 注入 bible（含 gender，但渲染只取身份映射）
        store.save_analysis(
            {"characters": [{"source": "A", "target": "甲", "gender": "男"}], "terms": []}
        )
        out_bible = UnderstandingService(orch._runtime)._render_accumulated(store)
        self.assertIn("甲", out_bible)
        self.assertNotIn("男", out_bible)  # gender 不再渲染

    def test_finalize_bible_uses_shared_core(self):
        """终局归并复用 _reconcile_bible 核心：新 source 触发一次 merge，返回 merged 计数。"""
        orch, store = self._orch_and_store()
        store.save_analysis(
            {
                "characters": [{"source": "A", "target": "甲"}],
                "characters_digest": {},
                "sampling_characters": {"A": {"source": "A", "target": "甲"}},
                "terms": [],
            }
        )
        store.save_character_evidence(0, [{"source": "A", "target": "甲"}])

        merged: list[str] = []

        def fake_canonicalize(
            sampling_chars,
            sampling_terms,
            char_sources,
            term_sources,
            glossary_aliases,
            existing,
            book_brief="",
            drop_speech_marks=False,
        ):
            return {
                "characters": {s: {"aliases": []} for s in char_sources},
                "terms": {s: {"aliases": []} for s in term_sources},
            }

        def fake_merge(source, sampling_entry, chapter_evidence, aliases, book_brief="", fallback_out=None):
            merged.append(source)
            return ({"source": source, "target": "甲"}, [])

        orch.analyzer.canonicalize_sources = fake_canonicalize
        orch.analyzer.vote_merge_character = fake_merge
        UnderstandingService(orch._runtime)._finalize_bible(store, store.load_analysis() or {}, {}, [], "（无）")
        # 终局归并同样仅 merge 变化 source（此处 A 为新 → 一次）
        self.assertEqual(merged, ["A"])
        analysis = store.load_analysis() or {}
        self.assertEqual([c["source"] for c in analysis.get("characters", [])], ["A"])

    def test_poc_stable_rerun_zero_votes_and_alias_feedback(self):
        """POC R2/R3：穩定重跑（證據不變）rich vote=0；別名回饋不空；manual 條目不變。"""
        orch, store = self._orch_and_store()
        sampling_a = {"source": "A", "target": "甲", "gender": "男"}
        store.save_analysis(
            {
                "characters": [
                    {"source": "A", "target": "甲", "gender": "男", "manual": True, "aliases": ["A-alias"]}
                ],
                "characters_digest": {},
                "sampling_characters": {"A": sampling_a},
                "terms": [],
            }
        )
        store.save_character_evidence(0, [{"source": "A", "target": "甲"}])

        calls: list[str] = []

        def fake_canonicalize(
            sampling_chars,
            sampling_terms,
            char_sources,
            term_sources,
            glossary_aliases,
            existing,
            book_brief="",
            drop_speech_marks=False,
        ):
            chars = {s: ({"aliases": ["A-alias"]} if s == "A" else {"aliases": []}) for s in char_sources}
            terms = {s: {"aliases": []} for s in term_sources}
            return {"characters": chars, "terms": terms}

        def fake_merge(source, sampling_entry, chapter_evidence, aliases, book_brief="", fallback_out=None):
            calls.append(source)
            return ({"source": source, "target": "甲", "gender": "男", "aliases": aliases}, [])

        orch.analyzer.canonicalize_sources = fake_canonicalize
        orch.analyzer.vote_merge_character = fake_merge

        # 首次：A 為新 source → merge 一次（rich vote 發生）
        UnderstandingService(orch._runtime)._incremental_reconcile(store, "（无）")
        first_calls = list(calls)
        self.assertEqual(first_calls, ["A"])

        # 穩定重跑（證據不變）→ 零額外 merge（rich vote=0）
        UnderstandingService(orch._runtime)._incremental_reconcile(store, "（无）")
        self.assertEqual(calls, first_calls)

        # 別名回饋不空：_render_accumulated 渲染含 alias
        rendered = UnderstandingService(orch._runtime)._render_accumulated(store)
        self.assertIn("A-alias", rendered)

        # manual 不變：manual=True 條目的 alias 內容未被覆寫
        analysis = store.load_analysis() or {}
        chars = {c["source"]: c for c in analysis.get("characters", [])}
        self.assertTrue(chars["A"].get("manual"))
        self.assertEqual(chars["A"]["aliases"], ["A-alias"])


if __name__ == "__main__":
    unittest.main()
