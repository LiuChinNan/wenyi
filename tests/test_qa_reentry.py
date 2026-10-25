"""QA re-entry 闸：输入未变 → 0 请求复用上次 issues（`qa/qa-*/result.json`）。

闸门三书级指纹（系统提示摘要 / ledger / 术语表指纹）+ 章级输入摘要
（`chapter_digests`，存在 QA 运行记录内）。章摘要刻意**不写** `chapters/*.json`：
Review 的只读契约由 `test_review_never_modifies_body_or_translation_state` 守门，
而 QA 是在 Review 内被调用的。
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from tests.fake_llm import routing_handler
from tests.sample_data import write_sample_txt
from trans_novel.config import Config
from trans_novel.glossary.store import GlossaryStore, GlossaryTerm
from trans_novel.llm.providers.fake import FakeClient
from trans_novel.pipeline.orchestrator import Orchestrator

QA_MARKER = "全书一致性审查员"


def _config(state_dir: str) -> Config:
    return Config.from_dict(
        {
            "language": {"source": "ja", "target": "zh"},
            "llm": {
                "provider": "fake",
                "tiers": {"strong": {"model": "p"}, "cheap": {"model": "f"}},
                # 相同請求不得被 replay cache 吞掉：本檔要數真實發出的請求數
                "replay_cache": False,
            },
            "segment": {"max_chars_per_batch": 1800},
            "pipeline": {
                "review": False,
                "backtranslate_sample": 0.0,
                "consistency_qa": True,
            },
            "paths": {"state_dir": state_dir},
        }
    )


class _QaCounter:
    """把 QA 请求单独计数；非 QA 请求走共享 routing_handler。"""

    def __init__(self, issues: list[dict] | None = None):
        self.count = 0
        self.issues = (
            issues
            if issues is not None
            else [{"type": "terminology", "detail": "术语漂移", "where": "第1章"}]
        )

    def handler(self, messages, tier, json_mode):
        if QA_MARKER in messages[0]["content"]:
            self.count += 1
            return json.dumps({"issues": self.issues}, ensure_ascii=False)
        return routing_handler(messages, tier, json_mode)


class TestQaReentry(unittest.TestCase):
    def _translated(self, d: str, counter: _QaCounter):
        """跑完全书翻译（`pipeline.review` 关，QA 单独调用）。"""
        txt = os.path.join(d, "novel.txt")
        write_sample_txt(txt)
        cfg = _config(os.path.join(d, "state"))
        orch = Orchestrator(cfg, client=FakeClient(handler=counter.handler))
        store = orch.run(txt)
        return txt, cfg, orch, store

    def test_qa_reentry_skips_unchanged_inputs(self):
        """第 2 次 QA：输入全同 → 0 请求，且回傳上次 issues（不得變空）。"""
        with tempfile.TemporaryDirectory() as d:
            counter = _QaCounter()
            _txt, _cfg, orch, store = self._translated(d, counter)
            self.assertEqual(counter.count, 0, "translate 不應觸發 QA")

            first = orch._review.run_consistency_qa(store)
            self.assertEqual(counter.count, 1)
            self.assertTrue(first)

            second = orch._review.run_consistency_qa(store)
            self.assertEqual(counter.count, 1, "輸入未變 → 不得再送 QA 請求")
            self.assertEqual(second, first, "復用必須回傳同一份 issues")

            events = [
                json.loads(line)
                for line in open(store.event_log_path, encoding="utf-8")
                if line.strip()
            ]
            skipped = [e for e in events if e.get("event") == "consistency_qa_skipped"]
            self.assertEqual(len(skipped), 1)
            self.assertEqual(skipped[0]["reason"], "qa_inputs_unchanged")

    def test_qa_reentry_invalidated_by_body_change(self):
        """正文變更 → 章摘要變 → 重跑。"""
        with tempfile.TemporaryDirectory() as d:
            counter = _QaCounter()
            _txt, _cfg, orch, store = self._translated(d, counter)
            orch._review.run_consistency_qa(store)
            self.assertEqual(counter.count, 1)

            chapter = store.load_chapter(0)
            chapter.text_segments[0].target = chapter.text_segments[0].target + "（改）"
            store.save_chapter(chapter)

            orch._review.run_consistency_qa(store)
            self.assertEqual(counter.count, 2, "正文變更必須使 QA 重跑")

    def test_qa_reentry_invalidated_by_glossary_change(self):
        """術語表變更 → 書級指紋變 → 重跑。"""
        with tempfile.TemporaryDirectory() as d:
            counter = _QaCounter()
            _txt, _cfg, orch, store = self._translated(d, counter)
            orch._review.run_consistency_qa(store)
            self.assertEqual(counter.count, 1)

            glossary = GlossaryStore(store.glossary_path)
            try:
                glossary.upsert_term(
                    GlossaryTerm(source="新術語", target="新术语", type="term"),
                    manual=True,
                )
            finally:
                glossary.close()

            orch._review.run_consistency_qa(store)
            self.assertEqual(counter.count, 2, "術語表變更必須使 QA 重跑")

    def test_failed_or_running_record_is_never_reused(self):
        """只有 status=completed 的記錄可被復用；failed 一律視為無記錄。"""
        from trans_novel.review.qa_store import QaRunStore, latest_qa_result

        with tempfile.TemporaryDirectory() as d:
            failed = QaRunStore(d)
            failed.finish(
                status="failed",
                issues=[{"type": "terminology"}],
                summary={},
                chapter_digests={0: "a"},
                system_digest="s",
                ledger=1,
                glossary_fingerprint="g",
            )
            self.assertIsNone(latest_qa_result(d), "failed 記錄不得被當成可復用")

            done = QaRunStore(d)
            done.finish(
                status="completed",
                issues=[{"type": "pronoun"}],
                summary={},
                chapter_digests={0: "a"},
                system_digest="s",
                ledger=1,
                glossary_fingerprint="g",
            )
            latest = latest_qa_result(d)
            self.assertIsNotNone(latest)
            self.assertEqual(latest["issues"], [{"type": "pronoun"}], "取最新一筆已完成")


if __name__ == "__main__":
    unittest.main()
