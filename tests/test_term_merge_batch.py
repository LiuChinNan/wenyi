"""M3 術語批合併單元測試（2026-10-22 LLM 重複請求修復）。

覆蓋 prd.md R-M3 + AC#4：
- N 詞批輸入 → 輸出全命中（count assert 綠、逐詞入庫）。
- 批中 1 詞壞 JSON/缺項 → 其餘詞照常入庫、壞詞走 fallback（不連坐）。
- 整批壞 JSON → 回退單詞路徑（重試語意 + 事件記錄）。
- ``bible.term_merge_batch_size=0`` → 完全既有單詞路徑（行為等價斷言）。
- max_tokens 隨批放大（fake client 捕獲參數）。

確定性邏輯（批 parse、count assert、逐詞 salvage）；prompt 改動無專門測試
（調度硬約束：靠既有迴歸守衛）。
"""

from __future__ import annotations

import json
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


class _Fixture:
    """共享 fixture：臨時 state 目錄 + Orchestrator + RunStore（同 test_canonical_vote 模式）。"""

    def __init__(self) -> None:
        d = tempfile.mkdtemp()
        self.state_dir = os.path.join(d, "state", "book")
        self.cfg = _config(self.state_dir)
        self.client = FakeClient(handler=routing_handler)
        self.orch = Orchestrator(self.cfg, client=self.client)
        self.und = UnderstandingService(self.orch._runtime)
        self.store = RunStore(self.state_dir)


def _term_payloads(n: int) -> dict:
    """構造 N 個多章術語（每詞 2 章證據 → 進投票路徑）。"""
    sampling_terms = {f"術語{i}": {"source": f"術語{i}", "target": f"譯法{i}"} for i in range(n)}
    term_evidence = {
        f"術語{i}": [
            {"source": f"術語{i}", "target": f"譯法{i}", "first_chapter": i + 1},
            {"source": f"術語{i}", "target": f"譯法{i}", "first_chapter": i + 2},
        ]
        for i in range(n)
    }
    return sampling_terms, term_evidence


