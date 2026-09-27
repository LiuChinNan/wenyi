"""確定性逐書日語語氣說話人建議器測試。

覆蓋（implement.md step 5 後端驗收）：
- cue 抽取（confirmed-only 輸入）
- direct-vs-mixed 處理（整段直引授權，混合/敘述不授權）
- 一人稱字形保留（あたし vs アタシ 不可 kana-fold）
- 字面 escape（口頭禪 / re.escape 兜底）
- 引號/話語末位邊界（わ vs だわ）
- NFKC 自一致（……→ASCII「...」後 pattern 仍命中；ん…… 回歸）
- 巢狀引號（內層『』轉述他人語氣）不授權
- 語末重疊去權（じゃねえ 不與 ねえ 同位置雙計票）
- 口頭禪錨點溯源（含短語的引文）+ 不覆寫通用文法 cue
- 稱呼 vs 說話人（稱呼指向聽者，非說話人）
- 衝突 cue / conjunction 行為（頂部平手 → ambiguous；建議附落選候選）
- 確定性輸出（重跑一致）
- 逐書隔離（規則只來自本書確認對話）
- 棄權（無命中 → none；平手 → ambiguous）
- API 只讀投影零副作用（章節 JSON / events.jsonl 不變）+ 章級 roster 對齊
  speaker-batch 校驗宇宙 + 不存在章 → 404 語意（FileNotFoundError）
"""

from __future__ import annotations

import os
import tempfile
import unittest

from trans_novel.agents.voice_classifier import (
    build_ordered_pair_rules,
    build_voice_rules,
    is_direct_quote,
    ordered_pairs,
    quote_spans,
    span_hits,
    suggest_speakers,
)
from trans_novel.ingest.models import Chapter, Segment


def _make_chapters() -> list[Chapter]:
    """構造含確認直引 + 未標註候選的測試章節。

    確認直引（授權 cue→speaker）：
    - 与野: `「アタシ、これ面白いね」`（アタシ）+ `「…じゃねえ」`（じゃねえ）
    - 波多江: `「俺がやるよ」`（俺）
    - 柊木: `「あたし、そうなんだね」`（あたし）+ `「秀一くん、これ面白いね」`（くん）
    - 与野 + 波多江 共用 `「…そうだろ」`（だろ → 衝突）
    未標註候選（無 status）：
    - `「アタシ、これ面白いねえ」` → 与野
    - `「俺がやるよ」` → 波多江
    - `「あたし、そうなんだね」` → 柊木
    - `「…そうだろ」`（只命中衝突的 だろ）→ ambiguous
    - `「今日は天気がいいね」`（無 cue 命中）→ none
    """
    ch0 = Chapter(
        index=0,
        title="第1章",
        segments=[
            # 確認直引
            Segment(index=0, source="与野は教室で本を読んでいた。"),  # 敘事（非候選）
            Segment(index=1, source="「アタシ、これ面白いね」",
                    meta={"speaker": "与野", "conf": 0.9, "status": "confirmed"}),
            Segment(index=2, source="「…いいだろ」",
                    meta={"speaker": "与野", "conf": 0.8, "status": "confirmed"}),
            Segment(index=3, source="「俺がやるよ」",
                    meta={"speaker": "波多江", "conf": 0.7, "status": "confirmed"}),
            Segment(index=4, source="「あたし、いいわ」",
                    meta={"speaker": "柊木", "conf": 0.85, "status": "confirmed"}),
            Segment(index=5, source="「…そうだろ」",
                    meta={"speaker": "与野", "conf": 0.6, "status": "confirmed"}),
            Segment(index=6, source="「…そうだろ」",
                    meta={"speaker": "波多江", "conf": 0.6, "status": "confirmed"}),
            # 未標註候選
            Segment(index=7, source="「アタシ、これ面白いねえ」"),
            Segment(index=8, source="「俺がやるよ」"),
            Segment(index=9, source="「あたし、そうなんだね」"),
            Segment(index=10, source="「…そうだろ」"),
            Segment(index=11, source="「今日は天気がいいね」"),
            Segment(index=12, source="「秀一くん、これ面白いね」",
                    meta={"speaker": "柊木", "conf": 0.8, "status": "confirmed"}),
            Segment(index=13, source="「あたし、そうだわ」",
                    meta={"speaker": "柊木", "conf": 0.8, "status": "confirmed"}),
        ],
    )
    ch1 = Chapter(
        index=1,
        title="第2章",
        segments=[
            Segment(index=0, source="「アタシ、これ面白いね」",
                    meta={"speaker": "与野", "conf": 0.9, "status": "confirmed"}),
            Segment(index=1, source="「俺がやるよ」",
                    meta={"speaker": "波多江", "conf": 0.7, "status": "confirmed"}),
            Segment(index=2, source="「あたし、そうなんだね」",
                    meta={"speaker": "柊木", "conf": 0.85, "status": "confirmed"}),
        ],
    )
    return [ch0, ch1]


def _roster() -> list[dict]:
    return [
        {"source": "与野", "target": "与野", "gender": "女", "aliases": ["与野さん"]},
        {"source": "波多江", "target": "波多江", "gender": "男", "aliases": []},
        {"source": "柊木", "target": "柊木", "gender": "女", "aliases": []},
    ]


