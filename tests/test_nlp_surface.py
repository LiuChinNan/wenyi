"""A2 surface 掃描 / tokens-join 定位 / source replace 渲染測試。

覆蓋：fix-nlp ``--to`` 全書錯切型態掃描（主上裁示 B：occurrence = 全書
錯切出現清單）、apply-nlp tokens-join length 定位（D2）、source string
replace 渲染（D1/D3/D5）、``_BMESO_TAG_RE`` 自由 label 放寬（PERSON:FEMALE /
BODY 實錘）。

真書 fixtures（實驗書 ch4 型態 1-4 + ch10 seg56 三 NER）：
- seg199 型態 1：``羽根/田``（surface 羽根田 拆成 2 token）
- seg335 型態 1（同窗）：``羽根/田``
- seg342 型態 3：``……羽根田``（單 token 內嵌 surface）＋ 型態 2：``羽根/田先生……``
- seg379 型態 4：``羽根/田先生、す``
"""

from __future__ import annotations

import unittest

from trans_novel.ingest.models import Chapter, Segment
from trans_novel.nlp import refine

# 真書 ch4 型態 1-4（join(tok) == source 實錘，45/29/26/40 逐字元成立）
SEG199_SOURCE = "……俺は今までの学生生活で、羽根田先生のことを恋愛対象として見たことは一度としてなかった。"
SEG199_TOK = [
    "…", "…", "俺", "は", "今", "ま", "で", "の", "学", "生生", "活", "で、",
    "羽根", "田", "先", "生のこ", "とを", "恋", "愛対", "象", "とし", "て見",
    "た", "こと", "は一", "度と", "し", "て", "な", "か", "った", "。", "",
]
SEG335_SOURCE = "「ああっ、気持ちいい……気持ちいいですっ、羽根田先生……」"
SEG335_TOK = [
    "「", "ああ", "っ", "、", "気持ち", "いい", "……", "気", "持", "ち", "い",
    "いです", "っ、", "羽根", "田", "先", "生……", "」", "", "", "", "",
]
SEG342_SOURCE = "「はあ、はあ、はあ……羽根田先生……羽根田先生……」"
SEG342_TOK = [
    "「", "はあ", "、", "はあ", "、", "はあ", "……羽根田", "先", "生……",
    "羽根", "田先生……", "」", "", "", "", "", "",
]
SEG379_SOURCE = "「はあ、はあ、はあ、はあ……ああ……羽根田先生、すげえ気持ちよかった、です……」"
SEG379_TOK = [
    "「", "はあ", "、", "はあ", "、", "はあ", "、", "はあ", "……ああ…", "…",
    "羽根", "田先生、す", "げ", "え気持", "ちよ", "か", "った、", "です…", "…」",
    "", "", "", "", "",
]


def _seg(index: int, source: str, tok: list[str]) -> tuple[Segment, dict]:
    return (
        Segment(index=index, source=source),
        {"index": index, "tok": tok, "pos": [], "ner": []},
    )


class TestBmesoTagsForSurface(unittest.TestCase):
    def test_single_width_s_tag(self):
        self.assertEqual(refine.bmeso_tags_for_surface("PERSON:FEMALE", 1), ["S-PERSON:FEMALE"])
        self.assertEqual(refine.bmeso_tags_for_surface("BODY", 1), ["S-BODY"])

    def test_two_width_b_e(self):
        self.assertEqual(refine.bmeso_tags_for_surface("PERSON", 2), ["B-PERSON", "E-PERSON"])

    def test_three_width_b_m_e(self):
        self.assertEqual(
            refine.bmeso_tags_for_surface("PERSON:FEMALE", 3),
            ["B-PERSON:FEMALE", "M-PERSON:FEMALE", "E-PERSON:FEMALE"],
        )

    def test_zero_width_raises(self):
        with self.assertRaises(ValueError):
            refine.bmeso_tags_for_surface("PERSON", 0)


class TestBmesoTagRegexFreeLabel(unittest.TestCase):
    """A2：``_BMESO_TAG_RE`` 放寬自由 label（PERSON:FEMALE / BODY 實錘）。"""

    def test_accepts_free_label_with_subtype(self):
        self.assertTrue(refine.is_valid_ner_tag("S-PERSON:FEMALE"))
        self.assertTrue(refine.is_valid_ner_tag("B-PERSON:FEMALE"))
        self.assertTrue(refine.is_valid_ner_tag("E-PERSON:FEMALE"))

    def test_accepts_pure_label_body(self):
        self.assertTrue(refine.is_valid_ner_tag("S-BODY"))
        self.assertTrue(refine.is_valid_ner_tag("B-BODY"))

    def test_rejects_bare_label_without_prefix(self):
        self.assertFalse(refine.is_valid_ner_tag("WRONG"))
        self.assertFalse(refine.is_valid_ner_tag("PERSON:FEMALE"))

    def test_rejects_o_as_entity(self):
        self.assertFalse(refine.is_valid_ner_tag("O"))


