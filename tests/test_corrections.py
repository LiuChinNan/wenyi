"""corrections.json 資料層（REDESIGN 契約，T05 2026-08-13）測試。

結構 B：頂層 ``{revision, refined, pos, ner_dict_tags}``——無 ``kind``、
無 ``schema_version``（主上裁示 B）。``pos`` = POS 修正條目（overlay
消費）；``ner_dict_tags`` = list-of-objects（on-disk SSOT，load 轉 HanLP
API 層 tuple dict 由 ``ner_dict_tags_for_hanlp`` 提供）。

覆盖：空 corrections / load/write roundtrip / load 嚴格校驗（P1-5）/
upsert_pos 衝突裁定（identity = target+scope+occurrence，高 confidence
勝）/ upsert_ner_dict_tag（同 tokens 同 tags → unchanged；同 tokens 不同
tags → conflict 保留既有）/ ner_dict_tags_for_hanlp 轉換 / revision 語意
（mutation +1、write 不 +1、mark_refined 不 +1）/ low_confidence 只掃
pos / legacy ``entries`` fail-fast + 遷移清單（P0-2）/ 身份正規化
（NFKC + casefold，P2-3）/ glossary.db 零耦合。
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from typing import Any

from trans_novel.nlp import ledger
from trans_novel.nlp.ledger import LEGACY_NER_MIGRATION_FILE


def _pos_entry(**overrides):
    """構造一條測試用 POS 條目（REDESIGN：無 kind、無 schema_version）。"""
    base = {
        "target": "ペニス",
        "to": "NR",
        "from": "NN",
        "occurrences": [{"chapter": 3, "text_index": 15, "segment_index": 17, "token": 5}],
        "scope": "global",
        "confidence": 0.97,
        "comment": "專名（器官）",
        "source": "prepare-nlp",
        "updated_at": "2026-08-13T10:00:00+08:00",
    }
    base.update(overrides)
    return base


class TestCorrectionsBasics(unittest.TestCase):
    def test_empty_corrections_shape(self):
        empty = ledger.empty_corrections()
        self.assertEqual(
            empty, {"revision": 0, "refined": {}, "pos": [], "ner_dict_tags": []}
        )
        # REDESIGN：無 kind、無 schema_version
        self.assertNotIn("kind", empty)
        self.assertNotIn("schema_version", empty)
        self.assertNotIn("entries", empty)

    def test_load_missing_returns_empty(self):
        with tempfile.TemporaryDirectory() as d:
            data = ledger.load_corrections(os.path.join(d, "corrections.json"))
        self.assertEqual(data, ledger.empty_corrections())

    def test_write_load_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "nlp", "corrections.json")
            data = ledger.empty_corrections()
            ledger.upsert_pos(data, _pos_entry())
            ledger.upsert_ner_dict_tag(
                data, ["前詞1", "前詞2", "秀一くん"], ["O", "O", "S-PERSON"]
            )
            ledger.write_corrections(path, data)
            loaded = ledger.load_corrections(path)
        self.assertEqual(loaded, data)
        self.assertEqual(loaded["revision"], 2)
        self.assertEqual(len(loaded["pos"]), 1)
        self.assertEqual(len(loaded["ner_dict_tags"]), 1)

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

    def test_load_rejects_non_object(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._path(d, ["oops"])
            with self.assertRaises(ValueError) as ctx:
                ledger.load_corrections(path)
            self.assertIn("invalid_corrections:not_object", str(ctx.exception))

    def test_load_rejects_non_int_revision(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._path(d, {"revision": "x", "refined": {}, "pos": [], "ner_dict_tags": []})
            with self.assertRaises(ValueError) as ctx:
                ledger.load_corrections(path)
            self.assertIn("invalid_corrections:revision", str(ctx.exception))

    def test_load_rejects_negative_revision(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._path(d, {"revision": -1, "refined": {}, "pos": [], "ner_dict_tags": []})
            with self.assertRaises(ValueError) as ctx:
                ledger.load_corrections(path)
            self.assertIn("invalid_corrections:revision", str(ctx.exception))

    def test_load_rejects_refined_not_dict(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._path(d, {"revision": 0, "refined": [], "pos": [], "ner_dict_tags": []})
            with self.assertRaises(ValueError) as ctx:
                ledger.load_corrections(path)
            self.assertIn("invalid_corrections:refined", str(ctx.exception))

    def test_load_rejects_pos_not_list(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._path(d, {"revision": 0, "refined": {}, "pos": {}, "ner_dict_tags": []})
            with self.assertRaises(ValueError) as ctx:
                ledger.load_corrections(path)
            self.assertIn("invalid_corrections:pos", str(ctx.exception))

    def test_load_rejects_pos_item_not_dict(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._path(d, {"revision": 0, "refined": {}, "pos": ["oops"], "ner_dict_tags": []})
            with self.assertRaises(ValueError) as ctx:
                ledger.load_corrections(path)
            self.assertIn("invalid_corrections:pos", str(ctx.exception))

    def test_load_rejects_pos_string_confidence(self):
        with tempfile.TemporaryDirectory() as d:
            entry = _pos_entry(confidence="0.99")
            path = self._path(d, {"revision": 0, "refined": {}, "pos": [entry], "ner_dict_tags": []})
            with self.assertRaises(ValueError) as ctx:
                ledger.load_corrections(path)
            self.assertIn("invalid_corrections:pos_confidence", str(ctx.exception))

    def test_load_rejects_pos_missing_occurrence_field(self):
        with tempfile.TemporaryDirectory() as d:
            entry = _pos_entry(occurrences=[{"chapter": 1, "text_index": 0, "segment_index": 2}])
            path = self._path(d, {"revision": 0, "refined": {}, "pos": [entry], "ner_dict_tags": []})
            with self.assertRaises(ValueError) as ctx:
                ledger.load_corrections(path)
            self.assertIn("invalid_corrections:pos_occurrence", str(ctx.exception))

    def test_load_rejects_pos_invalid_scope(self):
        with tempfile.TemporaryDirectory() as d:
            entry = _pos_entry(scope="book")
            path = self._path(d, {"revision": 0, "refined": {}, "pos": [entry], "ner_dict_tags": []})
            with self.assertRaises(ValueError) as ctx:
                ledger.load_corrections(path)
            self.assertIn("invalid_corrections:pos_scope", str(ctx.exception))

    def test_load_rejects_ner_dict_tags_not_list(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._path(d, {"revision": 0, "refined": {}, "pos": [], "ner_dict_tags": {}})
            with self.assertRaises(ValueError) as ctx:
                ledger.load_corrections(path)
            self.assertIn("invalid_corrections:ner_dict_tags", str(ctx.exception))

    def test_load_rejects_ner_tag_length_mismatch(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._path(
                d,
                {
                    "revision": 0,
                    "refined": {},
                    "pos": [],
                    "ner_dict_tags": [{"tokens": ["a", "b"], "tags": ["O"]}],
                },
            )
            with self.assertRaises(ValueError) as ctx:
                ledger.load_corrections(path)
            self.assertIn("invalid_ner_dict_tags:length_mismatch", str(ctx.exception))

    def test_load_rejects_ner_tag_empty_tokens(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._path(
                d,
                {
                    "revision": 0,
                    "refined": {},
                    "pos": [],
                    "ner_dict_tags": [{"tokens": [], "tags": []}],
                },
            )
            with self.assertRaises(ValueError) as ctx:
                ledger.load_corrections(path)
            self.assertIn("invalid_ner_dict_tags:empty_tokens", str(ctx.exception))

    def test_load_rejects_missing_fields_no_setdefault(self):
        """舊 setdefault 寬容路徑移除：缺欄位的已存在檔視為損壞，不靜默補值。"""
        with tempfile.TemporaryDirectory() as d:
            path = self._path(d, {"revision": 0})
            with self.assertRaises(ValueError):
                ledger.load_corrections(path)

    def test_load_rejects_legacy_or_extra_top_level_keys(self):
        """on-disk shape 固定，不能混入已移除的 kind/schema_version。"""
        with tempfile.TemporaryDirectory() as d:
            path = self._path(
                d,
                {
                    "revision": 0,
                    "refined": {},
                    "pos": [],
                    "ner_dict_tags": [],
                    "schema_version": 1,
                },
            )
            with self.assertRaises(ValueError) as ctx:
                ledger.load_corrections(path)
            self.assertIn("invalid_corrections:keys", str(ctx.exception))


class TestLegacyMigration(unittest.TestCase):
    """P0-2：舊 v12 ``entries``（帶 kind）fail-fast + 落遷移清單，不自動猜 N-gram。"""

    def _legacy_path(self, d):
        path = os.path.join(d, "nlp", "corrections.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "schema_version": 1,
                    "revision": 7,
                    "refined": {},
                    "entries": [
                        {
                            "kind": "ner",
                            "target": "東京大学",
                            "to": "ORGANIZATION",
                            "from": "LOCATION",
                            "occurrences": [
                                {"chapter": 3, "text_index": 4, "segment_index": 4, "token": 1}
                            ],
                            "scope": "local",
                            "confidence": 0.88,
                            "comment": "機構名",
                            "source": "review-nlp",
                            "updated_at": "2026-08-12T10:00:00+08:00",
                        }
                    ],
                },
                f,
                ensure_ascii=False,
            )
        return path

    def test_legacy_entries_fail_fast(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._legacy_path(d)
            with self.assertRaises(ValueError) as ctx:
                ledger.load_corrections(path)
            self.assertIn(
                "invalid_corrections:legacy_entries_requires_manual_migration",
                str(ctx.exception),
            )

    def test_legacy_entries_writes_migration_list(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._legacy_path(d)
            with self.assertRaises(ValueError):
                ledger.load_corrections(path)
            migration_path = os.path.join(
                os.path.dirname(path), LEGACY_NER_MIGRATION_FILE
            )
            self.assertTrue(os.path.isfile(migration_path))
            with open(migration_path, "r", encoding="utf-8") as f:
                migration = json.load(f)
            self.assertEqual(len(migration["entries"]), 1)
            entry = migration["entries"][0]
            self.assertEqual(entry["kind"], "ner")
            self.assertEqual(entry["target"], "東京大学")
            self.assertEqual(entry["to"], "ORGANIZATION")
            # 出處欄位完整保留（T06 依此重建 N-gram）
            self.assertEqual(
                entry["occurrences"][0],
                {"chapter": 3, "text_index": 4, "segment_index": 4, "token": 1},
            )


class TestUpsertPos(unittest.TestCase):
    def test_upsert_increments_revision_and_appends(self):
        data = ledger.empty_corrections()
        self.assertEqual(ledger.upsert_pos(data, _pos_entry()), "written")
        self.assertEqual(
            ledger.upsert_pos(data, _pos_entry(target="クリトリス")), "written"
        )
        self.assertEqual(data["revision"], 2)
        self.assertEqual(len(data["pos"]), 2)

    def test_entry_has_no_kind(self):
        data = ledger.empty_corrections()
        ledger.upsert_pos(data, _pos_entry())
        self.assertNotIn("kind", data["pos"][0])
        self.assertNotIn("applied", data["pos"][0])

    def test_conflict_higher_confidence_wins(self):
        data = ledger.empty_corrections()
        ledger.upsert_pos(data, _pos_entry(confidence=0.95, comment="舊"))
        status = ledger.upsert_pos(data, _pos_entry(confidence=0.99, comment="新"))
        self.assertEqual(status, "written")
        self.assertEqual(len(data["pos"]), 1)
        self.assertEqual(data["pos"][0]["confidence"], 0.99)
        self.assertIn("取代", data["pos"][0]["comment"])

    def test_conflict_lower_confidence_loses_overlap(self):
        data = ledger.empty_corrections()
        ledger.upsert_pos(data, _pos_entry(confidence=0.99, comment="舊"))
        # 新條目含 2 個 occurrence，其中 1 個與既有衝突 → 只保留未衝突者
        status = ledger.upsert_pos(
            data,
            _pos_entry(
                confidence=0.9,
                occurrences=[
                    {"chapter": 3, "text_index": 15, "segment_index": 17, "token": 5},
                    {"chapter": 4, "text_index": 0, "segment_index": 0, "token": 1},
                ],
            ),
        )
        self.assertEqual(status, "written")
        self.assertEqual(len(data["pos"]), 2)
        new_entry = data["pos"][1]
        self.assertEqual(
            new_entry["occurrences"],
            [{"chapter": 4, "text_index": 0, "segment_index": 0, "token": 1}],
        )

    def test_conflict_all_overlap_loses_dropped(self):
        data = ledger.empty_corrections()
        ledger.upsert_pos(data, _pos_entry(confidence=0.99))
        status = ledger.upsert_pos(data, _pos_entry(confidence=0.8))
        self.assertEqual(status, "dropped")
        self.assertEqual(len(data["pos"]), 1)
        self.assertEqual(data["revision"], 1)

    def test_same_target_different_scope_coexist(self):
        """global 與 local 同 target 各自保留（REDESIGN 語意不變）。"""
        data = ledger.empty_corrections()
        ledger.upsert_pos(
            data,
            _pos_entry(
                occurrences=[{"chapter": 1, "text_index": 0, "segment_index": 0, "token": 2}]
            ),
        )
        ledger.upsert_pos(
            data,
            _pos_entry(
                scope="local",
                occurrences=[{"chapter": 1, "text_index": 0, "segment_index": 0, "token": 2}],
            ),
        )
        self.assertEqual(len(data["pos"]), 2)
        self.assertEqual(data["revision"], 2)

    def test_same_target_different_occurrences_coexist(self):
        data = ledger.empty_corrections()
        ledger.upsert_pos(
            data,
            _pos_entry(occurrences=[{"chapter": 1, "text_index": 0, "segment_index": 0, "token": 2}]),
        )
        ledger.upsert_pos(
            data,
            _pos_entry(occurrences=[{"chapter": 2, "text_index": 0, "segment_index": 0, "token": 2}]),
        )
        self.assertEqual(len(data["pos"]), 2)
        self.assertEqual(data["revision"], 2)

    def test_upsert_drops_malformed_occurrences(self):
        data = ledger.empty_corrections()
        status = ledger.upsert_pos(data, _pos_entry(occurrences=[{"chapter": "x"}]))
        self.assertEqual(status, "dropped")
        self.assertEqual(data["pos"], [])

    def test_upsert_rejects_missing_from(self):
        """P1-1：pos from 必填（from-match 防錯位，Oracle #3）。"""
        data = ledger.empty_corrections()
        entry = _pos_entry()
        entry.pop("from")
        with self.assertRaises(ValueError) as ctx:
            ledger.upsert_pos(data, entry)
        self.assertIn("invalid_pos_entry:from", str(ctx.exception))

    def test_normalized_identity_conflict(self):
        """P2-3：conflict lookup 用 NFKC + casefold——全形/半形視為同 target。"""
        data = ledger.empty_corrections()
        ledger.upsert_pos(data, _pos_entry(target="ペニス", confidence=0.95, comment="舊"))
        # 全形版本「ﾍﾟﾆｽ」NFKC 後 == ペニス？半形片假名 → 全形 → 同 identity
        status = ledger.upsert_pos(
            data, _pos_entry(target="ﾍﾟﾆｽ", confidence=0.99, comment="新")
        )
        self.assertEqual(status, "written")
        self.assertEqual(len(data["pos"]), 1)
        # raw target 保留（新條目原文），不是正規化後的
        self.assertEqual(data["pos"][0]["target"], "ﾍﾟﾆｽ")
        self.assertIn("取代", data["pos"][0]["comment"])


