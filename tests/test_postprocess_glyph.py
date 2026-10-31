"""字形純化（postprocess.glyph）測試：確定性 s2t ＋ 日文保護區。

守恆點：
- 簡體字形轉繁（含歧義字交给 zhconv 片語字典：心里→心裡、干部→幹部）；
- **含假名的 CJK 連續段逐字不動**（日文引文與混排不被改壞：会うために会った）；
- 冪等（二次套用逐字相同）；
- 非繁體目標／非中文內容 no-op；
- 長度不變（不截斷、不丟字）。
"""

from __future__ import annotations

import unittest

from trans_novel.postprocess.glyph import purify_zh_glyphs

TW = "zh_TW"


class TestPurifyZhGlyphs(unittest.TestCase):
    def test_simplified_glyphs_are_converted(self) -> None:
        """污染樣本轉繁（實測註記裡的高頻污染字）。"""
        self.assertIn("節奏", purify_zh_glyphs("她已經在节奏中段", target=TW))
        self.assertIn("接納", purify_zh_glyphs("命令式接纳", target=TW))
        self.assertIn("徹底", purify_zh_glyphs("菜実徹彻底底回歸", target=TW))

    def test_ambiguous_glyphs_use_phrase_dictionary(self) -> None:
        """一簡對多繁交給 zhconv 片語規則（比人工白名單準）。"""
        self.assertEqual(purify_zh_glyphs("心里", target=TW), "心裡")
        self.assertEqual(purify_zh_glyphs("干部", target=TW), "幹部")
        self.assertEqual(purify_zh_glyphs("里", target=TW), "裡")

    def test_kana_runs_are_protected_verbatim(self) -> None:
        """含假名的連續段逐字不動（zhconv 會把日文的 会/売 誤當簡體）。"""
        for text in (
            "会うために会った",  # 会→會 是已知誤轉，必須保護
            "そのままのあたしでいる",
            "彼が売却した",
            "台風が来る",
            "射精〘で〙る",
            "魔法遣い",
        ):
            self.assertEqual(purify_zh_glyphs(text, target=TW), text, text)

    def test_chinese_glued_to_kana_still_converted(self) -> None:
        """保護區逐字收斂（10-29 P1）：緊鄰日文的中文簡體字照轉，歧義字才跳過。"""
        self.assertEqual(
            purify_zh_glyphs("グリグリ的拟态语双义层", target=TW),
            "グリグリ的擬態語雙義層",
        )
        # 歧義字（日文也用）必須逐字不動
        for text in ("与える", "来る", "体を震わせた", "数える"):
            self.assertEqual(purify_zh_glyphs(text, target=TW), text, text)

    def test_japanese_quote_inside_chinese_prose_is_protected(self) -> None:
        """中文敘述夾日文引文：只轉中文側，引文原樣保留。"""
        src = "此處「オタ入ってる」是極度省略的口語碎片，主語与助詞一併切除。"
        out = purify_zh_glyphs(src, target=TW)
        self.assertIn("「オタ入ってる」", out)
        self.assertIn("主語與助詞", out)  # 与→與
        self.assertNotIn("与", out)

    def test_japanese_shinjitai_not_in_table_are_safe(self) -> None:
        """日文新字體（zhconv 表內沒有）：引號內引文保留、引號外裸字轉繁。

        2026-10-31 改（主上：改 glyph 保護區）：實測註記混進「我菜実？」「処女」
        這類裸新字體，舊行為會讓它們留在成稿裡；現行契約只保護引號內的引文
        （「発射」「実験」是取材），中文字側一律轉繁。
        """
        for text in ("「発射」", "「経験」", "「実験」", "「範囲」", "「機能」"):
            self.assertEqual(purify_zh_glyphs(text, target=TW), text, text)
        for text, want in (
            ("発射", "發射"),
            ("経験", "經驗"),
            ("実験", "實驗"),
            ("範囲", "範圍"),
            ("機能", "機能"),
            ("我菜実？", "我菜實？"),
            ("処女", "處女"),
        ):
            self.assertEqual(purify_zh_glyphs(text, target=TW), want, text)

    def test_idempotent(self) -> None:
        """冪等：二次套用逐字相同（對齊標點規範化的冪等契約）。"""
        samples = [
            "她已經在节奏中段，心里想著被注視的羞恥。",
            "此處「そのままのあたしでいる」是轉折落點，她答應繼續這樣。",
            "命令式接纳让羞耻感失去附著點。",
        ]
        for text in samples:
            once = purify_zh_glyphs(text, target=TW)
            self.assertEqual(purify_zh_glyphs(once, target=TW), once, text)

    def test_non_traditional_targets_are_noop(self) -> None:
        """zh_CN／英文目標不受影響（語言閘）。"""
        text = "她已经节奏中段。"
        self.assertEqual(purify_zh_glyphs(text, target="zh_CN"), text)
        self.assertEqual(purify_zh_glyphs(text, target="en"), text)
        self.assertEqual(purify_zh_glyphs(text, target=""), text)

    def test_non_cjk_and_empty_are_unchanged(self) -> None:
        for text in ("", "   ", "OK 123 <b>hi</b>", "abcdef", "100% 完了です"):
            self.assertEqual(purify_zh_glyphs(text, target=TW), text, repr(text))

    def test_length_preserved(self) -> None:
        """1:1 字形映射：長度不變（不截斷、不丟字）。"""
        text = "她已經在节奏中段，「オタ入ってる」与心裡的想法相反。"
        self.assertEqual(len(purify_zh_glyphs(text, target=TW)), len(text))


if __name__ == "__main__":
    unittest.main()
