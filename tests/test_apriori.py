"""通用關聯規則 core 單元測試（合成語言無關 fixture，零日語字面）。"""

from __future__ import annotations

import unittest

from trans_novel.agents.apriori import (
    SequenceTransaction,
    Transaction,
    mine_frequent_sequences,
    mine_frequent_singletons,
    prune_subsumed_strings,
)


class TestDistinctSupport(unittest.TestCase):
    def test_repetition_in_one_segment_counts_once(self):
        txs = [
            Transaction(items=frozenset({"aaa"}), anchor="s0"),
            Transaction(items=frozenset({"bbb"}), anchor="s1"),
            Transaction(items=frozenset({"bbb"}), anchor="s2"),
        ]
        out = mine_frequent_singletons(txs, 2)
        self.assertNotIn("aaa", out)
        self.assertEqual(out["bbb"], {"s1", "s2"})


class TestSubsumedPrune(unittest.TestCase):
    def test_equal_support_substring_pruned(self):
        data = {"ab": {"s1", "s2"}, "abc": {"s1", "s2"}, "xy": {"s1", "s2"}}
        out = prune_subsumed_strings(data)
        self.assertNotIn("ab", out)
        self.assertIn("abc", out)
        self.assertIn("xy", out)

    def test_different_support_kept(self):
        data = {"ab": {"s1", "s2", "s3"}, "abc": {"s1", "s2"}}
        out = prune_subsumed_strings(data)
        self.assertIn("ab", out)
        self.assertIn("abc", out)


class TestSequentialMining(unittest.TestCase):
    def test_order_matters(self):
        txs = [
            SequenceTransaction(sequence=("x", "y"), anchor="s0"),
            SequenceTransaction(sequence=("x", "y"), anchor="s1"),
            SequenceTransaction(sequence=("y", "x"), anchor="s2"),
            SequenceTransaction(sequence=("y", "x"), anchor="s3"),
        ]
        out = mine_frequent_sequences(txs, 2)
        self.assertIn(("x", "y"), out)
        self.assertIn(("y", "x"), out)
        self.assertEqual(out[("x", "y")], {"s0", "s1"})

    def test_distinct_anchor_not_transaction_count(self):
        txs = [
            SequenceTransaction(sequence=("x", "y"), anchor="s0"),
            SequenceTransaction(sequence=("x", "y"), anchor="s0"),
            SequenceTransaction(sequence=("x", "y"), anchor="s1"),
        ]
        out = mine_frequent_sequences(txs, 2)
        self.assertIn(("x", "y"), out)
        self.assertEqual(out[("x", "y")], {"s0", "s1"})

    def test_subsequence_not_only_contiguous(self):
        txs = [
            SequenceTransaction(sequence=("x", "z", "y"), anchor="s0"),
            SequenceTransaction(sequence=("x", "w", "y"), anchor="s1"),
        ]
        out = mine_frequent_sequences(txs, 2)
        self.assertIn(("x", "y"), out)


class TestCoreHasNoJapaneseLiteral(unittest.TestCase):
    def test_core_grep_zero_japanese(self):
        import inspect

        from trans_novel.agents import apriori as core

        src = inspect.getsource(core)
        for ch in src:
            o = ord(ch)
            # Hiragana/Katakana/CJK Unified Ideographs/Halfwidth Katakana
            self.assertFalse(
                (0x3040 <= o <= 0x30FF)
                or (0x4E00 <= o <= 0x9FFF)
                or (0xFF61 <= o <= 0xFF9F),
                f"core 含日語字面：{ch!r} (U+{o:04X})",
            )


if __name__ == "__main__":
    unittest.main()