class TestUpsertNerDictTag(unittest.TestCase):
    def test_new_tag_written(self):
        data = ledger.empty_corrections()
        status = ledger.upsert_ner_dict_tag(
            data, ["前詞1", "前詞2", "秀一くん"], ["O", "O", "S-PERSON"]
        )
        self.assertEqual(status, "written")
        self.assertEqual(data["revision"], 1)
        self.assertEqual(
            data["ner_dict_tags"],
            [{"tokens": ["前詞1", "前詞2", "秀一くん"], "tags": ["O", "O", "S-PERSON"]}],
        )

    def test_same_tokens_same_tags_unchanged(self):
        data = ledger.empty_corrections()
        ledger.upsert_ner_dict_tag(data, ["秀一くん"], ["S-PERSON"])
        self.assertEqual(data["revision"], 1)
        status = ledger.upsert_ner_dict_tag(data, ["秀一くん"], ["S-PERSON"])
        self.assertEqual(status, "unchanged")
        self.assertEqual(data["revision"], 1)  # 不 +1
        self.assertEqual(len(data["ner_dict_tags"]), 1)

    def test_same_tokens_diff_tags_conflict_keeps_existing(self):
        data = ledger.empty_corrections()
        ledger.upsert_ner_dict_tag(data, ["秀一くん"], ["S-PERSON"])
        status = ledger.upsert_ner_dict_tag(data, ["秀一くん"], ["S-LOCATION"])
        self.assertEqual(status, "conflict")
        self.assertEqual(data["revision"], 1)  # 不 +1
        # 保留既有
        self.assertEqual(
            data["ner_dict_tags"],
            [{"tokens": ["秀一くん"], "tags": ["S-PERSON"]}],
        )

    def test_empty_tokens_rejected(self):
        data = ledger.empty_corrections()
        with self.assertRaises(ValueError) as ctx:
            ledger.upsert_ner_dict_tag(data, [], [])
        self.assertIn("invalid_ner_dict_tags:empty_tokens", str(ctx.exception))

    def test_length_mismatch_rejected(self):
        data = ledger.empty_corrections()
        with self.assertRaises(ValueError) as ctx:
            ledger.upsert_ner_dict_tag(data, ["a", "b"], ["O"])
        self.assertIn("invalid_ner_dict_tags:length_mismatch", str(ctx.exception))


