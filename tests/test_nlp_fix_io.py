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


class TestValidatePackRow:
    """no-DB 免 store validator（design §2 pack-style 子集）。"""

    def _row(self, **overrides) -> dict:
        row = {
            "term": "テスト",
            "target": "測試",
            "reading": "",
            "type": "TERM",
            "subtype": "",
            "gender": "",
            "aliases": "",
            "note": "",
            "status": "ok",
            "extra": "",
            "alias_to": "",
        }
        row.update(overrides)
        return row

    def test_valid_row(self):
        from trans_novel.nlp.fix_io import validate_pack_row

        assert validate_pack_row(self._row()) is None

    def test_missing_term(self):
        from trans_novel.nlp.fix_io import validate_pack_row

        assert validate_pack_row(self._row(term="  ")) == "missing_term"

    def test_control_char_rejected(self):
        from trans_novel.nlp.fix_io import validate_pack_row

        assert validate_pack_row(self._row(term="テ\x00スト")) == "invalid_term_control_char"
        assert (
            validate_pack_row(self._row(target="測\x1f試"))
            == "invalid_term_target_control_char"
        )

    def test_overlength_rejected(self):
        from trans_novel.nlp.fix_io import validate_pack_row

        reason = validate_pack_row(self._row(term="あ" * 65))
        assert reason == "invalid_term_source_length:65"

    def test_kana_target_rejected(self):
        from trans_novel.nlp.fix_io import validate_pack_row

        reason = validate_pack_row(self._row(target="テスト"))
        assert reason is not None and "forbidden_script" in reason

    def test_alias_to_self_rejected(self):
        from trans_novel.nlp.fix_io import validate_pack_row

        assert validate_pack_row(self._row(alias_to="テスト")) == "alias_to_self"


