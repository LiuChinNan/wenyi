"""consistency 预算分块测试（R1，2026-10-23）。

覆盖（确定性逻辑，不新增 prompt 模板测试档）：
- ``_chapter_digest_blocks``：结构化块（label + snippet）、空摘要章跳过。
- ``_split_chunks``：连续成块 + 相邻块 1 章重叠可见、单块超预算 ValueError。
- ``_dedup_issues``：(where, type, detail) 精确三元组合并、保序首胜。
- ``check`` 集成（FakeClient + stub store/glossary）：命中子集注入
  （命中在场、未命中不在场）、多块合并去重、事件序列。
"""

from __future__ import annotations

import json
import unittest
from types import SimpleNamespace

from trans_novel.agents import prompts
from trans_novel.agents.consistency import ConsistencyChecker
from trans_novel.config import Config
from trans_novel.glossary.store import GlossaryStore, GlossaryTerm
from trans_novel.llm.budget import estimate_prompt_tokens
from trans_novel.llm.providers.fake import FakeClient


def _term(source: str, target: str) -> GlossaryTerm:
    return GlossaryTerm(source=source, target=target, status="ok")


class _StubChapter:
    def __init__(self, targets: list[str]):
        self.text_segments = [SimpleNamespace(target=t) for t in targets]


class _StubStore:
    """check() 所需最小 store 切面：load_manifest / load_chapter / log_event。"""

    def __init__(self, chapters: dict[int, _StubChapter], titles: dict[int, str]):
        self._chapters = chapters
        self._titles = titles
        self.events: list[tuple[str, dict]] = []

    def load_manifest(self):
        return {
            "chapters": [
                {"index": i, "status": "done", "title": self._titles.get(i, "")}
                for i in self._chapters
            ]
        }

    def load_chapter(self, index: int):
        return self._chapters[index]

    def log_event(self, event: str, **data):
        self.events.append((event, data))


class _StubGlossary:
    def __init__(self, terms: list[GlossaryTerm]):
        self._terms = terms

    def all_terms(self):
        return list(self._terms)

    def terms_active(self):
        return list(self._terms)


def _config(ledger: int | None):
    llm: dict = {
        "provider": "fake",
        "tiers": {"strong": {"model": "p"}, "cheap": {"model": "f"}},
    }
    if ledger is not None:
        llm["max_tokens"] = ledger
    return Config.from_dict(
        {
            "language": {"source": "ja", "target": "zh"},
            "llm": llm,
            "paths": {"state_dir": "dummy"},
        }
    )


class TestDigestBlocks(unittest.TestCase):
    def test_blocks_structure_and_empty_skip(self):
        store = _StubStore(
            {0: _StubChapter(["甲", "乙", "丙", "丁"]), 1: _StubChapter(["", ""])},
            {0: "第一章", 1: ""},
        )
        checker = ConsistencyChecker(FakeClient(), _config(None))
        blocks = checker._chapter_digest_blocks(store)
        # 第 1 章空摘要被跳过；第 0 章首 3 段全取（targets<=3 无尾段）
        self.assertEqual(len(blocks), 1)
        label, snippet = blocks[0]
        self.assertEqual(label, "第一章")
        self.assertIn("甲", snippet)


class TestSplitChunks(unittest.TestCase):
    def _render(self, items):
        # prompt 体量随块数增长：1 块 chars=350 → est=250；
        # 2 块 chars=600 → est=429；3 块 chars=850 → est=608
        return "s" * 100, "u" * (250 * len(items))

    def test_overlap_keeps_boundary_visible(self):
        checker = ConsistencyChecker(FakeClient(), _config(None))
        blocks = [("A", "a"), ("B", "b"), ("C", "c")]
        chunks = checker._split_chunks(blocks, lambda c: self._render(c), 450)
        # [A,B] est=400 ≤ 450；[A,B,C] est=567 > 450 → 切；
        # 重叠 [B]+[C] est=400 ≤ 450 → [B,C]
        self.assertEqual(
            [[label for label, _ in c] for c in chunks], [["A", "B"], ["B", "C"]]
        )

    def test_single_block_over_budget_raises(self):
        checker = ConsistencyChecker(FakeClient(), _config(None))
        with self.assertRaises(ValueError) as ctx:
            checker._split_chunks([("A", "a")], lambda c: self._render(c), 100)
        self.assertIn("单章摘要块仍超预算", str(ctx.exception))