class TestNerDictTagsForHanlp(unittest.TestCase):
    def test_list_to_tuple_dict(self):
        corrections = {
            "revision": 1,
            "refined": {},
            "pos": [],
            "ner_dict_tags": [
                {"tokens": ["名字", "叫", "金华"], "tags": ["O", "O", "S-PERSON"]}
            ],
        }
        self.assertEqual(
            ledger.ner_dict_tags_for_hanlp(corrections),
            {("名字", "叫", "金华"): ("O", "O", "S-PERSON")},
        )

    def test_empty_corrections_returns_empty(self):
        self.assertEqual(ledger.ner_dict_tags_for_hanlp(ledger.empty_corrections()), {})

    def test_length_mismatch_raises(self):
        corrections = {
            "revision": 1,
            "refined": {},
            "pos": [],
            "ner_dict_tags": [{"tokens": ["a", "b"], "tags": ["O"]}],
        }
        with self.assertRaises(ValueError) as ctx:
            ledger.ner_dict_tags_for_hanlp(corrections)
        self.assertIn("invalid_ner_dict_tags:length_mismatch", str(ctx.exception))


class TestRevisionSemantics(unittest.TestCase):
    def test_write_rejects_non_on_disk_shape(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError) as ctx:
                ledger.write_corrections(
                    os.path.join(d, "corrections.json"),
                    {"revision": 0, "refined": {}, "pos": [], "ner_dict_tags": [], "kind": "pos"},
                )
            self.assertIn("invalid_corrections:keys", str(ctx.exception))

    def test_write_does_not_bump_revision(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "corrections.json")
            data = ledger.empty_corrections()
            ledger.upsert_pos(data, _pos_entry())
            self.assertEqual(data["revision"], 1)
            ledger.write_corrections(path, data)
            loaded = ledger.load_corrections(path)
            self.assertEqual(loaded["revision"], 1)
            ledger.write_corrections(path, loaded)
            self.assertEqual(ledger.load_corrections(path)["revision"], 1)

    def test_mark_refined_does_not_bump_revision(self):
        data = ledger.empty_corrections()
        ledger.mark_refined(data, 3, ["pos"], source_digest="abc")
        self.assertEqual(data["revision"], 0)

    def test_operation_sequence_revision(self):
        data = ledger.empty_corrections()
        ledger.upsert_pos(data, _pos_entry())  # +1
        ledger.upsert_ner_dict_tag(data, ["秀一くん"], ["S-PERSON"])  # +1
        ledger.mark_refined(data, 3, ["pos"], source_digest="abc")  # 不 +1
        self.assertEqual(data["revision"], 2)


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
        ledger.upsert_pos(data, _pos_entry())
        ledger.mark_refined(data, 3, ["pos"], source_digest="abc")
        self.assertEqual(data["refined"]["3"]["revision"], 1)
        self.assertEqual(data["refined"]["3"]["source_digest"], "abc")
        self.assertIn("updated_at", data["refined"]["3"])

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
        data["refined"]["3"] = {"kinds": ["pos"], "revision": 1, "updated_at": "2026-08-13"}
        self.assertFalse(ledger.is_refined(data, 3, ["pos"], source_digest="abc"))