class TestCueExtraction(unittest.TestCase):
    """cue 抽取：confirmed-only 輸入 + direct-vs-mixed + 字形保留。"""

    def test_confirmed_only_inputs(self):
        """只有 status=confirmed 且 speaker 非空的段授權規則；auto/unresolved 不授權。"""
        chapters = _make_chapters()
        rules = build_voice_rules(chapters, _roster())
        # アタシ 只由 与野 使用 → decisive
        self.assertEqual(rules["アタシ"]["speakers"], {"与野"})
        self.assertEqual(rules["アタシ"]["role"], "decisive")
        # 俺 只由 波多江 使用 → decisive
        self.assertEqual(rules["俺"]["speakers"], {"波多江"})
        self.assertEqual(rules["俺"]["role"], "decisive")
        # あたし 只由 柊木 使用 → decisive
        self.assertEqual(rules["あたし"]["speakers"], {"柊木"})
        self.assertEqual(rules["あたし"]["role"], "decisive")

    def test_direct_vs_mixed(self):
        """整段直引授權；混合/敘述段命中不授權（不進 rules）。"""
        # 敘事段（非直引）不授權
        self.assertFalse(is_direct_quote("与野は教室で本を読んでいた。"))
        self.assertTrue(is_direct_quote("「アタシ、これ面白いね」"))
        # 混合段（敘事 + 引號）不授權
        self.assertFalse(is_direct_quote("彼は言った「俺がやるよ」と。"))

    def test_written_form_preservation(self):
        """一人稱保留原字形：あたし 與 アタシ 不可 kana-fold，各綁定不同說話人。"""
        chapters = _make_chapters()
        rules = build_voice_rules(chapters, _roster())
        # 兩個一人稱 cue 各自綁定唯一說話人（不互相合併）
        self.assertEqual(rules["あたし"]["speakers"], {"柊木"})
        self.assertEqual(rules["アタシ"]["speakers"], {"与野"})
        # 字形不同 → 兩個獨立 key
        self.assertIn("あたし", rules)
        self.assertIn("アタシ", rules)

    def test_cue_patterns_match_normalized(self):
        """自一致守衛：每條通用文法 pattern 必須命中「含原字形 cue 之引句」的 NFKC 正規化結果。

        防 NFKC 相容分解（……→ASCII「...」）與 pattern 空間漂移——ん…… cue 曾因
        pattern 留在未正規化空間而永不命中（mining 與 matching 同時失效）。
        """
        from trans_novel.agents.voice_classifier import _CUE_FAMILIES, Cue, normalize_text

        wraps = {"final": "「あの{}」", "opening": "「{}、うん」"}
        for text, pat, family, _role in _CUE_FAMILIES:
            wrapped = wraps.get(family, "「{}だ」").format(text)
            norm = normalize_text(wrapped)
            cue = Cue(text, pat, family, _role)
            self.assertTrue(
                cue.regex.search(norm),
                f"cue {text!r} pattern {pat!r} 不命中正規化引句 {norm!r}",
            )

    def test_opening_cue_nfkc_mined_and_matched(self):
        """回歸：ん……（U+2026）經 NFKC 變「...」後仍須被開頭 cue 命中（mining + matching）。"""
        chapters = [
            Chapter(
                index=0,
                title="x",
                segments=[
                    Segment(index=0, source="「ん……、いいだろ」",
                            meta={"speaker": "羽根田", "conf": 0.9, "status": "confirmed"}),
                    Segment(index=1, source="「ん……、そうだね」"),
                ],
            )
        ]
        roster = [{"source": "羽根田", "target": "羽根田", "gender": "女", "aliases": []}]
        rules = build_voice_rules(chapters, roster)
        self.assertIn("ん……", rules)
        self.assertEqual(rules["ん……"]["speakers"], {"羽根田"})
        s1 = [s for s in suggest_speakers(chapters, roster, rules) if s.segment_index == 1][0]
        self.assertEqual(s1.status, "suggested")
        self.assertEqual(s1.speaker, "羽根田")
        self.assertIn("ん……", s1.matched_cues)

    def test_nested_quote_not_authorized(self):
        """巢狀引號（內層『』轉述他人語氣）不授權 cue→speaker 規則。"""
        nested = "「彼は『俺がやる』と言った」"
        self.assertFalse(is_direct_quote(nested))
        chapters = [
            Chapter(
                index=0,
                title="x",
                segments=[
                    Segment(index=0, source=nested,
                            meta={"speaker": "柊木", "conf": 0.9, "status": "confirmed"}),
                ],
            )
        ]
        rules = build_voice_rules(
            chapters, [{"source": "柊木", "target": "柊木", "gender": "女", "aliases": []}]
        )
        # 內層『俺がやる』的 俺 是被轉述的他人自稱，不得綁到段標籤說話人
        self.assertNotIn("俺", rules)