class TestVoteMergeTermBatch(unittest.TestCase):
    """Analyzer.vote_merge_term_batch：批 parse + count assert + 逐詞 salvage。"""

    def _analyzer(self) -> tuple:
        fx = _Fixture()
        return fx, fx.orch.analyzer

    def _items(self, n: int) -> list[dict]:
        _, term_evidence = _term_payloads(n)
        items = []
        for i in range(n):
            items.append(
                {
                    "source": f"術語{i}",
                    "sampling_entry": {"source": f"術語{i}", "target": f"譯法{i}"},
                    "term_evidence": term_evidence[f"術語{i}"],
                    "aliases": [],
                }
            )
        return items

    def test_full_batch_all_terms_merged(self) -> None:
        """a) N 詞輸入 → 輸出全命中（count assert 綠、逐詞入庫）。"""
        _, analyzer = self._analyzer()
        n = 5
        items = self._items(n)

        def ok_handler(system, user, *, tier="strong", key=None, default=None, max_tokens=None):
            return {
                "terms": [
                    {
                        "source": item["source"],
                        "target": f"批譯法-{item['source']}",
                        "type": "術語",
                        "note": "批合併產出",
                    }
                    for item in items
                ]
            }

        analyzer._ask_json = ok_handler  # type: ignore[method-assign]
        fallbacks: list[str] = []
        results = analyzer.vote_merge_term_batch(items, book_brief="", fallback_out=fallbacks)
        self.assertEqual(len(results), n)
        self.assertEqual(fallbacks, [])  # 無 fallback（全命中）
        for i, (merged, _conflicts) in enumerate(results):
            self.assertIsNotNone(merged)
            self.assertEqual(merged["source"], f"術語{i}")
            # 證據計票一致（每章 target 皆「譯法{i}」）→ 確定性裁決值優先於 LLM 值
            # （同單詞路徑 _prefer_known 語意：override=證據值 勝）。
            self.assertEqual(merged["target"], f"譯法{i}")
            self.assertEqual(merged["aliases"], [])

    def test_missing_term_local_fallback_no_cascade(self) -> None:
        """b) 批中 1 詞缺項/壞 JSON → 其餘詞照常入庫、該詞走單詞回退（不連坐）。"""
        _, analyzer = self._analyzer()
        n = 3
        items = self._items(n)

        def partial_handler(system, user, *, tier="strong", key=None, default=None, max_tokens=None):
            # 只回傳前 n-1 詞（末詞缺項）
            return {
                "terms": [
                    {
                        "source": item["source"],
                        "target": f"批譯法-{item['source']}",
                        "type": "術語",
                    }
                    for item in items[:-1]
                ]
            }

        analyzer._ask_json = partial_handler  # type: ignore[method-assign]
        fallbacks: list[str] = []
        results = analyzer.vote_merge_term_batch(items, book_brief="", fallback_out=fallbacks)
        # 前 n-1 詞正常合併
        for i in range(n - 1):
            self.assertIsNotNone(results[i][0])
            self.assertEqual(results[i][0]["source"], f"術語{i}")
        # 末詞缺項 → None + fallback_out 記錄（不連坐其他詞）
        self.assertIsNone(results[n - 1][0])
        self.assertEqual(fallbacks, ["術語2"])

    def test_bad_item_empty_object_falls_back(self) -> None:
        """b2) 某詞輸出空物件 {}（資料感不足）→ 該詞局部回退。"""
        _, analyzer = self._analyzer()
        n = 2
        items = self._items(n)

        def empty_item_handler(system, user, *, tier="strong", key=None, default=None, max_tokens=None):
            return {
                "terms": [
                    {"source": "術語0", "target": "批譯法-術語0", "type": "術語"},
                    {},  # 術語1 資料感不足 → 空物件
                ]
            }

        analyzer._ask_json = empty_item_handler  # type: ignore[method-assign]
        fallbacks: list[str] = []
        results = analyzer.vote_merge_term_batch(items, book_brief="", fallback_out=fallbacks)
        self.assertIsNotNone(results[0][0])
        self.assertIsNone(results[1][0])
        self.assertEqual(fallbacks, ["術語1"])

    def test_whole_batch_malformed_json_all_fallback(self) -> None:
        """c) 整批壞 JSON（回傳 None/非預期形狀）→ 全詞走單詞路徑。"""
        _, analyzer = self._analyzer()
        n = 3
        items = self._items(n)

        def fail_handler(system, user, *, tier="strong", key=None, default=None, max_tokens=None):
            return default  # Agent 契約：失敗回退預設值（None）

        analyzer._ask_json = fail_handler  # type: ignore[method-assign]
        fallbacks: list[str] = []
        results = analyzer.vote_merge_term_batch(items, book_brief="", fallback_out=fallbacks)
        self.assertTrue(all(r[0] is None for r in results))
        self.assertEqual(fallbacks, ["術語0", "術語1", "術語2"])

    def test_source_mismatch_item_falls_back(self) -> None:
        """source 驗證門：某詞 LLM 回傳的 source 不命中該詞簇內已知名 → 該詞局部回退。"""
        _, analyzer = self._analyzer()
        n = 2
        items = self._items(n)

        def mismatch_handler(system, user, *, tier="strong", key=None, default=None, max_tokens=None):
            return {
                "terms": [
                    {"source": "術語0", "target": "批譯法-術語0", "type": "術語"},
                    {"source": "完全陌生名X", "target": "???", "type": "術語"},  # 不命中簇內已知名
                ]
            }

        analyzer._ask_json = mismatch_handler  # type: ignore[method-assign]
        fallbacks: list[str] = []
        results = analyzer.vote_merge_term_batch(items, book_brief="", fallback_out=fallbacks)
        self.assertIsNotNone(results[0][0])
        self.assertIsNone(results[1][0])
        self.assertEqual(fallbacks, ["術語1"])

    def test_alias_source_normalized(self) -> None:
        """PRD A 批路徑：某詞 LLM echo 簇內 alias（非 canonical）→ 強制正名，不 fallback。"""
        _, analyzer = self._analyzer()
        n = 1
        items = self._items(n)
        items[0]["aliases"] = ["術語0別名"]
        items[0]["term_evidence"][0]["source"] = "術語0別名"  # 證據字面為 alias

        def alias_echo_handler(system, user, *, tier="strong", key=None, default=None, max_tokens=None):
            return {
                "terms": [
                    {
                        "source": "術語0別名",  # 簇內 alias 字面
                        "target": "批譯法-術語0",
                        "type": "術語",
                    }
                ]
            }

        analyzer._ask_json = alias_echo_handler  # type: ignore[method-assign]
        fallbacks: list[str] = []
        results = analyzer.vote_merge_term_batch(items, book_brief="", fallback_out=fallbacks)
        # 簇內已知名 → 不 fallback，強制正名回 requested
        self.assertEqual(fallbacks, [])
        self.assertEqual(results[0][0]["source"], "術語0")
        self.assertEqual(results[0][0]["aliases"], ["術語0別名"])


