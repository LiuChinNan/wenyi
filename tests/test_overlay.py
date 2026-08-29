"""apply_pos_overlay 測試（REDESIGN 消費端純函數：sidecar raw + corrections）。

v12 硬改：overlay 是**純函數**——輸入 sidecar raw + corrections，回傳
套用後 sidecar 形狀 dict，**不寫檔、不寫 sidecar**（sidecar 只讀 raw，
HanLP runner 唯一寫入者）。條目無 ``applied`` 欄位，套用與否依
``confidence >= threshold`` 即時判斷。

覆盖：pos/ner 套用、V1 欄位保留、低 confidence 不套用、from-match、
ner from=null 不套用（P1-1：只能改既有 span 型別）、global 只套用列舉
occurrence、lexical_evidence 重聚、不 mutate 輸入、空 corrections 不變。
"""

from __future__ import annotations

import unittest

from trans_novel.nlp import ledger
from trans_novel.nlp.refine import apply_pos_overlay


def _sidecar():
    """T05 sidecar 新契約形狀（無 schema_version/source_lang；segments 同構）。"""
    return {
        "chapter": 3,
        "analyzer_id": "NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA",
        "source_digest": "abc123",
        "segments": [
            {
                "index": 17,
                "tok": ["彼女", "は", "ペニス", "を"],
                "pos": ["PN", "P", "NN", "P"],
                "ner": [],
            },
            {
                "index": 18,
                "tok": ["橋", "を"],
                "pos": ["NN", "P"],
                "ner": [["架空公司", "ORGANIZATION", 0, 4]],
            },
        ],
        "lexical_evidence": {"nouns": [{"surface": "ペニス", "occurrence_count": 1}], "entities": []},
    }


def _apply(sidecar, corrections, **kwargs):
    """overlay 呼叫包裝：固定提供章內非空段 index 序（T05：禁用數組位置）。"""
    return apply_pos_overlay(
        sidecar, corrections, text_segment_indices=[17, 18], **kwargs
    )


def _pos_entry(**overrides):
    entry = {
        "target": "ペニス",
        "to": "NR",
        "from": "NN",
        "occurrences": [{"chapter": 3, "text_index": 0, "segment_index": 17, "token": 2}],
        "scope": "global",
        "confidence": 0.97,
        "comment": "器官專名",
        "source": "prepare-nlp",
        "updated_at": "2026-08-13T10:00:00+08:00",
    }
    entry.update(overrides)
    return entry


