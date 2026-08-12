"""corrections.json（v12 修正 SSOT）測試。

v12：單檔合一（POS+NER 靠 ``kind`` 區分，取代 v10 pos.json/ner.json
雙檔）；條目無 ``applied`` 欄位（套用與否由消費端依 confidence 門檻
即時判斷）。

覆盖：空 corrections / load/write roundtrip / upsert revision / 衝突裁定
（同 target+kind+occurrence，高 confidence 勝、低者記 comment）/ 低
confidence 過濾（--show-low）/ refined 標記與查詢 / dict_tags 投影
（global + 高 confidence 入、local 不入、低 confidence 不入）/ 單檔合一。
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from trans_novel.nlp import ledger
from trans_novel.nlp.ledger import LEDGER_SCHEMA_VERSION


def _entry(**overrides):
    """構造一條測試用 corrections 條目（v12：帶 kind/to/from，無 applied）。"""
    base = {
        "kind": "pos",
        "target": "ペニス",
        "to": "NR",
        "from": "NN",
        "occurrences": [{"chapter": 3, "text_index": 15, "segment_index": 17, "token": 5}],
        "scope": "global",
        "confidence": 0.97,
        "comment": "專名（器官）",
        "source": "prepare-nlp",
        "updated_at": "2026-08-12T10:00:00+08:00",
    }
    base.update(overrides)
    return base


class TestCorrectionsBasics(unittest.TestCase):
    def test_empty_corrections_defaults(self):
        empty = ledger.empty_corrections()
        self.assertEqual(empty["schema_version"], LEDGER_SCHEMA_VERSION)
        self.assertEqual(empty["revision"], 0)
        self.assertEqual(empty["refined"], {})
        self.assertEqual(empty["entries"], [])

    def test_load_missing_returns_empty(self):
        with tempfile.TemporaryDirectory() as d:
            data = ledger.load_corrections(os.path.join(d, "corrections.json"))
        self.assertEqual(data, ledger.empty_corrections())

    def test_write_load_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "nlp", "corrections.json")
            data = ledger.empty_corrections()
            ledger.upsert_entry(data, _entry())
            ledger.write_corrections(path, data)
            loaded = ledger.load_corrections(path)
        self.assertEqual(loaded, data)
        self.assertEqual(loaded["revision"], 1)

    def test_load_corrupt_raises(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "corrections.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write("not json {")
            with self.assertRaises((ValueError, OSError)):
                ledger.load_corrections(path)


class TestLoadStrictValidation(unittest.TestCase):
    """P1-5：load_corrections 對已存在檔一次嚴格校驗，不 setdefault 寬容。"""

    def _path(self, d, payload):
        path = os.path.join(d, "corrections.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        return path

    def test_load_rejects_wrong_schema_version(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._path(d, {"schema_version": 99, "revision": 0, "refined": {}, "entries": []})
            with self.assertRaises(ValueError) as ctx:
                ledger.load_corrections(path)
            self.assertIn("invalid_corrections:schema_version", str(ctx.exception))

    def test_load_rejects_non_int_revision(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._path(d, {"schema_version": LEDGER_SCHEMA_VERSION, "revision": "x", "refined": {}, "entries": []})
            with self.assertRaises(ValueError) as ctx:
                ledger.load_corrections(path)
            self.assertIn("invalid_corrections:revision", str(ctx.exception))

    def test_load_rejects_negative_revision(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._path(d, {"schema_version": LEDGER_SCHEMA_VERSION, "revision": -1, "refined": {}, "entries": []})
            with self.assertRaises(ValueError) as ctx:
                ledger.load_corrections(path)
            self.assertIn("invalid_corrections:revision", str(ctx.exception))

    def test_load_rejects_refined_not_dict(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._path(d, {"schema_version": LEDGER_SCHEMA_VERSION, "revision": 0, "refined": [], "entries": []})
            with self.assertRaises(ValueError) as ctx:
                ledger.load_corrections(path)
            self.assertIn("invalid_corrections:refined", str(ctx.exception))

    def test_load_rejects_entries_not_list(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._path(d, {"schema_version": LEDGER_SCHEMA_VERSION, "revision": 0, "refined": {}, "entries": {}})
            with self.assertRaises(ValueError) as ctx:
                ledger.load_corrections(path)
            self.assertIn("invalid_corrections:entries", str(ctx.exception))

    def test_load_rejects_entry_not_dict(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._path(d, {"schema_version": LEDGER_SCHEMA_VERSION, "revision": 0, "refined": {}, "entries": ["oops"]})
            with self.assertRaises(ValueError) as ctx:
                ledger.load_corrections(path)
            self.assertIn("invalid_corrections:entries", str(ctx.exception))

    def test_load_rejects_missing_fields_no_setdefault(self):
        """舊 setdefault 寬容路徑移除：缺欄位的已存在檔視為損壞，不靜默補值。"""
        with tempfile.TemporaryDirectory() as d:
            path = self._path(d, {"schema_version": LEDGER_SCHEMA_VERSION})
            with self.assertRaises(ValueError):
                ledger.load_corrections(path)


class TestUpsertEntry(unittest.TestCase):
    def test_upsert_increments_revision_and_appends(self):
        data = ledger.empty_corrections()
        self.assertEqual(ledger.upsert_entry(data, _entry()), "written")
        self.assertEqual(
            ledger.upsert_entry(data, _entry(target="クリトリス")), "written"
        )
        self.assertEqual(data["revision"], 2)
        self.assertEqual(len(data["entries"]), 2)

    def test_upsert_normalizes_and_dedups_occurrences(self):
        data = ledger.empty_corrections()
        entry = _entry(
            occurrences=[
                {"chapter": 3, "text_index": 15, "segment_index": 17, "token": 5},
                {"chapter": 3, "text_index": 15, "segment_index": 17, "token": 5},
                {"chapter": 3, "text_index": 15, "segment_index": 18, "token": 2},
                {"chapter": 3, "text_index": "15", "segment_index": 17, "token": 5},
            ]
        )
        ledger.upsert_entry(data, entry)
        self.assertEqual(
            data["entries"][0]["occurrences"],
            [
                {"chapter": 3, "text_index": 15, "segment_index": 17, "token": 5},
                {"chapter": 3, "text_index": 15, "segment_index": 18, "token": 2},
            ],
        )

    def test_entry_has_no_applied_field(self):
        """v12：條目無 applied 欄位——套用與否由消費端依 confidence 門檻判斷。"""
        data = ledger.empty_corrections()
        ledger.upsert_entry(data, _entry(confidence=0.5))
        self.assertNotIn("applied", data["entries"][0])

    def test_conflict_higher_confidence_wins(self):
        data = ledger.empty_corrections()
        ledger.upsert_entry(data, _entry(confidence=0.95, comment="舊"))
        status = ledger.upsert_entry(data, _entry(confidence=0.99, comment="新"))
        self.assertEqual(status, "written")
        self.assertEqual(len(data["entries"]), 1)
        self.assertEqual(data["entries"][0]["confidence"], 0.99)
        self.assertIn("取代", data["entries"][0]["comment"])

    def test_conflict_lower_confidence_loses_overlap(self):
        data = ledger.empty_corrections()
        ledger.upsert_entry(data, _entry(confidence=0.99, comment="舊"))
        # 新條目含 2 個 occurrence，其中 1 個與既有衝突 → 只保留未衝突者
        status = ledger.upsert_entry(
            data,
            _entry(
                confidence=0.9,
                occurrences=[
                    {"chapter": 3, "text_index": 15, "segment_index": 17, "token": 5},
                    {"chapter": 4, "text_index": 0, "segment_index": 0, "token": 1},
                ],
            ),
        )
        self.assertEqual(status, "written")
        self.assertEqual(len(data["entries"]), 2)
        new_entry = data["entries"][1]
        self.assertEqual(
            new_entry["occurrences"],
            [{"chapter": 4, "text_index": 0, "segment_index": 0, "token": 1}],
        )

    def test_conflict_all_overlap_loses_dropped(self):
        data = ledger.empty_corrections()
        ledger.upsert_entry(data, _entry(confidence=0.99))
        status = ledger.upsert_entry(data, _entry(confidence=0.8))
        self.assertEqual(status, "dropped")
        self.assertEqual(len(data["entries"]), 1)
        self.assertEqual(data["revision"], 1)

    def test_same_target_different_kind_coexist(self):
        """v12 單檔合一：同 target 的 pos 與 ner 修正互不衝突。"""
        data = ledger.empty_corrections()
        ledger.upsert_entry(
            data,
            _entry(
                occurrences=[{"chapter": 1, "text_index": 0, "segment_index": 0, "token": 2}]
            ),
        )
        ledger.upsert_entry(
            data,
            _entry(
                kind="ner",
                to="ORGANIZATION",
                **{"from": "LOCATION"},
                occurrences=[{"chapter": 1, "text_index": 0, "segment_index": 0, "token": 2}],
            ),
        )
        self.assertEqual(len(data["entries"]), 2)
        self.assertEqual(data["revision"], 2)

    def test_same_target_different_occurrences_coexist(self):
        data = ledger.empty_corrections()
        ledger.upsert_entry(
            data,
            _entry(occurrences=[{"chapter": 1, "text_index": 0, "segment_index": 0, "token": 2}]),
        )
        ledger.upsert_entry(
            data,
            _entry(occurrences=[{"chapter": 2, "text_index": 0, "segment_index": 0, "token": 2}]),
        )
        self.assertEqual(len(data["entries"]), 2)
        self.assertEqual(data["revision"], 2)

    def test_upsert_drops_malformed_occurrences(self):
        data = ledger.empty_corrections()
        status = ledger.upsert_entry(data, _entry(occurrences=[{"chapter": "x"}]))
        self.assertEqual(status, "dropped")
        self.assertEqual(data["entries"], [])

    def test_upsert_drops_negative_occurrences(self):
        data = ledger.empty_corrections()
        status = ledger.upsert_entry(
            data,
            _entry(occurrences=[{"chapter": 3, "text_index": 0, "segment_index": 17, "token": -1}]),
        )
        self.assertEqual(status, "dropped")
        self.assertEqual(data["entries"], [])


class TestRefined(unittest.TestCase):
    def test_mark_and_is_refined(self):
        data = ledger.empty_corrections()
        self.assertFalse(ledger.is_refined(data, 3, ["pos"], source_digest="abc"))
        ledger.mark_refined(data, 3, ["pos"], source_digest="abc")
        self.assertTrue(ledger.is_refined(data, 3, ["pos"], source_digest="abc"))
        self.assertFalse(ledger.is_refined(data, 3, ["ner"], source_digest="abc"))
        self.assertFalse(ledger.is_refined(data, 3, ["pos", "ner"], source_digest="abc"))

    def test_mark_merges_kinds(self):
        data = ledger.empty_corrections()
        ledger.mark_refined(data, 3, ["pos"], source_digest="abc")
        ledger.mark_refined(data, 3, ["ner"], source_digest="abc")
        self.assertTrue(ledger.is_refined(data, 3, ["pos", "ner"], source_digest="abc"))
        record = data["refined"]["3"]
        self.assertEqual(record["kinds"], ["ner", "pos"])

    def test_mark_records_current_revision_and_digest(self):
        data = ledger.empty_corrections()
        ledger.upsert_entry(data, _entry())
        ledger.mark_refined(data, 3, ["pos"], source_digest="abc")
        self.assertEqual(data["refined"]["3"]["revision"], 1)
        self.assertEqual(data["refined"]["3"]["source_digest"], "abc")

    def test_is_refined_empty_kinds_false(self):
        data = ledger.empty_corrections()
        self.assertFalse(ledger.is_refined(data, 3, [], source_digest="abc"))

    def test_is_refined_requires_digest_match(self):
        """P1-2：refined[chapter] 綁 source_digest——源文變更（digest 變）→ 視為未 refined。"""
        data = ledger.empty_corrections()
        ledger.mark_refined(data, 3, ["pos"], source_digest="old-digest")
        self.assertTrue(ledger.is_refined(data, 3, ["pos"], source_digest="old-digest"))
        self.assertFalse(ledger.is_refined(data, 3, ["pos"], source_digest="new-digest"))

    def test_is_refined_old_record_without_digest_not_refined(self):
        """舊 record 缺 source_digest → 視為未 refined（自然重跑，不靜默跳過）。"""
        data = ledger.empty_corrections()
        data["refined"]["3"] = {"kinds": ["pos"], "revision": 1, "updated_at": "2026-08-12"}
        self.assertFalse(ledger.is_refined(data, 3, ["pos"], source_digest="abc"))


class TestLowConfidenceAndProjection(unittest.TestCase):
    def test_list_low_confidence(self):
        data = ledger.empty_corrections()
        ledger.upsert_entry(data, _entry(confidence=0.95))
        ledger.upsert_entry(data, _entry(target="橋", confidence=0.7))
        low = ledger.list_low_confidence(data, 0.9)
        self.assertEqual(len(low), 1)
        self.assertEqual(low[0]["target"], "橋")

    def test_projection_global_high_confidence_only(self):
        data = ledger.empty_corrections()
        ledger.upsert_entry(data, _entry())  # global, confidence 0.97
        ledger.upsert_entry(data, _entry(target="橋", scope="local", to="NR"))
        ledger.upsert_entry(data, _entry(target="低", confidence=0.5))
        projection = ledger.to_dict_tags_projection(data)
        self.assertEqual(projection, {"ペニス": "NR"})

    def test_projection_first_wins_on_target_collision(self):
        data = ledger.empty_corrections()
        ledger.upsert_entry(data, _entry(to="NR"))
        # 不同 occurrence 的同 target 條目共存 → 投影保留首見（確定性）
        ledger.upsert_entry(
            data,
            _entry(
                to="NN",
                occurrences=[{"chapter": 4, "text_index": 0, "segment_index": 0, "token": 1}],
            ),
        )
        projection = ledger.to_dict_tags_projection(data)
        self.assertEqual(projection, {"ペニス": "NR"})

    def test_projection_threshold_excludes_low_confidence(self):
        data = ledger.empty_corrections()
        ledger.upsert_entry(data, _entry(confidence=0.85, to="NR"))
        self.assertEqual(ledger.to_dict_tags_projection(data), {})
        self.assertEqual(
            ledger.to_dict_tags_projection(data, threshold=0.8),
            {"ペニス": "NR"},
        )

    def test_projection_ner_entry(self):
        data = ledger.empty_corrections()
        ledger.upsert_entry(
            data,
            _entry(kind="ner", target="架空公司", to="ORGANIZATION", **{"from": "LOCATION"}),
        )
        projection = ledger.to_dict_tags_projection(data)
        self.assertEqual(projection, {"架空公司": "ORGANIZATION"})


if __name__ == "__main__":
    unittest.main()