class TestMatcher(unittest.TestCase):
    """匹配器：suggested / ambiguous / none + 邊界 + 確定性。"""

    def _suggestions(self) -> list:
        chapters = _make_chapters()
        roster = _roster()
        rules = build_voice_rules(chapters, roster)
        return suggest_speakers(chapters, roster, rules)

    def test_suggested_by_self_form(self):
        """一人稱（decisive）命中 → suggested，附命中 cue + 確認錨點。"""
        sugg = {s.segment_index: s for s in self._suggestions() if s.chapter_index == 0}
        # 段 7：「アタシ、これ面白いねえ」→ 与野
        s7 = sugg[7]
        self.assertEqual(s7.status, "suggested")
        self.assertEqual(s7.speaker, "与野")
        self.assertIn("アタシ", s7.matched_cues)
        self.assertTrue(s7.anchors, "suggested 應附確認錨點")
        # 段 8：「俺がやるよ」→ 波多江
        self.assertEqual(sugg[8].status, "suggested")
        self.assertEqual(sugg[8].speaker, "波多江")
        # 段 9：「あたし、そうなんだね」→ 柊木
        self.assertEqual(sugg[9].status, "suggested")
        self.assertEqual(sugg[9].speaker, "柊木")

    def test_ambiguous_on_colliding_cue(self):
        """只命中衝突 cue（だろ 由 与野+波多江 共用）→ ambiguous，colliding 列出競合說話人。"""
        sugg = {s.segment_index: s for s in self._suggestions() if s.chapter_index == 0}
        s10 = sugg[10]
        self.assertEqual(s10.status, "ambiguous")
        self.assertIsNone(s10.speaker)
        self.assertEqual(sorted(s10.colliding), ["与野", "波多江"])

    def test_none_on_no_hit(self):
        """無 cue 命中 → none。"""
        sugg = {s.segment_index: s for s in self._suggestions() if s.chapter_index == 0}
        s11 = sugg[11]
        self.assertEqual(s11.status, "none")
        self.assertEqual(s11.matched_cues, [])
        self.assertIsNone(s11.speaker)

    def test_utterance_final_boundary(self):
        """話語末位邊界：`だわ」` 命中 だわ（非 わ）；裸 `わ」`（前非 だ）命中 わ。"""
        from trans_novel.agents.voice_classifier import _collect_cue_hits
        rules = build_voice_rules(_make_chapters(), _roster())
        # 段末 `だわ」` → 命中 だわ，不命中 わ（?<!だ 排除）
        hits_dawo = _collect_cue_hits("「…そうだなだわ」", rules)
        self.assertIn("だわ", hits_dawo)
        self.assertNotIn("わ", hits_dawo)
        # 段末裸 `わ」`（前非 だ）→ 命中 わ
        hits_wa = _collect_cue_hits("「…そうなんだわ」", rules)
        # 「…そうなんだわ」末是 だわ，所以命中 だわ not わ
        self.assertIn("だわ", hits_wa)
        self.assertNotIn("わ", hits_wa)
        hits_wa2 = _collect_cue_hits("「…いいわ」", rules)
        self.assertIn("わ", hits_wa2)
        self.assertNotIn("だわ", hits_wa2)

    def test_final_overlap_single_vote(self):
        """語末重疊去權：じゃねえ 段不與 ねえ 同位置雙計票（否則平手誤判 ambiguous）。"""
        chapters = [
            Chapter(
                index=0,
                title="x",
                segments=[
                    Segment(index=0, source="「…じゃねえ」",
                            meta={"speaker": "波多江", "conf": 0.9, "status": "confirmed"}),
                    Segment(index=1, source="「…ねえ」",
                            meta={"speaker": "与野", "conf": 0.9, "status": "confirmed"}),
                    Segment(index=2, source="「…じゃねえ」"),
                ],
            )
        ]
        roster = _roster()
        rules = build_voice_rules(chapters, roster)
        # ねえ pattern 排除 じゃ 前綴 → ねえ 規則只綁 与野
        self.assertEqual(rules["じゃねえ"]["speakers"], {"波多江"})
        self.assertEqual(rules["ねえ"]["speakers"], {"与野"})
        s2 = [s for s in suggest_speakers(chapters, roster, rules) if s.segment_index == 2][0]
        self.assertEqual(s2.status, "suggested")
        self.assertEqual(s2.speaker, "波多江")

    def test_habitual_anchor_provenance(self):
        """口頭禪錨點 = 全部實際包含該短語的確認直引（閉項集 maximal 形＋完整錨點）。"""
        chapters = [
            Chapter(
                index=0,
                title="x",
                segments=[
                    Segment(index=0, source="「ん……、ああ」",
                            meta={"speaker": "羽根田", "conf": 0.9, "status": "confirmed"}),
                    Segment(index=1, source="「ん……、今日だろ」",
                            meta={"speaker": "羽根田", "conf": 0.9, "status": "confirmed"}),
                    Segment(index=2, source="「そう、今日だろ」",
                            meta={"speaker": "羽根田", "conf": 0.9, "status": "confirmed"}),
                ],
            )
        ]
        rules = build_voice_rules(
            chapters, [{"source": "羽根田", "target": "羽根田", "gender": "女", "aliases": []}]
        )
        # 「、今日だろ」與「、今日だろ」」同支持（ch0:1/ch0:2）→ 只輸出 maximal 形
        self.assertNotIn("、今日だろ", rules)
        self.assertIn("、今日だろ」", rules)
        self.assertEqual(rules["、今日だろ」"]["anchors"], ["ch0:1", "ch0:2"])

    def test_habitual_distinct_support_not_occurrence(self):
        """同段重複 68 次只計一段：distinct 支持度（R1 禁 occurrence 計數）。"""
        from trans_novel.agents.voice_classifier import _extract_habitual_phrases

        repeat = "ベラベラ" * 34  # 同段內大量重複
        quotes = {
            "話者A": [f"「{repeat}だよ」"] * 1 + ["「今日はいい天気だよ」"],
            "話者B": ["「今日はいい天気だよ」", "「明日もいい天気だよ」"],
        }
        phrases = _extract_habitual_phrases(quotes)
        # 話者A 單段重複不應僅憑 occurrence 灌出規則：需 ≥2 distinct 段
        a_only_single = [p for p, sp, _a in phrases if sp == "話者A"]
        for p in a_only_single:
            self.assertNotIn("ベラベラベラ", p)

    def test_habitual_closed_collapses_family(self):
        """ベラベラ族收斂為單一閉項集（同支持子串不輸出，R2）。"""
        chapters = [
            Chapter(
                index=0,
                title="x",
                segments=[
                    Segment(index=i, source="「ベラベラだよ」",
                            meta={"speaker": "羽根田", "conf": 0.9, "status": "confirmed"})
                    for i in range(3)
                ] + [
                    Segment(index=10, source="「今日はいい天気だよ」",
                            meta={"speaker": "柊木", "conf": 0.9, "status": "confirmed"}),
                    Segment(index=11, source="「明日もいい天気だよ」",
                            meta={"speaker": "柊木", "conf": 0.9, "status": "confirmed"}),
                ],
            )
        ]
        rules = build_voice_rules(
            chapters,
            [
                {"source": "羽根田", "target": "羽根田", "gender": "女", "aliases": []},
                {"source": "柊木", "target": "柊木", "gender": "女", "aliases": []},
            ],
        )
        bela = sorted(k for k, v in rules.items() if "ベラベラ" in k and v["speakers"] == {"羽根田"})
        self.assertTrue(bela, "ベラベラ族應有輸出")
        # 同支持子串只留 maximal：任兩輸出不得互為子串且同錨點
        for i, a in enumerate(bela):
            for b in bela[i + 1:]:
                if a in b or b in a:
                    self.assertNotEqual(
                        rules[a]["anchors"], rules[b]["anchors"],
                        f"同支持子串未收斂：{a!r} vs {b!r}",
                    )

    def test_habitual_cross_segment_phrase_kept(self):
        """ジャパニーズ類（≥2 distinct 段、跨段）不被同段重複擠出（R1 自然成立）。"""
        chapters = [
            Chapter(
                index=0,
                title="x",
                segments=[
                    Segment(index=0, source="「ジャパニーズだよ」",
                            meta={"speaker": "羽根田", "conf": 0.9, "status": "confirmed"}),
                    Segment(index=1, source="「ジャパニーズだね」",
                            meta={"speaker": "羽根田", "conf": 0.9, "status": "confirmed"}),
                    Segment(index=2, source="「今日はいい天気だよ」",
                            meta={"speaker": "柊木", "conf": 0.9, "status": "confirmed"}),
                    Segment(index=3, source="「明日もいい天気だよ」",
                            meta={"speaker": "柊木", "conf": 0.9, "status": "confirmed"}),
                ],
            )
        ]
        rules = build_voice_rules(
            chapters,
            [
                {"source": "羽根田", "target": "羽根田", "gender": "女", "aliases": []},
                {"source": "柊木", "target": "柊木", "gender": "女", "aliases": []},
            ],
        )
        keep = [k for k in rules if "ジャパニーズ" in k]
        self.assertTrue(keep, "跨段短語應入選")
        for k in keep:
            self.assertGreaterEqual(len(rules[k]["anchors"]), 2)

    def test_habitual_no_overwrite_static(self):
        """口頭禪撞通用文法 cue 名（でございます）→ 保留通用文法規則（錨點較全）。"""
        chapters = [
            Chapter(
                index=0,
                title="x",
                segments=[
                    Segment(index=0, source="「でございますか」",
                            meta={"speaker": "総理", "conf": 0.9, "status": "confirmed"}),
                    Segment(index=1, source="「でございますか」",
                            meta={"speaker": "総理", "conf": 0.9, "status": "confirmed"}),
                ],
            )
        ]
        rules = build_voice_rules(
            chapters, [{"source": "総理", "target": "総理", "gender": "男", "aliases": []}]
        )
        self.assertEqual(rules["でございます"]["speakers"], {"総理"})
        # 通用文法錨點 = 全部確認命中，不被口頭禪條目覆寫成單錨點
        self.assertEqual(rules["でございます"]["anchors"], ["ch0:0", "ch0:1"])

    def test_suggested_excludes_alternatives(self):
        """suggested 附落選候選（design step 6：excluded alternatives）。"""
        chapters = [
            Chapter(
                index=0,
                title="x",
                segments=[
                    Segment(index=0, source="「俺がやるよ」",
                            meta={"speaker": "波多江", "conf": 0.9, "status": "confirmed"}),
                    Segment(index=1, source="「…そうだろ」",
                            meta={"speaker": "与野", "conf": 0.6, "status": "confirmed"}),
                    Segment(index=2, source="「…そうだろ」",
                            meta={"speaker": "波多江", "conf": 0.6, "status": "confirmed"}),
                    Segment(index=3, source="「俺がやるよ、そうだろ」"),
                ],
            )
        ]
        roster = _roster()
        rules = build_voice_rules(chapters, roster)
        s3 = [s for s in suggest_speakers(chapters, roster, rules) if s.segment_index == 3][0]
        self.assertEqual(s3.status, "suggested")
        self.assertEqual(s3.speaker, "波多江")
        # 与野 得分較低 → 落選候選列入 colliding
        self.assertEqual(s3.colliding, ["与野"])

    def test_address_cue_is_hearer_not_speaker(self):
        """稱呼 cue（くん/きみ/お前）指向聽者；不單獨授權說話人。"""
        from trans_novel.agents.voice_classifier import _collect_cue_hits
        rules = build_voice_rules(_make_chapters(), _roster())
        # 「秀一くん、これ面白いね」→ 命中 くん（address，supporting）
        hits = _collect_cue_hits("「秀一くん、これ面白いね」", rules)
        self.assertIn("くん", hits)
        # 稱呼是 supporting，單獨不授權 → 若只命中 くん 且無其他 cue，應棄權
        # 構造：只含 くん 的段
        rules2 = {
            "くん": {"speakers": {"柊木"}, "role": "supporting", "anchors": ["ch0:5"]},
        }
        hits2 = _collect_cue_hits("「秀一くん」", rules2)
        self.assertEqual(hits2, ["くん"])

    def test_deterministic_output(self):
        """重跑匹配器輸出完全一致（確定性）。"""
        chapters = _make_chapters()
        roster = _roster()
        r1 = build_voice_rules(chapters, roster)
        s1 = suggest_speakers(chapters, roster, r1)
        r2 = build_voice_rules(chapters, roster)
        s2 = suggest_speakers(chapters, roster, r2)
        self.assertEqual(
            [x.to_dict() for x in s1],
            [x.to_dict() for x in s2],
            "確定性：兩次運行輸出應一致",
        )

    def test_per_book_isolation(self):
        """規則只來自本書確認對話；換一本書（不同確認集）→ 不同 rules。"""
        # 本書：与野 用 アタシ
        chapters = _make_chapters()
        rules = build_voice_rules(chapters, _roster())
        self.assertEqual(rules["アタシ"]["speakers"], {"与野"})
        # 另一本書：只有 波多江 用 俺（与野 不用任何一人稱）
        other_ch = Chapter(
            index=0,
            title="他書",
            segments=[
                Segment(index=0, source="「俺がやるよ」",
                        meta={"speaker": "波多江", "conf": 0.7, "status": "confirmed"}),
            ],
        )
        other_roster = [{"source": "波多江", "target": "波多江", "gender": "男", "aliases": []}]
        other_rules = build_voice_rules([other_ch], other_roster)
        # 他書沒有 アタシ 規則（逐書隔離）
        self.assertNotIn("アタシ", other_rules)
        self.assertEqual(other_rules["俺"]["speakers"], {"波多江"})

    def test_roster_filters_speakers(self):
        """roster 過濾：確認說話人不在 roster → 不進 rules。"""
        ch = Chapter(
            index=0,
            title="x",
            segments=[
                Segment(index=0, source="「アタシ、これ面白いね」",
                        meta={"speaker": "与野", "conf": 0.9, "status": "confirmed"}),
                Segment(index=1, source="「俺がやるよ」",
                        meta={"speaker": "神秘人", "conf": 0.7, "status": "confirmed"}),
            ],
        )
        roster = [{"source": "与野", "target": "与野", "gender": "女", "aliases": []}]
        rules = build_voice_rules([ch], roster)
        # 神秘人 不在 roster → 俺 規則只綁定 与野？不，俺 只由 神秘人 使用，被過濾掉
        self.assertNotIn("俺", rules)
        self.assertEqual(rules["アタシ"]["speakers"], {"与野"})