class TestImportPackNoDb:
    """default import 逐 row 辨識 no_db=1：claim backup / idx materialize / collision。"""

    def _seed_book(self, tmp) -> str:
        """最小可 render 書（manifest + 1 章 + sidecar），回傳 run_dir。"""
        import json

        run_dir = str(tmp)
        with open(os.path.join(run_dir, "manifest.json"), "w", encoding="utf-8") as f:
            json.dump({"chapters": [{"index": 0}]}, f)
        os.makedirs(os.path.join(run_dir, "chapters"), exist_ok=True)
        ch0 = {
            "index": 0,
            "title": "第1章",
            "segments": [{"index": 0, "source": "大海渡在教室。"}],
        }
        with open(os.path.join(run_dir, "chapters", "ch0.json"), "w", encoding="utf-8") as f:
            json.dump(ch0, f, ensure_ascii=False)
        os.makedirs(os.path.join(run_dir, "nlp"), exist_ok=True)
        sidecar = {
            "chapter": 0,
            "analyzer_id": "test",
            "source_digest": "x",
            "segments": [
                {"index": 0, "tok": ["大海渡", "在", "教室", "。"], "pos": [], "ner": []},
            ],
        }
        with open(os.path.join(run_dir, "nlp", "ch0.nlp.json"), "w", encoding="utf-8") as f:
            json.dump(sidecar, f, ensure_ascii=False)
        return run_dir

    def _row(self, term="テスト", idx="", no_db="1", **overrides) -> dict:
        from trans_novel.nlp.fix_io import CANDIDATE_FIELDNAMES

        row = {col: "" for col in CANDIDATE_FIELDNAMES}
        row.update(
            {
                "term": term,
                "target": "測試",
                "type": "TERM",
                "idx": idx,
                "no_db": no_db,
            }
        )
        row.update(overrides)
        return row

    def test_no_db_claim_backup_db_untouched(self, tmp_path):
        """no_db=1 無 idx → 存 no_db_terms claim；DB 零寫入；double-import 冪等。"""
        from trans_novel.glossary.store import GlossaryStore
        from trans_novel.nlp.fix_io import import_pack
        from trans_novel.nlp.ledger import MANUAL_DICT_FILE, load_manual_dicts

        run_dir = self._seed_book(tmp_path)
        db_path = os.path.join(run_dir, "glossary.db")
        store = GlossaryStore(db_path)
        rows = [self._row()]
        up, ner, claims, coll, skipped = import_pack(rows, run_dir, store)
        assert (up, ner, claims, coll) == (0, 0, 1, 0)
        manual = load_manual_dicts(os.path.join(run_dir, MANUAL_DICT_FILE))
        assert len(manual["no_db_terms"]) == 1
        assert manual["no_db_terms"][0]["term"] == "テスト"
        assert manual["no_db_terms"][0]["no_db"] is True
        assert store.get_term("テスト") is None  # DB 零變動
        # double-import：同名 claim 覆蓋，不重複
        up2, _n2, claims2, _c2, _sk2 = import_pack(rows, run_dir, store)
        assert (up2, claims2) == (0, 1)
        manual2 = load_manual_dicts(os.path.join(run_dir, MANUAL_DICT_FILE))
        assert len(manual2["no_db_terms"]) == 1
        store.close()

    def test_no_db_with_idx_materializes_ner(self, tmp_path):
        """no_db=1 有 idx → manual NER entry（no_db=true）+ reviewed CSV；DB 零變動。"""
        import csv as csv_mod

        from trans_novel.glossary.store import GlossaryStore
        from trans_novel.nlp.fix_io import import_pack
        from trans_novel.nlp.ledger import MANUAL_DICT_FILE, load_manual_dicts

        run_dir = self._seed_book(tmp_path)
        db_path = os.path.join(run_dir, "glossary.db")
        store = GlossaryStore(db_path)
        rows = [self._row(term="大海渡", target="大海渡", type="PERSON", idx="0:0:1")]
        up, ner, claims, coll, skipped = import_pack(rows, run_dir, store)
        assert (up, ner, claims, coll) == (0, 1, 0, 0)
        manual = load_manual_dicts(os.path.join(run_dir, MANUAL_DICT_FILE))
        assert len(manual["ner"]) == 1
        assert manual["ner"][0]["no_db"] is True
        assert manual["no_db_terms"] == []
        with open(os.path.join(run_dir, "ner_candidates.csv"), encoding="utf-8", newline="") as f:
            csv_rows = list(csv_mod.DictReader(f))
        assert any(r["surface"] == "大海渡" and r["reviewed"] == "true" for r in csv_rows)
        assert store.get_term("大海渡") is None  # DB 零變動
        store.close()

    def test_collision_db_backed_wins(self, tmp_path):
        """同 term normal + no_db row → DB-backed wins，no-DB 行跳過計 collision。"""
        from trans_novel.glossary.store import GlossaryStore
        from trans_novel.nlp.fix_io import import_pack
        from trans_novel.nlp.ledger import MANUAL_DICT_FILE, load_manual_dicts

        run_dir = self._seed_book(tmp_path)
        db_path = os.path.join(run_dir, "glossary.db")
        store = GlossaryStore(db_path)
        rows = [
            self._row(term="テスト", no_db=""),
            self._row(term="テスト", no_db="1"),
        ]
        up, _ner, claims, coll, _skipped = import_pack(rows, run_dir, store)
        assert up == 1
        assert claims == 0
        assert coll == 1
        assert store.get_term("テスト") is not None  # normal 行已入庫
        manual = load_manual_dicts(os.path.join(run_dir, MANUAL_DICT_FILE))
        assert manual["no_db_terms"] == []  # no-DB 行被跳過
        store.close()


    def test_invalid_no_db_row_counted_skipped(self, tmp_path):
        """no-DB 行校驗失敗 → skipped 計數（不靜默）。"""
        from trans_novel.glossary.store import GlossaryStore
        from trans_novel.nlp.fix_io import import_pack

        run_dir = self._seed_book(tmp_path)
        store = GlossaryStore(os.path.join(run_dir, "glossary.db"))
        rows = [self._row(term="")]  # missing_term
        _up, _ner, claims, _coll, skipped = import_pack(rows, run_dir, store)
        assert claims == 0
        assert skipped == 1
        store.close()

    def test_old_pack_without_no_db_col_treated_normal(self, tmp_path):
        """舊 pack 無 no_db 欄（DictReader 無此 key）→ 全視 normal rows。"""
        from trans_novel.glossary.store import GlossaryStore
        from trans_novel.nlp.fix_io import import_pack

        run_dir = self._seed_book(tmp_path)
        db_path = os.path.join(run_dir, "glossary.db")
        store = GlossaryStore(db_path)
        row = self._row(term="旧词", no_db="")
        row.pop("no_db")  # 模擬舊 14 欄 pack
        up, _ner, claims, _coll, _skipped = import_pack([row], run_dir, store)
        assert up == 1
        assert claims == 0
        assert store.get_term("旧词") is not None
        store.close()


