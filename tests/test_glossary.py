"""术语库测试。"""

from __future__ import annotations

import os
import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

from trans_novel.agents import prompts as prompts_mod
from trans_novel.agents.analyzer import Analyzer
from trans_novel.glossary.store import (
    LANGUAGE_PAIR_RULES,
    TERM_TYPE_PRIMARY_ORDER,
    TERM_TYPE_PRIMARY_SET,
    TERM_TYPE_RIGID_SET,
    TYPE_APPELLATION_LEGACY,
    TYPE_PERSON,
    TYPE_TERM,
    GlossaryStore,
    GlossaryTerm,
    _contains_kana,
    binding_of,
    source_matches_text,
    validate_target_for_pair,
)


class TestGlossary(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = GlossaryStore(os.path.join(self.tmp.name, "g.db"))

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_insert_and_lookup(self):
        r = self.store.upsert_term(
            GlossaryTerm(
                source="綾小路",
                target="绫小路",
                type=TYPE_PERSON,
                gender="男",
                aliases=["綾小路くん"],
                reading="あやのこうじ",
            ),
            chapter=0,
        )
        self.assertEqual(r, "inserted")
        t = self.store.get_term("綾小路")
        assert t is not None
        self.assertEqual(t.target, "绫小路")
        self.assertEqual(t.gender, "男")

    def test_terms_active_excludes_retired(self):
        """terms_active / load_active_readonly 排除 status='retired'（供翻译注入与审校扫描）。"""
        self.store.upsert_term(
            GlossaryTerm(source="alive", target="活", type=TYPE_TERM), chapter=0
        )
        self.store.upsert_term(
            GlossaryTerm(source="dead", target="死", type=TYPE_TERM), chapter=0
        )
        self.store.retire_term("dead")
        self.assertEqual({t.source for t in self.store.terms_active()}, {"alive"})
        # all_terms 仍含 retired（供 glossary list / purge）
        self.assertEqual({t.source for t in self.store.all_terms()}, {"alive", "dead"})
        db_path = os.path.join(self.tmp.name, "g.db")
        self.assertEqual(
            {t.source for t in GlossaryStore.load_active_readonly(db_path)}, {"alive"}
        )

    def test_set_term_field_overrides(self):
        """Q6（2026-08-15）：glossary set 顯式覆寫字段（不 COALESCE、不衝突）。"""
        self.store.upsert_term(
            GlossaryTerm(source="綾小路", target="绫小路", type=TYPE_PERSON, gender="男"),
            chapter=0,
        )
        self.assertTrue(self.store.set_term_field("綾小路", "gender", "女"))
        t = self.store.get_term("綾小路")
        assert t is not None
        self.assertEqual(t.gender, "女")
        # 覆寫 target 不觸發 conflict（upsert 語意不同：set 直接改）
        self.assertTrue(self.store.set_term_field("綾小路", "target", "绫小路同学"))
        assert (t2 := self.store.get_term("綾小路")) is not None
        self.assertEqual(t2.target, "绫小路同学")
        self.assertEqual(t2.status, "ok")

    def test_set_term_field_validates_gender(self):
        """gender 值域：男/女/未知；其他值 → ValueError（不寫入）。"""
        self.store.upsert_term(
            GlossaryTerm(source="綾小路", target="绫小路", gender="男"), chapter=0
        )
        with self.assertRaisesRegex(ValueError, "invalid_gender"):
            self.store.set_term_field("綾小路", "gender", "其他")
        with self.assertRaisesRegex(ValueError, "invalid_field"):
            self.store.set_term_field("綾小路", "bogus", "x")
        t = self.store.get_term("綾小路")
        assert t is not None
        self.assertEqual(t.gender, "男")  # 未變

    def test_set_term_field_missing_term_returns_false(self):
        """source 不存在 → False（不寫入）。"""
        self.assertFalse(self.store.set_term_field("不存在", "gender", "女"))

    def test_set_term_field_validates_target_pair_rule(self):
        """#1：glossary set --field target 走 pair validator，dirty target 拒收不寫入。"""
        self.store.upsert_term(
            GlossaryTerm(source="綾小路", target="绫小路", type=TYPE_PERSON), chapter=0
        )
        with self.assertRaisesRegex(ValueError, "invalid_term_target_rule"):
            self.store.set_term_field("綾小路", "target", "綾小路（あやの）")
        t = self.store.get_term("綾小路")
        assert t is not None
        self.assertEqual(t.target, "绫小路")  # 原值不變

    def test_resolve_term_validates_target_pair_rule(self):
        """#1：resolve_term（人工裁定）也過 pair validator，dirty target 拒收。"""
        self.store.upsert_term(
            GlossaryTerm(source="綾小路", target="绫小路", type=TYPE_PERSON), chapter=0
        )
        with self.assertRaisesRegex(ValueError, "invalid_term_target_rule"):
            self.store.resolve_term("綾小路", "綾小路（あやの）")
        t = self.store.get_term("綾小路")
        assert t is not None
        self.assertEqual(t.status, "ok")  # 未變

    def test_validate_term_input_source_control_char_runs_with_empty_target(self):
        """#2：source 控制字元檢查與 target 是否為空無關（source_only 也查）。"""
        # 空 target（source_only）但 source 含控制字元 → 仍拒收
        dirty = GlossaryTerm(
            source="壞\x00名", target="", type="TERM", status="source_only"
        )
        with self.assertRaisesRegex(ValueError, "invalid_term_control_char"):
            self.store.validate_term_input(dirty, origin="manual")
        # 非空 target 但 source 含控制字元 → 同樣拒收
        dirty2 = GlossaryTerm(source="壞\x00名", target="好譯", type="TERM")
        with self.assertRaisesRegex(ValueError, "invalid_term_control_char"):
            self.store.validate_term_input(dirty2, origin="manual")

    def test_terms_in_text_matches_alias(self):
        self.store.upsert_term(
            GlossaryTerm(source="綾小路", target="绫小路", aliases=["綾小路くん"])
        )
        hits = self.store.terms_in_text("「おはよう、綾小路くん」と堀北が言った。")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].source, "綾小路")

    def test_terms_in_text_normalizes_case_and_character_width(self):
        self.store.upsert_term(GlossaryTerm(source="OpenAI", target="开放人工智能"))
        self.store.upsert_term(GlossaryTerm(source="ＡＢＣ", target="ABC 组织"))

        hits = self.store.terms_in_text("openai 与 ABC")

        self.assertEqual(
            {term.source for term in hits},
            {"OpenAI", "ＡＢＣ"},
        )

    def test_terms_in_skips_provisional_keeps_ok_and_conflict(self):
        """orphan PROVISIONAL（抽样草稿）不注入；ok/conflict 照常注入。

        书级 reduce FINAL 后，剩余 provisional = 未被书级确认的 orphan 草稿，
        不得当有效译名注入翻译 prompt。all_terms 仍保留供 review。
        """
        self.store.upsert_term(GlossaryTerm(source="草稿君", target="草稿", status="provisional"))
        self.store.upsert_term(GlossaryTerm(source="确认君", target="确认", status="ok"))
        self.store.upsert_term(GlossaryTerm(source="冲突君", target="现译", status="conflict"))

        hits = self.store.terms_in_text("草稿君 确认君 冲突君 出现了。")
        self.assertEqual({t.source for t in hits}, {"确认君", "冲突君"})

        # 直接走 terms_in（预取快照路径）同语意
        hits2 = self.store.terms_in(self.store.all_terms(), "草稿君 确认君 冲突君 出现了。")
        self.assertEqual({t.source for t in hits2}, {"确认君", "冲突君"})

        # all_terms 仍保留 provisional（供 glossary list 检视 / resolve 收敛）
        all_sources = {t.source for t in self.store.all_terms()}
        self.assertIn("草稿君", all_sources)

    def test_ascii_source_match_respects_word_boundaries(self):
        self.assertTrue(source_matches_text("Ann", "Ann opened the door."))
        self.assertTrue(source_matches_text("ANN", "ann opened the door."))
        self.assertFalse(source_matches_text("Ann", "Anna opened the door."))

    def test_cyrillic_source_match_respects_word_boundaries(self):
        self.assertTrue(source_matches_text("гад", "Этот гад снова пришёл."))
        self.assertFalse(source_matches_text("гад", "Этот гадкий человек снова пришёл."))

    def test_appellation_does_not_match_bare_name_alias(self):
        self.store.upsert_term(
            GlossaryTerm(
                source="夏帆ちゃん",
                target="小夏帆",
                type=TYPE_APPELLATION_LEGACY,
                aliases=["夏帆"],
            )
        )
        self.assertEqual(self.store.terms_in_text("夏帆は窓の外を見た。"), [])
        hits = self.store.terms_in_text("「夏帆ちゃん」と母親が言った。")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].source, "夏帆ちゃん")

    def test_terms_in_drops_pronoun_and_single_char_alias_keys(self):
        """10-24 匹配面止血：代詞/單字 alias 鍵不觸發注入；source 本體不受限。"""
        self.store.upsert_term(
            GlossaryTerm(
                source="小杰", target="小傑", type=TYPE_PERSON,
                aliases=["我", "唐智杰"],
            )
        )
        self.store.upsert_term(
            GlossaryTerm(source="香肩", target="香肩", aliases=["肩"])
        )
        self.store.upsert_term(
            GlossaryTerm(source="John", target="約翰", aliases=["He"])
        )
        # 全文只有代詞/單字：都不該命中
        self.assertEqual(self.store.terms_in_text("我一個人走在路上。"), [])
        self.assertEqual(self.store.terms_in_text("He opened the door."), [])
        # source 本體出現即命中，不受 alias 規則影響
        hits = self.store.terms_in_text("小杰站在香肩旁邊。")
        self.assertEqual({t.source for t in hits}, {"小杰", "香肩"})
        hits = self.store.terms_in_text("John opened the door.")
        self.assertEqual({t.source for t in hits}, {"John"})
        # 合法多字 alias 照常觸發
        hits = self.store.terms_in_text("唐智杰笑了。")
        self.assertEqual({t.source for t in hits}, {"小杰"})

    def test_recurring_terms_require_two_full_text_occurrences(self):
        terms = [
            GlossaryTerm(source="唯一术语", target="Unique"),
            GlossaryTerm(source="重复术语", target="Repeated"),
            GlossaryTerm(
                source="AliasCanonical",
                target="Alias",
                aliases=["别名"],
            ),
            GlossaryTerm(
                source="夏帆ちゃん",
                target="小夏帆",
                type=TYPE_APPELLATION_LEGACY,
                aliases=["夏帆"],
            ),
        ]
        corpus = "唯一术语。重复术语再次成为重复术语。别名先来，别名再来。夏帆出现两次，夏帆。"

        recurring = GlossaryStore.recurring_terms(terms, corpus)

        self.assertEqual(
            {term.source for term in recurring},
            {"重复术语", "AliasCanonical"},
        )

        overlapping_alias = GlossaryTerm(
            source="夏帆",
            target="Kaho",
            aliases=["夏帆ちゃん"],
        )
        self.assertEqual(
            GlossaryStore.recurring_terms(
                [overlapping_alias],
                "夏帆ちゃん只在全文出现一次。",
            ),
            [],
        )

        cyrillic = GlossaryTerm(source="гад", target="畜生")
        self.assertEqual(
            GlossaryStore.recurring_terms(
                [cyrillic],
                "Один гад ушёл, но гадкий человек остался гадким.",
            ),
            [],
        )
        self.assertEqual(
            GlossaryStore.recurring_terms(
                [cyrillic],
                "Один гад ушёл, затем другой гад пришёл.",
            ),
            [cyrillic],
        )

    def test_conflict_keeps_current_until_resolved(self):
        self.store.upsert_term(GlossaryTerm(source="堀北", target="堀北"), chapter=0)
        # 提交不同译法：保留当前译法并记录候选项。
        r = self.store.upsert_term(GlossaryTerm(source="堀北", target="掘北"), chapter=1)
        self.assertEqual(r, "conflict")
        term = self.store.get_term("堀北")
        assert term is not None
        self.assertEqual(term.target, "堀北")
        self.assertEqual(len(self.store.open_conflicts()), 1)

        self.assertTrue(self.store.resolve_term("堀北", "掘北"))
        self.store.mark_conflicts_resolved("堀北")
        term = self.store.get_term("堀北")
        assert term is not None
        self.assertEqual(term.target, "掘北")
        self.assertEqual(term.status, "ok")
        self.assertEqual(self.store.open_conflicts(), [])

    def test_validate_term_input_rejects_invalid_fields_and_cleans_aliases(self):
        with self.assertRaisesRegex(ValueError, "invalid_term_source_length"):
            self.store.validate_term_input(GlossaryTerm(source="x" * 65, target="译名"))
        with self.assertRaisesRegex(ValueError, "invalid_term_control_char"):
            self.store.validate_term_input(GlossaryTerm(source="原\x00文", target="译名"))

        term = self.store.validate_term_input(
            GlossaryTerm(
                source="堀北",
                target="堀北",
                aliases=["堀北", "堀北", "堀北\x00", "x" * 65, "堀北さん"],
            ),
            source_text="堀北在教室。",
            origin="extractor",
        )

        self.assertEqual(term.aliases, ["堀北", "堀北さん"])

    def test_validate_term_claim_normalizes_out_of_whitelist_type(self):
        # R1（08-25-glossary-extract-gates）：白名单外 type（幻觉值）归一到「术语」，
        # 不丢整条有效术语；白名单内 type 保持不变。
        normalized = self.store.validate_term_claim(
            GlossaryTerm(source="x動作", target="译", type="動作"),
            writer="extractor",
            expected_source="x動作",
            source_evidence="x動作出现。",
        )
        self.assertEqual(normalized.type, TYPE_TERM)

        # 大写/异形幻觉值同样归一
        hallucinated = self.store.validate_term_claim(
            GlossaryTerm(source="y招", target="译", type="METAPHER"),
            writer="extractor",
            expected_source="y招",
            source_evidence="y招出现。",
        )
        self.assertEqual(hallucinated.type, TYPE_TERM)

        # 白名单内 type 原样保留
        kept = self.store.validate_term_claim(
            GlossaryTerm(source="z人物", target="译", type=TYPE_PERSON),
            writer="extractor",
            expected_source="z人物",
            source_evidence="z人物出现。",
        )
        self.assertEqual(kept.type, TYPE_PERSON)

        # SSOT 顺序集合与 frozenset 一致，且「TERM」必在新词表白名单内
        self.assertEqual(set(TERM_TYPE_PRIMARY_ORDER), set(TERM_TYPE_PRIMARY_SET))
        self.assertIn(TYPE_TERM, TERM_TYPE_PRIMARY_SET)

    def test_idiom_type_is_in_whitelist_and_preserved(self):
        # 09-05-glossary-idiom-split：IDIOM 入白名單，_normalize_term_type 原樣保留。
        self.assertIn("IDIOM", TERM_TYPE_PRIMARY_SET)
        kept = self.store.validate_term_claim(
            GlossaryTerm(
                source="快楽の電気椅子",
                target="快樂電椅",
                type="IDIOM",
                type_secondary="metaphor",
            ),
            writer="manual",
        )
        self.assertEqual(kept.type, "IDIOM")
        self.assertEqual(kept.type_secondary, "metaphor")

    def test_foreign_lang_missing_orig_spelling_rejected(self):
        # 09-05-glossary-idiom-split Q2：FOREIGN_LANG 缺 `原語:` 原字拼寫 → 拒收。
        with self.assertRaisesRegex(ValueError, "missing_orig_spelling"):
            self.store.validate_term_claim(
                GlossaryTerm(source="オナニー", target="自慰", type="FOREIGN_LANG"),
                writer="manual",
            )

    def test_foreign_lang_with_orig_spelling_passes(self):
        # 有 `原語:` 標記 → 放行（note 保留原字拼寫，不截斷）。
        ok = self.store.validate_term_claim(
            GlossaryTerm(
                source="オナニー",
                target="自慰",
                type="FOREIGN_LANG",
                note="原語: 英語 onanism。片假名轉寫。",
            ),
            writer="manual",
        )
        self.assertEqual(ok.type, "FOREIGN_LANG")
        self.assertIn("原語:", ok.note)

    def test_concurrent_upserts_make_one_atomic_conflict_decision(self):
        path = os.path.join(self.tmp.name, "concurrent.db")
        initial = GlossaryStore(path)
        initial.close()
        barrier = threading.Barrier(2)

        def write(target: str) -> str:
            store = GlossaryStore(path)
            try:
                barrier.wait()
                return store.upsert_term(GlossaryTerm(source="Name", target=target), chapter=1)
            finally:
                store.close()

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(write, ["译名甲", "译名乙"]))

        check = GlossaryStore(path)
        try:
            self.assertCountEqual(results, ["inserted", "conflict"])
            self.assertEqual(len(check.all_terms()), 1)
            self.assertEqual(len(check.open_conflicts()), 1)
        finally:
            check.close()

    def test_opening_store_preserves_legacy_translation_memory_table(self):
        # 构造 GlossaryStore 不得有破坏性副作用：只读路径（review 等）也会打开
        # 术语库，遗留 translation_memory 表必须原样保留。
        self.store.close()
        with closing(sqlite3.connect(self.store.db_path)) as conn:
            conn.execute(
                """CREATE TABLE translation_memory (
                    source_hash TEXT PRIMARY KEY,
                    source_text TEXT NOT NULL,
                    target_text TEXT NOT NULL
                )"""
            )
            conn.execute("INSERT INTO translation_memory VALUES ('hash', 'source', 'target')")
            conn.commit()

        self.store = GlossaryStore(self.store.db_path)
        row = self.store.conn.execute(
            """SELECT 1 FROM sqlite_master
               WHERE type='table' AND name='translation_memory'"""
        ).fetchone()
        self.assertIsNotNone(row)

    def test_stats(self):
        self.store.upsert_term(GlossaryTerm(source="A", target="甲"))
        s = self.store.stats()
        self.assertEqual(s, {"terms": 1, "open_conflicts": 0})

    def test_validate_term_input_rejects_kana_target(self):
        # v2（08-26-term-write-boundary-sanitize）：target 含日文/混寫直接拒收，
        # 不淨化、不猜測。リモコン 展開成 テレビリモコン → 含假名 → 拒收。
        with self.assertRaisesRegex(ValueError, "invalid_term_target_rule"):
            self.store.validate_term_input(
                GlossaryTerm(source="リモコン", target="テレビリモコン", type="物品")
            )

    def test_validate_term_input_rejects_pure_kana_even_for_speech_type(self):
        # 硬規（v2）：target 不得含日文/混寫，無白名單例外；純假名「うん」拒收。
        with self.assertRaisesRegex(ValueError, "invalid_term_target_rule"):
            self.store.validate_term_input(
                GlossaryTerm(source="うん", target="うん", type="口癖")
            )

    def test_validate_term_input_rejects_mixed_target(self):
        # 混寫 target（含假名括註）整條拒收，不淨化為括號內中文。
        with self.assertRaisesRegex(ValueError, "invalid_term_target_rule"):
            self.store.validate_term_input(
                GlossaryTerm(
                    source="ちんこ",
                    target="ちんこ（陰莖）",
                    type="BODY_PART",
                    type_secondary="speech_habit",
                )
            )

    def test_validate_term_input_rejects_mixed_target_any_secondary(self):
        # type_secondary 非受控子類型同樣拒收（硬規無例外）。
        with self.assertRaisesRegex(ValueError, "invalid_term_target_rule"):
            self.store.validate_term_input(
                GlossaryTerm(
                    source="チンコ",
                    target="チンコ（陰莖）",
                    type="BODY_PART",
                    type_secondary="clothing",
                )
            )

    def test_validate_target_for_pair_negative_fixtures(self):
        # state 實證 7 條污染 fixture 全部 reject（v2：拒收而非猜測淨化）。
        rules = LANGUAGE_PAIR_RULES["ja->zh-TW"]
        fixtures = [
            "媒體（マスコミ）",
            "サラリーマン（上班族）",
            "ハーレム／後宮",
            "食衣病毒（通稱「服食ウイルス」）",
            "莉々子",
            "与野莉々子",
            "研討課／ゼミ",
        ]
        for raw in fixtures:
            self.assertIsNotNone(
                validate_target_for_pair(raw, rules), raw
            )

    def test_validate_target_for_pair_positive(self):
        # 純中文 / 空 target（source_only）/ 長音符「ー」豁免 均 valid。
        rules = LANGUAGE_PAIR_RULES["ja->zh-TW"]
        for raw in ["冰箱", "部室（社團室）", "小夏帆", "ー", ""]:
            self.assertIsNone(validate_target_for_pair(raw, rules), raw)

    def test_upsert_term_rejects_invalid_target(self):
        # upsert_term 對違規 target 直接回 "rejected"，不寫入。
        r = self.store.upsert_term(
            GlossaryTerm(source="媒體", target="媒體（マスコミ）", type="TERM")
        )
        self.assertEqual(r, "rejected")
        self.assertIsNone(self.store.get_term("媒體"))

    def test_upsert_term_source_only_empty_target(self):
        # 空 target 合法（source_only 條目），status 寫入 source_only。
        r = self.store.upsert_term(
            GlossaryTerm(source="X僅源", target="", status="source_only", type="TERM")
        )
        self.assertEqual(r, "inserted")
        t = self.store.get_term("X僅源")
        self.assertIsNotNone(t)
        self.assertEqual(t.status, "source_only")
        self.assertEqual(t.target, "")

    def test_validate_term_input_allows_plain_chinese_target(self):
        term = self.store.validate_term_input(
            GlossaryTerm(source="遙控器", target="遙控器", type="物品")
        )
        self.assertEqual(term.target, "遙控器")

    def test_contains_kana_edge_cases(self):
        # 平假名 / 片假名 / ヴ 命中
        self.assertTrue(_contains_kana("テレビリモコン"))
        self.assertTrue(_contains_kana("おっぱい"))
        self.assertTrue(_contains_kana("ヴァイス"))
        # 長音符「ー」單獨不出現其它假名時不誤判
        self.assertFalse(_contains_kana("ー"))
        self.assertFalse(_contains_kana("部室（社團室）"))
        self.assertFalse(_contains_kana("原子筆"))

    def test_glossary_term_type_secondary_roundtrip(self):
        # INSERT 写入 type_secondary，from_row 还原。
        self.store.upsert_term(
            GlossaryTerm(
                source="冷蔵庫",
                target="冰箱",
                type="ITEM",
                type_secondary="家電",
            ),
            chapter=1,
        )
        got = self.store.get_term("冷蔵庫")
        self.assertIsNotNone(got)
        self.assertEqual(got.type, "ITEM")
        self.assertEqual(got.type_secondary, "家電")

    def test_upsert_term_normalizes_legacy_type_to_term(self):
        # P1-4a：白名單外 type（舊中文 enum/幻覺 enum）归一到 TYPE_TERM（SSOT _normalize_term_type）。
        self.store.upsert_term(
            GlossaryTerm(source="組織", target="組織", type="组织")
        )
        self.assertEqual(self.store.get_term("組織").type, "TERM")
        # 空 type 亦归 TYPE_TERM
        self.store.upsert_term(GlossaryTerm(source="空", target="空", type=""))
        self.assertEqual(self.store.get_term("空").type, "TERM")
        # 合法 type 原样保留
        self.store.upsert_term(GlossaryTerm(source="冷蔵庫", target="冰箱", type="ITEM"))
        self.assertEqual(self.store.get_term("冷蔵庫").type, "ITEM")

    def test_upsert_term_final_replaces_type(self):
        # P1-4b：provisional 抽樣熱身 type=TERM，書級最終 type=ITEM → 落庫 ITEM。
        self.store.upsert_term(
            GlossaryTerm(source="ゼミ", target="研讨课", type="TERM", status="provisional")
        )
        self.store.upsert_term(
            GlossaryTerm(source="ゼミ", target="研讨课", type="CONCEPT", status="ok"),
            replace_provisional=True,
        )
        self.assertEqual(self.store.get_term("ゼミ").type, "CONCEPT")

    def test_binding_of_rigid_and_anchor_split(self):
        # 10-28-glossary-binding-tier：專名硬錨 / 描述性語義錨，確定性純函數。
        rigid_expected = {
            "PERSON", "GPE", "ORG", "LOCATION", "FAC", "LOC",
            "WORK_OF_ART", "EVENT", "NORP", "SETTING",
        }
        self.assertEqual(set(TERM_TYPE_RIGID_SET), rigid_expected)
        # rigid 集合必為白名單子集（單一來源，禁止第二份清單）
        self.assertTrue(TERM_TYPE_RIGID_SET <= TERM_TYPE_PRIMARY_SET)
        for t in TERM_TYPE_PRIMARY_ORDER:
            want = "rigid" if t in rigid_expected else "anchor"
            self.assertEqual(binding_of(t), want, t)
        # legacy 四型與白名單外／異常值 safe default 落 anchor
        for t in ("称谓", "敬称", "口癖", "固定表达", "亂入的幻覺型", "", "person"):
            self.assertEqual(binding_of(t), "anchor", t)

    def test_render_glossary_binding_sections(self):
        # 10-28-glossary-binding-tier A2：混合集兩段、rigid 在前；單類不出空段標題；空集不變。
        rigid_h = prompts_mod.GLOSSARY_RIGID_HEADER
        anchor_h = prompts_mod.GLOSSARY_ANCHOR_HEADER
        mixed = prompts_mod.render_glossary([
            GlossaryTerm(source="擬聲", target="咕嚕", type="TERM"),
            GlossaryTerm(source="波多江", target="波多江", type="PERSON"),
            GlossaryTerm(source="擬聲", target="咕嚕2", type="TERM"),  # 去重仍按首現
        ])
        self.assertIn(rigid_h, mixed)
        self.assertIn(anchor_h, mixed)
        self.assertLess(mixed.index(rigid_h), mixed.index(anchor_h))
        self.assertLess(mixed.index("波多江 →"), mixed.index(anchor_h))
        self.assertEqual(mixed.count("擬聲 →"), 1)
        self.assertNotIn("咕嚕2", mixed)

        only_rigid = prompts_mod.render_glossary(
            [GlossaryTerm(source="波多江", target="波多江", type="PERSON")]
        )
        self.assertIn(rigid_h, only_rigid)
        self.assertNotIn(anchor_h, only_rigid)

        only_anchor = prompts_mod.render_glossary(
            [GlossaryTerm(source="擬聲", target="咕嚕", type="TERM")]
        )
        self.assertIn(anchor_h, only_anchor)
        self.assertNotIn(rigid_h, only_anchor)

        self.assertEqual(prompts_mod.render_glossary([]), "（暂无）")

    def test_render_glossary_full_field_export(self):
        # 09-06-glossary-dump-trim 返工（0906-1114）：有值必 export，不分 type 门控。
        # 行格式：- source → target(type；读音:R；性别:G；子类型:S；备注:N；状态:冲突)[别名: a, b]
        # 空值整段省略；label 全词中文；provenance/keep/first_chapter/updated_at 永不进 prompt。

        # 1) 无门控：CONCEPT 带 gender/note/subtype 也渲染
        out = prompts_mod.render_glossary([
            GlossaryTerm(source="ゼミ", target="研讨课", type="CONCEPT",
                         gender="男", note="大学ゼミナール", type_secondary="academic"),
        ])
        self.assertIn("研讨课(CONCEPT；性别:男；子类型:academic；备注:大学ゼミナール)", out)

        # 2) 空值省略：无 reading/gender/note/subtype 时只留 type
        out2 = prompts_mod.render_glossary([
            GlossaryTerm(source="冷蔵庫", target="冰箱", type="ITEM"),
        ])
        self.assertIn("冰箱(ITEM)", out2)
        self.assertNotIn("；", out2)

        # 3) conflict 单标记
        out3 = prompts_mod.render_glossary([
            GlossaryTerm(source="与野", target="静音", type="PERSON", status="conflict"),
        ])
        self.assertIn("状态:冲突", out3)
        # ok 不标状态
        out4 = prompts_mod.render_glossary([
            GlossaryTerm(source="波多江", target="波多江", type="PERSON", status="ok"),
        ])
        self.assertNotIn("状态", out4)

        # 4) 真实实例（research/real-state-evidence.md:87-106）
        out5 = prompts_mod.render_glossary([
            GlossaryTerm(source="波多江", target="波多江", type="PERSON",
                         reading="はたえ", gender="男",
                         aliases=["俺", "波多江くん", "波多江秀一", "秀一", "秀一くん"]),
        ])
        self.assertIn("波多江(PERSON；读音:はたえ；性别:男)", out5)
        self.assertIn("[别名: 俺, 波多江くん, 波多江秀一, 秀一, 秀一くん]", out5)

        out6 = prompts_mod.render_glossary([
            GlossaryTerm(source="プロパガンダ", target="宣傳", type="FOREIGN_LANG",
                         note="原語: 英語 propaganda"),
        ])
        self.assertIn("宣傳(FOREIGN_LANG；备注:原語: 英語 propaganda)", out6)

        out7 = prompts_mod.render_glossary([
            GlossaryTerm(source="ハーレム乱交三昧", target="群交三昧", type="IDIOM",
                         type_secondary="cultural_ref"),
        ])
        self.assertIn("群交三昧(IDIOM；子类型:cultural_ref)", out7)

        # 5) 永不渲染字段
        out8 = prompts_mod.render_glossary([
            GlossaryTerm(source="テスト", target="测试", type="TERM",
                         provenance="auto", keep=True, first_chapter=3),
        ])
        self.assertNotIn("auto", out8)
        self.assertNotIn("first_chapter", out8)
        self.assertNotIn("updated_at", out8)

    def test_render_glossary_note_truncation(self):
        # R1：dump 行 note 超過 24 字截斷補『…』（INPUT 側，extractor 端 note_max_len=24）。
        long_note = "本批出現於「處子陰核」「幽谷深處的陰核」，全書須與「陰蒂」保持一致"  # 33 字 > 24
        short_note = "簡短"  # 2 字 ≤ 24

        # 1) note_max_len=24：長 note 截斷補『…』
        out = prompts_mod.render_glossary(
            [GlossaryTerm(source="陰核", target="陰核", type="TERM", note=long_note)],
            note_max_len=24,
        )
        self.assertIn(f"备注:{long_note[:24]}…", out)
        self.assertNotIn(f"备注:{long_note})", out)

        # 2) 短 note 不截斷
        out2 = prompts_mod.render_glossary(
            [GlossaryTerm(source="冰箱", target="冰箱", type="TERM", note=short_note)],
            note_max_len=24,
        )
        self.assertIn(f"备注:{short_note})", out2)
        self.assertNotIn("…", out2)

        # 3) note_max_len=None（默認）：後向相容，note 全文保留
        out3 = prompts_mod.render_glossary(
            [GlossaryTerm(source="陰核", target="陰核", type="TERM", note=long_note)],
        )
        self.assertIn(f"备注:{long_note})", out3)
        self.assertNotIn("…", out3)

    def test_extra_column_migration_and_roundtrip(self):
        """旧 glossary.db（无 extra 列）开库后自动长栏 + extra 读写 round-trip。"""
        path = os.path.join(self.tmp.name, "legacy_extra.db")
        # 1) 构造无 extra 列的旧库
        conn = sqlite3.connect(path)
        conn.execute(
            """CREATE TABLE glossary (
                source TEXT PRIMARY KEY,
                target TEXT NOT NULL,
                reading TEXT,
                type TEXT,
                gender TEXT,
                aliases TEXT,
                first_chapter INTEGER,
                note TEXT,
                status TEXT DEFAULT 'ok',
                provenance TEXT DEFAULT 'unknown',
                updated_at REAL
            )"""
        )
        conn.execute(
            "INSERT INTO glossary (source, target, status, provenance) VALUES ('旧词', '旧译', 'ok', 'auto')"
        )
        conn.commit()
        conn.close()

        # 2) 用 GlossaryStore 开库 → 自动加 extra 列
        store = GlossaryStore(path)
        cols = [r[1] for r in store.conn.execute("PRAGMA table_info(glossary)").fetchall()]
        self.assertIn("extra", cols)

        # 3) round-trip：写入带 extra 的术语
        store.upsert_term(
            GlossaryTerm(source="新词", target="新译", extra="补充说明"),
            chapter=1,
        )
        t = store.get_term("新词")
        self.assertIsNotNone(t)
        self.assertEqual(t.extra, "补充说明")

        # 4) 旧行（无 extra）读回 extra 为空串
        t_old = store.get_term("旧词")
        self.assertIsNotNone(t_old)
        self.assertEqual(t_old.extra, "")

        # 5) set_term_field 写 extra
        self.assertTrue(store.set_term_field("旧词", "extra", "人工补充"))
        t_old2 = store.get_term("旧词")
        self.assertEqual(t_old2.extra, "人工补充")

        store.close()

    def test_from_row_missing_type_secondary_column_is_tolerated(self):
        # 旧 glossary.db（无 type_secondary 列）开起后 from_row 不炸，默认空串。
        path = os.path.join(self.tmp.name, "legacy.db")
        store = GlossaryStore(path)
        store.upsert_term(
            GlossaryTerm(source="ゼミ", target="研讨课", type="CONCEPT"), chapter=1
        )
        store.close()
        # 用裸连接只 SELECT 旧列集合（缺 type_secondary），模拟旧 db 的 row
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT source, target, reading, type, gender, aliases, "
            "first_chapter, note, status, provenance, keep "
            "FROM glossary WHERE source='ゼミ'"
        ).fetchone()
        conn.close()
        term = GlossaryTerm.from_row(row)
        self.assertEqual(term.type_secondary, "")
        self.assertEqual(term.type, "CONCEPT")

    def test_glossary_extractor_prompt_constrains_source_and_target(self):
        text = prompts_mod.GLOSSARY_EXTRACTOR_SYSTEM.template
        # source 原形禁展開約束（含事故範例）
        self.assertIn("リモコン", text)
        self.assertIn("テレビリモコン", text)
        self.assertIn("单一原形 token", text)
        # target 台灣繁體中文 + 白名單保留日文（僅口癖可保留日文寫法）
        self.assertIn("台湾繁体中文", text)
        self.assertIn("口癖", text)

    def test_analyzer_prompt_constrains_terms_source(self):
        # 書級與逐章 analyzer 共用 _ANALYZER_ENTITY_FIELDS，terms source 禁展開約束應存在
        self.assertIn("リモコン", prompts_mod.ANALYZER_SYSTEM.template)
        self.assertIn("テレビリモコン", prompts_mod.ANALYZER_SYSTEM.template)
        self.assertIn("单一原文 token", prompts_mod.ANALYZER_SYSTEM.template)
        self.assertIn("テレビリモコン", prompts_mod.ANALYZER_CHAPTER_SYSTEM.template)


    # ── 語域指令（style_brief 推導）──────────────────────────────────────────
    def test_derive_register_command_colloquial(self):
        # style_brief 透過 _derive_register_command 推導語域指令；用 stub 避免
        # 建構需要 config 的 Analyzer 實例（本測試只驗證簡報行為）。
        stub = _StyleBriefStub()
        brief = stub.style_brief(
            {"tone": "輕鬆吐槽的喜劇語氣", "genre": "校園喜劇"}
        )
        self.assertIn("語域指令", brief)
        self.assertIn("口語俗語", brief)
        self.assertIn("禁書面", brief)

    def test_derive_register_command_empty_when_unknown(self):
        # tone/genre 皆空 → 不加語域指令行（向後相容）
        stub = _StyleBriefStub()
        brief = stub.style_brief({})
        self.assertNotIn("語域指令", brief)

    def test_translator_prompt_has_register_instruction(self):
        text = prompts_mod.TRANSLATOR_SYSTEM.template
        self.assertIn("术语与用词须符合", text)
        self.assertIn("$tgt_label 日常俗语", text)
        self.assertIn("禁书面/文言腔", text)

    def test_extractor_prompt_has_register_selection_rule(self):
        text = prompts_mod.GLOSSARY_EXTRACTOR_SYSTEM.template
        self.assertIn("书级风格简报", text)
        self.assertIn("勿选书面译法", text)

    def test_review_term_verdict_rule_based(self):
        # R3（v2）：target 違規 / type 白名單外 → noise；否則 keep。
        from trans_novel.glossary.store import review_term_verdict

        ok = GlossaryTerm(source="冰箱", target="冰箱", type="TERM")
        self.assertEqual(review_term_verdict(ok, "ja->zh"), ("keep", ""))
        # target 含日文 → noise（带机器可读原因）
        bad = GlossaryTerm(source="媒體", target="媒體（マスコミ）", type="TERM")
        verdict, reason = review_term_verdict(bad, "ja->zh")
        self.assertEqual(verdict, "noise")
        self.assertIn("target", reason)
        # type 白名單外 → noise
        bad_type = GlossaryTerm(source="X", target="某", type="幻覺類型")
        self.assertEqual(review_term_verdict(bad_type, "ja->zh")[0], "noise")
        # 空 target（source_only）合法 → keep
        so = GlossaryTerm(source="Y", target="", status="source_only", type="TERM")
        self.assertEqual(review_term_verdict(so, "ja->zh"), ("keep", ""))

    def test_review_term_verdict_thickened_checks(self):
        # R5（v2 加厚）：source 結構性/控制字元、target 長度/規則、source_evidence 發生性。
        from trans_novel.glossary.store import review_term_verdict

        # source 含句末標點（結構性拒收）→ noise
        self.assertEqual(
            review_term_verdict(
                GlossaryTerm(source="壞名。", target="好譯", type="TERM"), "ja->zh"
            )[0],
            "noise",
        )
        # source 含控制字元 → noise
        self.assertEqual(
            review_term_verdict(
                GlossaryTerm(source="壞\x00名", target="好譯", type="TERM"), "ja->zh"
            )[0],
            "noise",
        )
        # target 含控制字元 → noise
        self.assertEqual(
            review_term_verdict(
                GlossaryTerm(source="好名", target="好譯\x01", type="TERM"), "ja->zh"
            )[0],
            "noise",
        )
        # source_evidence 提供但 source 不在書中 → noise（發生性校驗）
        self.assertEqual(
            review_term_verdict(
                GlossaryTerm(source="書中沒出現", target="好譯", type="TERM"),
                "ja->zh",
                source_evidence="這是一段正常的原文文字。",
            )[0],
            "noise",
        )
        # source_evidence 命中 → keep
        self.assertEqual(
            review_term_verdict(
                GlossaryTerm(source="正常", target="好譯", type="TERM"),
                "ja->zh",
                source_evidence="這是一段正常的原文文字。",
            ),
            ("keep", ""),
        )
        # source_evidence 為空/None → 跳過發生性校驗（不誤殺）
        self.assertEqual(
            review_term_verdict(
                GlossaryTerm(source="書中沒出現", target="好譯", type="TERM"),
                "ja->zh",
                source_evidence="",
            )[0],
            "keep",
        )

    def test_analyzer_json_examples_are_valid_json(self):
        # 迴歸守衛（2026-09-01 事故）：analyzer 族模板「仅输出 JSON」示例必須是合法 JSON。
        # 事故根因：_ANALYZER_ENTITY_FIELDS 尾部把 $target_rules 注進花括號內，
        # 模型照畸形示例輸出退化 JSON（~11 字元），json_repair 修成 {",": null}
        # 殘留 analysis.json（"," 鍵 + genre/tone 空）。
        import json
        import re

        def malformed_blocks(text: str) -> list[str]:
            bad: list[str] = []
            for m in re.finditer(r"\{", text):
                start = m.start()
                depth = 0
                in_str = None
                end = None
                for i in range(start, len(text)):
                    c = text[i]
                    if in_str:
                        if c == "\\":
                            continue
                        if c == in_str:
                            in_str = None
                        continue
                    if c in "\"'":
                        in_str = c
                    elif c == "{":
                        depth += 1
                    elif c == "}":
                        depth -= 1
                        if depth == 0:
                            end = i + 1
                            break
                if end is None:
                    continue
                block = text[start:end]
                try:
                    json.loads(block)
                except Exception:
                    bad.append(block)
            return bad

        for name in [
            "analyzer_system",
            "analyzer_chapter_system",
            "merge_character_system",
            "vote_merge_character_system",
            "vote_merge_term_system",
            "vote_merge_term_batch_system",
            "canonicalize_system",
        ]:
            out = prompts_mod.render(name, src="ja", tgt="zh")
            bad = malformed_blocks(out)
            # vote_merge_character_system rule 5 的中文偽 JSON 示意
            # （{子維度鍵: 值} 等）本就不屬合法 JSON，豁免；其餘塊必須全可解析。
            pseudo = ("子維度鍵", "維度", "票數")
            real_bad = [b for b in bad if not any(k in b for k in pseudo)]
            self.assertEqual(real_bad, [], f"{name}: JSON 示例畸形: {real_bad[:1]}")

    def test_producer_prompts_have_target_rules(self):
        # Phase D：生產者模板 $target_rules 已注入並替換。
        # analyzer_system 已改為語言無關（僅 $target_rules，無硬編日文例「莉々子」）。
        for name in [
            "glossary_extractor_system",
            "analyzer_system",
            "analyzer_chapter_system",
            "vote_merge_term_system",
            "glossary_history_system",
            "glossary_refine_system",
        ]:
            out = prompts_mod.render(name, src="ja", tgt="zh")
            self.assertNotIn("$target_rules", out, name)  # 已替換
            self.assertIn("日文假名", out, name)  # 注入的語言對規則含禁用語
            # analyzer_system / analyzer_chapter_system 共用 _ANALYZER_ENTITY_FIELDS，
            # 已改為語言無關（僅 $target_rules，無硬編日文例「莉々子」）。
            if name in ("analyzer_system", "analyzer_chapter_system"):
                self.assertNotIn("莉々子", out, name)
            else:
                self.assertIn("莉々子", out, name)  # dirty→拒收 例


