"""PosNerRefiner / apply_fixes 測試（LLM 修正 POS/NER 標注核心，v12）。

覆盖：refine_chapter 結構驗證與失敗回退、批次上限、kinds 過濾、ner
from=null；apply_fixes 高/低 confidence 分流、from-match 驗證、refined
標記、scope 防護（segment 不在範圍 / text_index 不符）、只寫
corrections（單檔、POS+NER 靠 kind 區分、無 applied 欄位）。
"""

from __future__ import annotations

import json
import unittest

from trans_novel.config import Config
from trans_novel.ingest.models import Chapter, Segment
from trans_novel.llm.providers.fake import FakeClient
from trans_novel.nlp import ledger
from trans_novel.nlp.refine import (
    PosNerRefiner,
    RefineOutputError,
    annotate_text_indices,
    apply_fixes,
    strip_inline_ner,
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
            Segment(index=17, source="彼女はペニスを握った。"),
            Segment(index=18, source="橋を渡る。"),
        ],
    )


def _sidecar_segments() -> list[dict]:
    return [
        {"index": 17, "tok": ["彼女", "は", "ペニス", "を"], "pos": ["PN", "P", "NN", "P"], "ner": []},
        {"index": 18, "tok": ["橋", "を"], "pos": ["NN", "P"], "ner": []},
    ]


def _fixes_payload() -> str:
    return json.dumps(
        {
            "pos_fixes": [
                {
                    "kind": "pos",
                    "target": "ペニス",
                    "from": "NN",
                    "to": "NR",
                    "occurrences": [
                        {"chapter": 3, "text_index": 0, "segment_index": 17, "token": 2}
                    ],
                    "scope": "global",
                    "confidence": 0.97,
                    "comment": "器官專名",
                }
            ]
        },
        ensure_ascii=False,
    )


def _corrections():
    return ledger.empty_corrections()


