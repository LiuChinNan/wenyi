"""Analyzer 輸出的字形純化（10-29-llm-zh-glyph-purity）。

守恆點：
- 章梗概 digest 寫回前純化（實測污染 21%）；截斷語義不變（≤400）；
- 書級 analyze() 的中文欄位值純化，**源語字面鍵（source/reading）逐字不動**；
- 逐章證據 scope 在准入閘之後純化描述性值（reconcile 比對走 _norm_name 不破壞）；
- purify_target_values 只轉字形：不改結構、不丟條目、非字串原樣返回。
"""

from __future__ import annotations

import json
import unittest

from trans_novel.agents.analyzer import Analyzer, purify_target_values
from trans_novel.config import Config
from trans_novel.llm.providers.fake import FakeClient


def _make_config() -> Config:
    return Config.from_dict(
        {
            "language": {"source": "ja", "target": "zh_TW"},
            "llm": {
                "provider": "fake",
                "tiers": {
                    "strong": {"model": "p"},
                    "cheap": {"model": "f"},
                    "fast": {"model": "x"},
                },
            },
        }
    )


class TestPurifyTargetValues(unittest.TestCase):
    def test_recurses_and_skips_source_literal_keys(self) -> None:
        data = {
            "style_guide": "叙事节奏要慢",
            "characters": [
                {
                    "source": "卖家",  # 源語字面：逐字不動
                    "reading": "うりわけ",
                    "target": "卖家",  # 目標語值：轉繁
                    "note": "语气亲切",
                }
            ],
            "count": 3,
            "flag": None,
        }
        out = purify_target_values(data, target="zh_TW")
        self.assertEqual(out["style_guide"], "敘事節奏要慢")
        ch = out["characters"][0]
        self.assertEqual(ch["source"], "卖家")
        self.assertEqual(ch["reading"], "うりわけ")
        self.assertEqual(ch["target"], "賣家")
        self.assertEqual(ch["note"], "語氣親切")
        self.assertEqual(out["count"], 3)
        self.assertIsNone(out["flag"])
        # 原物件不被就地修改（純函式）
        self.assertEqual(data["style_guide"], "叙事节奏要慢")

    def test_non_tw_target_noop(self) -> None:
        data = {"tone": "叙事"}
        self.assertEqual(purify_target_values(data, target="zh_CN"), data)


class TestAnalyzePurify(unittest.TestCase):
    def test_book_analysis_purified_source_untouched(self) -> None:
        """analyze()：風格鍵/角色 target 純化；source/reading 源語字面不動。"""

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "content_rating": "R-18+",
                    "genre": "成人向恋爱",
                    "tone": "轻松",
                    "style_guide": "叙事节奏明快",
                    "characters": [
                        {
                            "source": "菜実",
                            "target": "菜实",
                            "reading": "なおみ",
                            "note": "语气稚气",
                        }
                    ],
                    "terms": [],
                },
                ensure_ascii=False,
            )

        agent = Analyzer(FakeClient(handler=handler), _make_config())
        data = agent.analyze("サンプル")
        self.assertEqual(data["genre"], "成人向戀愛")
        self.assertEqual(data["style_guide"], "敘事節奏明快")
        ch = data["characters"][0]
        self.assertEqual(ch["source"], "菜実")  # 日文漢字字面不動
        self.assertEqual(ch["target"], "菜實")  # 实→實（zhconv 表內）
        self.assertEqual(ch["note"], "語氣稚氣")

    def test_chapter_digest_and_scope_purified(self) -> None:
        """analyze_chapter_once：digest 純化；scope 證據描述值純化、source 不動。"""
        source = "田中が「そのままのあたしでいる」と言った。"

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "digest": "她与他会继续这样，节奏缓慢地推进关系。",
                    "characters": [
                        {
                            "source": "田中",
                            "target": "田中",
                            "age": "二十多岁",
                        }
                    ],
                    "terms": [],
                    "style_note": "叙述用词简洁",
                },
                ensure_ascii=False,
            )

        agent = Analyzer(FakeClient(handler=handler), _make_config())
        outcome = agent.analyze_chapter_once(source, window=8000, book_brief="b")
        self.assertEqual(outcome["digest"], "她與他會繼續這樣，節奏緩慢地推進關係。")
        ch = outcome["scope"]["characters"][0]
        self.assertEqual(ch["source"], "田中")
        self.assertEqual(ch["age"], "二十多歲")
        self.assertEqual(outcome["scope"]["style_note"], "敘述用詞簡潔")


if __name__ == "__main__":
    unittest.main()