class TestOverlay(unittest.TestCase):
    def test_rebuilds_pos_from_corrections(self):
        corrections = ledger.empty_corrections()
        ledger.upsert_pos(corrections, _pos_entry())
        rebuilt = _apply(_sidecar(), corrections)
        segments = {seg["index"]: seg for seg in rebuilt["segments"]}
        self.assertEqual(segments[17]["pos"], ["PN", "P", "NR", "P"])
        # 未命中段保持原樣
        self.assertEqual(segments[18]["pos"], ["NN", "P"])

    def test_preserves_v1_fields(self):
        corrections = ledger.empty_corrections()
        ledger.upsert_pos(corrections, _pos_entry())
        rebuilt = _apply(_sidecar(), corrections)
        # 契約欄位保留；T05 後 sidecar 形狀無 schema_version/source_lang
        self.assertEqual(rebuilt["chapter"], 3)
        self.assertNotIn("schema_version", rebuilt)
        self.assertNotIn("source_lang", rebuilt)
        self.assertEqual(rebuilt["source_digest"], "abc123")
        self.assertEqual(rebuilt["analyzer_id"], _sidecar()["analyzer_id"])
        # confidence / provenance 不寫進 sidecar
        self.assertNotIn("confidence", rebuilt["segments"][0])
        self.assertNotIn("applied", rebuilt["segments"][0])

    def test_low_confidence_not_applied(self):
        corrections = ledger.empty_corrections()
        ledger.upsert_pos(corrections, _pos_entry(confidence=0.7))
        rebuilt = _apply(_sidecar(), corrections)
        segments = {seg["index"]: seg for seg in rebuilt["segments"]}
        self.assertEqual(segments[17]["pos"], ["PN", "P", "NN", "P"])

    def test_threshold_override_applies_low_confidence(self):
        """主上手改 corrections 後（confidence 未升）可調門檻套用——消費端決定。"""
        corrections = ledger.empty_corrections()
        ledger.upsert_pos(corrections, _pos_entry(confidence=0.7))
        rebuilt = _apply(_sidecar(), corrections, threshold=0.5)
        segments = {seg["index"]: seg for seg in rebuilt["segments"]}
        self.assertEqual(segments[17]["pos"], ["PN", "P", "NR", "P"])

    def test_from_mismatch_not_applied(self):
        corrections = ledger.empty_corrections()
        entry = _pos_entry()
        entry["from"] = "VV"  # 現標注是 NN → 不匹配
        ledger.upsert_pos(corrections, entry)
        rebuilt = _apply(_sidecar(), corrections)
        segments = {seg["index"]: seg for seg in rebuilt["segments"]}
        self.assertEqual(segments[17]["pos"], ["PN", "P", "NN", "P"])

    def test_text_index_mismatch_not_applied(self):
        """overlay 也要驗證 occurrence 雙 key，避免 stale 重排錯位。"""
        corrections = ledger.empty_corrections()
        ledger.upsert_pos(corrections, _pos_entry(occurrences=[
            {"chapter": 3, "text_index": 1, "segment_index": 17, "token": 2}
        ]))
        rebuilt = _apply(_sidecar(), corrections)
        segments = {seg["index"]: seg for seg in rebuilt["segments"]}
        self.assertEqual(segments[17]["pos"], ["PN", "P", "NN", "P"])

    def test_global_applies_only_listed_occurrences(self):
        """scope=global 只套用列舉 occurrence（T06 投影才擴及全詞）。"""
        corrections = ledger.empty_corrections()
        ledger.upsert_pos(corrections, _pos_entry())
        sidecar = _sidecar()
        # 同詞第二次出現（token 6）不在 occurrence 清單 → 不套用
        sidecar["segments"][0]["tok"] = ["彼女", "は", "ペニス", "を", "ペニス", "が", "ペニス", "を"]
        sidecar["segments"][0]["pos"] = ["PN", "P", "NN", "P", "NN", "P", "NN", "P"]
        rebuilt = _apply(sidecar, corrections)
        seg = rebuilt["segments"][0]
        self.assertEqual(seg["pos"][2], "NR")  # 列舉 occurrence 套用
        self.assertEqual(seg["pos"][4], "NN")  # 未列舉不套用
        self.assertEqual(seg["pos"][6], "NN")

    def test_ner_correction_not_applied(self):
        """REDESIGN（契約 3）：NER 不走 overlay——修正全走 HanLP dict_tags 注入 sidecar。

        corrections 的 ``ner_dict_tags`` 不經 overlay；overlay 只消費
        ``pos``。sidecar ner 欄位原樣保留（即使 corrections 內有 ner 形狀
        資料也不覆寫——消費端不篩 kind，契約 3 無 NER overlay）。
        """
        corrections = ledger.empty_corrections()
        ledger.upsert_ner_dict_tag(
            corrections,
            ["架空公司"],
            ["S-ORGANIZATION"],
        )
        sidecar = _sidecar()
        sidecar["segments"][1]["tok"] = ["架空公司", "を"]
        sidecar["segments"][1]["pos"] = ["NR", "P"]
        sidecar["segments"][1]["ner"] = [["架空公司", "LOCATION", 0, 4]]
        rebuilt = _apply(sidecar, corrections)
        segments = {seg["index"]: seg for seg in rebuilt["segments"]}
        # NER 未經 overlay → 原樣保留（dict_tags 通道由 prepare-nlp 注入 sidecar）
        self.assertEqual(segments[18]["ner"], [["架空公司", "LOCATION", 0, 4]])
        self.assertEqual(segments[18]["pos"], ["NR", "P"])

    def test_recomputes_lexical_evidence(self):
        corrections = ledger.empty_corrections()
        ledger.upsert_pos(corrections, _pos_entry())
        rebuilt = _apply(_sidecar(), corrections)
        # NR 仍為名詞 → nouns 保留ペニス
        nouns = {item["surface"]: item["occurrence_count"] for item in rebuilt["lexical_evidence"]["nouns"]}
        self.assertIn("ペニス", nouns)

    def test_does_not_mutate_input(self):
        corrections = ledger.empty_corrections()
        ledger.upsert_pos(corrections, _pos_entry())
        sidecar = _sidecar()
        _apply(sidecar, corrections)
        segments = {seg["index"]: seg for seg in sidecar["segments"]}
        self.assertEqual(segments[17]["pos"], ["PN", "P", "NN", "P"])

    def test_full_sidecar_with_empty_segment_text_index_by_index_value(self):
        """T05：全量 sidecar（含空段）時 text_index 依 index 值查序（禁用數組位置）。

        章 segments = [17(非空), 18(空), 19(非空)] → text_segments = [17, 19]；
        空段 18 過濾後數組位置 ≠ 過濾後序——occurrence text_index=1 必須
        命中 seg19（非數組位置 2）。
        """
        corrections = ledger.empty_corrections()
        ledger.upsert_pos(
            corrections,
            _pos_entry(
                occurrences=[
                    {"chapter": 3, "text_index": 1, "segment_index": 19, "token": 0}
                ]
            ),
        )
        sidecar = {
            "chapter": 3,
            "source_digest": "abc123",
            "segments": [
                {
                    "index": 17,
                    "tok": ["彼女", "は", "ペニス", "を"],
                    "pos": ["PN", "P", "NN", "P"],
                    "ner": [],
                },
                {"index": 18, "tok": [], "pos": [], "ner": []},  # 空段
                {"index": 19, "tok": ["ペニス", "を"], "pos": ["NN", "P"], "ner": []},
            ],
        }
        rebuilt = apply_pos_overlay(
            sidecar, corrections, text_segment_indices=[17, 19]
        )
        segments = {seg["index"]: seg for seg in rebuilt["segments"]}
        # text_index=1 → seg19（過濾後序 1）套用
        self.assertEqual(segments[19]["pos"], ["NR", "P"])
        # seg17（過濾後序 0）不套用
        self.assertEqual(segments[17]["pos"], ["PN", "P", "NN", "P"])
        # 空段保持原樣
        self.assertEqual(segments[18]["pos"], [])

    def test_empty_corrections_leave_segments_unchanged(self):
        rebuilt = _apply(_sidecar(), ledger.empty_corrections())
        self.assertEqual(rebuilt["segments"], _sidecar()["segments"])


if __name__ == "__main__":
    unittest.main()
