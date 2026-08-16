"""T08 NER dict_tags 產出 pipeline 測試（REDESIGN 契約 3）。

覆蓋：``validate_ner_dict_tag_items`` 最小規則、``derive_ner_dict_tag_entries``
N-gram derivation 邊界（段首/段尾/前文不足/同段多出現/髒 token）、
``refine_chapter_with_ner`` fake LLM 分流、``upsert_ner_dict_tag``
written/unchanged/conflict 三態、kinds 分流（review pos+ner / prepare pos）。

真實語料實錘（主上要求亂猜不參與決策）：
- ZH《那些年》ch4 seg3：``ner=[('杨辰','PERSON',0,1),('杨辰','PERSON',73,74)]``
  ——同段多出現，LLM 未給 token 序號無法消歧 → derivation 整批拋錯
  （P1-2，非靜默取首個）；人工可經 fix-nlp ``--token-index`` 定位；
- ZH ch4 seg0：``ner=[('&#8211','DECIMAL',15,16)]``——HTML 實體殘留髒 token，
  derivation 跳過不崩潰。
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from trans_novel.config import Config
from trans_novel.ingest.models import Chapter, Segment
from trans_novel.llm.providers.fake import FakeClient
from trans_novel.nlp import ledger
from trans_novel.nlp.refine import (
    PosNerRefiner,
    RefineOutputError,
    annotate_text_indices,
    derive_ner_dict_tag_entries,
    is_valid_ner_tag,
    scan_shared_context_ngrams,
    validate_ner_dict_tag_items,
)


def _cfg() -> Config:
    return Config.from_dict(
        {
            "language": {"source": "ja", "target": "zh"},
            "llm": {
                "provider": "fake",
                "tiers": {
                    "strong": {"model": "p"},
                    "cheap": {"model": "f"},
                    "fast": {"model": "f"},
                },
            },
            "nlp": {
                "confidence_upper": 0.9,
                "refine_tier": "strong",
                "refine_batch_size": 20,
            },
        }
    )


def _chapter() -> Chapter:
    return Chapter(
        index=3,
        title="第三章",
        segments=[
            Segment(index=17, source="前の言葉、秀一くん、を握った。"),
            Segment(index=18, source="橋を渡る。"),
        ],
    )


def _sidecar_segments() -> list[dict]:
    """seg17 tok 含「秀一くん」於 index 3（前有 ≥2 token → prefix 排列）。"""
    return [
        {
            "index": 17,
            "tok": ["前", "の", "言葉", "秀一くん", "を"],
            "pos": ["N", "P", "N", "NPR", "P"],
            "ner": [],
        },
        {"index": 18, "tok": ["橋", "を"], "pos": ["N", "P"], "ner": []},
    ]


def _ner_payload(*items: dict) -> str:
    return json.dumps({"pos_fixes": [], "ner_dict_tags": list(items)}, ensure_ascii=False)


class TestValidateNerDictTagItems(unittest.TestCase):
    def test_valid_items_normalized(self):
        out = validate_ner_dict_tag_items(
            [{"target": "秀一くん", "tags": ["O", "O", "S-PERSON"], "comment": "人名"}]
        )
        self.assertEqual(
            out, [{"target": "秀一くん", "tags": ["O", "O", "S-PERSON"], "comment": "人名"}]
        )

    def test_not_list_raises(self):
        with self.assertRaises(RefineOutputError) as ctx:
            validate_ner_dict_tag_items({"target": "x", "tags": ["S-PERSON"]})
        self.assertEqual(ctx.exception.reason, "ner_dict_tags_not_list")

    def test_not_object_raises(self):
        with self.assertRaises(RefineOutputError) as ctx:
            validate_ner_dict_tag_items(["oops"])
        self.assertEqual(ctx.exception.reason, "ner_dict_tag_not_object")

    def test_empty_target_raises(self):
        with self.assertRaises(RefineOutputError) as ctx:
            validate_ner_dict_tag_items([{"target": "", "tags": ["S-PERSON"]}])
        self.assertEqual(ctx.exception.reason, "invalid_ner_target")

    def test_empty_tags_raises(self):
        with self.assertRaises(RefineOutputError) as ctx:
            validate_ner_dict_tag_items([{"target": "秀一くん", "tags": []}])
        self.assertEqual(ctx.exception.reason, "invalid_ner_tags")

    def test_invalid_bmeso_tag_raises(self):
        with self.assertRaises(RefineOutputError) as ctx:
            validate_ner_dict_tag_items([{"target": "秀一くん", "tags": ["O", "O", "WRONG"]}])
        self.assertEqual(ctx.exception.reason, "invalid_ner_tag")

    def test_all_o_raises(self):
        with self.assertRaises(RefineOutputError) as ctx:
            validate_ner_dict_tag_items([{"target": "秀一くん", "tags": ["O", "O", "O"]}])
        self.assertEqual(ctx.exception.reason, "ner_tags_all_o")

    def test_bmeso_space_accepts_bi_e(self):
        """BMESO 標注集（B/M/E/S + I 相容 IOBES）：S/B/I/E 皆合法。"""
        for tags in (
            ["S-PERSON", "O", "O"],
            ["O", "B-PERSON", "E-PERSON"],
            ["O", "I-PERSON", "O"],
            ["O", "O", "S-LOCATION"],
        ):
            with self.subTest(tags=tags):
                out = validate_ner_dict_tag_items([{"target": "x", "tags": tags}])
                self.assertEqual(out[0]["tags"], tags)


class TestDeriveNerDictTagEntries(unittest.TestCase):
    def _segments(self, *toks: list[str]) -> list[dict]:
        return [
            {"index": i, "tok": list(tok), "pos": ["N"] * len(tok), "ner": []}
            for i, tok in enumerate(toks)
        ]

    def test_segment_start_takes_suffix(self):
        """段首（index 0，前文不足）→ target + 2 suffix。"""
        segs = self._segments(["秀一くん", "は", "言った"])
        out = derive_ner_dict_tag_entries(
            segs,
            [{"target": "秀一くん", "tags": ["S-PERSON", "O", "O"], "comment": ""}],
        )
        self.assertEqual(out[0]["tokens"], ["秀一くん", "は", "言った"])
        self.assertEqual(out[0]["tags"], ["S-PERSON", "O", "O"])

    def test_segment_end_takes_prefix(self):
        """段尾（前有 ≥2 token）→ 2 prefix + target。"""
        segs = self._segments(["彼女", "は", "秀一くん", "を"])
        out = derive_ner_dict_tag_entries(
            segs,
            [{"target": "秀一くん", "tags": ["O", "O", "S-PERSON"], "comment": ""}],
        )
        self.assertEqual(out[0]["tokens"], ["彼女", "は", "秀一くん"])

    def test_insufficient_prefix_takes_suffix(self):
        """前文不足（index 1，只有 1 個前 token）→ target + 2 suffix。"""
        segs = self._segments(["前", "秀一くん", "は", "言った"])
        out = derive_ner_dict_tag_entries(
            segs,
            [{"target": "秀一くん", "tags": ["S-PERSON", "O", "O"], "comment": ""}],
        )
        self.assertEqual(out[0]["tokens"], ["秀一くん", "は", "言った"])

    def test_multi_occurrence_raises(self):
        """同段多出現（真實語料「杨辰」同段 2 次）→ LLM 未給 token 序號無法
        消歧 → 整批拋錯（P1-2，非靜默取首個）。"""
        segs = self._segments(["杨辰", "的", "手", "看着", "杨辰"])
        with self.assertRaises(RefineOutputError) as ctx:
            derive_ner_dict_tag_entries(
                segs,
                [{"target": "杨辰", "tags": ["S-PERSON", "O", "O"], "comment": ""}],
            )
        self.assertEqual(ctx.exception.reason, "ner_target_ambiguous")

    def test_multi_segment_occurrence_raises(self):
        """跨段多次出現（不同段各一次）→ 同樣無法消歧 → 整批拋錯。"""
        segs = self._segments(["美佳", "は", "服"], ["美佳", "が", "生理"])
        with self.assertRaises(RefineOutputError) as ctx:
            derive_ner_dict_tag_entries(
                segs,
                [{"target": "美佳", "tags": ["S-PERSON", "O", "O"], "comment": ""}],
            )
        self.assertEqual(ctx.exception.reason, "ner_target_ambiguous")

    def test_dirty_token_skipped(self):
        """髒 token（HTML 實體殘留 &#8211）→ 跳過不崩潰。"""
        segs = self._segments(["a", "&#8211", "b"])
        out = derive_ner_dict_tag_entries(
            segs,
            [{"target": "&#8211", "tags": ["O", "S-DECIMAL", "O"], "comment": ""}],
        )
        self.assertEqual(out, [])

    def test_target_not_found_skipped(self):
        segs = self._segments(["a", "b", "c"])
        out = derive_ner_dict_tag_entries(
            segs,
            [{"target": "不存在", "tags": ["S-PERSON", "O", "O"], "comment": ""}],
        )
        self.assertEqual(out, [])

    def test_length_mismatch_raises(self):
        """len(tokens) != len(tags) → 整批捨棄（RefineOutputError）。"""
        segs = self._segments(["秀一くん", "は", "言った"])
        with self.assertRaises(RefineOutputError) as ctx:
            derive_ner_dict_tag_entries(
                segs,
                [{"target": "秀一くん", "tags": ["S-PERSON", "O"], "comment": ""}],
            )
        self.assertEqual(ctx.exception.reason, "ner_dict_tags_length_mismatch")

    def test_short_suffix_takes_available(self):
        """段尾不足 2 suffix → 取可用長度（仍須等長 tags）。"""
        segs = self._segments(["秀一くん", "は"])
        out = derive_ner_dict_tag_entries(
            segs,
            [{"target": "秀一くん", "tags": ["S-PERSON", "O"], "comment": ""}],
        )
        self.assertEqual(out[0]["tokens"], ["秀一くん", "は"])

    def test_prefix_form_tag_on_wrong_slot_rejected(self):
        """P1-a：prefix 形（target 在末位）但非 O tag 標在頭位 → 錯位，整批捨棄。"""
        segs = self._segments(["前", "詞", "目標"])
        with self.assertRaises(RefineOutputError) as ctx:
            derive_ner_dict_tag_entries(
                segs,
                [{"target": "目標", "tags": ["S-PERSON", "O", "O"], "comment": ""}],
            )
        self.assertEqual(ctx.exception.reason, "ner_target_tag_missing")

    def test_suffix_form_tag_on_wrong_slot_rejected(self):
        """P1-a：suffix 形（target 在首位）但非 O tag 標在末位 → 錯位，整批捨棄。"""
        segs = self._segments(["目標", "は", "言った"])
        with self.assertRaises(RefineOutputError) as ctx:
            derive_ner_dict_tag_entries(
                segs,
                [{"target": "目標", "tags": ["O", "O", "S-PERSON"], "comment": ""}],
            )
        self.assertEqual(ctx.exception.reason, "ner_target_tag_missing")