class TestApiProjection(unittest.TestCase):
    """API 只讀投影零副作用（章節 JSON / events.jsonl 不變）。"""

    def _make_store(self, d: str):
        from trans_novel.pipeline.runstore import RunStore

        store = RunStore(os.path.join(d, "state", "book"))
        store.ensure_dirs()
        store._write_json(
            store.manifest_path,
            {
                "title": "測試之書",
                "source_lang": "ja",
                "target_lang": "zh-TW",
                "chapters": [
                    {"index": 0, "title": "第1章", "status": "done"},
                    {"index": 1, "title": "第2章", "status": "done"},
                ],
            },
        )
        ch0 = Chapter(
            index=0,
            title="第1章",
            segments=[
                Segment(index=0, source="「アタシ、これ面白いね」",
                        meta={"speaker": "与野", "conf": 0.9, "status": "confirmed"}),
                Segment(index=1, source="「俺がやるよ」",
                        meta={"speaker": "波多江", "conf": 0.7, "status": "confirmed"}),
                Segment(index=2, source="「アタシ、これ面白いねえ」"),
            ],
        )
        ch1 = Chapter(
            index=1,
            title="第2章",
            segments=[
                Segment(index=0, source="「アタシ、これ面白いね」",
                        meta={"speaker": "与野", "conf": 0.9, "status": "confirmed"}),
            ],
        )
        store.save_chapter(ch0)
        store.save_chapter(ch1)
        store.save_analysis(
            {
                "characters": [
                    {"source": "与野", "target": "与野", "gender": "女", "aliases": ["与野さん"]},
                    {"source": "波多江", "target": "波多江", "gender": "男", "aliases": []},
                ],
            }
        )
        return store

    def _chapter_json(self, store, ci: int) -> str:
        with open(store.chapter_path(ci), "r", encoding="utf-8") as f:
            return f.read()

    def _event_count(self, store) -> int:
        p = store.event_log_path
        if not os.path.isfile(p):
            return 0
        with open(p, "r", encoding="utf-8") as f:
            return sum(1 for line in f if line.strip())

    def test_suggestions_read_only(self):
        """build_speaker_suggestions 不寫章節 JSON 或 events.jsonl。"""
        from trans_novel.speech_web import build_speaker_suggestions

        with tempfile.TemporaryDirectory() as d:
            store = self._make_store(d)
            ch0_before = self._chapter_json(store, 0)
            ch1_before = self._chapter_json(store, 1)
            events_before = self._event_count(store)
            payload = build_speaker_suggestions(store, 0)
            ch0_after = self._chapter_json(store, 0)
            ch1_after = self._chapter_json(store, 1)
            events_after = self._event_count(store)
            # 章節 JSON 不變
            self.assertEqual(ch0_before, ch0_after, "GET 不應改章節 JSON")
            self.assertEqual(ch1_before, ch1_after, "GET 不應改章節 JSON")
            # events.jsonl 不變
            self.assertEqual(events_before, events_after, "GET 不應追加事件")
            # payload 形狀
            self.assertEqual(payload["chapter"], 0)
            self.assertIn("suggestions", payload)
            self.assertIn("counts", payload)
            # 段 2（「アタシ、これ面白いねえ」）應建議 与野
            seg2 = [s for s in payload["suggestions"] if s["segment"] == 2]
            self.assertEqual(len(seg2), 1)
            self.assertEqual(seg2[0]["status"], "suggested")
            self.assertEqual(seg2[0]["speaker"], "与野")

    def test_suggestions_counts_include_weak(self):
        """build_speaker_suggestions 的 counts 含 weak 計數（四態：suggested/ambiguous/weak/none）。"""
        from trans_novel.speech_web import build_speaker_suggestions

        with tempfile.TemporaryDirectory() as d:
            store = self._make_store(d)
            payload = build_speaker_suggestions(store, 0)
            counts = payload["counts"]
            for key in ("suggested", "ambiguous", "weak", "none"):
                self.assertIn(key, counts)

    def test_suggestions_invalid_chapter(self):
        """不存在的章索引 → FileNotFoundError（handler 轉 404），不回空 200。"""
        from trans_novel.speech_web import build_speaker_suggestions

        with tempfile.TemporaryDirectory() as d:
            store = self._make_store(d)
            with self.assertRaises(FileNotFoundError):
                build_speaker_suggestions(store, 99)

    def test_suggestions_respect_chapter_roster(self):
        """建議 speaker 必須落在章級 roster（= speaker-batch assign 校驗宇宙）。

        車掌さん 只在 ch1 確認；ch0 的章級索引（4 信號）不含她 → ch0 的
        きみ 規則不得存在，ch0 未標註「きみ」段不得建議 車掌さん（否則
        speaker-batch assign 會以「speaker 不在 roster」拒絕）。
        """
        from trans_novel.speech_web import build_speaker_suggestions

        def _conf(speaker: str) -> dict:
            return {"speaker": speaker, "conf": 0.9, "status": "confirmed"}

        with tempfile.TemporaryDirectory() as d:
            store = self._make_store(d)
            # 覆寫 analysis：5 角色（含僅 ch1 出場的 車掌さん）
            store.save_analysis(
                {
                    "characters": [
                        {"source": "与野", "target": "与野", "gender": "女", "aliases": []},
                        {"source": "波多江", "target": "波多江", "gender": "男", "aliases": []},
                        {"source": "柊木", "target": "柊木", "gender": "女", "aliases": []},
                        {"source": "駅員さん", "target": "駅員さん", "gender": "男", "aliases": []},
                        {"source": "車掌さん", "target": "車掌さん", "gender": "男", "aliases": []},
                    ]
                }
            )
            ch0 = Chapter(
                index=0,
                title="第1章",
                segments=[
                    Segment(index=0, source="「アタシ、これ面白いね」", meta=_conf("与野")),
                    Segment(index=1, source="「俺がやるよ」", meta=_conf("波多江")),
                    Segment(index=2, source="「あたし、いいわ」", meta=_conf("柊木")),
                    Segment(index=3, source="「発車します」", meta=_conf("駅員さん")),
                    Segment(index=4, source="「きみはどうする」"),
                    Segment(index=5, source="「アタシ、これ面白いねえ」"),
                ],
            )
            ch1 = Chapter(
                index=1,
                title="第2章",
                segments=[Segment(index=0, source="「きみはどうする」", meta=_conf("車掌さん"))],
            )
            store.save_chapter(ch0)
            store.save_chapter(ch1)
            payload = build_speaker_suggestions(store, 0)
            speakers = [s["speaker"] for s in payload["suggestions"] if s["speaker"]]
            self.assertNotIn("車掌さん", speakers, "建議不得提出章級 roster 外的說話人")
            seg4 = [s for s in payload["suggestions"] if s["segment"] == 4]
            self.assertEqual(len(seg4), 1)
            # きみ 規則被 roster 過濾 → 該段無授權命中 → none
            self.assertEqual(seg4[0]["status"], "none")
            seg5 = [s for s in payload["suggestions"] if s["segment"] == 5]
            self.assertEqual(seg5[0]["status"], "suggested")
            self.assertEqual(seg5[0]["speaker"], "与野")


