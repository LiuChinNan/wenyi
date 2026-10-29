"""digest state 正規化（10-29 prompt-contract-p0）確定性測試。

覆蓋：三形狀同結果（主/備援同源）、**不截斷**（超長只回報 over_cap）、同名衝突留長、
空值/怪形狀安全回退。
"""

from __future__ import annotations

import unittest
from unittest.mock import patch

from trans_novel.agents import prompts
from trans_novel.agents.digest_state import normalize_state


class TestNormalizeState(unittest.TestCase):
    def test_dict_list_str_same_shape(self):
        expected = {"菜実": "全裸；關係推進。"}
        self.assertEqual(normalize_state({"菜実": "全裸；關係推進。"})[0], expected)
        self.assertEqual(
            normalize_state([{"character": "菜実", "state": "全裸；關係推進。"}])[0],
            expected,
        )
        self.assertEqual(normalize_state("全裸；關係推進。")[0], {"": "全裸；關係推進。"})

    def test_no_truncation_reports_over_cap(self):
        with patch.object(prompts, "DIGEST_STATE_MAX_CHARS", 5):
            state, over = normalize_state({"甲": "超" * 50, "乙": "短"})
        self.assertEqual(len(state["甲"]), 50)  # 不因長度丟資料
        self.assertEqual(over, ["甲"])

    def test_same_key_keeps_longer(self):
        state, _ = normalize_state({"甲": "短。", "甲 ": "比較長的一段。"})
        self.assertEqual(state["甲"], "比較長的一段。")

    def test_junk_inputs_are_empty(self):
        for raw in (None, 123, [], {}, [1, 2], {"甲": 1}, ""):
            self.assertEqual(normalize_state(raw), ({}, []))

    def test_blank_values_dropped(self):
        state, over = normalize_state({"甲": "   ", "乙": "有值"})
        self.assertEqual(state, {"乙": "有值"})
        self.assertEqual(over, [])


if __name__ == "__main__":
    unittest.main()
