"""nlp-fix fix_io 確定性邏輯測試（parse_idx_list / merge 去重 / export 檔名分流）。"""

from __future__ import annotations

import csv
import os
import tempfile

from trans_novel.glossary.export import export_candidates
from trans_novel.nlp.fix_io import (
    CANDIDATE_FIELDNAMES,
    merge_pack_to_candidates,
    parse_idx_list,
)


class TestParseIdxList:
    def test_valid_idx(self):
        result = parse_idx_list("1:2:3;4:5:6")
        assert result == [
            {"chapter": 1, "segment": 2, "occurrence": 3},
            {"chapter": 4, "segment": 5, "occurrence": 6},
        ]

    def test_malformed_parts_skipped(self):
        # 非 3 段 / 非整數片段跳過
        result = parse_idx_list("1:2;abc:3:4;1:2:3")
        assert result == [{"chapter": 1, "segment": 2, "occurrence": 3}]

    def test_empty_input(self):
        assert parse_idx_list("") == []
        assert parse_idx_list(";;;") == []


class TestMergeDedupe:
    def test_nfc_casefold_dedupe(self):
        """NFKC+casefold 歸一：全角/半角、大小寫視為同 key。"""
        with tempfile.TemporaryDirectory() as tmp:
            target_csv = os.path.join(tmp, "glossary_candidates.csv")
            # 既有 CSV 含「東京」
            with open(target_csv, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=CANDIDATE_FIELDNAMES)
                writer.writeheader()
                writer.writerow({col: "" for col in CANDIDATE_FIELDNAMES} | {"term": "東京", "target": "東京"})

            # 導入行用全角「東京」（NFKC 歸一後同 key）→ 覆蓋
            import_rows = [
                {col: "" for col in CANDIDATE_FIELDNAMES} | {
                    "term": "東京",  # 全角
                    "target": "東京市",
                }
            ]
            count = merge_pack_to_candidates(import_rows, target_csv)
            assert count == 1
            with open(target_csv, encoding="utf-8", newline="") as f:
                rows = list(csv.DictReader(f))
            # 歸一後同 key，導入行覆蓋
            assert len(rows) == 1
            assert rows[0]["term"] == "東京"
            assert rows[0]["target"] == "東京市"

    def test_new_term_appended(self):
        with tempfile.TemporaryDirectory() as tmp:
            target_csv = os.path.join(tmp, "glossary_candidates.csv")
            # 目標書無既有 CSV
            import_rows = [
                {col: "" for col in CANDIDATE_FIELDNAMES} | {"term": "新術語", "target": "新譯法"},
                {col: "" for col in CANDIDATE_FIELDNAMES} | {"term": "另一詞", "target": "另一譯"},
            ]
            count = merge_pack_to_candidates(import_rows, target_csv)
            assert count == 2
            with open(target_csv, encoding="utf-8", newline="") as f:
                rows = list(csv.DictReader(f))
            assert len(rows) == 2
            terms = {r["term"] for r in rows}
            assert terms == {"新術語", "另一詞"}


class TestExportFilenameSplit:
    def test_default_filename(self):
        """export_candidates 默認寫 glossary_candidates.csv。"""
        with tempfile.TemporaryDirectory() as tmp:
            # 建立最小 glossary.db
            from trans_novel.glossary.store import GlossaryStore, GlossaryTerm

            db_path = os.path.join(tmp, "glossary.db")
            store = GlossaryStore(db_path)
            store.upsert_term(
                GlossaryTerm(
                    source="テスト",
                    target="測試",
                    provenance="auto",
                )
            )
            store.close()

            path = export_candidates(tmp, db_path)
            assert os.path.basename(path) == "glossary_candidates.csv"
            assert os.path.isfile(path)

    def test_custom_filename(self):
        """nlp-fix export 用 filename=nlp_fix_pack.csv。"""
        with tempfile.TemporaryDirectory() as tmp:
            from trans_novel.glossary.store import GlossaryStore, GlossaryTerm

            db_path = os.path.join(tmp, "glossary.db")
            store = GlossaryStore(db_path)
            store.upsert_term(GlossaryTerm(source="テスト", target="測試", provenance="auto"))
            store.close()

            path = export_candidates(tmp, db_path, filename="nlp_fix_pack.csv")
            assert os.path.basename(path) == "nlp_fix_pack.csv"
            assert os.path.isfile(path)
            # 兩檔互不覆蓋
            assert os.path.isfile(os.path.join(tmp, "glossary_candidates.csv")) is False