class TestWeakHints(unittest.TestCase):
    """弱提示（weak）語義（2026-09-25 主上定案 option A）。

    - 零 decisive 命中 + 僅 supporting 命中 + unique-max 唯一 → ``weak``
    - 有 decisive 命中 → 維持 ``suggested``（decisive 主導）
    - supporting 平手 → ``ambiguous``；無命中 → ``none``
    - 確定性（重跑一致）
    """

    def _chapters(self) -> list[Chapter]:
        ch0 = Chapter(
            index=0,
            title="x",
            segments=[
                # です shared by 駅員+総理 → supporting；ます shared by 駅員+車掌 → supporting
                Segment(index=0, source="「承知です」",
                        meta={"speaker": "駅員", "conf": 0.9, "status": "confirmed"}),
                Segment(index=1, source="「承知です」",
                        meta={"speaker": "総理", "conf": 0.9, "status": "confirmed"}),
                Segment(index=2, source="「発車します」",
                        meta={"speaker": "駅員", "conf": 0.9, "status": "confirmed"}),
                Segment(index=3, source="「着席します」",
                        meta={"speaker": "車掌", "conf": 0.9, "status": "confirmed"}),
                # 未標註候選
                Segment(index=4, source="「発車します、承知です」"),  # ます+です → 駅員 2 票 → weak
                Segment(index=5, source="「承知です」"),                          # 只命中 です（平手）→ ambiguous
                Segment(index=6, source="「今日は天気がいいね」"),                  # 無命中 → none
            ],
        )
        return [ch0]

    def _roster(self) -> list[dict]:
        return [
            {"source": "駅員", "target": "駅員", "gender": "男", "aliases": []},
            {"source": "総理", "target": "総理", "gender": "男", "aliases": []},
            {"source": "車掌", "target": "車掌", "gender": "男", "aliases": []},
        ]

    def _rules(self) -> dict:
        return build_voice_rules(self._chapters(), self._roster())

    def test_weak_on_supporting_only_unique_max(self):
        """零 decisive、僅 supporting 命中且 unique-max 唯一 → weak（explicitly unreliable）。"""
        rules = self._rules()
        # 前置：です/ます 皆 supporting（各由 2 名說話人共用）
        self.assertEqual(rules["です"]["role"], "supporting")
        self.assertEqual(rules["ます"]["role"], "supporting")
        s4 = [s for s in suggest_speakers(self._chapters(), self._roster(), rules)
               if s.segment_index == 4][0]
        self.assertEqual(s4.status, "weak")
        self.assertEqual(s4.speaker, "駅員")
        self.assertIn("です", s4.matched_cues)
        self.assertIn("ます", s4.matched_cues)
        # 落選候選（excluded alternatives）；sorted 依 Unicode codepoint（総 U+7DCF < 車 U+8ECA）
        self.assertEqual(sorted(s4.colliding), ["総理", "車掌"])
        self.assertTrue(s4.anchors, "weak 應附確認錨點")

    def test_decisive_dominates(self):
        """有 decisive 命中時維持 suggested（decisive 主導，不降級為 weak）。

        波多江 用兩個 decisive cue（俺 + だぞ）→ 段命中 俺+だぞ（各 1 票）+ です
        （supporting，shared 総理+駅員 各 1 票）→ 波多江 2 票唯一最高 → suggested。
        """
        chapters = [
            Chapter(
                index=0,
                title="x",
                segments=[
                    Segment(index=0, source="「俺がやるよ」",
                            meta={"speaker": "波多江", "conf": 0.9, "status": "confirmed"}),
                    Segment(index=1, source="「いいだぞ」",
                            meta={"speaker": "波多江", "conf": 0.9, "status": "confirmed"}),
                    Segment(index=2, source="「承知です」",
                            meta={"speaker": "総理", "conf": 0.9, "status": "confirmed"}),
                    Segment(index=3, source="「承知です」",
                            meta={"speaker": "駅員", "conf": 0.9, "status": "confirmed"}),
                    # 未標註：命中 俺 + だぞ（皆 decisive，波多江）+ です（supporting，総理+駅員）
                    Segment(index=4, source="「俺がやるよ、承知です、いいだぞ」"),
                ],
            )
        ]
        roster = [
            {"source": "波多江", "target": "波多江", "gender": "男", "aliases": []},
            {"source": "総理", "target": "総理", "gender": "男", "aliases": []},
            {"source": "駅員", "target": "駅員", "gender": "男", "aliases": []},
        ]
        rules = build_voice_rules(chapters, roster)
        self.assertEqual(rules["俺"]["role"], "decisive")
        self.assertEqual(rules["だぞ"]["role"], "decisive")
        self.assertEqual(rules["です"]["role"], "supporting")
        s4 = [s for s in suggest_speakers(chapters, roster, rules) if s.segment_index == 4][0]
        # 波多江 2 票（俺 + だぞ）唯一最高 → suggested，非 weak
        self.assertEqual(s4.status, "suggested")
        self.assertEqual(s4.speaker, "波多江")
        self.assertEqual(sorted(s4.colliding), ["総理", "駅員"])

    def test_weak_tie_ambiguous(self):
        """零 decisive、僅 supporting 命中但平手 → ambiguous（不給 weak）。"""
        rules = self._rules()
        s5 = [s for s in suggest_speakers(self._chapters(), self._roster(), rules)
               if s.segment_index == 5][0]
        self.assertEqual(s5.status, "ambiguous")
        self.assertIsNone(s5.speaker)
        self.assertEqual(sorted(s5.colliding), ["総理", "駅員"])

    def test_weak_none_on_no_hit(self):
        """無 cue 命中 → none（非 weak）。"""
        rules = self._rules()
        s6 = [s for s in suggest_speakers(self._chapters(), self._roster(), rules)
               if s.segment_index == 6][0]
        self.assertEqual(s6.status, "none")
        self.assertEqual(s6.matched_cues, [])
        self.assertIsNone(s6.speaker)

    def test_weak_deterministic(self):
        """weak 輸出確定性：重跑一致。"""
        chapters = self._chapters()
        roster = self._roster()
        r1 = build_voice_rules(chapters, roster)
        s1 = suggest_speakers(chapters, roster, r1)
        r2 = build_voice_rules(chapters, roster)
        s2 = suggest_speakers(chapters, roster, r2)
        self.assertEqual(
            [x.to_dict() for x in s1],
            [x.to_dict() for x in s2],
            "weak 建議重跑應一致",
        )


