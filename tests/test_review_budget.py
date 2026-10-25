"""review/polish 请求总帐预算测试（2026-10-25 review-budget-glossary-bloat）。

覆盖（确定性逻辑，不新增 prompt 模板断言档）：
- 块级术语命中子集注入（命中在场、未命中不在场）。
- 超预算折半：每块实送 messages 的 est 不超 ``input_budget_for``。
- 单段仍超预算 → ``ValueError`` + ``review_budget_impossible`` 事件，且零 LLM 调用。
- ``ledger`` 未配置（LEGACY）→ 块边界等于 ``pack_contiguous``，术语不裁剪。
- ``build_messages`` 与 ``estimate_messages_tokens`` 同源（禁第二份渲染）。
- polisher 子批折半 + 术语子集（``_split_pieces_by_budget``）。
"""

from __future__ import annotations

import re
import unittest
from types import SimpleNamespace

from trans_novel.agents.polisher import Polisher
from trans_novel.agents.reviewer import Reviewer
from trans_novel.config import Config
from trans_novel.glossary.store import GlossaryTerm
from trans_novel.ingest.models import Segment
from trans_novel.llm.budget import (
    CLAMP_FLOOR,
    estimate_messages_tokens,
    input_budget_for,
)
from trans_novel.llm.providers.fake import FakeClient
from trans_novel.pipeline.review_workflow import ReviewService


def _term(source: str, target: str) -> GlossaryTerm:
    return GlossaryTerm(source=source, target=target, status="ok")


def _segments(count: int, *, width: int = 100, prefix: str = "s") -> list[Segment]:
    return [
        Segment(
            index=index,
            source=f"{prefix}{index}" + "甲" * width,
            kind="text",
            target=f"t{index}" + "乙" * width,
        )
        for index in range(count)
    ]


def _pairs_count(user_content: str) -> int:
    """从 numbered_pairs 渲染结果反推块内段数（审校输出必须回报 reviewed_segments）。"""
    return len(re.findall(r"^\[\d+\] 原文：", user_content, re.MULTILINE))


def _reviewer_handler() -> callable:
    def handler(messages, tier, json_mode):
        user = messages[-1]["content"]
        n = _pairs_count(user)
        return f'{{"issues": [], "reviewed_segments": {n}, "complete": true}}'

    return handler


class _StubDebug:
    """review_chapter 所需最小 debug 切面；只收集事件。"""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def log_event(self, event: str, **data) -> None:
        self.events.append((event, data))

    def is_chunk_done(self, chunk_id: str) -> bool:
        return False

    def load_chunk_result(self, chunk_id: str):
        return None

    def write_json(self, path: str, payload) -> None:
        return None

    def record_initial_issues(self, **kwargs) -> None:
        return None

    def record_dismissed(self, **kwargs) -> None:
        return None

    def mark_chunk_done(self, *args, **kwargs) -> None:
        return None

    def names(self) -> list[str]:
        return [event for event, _ in self.events]


def _config(ledger: int | None, *, max_chars_per_batch: int = 60) -> Config:
    llm: dict = {
        "provider": "fake",
        "tiers": {"strong": {"model": "p"}, "cheap": {"model": "c"}},
    }
    if ledger is not None:
        llm["max_tokens"] = ledger
    return Config.from_dict(
        {
            "language": {"source": "ja", "target": "zh"},
            "llm": llm,
            "segment": {"max_chars_per_batch": max_chars_per_batch},
            "paths": {"state_dir": "dummy"},
        }
    )


def _service(config: Config, client: FakeClient) -> ReviewService:
    reviewer = Reviewer(client, config)
    return ReviewService(SimpleNamespace(config=config, reviewer=reviewer, regional=None))


class TestChunkTermSubset(unittest.TestCase):
    def test_only_chunk_hits_injected(self):
        config = _config(None)
        client = FakeClient(_reviewer_handler())
        service = _service(config, client)
        segs = _segments(6)
        hit = _term("s0甲甲", "命中譯法")
        miss = _term("不存在詞", "不該出現")
        service.review_chapter(
            segs,
            [hit, miss],
            chapter_index=0,
            target_overrides={},
        )
        prompts_seen = "\n".join(call["messages"][-1]["content"] for call in client.calls)
        # LEGACY（ledger 未配置）不裁剪：章级池原样注入（字节等价契約）。
        self.assertIn("命中譯法", prompts_seen)
        self.assertIn("不該出現", prompts_seen)

    def test_ledger_filters_to_chunk_hits(self):
        config = _config(400_000)
        client = FakeClient(_reviewer_handler())
        service = _service(config, client)
        segs = _segments(6)
        hit = _term("s0甲甲", "命中譯法")
        miss = _term("不存在詞", "不該出現")
        service.review_chapter(
            segs,
            [hit, miss],
            chapter_index=0,
            target_overrides={},
        )
        prompts_seen = "\n".join(call["messages"][-1]["content"] for call in client.calls)
        self.assertIn("命中譯法", prompts_seen)
        self.assertNotIn("不該出現", prompts_seen)