class TestRefineChapterWithNer(unittest.TestCase):
    def test_ner_dict_tags_written_to_corrections(self):
        """fake LLM 回 ner_dict_tags → refine 分流 → upsert 寫入 corrections 頂層。"""
        client = FakeClient(
            handler=lambda m, t, j: _ner_payload(
                {"target": "秀一くん", "tags": ["O", "O", "S-PERSON"], "comment": "人名，漏標"}
            )
        )
        refiner = PosNerRefiner(client, _cfg())
        pos_fixes, ner_entries = refiner.refine_chapter_with_ner(
            _chapter(), {"chapter": 3, "segments": _sidecar_segments()}, ["pos", "ner"], 0.9
        )
        self.assertEqual(pos_fixes, [])
        self.assertEqual(len(ner_entries), 1)
        entry = ner_entries[0]
        # 秀一くん 於 seg17 tok index 3（前有 ≥2 token）→ 2 prefix + target
        self.assertEqual(entry["tokens"], ["の", "言葉", "秀一くん"])
        self.assertEqual(entry["tags"], ["O", "O", "S-PERSON"])
        # P2-3：derive 結果不帶 comment（upsert_ner_dict_tag 只存 tokens/tags）
        self.assertNotIn("comment", entry)

        corrections = ledger.empty_corrections()
        status = ledger.upsert_ner_dict_tag(corrections, entry["tokens"], entry["tags"])
        self.assertEqual(status, "written")
        self.assertEqual(corrections["revision"], 1)
        self.assertEqual(len(corrections["ner_dict_tags"]), 1)
        on_disk = corrections["ner_dict_tags"][0]
        self.assertEqual(on_disk["tokens"], ["の", "言葉", "秀一くん"])
        self.assertEqual(on_disk["tags"], ["O", "O", "S-PERSON"])
        self.assertNotIn("kind", on_disk)
        self.assertNotIn("from", on_disk)
        self.assertNotIn("confidence", on_disk)

    def test_kinds_pos_only_ignores_ner(self):
        """prepare-nlp（kinds=["pos"]）→ 即使 LLM 回 ner_dict_tags 也不收。"""
        client = FakeClient(
            handler=lambda m, t, j: _ner_payload(
                {"target": "秀一くん", "tags": ["O", "O", "S-PERSON"], "comment": ""}
            )
        )
        refiner = PosNerRefiner(client, _cfg())
        pos_fixes, ner_entries = refiner.refine_chapter_with_ner(
            _chapter(), {"chapter": 3, "segments": _sidecar_segments()}, ["pos"], 0.9
        )
        self.assertEqual(pos_fixes, [])
        self.assertEqual(ner_entries, [])

    def test_invalid_ner_batch_discarded_pos_kept(self):
        """NER 最小規則違反 → 該批 NER 整批捨棄；POS 分流不受影響。"""
        payload = json.dumps(
            {
                "pos_fixes": [
                    {
                        "kind": "pos",
                        "target": "言葉",
                        "from": "N",
                        "to": "NR",
                        "occurrences": [
                            {"chapter": 3, "text_index": 0, "segment_index": 17, "token": 2}
                        ],
                        "scope": "global",
                        "confidence": 0.97,
                        "comment": "專名",
                    }
                ],
                "ner_dict_tags": [{"target": "秀一くん", "tags": ["O", "O"]}],  # 等長不符
            },
            ensure_ascii=False,
        )
        client = FakeClient(handler=lambda m, t, j: payload)
        refiner = PosNerRefiner(client, _cfg())
        pos_fixes, ner_entries = refiner.refine_chapter_with_ner(
            _chapter(), {"chapter": 3, "segments": _sidecar_segments()}, ["pos", "ner"], 0.9
        )
        self.assertEqual(len(pos_fixes), 1)
        self.assertEqual(ner_entries, [])

    def test_transport_error_falls_back_empty(self):
        def boom(messages, tier, json_mode):
            raise RuntimeError("provider down")

        refiner = PosNerRefiner(FakeClient(handler=boom), _cfg())
        pos_fixes, ner_entries = refiner.refine_chapter_with_ner(
            _chapter(), {"chapter": 3, "segments": _sidecar_segments()}, ["pos", "ner"], 0.9
        )
        self.assertEqual(pos_fixes, [])
        self.assertEqual(ner_entries, [])

    def test_ambiguous_ner_target_batch_discarded(self):
        """批內 target 多次出現（LLM 未給 token 序號）→ derive 拋錯 → Agent
        契約：該批 NER 整批捨棄、不中斷（POS 分流不受影響）。"""
        payload = json.dumps(
            {
                "pos_fixes": [],
                "ner_dict_tags": [
                    {"target": "美佳", "tags": ["S-PERSON", "O", "O"], "comment": ""}
                ],
            },
            ensure_ascii=False,
        )
        client = FakeClient(handler=lambda m, t, j: payload)
        refiner = PosNerRefiner(client, _cfg())
        chapter = Chapter(
            index=0,
            title="第一章",
            segments=[
                Segment(index=0, source="美佳は服を着る。"),
                Segment(index=1, source="美佳は彼女を見る。"),
            ],
        )
        sidecar = {
            "chapter": 0,
            "segments": [
                {"index": 0, "tok": ["美佳", "は", "服"], "pos": ["NPR", "P", "N"], "ner": []},
                {"index": 1, "tok": ["美佳", "は", "彼女"], "pos": ["NPR", "P", "N"], "ner": []},
            ],
        }
        pos_fixes, ner_entries = refiner.refine_chapter_with_ner(
            chapter, sidecar, ["pos", "ner"], 0.9
        )
        self.assertEqual(pos_fixes, [])
        self.assertEqual(ner_entries, [])

    def test_upsert_conflict_keeps_existing(self):
        """同 tokens 不同 tags → 保留既有、回傳 conflict、revision 不變。"""
        corrections = ledger.empty_corrections()
        tokens = ["の", "言葉", "秀一くん"]
        self.assertEqual(
            ledger.upsert_ner_dict_tag(corrections, tokens, ["O", "O", "S-PERSON"]),
            "written",
        )
        rev_after_write = corrections["revision"]
        self.assertEqual(
            ledger.upsert_ner_dict_tag(corrections, tokens, ["O", "O", "S-LOCATION"]),
            "conflict",
        )
        self.assertEqual(corrections["revision"], rev_after_write)
        self.assertEqual(corrections["ner_dict_tags"][0]["tags"], ["O", "O", "S-PERSON"])
        # 同 tokens 同 tags → unchanged（冪等，revision 不變）
        self.assertEqual(
            ledger.upsert_ner_dict_tag(corrections, tokens, ["O", "O", "S-PERSON"]),
            "unchanged",
        )
        self.assertEqual(corrections["revision"], rev_after_write)

    def test_annotate_text_indices_contract_kept(self):
        """T05 index 同構：sidecar 全量 segments 注入 text_index 後仍可用於 derivation。"""
        annotated = annotate_text_indices(_sidecar_segments(), [17, 18])
        self.assertEqual(annotated[0]["text_index"], 0)
        self.assertEqual(annotated[1]["text_index"], 1)


