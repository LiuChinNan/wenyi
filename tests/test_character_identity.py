"""character_identity 純函數測試（task 09-16-analysis-json-ssot Phase 1）。

覆蓋：
- normalize_character_aliases：self-alias 排除（R4）、空串、重複、控制字元。
- load_character_index / find_character_master：由 analysis 建索引與查 master。
- upsert_character_master / attach_character_alias：nlp-fix 寫入 analysis（R3）。
- merge_character_identity：逐章證據欄位級合併，不丟失已知值、不因長度丟棄（R9）。
- migrate_canonical_characters：舊 canonical.json 遷移進 analysis（R7）。
"""

from __future__ import annotations

import unittest

from trans_novel.pipeline.character_identity import (
    attach_character_alias,
    find_character_master,
    load_character_index,
    merge_character_identity,
    migrate_canonical_characters,
    normalize_character_aliases,
    upsert_character_master,
)


def _analysis(*records: dict) -> dict:
    """建構 analysis dict（characters 為記錄清單）。"""
    return {"characters": list(records)}


class TestNormalizeAliases(unittest.TestCase):
    """R4 — self-alias 排除 / 空串 / 重複 / 控制字元。"""

    def test_excludes_self_alias(self) -> None:
        record = {"source": "大海渡幸代", "aliases": ["大海渡幸代", "大海渡女史", "幸代"]}
        normalize_character_aliases(record)
        self.assertEqual(record["aliases"], ["大海渡女史", "幸代"])
        self.assertNotIn("大海渡幸代", record["aliases"])

    def test_excludes_empty_and_duplicates(self) -> None:
        record = {"source": "A", "aliases": ["A", "", "X", "X", " "]}
        normalize_character_aliases(record)
        self.assertEqual(record["aliases"], ["X"])

    def test_excludes_control_chars(self) -> None:
        record = {"source": "A", "aliases": ["X", "Y", "Z"]}
        normalize_character_aliases(record)
        self.assertEqual(record["aliases"], ["X", "Y", "Z"])

    def test_missing_aliases_becomes_empty_list(self) -> None:
        record = {"source": "A"}
        normalize_character_aliases(record)
        self.assertEqual(record["aliases"], [])


class TestIndexAndMasterLookup(unittest.TestCase):
    """load_character_index / find_character_master。"""

    def test_index_maps_source_to_record(self) -> None:
        analysis = _analysis(
            {"source": "波多江秀一", "aliases": ["波多江", "俺", "秀一"]},
            {"source": "与野", "aliases": ["与野莉々子"]},
        )
        index = load_character_index(analysis)
        self.assertEqual(set(index), {"波多江秀一", "与野"})
        self.assertEqual(index["波多江秀一"]["aliases"], ["波多江", "俺", "秀一"])

    def test_find_master_by_master_name(self) -> None:
        analysis = _analysis({"source": "波多江秀一", "aliases": ["波多江"]})
        self.assertEqual(find_character_master(analysis, "波多江秀一"), "波多江秀一")

    def test_find_master_by_alias(self) -> None:
        analysis = _analysis({"source": "波多江秀一", "aliases": ["波多江", "秀一"]})
        self.assertEqual(find_character_master(analysis, "波多江"), "波多江秀一")
        self.assertEqual(find_character_master(analysis, "秀一"), "波多江秀一")

    def test_find_master_unknown_returns_none(self) -> None:
        analysis = _analysis({"source": "A", "aliases": ["X"]})
        self.assertIsNone(find_character_master(analysis, "Z"))
        self.assertIsNone(find_character_master(None, "A"))