class TestExportNoDbRows:
    """export 對 manual sidecar 兩類 no-DB 資料輸出 no_db=1 rows。"""

    def test_export_emits_no_db_rows(self, tmp_path):
        from trans_novel.glossary.export import export_candidates
        from trans_novel.glossary.store import GlossaryStore
        from trans_novel.nlp.ledger import MANUAL_DICT_FILE, write_manual_dicts

        run_dir = str(tmp_path)
        db_path = os.path.join(run_dir, "glossary.db")
        GlossaryStore(db_path).close()
        manual = {
            "ner": [],
            "tok": [],
            "pos": [],
            "no_db_terms": [
                {
                    "term": "未綁詞",
                    "target": "未綁譯",
                    "type": "TERM",
                    "no_db": True,
                }
            ],
        }
        # 已綁 anchor 的 NER entry（no_db=true）
        manual["ner"] = [
            {
                "tokens": ["大海渡"],
                "tags": ["S-PERSON"],
                "surface": "大海渡",
                "label": "PERSON",
                "occurrences": [{"chapter": 0, "segment": 1, "occurrence": 1}],
                "no_db": True,
            }
        ]
        write_manual_dicts(os.path.join(run_dir, MANUAL_DICT_FILE), manual)

        csv_path = export_candidates(run_dir, db_path)
        with open(csv_path, encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        by_term = {r["term"]: r for r in rows}
        assert by_term["未綁詞"]["no_db"] == "1"
        assert by_term["未綁詞"]["idx"] == ""
        assert by_term["大海渡"]["no_db"] == "1"
        assert by_term["大海渡"]["idx"] == "0:1:1"


class TestExportReviewedOnly:
    """reviewed_only 過濾邏輯（R1/R2）。"""

    def _seed_db(self, tmp_path) -> str:
        """建立含 ok + retired 條目的 glossary.db，回傳 db_path。"""
        from trans_novel.glossary.store import GlossaryStore, GlossaryTerm

        db_path = os.path.join(str(tmp_path), "glossary.db")
        store = GlossaryStore(db_path)
        store.upsert_term(GlossaryTerm(source="ok詞", target="ok譯", status="ok", provenance="auto"))
        store.upsert_term(GlossaryTerm(source="retired詞", target="retired譯", status="retired", provenance="auto"))
        store.close()
        return db_path

    def _seed_analysis(self, tmp_path) -> None:
        """寫入 character.json 含 1 未審 term（空 target/status，keep=0）。"""
        import json

        char_data = {
            "0": [
                {
                    "source": "未審詞",
                    "target": "",
                    "reading": "",
                    "gender": "",
                    "note": "",
                }
            ]
        }
        with open(os.path.join(str(tmp_path), "character.json"), "w", encoding="utf-8") as f:
            json.dump(char_data, f, ensure_ascii=False)

    def test_reviewed_only_drops_unreviewed_analysis(self, tmp_path):
        """reviewed_only=True 時，純未審 analysis 條目（無審查信號）被丟棄。"""
        db_path = self._seed_db(tmp_path)
        self._seed_analysis(tmp_path)

        # reviewed_only=True → 僅 db 非 retired 條目 + 有審查信號的 analysis
        path = export_candidates(str(tmp_path), db_path, reviewed_only=True)
        with open(path, encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        terms = {r["term"] for r in rows}
        assert "ok詞" in terms
        assert "未審詞" not in terms  # 無審查信號 → 丟棄

        # reviewed_only=False → 全量
        path2 = export_candidates(str(tmp_path), db_path, reviewed_only=False)
        with open(path2, encoding="utf-8", newline="") as f:
            rows2 = list(csv.DictReader(f))
        terms2 = {r["term"] for r in rows2}
        assert "未審詞" in terms2  # 全量模式包含

    def test_reviewed_only_excludes_retired(self, tmp_path):
        """reviewed_only=True 排除 db 中 status=retired 條目；reviewed_only=False 包含。"""
        db_path = self._seed_db(tmp_path)

        path = export_candidates(str(tmp_path), db_path, reviewed_only=True)
        with open(path, encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        terms = {r["term"] for r in rows}
        assert "ok詞" in terms
        assert "retired詞" not in terms

        path2 = export_candidates(str(tmp_path), db_path, reviewed_only=False)
        with open(path2, encoding="utf-8", newline="") as f:
            rows2 = list(csv.DictReader(f))
        terms2 = {r["term"] for r in rows2}
        assert "retired詞" in terms2

    def test_reviewed_only_keeps_no_db(self, tmp_path):
        """reviewed_only=True 時 no_db 聲明（手動已審）不受影響。"""
        from trans_novel.nlp.ledger import MANUAL_DICT_FILE, write_manual_dicts

        db_path = self._seed_db(tmp_path)
        manual = {
            "ner": [],
            "tok": [],
            "pos": [],
            "no_db_terms": [
                {"term": "no_db詞", "target": "no_db譯", "type": "TERM", "no_db": True},
            ],
        }
        write_manual_dicts(os.path.join(str(tmp_path), MANUAL_DICT_FILE), manual)

        path = export_candidates(str(tmp_path), db_path, reviewed_only=True)
        with open(path, encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        by_term = {r["term"]: r for r in rows}
        assert "no_db詞" in by_term
        assert by_term["no_db詞"]["no_db"] == "1"

    def test_reviewed_only_keeps_analysis_with_signal(self, tmp_path):
        """analysis 行帶 target（審查信號）→ reviewed_only=True 仍保留。"""
        import json

        db_path = self._seed_db(tmp_path)
        # 寫入 term.json 含 1 帶 target 的條目（審查信號）
        term_data = {
            "0": [
                {
                    "source": "帶信號詞",
                    "target": "帶信號譯",
                    "reading": "",
                    "type": "TERM",
                    "note": "",
                }
            ]
        }
        with open(os.path.join(str(tmp_path), "term.json"), "w", encoding="utf-8") as f:
            json.dump(term_data, f, ensure_ascii=False)

        path = export_candidates(str(tmp_path), db_path, reviewed_only=True)
        with open(path, encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        terms = {r["term"] for r in rows}
        assert "帶信號詞" in terms  # 有 target → 審查信號 → 保留


class TestImportIdempotentForeignLang:
    """import_pack 冪等：已存在 SSOT 的 FOREIGN_LANG 缺 原語: 不再 skip（R4）。"""

    def _seed_book(self, tmp_path) -> str:
        """最小可 render 書（manifest + 1 章 + sidecar），回傳 run_dir。"""
        import json

        run_dir = str(tmp_path)
        with open(os.path.join(run_dir, "manifest.json"), "w", encoding="utf-8") as f:
            json.dump({"chapters": [{"index": 0}]}, f)
        os.makedirs(os.path.join(run_dir, "chapters"), exist_ok=True)
        ch0 = {
            "index": 0,
            "title": "第1章",
            "segments": [{"index": 0, "source": "大海渡在教室。"}],
        }
        with open(os.path.join(run_dir, "chapters", "ch0.json"), "w", encoding="utf-8") as f:
            json.dump(ch0, f, ensure_ascii=False)
        os.makedirs(os.path.join(run_dir, "nlp"), exist_ok=True)
        sidecar = {
            "chapter": 0,
            "analyzer_id": "test",
            "source_digest": "x",
            "segments": [
                {"index": 0, "tok": ["大海渡", "在", "教室", "。"], "pos": [], "ner": []},
            ],
        }
        with open(os.path.join(run_dir, "nlp", "ch0.nlp.json"), "w", encoding="utf-8") as f:
            json.dump(sidecar, f, ensure_ascii=False)
        return run_dir

    def _row(self, term="NTR", **overrides) -> dict:
        from trans_novel.nlp.fix_io import CANDIDATE_FIELDNAMES

        row = {col: "" for col in CANDIDATE_FIELDNAMES}
        row.update(
            {
                "term": term,
                "target": "NTR",
                "type": "FOREIGN_LANG",
                "note": "",  # 缺 原語: → 新 term 會被 FOREIGN_LANG 硬閘拒收
            }
        )
        row.update(overrides)
        return row

    def test_existing_foreign_lang_not_skipped(self, tmp_path):
        """db 已有 FOREIGN_LANG 缺 原語: 的 term → import 冪等回放不 skip。"""
        from trans_novel.glossary.store import GlossaryStore, GlossaryTerm
        from trans_novel.nlp.fix_io import import_pack

        run_dir = self._seed_book(tmp_path)
        db_path = os.path.join(run_dir, "glossary.db")
        store = GlossaryStore(db_path)
        # seed db 含 FOREIGN_LANG 缺 原語: 的 term（upsert_term 不校驗，可直入）
        store.upsert_term(
            GlossaryTerm(source="NTR", target="NTR", type="FOREIGN_LANG", note="", provenance="auto")
        )

        rows = [self._row()]
        up, ner, claims, coll, skipped = import_pack(rows, run_dir, store)
        assert up == 1  # 冪等：已存在 → 跳過 validate 硬閘 → upsert 成功
        assert skipped == 0
        store.close()

    def test_new_foreign_lang_still_skipped(self, tmp_path):
        """新 term（db 無）FOREIGN_LANG 缺 原語: → 仍被硬閘拒收（skipped=1）。"""
        from trans_novel.glossary.store import GlossaryStore
        from trans_novel.nlp.fix_io import import_pack

        run_dir = self._seed_book(tmp_path)
        db_path = os.path.join(run_dir, "glossary.db")
        store = GlossaryStore(db_path)
        # db 無 "新外語" → 走 validate_term_claim → FOREIGN_LANG 硬閘 missing_orig_spelling

        rows = [self._row(term="新外語")]
        up, ner, claims, coll, skipped = import_pack(rows, run_dir, store)
        assert up == 0
        assert skipped == 1  # 新 term 缺 原語: → 仍拒收
        store.close()