class TestRefineChapter(unittest.TestCase):
    def test_returns_validated_fixes(self):
        client = FakeClient(handler=lambda m, t, j: _fixes_payload())
        refiner = PosNerRefiner(client, _cfg())
        fixes = refiner.refine_chapter(_chapter(), {"chapter": 3, "segments": _sidecar_segments()}, ["pos"], 0.9)
        self.assertEqual(len(fixes), 1)
        self.assertEqual(fixes[0]["kind"], "pos")
        self.assertEqual(fixes[0]["target"], "ペニス")
        self.assertEqual(fixes[0]["to"], "NR")
        self.assertEqual(fixes[0]["scope"], "global")
        self.assertEqual(fixes[0]["confidence"], 0.97)

    def test_transport_error_falls_back_empty(self):
        def boom(messages, tier, json_mode):
            raise RuntimeError("provider down")

        refiner = PosNerRefiner(FakeClient(handler=boom), _cfg())
        fixes = refiner.refine_chapter(_chapter(), {"chapter": 3, "segments": _sidecar_segments()}, ["pos"], 0.9)
        self.assertEqual(fixes, [])

    def test_malformed_structure_falls_back_empty(self):
        payload = json.dumps(
            {
                "pos_fixes": [
                    {
                        "kind": "pos",
                        "target": "ペニス",
                        "to": "NR",
                        # 缺 from / occurrences / confidence / scope
                    }
                ]
            },
            ensure_ascii=False,
        )
        refiner = PosNerRefiner(FakeClient(handler=lambda m, t, j: payload), _cfg())
        fixes = refiner.refine_chapter(_chapter(), {"chapter": 3, "segments": _sidecar_segments()}, ["pos"], 0.9)
        self.assertEqual(fixes, [])

    def test_fixes_not_list_falls_back_empty(self):
        refiner = PosNerRefiner(FakeClient(handler=lambda m, t, j: '{"pos_fixes": "oops"}'), _cfg())
        fixes = refiner.refine_chapter(_chapter(), {"chapter": 3, "segments": _sidecar_segments()}, ["pos"], 0.9)
        self.assertEqual(fixes, [])

    def test_legacy_fixes_key_is_ignored(self):
        """S-1：只接受 pos_fixes；舊 fixes 不得讓 kind=ner 偷渡。"""
        payload = json.dumps(
            {
                "fixes": [
                    {
                        "kind": "ner",
                        "target": "架空公司",
                        "from": "LOCATION",
                        "to": "ORGANIZATION",
                        "occurrences": [
                            {"chapter": 3, "text_index": 0, "segment_index": 17, "token": 0}
                        ],
                        "scope": "local",
                        "confidence": 0.95,
                        "comment": "舊 wire format",
                    }
                ]
            },
            ensure_ascii=False,
        )
        refiner = PosNerRefiner(FakeClient(handler=lambda m, t, j: payload), _cfg())
        self.assertEqual(
            refiner.refine_chapter(
                _chapter(), {"chapter": 3, "segments": _sidecar_segments()}, ["pos"], 0.9
            ),
            [],
        )

    def test_kind_outside_allowed_falls_back_empty(self):
        """kinds=["pos"] 時回傳 ner fix → 整批無效回退空清單。"""
        payload = json.dumps(
            {
                "pos_fixes": [
                    {
                        "kind": "ner",
                        "target": "架空公司",
                        "from": "LOCATION",
                        "to": "ORGANIZATION",
                        "occurrences": [
                            {"chapter": 3, "text_index": 0, "segment_index": 17, "token": 0}
                        ],
                        "scope": "local",
                        "confidence": 0.95,
                        "comment": "公司名",
                    }
                ]
            },
            ensure_ascii=False,
        )
        refiner = PosNerRefiner(FakeClient(handler=lambda m, t, j: payload), _cfg())
        fixes = refiner.refine_chapter(_chapter(), {"chapter": 3, "segments": _sidecar_segments()}, ["pos"], 0.9)
        self.assertEqual(fixes, [])

    def test_ner_in_pos_fixes_rejected_when_kinds_include_ner(self):
        """P1-1：review-nlp（kinds=["pos","ner"]）時 pos_fixes 內 kind=ner 仍整批捨棄。

        ora-1：`_validate_fixes` 以 ``kind not in kinds`` 判斷，kinds 含 ner 時
        kind=ner 可穿過驗證，之後 apply_fixes 靜默丟棄——違反 one format /
        no fallback。POS 通道硬限制 kind=pos，不得偷渡。
        """
        payload = json.dumps(
            {
                "pos_fixes": [
                    {
                        "kind": "ner",
                        "target": "架空公司",
                        "from": "LOCATION",
                        "to": "ORGANIZATION",
                        "occurrences": [
                            {"chapter": 3, "text_index": 0, "segment_index": 17, "token": 0}
                        ],
                        "scope": "local",
                        "confidence": 0.95,
                        "comment": "公司名",
                    }
                ]
            },
            ensure_ascii=False,
        )
        refiner = PosNerRefiner(FakeClient(handler=lambda m, t, j: payload), _cfg())
        fixes, ner_entries = refiner.refine_chapter_with_ner(
            _chapter(),
            {"chapter": 3, "segments": _sidecar_segments()},
            ["pos", "ner"],
            0.9,
        )
        self.assertEqual(fixes, [])
        self.assertEqual(ner_entries, [])

    def test_validate_fixes_hard_limits_pos_kind(self):
        """P1-1：``_validate_fixes`` 只收 kind=pos；kinds 含 ner 也拒絕。"""
        item = {
            "kind": "ner",
            "target": "架空公司",
            "from": "LOCATION",
            "to": "ORGANIZATION",
            "occurrences": [
                {"chapter": 3, "text_index": 0, "segment_index": 17, "token": 0}
            ],
            "scope": "local",
            "confidence": 0.95,
            "comment": "公司名",
        }
        with self.assertRaises(RefineOutputError) as ctx:
            PosNerRefiner._validate_fixes([item])
        self.assertEqual(ctx.exception.reason, "invalid_fix_kind")

    def test_ner_proposal_rejected_before_persistence(self):
        """NER proposal 屬 T08 workflow；POS-only refiner 明確拒絕整批。"""
        payload = json.dumps(
            {
                "pos_fixes": [
                    {
                        "kind": "ner",
                        "target": "架空公司",
                        "from": None,
                        "to": "ORGANIZATION",
                        "occurrences": [
                            {"chapter": 3, "text_index": 0, "segment_index": 17, "token": 0}
                        ],
                        "scope": "local",
                        "confidence": 0.95,
                        "comment": "公司名",
                    }
                ]
            },
            ensure_ascii=False,
        )
        refiner = PosNerRefiner(FakeClient(handler=lambda m, t, j: payload), _cfg())
        fixes = refiner.refine_chapter(
            _chapter(), {"chapter": 3, "segments": _sidecar_segments()}, ["pos"], 0.9
        )
        self.assertEqual(fixes, [])

    def test_pos_from_missing_invalid(self):
        """pos 的 from 必填（每 token 都有現 pos 標注可對）。"""
        payload = json.dumps(
            {
                "pos_fixes": [
                    {
                        "kind": "pos",
                        "target": "ペニス",
                        "from": None,
                        "to": "NR",
                        "occurrences": [
                            {"chapter": 3, "text_index": 0, "segment_index": 17, "token": 2}
                        ],
                        "scope": "global",
                        "confidence": 0.97,
                        "comment": "",
                    }
                ]
            },
            ensure_ascii=False,
        )
        refiner = PosNerRefiner(FakeClient(handler=lambda m, t, j: payload), _cfg())
        fixes = refiner.refine_chapter(_chapter(), {"chapter": 3, "segments": _sidecar_segments()}, ["pos"], 0.9)
        self.assertEqual(fixes, [])

    def test_batches_by_refine_batch_size(self):
        calls = []

        def handler(messages, tier, json_mode):
            calls.append(messages)
            return '{"pos_fixes": []}'

        cfg = _cfg()
        cfg.nlp.refine_batch_size = 1
        refiner = PosNerRefiner(FakeClient(handler=handler), cfg)
        refiner.refine_chapter(_chapter(), {"chapter": 3, "segments": _sidecar_segments()}, ["pos"], 0.9)
        self.assertEqual(len(calls), 2)

    def test_empty_tok_batch_skips_llm(self):
        calls = []

        def handler(messages, tier, json_mode):
            calls.append(messages)
            return '{"pos_fixes": []}'

        refiner = PosNerRefiner(FakeClient(handler=handler), _cfg())
        refiner.refine_chapter(
            _chapter(),
            {"chapter": 3, "segments": [{"index": 17, "tok": [], "pos": [], "ner": []}]},
            ["pos"],
            0.9,
        )
        self.assertEqual(calls, [])

    def test_refine_output_error_code(self):
        with self.assertRaises(RefineOutputError) as ctx:
            PosNerRefiner._validate_fixes([{"kind": "pos"}])
        self.assertEqual(ctx.exception.reason, "invalid_fix_target")