class TestUpsertMaster(unittest.TestCase):
    """upsert_character_master — nlp-fix --canonical 寫入 analysis（R3）。"""

    def test_new_master_created(self) -> None:
        analysis: dict = {}
        upsert_character_master(analysis, "大海渡幸代", {"gender": "女", "target": "大海渡幸代"})
        chars = analysis["characters"]
        self.assertEqual(len(chars), 1)
        self.assertEqual(chars[0]["source"], "大海渡幸代")
        self.assertEqual(chars[0]["gender"], "女")
        self.assertTrue(chars[0]["manual"])

    def test_existing_master_merged(self) -> None:
        analysis = _analysis({"source": "A", "gender": "男", "aliases": ["X"]})
        upsert_character_master(analysis, "A", {"gender": "女"})
        rec = load_character_index(analysis)["A"]
        self.assertEqual(rec["gender"], "女")  # 提供鍵覆蓋
        self.assertEqual(rec["aliases"], ["X"])  # 未提供鍵保留

    def test_existing_non_manual_master_becomes_manual_on_manual_upsert(self) -> None:
        analysis = _analysis({"source": "A", "manual": False, "aliases": []})
        upsert_character_master(analysis, "A", {"gender": "女"}, manual=True)
        self.assertTrue(load_character_index(analysis)["A"]["manual"])

    def test_self_alias_never_added(self) -> None:
        analysis: dict = {}
        upsert_character_master(analysis, "大海渡幸代", {"aliases": ["大海渡幸代", "大海渡"]})
        rec = load_character_index(analysis)["大海渡幸代"]
        self.assertNotIn("大海渡幸代", rec["aliases"])  # R4
        self.assertEqual(rec["aliases"], ["大海渡"])


class TestAttachAlias(unittest.TestCase):
    """attach_character_alias — nlp-fix --alias-to 掛 alias（R3）。"""

    def test_attach_to_existing_master(self) -> None:
        analysis = _analysis({"source": "大海渡幸代", "aliases": ["大海渡女史"]})
        attach_character_alias(analysis, "幸代", "大海渡幸代", {"gender": "女"})
        rec = load_character_index(analysis)["大海渡幸代"]
        self.assertIn("幸代", rec["aliases"])
        self.assertIn("大海渡女史", rec["aliases"])
        self.assertEqual(rec["gender"], "女")
        self.assertTrue(rec["manual"])

    def test_attach_reparents_from_old_master(self) -> None:
        analysis = _analysis(
            {"source": "A", "aliases": ["X"]},
            {"source": "B", "aliases": []},
        )
        attach_character_alias(analysis, "X", "B")
        idx = load_character_index(analysis)
        self.assertNotIn("X", idx["A"]["aliases"])  # 從舊 master 移除
        self.assertIn("X", idx["B"]["aliases"])  # 掛到新 master

    def test_self_alias_not_added(self) -> None:
        analysis = _analysis({"source": "A", "aliases": []})
        attach_character_alias(analysis, "A", "A")
        self.assertEqual(load_character_index(analysis)["A"]["aliases"], [])  # R4

    def test_promote_alias_to_own_master_detaches_from_old_master(self) -> None:
        """脫離變獨立 master：alias 升為自身 master 時，舊 master 的 aliases 移除該名。"""
        analysis = _analysis({"source": "大海渡幸代", "aliases": ["大海渡"]})
        attach_character_alias(analysis, "大海渡", "大海渡")
        idx = load_character_index(analysis)
        self.assertIn("大海渡", idx)  # 新 master 建立
        self.assertNotIn("大海渡", idx["大海渡幸代"]["aliases"])  # 舊 master 脫離
        self.assertEqual(find_character_master(analysis, "大海渡"), "大海渡")

    def test_attach_creates_missing_master(self) -> None:
        analysis: dict = {}
        attach_character_alias(analysis, "X", "B")
        idx = load_character_index(analysis)
        self.assertIn("B", idx)
        self.assertIn("X", idx["B"]["aliases"])

    def test_attach_moves_master_record_h1(self) -> None:
        """H1 MOVE：alias 本身是 master key → aliases/欄位併入目標 master，原記錄刪除。"""
        analysis = _analysis(
            {"source": "舊名", "aliases": ["舊別名"], "gender": "女", "note": "教授"},
            {"source": "正名", "aliases": [], "gender": ""},
        )
        attach_character_alias(analysis, "舊名", "正名")
        idx = load_character_index(analysis)
        self.assertNotIn("舊名", idx)  # 原 master 記錄刪除
        rec = idx["正名"]
        self.assertIn("舊名", rec["aliases"])  # 原 master 名降為 alias
        self.assertIn("舊別名", rec["aliases"])  # 其 aliases 搬入
        self.assertEqual(rec["gender"], "女")  # master 空缺欄位由被搬記錄補值
        self.assertEqual(rec["note"], "教授")

    def test_attach_move_keeps_master_existing_values(self) -> None:
        """MOVE 補值只填 master 空缺，不覆寫 master 既有值。"""
        analysis = _analysis(
            {"source": "舊名", "aliases": [], "gender": "女"},
            {"source": "正名", "aliases": [], "gender": "男"},
        )
        attach_character_alias(analysis, "舊名", "正名")
        self.assertEqual(load_character_index(analysis)["正名"]["gender"], "男")


