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
from trans_novel.glossary.store import (
    KEEP_JAPANESE_TYPES,
    TERM_TYPE_ORDER,
    TERM_TYPES,
    TYPE_APPELLATION,
    TYPE_PERSON,
    TYPE_TERM,
    GlossaryStore,
    GlossaryTerm,
    _contains_kana,
    source_matches_text,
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
                type=TYPE_APPELLATION,
                aliases=["夏帆"],
            )
        )
        self.assertEqual(self.store.terms_in_text("夏帆は窓の外を見た。"), [])
        hits = self.store.terms_in_text("「夏帆ちゃん」と母親が言った。")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].source, "夏帆ちゃん")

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
                type=TYPE_APPELLATION,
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

        # SSOT 顺序集合与 frozenset 一致，且「术语」必在白名单内
        self.assertEqual(set(TERM_TYPE_ORDER), set(TERM_TYPES))
        self.assertIn(TYPE_TERM, TERM_TYPES)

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

    def test_opening_store_removes_legacy_translation_memory_table(self):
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
        self.assertIsNone(row)

    def test_stats(self):
        self.store.upsert_term(GlossaryTerm(source="A", target="甲"))
        s = self.store.stats()
        self.assertEqual(s, {"terms": 1, "open_conflicts": 0})

    def test_validate_term_input_rejects_kana_target_outside_whitelist(self):
        # 事故重現：リモコン 被展開成 テレビリモコン 且 type=物品 → 含假名非白名單 → 拒收
        with self.assertRaisesRegex(ValueError, "invalid_term_target_kana_not_whitelisted"):
            self.store.validate_term_input(
                GlossaryTerm(source="リモコン", target="テレビリモコン", type="物品")
            )

    def test_validate_term_input_allows_kana_target_for_speech_type(self):
        # 白名單類型（口癖）可保留日文寫法（口語習癖常需保留日語語感）
        term = self.store.validate_term_input(
            GlossaryTerm(source="うん", target="うん", type="口癖")
        )
        self.assertEqual(term.target, "うん")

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
        # 白名單僅含「口癖」：口語習癖可保留日文；歸一化後的「术语」(泛型) 不得放行，
        # 否則物品/ITEM/TERM 等皆歸一化為「术语」而瓦解閘門（PRD #1 事故重現）。
        self.assertIn("口癖", KEEP_JAPANESE_TYPES)
        self.assertNotIn("术语", KEEP_JAPANESE_TYPES)
        self.assertNotIn("術語", KEEP_JAPANESE_TYPES)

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


if __name__ == "__main__":
    unittest.main()