class TestApplyFixes(unittest.TestCase):
    def _segments(self):
        return annotate_text_indices(_sidecar_segments(), [17, 18])

    def test_annotate_full_sidecar_uses_index_value_order(self):
        """T05：全量 sidecar（含空段）text_index 依 index 值查 text_segments 序。"""
        annotated = annotate_text_indices(
            [
                {"index": 17, "tok": ["a"]},
                {"index": 18, "tok": []},  # 空段（text_segments 過濾掉）
                {"index": 19, "tok": ["b"]},
            ],
            [17, 19],  # chapter.text_segments 的 index 值序（T05 契約）
        )
        by_index = {seg["index"]: seg for seg in annotated}
        self.assertEqual(by_index[17]["text_index"], 0)
        self.assertNotIn("text_index", by_index[18])  # 空段不注入
        self.assertEqual(by_index[19]["text_index"], 1)

    def test_high_confidence_writes_entry_and_marks_refined(self):
        corrections = _corrections()
        fixes = [
            {
                "kind": "pos",
                "target": "ペニス",
                "from": "NN",
                "to": "NR",
                "occurrences": [{"chapter": 3, "text_index": 0, "segment_index": 17, "token": 2}],
                "scope": "global",
                "confidence": 0.97,
                "comment": "器官專名",
            }
        ]
        applied, low_conf = apply_fixes(
            self._segments(),
            fixes,
            corrections,
            chapter=3,
            kinds=["pos"],
            confidence_upper=0.9,
            source="prepare-nlp",
            source_digest="abc",
        )
        self.assertEqual(len(applied), 1)
        self.assertEqual(low_conf, [])
        self.assertEqual(len(corrections["pos"]), 1)
        entry = corrections["pos"][0]
        self.assertNotIn("kind", entry)  # REDESIGN：pos 條目無 kind
        self.assertEqual(entry["to"], "NR")
        self.assertEqual(entry["source"], "prepare-nlp")
        self.assertNotIn("applied", entry)  # v12：無 applied 欄位
        self.assertTrue(ledger.is_refined(corrections, 3, ["pos"], source_digest="abc"))

    def test_low_confidence_writes_not_applied(self):
        corrections = _corrections()
        fixes = [
            {
                "kind": "pos",
                "target": "橋",
                "from": "NN",
                "to": "NR",
                "occurrences": [{"chapter": 3, "text_index": 1, "segment_index": 18, "token": 0}],
                "scope": "local",
                "confidence": 0.7,
                "comment": "人名（不確定）",
            }
        ]
        applied, low_conf = apply_fixes(
            self._segments(),
            fixes,
            corrections,
            chapter=3,
            kinds=["pos"],
            confidence_upper=0.9,
            source="review-nlp",
            source_digest="abc",
        )
        self.assertEqual(applied, [])
        self.assertEqual(len(low_conf), 1)
        self.assertEqual(corrections["pos"][0]["confidence"], 0.7)

    def test_from_mismatch_skips(self):
        corrections = _corrections()
        fixes = [
            {
                "kind": "pos",
                "target": "ペニス",
                "from": "VV",  # 現標注是 NN → 不匹配
                "to": "NR",
                "occurrences": [{"chapter": 3, "text_index": 0, "segment_index": 17, "token": 2}],
                "scope": "global",
                "confidence": 0.97,
                "comment": "",
            }
        ]
        applied, low_conf = apply_fixes(
            self._segments(),
            fixes,
            corrections,
            chapter=3,
            kinds=["pos"],
            confidence_upper=0.9,
            source="review-nlp",
            source_digest="abc",
        )
        self.assertEqual(applied, [])
        self.assertEqual(low_conf, [])
        self.assertEqual(corrections["pos"], [])

    def test_target_mismatch_skips(self):
        """POS fix 的 target 必須匹配 occurrence token，防止錯詞覆寫。"""
        corrections = _corrections()
        fixes = [
            {
                "kind": "pos",
                "target": "橋",
                "from": "NN",
                "to": "NR",
                "occurrences": [{"chapter": 3, "text_index": 0, "segment_index": 17, "token": 2}],
                "scope": "global",
                "confidence": 0.97,
                "comment": "",
            }
        ]
        applied, low_conf = apply_fixes(
            self._segments(),
            fixes,
            corrections,
            chapter=3,
            kinds=["pos"],
            confidence_upper=0.9,
            source="review-nlp",
            source_digest="abc",
        )
        self.assertEqual(applied, [])
        self.assertEqual(low_conf, [])
        self.assertEqual(corrections["pos"], [])

    def test_negative_token_skips(self):
        """負 token index 不得利用 Python 負索引改寫段尾標注。"""
        corrections = _corrections()
        fixes = [
            {
                "kind": "pos",
                "target": "を",
                "from": "P",
                "to": "NR",
                "occurrences": [{"chapter": 3, "text_index": 0, "segment_index": 17, "token": -1}],
                "scope": "local",
                "confidence": 0.97,
                "comment": "",
            }
        ]
        applied, _ = apply_fixes(
            self._segments(), fixes, corrections,
            chapter=3, kinds=["pos"], confidence_upper=0.9, source="review-nlp",
            source_digest="abc",
        )
        self.assertEqual(applied, [])
        self.assertEqual(corrections["pos"], [])

    def test_to_equals_from_skips(self):
        corrections = _corrections()
        fixes = [
            {
                "kind": "pos",
                "target": "ペニス",
                "from": "NN",
                "to": "NN",  # 無效修正
                "occurrences": [{"chapter": 3, "text_index": 0, "segment_index": 17, "token": 2}],
                "scope": "global",
                "confidence": 0.97,
                "comment": "",
            }
        ]
        applied, low_conf = apply_fixes(
            self._segments(),
            fixes,
            corrections,
            chapter=3,
            kinds=["pos"],
            confidence_upper=0.9,
            source="prepare-nlp",
            source_digest="abc",
        )
        self.assertEqual(applied, [])
        self.assertEqual(corrections["pos"], [])

    def test_kinds_filter(self):
        """kinds=["pos"] 時 ner fix 被忽略（apply 層防禦）。"""
        corrections = _corrections()
        fixes = [
            {
                "kind": "ner",
                "target": "架空公司",
                "from": "ORG",
                "to": "B-ORG",
                "occurrences": [{"chapter": 3, "text_index": 0, "segment_index": 17, "token": 0}],
                "scope": "local",
                "confidence": 0.95,
                "comment": "",
            }
        ]
        applied, low_conf = apply_fixes(
            self._segments(),
            fixes,
            corrections,
            chapter=3,
            kinds=["pos"],
            confidence_upper=0.9,
            source="prepare-nlp",
            source_digest="abc",
        )
        self.assertEqual(applied, [])
        self.assertEqual(corrections["pos"], [])

    def test_text_index_mismatch_skips(self):
        corrections = _corrections()
        fixes = [
            {
                "kind": "pos",
                "target": "ペニス",
                "from": "NN",
                "to": "NR",
                "occurrences": [{"chapter": 3, "text_index": 5, "segment_index": 17, "token": 2}],
                "scope": "global",
                "confidence": 0.97,
                "comment": "",
            }
        ]
        applied, _ = apply_fixes(
            self._segments(),
            fixes,
            corrections,
            chapter=3,
            kinds=["pos"],
            confidence_upper=0.9,
            source="prepare-nlp",
            source_digest="abc",
        )
        self.assertEqual(applied, [])

    def test_segment_out_of_scope_skips(self):
        """scoped refine（--sentence）只接受範圍內 segment 的修正。"""
        corrections = _corrections()
        scoped = [seg for seg in self._segments() if seg["index"] == 17]
        fixes = [
            {
                "kind": "pos",
                "target": "橋",
                "from": "NN",
                "to": "NR",
                "occurrences": [{"chapter": 3, "text_index": 1, "segment_index": 18, "token": 0}],
                "scope": "local",
                "confidence": 0.97,
                "comment": "",
            }
        ]
        applied, _ = apply_fixes(
            scoped,
            fixes,
            corrections,
            chapter=3,
            kinds=["pos"],
            confidence_upper=0.9,
            source="review-nlp",
            source_digest="abc",
        )
        self.assertEqual(applied, [])

    def test_scoped_refine_does_not_mark_refined(self):
        corrections = _corrections()
        fixes: list[dict] = []
        apply_fixes(
            self._segments(),
            fixes,
            corrections,
            chapter=3,
            kinds=["pos"],
            confidence_upper=0.9,
            source="review-nlp",
            mark_refined=False,
            source_digest="abc",
        )
        self.assertFalse(ledger.is_refined(corrections, 3, ["pos"], source_digest="abc"))

    def test_empty_fixes_still_marks_refined_full_pass(self):
        corrections = _corrections()
        apply_fixes(
            self._segments(),
            [],
            corrections,
            chapter=3,
            kinds=["pos"],
            confidence_upper=0.9,
            source="prepare-nlp",
            source_digest="abc",
        )
        self.assertTrue(ledger.is_refined(corrections, 3, ["pos"], source_digest="abc"))

    def test_ner_proposal_is_explicitly_skipped_by_pos_only_apply(self):
        """NER proposal 屬 T08；POS-only apply 不持久化它。"""
        corrections = _corrections()
        segments = annotate_text_indices(
            [
                {
                    "index": 17,
                    "tok": ["架空公司", "は"],
                    "pos": ["NR", "P"],
                    "ner": [["架空公司", "LOCATION", 0, 4]],
                }
            ],
            [17, 18],
        )
        fixes = [
            {
                "kind": "ner",
                "target": "架空公司",
                "from": "LOCATION",
                "to": "ORGANIZATION",
                "occurrences": [{"chapter": 3, "text_index": 0, "segment_index": 17, "token": 0}],
                "scope": "local",
                "confidence": 0.95,
                "comment": "應為品牌",
            }
        ]
        applied, _ = apply_fixes(
            segments,
            fixes,
            corrections,
            chapter=3,
            kinds=["pos"],
            confidence_upper=0.9,
            source="review-nlp",
            source_digest="abc",
        )
        self.assertEqual(applied, [])
        self.assertEqual(corrections["pos"], [])


