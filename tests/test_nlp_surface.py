"""A2 surface 掃描 / tokens-join 定位 / source replace 渲染測試。

覆蓋：fix-nlp ``--to`` 全書錯切型態掃描（主上裁示 B：occurrence = 全書
錯切出現清單）、apply-nlp tokens-join length 定位（D2）、source string
replace 渲染（D1/D3/D5）、``_BMESO_TAG_RE`` 自由 label 放寬（PERSON:FEMALE /
BODY 實錘）。

**partial token 錨定（2026-08-16）**：segment_surface_spans 保真守則放寬
（座標保守契約）——join(tok) != source 的錯切段（エピローグ標題缺結尾
``】``）也能錨定；span 帶 ``surface_offset``（surface 在窗口 join 內的起始
偏移）；render-only entry 直接對 source 找 occurrence。

真書 fixtures（實驗書 ch4 型態 1-4 + ch10 seg56 三 NER + ch1 エピローグ標題）：
- seg199 型態 1：``羽根/田``（surface 羽根田 拆成 2 token）
- seg335 型態 1（同窗）：``羽根/田``
- seg342 型態 3：``……羽根田``（單 token 內嵌 surface）＋ 型態 2：``羽根/田先生……``
- seg379 型態 4：``羽根/田先生、す``
- ch1 seg7 エピローグ標題（join != source，缺結尾 ``】``）：``\u3000与/野莉々/子ルー``
"""

from __future__ import annotations

import unittest

from trans_novel.ingest.models import Chapter, Segment
from trans_novel.nlp import refine

# 真書 ch4 型態 1-4（join(tok) == source 實錘，45/29/26/40 逐字元成立）
SEG199_SOURCE = (
    "……俺は今までの学生生活で、羽根田先生のことを恋愛対象として見たことは一度としてなかった。"
)
SEG199_TOK = [
    "…",
    "…",
    "俺",
    "は",
    "今",
    "ま",
    "で",
    "の",
    "学",
    "生生",
    "活",
    "で、",
    "羽根",
    "田",
    "先",
    "生のこ",
    "とを",
    "恋",
    "愛対",
    "象",
    "とし",
    "て見",
    "た",
    "こと",
    "は一",
    "度と",
    "し",
    "て",
    "な",
    "か",
    "った",
    "。",
    "",
]
SEG335_SOURCE = "「ああっ、気持ちいい……気持ちいいですっ、羽根田先生……」"
SEG335_TOK = [
    "「",
    "ああ",
    "っ",
    "、",
    "気持ち",
    "いい",
    "……",
    "気",
    "持",
    "ち",
    "い",
    "いです",
    "っ、",
    "羽根",
    "田",
    "先",
    "生……",
    "」",
    "",
    "",
    "",
    "",
]
SEG342_SOURCE = "「はあ、はあ、はあ……羽根田先生……羽根田先生……」"
SEG342_TOK = [
    "「",
    "はあ",
    "、",
    "はあ",
    "、",
    "はあ",
    "……羽根田",
    "先",
    "生……",
    "羽根",
    "田先生……",
    "」",
    "",
    "",
    "",
    "",
    "",
]
SEG379_SOURCE = "「はあ、はあ、はあ、はあ……ああ……羽根田先生、すげえ気持ちよかった、です……」"
SEG379_TOK = [
    "「",
    "はあ",
    "、",
    "はあ",
    "、",
    "はあ",
    "、",
    "はあ",
    "……ああ…",
    "…",
    "羽根",
    "田先生、す",
    "げ",
    "え気持",
    "ちよ",
    "か",
    "った、",
    "です…",
    "…」",
    "",
    "",
    "",
    "",
    "",
]

