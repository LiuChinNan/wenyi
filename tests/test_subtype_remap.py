"""subtype_remap 規則映射表 + 冪等測試。"""

from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest

from trans_novel.glossary.subtype_remap import (
    DISCARD_SUBTYPES,
    REMAP_RULES,
    _find_rule,
    _process_db,
    run,
)


def _make_db(path: str, rows: list[tuple[str, str, str]]) -> None:
    """建立含指定 (source, type, type_secondary) 行的測試庫。"""
    conn = sqlite3.connect(path)
    conn.execute(
        """CREATE TABLE glossary (
            source TEXT PRIMARY KEY,
            target TEXT NOT NULL DEFAULT '',
            reading TEXT,
            type TEXT,
            type_secondary TEXT,
            gender TEXT,
            aliases TEXT,
            first_chapter INTEGER,
            note TEXT,
            status TEXT DEFAULT 'ok',
            provenance TEXT DEFAULT 'unknown',
            keep INTEGER DEFAULT 0,
            extra TEXT,
            updated_at REAL
        )"""
    )
    for source, typ, sub in rows:
        conn.execute(
            "INSERT INTO glossary (source, target, type, type_secondary, status) VALUES (?, '', ?, ?, 'ok')",
            (source, typ, sub),
        )
    conn.commit()
    conn.close()


class TestRemapRules(unittest.TestCase):
    """規則映射表測試。"""

    def test_rule_count(self):
        """13 組規則（含多 subtype 展開共 16 條 RemapRule）。"""
        self.assertEqual(len(REMAP_RULES), 16)

    def test_find_rule_onomatopoeia(self):
        rule = _find_rule("onomatopoeia", "STATE")
        self.assertIsNotNone(rule)
        if rule is not None:
            self.assertEqual(rule.target_type, "TERM")
            self.assertEqual(rule.target_secondary, "")

    def test_find_rule_sexual_act(self):
        rule = _find_rule("sexual_act", "FOREIGN_LANG")
        self.assertIsNotNone(rule)
        if rule is not None:
            self.assertEqual(rule.target_type, "ACTION")

    def test_find_rule_no_match(self):
        """subtype 不在規則表 → None。"""
        self.assertIsNone(_find_rule("unknown_sub", "TERM"))

    def test_find_rule_type_not_wrong(self):
        """type 不在錯配集合 → None。"""
        self.assertIsNone(_find_rule("onomatopoeia", "TERM"))

    def test_discard_subtypes(self):
        """廢棄/合併 subtype 集合完整。"""
        expected = {
            "sound_effect", "body", "body_part",
            "loanword", "english_loanword", "foreign_word",
            "idiom", "physical_action", "facility", "location",
        }
        self.assertEqual(DISCARD_SUBTYPES, expected)


