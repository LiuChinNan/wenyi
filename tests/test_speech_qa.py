"""角色語用 QA 計數（issue 06）測試。

驗證：
- 串味段全命中計數（register 口語 + 譯文含書面腔 → 違規；target_voice 禁用詞命中 → 違規）。
- 乾淨段零誤報。
- unresolved/mixed/無說話人/無 pragmatics 檔案豁免。
- 缺資料（空輸入/長度不一）回 0，不抛錯（永不阻斷）。
- run_consistency_qa 事件接線：pragmatics_qa_finished 計數落 events.jsonl，永不阻斷。
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from unittest.mock import patch

from trans_novel.agents.speech_qa import count_pragmatics_mismatch

_CHARACTERS = [
    {
        "source": "与野",
        "target": "与野",
        "pragmatics": {
            "register": "口語、短句、自然男性青年語感",
            "target_voice": "台灣繁中自然口語；不用「您/請」",
        },
    },
    {
        "source": "OL",
        "target": "OL",
        "pragmatics": {
            "register": "丁寧、書面",
            "target_voice": "禁「您/請」",
        },
    },
    {"source": "路人", "target": "路人"},  # 無 pragmatics 檔案
]


class PragmaticsQaTest(unittest.TestCase):
    def test_colloquial_register_with_formal_text_counts(self):
        """register 含口語標記 + 譯文含書面/文言腔 → 1 次違規。"""
        count, details = count_pragmatics_mismatch(
            ["請您稍等，我馬上就來。"], ["与野"], ["auto"], _CHARACTERS
        )
        self.assertEqual(count, 1)
        self.assertEqual(details[0]["reason"], "colloquial_register_with_formal_text")

    def test_forbidden_word_in_target_voice_counts(self):
        """target_voice 含禁用詞 + 譯文含該詞 → 1 次違規。"""
        # OL 的 register 是「丁寧、書面」（無口語標記），只有 target_voice 禁用詞檢查生效
        count, details = count_pragmatics_mismatch(
            ["請您稍等。"], ["OL"], ["confirmed"], _CHARACTERS
        )
        self.assertEqual(count, 1)
        self.assertEqual(details[0]["reason"], "forbidden_word:您")

    def test_clean_segments_zero(self):
        """乾淨段零誤報。"""
        count, _ = count_pragmatics_mismatch(
            ["老子馬上就來。", "我馬上就來。"],
            ["与野", "OL"],
            ["auto", "confirmed"],
            _CHARACTERS,
        )
        self.assertEqual(count, 0)

    def test_unresolved_mixed_exempt(self):
        """unresolved/mixed/無說話人 → 豁免（0）。"""
        count, _ = count_pragmatics_mismatch(
            ["請您稍等。", "請您稍等。", "請您稍等。", "請您稍等。"],
            ["与野", "与野", "与野", None],
            ["unresolved", "mixed", "auto", "auto"],
            _CHARACTERS,
        )
        # 前兩段豁免；第三段 register 口語 + 譯文含「請」→ 1 次；第四段無說話人豁免。
        self.assertEqual(count, 1)

    def test_missing_pragmatics_file_exempt(self):
        """無 pragmatics 檔案 → 豁免（0）。"""
        count, _ = count_pragmatics_mismatch(["請您稍等。"], ["路人"], ["confirmed"], _CHARACTERS)
        self.assertEqual(count, 0)

    def test_empty_and_ragged_returns_zero(self):
        """空輸入/長度不一 → 回 0，不抛錯。"""
        self.assertEqual(count_pragmatics_mismatch([], [], [], _CHARACTERS)[0], 0)
        # 長度不一按最短截斷，不抛錯。
        count, _ = count_pragmatics_mismatch(["請您稍等。"], ["与野"], ["auto"], _CHARACTERS)
        self.assertEqual(count, 1)
        count, _ = count_pragmatics_mismatch(["請您稍等。"], [], [], _CHARACTERS)
        self.assertEqual(count, 0)


class TestPragmaticsQaEventWiring(unittest.TestCase):
    """run_consistency_qa 事件接線（issue 06 驗收）：計數落 events.jsonl、永不阻斷。"""

    def _make_store(self, state_dir):
        from trans_novel.ingest.models import Chapter, Document, Segment
        from trans_novel.pipeline.runstore import STATUS_DONE, RunStore

        store = RunStore(state_dir)
        doc = Document(
            title="t",
            source_lang="ja",
            target_lang="zh",
            fmt="txt",
            chapters=[
                Chapter(
                    index=0,
                    title="",
                    segments=[
                        # 串味段：register 口語 + 譯文含「請」→ 1 次違規
                        Segment(
                            index=0,
                            source="「ちょっと待って」",
                            target="請您稍等。",
                            kind="text",
                            meta={"speaker": "与野", "conf": 0.9, "status": "auto"},
                        ),
                        # unresolved 段豁免
                        Segment(
                            index=1,
                            source="「ふふ」",
                            target="請您稍等。",
                            kind="text",
                            meta={"speaker": None, "conf": 0.0, "status": "unresolved"},
                        ),
                    ],
                )
            ],
        )
        manifest = store.stage_document(doc)
        store.save_manifest(manifest)
        chapter = store.load_chapter(0)
        store.save_chapter_with_status(chapter, STATUS_DONE)
        store.save_analysis({"characters": _CHARACTERS, "terms": []})
        return store

    def test_run_consistency_qa_emits_pragmatics_event(self):
        """run_consistency_qa 記 pragmatics_qa_finished（計數=1）且回傳不阻斷。"""
        from trans_novel.agents.consistency import ConsistencyChecker
        from trans_novel.config import Config
        from trans_novel.llm.providers.fake import FakeClient
        from trans_novel.pipeline.review_workflow import ReviewService
        from trans_novel.pipeline.runtime import PipelineRuntime

        cfg = Config.from_dict(
            {
                "language": {"source": "ja", "target": "zh"},
                "llm": {
                    "provider": "fake",
                    "tiers": {"strong": {"model": "p"}, "cheap": {"model": "f"}},
                },
            }
        )
        with tempfile.TemporaryDirectory() as d:
            store = self._make_store(os.path.join(d, "state"))
            runtime = PipelineRuntime(cfg, client=FakeClient(handler=None))
            service = ReviewService(runtime)
            with patch.object(ConsistencyChecker, "check", return_value=[]):
                issues = service.run_consistency_qa(store)
            self.assertEqual(issues, [])
            with open(store.event_log_path, encoding="utf-8") as f:
                events = [json.loads(line) for line in f if line.strip()]
            prag_events = [e for e in events if e.get("event") == "pragmatics_qa_finished"]
            self.assertEqual(len(prag_events), 1)
            self.assertEqual(prag_events[0]["pragmatics_mismatch"], 1)

    def test_run_consistency_qa_never_blocks(self):
        """QA 永不阻斷：checker 拋錯 → 回 []，不向管線上拋（exit 0）。"""
        from trans_novel.agents.consistency import ConsistencyChecker
        from trans_novel.config import Config
        from trans_novel.llm.providers.fake import FakeClient
        from trans_novel.pipeline.review_workflow import ReviewService
        from trans_novel.pipeline.runtime import PipelineRuntime

        cfg = Config.from_dict(
            {
                "language": {"source": "ja", "target": "zh"},
                "llm": {
                    "provider": "fake",
                    "tiers": {"strong": {"model": "p"}, "cheap": {"model": "f"}},
                },
            }
        )
        with tempfile.TemporaryDirectory() as d:
            store = self._make_store(os.path.join(d, "state"))
            runtime = PipelineRuntime(cfg, client=FakeClient(handler=None))
            service = ReviewService(runtime)
            with patch.object(ConsistencyChecker, "check", side_effect=RuntimeError("qa boom")):
                issues = service.run_consistency_qa(store)
            self.assertEqual(issues, [])


if __name__ == "__main__":
    unittest.main()