class TestMergeIdentity(unittest.TestCase):
    """merge_character_identity — 證據欄位級合併（R9 不因長度丟棄）。"""

    def test_evidence_value_preferred(self) -> None:
        analysis = _analysis({"source": "A", "gender": "男", "target": "甲"})
        evidence = [
            {"source": "A", "gender": "女", "target": "甲"},
            {"source": "A", "gender": "女"},
        ]
        merge_character_identity(analysis, evidence)
        rec = load_character_index(analysis)["A"]
        self.assertEqual(rec["gender"], "女")  # evidence 有值優先
        self.assertEqual(rec["target"], "甲")  # 已知值保留

    def test_long_descriptive_field_preserved(self) -> None:
        long_note = "A" * 200  # 長描述欄位不得因長度丟棄（R9）
        analysis = _analysis({"source": "A", "note": ""})
        evidence = [{"source": "A", "note": long_note}]
        merge_character_identity(analysis, evidence)
        rec = load_character_index(analysis)["A"]
        self.assertEqual(rec["note"], long_note)

    def test_no_evidence_no_op(self) -> None:
        analysis = _analysis({"source": "A", "gender": "男"})
        before = str(analysis)
        merge_character_identity(analysis, [])
        self.assertEqual(str(analysis), before)

    def test_unknown_source_creates_master(self) -> None:
        analysis: dict = {}
        merge_character_identity(analysis, [{"source": "C", "gender": "女"}])
        rec = load_character_index(analysis)["C"]
        self.assertEqual(rec["gender"], "女")

    def test_merge_does_not_downgrade_manual_flag(self) -> None:
        """manual wins（R11）：既有 manual=True 記錄合併 evidence（manual=False 預設）
        不得被降級為 manual=False。"""
        analysis = _analysis({"source": "A", "manual": True, "gender": "男"})
        merge_character_identity(analysis, [{"source": "A", "gender": "女"}])
        rec = load_character_index(analysis)["A"]
        self.assertTrue(rec["manual"])  # manual 永遠贊
        self.assertEqual(rec["gender"], "女")  # 欄位合併照常


class TestMigrateCanonical(unittest.TestCase):
    """migrate_canonical_characters — 舊 canonical.json 遷移（R7）。"""

    def test_migrate_new_masters(self) -> None:
        analysis: dict = {}
        canonical = {
            "characters": {
                "波多江秀一": {"aliases": ["波多江", "俺", "秀一"], "manual": True},
                "与野": {"aliases": ["与野莉々子"], "retryable": True},
            }
        }
        migrate_canonical_characters(analysis, canonical)
        idx = load_character_index(analysis)
        self.assertEqual(set(idx), {"波多江秀一", "与野"})
        self.assertEqual(set(idx["波多江秀一"]["aliases"]), {"波多江", "俺", "秀一"})
        self.assertTrue(idx["波多江秀一"]["manual"])
        self.assertTrue(idx["与野"]["retryable"])

    def test_migrate_merges_aliases_into_existing(self) -> None:
        analysis = _analysis({"source": "波多江秀一", "aliases": ["波多江"]})
        canonical = {"characters": {"波多江秀一": {"aliases": ["秀一", "波多江"]}}}
        migrate_canonical_characters(analysis, canonical)
        rec = load_character_index(analysis)["波多江秀一"]
        self.assertEqual(set(rec["aliases"]), {"波多江", "秀一"})  # ∪ 不丟舊別名

    def test_migrate_removes_self_alias(self) -> None:
        analysis: dict = {}
        canonical = {"characters": {"大海渡幸代": {"aliases": ["大海渡幸代", "大海渡"]}}}
        migrate_canonical_characters(analysis, canonical)
        rec = load_character_index(analysis)["大海渡幸代"]
        self.assertNotIn("大海渡幸代", rec["aliases"])  # R4
        self.assertEqual(rec["aliases"], ["大海渡"])

    def test_migrate_none_is_noop(self) -> None:
        analysis = _analysis({"source": "A"})
        before = str(analysis)
        migrate_canonical_characters(analysis, None)
        self.assertEqual(str(analysis), before)


if __name__ == "__main__":
    unittest.main()