class TestDedup(unittest.TestCase):
    def test_exact_triplet_merges_order_kept(self):
        dup = {"type": "terminology", "detail": "X 不一致", "where": "第1章"}
        other = {"type": "tone", "detail": "Y 漂移", "where": "第2章"}
        out = ConsistencyChecker._dedup_issues([dup, other, dict(dup)])
        self.assertEqual(out, [dup, other])

    def test_different_detail_kept(self):
        a = {"type": "terminology", "detail": "X1", "where": "第1章"}
        b = {"type": "terminology", "detail": "X2", "where": "第1章"}
        self.assertEqual(ConsistencyChecker._dedup_issues([a, b]), [a, b])


class TestCheckIntegration(unittest.TestCase):
    def _two_chapter_store(self):
        # 每章摘要含命中词「堀北」（600 字上限内），供子集注入断言
        seg = ["堀北" + "x" * 590, "乙", "丙"]
        return _StubStore(
            {0: _StubChapter(seg), 1: _StubChapter(seg)}, {0: "第1章", 1: "第2章"}
        )

    def _terms(self):
        return [_term("堀北", "堀北译名"), _term("無關詞", "无关译名")]

    def _ledger_for_two_chunks(self, checker, store, terms) -> int:
        """算出恰好"整书一块超、单章块过"的 ledger（与模板字数解耦）。"""
        system = prompts.render("consistency_system", src="ja", tgt="zh")
        blocks = checker._chapter_digest_blocks(store)
        whole_text = "\n".join(s for _, s in blocks)
        whole_subset = prompts.render_glossary(GlossaryStore.terms_in(terms, whole_text))
        _, whole_user = checker._render_chunk_request(
            system, blocks, whole_subset
        )
        est_whole = estimate_prompt_tokens(system, whole_user)
        return 4096 + est_whole - 1

    def test_subset_injection_and_merge_dedup(self):
        store = self._two_chapter_store()
        terms = self._terms()
        probe_checker = ConsistencyChecker(FakeClient(), _config(None))
        ledger = self._ledger_for_two_chunks(probe_checker, store, terms)

        users: list[str] = []

        def handler(messages, tier, json_mode):
            users.append(messages[-1]["content"])
            return json.dumps(
                {
                    "issues": [
                        {"type": "terminology", "detail": "堀北译法漂移", "where": "第1章"},
                    ]
                },
                ensure_ascii=False,
            )

        client = FakeClient(handler=handler)
        events: list[tuple[str, dict]] = []
        client.set_event_sink(lambda event, **data: events.append((event, data)))
        checker = ConsistencyChecker(client, _config(ledger))
        issues = checker.check(store, _StubGlossary(terms))

        # 两块（重叠对 [b0,b1]==整书超预算 → 无重叠，各自成块），逐块一次请求
        self.assertEqual(len(users), 2)
        for user in users:
            # 命中子集在场、未命中不在场（全表注入已消除）
            self.assertIn("堀北", user)
            self.assertNotIn("無關詞", user)
        # 两块同报同一问题 → dedup 后只剩 1 条
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["where"], "第1章")
        # 事件：split（1→2）+ 逐块 chunk
        kinds = [e for e, _ in events]
        self.assertIn("consistency_scan_split", kinds)
        self.assertEqual(kinds.count("consistency_scan_chunk"), 2)

    def test_zero_hit_block_omits_glossary(self):
        store = _StubStore({0: _StubChapter(["甲乙丙"])}, {0: "第1章"})
        users: list[str] = []

        def handler(messages, tier, json_mode):
            users.append(messages[-1]["content"])
            return json.dumps({"issues": []}, ensure_ascii=False)

        checker = ConsistencyChecker(FakeClient(handler=handler), _config(100000))
        self.assertEqual(checker.check(store, _StubGlossary(self._terms())), [])
        self.assertEqual(len(users), 1)
        # 零命中 → 对照表位为占位符（render_glossary 空集行为）
        self.assertIn("（暂无）", users[0])

    def test_chunk_failure_event_then_raise(self):
        store = self._two_chapter_store()

        def boom(messages, tier, json_mode):
            raise RuntimeError("cheap 炸了")

        checker = ConsistencyChecker(FakeClient(handler=boom), _config(100000))
        with self.assertRaises(RuntimeError):
            checker.check(store, _StubGlossary(self._terms()))


if __name__ == "__main__":
    unittest.main()