class TestBudgetSplit(unittest.TestCase):
    def test_every_sent_request_fits_budget(self):
        ledger = 8000
        budget = input_budget_for(ledger, CLAMP_FLOOR)
        config = _config(ledger)
        client = FakeClient(_reviewer_handler())
        service = _service(config, client)
        service.review_chapter(
            _segments(8),
            [],
            chapter_index=0,
            target_overrides={},
        )
        self.assertGreaterEqual(len(client.calls), 2)
        for call in client.calls:
            self.assertLessEqual(estimate_messages_tokens(call["messages"]), budget)

    def test_single_segment_over_budget_raises_before_any_call(self):
        ledger = CLAMP_FLOOR + 300  # 可用輸入 300 < 模板固定開銷
        config = _config(ledger)
        client = FakeClient(_reviewer_handler())
        service = _service(config, client)
        debug = _StubDebug()
        with self.assertRaises(ValueError) as ctx:
            service.review_chapter(
                _segments(2),
                [],
                chapter_index=0,
                debug=debug,
                target_overrides={},
            )
        self.assertIn("仍超预算", str(ctx.exception))
        self.assertEqual(client.calls, [])
        self.assertIn("review_budget_impossible", debug.names())

    def test_legacy_keeps_pack_contiguous_boundaries(self):
        config = _config(None)
        client = FakeClient(_reviewer_handler())
        service = _service(config, client)
        segs = _segments(8)
        service.review_chapter(segs, [], chapter_index=0, target_overrides={})
        expected = ReviewService.pack_contiguous(
            segs, config.segment.max_chars_per_batch * 3
        )
        self.assertEqual(len(client.calls), len(expected))


class TestBuildMessagesSSOT(unittest.TestCase):
    def test_estimate_matches_sent_messages(self):
        config = _config(None)
        reviewer = Reviewer(FakeClient(), config)
        messages = reviewer.build_messages(
            ["原文一", "原文二"],
            ["譯文一", "譯文二"],
            [_term("原文一", "譯法")],
        )
        self.assertEqual(
            estimate_messages_tokens(messages),
            -(-(len(messages[0]["content"]) + len(messages[1]["content"])) // 1.4),
        )


class TestPolishBudget(unittest.TestCase):
    def _polisher(self, ledger: int | None) -> Polisher:
        return Polisher(FakeClient(), _config(ledger, max_chars_per_batch=600))

    def test_pieces_fit_budget_and_filter_terms(self):
        ledger = 8000
        budget = input_budget_for(ledger, CLAMP_FLOOR)
        polisher = self._polisher(ledger)
        targets = [f"t{i}" + "乙" * 120 for i in range(6)]
        sources = [f"s{i}" + "甲" * 120 for i in range(6)]
        hit = _term("s0甲甲", "命中譯法")
        miss = _term("不存在詞", "不該出現")
        pieces = polisher._split_pieces_by_budget(
            (targets, sources, None, None),
            "polish",
            [hit, miss],
            "風格",
            None,
            budget,
        )
        self.assertGreaterEqual(len(pieces), 2)
        for piece_targets, piece_sources, piece_terms, _sps, _sts in pieces:
            messages = polisher.build_messages(
                "polish", piece_targets, piece_sources, piece_terms, "風格", None
            )
            self.assertLessEqual(estimate_messages_tokens(messages), budget)
            rendered = messages[-1]["content"]
            self.assertNotIn("不該出現", rendered)

    def test_legacy_single_piece_keeps_all_terms(self):
        polisher = self._polisher(None)
        targets = ["t0" + "乙" * 120, "t1" + "乙" * 120]
        sources = ["s0" + "甲" * 120, "s1" + "甲" * 120]
        miss = _term("不存在詞", "不該出現")
        pieces = polisher._split_pieces_by_budget(
            (targets, sources, None, None), "polish", [miss], "風格", None, None
        )
        self.assertEqual(len(pieces), 1)
        self.assertEqual(pieces[0][2], [miss])


if __name__ == "__main__":
    unittest.main()