class TestSegmentSurfaceSpans(unittest.TestCase):
    def test_variant1_two_tokens(self):
        spans = refine.segment_surface_spans(SEG199_TOK, SEG199_SOURCE, "羽根田")
        self.assertEqual(len(spans), 1)
        self.assertEqual(spans[0]["window"], ["羽根", "田"])
        self.assertEqual(spans[0]["start_tok"], 12)
        self.assertEqual(spans[0]["end_tok"], 13)
        self.assertEqual(spans[0]["offset"], 14)  # ……俺は今までの学生生活で、= 14 字元

    def test_variant3_single_token_embedded(self):
        spans = refine.segment_surface_spans(SEG342_TOK, SEG342_SOURCE, "羽根田")
        # 型態 3（……羽根田）+ 型態 2（羽根/田先生……）兩次出現
        self.assertEqual(len(spans), 2)
        self.assertEqual(spans[0]["window"], ["……羽根田"])
        self.assertEqual(spans[1]["window"], ["羽根", "田先生……"])
        self.assertEqual(spans[0]["offset"], 11)
        self.assertEqual(spans[1]["offset"], 18)

    def test_variant4_two_tokens(self):
        spans = refine.segment_surface_spans(SEG379_TOK, SEG379_SOURCE, "羽根田")
        self.assertEqual(len(spans), 1)
        self.assertEqual(spans[0]["window"], ["羽根", "田先生、す"])

    def test_join_mismatch_returns_empty(self):
        self.assertEqual(
            refine.segment_surface_spans(["羽根", "田"], "羽根田先生", "羽根田"),
            [],
        )

    def test_empty_surface_returns_empty(self):
        self.assertEqual(refine.segment_surface_spans(SEG199_TOK, SEG199_SOURCE, ""), [])


class TestCollectSurfaceVariants(unittest.TestCase):
    def test_groups_by_form_with_occurrence_ordinal(self):
        chapter = Chapter(
            index=4,
            segments=[
                _seg(199, SEG199_SOURCE, SEG199_TOK)[0],
                _seg(335, SEG335_SOURCE, SEG335_TOK)[0],
                _seg(342, SEG342_SOURCE, SEG342_TOK)[0],
                _seg(379, SEG379_SOURCE, SEG379_TOK)[0],
            ],
        )
        sidecars = [
            {
                "chapter": 4,
                "segments": [
                    _seg(199, SEG199_SOURCE, SEG199_TOK)[1],
                    _seg(335, SEG335_SOURCE, SEG335_TOK)[1],
                    _seg(342, SEG342_SOURCE, SEG342_TOK)[1],
                    _seg(379, SEG379_SOURCE, SEG379_TOK)[1],
                ],
            }
        ]
        variants = refine.collect_surface_variants([chapter], sidecars, "羽根田")
        by_window = {tuple(v["tokens"]): v for v in variants}
        # 型態 1：羽根/田（seg199 + seg335）
        self.assertEqual(
            by_window[("羽根", "田")]["occurrences"],
            [
                {"chapter": 4, "segment": 199, "occurrence": 1},
                {"chapter": 4, "segment": 335, "occurrence": 1},
            ],
        )
        # 型態 2：羽根/田先生……（seg342 第 2 次 surface 出現）
        self.assertEqual(
            by_window[("羽根", "田先生……")]["occurrences"],
            [{"chapter": 4, "segment": 342, "occurrence": 2}],
        )
        # 型態 3：……羽根田（seg342 第 1 次）
        self.assertEqual(
            by_window[("……羽根田",)]["occurrences"],
            [{"chapter": 4, "segment": 342, "occurrence": 1}],
        )
        # 型態 4：羽根/田先生、す（seg379）
        self.assertEqual(
            by_window[("羽根", "田先生、す")]["occurrences"],
            [{"chapter": 4, "segment": 379, "occurrence": 1}],
        )

    def test_skip_chapter_without_sidecar(self):
        chapter = Chapter(index=0, segments=[_seg(0, "羽根田先生。", ["羽根", "田", "先生", "。"])[0]])
        variants = refine.collect_surface_variants([chapter], [], "羽根田")
        self.assertEqual(variants, [])

    def test_no_surface_returns_empty(self):
        chapter = Chapter(index=0, segments=[_seg(0, SEG199_SOURCE, SEG199_TOK)[0]])
        sidecars = [{"chapter": 0, "segments": [_seg(0, SEG199_SOURCE, SEG199_TOK)[1]]}]
        self.assertEqual(refine.collect_surface_variants([chapter], sidecars, "不存在"), [])