class TestReduceTermsV2BatchPath(unittest.TestCase):
    """_reduce_terms_v2 批路徑：batch_size=0 回退既有單詞路徑（行為等價）。"""

    def _call(self, batch_size: int, n: int = 3) -> tuple:
        fx = _Fixture()
        fx.cfg.bible.term_merge_batch_size = batch_size
        sampling_terms, term_evidence = _term_payloads(n)
        results = fx.und._reduce_terms_v2(
            sampling_terms,
            term_evidence,
            {},  # term_canon_map
            {},  # term_aliases
            "書級風格",
            store=fx.store,
        )
        return fx, results

    def test_batch_size_zero_uses_legacy_single_term_path(self) -> None:
        """d) batch_size=0 → 完全既有單詞路徑（行為等價斷言）。"""
        fx, (merged_terms, _digests, merged_count, _backfilled, _fallbacks) = self._call(0, n=3)
        # 3 個術語皆走單詞路徑（routing_handler 的「術語多數投票歸併」分支）
        self.assertEqual(merged_count, 3)
        self.assertEqual(len(merged_terms), 3)
        self.assertEqual(_fallbacks, [])
        for i, t in enumerate(merged_terms):
            self.assertEqual(t["source"], f"術語{i}")
            # 證據計票一致（每章 target 皆「譯法{i}」）→ 確定性裁決值優先於
            # routing_handler 固定回傳值（同批路徑 _prefer_known 語意）。
            self.assertEqual(t["target"], f"譯法{i}")

    def test_batch_size_positive_uses_batch_path(self) -> None:
        """批路徑：batch_size=20 時批請求 + 整批壞 JSON 回退單詞路徑。"""
        fx, (merged_terms, _digests, merged_count, _backfilled, fallbacks) = self._call(20, n=3)
        # 批請求經 routing_handler 回傳 {}（空 dict → 非 {"terms":[...]} 形狀）
        # → 整批回退單詞路徑；單詞重試成功 → 該詞從 fallback 清單移除，
        # digest 正常寫入（與既有單詞路徑行為等價）。
        self.assertEqual(merged_count, 3)
        self.assertEqual(len(merged_terms), 3)
        self.assertEqual(fallbacks, [])
        # 單詞成功：digest 不 pop（R3 僅對真 fallback 生效）
        self.assertEqual(len(_digests), 3)

    def test_batch_fallback_event_logged(self) -> None:
        """回退事件 term_batch_fallback 入 events.jsonl。"""
        fx, _ = self._call(20, n=2)
        events = [json.loads(line) for line in open(fx.store.event_log_path, encoding="utf-8").readlines()]
        fb = [e for e in events if e.get("event") == "term_batch_fallback"]
        self.assertEqual(len(fb), 2)
        self.assertEqual({e["source"] for e in fb}, {"術語0", "術語1"})