class TestQuoteSpanOrderedPairs(unittest.TestCase):
    """quote-span 抽取 + 有序 2-item + strict overlay（09-25-apriori-coverage 首 proof）。

    - spans：多組保序、嵌套『』分別抽取、敘述無 span
    - 位置語義：opening 只錨起始、ending 容忍標點尾巴、lexical っ排除
    - 有序 key：方向不同即不同規則；空集 AND 仍空
    - 授權：全域先驗唯一 + 同 speaker ≥2 distinct anchors；A2/B1 碰撞拒判
    - overlay：concord 晉升、decisive 衝突 abstain、不覆寫既有 suggested
    """

    def test_quote_spans_multi_and_nested(self):
        """多組「」保序；內層『』另抽一段；敘述無 span。"""
        from trans_novel.agents.voice_classifier import normalize_text

        spans = quote_spans(normalize_text("「あたし、行く」と「はあ、そうだろ」"))
        self.assertEqual([b for b, _s, _e, _t in spans], ["「」", "「」"])
        self.assertLess(spans[0][1], spans[1][1])
        nested = quote_spans(normalize_text("「なんだよ『げっ』とは」"))
        brackets = sorted(b for b, _s, _e, _t in nested)
        self.assertEqual(brackets, ["「」", "『』"])
        self.assertEqual(quote_spans(normalize_text("与野は教室で本を読んでいた。")), [])

    def test_span_hits_positions(self):
        """opening 非段首不命中；ending 容忍尾巴；lexical っ不命中 final_っ。"""
        from trans_novel.agents.voice_classifier import normalize_text

        names = [n for n, _s, _sent, _o in span_hits(normalize_text("「今日ははあ」"))]
        self.assertNotIn("はあ", names)
        names = [n for n, _s, _sent, _o in span_hits(normalize_text("「はあ、そう」"))]
        self.assertIn("はあ", names)
        names = [n for n, _s, _sent, _o in span_hits(normalize_text("「待って……っ！」"))]
        self.assertIn("っ", names)
        names = [n for n, _s, _sent, _o in span_hits(normalize_text("「ちょっと待って」"))]
        self.assertNotIn("っ", names)

    def test_static_tail_visibility(self):
        """句末 TAIL 可見性：`だぞ〜」`/`ねえ……」` 進入既有 cue 規則；舊形仍命中。」"""
        chapters = [
            Chapter(
                index=0,
                title="x",
                segments=[
                    Segment(index=0, source="「いいだぞ〜」",
                            meta={"speaker": "波多江", "conf": 0.9, "status": "confirmed"}),
                    Segment(index=1, source="「いいだぞ〜」",
                            meta={"speaker": "波多江", "conf": 0.9, "status": "confirmed"}),
                    Segment(index=2, source="「ねえ……」",
                            meta={"speaker": "柊木", "conf": 0.9, "status": "confirmed"}),
                    Segment(index=3, source="「ねえ……」",
                            meta={"speaker": "柊木", "conf": 0.9, "status": "confirmed"}),
                ],
            )
        ]
        roster = _roster()
        rules = build_voice_rules(chapters, roster)
        self.assertEqual(rules["だぞ"]["speakers"], {"波多江"})
        self.assertEqual(rules["ねえ"]["speakers"], {"柊木"})

    def test_ordered_direction_keys(self):
        """有序 pair 區分方向；空 hit 集無 pair。」"""
        fwd = ordered_pairs([("アタシ", 0, 0, 2), ("だろ", 0, 0, 8)])
        rev = ordered_pairs([("だろ", 0, 0, 2), ("アタシ", 0, 0, 8)])
        self.assertNotEqual(fwd, rev)
        self.assertEqual(ordered_pairs([]), [])

    def test_pair_global_first_uniqueness(self):
        """A 有 2 anchors、B 有 1 anchor → 全域碰撞，拒判唯一。」"""
        chapters = [
            Chapter(
                index=0,
                title="x",
                segments=[
                    Segment(index=0, source="「はあ、そうだろ」",
                            meta={"speaker": "与野", "conf": 0.9, "status": "confirmed"}),
                    Segment(index=1, source="「はあ、そうだろ」",
                            meta={"speaker": "与野", "conf": 0.9, "status": "confirmed"}),
                    Segment(index=2, source="「はあ、そうだろ」",
                            meta={"speaker": "波多江", "conf": 0.9, "status": "confirmed"}),
                ],
            )
        ]
        pairs = build_ordered_pair_rules(chapters)
        self.assertNotIn(("はあ", "だろ"), pairs)

    def test_pair_min_two_anchors(self):
        """單一 anchor 的全域唯一 pair 不授權（experimental min-2）。」"""
        chapters = [
            Chapter(
                index=0,
                title="x",
                segments=[
                    Segment(index=0, source="「はあ、そうだろ」",
                            meta={"speaker": "与野", "conf": 0.9, "status": "confirmed"}),
                ],
            )
        ]
        self.assertEqual(build_ordered_pair_rules(chapters), {})

    def _pair_chapters(self) -> list[Chapter]:
        """与野 ×2 差異化「はあ…そうだろ」+ 波多江 ×1「そうだろ」。

        兩條与野確認句刻意寫法不同，避免 habitual 專屬 n-gram 搶先 decisive；
        pair（はあ → だろ）仍在兩句共現且全域唯一，だろ 保持碰撞。
        """
        return [
            Chapter(
                index=0,
                title="x",
                segments=[
                    Segment(index=0, source="「はあ、そうだろ」",
                            meta={"speaker": "与野", "conf": 0.9, "status": "confirmed"}),
                    Segment(index=1, source="「はあ本当にそうだろ」",
                            meta={"speaker": "与野", "conf": 0.9, "status": "confirmed"}),
                    Segment(index=2, source="「そうだろ」",
                            meta={"speaker": "波多江", "conf": 0.9, "status": "confirmed"}),
                    Segment(index=3, source="「はあ、そうだろ」"),
                ],
            )
        ]

    def test_overlay_promotes_ambiguous(self):
        """Baseline ambiguous（だろ 平手）+ 全域唯一 pair → suggested，附 anchors。」"""
        chapters = self._pair_chapters()
        roster = _roster()
        rules = build_voice_rules(chapters, roster)
        pairs = build_ordered_pair_rules(chapters)
        self.assertIn(("はあ", "だろ"), pairs)
        self.assertEqual(pairs[("はあ", "だろ")]["speaker"], "与野")
        plain = [s for s in suggest_speakers(chapters, roster, rules) if s.segment_index == 3][0]
        self.assertEqual(plain.status, "ambiguous")
        promoted = [
            s for s in suggest_speakers(chapters, roster, rules, pair_rules=pairs)
            if s.segment_index == 3
        ][0]
        self.assertEqual(promoted.status, "suggested")
        self.assertEqual(promoted.speaker, "与野")
        self.assertIn("はあ", promoted.matched_cues)
        self.assertIn("だろ", promoted.matched_cues)
        self.assertEqual(promoted.anchors, ["ch0:0", "ch0:1"])

    def test_overlay_abstains_on_decisive_conflict(self):
        """Baseline decisive 平手（波多江/車掌）+ pair 指向与野 → ambiguous，不覆寫。」"""
        chapters = [
            Chapter(
                index=0,
                title="x",
                segments=[
                    Segment(index=2, source="「はあ、俺がやるよ、そうだろ、そうです」"),
                ],
            )
        ]
        roster = [
            {"source": "与野", "target": "与野", "gender": "女", "aliases": []},
            {"source": "波多江", "target": "波多江", "gender": "男", "aliases": []},
            {"source": "車掌", "target": "車掌", "gender": "男", "aliases": []},
        ]
        rules = {
            "俺": {"speakers": {"波多江"}, "role": "decisive", "anchors": ["ch9:9"]},
            "です": {"speakers": {"車掌"}, "role": "decisive", "anchors": ["ch9:8"]},
        }
        pairs = {("はあ", "だろ"): {"speaker": "与野", "anchors": ["ch0:0", "ch0:1"]}}
        plain = [x for x in suggest_speakers(chapters, roster, rules)
                 if x.segment_index == 2][0]
        self.assertEqual(plain.status, "ambiguous")
        s = [x for x in suggest_speakers(chapters, roster, rules, pair_rules=pairs)
             if x.segment_index == 2][0]
        self.assertEqual(s.status, "ambiguous")
        self.assertIsNone(s.speaker)

    def test_overlay_noop_without_pair_rules(self):
        """pair_rules 缺席/為空 → overlay 不啟動，原狀態不變。」"""
        chapters = self._pair_chapters()
        roster = _roster()
        rules = build_voice_rules(chapters, roster)
        res = suggest_speakers(chapters, roster, rules, pair_rules={})
        by_seg = {s.segment_index: s for s in res}
        self.assertEqual(by_seg[3].status, "ambiguous")

    def test_cross_span_pair_eliminated(self):
        """跨 span 的候選對不配對（R2：同 span 同句允許，跨 span 禁止）。"""
        from trans_novel.agents.voice_classifier import normalize_text

        # 兩個獨立「」span，跨 span pair 應為空
        src = "「はあ」「そうだろ」"
        self.assertEqual(ordered_pairs(span_hits(normalize_text(src))), [])

    def test_real_multi_quote_segments_zero_cross_span(self):
        """真實多引號段（ch11:393 / ch12:9 / ch4:79）零跨 span pair。"""
        from trans_novel.agents.voice_classifier import normalize_text

        real_sources = [
            "亀頭を膣口に触れさせたまま、グリグリと左右に動かす。梅屋敷は早くも体を小さく震わせながら、「っ……」「んん……っ」と声にならない喘ぎ声を漏らしている。",
            "梅屋敷からは「またエッチしに来てね」と、そして龍田川からは「また梅屋敷を犯しに来い」と、それぞれ言われて、俺はようやくアニ研部室を後にしたのだった。",
            "ふたりは俺に向かって声をかけてきたが、近づいたところでようやくＯＬさんの姿が目に入ったらしい。キョトンとした表情を浮かべたふたりは、俺に向かって「どなた？」「誰、この人？」とそれぞれ問いかけてくる。",
        ]
        for src in real_sources:
            hits = span_hits(normalize_text(src))
            pairs = ordered_pairs(hits)
            self.assertEqual(pairs, [], f"跨 span pair 應為空：{src[:40]}...")

    def test_pure_daii_quote_not_authorized(self):
        """純『』段不授權（R5：維持僅「」授權，『』段不授權、不抽 pair）。"""
        self.assertFalse(is_direct_quote("『はあ、そうだろ』"))
        from trans_novel.agents.voice_classifier import normalize_text

        # 『』span 被 span_hits 跳過 → 無 hit → 無 pair
        src = "『はあ、そうだろ』"
        self.assertEqual(span_hits(normalize_text(src)), [])
        self.assertEqual(ordered_pairs(span_hits(normalize_text(src))), [])

    def test_punct_literal_single_source(self):
        """R6：core 標點字面（。．！？!?）只出現在 _PUCT_TERM_CORE 定義行。"""
        import inspect

        from trans_novel.agents import voice_classifier as vc

        src = inspect.getsource(vc)
        core = vc._PUCT_TERM_CORE
        hits = [ln for ln in src.splitlines() if core in ln]
        self.assertEqual(len(hits), 1, f"core 字面應只在單一定義行出現：{hits}")
        self.assertIn("_PUCT_TERM_CORE = ", hits[0])
        # 組合常數確由 core 導出（非第二裸字面）
        self.assertIn(core, vc._STRONG_TERM)
        self.assertIn(f"[{core}]", vc._SPAN_TAIL)
        self.assertEqual(vc._DUMP_COLLAPSE, vc._expand_punct(vc._DUMP_COLLAPSE_PH))


