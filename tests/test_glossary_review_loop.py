"""人治術語閉環測試：export / mark / grep / fix_all / retire。

覆蓋 09-02-glossary-manual-review-loop 的 7 步清單：
1. export_candidates NFKC 去重
2. mark_all_nonreviewed UPDATE keep=0
3. grep_term + stdin svn-resolve parser
4. fix_all 閉環（validate + upsert + keep + canonical + apply-nlp）
5. import/export reviewed（複用 ledger csv）
6. retire_unreviewed
7. 整合測（All.v7_bad 端到端）
"""

from __future__ import annotations

import csv
import json
import os
from pathlib import Path

from trans_novel.glossary.export import export_candidates
from trans_novel.glossary.review_loop import fix_all, retire_unreviewed
from trans_novel.glossary.store import GlossaryStore, GlossaryTerm
from trans_novel.nlp.grep import grep_term, parse_selection
from trans_novel.pipeline.runstore import RunStore


def store_read_chapter(run_dir: str, ci: int):
    """測試輔助：從 run_dir 讀章（供斷言 source_annotated）。"""
    return RunStore(run_dir, create=False).load_chapter(ci)


class TestExportCandidates:
    """Step 1: export_candidates NFKC 去重。"""

    def test_export_dedup_nfkc(self, tmp_path: Path):
        """NFKC + casefold 去重：同 surface 不同寫法只留一行。"""
        run_dir = str(tmp_path)
        # 造 character.json
        char_data = {
            "0": [
                {"source": "大海渡", "target": "大海渡", "gender": "女", "note": "大海渡幸代 簡稱"},
                {"source": "大海渡", "target": "大海渡", "gender": "女", "note": "重複"},
            ]
        }
        with open(tmp_path / "character.json", "w", encoding="utf-8") as f:
            json.dump(char_data, f, ensure_ascii=False)
        # 造 term.json
        term_data = {
            "0": [
                {"source": "全裸生活", "target": "全裸生活", "type": "CONCEPT", "note": "核心設定"},
            ]
        }
        with open(tmp_path / "term.json", "w", encoding="utf-8") as f:
            json.dump(term_data, f, ensure_ascii=False)
        # 造 canonical.json（術語候選來源；角色候選已遷移進 analysis.json）
        canon_data = {
            "version": 1,
            "characters": {},
            "terms": {},
        }
        with open(tmp_path / "canonical.json", "w", encoding="utf-8") as f:
            json.dump(canon_data, f, ensure_ascii=False)
        # 造 analysis.json（角色身份 SSOT：master + aliases）
        analysis_data = {
            "characters": [
                {"source": "大海渡幸代", "aliases": ["大海渡"], "manual": False},
            ],
        }
        with open(tmp_path / "analysis.json", "w", encoding="utf-8") as f:
            json.dump(analysis_data, f, ensure_ascii=False)

        db_path = str(tmp_path / "glossary.db")
        csv_path = export_candidates(run_dir, db_path)

        assert os.path.isfile(csv_path)
        with open(csv_path, encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        # 大海渡 去重後只有一行（NFKC 去重）
        hatake_rows = [r for r in rows if r["term"] == "大海渡"]
        assert len(hatake_rows) == 1, f"預期 1 行，實得 {len(hatake_rows)}"
        # 大海渡幸代 在 canonical 中作為 canonical 名出現
        koda_rows = [r for r in rows if r["term"] == "大海渡幸代"]
        assert len(koda_rows) == 1
        # 全裸生活 在 term.json 中
        zenhada_rows = [r for r in rows if r["term"] == "全裸生活"]
        assert len(zenhada_rows) == 1


class TestMarkAllNonreviewed:
    """Step 2: mark_all_nonreviewed UPDATE keep=0。"""

    def test_mark_all_nonreviewed(self, tmp_path: Path):
        db_path = str(tmp_path / "glossary.db")
        store = GlossaryStore(db_path)
        store.upsert_term(GlossaryTerm(source="テスト", target="測試"))
        store.upsert_term(GlossaryTerm(source="テスト2", target="測試2"))
        store.set_keep("テスト", True)
        store.set_keep("テスト2", True)

        count = store.mark_all_nonreviewed()
        assert count == 2
        assert store.get_term("テスト").keep is False
        assert store.get_term("テスト2").keep is False
        store.close()


class TestGrepTerm:
    """Step 3: grep_term + parse_selection。"""

    def test_parse_selection_basic(self):
        selected, accept_all, reject_all, _excluded = parse_selection("1,2 3-5")
        assert selected == {1, 2, 3, 4, 5}
        assert not accept_all
        assert not reject_all

    def test_parse_selection_accept_all(self):
        selected, accept_all, reject_all, _excluded = parse_selection("a")
        assert accept_all is True
        assert not reject_all

    def test_parse_selection_reject_all(self):
        selected, accept_all, reject_all, _excluded = parse_selection("r")
        assert reject_all is True
        assert not accept_all

    def test_parse_selection_empty(self):
        selected, accept_all, reject_all, _excluded = parse_selection("")
        assert reject_all is True

    def test_parse_selection_range(self):
        selected, _, _, _excluded = parse_selection("3-5")
        assert selected == {3, 4, 5}

    def test_grep_skips_reviewed_occurrences(self, tmp_path: Path):
        """skip_reviewed = occurrence 級（非 surface 級）：審 1 號後 grep 只剩其餘。"""
        run_dir = str(tmp_path)
        manifest = {"chapters": [{"index": 0}]}
        with open(tmp_path / "manifest.json", "w", encoding="utf-8") as f:
            json.dump(manifest, f)
        (tmp_path / "chapters").mkdir()
        ch0 = {
            "index": 0,
            "title": "第1章",
            "segments": [
                {"index": 0, "source": "大海渡在教室。大海渡回家了。"},
            ],
        }
        with open(tmp_path / "chapters" / "ch0.json", "w", encoding="utf-8") as f:
            json.dump(ch0, f, ensure_ascii=False)

        occs = grep_term("大海渡", run_dir, skip_reviewed=True)
        assert len(occs) == 2

        # 寫入 occurrence 1 的 reviewed 行（fix 流程產物）
        csv_path = tmp_path / "ner_candidates.csv"
        with open(csv_path, "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=[
                    "chapter",
                    "segment",
                    "occurrence",
                    "surface",
                    "label",
                    "reviewed",
                    "extra",
                ],
            )
            writer.writeheader()
            writer.writerow(
                {
                    "chapter": 0,
                    "segment": 0,
                    "occurrence": 1,
                    "surface": "大海渡",
                    "label": "PERSON",
                    "reviewed": "true",
                    "extra": "",
                }
            )

        occs2 = grep_term("大海渡", run_dir, skip_reviewed=True)
        assert [(o.segment, o.occurrence) for o in occs2] == [(0, 2)]  # 只剩第 2 處
        occs_all = grep_term("大海渡", run_dir, skip_reviewed=False)
        assert len(occs_all) == 2

    def test_grep_skips_reviewed_per_surface_not_cross_term(self, tmp_path: Path):
        """Regression: occurrence 序號是「該 surface 在段內第 k 次出現」，故
        (chapter, segment, occurrence) 三元組會跨 surface 碰撞。同段同 occurrence=1
        的兩個不同 surface（龍田川虎太郎 / 梅屋敷），其中一個已審不得遮蔽另一個。

        實證：All.epub ch11 seg51 龍田川虎太郎 因 梅屋敷 已審 (11,51,1) 被連坐隱藏，
        導致 `nlp-fix fix 龍田川虎太郎` 報 occurrences=0。
        """
        run_dir = str(tmp_path)
        manifest = {"chapters": [{"index": 0}]}
        with open(tmp_path / "manifest.json", "w", encoding="utf-8") as f:
            json.dump(manifest, f)
        (tmp_path / "chapters").mkdir()
        # 兩個 surface 各出現一次，occurrence 序號皆為 1，共用 (0,0,1)
        ch0 = {
            "index": 0,
            "title": "第1章",
            "segments": [
                {"index": 0, "source": "龍田川虎太郎和梅屋敷是朋友。"},
            ],
        }
        with open(tmp_path / "chapters" / "ch0.json", "w", encoding="utf-8") as f:
            json.dump(ch0, f, ensure_ascii=False)

        # 未審時兩者各 1 命中
        assert len(grep_term("龍田川虎太郎", run_dir, skip_reviewed=True)) == 1
        assert len(grep_term("梅屋敷", run_dir, skip_reviewed=True)) == 1

        # 寫入 梅屋敷 occurrence 1 的 reviewed 行（fix 流程產物）
        csv_path = tmp_path / "ner_candidates.csv"
        with open(csv_path, "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=[
                    "chapter",
                    "segment",
                    "occurrence",
                    "surface",
                    "label",
                    "reviewed",
                    "extra",
                ],
            )
            writer.writeheader()
            writer.writerow(
                {
                    "chapter": 0,
                    "segment": 0,
                    "occurrence": 1,
                    "surface": "梅屋敷",
                    "label": "PERSON",
                    "reviewed": "true",
                    "extra": "",
                }
            )

        # 梅屋敷 已審 → 跳過（0 命中）
        assert len(grep_term("梅屋敷", run_dir, skip_reviewed=True)) == 0
        # 龍田川虎太郎 未審 → 仍 1 命中（不被 梅屋敷 的 (0,0,1) 連坐遮蔽）
        assert len(grep_term("龍田川虎太郎", run_dir, skip_reviewed=True)) == 1

    def test_grep_skips_reviewed_substring_overlap(self, tmp_path: Path):
        """Regression: 審全名 龍田川虎太郎（clean_source 字元區間）→ grep 子串
        龍田川 同區間應跳過（字元區間重疊判定，非 surface 精確比對）。

        實證：用戶審 龍田川虎太郎 後 `nlp-util --grep 龍田川 --skip-reviewed`
        仍列出 (11,51)，因舊碼 `surface==term` 精確比對不遮蔽子串。
        """
        run_dir = str(tmp_path)
        manifest = {"chapters": [{"index": 0}]}
        with open(tmp_path / "manifest.json", "w", encoding="utf-8") as f:
            json.dump(manifest, f)
        (tmp_path / "chapters").mkdir()
        ch0 = {
            "index": 0,
            "title": "第1章",
            "segments": [
                {"index": 0, "source": "龍田川虎太郎和梅屋敷是朋友。"},
            ],
        }
        with open(tmp_path / "chapters" / "ch0.json", "w", encoding="utf-8") as f:
            json.dump(ch0, f, ensure_ascii=False)

        # 不 skip 時 龍田川 1 命中（子串）
        assert len(grep_term("龍田川", run_dir, skip_reviewed=False)) == 1

        # 寫入 龍田川虎太郎 occurrence 1 的 reviewed 行
        csv_path = tmp_path / "ner_candidates.csv"
        with open(csv_path, "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=[
                    "chapter",
                    "segment",
                    "occurrence",
                    "surface",
                    "label",
                    "reviewed",
                    "extra",
                ],
            )
            writer.writeheader()
            writer.writerow(
                {
                    "chapter": 0,
                    "segment": 0,
                    "occurrence": 1,
                    "surface": "龍田川虎太郎",
                    "label": "PERSON",
                    "reviewed": "true",
                    "extra": "",
                }
            )

        # 審全名後，子串 grep 龍田川 同區間 → 0 命中
        assert len(grep_term("龍田川", run_dir, skip_reviewed=True)) == 0
        # 全名本身也跳
        assert len(grep_term("龍田川虎太郎", run_dir, skip_reviewed=True)) == 0

    def test_reviewed_csv_roundtrip_lossless(self, tmp_path: Path):
        """acceptance：reviewed 另檔（ner_candidates.csv）import/export 往返無損。"""
        from trans_novel.nlp.ledger import read_ner_candidates_csv, write_ner_candidates_csv

        csv_path = str(tmp_path / "ner_candidates.csv")
        rows = [
            {
                "chapter": 0,
                "segment": 3,
                "occurrence": 1,
                "surface": "大海渡",
                "label": "PERSON",
                "reviewed": True,
                "extra": "canonical 大海渡幸代",
            },
            {
                "chapter": 1,
                "segment": 9,
                "occurrence": 2,
                "surface": "はうあーゆー",
                "label": "",
                "reviewed": False,
                "extra": "",
            },
        ]
        write_ner_candidates_csv(csv_path, rows)
        round1 = read_ner_candidates_csv(csv_path)
        assert round1[0]["reviewed"] is True
        assert round1[0]["extra"] == "canonical 大海渡幸代"
        assert round1[1]["reviewed"] is False
        # 再寫再讀（往返）不變
        write_ner_candidates_csv(csv_path, round1)
        round2 = read_ner_candidates_csv(csv_path)
        assert round2 == round1