# エピローグ標題（ch1 seg7，join != source——HanLP 錯切缺結尾 ``】``、``ルート``
# 切碎）：surface ``与野莉々子`` 的 minimal covering window =
# ``['\u3000与', '野莉々', '子ルー']``，surface_offset = 1（``与`` 落在
# ``\u3000与`` 的 partial 位置、``子`` 落在 ``子ルー`` 的 partial 位置）。
EPILOGUE_SOURCE = "【エピローグ\u3000与野莉々子ルート】"
EPILOGUE_TOK = ["【", "エピローグ", "\u3000与", "野莉々", "子ルー", "ト"]
EPILOGUE_SURFACE = "与野莉々子"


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
        self.assertEqual(spans[0]["surface_offset"], 0)  # 完整 token 型態（窗口首 token 開頭）

    def test_variant3_single_token_embedded(self):
        spans = refine.segment_surface_spans(SEG342_TOK, SEG342_SOURCE, "羽根田")
        # 型態 3（……羽根田）+ 型態 2（羽根/田先生……）兩次出現
        self.assertEqual(len(spans), 2)
        self.assertEqual(spans[0]["window"], ["……羽根田"])
        self.assertEqual(spans[1]["window"], ["羽根", "田先生……"])
        self.assertEqual(spans[0]["offset"], 11)
        self.assertEqual(spans[1]["offset"], 18)
        # 型態 3：surface 羽根田 在窗口 join（……羽根田）內偏移 2
        self.assertEqual(spans[0]["surface_offset"], 2)
        # 型態 2：surface 從窗口首 token 開頭
        self.assertEqual(spans[1]["surface_offset"], 0)

    def test_variant4_two_tokens(self):
        spans = refine.segment_surface_spans(SEG379_TOK, SEG379_SOURCE, "羽根田")
        self.assertEqual(len(spans), 1)
        self.assertEqual(spans[0]["window"], ["羽根", "田先生、す"])
        self.assertEqual(spans[0]["surface_offset"], 0)

    def test_alignable_mismatch_returns_span(self):
        """可對齊 mismatch（缺的是 surface 後方）→ 成功回傳 span（partial 放寬）。

        ``join(tok) == "羽根田"`` != source ``"羽根田先生"``，但 surface 結尾前
        source/join 逐字元相等（缺的是 surface 後方 ``先生``）→ 接受。
        """
        spans = refine.segment_surface_spans(["羽根", "田"], "羽根田先生", "羽根田")
        self.assertEqual(len(spans), 1)
        self.assertEqual(spans[0]["window"], ["羽根", "田"])
        self.assertEqual(spans[0]["surface_offset"], 0)

    def test_non_alignable_mismatch_returns_empty(self):
        """不可對齊 mismatch（surface 前方缺字）→ 安全回 []（座標保守契約）。

        oracle 最小構造：source ``"XfooY"`` / tok ``["foo", "Y"]``——surface
        ``foo`` 在 source 的 offset 1、在 join 的 offset 0，前方缺字 → 跳過。
        """
        self.assertEqual(
            refine.segment_surface_spans(["foo", "Y"], "XfooY", "foo"),
            [],
        )

    def test_epilogue_title_partial_span(self):
        """エピローグ標題（join != source，缺結尾 ``】``）：partial 錨定成功。

        surface ``与野莉々子`` 的 minimal covering window =
        ``['\u3000与', '野莉々', '子ルー']``；surface_offset = 1（``与`` 落在
        ``\u3000与`` 的 partial 位置、``子`` 落在 ``子ルー`` 的 partial 位置）。
        """
        spans = refine.segment_surface_spans(EPILOGUE_TOK, EPILOGUE_SOURCE, EPILOGUE_SURFACE)
        self.assertEqual(len(spans), 1)
        span = spans[0]
        self.assertEqual(span["window"], ["\u3000与", "野莉々", "子ルー"])
        self.assertEqual(span["start_tok"], 2)
        self.assertEqual(span["end_tok"], 4)
        self.assertEqual(span["offset"], 7)  # 【エピローグ　= 7 字元
        self.assertEqual(span["surface_offset"], 1)
        # 驗證：窗口 join 依 surface_offset 切片 == surface
        joined = "".join(span["window"])
        self.assertEqual(
            joined[span["surface_offset"] : span["surface_offset"] + len(EPILOGUE_SURFACE)],
            EPILOGUE_SURFACE,
        )

    def test_same_window_double_occurrence_keeps_offsets(self):
        """同窗口雙 occurrence：單 token 含兩次 surface → 各自 span 保留 offset。"""
        source = "与野莉々子与野莉々子"
        spans = refine.segment_surface_spans(["与野莉々子与野莉々子"], source, "与野莉々子")
        self.assertEqual(len(spans), 2)
        self.assertEqual(spans[0]["offset"], 0)
        self.assertEqual(spans[1]["offset"], 5)
        # 兩次出現同窗口同 surface_offset（find 語義：surface 在窗口 join 內的位置）
        self.assertEqual(spans[0]["surface_offset"], 0)
        self.assertEqual(spans[1]["surface_offset"], 0)
        self.assertEqual(spans[0]["window"], ["与野莉々子与野莉々子"])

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
        chapter = Chapter(
            index=0, segments=[_seg(0, "羽根田先生。", ["羽根", "田", "先生", "。"])[0]]
        )
        variants = refine.collect_surface_variants([chapter], [], "羽根田")
        self.assertEqual(variants, [])

    def test_no_surface_returns_empty(self):
        chapter = Chapter(index=0, segments=[_seg(0, SEG199_SOURCE, SEG199_TOK)[0]])
        sidecars = [{"chapter": 0, "segments": [_seg(0, SEG199_SOURCE, SEG199_TOK)[1]]}]
        self.assertEqual(refine.collect_surface_variants([chapter], sidecars, "不存在"), [])

    def test_partial_variant_keeps_surface_offset(self):
        """エピローグ標題（join != source）：variant 帶 surface_offset = 1。"""
        chapter = Chapter(index=1, segments=[_seg(7, EPILOGUE_SOURCE, EPILOGUE_TOK)[0]])
        sidecars = [{"chapter": 1, "segments": [_seg(7, EPILOGUE_SOURCE, EPILOGUE_TOK)[1]]}]
        variants = refine.collect_surface_variants([chapter], sidecars, EPILOGUE_SURFACE)
        self.assertEqual(len(variants), 1)
        self.assertEqual(variants[0]["tokens"], ["\u3000与", "野莉々", "子ルー"])
        self.assertEqual(variants[0]["surface_offset"], 1)
        self.assertTrue(variants[0]["is_partial"])  # 段級 join != source → render-only
        self.assertEqual(
            variants[0]["occurrences"],
            [{"chapter": 1, "segment": 7, "occurrence": 1}],
        )

    def test_join_equal_variant_not_partial(self):
        """join==source 型態（型態 1/3）is_partial=False——維持 dict_tags 既有
        行為（判準是段級 join 錯切、非 surface_offset > 0，regression 防護）。"""
        chapter = Chapter(
            index=4,
            segments=[
                _seg(199, SEG199_SOURCE, SEG199_TOK)[0],
                _seg(342, SEG342_SOURCE, SEG342_TOK)[0],
            ],
        )
        sidecars = [
            {
                "chapter": 4,
                "segments": [
                    _seg(199, SEG199_SOURCE, SEG199_TOK)[1],
                    _seg(342, SEG342_SOURCE, SEG342_TOK)[1],
                ],
            }
        ]
        variants = refine.collect_surface_variants([chapter], sidecars, "羽根田")
        by_window = {tuple(v["tokens"]): v for v in variants}
        # 型態 1：offset 0；型態 3：offset 2——皆 join==source → 非 partial
        self.assertFalse(by_window[("羽根", "田")]["is_partial"])
        self.assertFalse(by_window[("……羽根田",)]["is_partial"])

    def test_offset_zero_partial_variant(self):
        """錯切段 surface 恰從窗口首 token 開頭（offset=0）→ is_partial=True。

        oracle 構造：source ``"foobarX"`` / tok ``["foo", "bar"]``——段 join
        ``"foobar"`` != source（缺 surface 後方 ``X``），但 surface ``foobar``
        從窗口首 token 開頭、surface_offset=0。offset=0 不該被當「完整 token
        型態」——render-only 判準是段級 join 錯切。
        """
        chapter = Chapter(index=0, segments=[_seg(0, "foobarX", ["foo", "bar"])[0]])
        sidecars = [{"chapter": 0, "segments": [_seg(0, "foobarX", ["foo", "bar"])[1]]}]
        variants = refine.collect_surface_variants([chapter], sidecars, "foobar")
        self.assertEqual(len(variants), 1)
        self.assertEqual(variants[0]["tokens"], ["foo", "bar"])
        self.assertEqual(variants[0]["surface_offset"], 0)
        self.assertTrue(variants[0]["is_partial"])

    def test_same_window_double_occurrence_single_variant(self):
        """同窗口雙 occurrence：單 token 含兩次 surface → 同型態（同 tokens +
        同 surface_offset）合併為一個 variant，occurrence 各自保留。"""
        source = "与野莉々子与野莉々子"
        chapter = Chapter(index=3, segments=[_seg(0, source, ["与野莉々子与野莉々子"])[0]])
        sidecars = [{"chapter": 3, "segments": [_seg(0, source, ["与野莉々子与野莉々子"])[1]]}]
        variants = refine.collect_surface_variants([chapter], sidecars, "与野莉々子")
        self.assertEqual(len(variants), 1)
        self.assertEqual(variants[0]["tokens"], ["与野莉々子与野莉々子"])
        self.assertEqual(variants[0]["surface_offset"], 0)
        self.assertEqual(
            variants[0]["occurrences"],
            [
                {"chapter": 3, "segment": 0, "occurrence": 1},
                {"chapter": 3, "segment": 0, "occurrence": 2},
            ],
        )