class TestStripInlineNer(unittest.TestCase):
    """F2 泄漏安全网：译文残留 <X-NER> 标签须剥净，保留实体本名。"""

    def test_strips_complete_tag_keeps_inner(self):
        out = '<X-NER type="PERSON:FEMALE" attr="女主">羽根田</X-NER>先生走了進來。'
        self.assertEqual(strip_inline_ner(out), "羽根田先生走了進來。")

    def test_strips_tag_without_attr(self):
        out = '他看著<X-NER type="BODY">肉棒</X-NER>。'
        self.assertEqual(strip_inline_ner(out), "他看著肉棒。")

    def test_strips_multiple_tags(self):
        out = (
            '<X-NER type="PERSON">波多江</X-NER>與'
            '<X-NER type="PERSON">羽根田</X-NER>相遇。'
        )
        self.assertEqual(strip_inline_ner(out), "波多江與羽根田相遇。")

    def test_strips_bare_unclosed_tag(self):
        out = '殘留<X-NER type="PERSON:FEMALE" attr="女主">標籤文本。'
        self.assertEqual(strip_inline_ner(out), "殘留標籤文本。")

    def test_pure_chinese_untouched(self):
        out = "羽根田先生走了進來，這是純中文譯文。"
        self.assertEqual(strip_inline_ner(out), out)

    def test_inner_escaped_angle_bracket_safe(self):
        # inner text 經 escape_ner_text 轉義，不含原始 <；strip 不誤傷。
        out = '<X-NER type="PERSON">a&lt;b</X-NER>'
        self.assertEqual(strip_inline_ner(out), "a&lt;b")

    def test_strips_bare_close_tag(self):
        # P1-3：裸闭标签（模型输出残缺）须删除。
        self.assertEqual(strip_inline_ner("甲</X-NER>"), "甲")
        self.assertEqual(strip_inline_ner("</X-NER>"), "")

    def test_strips_nested_residual_close_tag(self):
        # P1-3：嵌套处理后残留的孤立闭标签须删除，最终无任何标签残留。
        out = "<X-NER A><X-NER B>甲</X-NER></X-NER>"
        self.assertEqual(strip_inline_ner(out), "甲")

    def test_complete_tag_unchanged(self):
        # 完整对保留 inner text，行为不变。
        out = '<X-NER type="P">甲</X-NER>'
        self.assertEqual(strip_inline_ner(out), "甲")

    def test_pure_chinese_untouched_extra(self):
        # 正常中文不受影响。
        out = "甲さんは乙です"
        self.assertEqual(strip_inline_ner(out), out)


if __name__ == "__main__":
    unittest.main()