class TestLowConfidence(unittest.TestCase):
    def test_low_confidence_scans_pos_only(self):
        data = ledger.empty_corrections()
        ledger.upsert_pos(data, _pos_entry(confidence=0.95))
        ledger.upsert_pos(data, _pos_entry(target="橋", confidence=0.7))
        ledger.upsert_ner_dict_tag(data, ["秀一くん"], ["S-PERSON"])
        low = ledger.list_low_confidence(data, 0.9)
        self.assertEqual(len(low), 1)
        self.assertEqual(low[0]["target"], "橋")
        # NER dict_tags 無 confidence 語意 → 不在此列

    def test_list_low_confidence_returns_pos_entries(self):
        data = ledger.empty_corrections()
        ledger.upsert_pos(data, _pos_entry(target="橋", confidence=0.7))
        self.assertEqual(ledger.list_low_confidence(data, 0.9), [data["pos"][0]])


class TestRunLockCallerOwned(unittest.TestCase):
    """P2-2：caller owns ``RunStore.lock()``——兩個 writer 經同一 lock 串行化。

    ledger 不自行猜 lock path（原子 replace 不保證 read-modify-write 不
    遺失更新）；呼叫方在 load→mutate→write 外層持 lock 即無 lost update。
    """

    def test_two_writers_same_lock_no_lost_update(self):
        from trans_novel.pipeline.runstore import RunStore

        with tempfile.TemporaryDirectory() as d:
            store = RunStore(os.path.join(d, "state"))
            path = os.path.join(store.run_dir, "nlp", "corrections.json")
            # 兩個 writer 各自 load→mutate→write，全程持同一 lock
            for target, conf in (("ペニス", 0.97), ("橋", 0.92)):
                with store.lock():
                    corrections = ledger.load_corrections(path)
                    ledger.upsert_pos(
                        corrections,
                        _pos_entry(target=target, confidence=conf),
                    )
                    ledger.write_corrections(path, corrections)
            loaded = ledger.load_corrections(path)
            self.assertEqual(len(loaded["pos"]), 2)
            self.assertEqual(loaded["revision"], 2)  # 兩次 mutation 都 +1