class TestLocateSurfaceOccurrence(unittest.TestCase):
    def test_variant1_abs_off(self):
        # 型態 1：羽根/田 → abs_off = 14（……俺は今までの学生生活で、）
        off = refine.locate_surface_occurrence(
            SEG199_TOK, SEG199_SOURCE, ["羽根", "田"], "羽根田", 1
        )
        self.assertEqual(off, 14)
        self.assertEqual(SEG199_SOURCE[off : off + 3], "羽根田")

    def test_variant3_single_token_embedded(self):
        off = refine.locate_surface_occurrence(SEG342_TOK, SEG342_SOURCE, ["……羽根田"], "羽根田", 1)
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
            refine.locate_surface_occurrence(SEG342_TOK, SEG342_SOURCE, ["羽根", "田"], "羽根田", 2)
        )

    def test_join_mismatch_returns_none(self):
        self.assertIsNone(
            refine.locate_surface_occurrence(
                ["羽根", "田"], "羽根田先生", ["羽根", "田"], "羽根田", 1
            )
        )

    def test_surface_not_inside_tokens_returns_none(self):
        self.assertIsNone(
            refine.locate_surface_occurrence(
                SEG199_TOK, SEG199_SOURCE, ["先", "生のこ"], "羽根田", 1
            )
        )

    def test_partial_render_only_finds_by_source(self):
        """partial/render-only（surface_offset 非 None）：直接對 source 找第
        occurrence 次出現，不依賴 sidecar tokenization（join != source 也成功）。"""
        off = refine.locate_surface_occurrence(
            EPILOGUE_TOK,
            EPILOGUE_SOURCE,
            ["\u3000与", "野莉々", "子ルー"],
            EPILOGUE_SURFACE,
            1,
            surface_offset=1,
        )
        self.assertEqual(off, 7)
        self.assertEqual(EPILOGUE_SOURCE[off : off + len(EPILOGUE_SURFACE)], EPILOGUE_SURFACE)

    def test_partial_render_only_occurrence_shortage_returns_none(self):
        self.assertIsNone(
            refine.locate_surface_occurrence(
                EPILOGUE_TOK,
                EPILOGUE_SOURCE,
                ["\u3000与", "野莉々", "子ルー"],
                EPILOGUE_SURFACE,
                2,
                surface_offset=1,
            )
        )

    def test_partial_render_only_zero_occurrence_returns_none(self):
        self.assertIsNone(
            refine.locate_surface_occurrence(
                EPILOGUE_TOK,
                EPILOGUE_SOURCE,
                ["\u3000与", "野莉々", "子ルー"],
                EPILOGUE_SURFACE,
                0,
                surface_offset=1,
            )
        )

    def test_partial_render_only_surface_missing_returns_none(self):
        self.assertIsNone(
            refine.locate_surface_occurrence(
                EPILOGUE_TOK,
                EPILOGUE_SOURCE,
                ["\u3000与", "野莉々", "子ルー"],
                "不存在",
                1,
                surface_offset=1,
            )
        )

    def test_full_token_entry_ignores_surface_offset_none(self):
        """surface_offset=None（完整 token entry）維持既有 tokens-form 行為：
        join != source → None（即使 source 含 surface）。"""
        self.assertIsNone(
            refine.locate_surface_occurrence(
                ["羽根", "田"], "羽根田先生", ["羽根", "田"], "羽根田", 1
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
            f"「はあ、はあ、はあ……{tagged1}先生……{tagged2}先生……」",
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

    def test_overlap_suffix_keeps_longer(self):
        # 子串非前綴（中段/後綴）：長 surface 仍勝，短子串（起點右移）被丟。
        # 如 波多江秀一 含 江秀一（offset 2 起）——現行舊排序會讓短者勝，錯。
        source = "波多江秀一"
        rendered = refine.render_source_annotated(
            source,
            [
                (0, 5, "<PERSON:MALE>波多江秀一</PERSON:MALE>"),
                (2, 5, "<BODY>江秀一</BODY>"),
            ],
        )
        self.assertEqual(rendered, "<PERSON:MALE>波多江秀一</PERSON:MALE>")

    def test_overlap_cross_raises(self):
        # 交叉重疊（互不包含）→ 衝突報錯，不靜默丟實體。
        source = "ABCDEF"
        with self.assertRaises(ValueError):
            refine.render_source_annotated(
                source,
                [
                    (0, 3, "<X>ABC</X>"),
                    (2, 5, "<Y>CDE</Y>"),
                ],
            )

    def test_overlap_equal_length_cross_raises(self):
        # 等長交叉重疊（互不包含）→ 衝突報錯。
        source = "ABCDEF"
        with self.assertRaises(ValueError):
            refine.render_source_annotated(
                source,
                [
                    (0, 3, "<X>ABC</X>"),
                    (1, 4, "<Y>BCD</Y>"),
                ],
            )

    def test_empty_replacements_returns_source(self):
        self.assertEqual(refine.render_source_annotated("原文", []), "原文")

    def test_epilogue_title_partial_render(self):
        """エピローグ標題（partial）：渲染只包 surface ``与野莉々子``，不包
        窗口其他字元（``\u3000`` / ``ルー``）；source 原樣保留。"""
        off = refine.locate_surface_occurrence(
            EPILOGUE_TOK,
            EPILOGUE_SOURCE,
            ["\u3000与", "野莉々", "子ルー"],
            EPILOGUE_SURFACE,
            1,
            surface_offset=1,
        )
        assert off is not None
        tagged = "<PERSON:FEMALE>与野莉々子</PERSON:FEMALE>"
        rendered = refine.render_source_annotated(
            EPILOGUE_SOURCE, [(off, off + len(EPILOGUE_SURFACE), tagged)]
        )
        self.assertEqual(rendered, f"【エピローグ\u3000{tagged}ルート】")


class TestRubyBearingSource(unittest.TestCase):
    """ruby 注音（``〘…〙``）原文：匹配須在剥离後的乾淨文本上做，渲染須還原
    回帶 ruby 原文偏移（主上 2026-09-13 ruby-fix-minimal）。

    真實 fixture：``梅〘うめ〙屋〘や〙敷〘しき〙櫻〘さくら〙子〘こ〙``（clean
    ``梅屋敷櫻子``），sidecar tok ``['梅屋敷', '櫻子']``。
    """

    RUBY_SOURCE = "彼女の名前は、梅〘うめ〙屋〘や〙敷〘しき〙櫻〘さくら〙子〘こ〙。"
    RUBY_TOK = ["彼女", "の", "名前", "は", "、", "梅屋敷", "櫻子", "。"]
    RUBY_SURFACE = "梅屋敷櫻子"
    RUBY_BEARING = "梅〘うめ〙屋〘や〙敷〘しき〙櫻〘さくら〙子〘こ〙"

    def test_segment_surface_spans_finds_ruby(self):
        spans = refine.segment_surface_spans(self.RUBY_TOK, self.RUBY_SOURCE, self.RUBY_SURFACE)
        self.assertEqual(len(spans), 1)
        # offset 須為帶 ruby 原文的起始偏移（梅 在原文位置 7）
        self.assertEqual(spans[0]["offset"], self.RUBY_SOURCE.find("梅"))
        self.assertEqual(spans[0]["window"], ["梅屋敷", "櫻子"])
        self.assertEqual(spans[0]["surface_offset"], 0)

    def test_collect_variants_ruby_not_partial(self):
        """ruby 原文 ``join(tok) != source`` 屬正常，須對乾淨文本比較 →
        is_partial=False（否則每個 ruby 段都被誤判為錯切）。"""
        chapter = Chapter(index=11, segments=[_seg(32, self.RUBY_SOURCE, self.RUBY_TOK)[0]])
        sidecars = [{"chapter": 11, "segments": [_seg(32, self.RUBY_SOURCE, self.RUBY_TOK)[1]]}]
        variants = refine.collect_surface_variants([chapter], sidecars, self.RUBY_SURFACE)
        self.assertEqual(len(variants), 1)
        self.assertEqual(variants[0]["tokens"], ["梅屋敷", "櫻子"])
        self.assertFalse(variants[0]["is_partial"])
        self.assertEqual(
            variants[0]["occurrences"],
            [{"chapter": 11, "segment": 32, "occurrence": 1}],
        )

    def test_locate_surface_span_covers_ruby(self):
        """locate_surface_span 回傳 (start, end) 須涵蓋注音，替換才不截斷 ruby。"""
        span = refine.locate_surface_span(
            self.RUBY_TOK,
            self.RUBY_SOURCE,
            ["梅屋敷", "櫻子"],
            self.RUBY_SURFACE,
            1,
            surface_offset=0,
        )
        self.assertIsNotNone(span)
        start, end = span
        self.assertEqual(self.RUBY_SOURCE[start:end], self.RUBY_BEARING)
        # 渲染：原文 ruby 段被包進 tag，標籤內文為 clean surface
        tagged = f"<X-NER type=PERSON>{self.RUBY_SURFACE}</X-NER>"
        rendered = refine.render_source_annotated(self.RUBY_SOURCE, [(start, end, tagged)])
        self.assertEqual(
            rendered,
            self.RUBY_SOURCE[:start] + tagged + self.RUBY_SOURCE[end:],
        )

    def test_locate_surface_occurrence_back_compat(self):
        """舊 int 契約仍回傳 bearing 起始偏移。"""
        off = refine.locate_surface_occurrence(
            self.RUBY_TOK,
            self.RUBY_SOURCE,
            ["梅屋敷", "櫻子"],
            self.RUBY_SURFACE,
            1,
            surface_offset=0,
        )
        self.assertEqual(off, self.RUBY_SOURCE.find("梅"))


if __name__ == "__main__":
    unittest.main()