class _StyleBriefStub:
    """最小化 stub：僅提供 style_brief 所需的 dict_items，避免建構需 config 的 Analyzer。"""

    dict_items = staticmethod(Analyzer.dict_items)

    def style_brief(self, analysis):
        return Analyzer.style_brief(self, analysis)


class TestSpeechMarkerStoplist(unittest.TestCase):
    """代名词/敬语 stoplist（09-04-speech-dialog-attrib）。

    说话标记（第一/第二人称代名词 + 敬语后缀）不該成為 glossary 主条目。
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = GlossaryStore(os.path.join(self.tmp.name, "g.db"))

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_is_speech_marker_predicate(self):
        from trans_novel.glossary.store import is_speech_marker

        # 实証污染詞全命中
        for src in ("あたし", "アタシ", "俺", "お前", "きみ", "わたし"):
            self.assertTrue(is_speech_marker(src), src)
        # 第二人称/指示代名词变体（state 实证：曾以 ok 入库）
        for src in ("あんた", "テメェ", "てめえ", "ヤツ", "やつ"):
            self.assertTrue(is_speech_marker(src), src)
        # 敬语后缀命中
        for src in ("さん", "くん", "ちゃん", "様", "殿", "先生"):
            self.assertTrue(is_speech_marker(src), src)
        # 并集新增（Q1-A）：understanding 侧代名词并入 store 准入
        for src in ("自分", "拙者", "我輩", "うち", "わし"):
            self.assertTrue(is_speech_marker(src), src)
        # 普通专名不命中
        self.assertFalse(is_speech_marker("綾小路"))
        self.assertFalse(is_speech_marker("冰箱"))

    def test_review_verdict_speech_marker_is_noise(self):
        from trans_novel.glossary.store import review_term_verdict

        verdict, reason = review_term_verdict(
            GlossaryTerm(source="きみ", target="你", type="TITLE"), "ja->zh"
        )
        self.assertEqual(verdict, "noise")
        self.assertEqual(reason, "speech_marker")
        # 普通条目仍 keep
        self.assertEqual(
            review_term_verdict(GlossaryTerm(source="冰箱", target="冰箱", type="TERM"), "ja->zh"),
            ("keep", ""),
        )

    def test_validate_term_claim_rejects_speech_marker_for_auto_writers(self):
        # auto writer（extractor/refiner）命中 stoplist → raise ValueError("speech_marker")
        for writer in ("extractor", "refiner"):
            with self.assertRaises(ValueError) as ctx:
                self.store.validate_term_claim(
                    GlossaryTerm(source="あたし", target="我", type="TERM"),
                    writer=writer,
                    expected_source="あたし",
                    source_evidence="あたしは学生だ。" if writer == "extractor" else None,
                )
            self.assertIn("speech_marker", str(ctx.exception))
        # manual 覆写路径不拦截（人工显式意图保留）
        t = self.store.validate_term_claim(
            GlossaryTerm(source="きみ", target="你", type="TITLE"),
            writer="manual",
        )
        self.assertEqual(t.source, "きみ")


class TestCarryOrigSpelling(unittest.TestCase):
    """_carry_orig_spelling 行為測試（09-28-frontend-missing-orig-spelling）。"""

    def test_new_note_already_has_orig_spelling(self):
        from trans_novel.glossary.refiner import _carry_orig_spelling
        result = _carry_orig_spelling("原語: 英語 hello", "原語: 英語 hello；常見問候")
        self.assertEqual(result, "原語: 英語 hello；常見問候")

    def test_existing_has_orig_new_does_not(self):
        from trans_novel.glossary.refiner import _carry_orig_spelling
        result = _carry_orig_spelling("原語: 英語 hello；常見問候語", "常用問候語，語氣友好")
        self.assertEqual(result, "原語: 英語 hello；常用問候語，語氣友好")

    def test_fragment_stops_at_earliest_separator(self):
        """分隔符取**最早**出現位置，非檢查順序（，先於；時不得吞進片段）。"""
        from trans_novel.glossary.refiner import _carry_orig_spelling
        result = _carry_orig_spelling("原語: 英語 hello，foo；bar", "新註")
        self.assertEqual(result, "原語: 英語 hello；新註")

    def test_existing_no_orig_spelling(self):
        from trans_novel.glossary.refiner import _carry_orig_spelling
        result = _carry_orig_spelling("普通備註", "新備註")
        self.assertEqual(result, "新備註")

    def test_empty_new_note(self):
        from trans_novel.glossary.refiner import _carry_orig_spelling
        result = _carry_orig_spelling("原語: 英語 onanism。片假名轉寫。", "")
        self.assertEqual(result, "原語: 英語 onanism")

    def test_existing_note_none(self):
        from trans_novel.glossary.refiner import _carry_orig_spelling
        result = _carry_orig_spelling(None, "新備註")
        self.assertEqual(result, "新備註")


if __name__ == "__main__":
    unittest.main()