class TestNerZeroOverlay(unittest.TestCase):
    def test_ner_not_consumed_by_pos_overlay(self):
        """契約 3：NER dict_tags 不經 overlay（overlay 只消費 corrections["pos"]）。"""
        from trans_novel.nlp.refine import apply_pos_overlay

        corrections = ledger.empty_corrections()
        ledger.upsert_ner_dict_tag(corrections, ["の", "言葉", "秀一くん"], ["O", "O", "S-PERSON"])
        sidecar = {"chapter": 3, "segments": _sidecar_segments()}
        rebuilt = apply_pos_overlay(sidecar, corrections, text_segment_indices=[17, 18])
        # overlay 不改 ner 欄位（無 NER overlay）；此處 raw sidecar ner 為空
        for seg in rebuilt["segments"]:
            self.assertEqual(seg.get("ner") or [], [])


class TestScanSharedContextNgrams(unittest.TestCase):
    """``scan_shared_context_ngrams`` 全書共享語境掃描（fix-nlp 核心，主上定案）。

    真書實錘（JA《美人課長》ch4）：錨「美佳は服」→ 共享「美佳は」5 處標、
    「美佳が/の/を/に」8 處不標——LCS 語境匹配正確消歧；**門檻不可降到
    1-token**（term 本身），否則混淆詞全誤標。prefix / suffix 分開對比不混比。
    """

    def _sidecars(self, segments: list[list[str]]) -> list[dict]:
        return [
            {
                "chapter": 0,
                "segments": [{"index": i, "tok": list(tok)} for i, tok in enumerate(segments)],
            }
        ]

    def test_anchor_suffix_shares_context_diffuses_only_matching(self):
        """錨 seg0「美佳は服」（suffix 形）→ 只標共享「美佳は」的出現（は…），
        不標 が/の/を/に（門檻 = 共享 N-gram 全長 ≥ 2：term + ≥1 語境 token）。"""
        sidecars = self._sidecars(
            [
                ["美佳", "は", "服"],
                ["美佳", "は", "彼女"],
                ["美佳", "は", "幸せ"],
                ["美佳", "が", "生理"],
                ["美佳", "の", "爪"],
                ["美佳", "を", "眺め"],
            ]
        )
        anchor = sidecars[0]["segments"][0]
        windows = scan_shared_context_ngrams(sidecars, anchor, "美佳")
        tokens = [tuple(w) for w in windows]
        # 錨本身 + 2 個共享「美佳は」的出現；が/の/を 不標
        self.assertEqual(
            tokens,
            [
                ("美佳", "は", "服"),
                ("美佳", "は", "彼女"),
                ("美佳", "は", "幸せ"),
            ],
        )

    def test_anchor_prefix_shares_context(self):
        """錨 seg0「彼女は美佳」（prefix 形）→ 只標共享 prefix 語境的出現。

        相同窗口去重（dict_tags 以 N-gram 為 key，同 key 一條即覆蓋所有同語境
        出現；「そのが美佳」不同語境不標）。
        """
        sidecars = self._sidecars(
            [
                ["彼女", "は", "美佳"],
                ["彼女", "は", "美佳"],
                ["その", "が", "美佳"],
            ]
        )
        anchor = sidecars[0]["segments"][0]
        windows = scan_shared_context_ngrams(sidecars, anchor, "美佳")
        tokens = [tuple(w) for w in windows]
        self.assertEqual(tokens, [("彼女", "は", "美佳")])

    def test_confusable_term_anchored_disambiguation(self):
        """混淆詞：人名「未來」vs 語義「未來」——不同錨 → 只標各自共享語境。"""
        sidecars = self._sidecars(
            [
                ["明日", "は", "未來", "が", "来る"],  # 語義 #1（prefix 明日・は）
                ["今年", "は", "未來", "が", "来る"],  # 語義 #2（共享 は）
                ["僕", "の", "未來", "は", "笑う"],  # 人名 #1（prefix 僕・の）
                ["君", "の", "未來", "は", "笑う"],  # 人名 #2（共享 の）
            ]
        )
        # 語義錨 → 只標語義兩處
        semantic = scan_shared_context_ngrams(sidecars, sidecars[0]["segments"][0], "未來")
        self.assertEqual(
            [tuple(w) for w in semantic],
            [("明日", "は", "未來"), ("今年", "は", "未來")],
        )
        # 人名錨 → 只標人名兩處
        person = scan_shared_context_ngrams(sidecars, sidecars[0]["segments"][2], "未來")
        self.assertEqual(
            [tuple(w) for w in person],
            [("僕", "の", "未來"), ("君", "の", "未來")],
        )

    def test_segment_end_insufficient_context_skipped(self):
        """段尾語境不足（等長窗口不可得）→ 跳過該出現（保守）。"""
        sidecars = self._sidecars(
            [
                ["美佳", "は", "服"],
                ["美佳", "は"],  # 段尾只有 1 個 suffix → 等長窗口不可得 → 跳過
            ]
        )
        anchor = sidecars[0]["segments"][0]
        windows = scan_shared_context_ngrams(sidecars, anchor, "美佳")
        self.assertEqual([tuple(w) for w in windows], [("美佳", "は", "服")])

    def test_bare_anchor_returns_empty(self):
        """錨無語境（窗口只有 term）→ 回 []（單 token dict 會全書誤標，不可擴散）。"""
        sidecars = self._sidecars([["美佳"], ["美佳", "は", "服"]])
        anchor = sidecars[0]["segments"][0]
        self.assertEqual(scan_shared_context_ngrams(sidecars, anchor, "美佳"), [])

    def test_term_not_in_anchor_returns_empty(self):
        sidecars = self._sidecars([["美佳", "は", "服"]])
        self.assertEqual(
            scan_shared_context_ngrams(sidecars, sidecars[0]["segments"][0], "秀一"),
            [],
        )

    def test_anchor_ambiguous_raises_without_index(self):
        """同段多次出現且未指定 token 序號 → 明確錯誤（P1-2，非靜默取首個）。"""
        sidecars = self._sidecars([["杨辰", "的", "手", "看着", "杨辰"]])
        anchor = sidecars[0]["segments"][0]
        with self.assertRaises(RefineOutputError) as ctx:
            scan_shared_context_ngrams(sidecars, anchor, "杨辰")
        self.assertEqual(ctx.exception.reason, "ner_anchor_ambiguous")

    def test_anchor_token_index_disambiguates(self):
        """同段多次出現 + 明確 token 序號 → 只用該位置為錨（fix-nlp --token-index）。"""
        sidecars = self._sidecars(
            [
                ["美佳", "は", "美佳", "を"],
                ["美佳", "は", "服"],
            ]
        )
        anchor = sidecars[0]["segments"][0]
        # index 0（suffix 側）→ 共享「美佳 は」語境（含錨自身窗口）
        windows = scan_shared_context_ngrams(sidecars, anchor, "美佳", anchor_token_index=0)
        self.assertEqual(
            [tuple(w) for w in windows],
            [("美佳", "は", "美佳"), ("美佳", "は", "服")],
        )
        # index 2（prefix 側）→ 無共享 prefix 語境 → 只有錨窗口
        windows2 = scan_shared_context_ngrams(sidecars, anchor, "美佳", anchor_token_index=2)
        self.assertEqual([tuple(w) for w in windows2], [("美佳", "は", "美佳")])

    def test_anchor_token_index_out_of_range_raises(self):
        sidecars = self._sidecars([["美佳", "は", "服"]])
        anchor = sidecars[0]["segments"][0]
        with self.assertRaises(RefineOutputError) as ctx:
            scan_shared_context_ngrams(sidecars, anchor, "美佳", anchor_token_index=5)
        self.assertEqual(ctx.exception.reason, "ner_anchor_index_out_of_range")

    def test_anchor_token_index_mismatch_raises(self):
        """指定位置 token != term → 顯式錯誤（不靜默改取其他位置）。"""
        sidecars = self._sidecars([["美佳", "は", "服"]])
        anchor = sidecars[0]["segments"][0]
        with self.assertRaises(RefineOutputError) as ctx:
            scan_shared_context_ngrams(sidecars, anchor, "美佳", anchor_token_index=1)
        self.assertEqual(ctx.exception.reason, "ner_anchor_index_mismatch")