class TestLocateSurfaceOccurrence(unittest.TestCase):
    def test_variant1_abs_off(self):
        # 型態 1：羽根/田 → abs_off = 14（……俺は今までの学生生活で、）
        off = refine.locate_surface_occurrence(
            SEG199_TOK, SEG199_SOURCE, ["羽根", "田"], "羽根田", 1
        )
        self.assertEqual(off, 14)
        self.assertEqual(SEG199_SOURCE[off : off + 3], "羽根田")

    def test_variant3_single_token_embedded(self):
        off = refine.locate_surface_occurrence(
            SEG342_TOK, SEG342_SOURCE, ["……羽根田"], "羽根田", 1
        )
        self.assertEqual(off, 11)

    def test_occurrence_ordinal_disambiguates_same_segment(self):
        # seg342 第 2 次出現（型態 2：羽根/田先生……）
        off = refine.locate_surface_occurrence(
            SEG342_TOK, SEG342_SOURCE, ["羽根", "田先生……"], "羽根田", 2
        )
        self.assertEqual(off, 18)
        self.assertEqual(SEG342_SOURCE[off : off + 3], "羽根田")

    def test_occurrence_shortage_returns_none(self):
        # 同段不足 occurrence 序號 → 跳過
        self.assertIsNone(
            refine.locate_surface_occurrence(
                SEG342_TOK, SEG342_SOURCE, ["羽根", "田先生……"], "羽根田", 3
            )
        )

    def test_form_mismatch_returns_none(self):
        # 該次出現的窗口 != tokens（型態不符）→ None
        self.assertIsNone(
            refine.locate_surface_occurrence(
                SEG342_TOK, SEG342_SOURCE, ["羽根", "田"], "羽根田", 2
            )
        )

    def test_join_mismatch_returns_none(self):
        self.assertIsNone(
            refine.locate_surface_occurrence(["羽根", "田"], "羽根田先生", ["羽根", "田"], "羽根田", 1)
        )

    def test_surface_not_inside_tokens_returns_none(self):
        self.assertIsNone(
            refine.locate_surface_occurrence(
                SEG199_TOK, SEG199_SOURCE, ["先", "生のこ"], "羽根田", 1
            )
        )


class TestRenderSourceAnnotated(unittest.TestCase):
    def test_variant1_inline_full_label(self):
        # 型態 1（seg199）：羽根/田 → <PERSON:FEMALE>羽根田</PERSON:FEMALE>先生……
        off = refine.locate_surface_occurrence(
            SEG199_TOK, SEG199_SOURCE, ["羽根", "田"], "羽根田", 1
        )
        assert off is not None
        rendered = refine.render_source_annotated(
            SEG199_SOURCE,
            [(off, off + 3, "<PERSON:FEMALE>羽根田</PERSON:FEMALE>")],
        )
        self.assertIn("<PERSON:FEMALE>羽根田</PERSON:FEMALE>先生", rendered)
        # 非實體文字原樣
        self.assertIn("俺は今までの学生生活で、", rendered)
        self.assertNotIn("<", rendered.replace("<PERSON:FEMALE>羽根田</PERSON:FEMALE>", ""))

    def test_variant34_same_segment_two_forms(self):
        # seg342：型態 3（……羽根田）+ 型態 2（羽根/田先生……）同段兩 NER
        off1 = refine.locate_surface_occurrence(
            SEG342_TOK, SEG342_SOURCE, ["……羽根田"], "羽根田", 1
        )
        off2 = refine.locate_surface_occurrence(
            SEG342_TOK, SEG342_SOURCE, ["羽根", "田先生……"], "羽根田", 2
        )
        assert off1 is not None and off2 is not None
        tagged1 = "<PERSON:FEMALE>羽根田</PERSON:FEMALE>"
        tagged2 = "<BODY>羽根田</BODY>"
        rendered = refine.render_source_annotated(
            SEG342_SOURCE, [(off1, off1 + 3, tagged1), (off2, off2 + 3, tagged2)]
        )
        self.assertEqual(
            rendered,
            "「はあ、はあ、はあ……"
            f"{tagged1}"
            "先生……"
            f"{tagged2}"
            "先生……」",
        )

    def test_reverse_assembly_no_offset_shift(self):
        # ch10 seg56 三 NER 同段實錘：abs_off 降序由後往前，前面插入不偏移後續
        source = "AB羽根田CD羽根田EF羽根田GH"
        # 三個 NER：offset 2（len 3）、7（len 3）、12（len 3）
        rendered = refine.render_source_annotated(
            source,
            [
                (2, 5, "<PERSON>羽根田</PERSON>"),
                (7, 10, "<BODY>羽根田</BODY>"),
                (12, 15, "<PERSON:FEMALE>羽根田</PERSON:FEMALE>"),
            ],
        )
        self.assertEqual(
            rendered,
            "AB<PERSON>羽根田</PERSON>CD<BODY>羽根田</BODY>EF"
            "<PERSON:FEMALE>羽根田</PERSON:FEMALE>GH",
        )

    def test_overlap_skip_shorter_surface(self):
        # 子串衝突：長 surface 先；短 surface 落在已標區間 → 跳過
        source = "X羽根田先生Y"
        rendered = refine.render_source_annotated(
            source,
            [
                (1, 6, "<PERSON>羽根田先生</PERSON>"),
                (1, 4, "<BODY>羽根田</BODY>"),
            ],
        )
        self.assertEqual(rendered, "X<PERSON>羽根田先生</PERSON>Y")

    def test_empty_replacements_returns_source(self):
        self.assertEqual(refine.render_source_annotated("原文", []), "原文")


if __name__ == "__main__":
    unittest.main()