class TestMiscSpeakerExclusion(unittest.TestCase):
    """MISC 雜角永不進分類器（09-26-misc-speaker-dropdown）。"""

    def test_misc_not_in_dump_empty_roster(self):
        """空 roster 下 build_voice_rules 不產出 MISC 規則。"""
        from trans_novel.agents.voice_classifier import (
            MISC_SPEAKER,
            build_voice_rules,
            rules_to_regex_dump,
        )
        from trans_novel.ingest.models import Chapter, Segment

        ch = Chapter(
            index=0,
            title="ch0",
            segments=[
                Segment(index=0, source="「アタシ、これ面白いね」",
                        meta={"speaker": MISC_SPEAKER, "conf": 1.0, "status": "confirmed"}),
                Segment(index=1, source="今日は天気がいいね。"),
            ],
        )
        rules = build_voice_rules([ch], [])
        pair_rules = {}
        dump = rules_to_regex_dump(rules, pair_rules)
        self.assertNotIn(MISC_SPEAKER, dump["speakers"], "MISC 不應出現在 dump speakers")

    def test_misc_not_in_suggestions_empty_roster(self):
        """空 roster 下 suggest_speakers 永不回傳 MISC speaker。"""
        from trans_novel.agents.voice_classifier import (
            MISC_SPEAKER,
            build_voice_rules,
            suggest_speakers,
        )
        from trans_novel.ingest.models import Chapter, Segment

        ch = Chapter(
            index=0,
            title="ch0",
            segments=[
                Segment(index=0, source="「アタシ、これ面白いね」",
                        meta={"speaker": MISC_SPEAKER, "conf": 1.0, "status": "confirmed"}),
                Segment(index=1, source="「アタシ、これ面白いねえ」"),
            ],
        )
        rules = build_voice_rules([ch], [])
        suggestions = suggest_speakers([ch], [], rules)
        for s in suggestions:
            self.assertNotEqual(s.speaker, MISC_SPEAKER, "MISC 不應作為建議 speaker")

    def test_misc_not_in_pair_rules(self):
        """MISC 確認直引不進 build_ordered_pair_rules。"""
        from trans_novel.agents.voice_classifier import (
            MISC_SPEAKER,
            build_ordered_pair_rules,
        )
        from trans_novel.ingest.models import Chapter, Segment

        ch = Chapter(
            index=0,
            title="ch0",
            segments=[
                Segment(index=0, source="「はあ、そうだろ」",
                        meta={"speaker": MISC_SPEAKER, "conf": 1.0, "status": "confirmed"}),
                Segment(index=1, source="「はあ、そうだろ」",
                        meta={"speaker": MISC_SPEAKER, "conf": 1.0, "status": "confirmed"}),
            ],
        )
        pair_rules = build_ordered_pair_rules([ch])
        for pair, info in pair_rules.items():
            self.assertNotEqual(info["speaker"], MISC_SPEAKER, "MISC 不應作為 pair speaker")


if __name__ == "__main__":
    unittest.main()