class TestResolveNerDictState(unittest.TestCase):
    """T06 純函數 resolve_ner_dict_state（merge + identity）測試。

    用 tempfile.TemporaryDirectory 建 on-disk 手動白名單檔（與本檔其他
    測試同風格）；corrections 直接傳入 dict（純函數無 store 依賴）。
    """

    @staticmethod
    def _write_manual(d, payload):
        """在臨時目錄寫入手動白名單檔，回傳路徑。"""
        path = os.path.join(d, "ner_dict_tags.manual.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        return path

    def _corrections(self, items):
        """構造 on-disk shape corrections dict（僅 ner_dict_tags 相關欄位）。"""
        return {"revision": 0, "refined": {}, "pos": [], "ner_dict_tags": items}

    def test_empty_corrections_no_manual_returns_empty(self):
        """空 corrections + 無手動檔 → ({}, "")（byte 相同、向後相容）。"""
        with tempfile.TemporaryDirectory() as d:
            tags, identity = ledger.resolve_ner_dict_state(
                self._corrections([]), os.path.join(d, "ner_dict_tags.manual.json")
            )
        self.assertEqual(tags, {})
        self.assertEqual(identity, "")

    def test_manual_over_generated_conflict_manual_wins(self):
        """同 token tuple 在 corrections 與手動檔皆有 → 手動值勝出。"""
        with tempfile.TemporaryDirectory() as d:
            corrections = self._corrections([{"tokens": ["秀一くん"], "tags": ["S-PERSON"]}])
            manual_path = self._write_manual(d, [{"tokens": ["秀一くん"], "tags": ["S-LOCATION"]}])
            tags, _ = ledger.resolve_ner_dict_state(corrections, manual_path)
        self.assertEqual(tags, {("秀一くん",): ("S-LOCATION",)})

    def test_identity_stable_same_input_same_identity(self):
        """同輸入 → 同 identity（canonical sort + sha256，確定性）。"""
        corrections = self._corrections(
            [{"tokens": ["前詞1", "前詞2", "秀一くん"], "tags": ["O", "O", "S-PERSON"]}]
        )
        first = ledger.resolve_ner_dict_state(corrections)
        second = ledger.resolve_ner_dict_state(corrections)
        self.assertEqual(first[0], second[0])
        self.assertEqual(first[1], second[1])
        self.assertNotEqual(first[1], "")

    def test_malformed_manual_json_raises(self):
        """手動檔 malformed JSON → ValueError invalid_ner_dict_tags_manual:malformed_json。"""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "ner_dict_tags.manual.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write("not json {")
            with self.assertRaises(ValueError) as ctx:
                ledger.resolve_ner_dict_state(self._corrections([]), path)
            self.assertIn("invalid_ner_dict_tags_manual:malformed_json", str(ctx.exception))

    def test_manual_not_list_raises(self):
        """手動檔載入後非 list → ValueError invalid_ner_dict_tags_manual:not_list。"""
        with tempfile.TemporaryDirectory() as d:
            manual_path = self._write_manual(d, {"tokens": ["秀一くん"]})
            with self.assertRaises(ValueError) as ctx:
                ledger.resolve_ner_dict_state(self._corrections([]), manual_path)
            self.assertIn("invalid_ner_dict_tags_manual:not_list", str(ctx.exception))

    def test_manual_path_none_skips_manual(self):
        """manual_path=None（缺省）→ 不讀手動檔，僅 corrections。"""
        corrections = self._corrections([{"tokens": ["秀一くん"], "tags": ["S-PERSON"]}])
        tags, identity = ledger.resolve_ner_dict_state(corrections)
        self.assertEqual(tags, {("秀一くん",): ("S-PERSON",)})
        self.assertNotEqual(identity, "")


class TestManualNerDictTags(unittest.TestCase):
    """``load_manual_ner_dict_tags`` / ``write_manual_ner_dict_tags``（ora-1 二輪 P1-b）。

    fix-nlp 寫入手動白名單前即時驗證——畸形條目（``[{}]``）立即明確錯誤，
    不延遲到 T06 注入（``resolve_ner_dict_state``）才炸。
    """

    @staticmethod
    def _path(d):
        return os.path.join(d, "ner_dict_tags.manual.json")

    def test_load_missing_returns_empty(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(ledger.load_manual_ner_dict_tags(self._path(d)), [])

    def test_load_valid_items_normalized(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._path(d)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(
                    [{"tokens": ["美佳", "は"], "tags": ["S-PERSON", "O"], "extra": "x"}],
                    f,
                    ensure_ascii=False,
                )
            out = ledger.load_manual_ner_dict_tags(path)
        self.assertEqual(out, [{"tokens": ["美佳", "は"], "tags": ["S-PERSON", "O"]}])

    def test_load_malformed_json_raises(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._path(d)
            with open(path, "w", encoding="utf-8") as f:
                f.write("not json {")
            with self.assertRaises(ValueError) as ctx:
                ledger.load_manual_ner_dict_tags(path)
            self.assertIn("手動白名單無法解析", str(ctx.exception))

    def test_load_not_list_raises(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._path(d)
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"tokens": ["美佳"]}, f)
            with self.assertRaises(ValueError) as ctx:
                ledger.load_manual_ner_dict_tags(path)
            self.assertIn("手動白名單需為 list", str(ctx.exception))

    def test_load_empty_object_item_raises(self):
        """ora-1 案例：manual 檔含 ``[{}]`` → 明確錯誤（非靜默寫回）。"""
        with tempfile.TemporaryDirectory() as d:
            path = self._path(d)
            with open(path, "w", encoding="utf-8") as f:
                json.dump([{}], f)
            with self.assertRaises(ValueError) as ctx:
                ledger.load_manual_ner_dict_tags(path)
            self.assertIn("手動白名單條目無效", str(ctx.exception))

    def test_write_then_load_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._path(d)
            entries = [{"tokens": ["美佳", "は"], "tags": ["S-PERSON", "O"]}]
            ledger.write_manual_ner_dict_tags(path, entries)
            self.assertEqual(ledger.load_manual_ner_dict_tags(path), entries)

    def test_write_invalid_item_raises(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._path(d)
            with self.assertRaises(ValueError) as ctx:
                ledger.write_manual_ner_dict_tags(path, [{}])
            self.assertIn("invalid_ner_dict_tags", str(ctx.exception))
            self.assertFalse(os.path.isfile(path))


class TestManualDictsA2NerShape(unittest.TestCase):
    """A2（2026-08-16）：manual ner 條目擴充 surface/label/occurrences。

    reviewed SSOT = manual dict occurrences（主上裁示 A）；nlp.json 形狀
    不改（consumer 讀取時比對，不寫回）。``_validate_manual_dicts_shape``
    對新欄位逐條驗證；畸形立即明確錯誤（不延遲到注入才炸）。
    """

    def _write_manual(self, d, data):
        path = os.path.join(d, "nlp_dict.manual.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        return path

    def test_load_with_a2_fields_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._write_manual(
                d,
                {
                    "ner": [
                        {
                            "tokens": ["羽根", "田"],
                            "tags": ["B-PERSON:FEMALE", "E-PERSON:FEMALE"],
                            "surface": "羽根田",
                            "label": "PERSON:FEMALE",
                            "occurrences": [
                                {"chapter": 4, "segment": 199, "occurrence": 1},
                                {"chapter": 4, "segment": 335, "occurrence": 1},
                            ],
                        }
                    ],
                    "tok": [],
                    "pos": [],
                },
            )
            manual = ledger.load_manual_dicts(path)
        self.assertEqual(len(manual["ner"]), 1)
        entry = manual["ner"][0]
        self.assertEqual(entry["surface"], "羽根田")
        self.assertEqual(entry["label"], "PERSON:FEMALE")
        self.assertEqual(entry["occurrences"][0], {"chapter": 4, "segment": 199, "occurrence": 1})

    def test_write_keeps_a2_fields(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "nlp_dict.manual.json")
            data = {
                "ner": [
                    {
                        "tokens": ["……羽根田"],
                        "tags": ["S-BODY"],
                        "surface": "羽根田",
                        "label": "BODY",
                        "occurrences": [{"chapter": 4, "segment": 342, "occurrence": 1}],
                    }
                ],
                "tok": [],
                "pos": [],
            }
            ledger.write_manual_dicts(path, data)
            loaded = ledger.load_manual_dicts(path)
        self.assertEqual(loaded["ner"][0]["label"], "BODY")

    def test_old_shape_without_a2_fields_still_valid(self):
        """舊條目（僅 tokens/tags）仍可載入（向後相容；無 surface → 非 reviewed）。"""
        with tempfile.TemporaryDirectory() as d:
            path = self._write_manual(
                d, {"ner": [{"tokens": ["美佳", "は"], "tags": ["S-PERSON", "O"]}], "tok": [], "pos": []}
            )
            manual = ledger.load_manual_dicts(path)
        self.assertEqual(manual["ner"][0]["tokens"], ["美佳", "は"])

    def test_invalid_surface_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._write_manual(
                d,
                {"ner": [{"tokens": ["羽根"], "tags": ["S-PERSON"], "surface": ""}], "tok": [], "pos": []},
            )
            with self.assertRaises(ValueError) as ctx:
                ledger.load_manual_dicts(path)
            self.assertIn("invalid_manual_dicts:ner_surface", str(ctx.exception))

    def test_invalid_occurrence_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._write_manual(
                d,
                {
                    "ner": [
                        {
                            "tokens": ["羽根"],
                            "tags": ["S-PERSON"],
                            "surface": "羽根",
                            "occurrences": [{"chapter": 0, "segment": 0, "occurrence": 0}],
                        }
                    ],
                    "tok": [],
                    "pos": [],
                },
            )
            with self.assertRaises(ValueError) as ctx:
                ledger.load_manual_dicts(path)
            self.assertIn("invalid_manual_dicts:ner_occurrence", str(ctx.exception))

    def test_partial_a2_metadata_rejected(self):
        """A2 reviewed SSOT 需 surface/label/occurrences 同時存在。"""
        with tempfile.TemporaryDirectory() as d:
            path = self._write_manual(
                d,
                {
                    "ner": [
                        {
                            "tokens": ["羽根", "田"],
                            "tags": ["B-PERSON", "E-PERSON"],
                            "surface": "羽根田",
                        }
                    ],
                    "tok": [],
                    "pos": [],
                },
            )
            with self.assertRaises(ValueError) as ctx:
                ledger.load_manual_dicts(path)
            self.assertIn("ner_a2_fields_incomplete", str(ctx.exception))

    def test_empty_occurrences_not_reviewed(self):
        """occurrences 是 reviewed SSOT；空清單不可形成 reviewed 條目。"""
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
                            "occurrences": [],
                        }
                    ],
                    "tok": [],
                    "pos": [],
                },
            )
            with self.assertRaises(ValueError) as ctx:
                ledger.load_manual_dicts(path)
            self.assertIn("invalid_manual_dicts:ner_occurrences", str(ctx.exception))

    def test_duplicate_occurrence_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._write_manual(
                d,
                {
                    "ner": [
                        {
                            "tokens": ["羽根"],
                            "tags": ["S-PERSON"],
                            "surface": "羽根",
                            "occurrences": [
                                {"chapter": 0, "segment": 0, "occurrence": 1},
                                {"chapter": 0, "segment": 0, "occurrence": 1},
                            ],
                        }
                    ],
                    "tok": [],
                    "pos": [],
                },
            )
            with self.assertRaises(ValueError) as ctx:
                ledger.load_manual_dicts(path)
            self.assertIn("ner_occurrence_dup", str(ctx.exception))


class TestReviewedSurfacesAndSplit(unittest.TestCase):
    """A2 reviewed 判定工具（reviewed SSOT = manual dict occurrences）。"""

    def _entries(self):
        return [
            {
                "tokens": ["羽根", "田"],
                "tags": ["B-PERSON:FEMALE", "E-PERSON:FEMALE"],
                "surface": "羽根田",
                "label": "PERSON:FEMALE",
                "occurrences": [{"chapter": 4, "segment": 199, "occurrence": 1}],
            }
        ]

    def test_reviewed_surfaces(self):
        self.assertEqual(ledger.reviewed_surfaces(self._entries()), {"羽根田"})
        # 無 surface 的舊條目不計入 reviewed
        self.assertEqual(ledger.reviewed_surfaces([{"tokens": ["美佳"], "tags": ["S-PERSON"]}]), set())

    def test_split_lexical_evidence_four_groups(self):
        lexical = {
            "entities": [
                {"surface": "羽根田", "label": "PERSON", "occurrence_count": 140},
                {"surface": "秀一", "label": "PERSON", "occurrence_count": 5},
            ],
            "nouns": [
                {"surface": "羽根田", "occurrence_count": 140},
                {"surface": "おっぱい", "occurrence_count": 23},
            ],
        }
        out = ledger.split_lexical_evidence(lexical, self._entries())
        self.assertEqual(
            [e["surface"] for e in out["entities_reviewed"]],
            ["羽根田"],
        )
        self.assertEqual(
            [e["surface"] for e in out["entities_noreview"]],
            ["秀一"],
        )
        self.assertEqual(
            [n["surface"] for n in out["nouns_reviewed"]],
            ["羽根田"],
        )
        self.assertEqual(
            [n["surface"] for n in out["nouns_noreview"]],
            ["おっぱい"],
        )

    def test_split_empty_lexical(self):
        out = ledger.split_lexical_evidence({"nouns": [], "entities": []}, self._entries())
        self.assertEqual(out["entities_reviewed"], [])
        self.assertEqual(out["nouns_noreview"], [])

    def test_aggregate_lexical_evidence_four_groups(self):
        """aggregate_lexical_evidence：跨章聚合 + 同 surface 去重 + 四組拆分。"""
        lexical_list = [
            {
                "entities": [
                    {"surface": "羽根田", "label": "PERSON", "occurrence_count": 140},
                    {"surface": "秀一", "label": "PERSON", "occurrence_count": 5},
                ],
                "nouns": [
                    {"surface": "羽根田", "occurrence_count": 140},
                    {"surface": "おっぱい", "occurrence_count": 23},
                ],
            },
            {
                "entities": [
                    {"surface": "羽根田", "label": "PERSON", "occurrence_count": 30},
                    {"surface": "美佳", "label": "PERSON", "occurrence_count": 2},
                ],
                "nouns": [
                    {"surface": "羽根田", "occurrence_count": 30},
                ],
            },
        ]
        out = ledger.aggregate_lexical_evidence(lexical_list, self._entries())
        # 跨章同 surface 去重（保留首見）
        self.assertEqual(
            [e["surface"] for e in out["entities_reviewed"]],
            ["羽根田"],
        )
        self.assertEqual(
            [e["surface"] for e in out["entities_noreview"]],
            ["秀一", "美佳"],
        )
        self.assertEqual(
            [n["surface"] for n in out["nouns_reviewed"]],
            ["羽根田"],
        )
        self.assertEqual(
            [n["surface"] for n in out["nouns_noreview"]],
            ["おっぱい"],
        )

    def test_aggregate_lexical_evidence_old_two_group_backward_compat(self):
        """舊兩組形狀（entities/nouns）向後相容：無 manual dict → 全列 noreview。"""
        lexical_list = [
            {
                "entities": [{"surface": "羽根田", "label": "PERSON", "occurrence_count": 4}],
                "nouns": [{"surface": "おっぱい", "occurrence_count": 2}],
            }
        ]
        out = ledger.aggregate_lexical_evidence(lexical_list, [])
        self.assertEqual([e["surface"] for e in out["entities_noreview"]], ["羽根田"])
        self.assertEqual([n["surface"] for n in out["nouns_noreview"]], ["おっぱい"])
        self.assertEqual(out["entities_reviewed"], [])
        self.assertEqual(out["nouns_reviewed"], [])

    def test_aggregate_lexical_evidence_skips_invalid_items(self):
        """非 dict / 缺 surface item 跳過；非 dict lexical 章跳過。"""
        lexical_list: list[Any] = [
            "not-a-dict",
            {"entities": [None, {"surface": ""}, {"surface": "秀一", "label": "PERSON"}]},
            {"nouns": [{"surface": "おっぱい"}]},
        ]
        out = ledger.aggregate_lexical_evidence(lexical_list, [])
        self.assertEqual([e["surface"] for e in out["entities_noreview"]], ["秀一"])
        self.assertEqual([n["surface"] for n in out["nouns_noreview"]], ["おっぱい"])


class TestGlossaryZeroCoupling(unittest.TestCase):
    def test_module_does_not_import_glossary_store(self):
        import inspect

        # 只檢查 ledger 自己的 import 陳述（module 全量 sys.modules 會被
        # 其他測試的 glossary 載入污染）
        source = inspect.getsource(ledger)
        import_lines = [
            line for line in source.splitlines() if line.strip().startswith(("import ", "from "))
        ]
        for line in import_lines:
            self.assertNotIn("glossary", line)
            self.assertNotIn(".store", line)


if __name__ == "__main__":
    unittest.main()