class TestProcessDb(unittest.TestCase):
    """_process_db 搬移/廢棄 + 冪等測試。"""

    def _tmp_db(self, rows: list[tuple[str, str, str]]) -> str:
        self._tmp = tempfile.TemporaryDirectory()
        db_path = os.path.join(self._tmp.name, "glossary.db")
        _make_db(db_path, rows)
        return db_path

    def tearDown(self):
        if hasattr(self, "_tmp"):
            self._tmp.cleanup()

    def test_remap_dry_run(self):
        """dry-run 只報告不寫入。"""
        db = self._tmp_db([
            ("擬音詞A", "STATE", "onomatopoeia"),
            ("擬音詞B", "TERM", "onomatopoeia"),
            ("性行為A", "FOREIGN_LANG", "sexual_act"),
        ])
        report = _process_db(db, dry_run=True)
        self.assertEqual(report.remap_count, 2)  # STATE+onomatopoeia, FOREIGN_LANG+sexual_act
        self.assertEqual(report.discard_count, 0)
        # 驗證未寫入
        conn = sqlite3.connect(db)
        rows = conn.execute("SELECT type, type_secondary FROM glossary").fetchall()
        conn.close()
        # 原值未變
        self.assertEqual(rows[0], ("STATE", "onomatopoeia"))
        self.assertEqual(rows[1], ("TERM", "onomatopoeia"))
        self.assertEqual(rows[2], ("FOREIGN_LANG", "sexual_act"))

    def test_remap_execute(self):
        """execute 模式備份 + 寫入。"""
        db = self._tmp_db([
            ("擬音詞A", "STATE", "onomatopoeia"),
            ("性行為B", "FOREIGN_LANG", "sexual_act"),
        ])
        report = _process_db(db, dry_run=False)
        self.assertEqual(report.remap_count, 2)
        # 驗證備份存在
        self.assertTrue(os.path.exists(db + ".bak"))
        # 驗證寫入
        conn = sqlite3.connect(db)
        row_a = conn.execute(
            "SELECT type, type_secondary FROM glossary WHERE source='擬音詞A'"
        ).fetchone()
        row_b = conn.execute(
            "SELECT type, type_secondary FROM glossary WHERE source='性行為B'"
        ).fetchone()
        conn.close()
        # onomatopoeia STATE → TERM|""
        self.assertEqual(row_a, ("TERM", ""))
        # sexual_act FOREIGN_LANG → ACTION|""
        self.assertEqual(row_b, ("ACTION", ""))

    def test_discard_execute(self):
        """廢棄類清空 subtype。"""
        db = self._tmp_db([
            ("外語詞", "FOREIGN_LANG", "loanword"),
            ("身體部位", "TERM", "body_part"),
        ])
        report = _process_db(db, dry_run=False)
        self.assertEqual(report.discard_count, 2)
        conn = sqlite3.connect(db)
        rows = conn.execute("SELECT type, type_secondary FROM glossary ORDER BY source").fetchall()
        conn.close()
        self.assertEqual(rows[0], ("FOREIGN_LANG", ""))
        self.assertEqual(rows[1], ("TERM", ""))

    def test_idempotent_remap(self):
        """冪等：重跑 execute 零變更。"""
        db = self._tmp_db([
            ("擬音詞A", "STATE", "onomatopoeia"),
        ])
        # 第一次執行
        r1 = _process_db(db, dry_run=False)
        self.assertEqual(r1.remap_count, 1)
        # 第二次重跑
        r2 = _process_db(db, dry_run=False)
        self.assertEqual(r2.remap_count, 0)
        self.assertEqual(r2.discard_count, 0)
        self.assertEqual(r2.total(), 0)

    def test_idempotent_discard(self):
        """廢棄冪等：重跑零變更。"""
        db = self._tmp_db([
            ("外語詞", "FOREIGN_LANG", "loanword"),
        ])
        r1 = _process_db(db, dry_run=False)
        self.assertEqual(r1.discard_count, 1)
        r2 = _process_db(db, dry_run=False)
        self.assertEqual(r2.discard_count, 0)

    def test_no_change_when_already_correct(self):
        """已正確的 type|subtype 不觸發搬移。"""
        db = self._tmp_db([
            ("已正確", "TERM", "onomatopoeia"),  # onomatopoeia 正位是 TERM
        ])
        report = _process_db(db, dry_run=False)
        self.assertEqual(report.remap_count, 0)
        self.assertEqual(report.discard_count, 0)

    def test_run_multiple_dbs(self):
        """run() 多庫處理。"""
        tmp1 = tempfile.TemporaryDirectory()
        tmp2 = tempfile.TemporaryDirectory()
        db1 = os.path.join(tmp1.name, "glossary.db")
        db2 = os.path.join(tmp2.name, "glossary.db")
        _make_db(db1, [("A", "STATE", "onomatopoeia")])
        _make_db(db2, [("B", "FOREIGN_LANG", "loanword")])
        reports = run([db1, db2], dry_run=True)
        self.assertEqual(len(reports), 2)
        self.assertEqual(reports[0].remap_count, 1)
        self.assertEqual(reports[1].discard_count, 1)
        tmp1.cleanup()
        tmp2.cleanup()


if __name__ == "__main__":
    unittest.main()