class TestBatchMaxTokensScaling(unittest.TestCase):
    """e) max_tokens 隨批放大（fake client 捕獲參數）。"""

    def test_max_tokens_scales_with_batch(self) -> None:
        fx = _Fixture()
        fx.cfg.bible.term_merge_batch_size = 20
        sampling_terms, term_evidence = _term_payloads(3)

        def batch_handler(messages, tier, json_mode):
            system = messages[0]["content"]
            # 批 system 含簡體「术语批合并」（prompts.py VOTE_MERGE_TERM_BATCH_SYSTEM）。
            if "术语批合并" in system:
                # 批請求 → 回傳完整 {"terms":[...]}（全命中，無回退）
                import re

                # 塊標頭為簡體「术语」（analyzer 批塊文本），非「術語」。
                idx = re.findall(r"【术语 canonical (\d+)】(\S+)", messages[-1]["content"])
                terms = [
                    {"source": source, "target": f"批譯法-{source}", "type": "術語"}
                    for _i, source in idx
                ]
                return json.dumps({"terms": terms}, ensure_ascii=False)
            return json.dumps({}, ensure_ascii=False)

        client = FakeClient(handler=batch_handler)
        fx.orch = Orchestrator(fx.cfg, client=client)
        fx.und = UnderstandingService(fx.orch._runtime)
        fx.store = RunStore(fx.state_dir)
        _terms, _digests, merged_count, _backfilled, fallbacks = fx.und._reduce_terms_v2(
            sampling_terms, term_evidence, {}, {}, "書級風格", store=fx.store
        )
        self.assertEqual(merged_count, 3)
        self.assertEqual(fallbacks, [])
        # max_tokens = N × 單詞輸出下限量(512) + 餘量(1024)；llm.max_tokens 未設（帳面 None）→ 用計算值。
        batch_call = client.calls[-1]
        self.assertEqual(batch_call["max_tokens"], 3 * 512 + 1024)

    def test_max_tokens_capped_by_ledger(self) -> None:
        """llm.max_tokens 帳面為上限：帳面 4096 時 max_tokens = min(計算值, 4096)。"""
        fx = _Fixture()
        fx.cfg.bible.term_merge_batch_size = 20
        fx.cfg.llm.max_tokens = 4096
        sampling_terms, term_evidence = _term_payloads(12)

        def batch_handler(messages, tier, json_mode):
            system = messages[0]["content"]
            # 批 system 含簡體「术语批合并」（prompts.py VOTE_MERGE_TERM_BATCH_SYSTEM）。
            if "术语批合并" in system:
                import re

                # 塊標頭為簡體「术语」（analyzer 批塊文本），非「術語」。
                idx = re.findall(r"【术语 canonical (\d+)】(\S+)", messages[-1]["content"])
                terms = [
                    {"source": source, "target": f"批譯法-{source}", "type": "術語"}
                    for _i, source in idx
                ]
                return json.dumps({"terms": terms}, ensure_ascii=False)
            return json.dumps({}, ensure_ascii=False)

        client = FakeClient(handler=batch_handler)
        fx.orch = Orchestrator(fx.cfg, client=client)
        fx.und = UnderstandingService(fx.orch._runtime)
        fx.store = RunStore(fx.state_dir)
        _terms, _digests, merged_count, _backfilled, fallbacks = fx.und._reduce_terms_v2(
            sampling_terms, term_evidence, {}, {}, "書級風格", store=fx.store
        )
        self.assertEqual(merged_count, 12)
        self.assertEqual(fallbacks, [])
        # 計算值 12*512+1024 = 7168 > 帳面 4096 → 取 min = 4096
        self.assertEqual(client.calls[-1]["max_tokens"], 4096)


if __name__ == "__main__":
    unittest.main()