class TestIsValidNerTag(unittest.TestCase):
    """``is_valid_ner_tag`` 公開函式（fix-nlp --type 驗證，P2-3）。"""

    def test_valid_entity_tags(self):
        for tag in ("S-PERSON", "B-PERSON", "I-PERSON", "E-PERSON", "S-LOCATION"):
            with self.subTest(tag=tag):
                self.assertTrue(is_valid_ner_tag(tag))

    def test_o_is_not_entity_fix(self):
        """O 是合法 BMESO 標注但**不是實體修正**（fix-nlp 不接受標 O）。"""
        self.assertFalse(is_valid_ner_tag("O"))

    def test_invalid_tags(self):
        for tag in ("", "WRONG", "S-", "B-ORG-MISC", "x"):
            with self.subTest(tag=tag):
                self.assertFalse(is_valid_ner_tag(tag))


class TestDeriveDiffusion(unittest.TestCase):
    """LLM 通道同機制：``derive_ner_dict_tag_entries`` 全書共享語境擴散（非取首個）。

    P1-2：批內（``segments``）target 必須唯一（LLM 未給 token 序號）；擴散
    掃描的是 ``sidecars``（全書），不是批內——批內多出現 → 整批拋錯。
    """

    def test_derive_diffuses_shared_context_across_segments(self):
        segs = [
            {"index": 0, "tok": ["美佳", "は", "服"], "pos": ["NPR", "P", "N"], "ner": []},
            {"index": 1, "tok": ["美佳", "は", "彼女"], "pos": ["NPR", "P", "N"], "ner": []},
            {"index": 2, "tok": ["美佳", "が", "生理"], "pos": ["NPR", "P", "N"], "ner": []},
        ]
        # 批內只有錨段（美佳 唯一出現）；其餘段經 sidecars 擴散掃描
        out = derive_ner_dict_tag_entries(
            segs[:1],
            [{"target": "美佳", "tags": ["S-PERSON", "O", "O"], "comment": "人名"}],
            sidecars=[{"chapter": 0, "segments": segs}],
        )
        self.assertEqual(
            [entry["tokens"] for entry in out],
            [["美佳", "は", "服"], ["美佳", "は", "彼女"]],
        )
        self.assertEqual(out[0]["tags"], ["S-PERSON", "O", "O"])
        self.assertNotIn("comment", out[0])  # P2-3：derive 不帶 comment
        self.assertEqual(out[1]["tags"], ["S-PERSON", "O", "O"])

    def test_derive_diffuses_to_shared_context_in_other_chapter(self):
        """LLM 錨在本章，擴散仍必須掃全書 sidecar。"""
        batch = [{"index": 0, "tok": ["美佳", "は", "服"]}]
        sidecars = [
            {"chapter": 0, "segments": batch},
            {"chapter": 1, "segments": [{"index": 0, "tok": ["美佳", "は", "彼女"]}]},
        ]
        out = derive_ner_dict_tag_entries(
            batch,
            [{"target": "美佳", "tags": ["S-PERSON", "O", "O"], "comment": "人名"}],
            sidecars=sidecars,
        )
        self.assertEqual(
            [entry["tokens"] for entry in out],
            [["美佳", "は", "服"], ["美佳", "は", "彼女"]],
        )


