"""state key 正規化（10-29-state-key-canonicalization）確定性測試。

覆蓋：別名收斂、≥2 章門檻、描述型 key 丟棄、索引缺失安全回退、同名衝突合併、統計計數。
"""

from __future__ import annotations

import unittest
from collections import Counter

from trans_novel.agents.character_norm import (
    build_canonical_index,
    canonicalize,
    chapter_presence,
    normalize_state_keys,
)

ANALYSIS = {
    "characters": [
        {"source": "秋津駿馬", "target": "秋津駿馬"},
        {"source": "菜実", "target": "菜実"},
        {"source": "ヒトミ", "target": "瞳美"},
        {"source": "おばちゃん", "target": "大嬸"},
    ]
}


class TestCanonicalIndex(unittest.TestCase):
    def test_index_maps_source_and_target(self):
        index = build_canonical_index(ANALYSIS)
        # 索引鍵經正規化（日本新字收斂：実→實），值保留 canonical target 原形
        self.assertEqual(canonicalize("菜実", index), "菜実")
        self.assertEqual(canonicalize("ヒトミ", index), "瞳美")
        self.assertEqual(set(index.values()), {"秋津駿馬", "菜実", "瞳美", "大嬸"})

    def test_unknown_and_empty_are_skipped(self):
        index = build_canonical_index(
            {"characters": [{"source": "不明", "target": "不明"}, {"target": ""}]}
        )
        self.assertEqual(index, {})

    def test_missing_analysis_gives_empty_index(self):
        self.assertEqual(build_canonical_index(None), {})
        self.assertEqual(build_canonical_index({}), {})


class TestCanonicalize(unittest.TestCase):
    def setUp(self):
        self.index = build_canonical_index(ANALYSIS)

    def test_alias_variants_collapse(self):
        for name in ("菜實", "豐葦菜實", "豊葦菜実", "菜実ちゃん"):
            self.assertEqual(canonicalize(name, self.index), "菜実", name)
        for name in ("駿馬", "駿馬くん", "秋津駿馬"):
            self.assertEqual(canonicalize(name, self.index), "秋津駿馬", name)

    def test_descriptor_keys_do_not_collapse(self):
        for name in ("主角", "金髮女子", "無名女遊客", "黒縁眼鏡", "日本人女性"):
            self.assertIsNone(canonicalize(name, self.index), name)

    def test_empty_index_returns_none(self):
        self.assertIsNone(canonicalize("菜実", {}))


class TestChapterPresence(unittest.TestCase):
    def test_counts_chapters_not_mentions(self):
        index = build_canonical_index(ANALYSIS)
        chapters = [
            {"meta": {"chapter_analysis": {"characters": [
                {"target": "菜実"}, {"target": "菜実"}, {"target": "瞳美"}]}}},
            {"meta": {"chapter_analysis": {"characters": [{"target": "菜實"}]}}},
            {"meta": {}},
        ]
        presence = chapter_presence(chapters, index)
        self.assertEqual(presence["菜実"], 2)  # 同章多次只算 1
        self.assertEqual(presence["瞳美"], 1)
        self.assertEqual(presence["大嬸"], 0)


class TestNormalizeStateKeys(unittest.TestCase):
    def setUp(self):
        self.index = build_canonical_index(ANALYSIS)

    def test_alias_renamed_and_bystander_dropped(self):
        state = {
            "豐葦菜實": "全裸；關係推進。",
            "駿馬くん": "勃起；衣著未述。",
            "大嬸": "遞濕紙巾。",          # canonical 存在但只 1 章 → 路人級
            "金髮女子": "路過。",          # 描述型 → unknown
        }
        presence = Counter({"菜実": 30, "秋津駿馬": 20, "大嬸": 1})
        out, stats = normalize_state_keys(state, self.index, presence)
        self.assertEqual(set(out), {"菜実", "秋津駿馬"})
        self.assertEqual(stats["kept"], 2)
        self.assertEqual(stats["renamed"], 2)
        self.assertEqual(stats["dropped_bystander"], 1)
        self.assertEqual(stats["dropped_unknown"], 1)
        self.assertIn("大嬸", stats["dropped_names"])
        self.assertIn("金髮女子", stats["dropped_names"])

    def test_two_chapter_side_character_dropped(self):
        """2 章以下＝一次性/路人級（門檻 3）：實測本書主角 31/20 章、其餘 ≤2。"""
        state = {"瞳美": "旁觀；衣著完整。"}
        out, stats = normalize_state_keys(state, self.index, Counter({"瞳美": 2}))
        self.assertEqual(out, {})
        self.assertEqual(stats["dropped_bystander"], 1)

    def test_three_chapter_character_kept(self):
        state = {"瞳美": "旁觀；衣著完整。"}
        out, stats = normalize_state_keys(state, self.index, Counter({"瞳美": 3}))
        self.assertEqual(out, {"瞳美": "旁觀；衣著完整。"})
        self.assertEqual(stats["kept"], 1)

    def test_same_canonical_merges_longer(self):
        state = {"菜実": "短。", "菜実ちゃん": "比較長的一段狀態描述。"}
        out, stats = normalize_state_keys(state, self.index, Counter({"菜実": 30}))
        self.assertEqual(out, {"菜実": "比較長的一段狀態描述。"})
        self.assertEqual(stats["kept"], 1)
        self.assertEqual(stats["renamed"], 1)

    def test_empty_index_passes_through(self):
        state = {"主角": "未識別角色狀態。"}
        out, stats = normalize_state_keys(state, {}, Counter())
        self.assertEqual(out, state)  # 安全回退：不因缺 analysis 清空
        self.assertEqual(stats["kept"], 1)

    def test_empty_state_is_noop(self):
        out, stats = normalize_state_keys({}, self.index, Counter())
        self.assertEqual(out, {})
        self.assertEqual(stats["kept"], 0)


if __name__ == "__main__":
    unittest.main()
