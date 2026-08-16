"""NER 黑名單（dict_blacklist）測試：載入 / identity / orchestrator 合流 / runner 注入。

覆蓋（implement.md Step 1-3）：
- ``load_ner_blacklist``：正常 / 空檔 / 不存在 / 空行 / 重複 / 非法 row / 中文字元
- ``ner_blacklist_identity``：空 → ""、確定性、順序無關
- orchestrator ``_resolve_ner_dict_state``：blacklist 併入 dict_identity（空不變 / 非空附加）
- runner ``_inject_ner_blacklist``：MTL / per-phase 注入、空 blacklist 不注入、fail-fast
"""

from __future__ import annotations

import os
import tempfile
import unittest

from trans_novel.nlp import ledger
from trans_novel.nlp.ledger import (
    NER_BLACKLIST_FILE,
    ner_blacklist_identity,
    ner_blacklist_identity_suffix,
)


def _write_csv(path: str, content: str) -> None:
    """以 UTF-8 寫 CSV 測試檔。"""
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(content)


class TestLoadNerBlacklist(unittest.TestCase):
    """S1：``load_ner_blacklist`` 載入契約（DictReader + 校驗 + 去重 sort）。"""

    def test_load_normal_sorted(self):
        """正常 CSV → set[str]（去重 + sort，canonical 穩定）。"""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, NER_BLACKLIST_FILE)
            _write_csv(path, "surface,note\n金华,地名\nＯＬ,俚語\nCover,封面\n")
            self.assertEqual(
                ledger.load_ner_blacklist(path),
                {"Cover", "ＯＬ", "金华"},
            )

    def test_load_missing_file_returns_empty(self):
        """檔案不存在 → 空 set（行為退化為現況，不報錯）。"""
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(ledger.load_ner_blacklist(os.path.join(d, NER_BLACKLIST_FILE)), set())

    def test_load_empty_file_returns_empty(self):
        """空檔 → 空 set。"""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, NER_BLACKLIST_FILE)
            _write_csv(path, "")
            self.assertEqual(ledger.load_ner_blacklist(path), set())

    def test_load_header_only_returns_empty(self):
        """只有 header 列 → 空 set。"""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, NER_BLACKLIST_FILE)
            _write_csv(path, "surface,note\n")
            self.assertEqual(ledger.load_ner_blacklist(path), set())

    def test_load_blank_lines_ignored(self):
        """空行（整列無內容）→ 忽略，不報錯。"""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, NER_BLACKLIST_FILE)
            _write_csv(path, "surface,note\n\n金华,test\n\n")
            self.assertEqual(ledger.load_ner_blacklist(path), {"金华"})

    def test_load_duplicates_deduped(self):
        """重複 surface → 只保留一個（去重）。"""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, NER_BLACKLIST_FILE)
            _write_csv(path, "surface,note\n金华,a\n金华,b\n")
            self.assertEqual(ledger.load_ner_blacklist(path), {"金华"})

    def test_load_surface_stripped(self):
        """surface 前後空白 strip 後比對（" 金华 " → "金华"）。"""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, NER_BLACKLIST_FILE)
            _write_csv(path, "surface,note\n  金华  ,test\n")
            self.assertEqual(ledger.load_ner_blacklist(path), {"金华"})

    def test_load_missing_surface_raises(self):
        """有內容但缺 surface（如 `,note`）→ fail-fast ValueError。"""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, NER_BLACKLIST_FILE)
            _write_csv(path, "surface,note\n,test\n")
            with self.assertRaisesRegex(ValueError, "invalid_ner_blacklist:missing_surface"):
                ledger.load_ner_blacklist(path)

    def test_load_missing_header_raises(self):
        """缺 header 列（首列被當 fieldnames）→ 資料列缺 surface → fail-fast。"""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, NER_BLACKLIST_FILE)
            _write_csv(path, "金华,test\n浙江,test2\n")
            with self.assertRaisesRegex(ValueError, "invalid_ner_blacklist:bad_header"):
                ledger.load_ner_blacklist(path)

    def test_load_missing_note_column_rejected(self):
        """缺 note 欄（header 只有 surface）→ fail-fast（Spec P1：header 校驗）。"""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, NER_BLACKLIST_FILE)
            _write_csv(path, "surface\n金华\n")
            with self.assertRaisesRegex(ValueError, "invalid_ner_blacklist:bad_header"):
                ledger.load_ner_blacklist(path)

    def test_load_extra_columns_rejected(self):
        """多餘欄位（fieldnames - {surface, note} 非空）→ fail-fast（Spec P1）。"""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, NER_BLACKLIST_FILE)
            _write_csv(path, "surface,note,extra\n金华,test,x\n")
            with self.assertRaisesRegex(ValueError, "invalid_ner_blacklist:bad_header"):
                ledger.load_ner_blacklist(path)

    def test_load_valid_two_columns_passes(self):
        """合法雙欄（surface,note）→ 正常載入（Spec P1 回歸）。"""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, NER_BLACKLIST_FILE)
            _write_csv(path, "surface,note\n金华,地名\n")
            self.assertEqual(ledger.load_ner_blacklist(path), {"金华"})

    def test_load_chinese_surfaces(self):
        """中文字元 surface 原樣保留（UTF-8）。"""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, NER_BLACKLIST_FILE)
            _write_csv(path, "surface,note\n与野莉々,誤標\n羽根田女,誤標\n")
            self.assertEqual(ledger.load_ner_blacklist(path), {"与野莉々", "羽根田女"})


class TestNerBlacklistIdentity(unittest.TestCase):
    """S1：``ner_blacklist_identity``（sorted surfaces sha256；空 → ""）。"""

    def test_empty_returns_empty_string(self):
        """空 set → ""（不附 blk 段、byte 相同）。"""
        self.assertEqual(ner_blacklist_identity(set()), "")
        self.assertEqual(ner_blacklist_identity(None), "")

    def test_deterministic(self):
        """同內容同 identity。"""
        a = ner_blacklist_identity({"金华", "ＯＬ"})
        b = ner_blacklist_identity({"ＯＬ", "金华"})
        self.assertEqual(a, b)
        self.assertTrue(a)

    def test_different_content_different_identity(self):
        """不同內容 → 不同 identity。"""
        self.assertNotEqual(
            ner_blacklist_identity({"金华"}),
            ner_blacklist_identity({"浙江"}),
        )

    def test_sha256_hexdigest(self):
        """identity 為 sha256 hexdigest（64 字元）。"""
        identity = ner_blacklist_identity({"金华"})
        self.assertEqual(len(identity), 64)
        self.assertTrue(all(c in "0123456789abcdef" for c in identity))


class TestNerBlacklistIdentitySuffix(unittest.TestCase):
    """F2：``ner_blacklist_identity_suffix``（blk: 段組裝單一 owner）。"""

    def test_empty_returns_empty_string(self):
        """空 blacklist → ""（不附段、byte 相同）。"""
        self.assertEqual(ner_blacklist_identity_suffix(set()), "")
        self.assertEqual(ner_blacklist_identity_suffix(None), "")

    def test_nonempty_returns_pipe_blk_segment(self):
        """非空 → ``|blk:{sha256}``（前導 pipe，供 dict_identity 附加）。"""
        self.assertEqual(
            ner_blacklist_identity_suffix({"金华"}),
            f"|blk:{ner_blacklist_identity({'金华'})}",
        )


if __name__ == "__main__":
    unittest.main()