class TestFixAll:
    """Step 4: fix_all 閉環。"""

    def test_fix_all_inserts_and_marks_keep(self, tmp_path: Path):
        db_path = str(tmp_path / "glossary.db")
        store = GlossaryStore(db_path)
        result = fix_all(
            store,
            term="大海渡女史",
            type="PERSON",
            note="大海渡幸代 變體",
        )
        assert result.upsert_result == "inserted"
        assert result.keep_set is False
        term = store.get_term("大海渡女史")
        assert term is not None
        assert term.keep is False
        assert term.provenance == "human"
        # 新 term 無 DB target → 空 target 走 manual source_only（design：
        # target 查 DB 直讀，無快照；禁止 target=term 寫日文 surface）
        assert term.target == ""
        assert term.status == "source_only"
        store.close()

    def test_fix_all_existing_keeps_target(self, tmp_path: Path):
        """既有條目：target 查 DB 直讀——沿用既有譯法，不製造 conflict。"""
        db_path = str(tmp_path / "glossary.db")
        store = GlossaryStore(db_path)
        store.upsert_term(GlossaryTerm(source="はうあーゆー", target="你好悠"))
        result = fix_all(store, term="はうあーゆー", type="TERM", note="音寫英語")
        # manual 路徑顯式覆寫 → replaced（非 unchanged；不標 conflict、不保留舊值）
        assert result.upsert_result == "replaced"
        term = store.get_term("はうあーゆー")
        assert term is not None
        assert term.target == "你好悠"  # 未被日文 surface 覆寫
        assert term.status == "ok"
        assert term.keep is False
        store.close()

    def test_fix_all_invalid_gender_rejected(self, tmp_path: Path):
        db_path = str(tmp_path / "glossary.db")
        store = GlossaryStore(db_path)
        try:
            fix_all(store, term="大海渡", gender="女性")
            raise AssertionError("須拋 ValueError(invalid_gender)")
        except ValueError as error:
            assert "invalid_gender" in str(error)
        finally:
            store.close()

    def test_fix_all_canonical_alias(self, tmp_path: Path):
        """alias_to 三閘：控字元 / self-alias / canonical 必須已存在。"""
        db_path = str(tmp_path / "glossary.db")
        run_dir = str(tmp_path)
        # R3：角色 master 在 analysis.json（非 canonical.json）
        with open(tmp_path / "analysis.json", "w", encoding="utf-8") as f:
            json.dump(
                {
                    "characters": [
                        {"source": "大海渡幸代", "aliases": ["大海渡"], "manual": False},
                    ]
                },
                f,
                ensure_ascii=False,
            )

        store = GlossaryStore(db_path)
        # 先 upsert canonical 條目
        store.upsert_term(GlossaryTerm(source="大海渡幸代", target="大海渡幸代", type="PERSON"))
        result = fix_all(
            store,
            term="大海渡女史",
            type="PERSON",
            alias_to="大海渡幸代",
            run_dir=run_dir,
        )
        assert result.canonical_updated is True
        # 驗證 analysis.json 已更新
        with open(tmp_path / "analysis.json", encoding="utf-8") as f:
            analysis2 = json.load(f)
        rec = next(c for c in analysis2["characters"] if c.get("source") == "大海渡幸代")
        assert "大海渡女史" in (rec.get("aliases") or [])
        store.close()

    def test_fix_all_writes_manual_dict_and_renders(self, tmp_path: Path):
        """選集 → manual_dict ner 段 + csv reviewed 行 + source_annotated 渲染。

        prd 驗收：grep 列 5 處選部分 → manual_dict 選集 occurrences、
        source_annotated 含 <X-NER>；重跑 apply 冪等。
        """
        run_dir = str(tmp_path)
        db_path = str(tmp_path / "glossary.db")
        manifest = {"chapters": [{"index": 0}]}
        with open(tmp_path / "manifest.json", "w", encoding="utf-8") as f:
            json.dump(manifest, f)
        (tmp_path / "chapters").mkdir()
        ch0 = {
            "index": 0,
            "title": "第1章",
            "segments": [
                {"index": 0, "source": "大海渡在教室。"},
                {"index": 1, "source": "大海渡回家了。"},
            ],
        }
        with open(tmp_path / "chapters" / "ch0.json", "w", encoding="utf-8") as f:
            json.dump(ch0, f, ensure_ascii=False)
        # sidecar：tok join == source（保真守則），"chapter" key 供 variants 定位
        (tmp_path / "nlp").mkdir()
        sidecar = {
            "chapter": 0,
            "analyzer_id": "test",
            "source_digest": "x",
            "segments": [
                {"index": 0, "tok": ["大海渡", "在", "教室", "。"], "pos": [], "ner": []},
                {"index": 1, "tok": ["大海渡", "回", "家", "了", "。"], "pos": [], "ner": []},
            ],
        }
        with open(tmp_path / "nlp" / "ch0.nlp.json", "w", encoding="utf-8") as f:
            json.dump(sidecar, f, ensure_ascii=False)

        store = GlossaryStore(db_path)
        result = fix_all(
            store,
            term="大海渡",
            type="PERSON",
            selected=[
                {"chapter": 0, "segment": 0, "occurrence": 1},
                {"chapter": 0, "segment": 1, "occurrence": 1},
            ],
            run_dir=run_dir,
        )
        assert result.occurrences_written == 2
        assert result.keep_set is False

        # manual dict ner 段（tokens/tags/surface/label/occurrences）
        # 同 token 窗口跨段聚合為一型態（collect_surface_variants 語意，
        # fix-nlp 同源）：1 條 entry、2 條 occurrences（僅選集）
        with open(tmp_path / "nlp_dict.manual.json", encoding="utf-8") as f:
            manual = json.load(f)
        assert len(manual["ner"]) == 1
        entry = manual["ner"][0]
        assert entry["surface"] == "大海渡"
        assert entry["label"] == "PERSON"
        assert entry["tokens"] == ["大海渡"]
        assert entry["tags"] == ["S-PERSON"]
        assert entry["occurrences"] == [
            {"chapter": 0, "segment": 0, "occurrence": 1},
            {"chapter": 0, "segment": 1, "occurrence": 1},
        ]

        # csv reviewed 行（僅選集）
        with open(tmp_path / "ner_candidates.csv", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 2
        assert all(r["reviewed"] == "true" for r in rows)

        # source_annotated 渲染（<X-NER> 內聯標註）
        chapter = store_read_chapter(run_dir, 0)
        assert chapter.segments[0].source_annotated == (
            '<X-NER type="PERSON">大海渡</X-NER>在教室。'
        )
        assert chapter.segments[1].source_annotated == (
            '<X-NER type="PERSON">大海渡</X-NER>回家了。'
        )

        # 冪等：重跑 apply-nlp 結果一致
        from trans_novel.nlp.apply import apply_manual_ner, load_manual_ner_entries
        from trans_novel.pipeline.runstore import RunStore

        runstore = RunStore(run_dir, create=False)
        apply_manual_ner(runstore, load_manual_ner_entries(run_dir))
        chapter2 = store_read_chapter(run_dir, 0)
        assert chapter2.segments[0].source_annotated == chapter.segments[0].source_annotated
        store.close()

    def test_fix_all_self_alias_rejected(self, tmp_path: Path):
        """self-alias（alias_to == term）＝ self-master 語意；無 run_dir 時 canonical 寫入 no-op。"""
        db_path = str(tmp_path / "glossary.db")
        store = GlossaryStore(db_path)
        result = fix_all(
            store,
            term="大海渡",
            type="PERSON",
            alias_to="大海渡",  # self-alias
        )
        assert result.canonical_updated is False
        store.close()

    def test_fix_all_canonical_missing_rejected(self, tmp_path: Path):
        """alias-to 指向未註冊 master → ValueError（新行為：strict gate）。"""
        db_path = str(tmp_path / "glossary.db")
        run_dir = str(tmp_path)
        # 空 canonical.json（無 大海渡幸代 簇）
        with open(tmp_path / "canonical.json", "w", encoding="utf-8") as f:
            json.dump({"version": 1, "characters": {}, "terms": {}, "conflicts": []}, f, ensure_ascii=False)
        store = GlossaryStore(db_path)
        try:
            fix_all(
                store,
                term="大海渡女史",
                type="PERSON",
                alias_to="大海渡幸代",
                run_dir=run_dir,
            )
            raise AssertionError("應拋 ValueError（master 未註冊）")
        except ValueError as e:
            assert "尚未注册" in str(e) or "先运行" in str(e)
        finally:
            store.close()

    def test_fix_all_canonical_alias_to_mutually_exclusive_no_db_write(self, tmp_path: Path):
        """`--canonical` + `--alias-to` 同給 → ValueError，且 DB 零寫入（檢查前置）。"""
        db_path = str(tmp_path / "glossary.db")
        run_dir = str(tmp_path)
        store = GlossaryStore(db_path)
        try:
            try:
                fix_all(
                    store,
                    term="大海渡女史",
                    type="PERSON",
                    alias_to="大海渡幸代",
                    canonical=True,
                    run_dir=run_dir,
                )
                raise AssertionError("應拋 ValueError（互斥）")
            except ValueError as e:
                assert "互斥" in str(e)
            # DB 零副作用：upsert/set_keep 未執行
            assert store.get_term("大海渡女史") is None
        finally:
            store.close()

    def test_fix_all_alias_no_keep_side_effect(self, tmp_path: Path):
        """R2：保存（fix_all）不設 keep——alias 入簇後兩條目 keep 均為 0。"""
        db_path = str(tmp_path / "glossary.db")
        run_dir = str(tmp_path)
        # R3：角色 master 在 analysis.json（非 canonical.json）
        with open(tmp_path / "analysis.json", "w", encoding="utf-8") as f:
            json.dump(
                {"characters": [{"source": "大海渡幸代", "aliases": [], "manual": False}]},
                f,
                ensure_ascii=False,
            )
        store = GlossaryStore(db_path)
        store.upsert_term(GlossaryTerm(source="大海渡幸代", target="大海渡幸代", type="PERSON"))
        fix_all(store, term="大海渡女史", type="PERSON", alias_to="大海渡幸代", run_dir=run_dir)
        assert store.get_term("大海渡女史").keep is False
        assert store.get_term("大海渡幸代").keep is False
        store.close()

    def test_fix_all_partial_override_preserves_existing(self, tmp_path: Path):
        """partial override：提供欄位覆蓋 DB 原值、未提供保留原值。"""
        db_path = str(tmp_path / "glossary.db")
        store = GlossaryStore(db_path)
        store.upsert_term(
            GlossaryTerm(source="はうあーゆー", target="你好悠", note="音寫英語", status="ok")
        )
        result = fix_all(
            store,
            term="はうあーゆー",
            type="TERM",
            reading="はうあーゆー",
        )
        # manual 路徑顯式覆寫 → replaced（非 unchanged；不標 conflict、不保留舊值）
        assert result.upsert_result == "replaced"
        term = store.get_term("はうあーゆー")
        assert term.target == "你好悠"  # 未提供 → 保留
        assert term.reading == "はうあーゆー"  # 提供 → 覆蓋
        assert term.note == "音寫英語"  # 未提供 → 保留
        assert term.status == "ok"  # 未提供 → 保留
        store.close()

    def test_fix_all_manual_override_replaces_target(self, tmp_path: Path):
        """manual override 真覆蓋：舊 target=舊譯，fix_all(target=新譯) → 讀回 target=新譯、status 非 conflict。"""
        db_path = str(tmp_path / "glossary.db")
        store = GlossaryStore(db_path)
        store.upsert_term(GlossaryTerm(source="はうあーゆー", target="舊譯"))
        result = fix_all(store, term="はうあーゆー", type="TERM", target="新譯")
        assert result.upsert_result == "replaced"
        term = store.get_term("はうあーゆー")
        assert term is not None
        assert term.target == "新譯"  # 顯式覆寫舊譯
        assert term.status != "conflict"  # 不標 conflict
        assert term.keep is False  # R2：保存不設 keep
        store.close()

    def test_fix_all_preserves_existing_keep(self, tmp_path: Path):
        """AC2：保存已確認詞（keep=1）的欄位編輯不改 keep——fix_all 不 touch keep。"""
        db_path = str(tmp_path / "glossary.db")
        store = GlossaryStore(db_path)
        store.upsert_term(GlossaryTerm(source="はうあーゆー", target="舊譯"))
        store.set_keep("はうあーゆー", True)
        result = fix_all(store, term="はうあーゆー", type="TERM", target="新譯")
        assert result.upsert_result == "replaced"
        assert result.keep_set is False
        term = store.get_term("はうあーゆー")
        assert term is not None
        assert term.keep is True  # keep=1 原樣保留（保存不取消確認）
        store.close()

    def test_fix_all_new_params_write_db(self, tmp_path: Path):
        """超集欄位 target/reading/aliases/status/provenance 寫入 glossary.db。"""
        db_path = str(tmp_path / "glossary.db")
        store = GlossaryStore(db_path)
        fix_all(
            store,
            term="大海渡女史",
            type="PERSON",
            target="大海渡幸代",
            reading="おおみわた",
            aliases="大海渡,幸代|女史",
            status="ok",
            provenance="human",
        )
        term = store.get_term("大海渡女史")
        assert term.target == "大海渡幸代"
        assert term.reading == "おおみわた"
        assert term.aliases == ["大海渡", "幸代", "女史"]  # 逗号/、| 分隔成清單
        assert term.status == "ok"
        assert term.provenance == "human"
        store.close()

    def test_fix_all_alias_dual_write_db(self, tmp_path: Path):
        """alias 雙寫：canonical.json 簇（reference-only）+ glossary.db aliases 列（受信源）。"""
        db_path = str(tmp_path / "glossary.db")
        run_dir = str(tmp_path)
        # R3：角色 master 在 analysis.json（非 canonical.json）
        with open(tmp_path / "analysis.json", "w", encoding="utf-8") as f:
            json.dump(
                {
                    "characters": [
                        {"source": "大海渡幸代", "aliases": ["大海渡"], "manual": False},
                    ]
                },
                f,
                ensure_ascii=False,
            )
        store = GlossaryStore(db_path)
        store.upsert_term(GlossaryTerm(source="大海渡幸代", target="大海渡幸代", type="PERSON"))
        result = fix_all(
            store,
            term="大海渡女史",
            type="PERSON",
            alias_to="大海渡幸代",
            run_dir=run_dir,
        )
        assert result.canonical_updated is True
        # 受信源：glossary.db 大海渡幸代.aliases 含 大海渡女史
        canon_term = store.get_term("大海渡幸代")
        assert "大海渡女史" in canon_term.aliases
        # R3：alias 寫入 analysis.json（非 canonical.json）
        with open(tmp_path / "analysis.json", encoding="utf-8") as f:
            analysis = json.load(f)
        rec = next(c for c in analysis["characters"] if c.get("source") == "大海渡幸代")
        assert "大海渡女史" in (rec.get("aliases") or [])
        store.close()

    def test_fix_all_label_derived_from_type(self, tmp_path: Path):
        """NER label 由 glossary type 派生（無 to/tag 覆寫參數）。"""
        run_dir = str(tmp_path)
        db_path = str(tmp_path / "glossary.db")
        manifest = {"chapters": [{"index": 0}]}
        with open(tmp_path / "manifest.json", "w", encoding="utf-8") as f:
            json.dump(manifest, f)
        (tmp_path / "chapters").mkdir()
        ch0 = {
            "index": 0,
            "title": "第1章",
            "segments": [
                {"index": 0, "source": "大海渡在教室。"},
            ],
        }
        with open(tmp_path / "chapters" / "ch0.json", "w", encoding="utf-8") as f:
            json.dump(ch0, f, ensure_ascii=False)
        (tmp_path / "nlp").mkdir()
        sidecar = {
            "chapter": 0,
            "analyzer_id": "test",
            "source_digest": "x",
            "segments": [
                {"index": 0, "tok": ["大海渡", "在", "教室", "。"], "pos": [], "ner": []},
            ],
        }
        with open(tmp_path / "nlp" / "ch0.nlp.json", "w", encoding="utf-8") as f:
            json.dump(sidecar, f, ensure_ascii=False)

        store = GlossaryStore(db_path)
        result = fix_all(
            store,
            term="大海渡",
            type="PERSON",
            selected=[{"chapter": 0, "segment": 0, "occurrence": 1}],
            run_dir=run_dir,
        )
        assert result.occurrences_written == 1
        with open(tmp_path / "nlp_dict.manual.json", encoding="utf-8") as f:
            manual = json.load(f)
        entry = manual["ner"][0]
        assert entry["surface"] == "大海渡"  # surface = term（無 to 覆寫）
        assert entry["label"] == "PERSON"  # label 由 type 派生
        # 術語欄位（type/gender/note/reading/target/alias_to/source）寫入 manual dict
        assert entry["type"] == "PERSON"
        assert entry["source"] == "大海渡"
        store.close()

    def test_fix_all_subtype_split_bmeso_and_render(self, tmp_path: Path):
        """--subtype：BMESO tags 吃 primary type（dict_tags 通道不含 `/`），
        label/subtype 帶 subtype 供 X-NER render（`type="PERSON/FEMALE"`，
        2026-09-03 新 schema）。subtype 含 `/` 字元曾使 label 閘門誤拒
        （invalid_ner_label:PERSON/FEMALE，check 階段實測）——本測試釘住分流。"""
        run_dir = str(tmp_path)
        db_path = str(tmp_path / "glossary.db")
        manifest = {"chapters": [{"index": 0}]}
        with open(tmp_path / "manifest.json", "w", encoding="utf-8") as f:
            json.dump(manifest, f)
        (tmp_path / "chapters").mkdir()
        ch0 = {
            "index": 0,
            "title": "第1章",
            "segments": [
                {"index": 0, "source": "大海渡在教室。"},
            ],
        }
        with open(tmp_path / "chapters" / "ch0.json", "w", encoding="utf-8") as f:
            json.dump(ch0, f, ensure_ascii=False)
        (tmp_path / "nlp").mkdir()
        sidecar = {
            "chapter": 0,
            "analyzer_id": "test",
            "source_digest": "x",
            "segments": [
                {"index": 0, "tok": ["大海渡", "在", "教室", "。"], "pos": [], "ner": []},
            ],
        }
        with open(tmp_path / "nlp" / "ch0.nlp.json", "w", encoding="utf-8") as f:
            json.dump(sidecar, f, ensure_ascii=False)

        store = GlossaryStore(db_path)
        result = fix_all(
            store,
            term="大海渡",
            type="PERSON",
            subtype="FEMALE",
            selected=[{"chapter": 0, "segment": 0, "occurrence": 1}],
            run_dir=run_dir,
        )
        assert result.occurrences_written == 1
        with open(tmp_path / "nlp_dict.manual.json", encoding="utf-8") as f:
            manual = json.load(f)
        entry = manual["ner"][0]
        assert entry["label"] == "PERSON/FEMALE"  # render 顯示用（type/subtype 合成）
        assert entry["tags"] == ["S-PERSON"]  # BMESO 場只吃 primary（dict_tags 通道）
        assert entry["type"] == "PERSON"
        assert entry["subtype"] == "FEMALE"
        store.close()

        # X-NER render：type="PERSON/FEMALE"（apply_manual_ner 由 type/subtype 組）
        from trans_novel.nlp.apply import apply_manual_ner, load_manual_ner_entries

        runstore = RunStore(run_dir)
        apply_manual_ner(runstore, load_manual_ner_entries(run_dir))
        chapter = store_read_chapter(run_dir, 0)
        assert chapter.segments[0].source_annotated == (
            '<X-NER type="PERSON/FEMALE">大海渡</X-NER>在教室。'
        )

    def test_fix_all_single_anchor_selected(self, tmp_path: Path):
        """--idx 單錨點模式（CLI 解析 ch/seg/occ → selected 單項、跳過 grep）。"""
        run_dir = str(tmp_path)
        db_path = str(tmp_path / "glossary.db")
        manifest = {"chapters": [{"index": 0}]}
        with open(tmp_path / "manifest.json", "w", encoding="utf-8") as f:
            json.dump(manifest, f)
        (tmp_path / "chapters").mkdir()
        ch0 = {
            "index": 0,
            "title": "第1章",
            "segments": [
                {"index": 0, "source": "大海渡在教室。"},
                {"index": 1, "source": "大海渡回家了。"},
            ],
        }
        with open(tmp_path / "chapters" / "ch0.json", "w", encoding="utf-8") as f:
            json.dump(ch0, f, ensure_ascii=False)
        (tmp_path / "nlp").mkdir()
        sidecar = {
            "chapter": 0,
            "analyzer_id": "test",
            "source_digest": "x",
            "segments": [
                {"index": 0, "tok": ["大海渡", "在", "教室", "。"], "pos": [], "ner": []},
                {"index": 1, "tok": ["大海渡", "回", "家", "了", "。"], "pos": [], "ner": []},
            ],
        }
        with open(tmp_path / "nlp" / "ch0.nlp.json", "w", encoding="utf-8") as f:
            json.dump(sidecar, f, ensure_ascii=False)

        store = GlossaryStore(db_path)
        # --idx 0/0/1 → selected 單錨點（跳過 grep）
        result = fix_all(
            store,
            term="大海渡",
            type="PERSON",
            selected=[{"chapter": 0, "segment": 0, "occurrence": 1}],
            run_dir=run_dir,
        )
        assert result.occurrences_written == 1
        with open(tmp_path / "ner_candidates.csv", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 1
        assert rows[0]["reviewed"] == "true"
        # 超集 additive 欄位存在（target/reading/type/subtype/gender/note/alias_to）
        for col in ("target", "reading", "type", "subtype", "gender", "note", "alias_to"):
            assert col in rows[0], f"ner_candidates.csv 缺欄位 {col}"
        store.close()

    def test_fix_all_rerun_refreshes_existing_entry_metadata(self, tmp_path: Path):
        """重跑 nlp fix 時，既有 entry 的 metadata 應被 term_obj 刷新。

        場景：第一次 fix 建立 entry（type=PERSON，無 subtype/gender/extra/alias_to），
        第二次 fix 帶 subtype=FEMALE + gender=女 + extra="new" + alias_to="Canonical"，
        既有 entry 的 label/gender/extra/alias_to 必須被刷新。
        """
        run_dir = str(tmp_path)
        db_path = str(tmp_path / "glossary.db")
        manifest = {"chapters": [{"index": 0}]}
        with open(tmp_path / "manifest.json", "w", encoding="utf-8") as f:
            json.dump(manifest, f)
        (tmp_path / "chapters").mkdir()
        ch0 = {
            "index": 0,
            "title": "第1章",
            "segments": [
                {"index": 0, "source": "大海渡在教室。"},
                {"index": 1, "source": "大海渡回家了。"},
            ],
        }
        with open(tmp_path / "chapters" / "ch0.json", "w", encoding="utf-8") as f:
            json.dump(ch0, f, ensure_ascii=False)
        (tmp_path / "nlp").mkdir()
        sidecar = {
            "chapter": 0,
            "analyzer_id": "test",
            "source_digest": "x",
            "segments": [
                {"index": 0, "tok": ["大海渡", "在", "教室", "。"], "pos": [], "ner": []},
                {"index": 1, "tok": ["大海渡", "回", "家", "了", "。"], "pos": [], "ner": []},
            ],
        }
        with open(tmp_path / "nlp" / "ch0.nlp.json", "w", encoding="utf-8") as f:
            json.dump(sidecar, f, ensure_ascii=False)

        store = GlossaryStore(db_path)
        selected = [
            {"chapter": 0, "segment": 0, "occurrence": 1},
            {"chapter": 0, "segment": 1, "occurrence": 1},
        ]

        # 第一次：建立 entry（type=PERSON，無 subtype/gender/extra/alias_to）
        fix_all(store, term="大海渡", type="PERSON", selected=selected, run_dir=run_dir)

        # R3：註冊 Canonical master 進 analysis.json（character strict gate 要求 master 已註冊）
        with open(tmp_path / "analysis.json", "w", encoding="utf-8") as f:
            json.dump(
                {"characters": [{"source": "Canonical", "aliases": [], "manual": True}]},
                f,
                ensure_ascii=False,
            )
        # 術語路徑（type=LOCATION）strict gate 查 canonical.json，master 也需註冊
        with open(tmp_path / "canonical.json", "w", encoding="utf-8") as f:
            json.dump(
                {
                    "version": 1,
                    "characters": {},
                    "terms": {"Canonical": {"aliases": [], "manual": True}},
                    "conflicts": [],
                },
                f,
                ensure_ascii=False,
            )

        # 第二次：帶新 metadata 重跑
        fix_all(
            store,
            term="大海渡",
            type="PERSON",
            subtype="FEMALE",
            gender="女",
            extra="new",
            alias_to="Canonical",
            selected=selected,
            run_dir=run_dir,
        )

        # 斷言：既有 entry 的 metadata 已被刷新
        with open(tmp_path / "nlp_dict.manual.json", encoding="utf-8") as f:
            manual = json.load(f)
        assert len(manual["ner"]) == 1
        entry = manual["ner"][0]
        assert entry["label"] == "PERSON/FEMALE", f"label 未刷新: {entry['label']}"
        assert entry["tags"] == ["S-PERSON"]  # primary 未變 → tags 不變
        assert entry["gender"] == "女", f"gender 未刷新: {entry['gender']}"
        assert entry["extra"] == "new", f"extra 未刷新: {entry['extra']}"
        assert entry["alias_to"] == "Canonical", f"alias_to 未刷新: {entry['alias_to']}"
        assert entry["subtype"] == "FEMALE"
        # occurrences 合併（不重複）
        assert len(entry["occurrences"]) == 2

        # 第三次：type 變更重跑——tags 必須隨 primary type 重算（design §3.2：
        # tags 派生自 glossary type；否則 dict_tags 通道與 X-NER render 分歧）。
        # subtype 未提供 → partial override 沿用 DB 既有 FEMALE。
        # 大海渡 已是 Canonical 的 alias（第二次 alias_to 建立）；
        # plain fix（無 --canonical/--alias-to）允許直接改 type，身份關係不變。
        fix_all(
            store,
            term="大海渡",
            type="LOCATION",
            selected=selected,
            run_dir=run_dir,
        )
        with open(tmp_path / "nlp_dict.manual.json", encoding="utf-8") as f:
            manual = json.load(f)
        entry = manual["ner"][0]
        assert entry["label"] == "LOCATION/FEMALE", f"label 未刷新: {entry['label']}"
        assert entry["tags"] == ["S-LOCATION"], f"tags 未刷新: {entry['tags']}"
        assert entry["type"] == "LOCATION"
        store.close()


class TestRetireUnreviewed:
    """Step 6: retire_unreviewed。"""

    def test_retire_unreviewed(self, tmp_path: Path):
        db_path = str(tmp_path / "glossary.db")
        store = GlossaryStore(db_path)
        store.upsert_term(GlossaryTerm(source="A", target="甲"))
        store.upsert_term(GlossaryTerm(source="B", target="乙"))
        store.set_keep("A", True)  # A 已審
        # B 未審（keep=0）
        count = retire_unreviewed(store)
        assert count == 1
        assert store.get_term("A").status == "ok"
        assert store.get_term("B").status == "retired"
        store.close()

    def test_retire_unreviewed_skips_open_conflicts(self, tmp_path: Path):
        """R4：仍有未決衝突的詞（keep=0 待裁決）不被 retire_unreviewed 誤退。"""
        import time

        db_path = str(tmp_path / "glossary.db")
        store = GlossaryStore(db_path)
        store.upsert_term(GlossaryTerm(source="待裁決", target="舊譯"))
        store.upsert_term(GlossaryTerm(source="乾淨", target="乙"))
        store.conn.execute(
            "INSERT INTO term_conflicts (source, existing_target, proposed_target, chapter, note, resolved, created_at) "
            "VALUES (?, ?, ?, 0, 'test', 0, ?)",
            ("待裁決", "舊譯", "新譯提案", time.time()),
        )
        store.conn.commit()
        count = retire_unreviewed(store)
        assert count == 1  # 僅「乾淨」被退
        assert store.get_term("待裁決").status == "ok"  # 待裁決詞保留
        assert store.get_term("乾淨").status == "retired"
        store.close()


class TestGlossaryImport:
    """T5: glossary import（同书 upsert + idx 重套 NER / --to-candidate 合并）。"""

    _FIELDNAMES = [
        "term",
        "target",
        "reading",
        "type",
        "subtype",
        "gender",
        "aliases",
        "note",
        "status",
        "extra",
        "alias_to",
        "keep",
        "idx",
    ]

    def _write_candidate_csv(self, path: str, rows: list[dict]) -> None:
        with open(path, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=TestGlossaryImport._FIELDNAMES)
            w.writeheader()
            for r in rows:
                w.writerow({col: (r.get(col) or "") for col in TestGlossaryImport._FIELDNAMES})

    def test_import_idempotent_ner(self, tmp_path: Path):
        """同书导入重套 NER 冪等：跑两次 → manual dict / ner_candidates.csv 状态一致。"""
        from trans_novel.cli import _import_candidates

        run_dir = str(tmp_path)
        db_path = str(tmp_path / "glossary.db")
        manifest = {"chapters": [{"index": 0}]}
        with open(tmp_path / "manifest.json", "w", encoding="utf-8") as f:
            json.dump(manifest, f)
        (tmp_path / "chapters").mkdir()
        ch0 = {
            "index": 0,
            "title": "第1章",
            "segments": [
                {"index": 0, "source": "大海渡在教室。"},
                {"index": 1, "source": "大海渡回家了。"},
            ],
        }
        with open(tmp_path / "chapters" / "ch0.json", "w", encoding="utf-8") as f:
            json.dump(ch0, f, ensure_ascii=False)
        (tmp_path / "nlp").mkdir()
        sidecar = {
            "chapter": 0,
            "analyzer_id": "test",
            "source_digest": "x",
            "segments": [
                {"index": 0, "tok": ["大海渡", "在", "教室", "。"], "pos": [], "ner": []},
                {"index": 1, "tok": ["大海渡", "回", "家", "了", "。"], "pos": [], "ner": []},
            ],
        }
        with open(tmp_path / "nlp" / "ch0.nlp.json", "w", encoding="utf-8") as f:
            json.dump(sidecar, f, ensure_ascii=False)

        # 候选 CSV（含 idx 栏位 0:0:1;0:1:1）
        import_csv = str(tmp_path / "import.csv")
        self._write_candidate_csv(
            import_csv,
            [
                {
                    "term": "大海渡",
                    "target": "大海渡",
                    "reading": "",
                    "type": "PERSON",
                    "subtype": "",
                    "gender": "女",
                    "aliases": "",
                    "note": "主角",
                    "status": "ok",
                    "extra": "",
                    "alias_to": "",
                    "keep": "1",
                    "idx": "0:0:1;0:1:1",
                }
            ],
        )
        with open(import_csv, encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))

        store = GlossaryStore(db_path)
        # 第一次导入
        up1, ner1, nodb1, coll1, skip1 = _import_candidates(rows, run_dir, store)
        assert up1 == 1
        assert ner1 == 2
        with open(os.path.join(run_dir, "nlp_dict.manual.json"), encoding="utf-8") as f:
            manual1 = json.load(f)
        with open(os.path.join(run_dir, "ner_candidates.csv"), encoding="utf-8", newline="") as f:
            ner_csv1 = list(csv.DictReader(f))
        # 第二次导入（相同 rows）→ 冪等
        up2, ner2, nodb2, coll2, skip2 = _import_candidates(rows, run_dir, store)
        with open(os.path.join(run_dir, "nlp_dict.manual.json"), encoding="utf-8") as f:
            manual2 = json.load(f)
        with open(os.path.join(run_dir, "ner_candidates.csv"), encoding="utf-8", newline="") as f:
            ner_csv2 = list(csv.DictReader(f))
        # 冪等：两次状态一致
        assert manual1 == manual2, "manual dict 应冪等"
        assert ner_csv1 == ner_csv2, "ner_candidates.csv 应冪等"
        store.close()

    def test_to_candidate_merges_without_db(self, tmp_path: Path):
        """--to-candidate：合并进目标书候选清单，不写 db（db 条目数不变）。"""
        from trans_novel.cli import _merge_candidates_to_target

        db_path = str(tmp_path / "glossary.db")
        store = GlossaryStore(db_path)
        store.upsert_term(GlossaryTerm(source="既有", target="既有譯法"))
        count_before = len(store.all_terms())

        # 目标书既有候选 CSV
        target_csv = str(tmp_path / "glossary_candidates.csv")
        self._write_candidate_csv(
            target_csv,
            [
                {
                    "term": "既有",
                    "target": "既有譯法",
                    "reading": "",
                    "type": "PERSON",
                    "subtype": "",
                    "gender": "",
                    "aliases": "",
                    "note": "",
                    "status": "ok",
                    "extra": "",
                    "alias_to": "",
                    "keep": "1",
                    "idx": "",
                }
            ],
        )

        # 导入行（来自另一本书）：新術語（追加）+ 既有（覆盖既有行）
        import_rows = [
            {
                "term": "新術語",
                "target": "新譯法",
                "reading": "",
                "type": "TERM",
                "subtype": "",
                "gender": "",
                "aliases": "",
                "note": "",
                "status": "ok",
                "extra": "",
                "alias_to": "",
                "keep": "0",
                "idx": "",
            },
            {
                "term": "既有",
                "target": "新譯法2",
                "reading": "",
                "type": "PERSON",
                "subtype": "",
                "gender": "",
                "aliases": "",
                "note": "",
                "status": "ok",
                "extra": "",
                "alias_to": "",
                "keep": "1",
                "idx": "",
            },
        ]
        count = _merge_candidates_to_target(import_rows, target_csv)
        assert count == 2
        # 目标 CSV 合并结果：既有行被覆盖 + 新術語追加
        with open(target_csv, encoding="utf-8", newline="") as f:
            merged = list(csv.DictReader(f))
        terms = {r["term"] for r in merged}
        assert "新術語" in terms
        jiyou = next(r for r in merged if r["term"] == "既有")
        assert jiyou["target"] == "新譯法2"
        # db 未变（to-candidate 不写 db）
        assert len(store.all_terms()) == count_before
        store.close()


class TestIntegration:
    """Step 7: 整合測（端到端流程）。"""

    def test_end_to_end(self, tmp_path: Path):
        """export → mark → fix_all → retire 全流程（用臨時目錄，不污染正式狀態）。"""
        run_dir = str(tmp_path)
        db_path = str(tmp_path / "glossary.db")

        # 造最小狀態：character.json + term.json + canonical.json + manifest.json + chapters
        char_data = {"0": [{"source": "大海渡", "target": "大海渡", "gender": "女"}]}
        with open(tmp_path / "character.json", "w", encoding="utf-8") as f:
            json.dump(char_data, f, ensure_ascii=False)
        term_data = {"0": [{"source": "全裸生活", "target": "全裸生活", "type": "CONCEPT"}]}
        with open(tmp_path / "term.json", "w", encoding="utf-8") as f:
            json.dump(term_data, f, ensure_ascii=False)
        canon_data = {
            "version": 1,
            "characters": {"大海渡幸代": {"aliases": ["大海渡"], "manual": False}},
            "terms": {},
        }
        with open(tmp_path / "canonical.json", "w", encoding="utf-8") as f:
            json.dump(canon_data, f, ensure_ascii=False)
        # R3：角色 master 在 analysis.json（strict gate 要求 master 已註冊）
        with open(tmp_path / "analysis.json", "w", encoding="utf-8") as f:
            json.dump(
                {
                    "characters": [
                        {"source": "大海渡幸代", "aliases": ["大海渡"], "manual": False},
                    ]
                },
                f,
                ensure_ascii=False,
            )
        # manifest + chapters（供 grep_term 掃段）
        manifest = {"chapters": [{"index": 0}]}
        with open(tmp_path / "manifest.json", "w", encoding="utf-8") as f:
            json.dump(manifest, f)
        # 造 ch0.json 含大海渡
        ch0 = {
            "index": 0,
            "title": "第1章",
            "segments": [
                {"index": 0, "source": "大海渡在教室。"},
                {"index": 1, "source": "大海渡幸代教授到了。"},
            ],
        }
        (tmp_path / "chapters").mkdir(exist_ok=True)
        with open(tmp_path / "chapters" / "ch0.json", "w", encoding="utf-8") as f:
            json.dump(ch0, f, ensure_ascii=False)

        # 1. export
        csv_path = export_candidates(run_dir, db_path)
        assert os.path.isfile(csv_path)

        # 2. mark all nonreviewed
        store = GlossaryStore(db_path)
        count = store.mark_all_nonreviewed()
        assert count == 0  # 新 DB 無條目，count=0 合法

        # 先 upsert 一些條目
        store.upsert_term(GlossaryTerm(source="大海渡", target="大海渡", type="PERSON"))
        store.upsert_term(GlossaryTerm(source="大海渡幸代", target="大海渡幸代", type="PERSON"))
        count = store.mark_all_nonreviewed()
        assert count == 2

        # 3. grep
        occs = grep_term("大海渡", run_dir, skip_reviewed=True)
        assert len(occs) == 2  # ch0 seg0 + seg1

        # 4. fix_all
        result = fix_all(
            store,
            term="大海渡女史",
            type="PERSON",
            note="大海渡幸代 變體",
            alias_to="大海渡幸代",
            run_dir=run_dir,
        )
        assert result.upsert_result == "inserted"
        assert result.keep_set is False
        assert result.canonical_updated is True

        # 6. retire
        retired = retire_unreviewed(store)
        # R2：fix_all 不設 keep → 三條目全 keep=0、無未決衝突 → 全退
        assert retired == 3
        assert store.get_term("大海渡").status == "retired"
        assert store.get_term("大海渡女史").status == "retired"
        assert store.get_term("大海渡幸代").status == "retired"
        store.close()