class TestManualDictPartialSurfaceOffset(unittest.TestCase):
    """partial 錨定（2026-08-16）：surface_offset 驗證 + render-only 不進 dict_tags。

    - 帶 surface_offset 的 manual ner 條目（partial entry）被
      ``ner_dict_tags_for_hanlp`` / ``resolve_dict_state`` 過濾——不進 HanLP
      dict_tags（oracle P0：dict_tags key 是完整錯切 token，注入後 HanLP 標的
      是整段（如 ``　与野莉々子ルー``），非精確 surface（``与野莉々子``））；
    - 無 surface_offset 的既有條目（含 A2 surface/label/occurrences）行為不變；
    - schema：bool offset / 負值 / 越界 / slice 不等於 surface 均拒絕；舊 JSON
      無 offset 正常載入。
    """

    @staticmethod
    def _write_manual(d: str, data: dict) -> str:
        path = os.path.join(d, "nlp_dict.manual.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        return path

    def _partial_entry(self, **overrides) -> dict:
        entry = {
            "tokens": ["\u3000与", "野莉々", "子ルー"],
            "tags": ["B-PERSON:FEMALE", "M-PERSON:FEMALE", "E-PERSON:FEMALE"],
            "surface": "与野莉々子",
            "label": "PERSON:FEMALE",
            "occurrences": [{"chapter": 1, "segment": 7, "occurrence": 1}],
            "surface_offset": 1,
        }
        entry.update(overrides)
        return entry

    def test_partial_entry_filtered_from_dict_tags(self):
        """帶 surface_offset 的 manual ner 條目不進入 dict_tags（render-only）。"""
        with tempfile.TemporaryDirectory() as d:
            self._write_manual(d, {"ner": [self._partial_entry()], "tok": [], "pos": []})
            ner_dict_tags, tok_dict, pos_dict, identity = ledger.resolve_dict_state(
                os.path.join(d, "corrections.json"), d
            )
        self.assertEqual(ner_dict_tags, {})
        self.assertEqual(tok_dict, {})
        self.assertEqual(pos_dict, {})
        self.assertEqual(identity, "")  # 全空 → byte 相同（不失效既有 sidecar）

    def test_full_entry_without_offset_still_in_dict_tags(self):
        """無 surface_offset 的既有 A2 條目（join==source 型態）維持 dict_tags。"""
        with tempfile.TemporaryDirectory() as d:
            self._write_manual(
                d,
                {
                    "ner": [
                        {
                            "tokens": ["羽根", "田"],
                            "tags": ["B-PERSON:FEMALE", "E-PERSON:FEMALE"],
                            "surface": "羽根田",
                            "label": "PERSON:FEMALE",
                            "occurrences": [{"chapter": 4, "segment": 199, "occurrence": 1}],
                        }
                    ],
                    "tok": [],
                    "pos": [],
                },
            )
            ner_dict_tags, _, _, _ = ledger.resolve_dict_state(
                os.path.join(d, "corrections.json"), d
            )
        self.assertEqual(ner_dict_tags, {("羽根", "田"): ("B-PERSON:FEMALE", "E-PERSON:FEMALE")})

    def test_ner_dict_tags_for_hanlp_filters_surface_offset(self):
        """純函數層過濾：帶 surface_offset 條目跳過、無 offset 條目保留。"""
        out = ledger.ner_dict_tags_for_hanlp(
            {
                "ner_dict_tags": [
                    self._partial_entry(),
                    {"tokens": ["秀一くん"], "tags": ["S-PERSON"]},
                ]
            }
        )
        self.assertEqual(out, {("秀一くん",): ("S-PERSON",)})

    def test_old_json_without_offset_loads_fine(self):
        """舊 JSON（無 surface_offset）正常載入（向後相容）。"""
        with tempfile.TemporaryDirectory() as d:
            path = self._write_manual(
                d,
                {
                    "ner": [
                        {
                            "tokens": ["羽根", "田"],
                            "tags": ["B-PERSON", "E-PERSON"],
                            "surface": "羽根田",
                            "label": "PERSON",
                            "occurrences": [{"chapter": 4, "segment": 199, "occurrence": 1}],
                        }
                    ],
                    "tok": [],
                    "pos": [],
                },
            )
            manual = ledger.load_manual_dicts(path)
        self.assertEqual(len(manual["ner"]), 1)
        self.assertNotIn("surface_offset", manual["ner"][0])

    def test_valid_partial_entry_roundtrip(self):
        """合法 partial entry（surface_offset 切片 == surface）載入/寫入正常。"""
        with tempfile.TemporaryDirectory() as d:
            path = self._write_manual(d, {"ner": [self._partial_entry()], "tok": [], "pos": []})
            manual = ledger.load_manual_dicts(path)
            ledger.write_manual_dicts(path, manual)
            manual2 = ledger.load_manual_dicts(path)
        self.assertEqual(manual2["ner"][0]["surface_offset"], 1)

    def test_bool_offset_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._write_manual(
                d, {"ner": [self._partial_entry(surface_offset=True)], "tok": [], "pos": []}
            )
            with self.assertRaises(ValueError) as ctx:
                ledger.load_manual_dicts(path)
            self.assertIn("invalid_manual_dicts:ner_surface_offset", str(ctx.exception))

    def test_negative_offset_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._write_manual(
                d, {"ner": [self._partial_entry(surface_offset=-1)], "tok": [], "pos": []}
            )
            with self.assertRaises(ValueError) as ctx:
                ledger.load_manual_dicts(path)
            self.assertIn("invalid_manual_dicts:ner_surface_offset", str(ctx.exception))

    def test_out_of_range_offset_rejected(self):
        """越界（offset 超出窗口 join 長度）→ slice 不等於 surface → 拒絕。"""
        with tempfile.TemporaryDirectory() as d:
            path = self._write_manual(
                d, {"ner": [self._partial_entry(surface_offset=99)], "tok": [], "pos": []}
            )
            with self.assertRaises(ValueError) as ctx:
                ledger.load_manual_dicts(path)
            self.assertIn("invalid_manual_dicts:ner_surface_offset_mismatch", str(ctx.exception))

    def test_slice_mismatch_rejected(self):
        """slice 不等於 surface（offset 指向窗口內其他字元）→ 拒絕。"""
        with tempfile.TemporaryDirectory() as d:
            path = self._write_manual(
                d, {"ner": [self._partial_entry(surface_offset=2)], "tok": [], "pos": []}
            )
            with self.assertRaises(ValueError) as ctx:
                ledger.load_manual_dicts(path)
            self.assertIn("invalid_manual_dicts:ner_surface_offset_mismatch", str(ctx.exception))

    def test_offset_without_surface_rejected(self):
        """surface_offset 存在但缺 surface → A2 fields 不完整 → 拒絕。"""
        with tempfile.TemporaryDirectory() as d:
            entry = self._partial_entry()
            del entry["surface"]
            path = self._write_manual(d, {"ner": [entry], "tok": [], "pos": []})
            with self.assertRaises(ValueError) as ctx:
                ledger.load_manual_dicts(path)
            self.assertIn("invalid_manual_dicts:ner_a2_fields_incomplete", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
