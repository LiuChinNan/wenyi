"""canonical de-alias + majority-vote merge 单元测试。

覆盖 prd.md R1-R5 / design.md §3-§7：
- canonical.json 读写 + hash 门控（R1/R3）。
- 纯 Python 逐 key 逐值计票 + 裁决链四分支（R2）。
- LLM canonicalize 提案 / 失败 retryable / manual 不覆盖（R1）。
- vote_merge_character / vote_merge_term（R2/R4）。
- _reconcile_bible 先 de-alias 再 digest（R3）。
- _reduce_terms 多章投票 / 单章收编（R4）。
- _render_accumulated 渲染 canonical + aliases（R3）。
- glossary.db 同步（保留被并入行 + aliases ∪ + term_conflicts，R5）。
- CLI canonical list/edit（design §3.6）。
"""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest.mock import patch

from typer.testing import CliRunner

from tests.fake_llm import routing_handler
from trans_novel.agents.analyzer import _parse_rich_field, _rich_to_text
from trans_novel.cli import app
from trans_novel.config import Config
from trans_novel.llm.providers.fake import FakeClient
from trans_novel.pipeline.orchestrator import Orchestrator
from trans_novel.pipeline.runstore import RunStore
from trans_novel.pipeline.understanding import UnderstandingService


def _config(state_dir: str) -> Config:
    return Config.from_dict(
        {
            "language": {"source": "ja", "target": "zh"},
            "llm": {
                "provider": "fake",
                "tiers": {"strong": {"model": "p"}, "cheap": {"model": "f"}},
            },
            "segment": {"max_chars_per_batch": 1800},
            "pipeline": {
                "review": True,
                "backtranslate_sample": 0.0,
                "consistency_qa": True,
            },
            "paths": {"state_dir": state_dir},
        }
    )


class _OrchFixture:
    """共享 fixture：临时 state 目录 + Orchestrator + RunStore。"""

    def __init__(self) -> None:
        d = tempfile.mkdtemp()
        self.cfg = _config(os.path.join(d, "state"))
        self.orch = Orchestrator(self.cfg, client=FakeClient(handler=routing_handler))
        # style layer 已迁至 UnderstandingService（B3）；归并相关用例改打 service。
        self.und = UnderstandingService(self.orch._runtime)
        self.store = RunStore(os.path.join(d, "state", "book"))


def _write_manifest(store: RunStore) -> None:
    """写入最小 manifest 使 RunStore.exists() 为真（CLI 命令的进度守卫）。"""
    import json

    with open(store.manifest_path, "w", encoding="utf-8") as f:
        json.dump({"title": "book", "fmt": "txt"}, f)


class TestCanonicalStore(unittest.TestCase):
    """Ticket 01 — RunStore canonical.json 读写 + hash。"""

    def test_round_trip(self) -> None:
        fx = _OrchFixture()
        data = {
            "version": 1,
            "characters": {"波多江秀一": {"aliases": ["波多江", "俺", "秀一"], "manual": False}},
            "terms": {"全裸": {"aliases": ["全裸生活", "すっぽんぽん", "裸"]}},
            "conflicts": [],
        }
        fx.store.save_canonical(data)
        self.assertEqual(fx.store.load_canonical(), data)
        self.assertTrue(os.path.isfile(fx.store.canonical_path))

    def test_load_missing_returns_none(self) -> None:
        fx = _OrchFixture()
        self.assertIsNone(fx.store.load_canonical())


class TestVoteCounting(unittest.TestCase):
    """Ticket 02 — 纯 Python 逐 key 逐值计票（嵌套字段逐叶键）。"""

    def test_counts_scalar_fields(self) -> None:
        from trans_novel.agents.analyzer import _count_votes

        entries = [
            {"target": "与野", "gender": "女"},
            {"target": "与野", "gender": "女"},
            {"target": "與野莉々子", "gender": "男"},
        ]
        counts = _count_votes(entries)
        self.assertEqual(counts["target"], {"与野": 2, "與野莉々子": 1})
        self.assertEqual(counts["gender"], {"女": 2, "男": 1})

    def test_counts_nested_leaf_keys(self) -> None:
        from trans_novel.agents.analyzer import _count_votes

        entries = [
            {"illustrate_reference": {"hair": "长发", "body": "高挑"}},
            {"illustrate_reference": {"hair": "长发", "body": "丰满"}},
            {"illustrate_reference": {"hair": "短发"}},
        ]
        counts = _count_votes(entries)
        # illustrate_reference 是 rich open-text 字段，host 不計票（design.md 3.4）
        self.assertNotIn("illustrate_reference.hair", counts)
        self.assertNotIn("illustrate_reference.body", counts)

    def test_unknown_and_empty_not_counted(self) -> None:
        from trans_novel.agents.analyzer import _count_votes

        entries = [
            {"target": "与野", "note": "不明"},
            {"target": "与野", "note": ""},
            {"target": "与野", "note": "冷静"},
        ]
        counts = _count_votes(entries)
        self.assertEqual(counts["target"], {"与野": 3})
        # note 是 rich 字段，host 不計票（整個欄位排除，非「不明」/空值過濾）
        self.assertNotIn("note", counts)


class TestVoteResolution(unittest.TestCase):
    """Ticket 02 — 裁决链三分支：多数 / 抽样 tie-break / unresolved（交 LLM）。"""

    def test_majority_wins(self) -> None:
        from trans_novel.agents.analyzer import _resolve_votes

        base = {"target": "与野"}
        evidence = [
            {"target": "与野", "gender": "女"},
            {"target": "与野", "gender": "女"},
            {"target": "與野莉々子", "gender": "男"},
        ]
        resolved, unresolved, reasons = _resolve_votes(base, evidence)
        self.assertEqual(resolved["target"], "与野")
        self.assertEqual(reasons["target"], "多数")
        self.assertEqual(unresolved, [])

    def test_sampling_tie_break(self) -> None:
        from trans_novel.agents.analyzer import _resolve_votes

        # gender 平票（女:1 男:1）→ 抽样「女」作 tie-break 权威（不作普通一票）
        base = {"gender": "女"}
        evidence = [{"gender": "女"}, {"gender": "男"}]
        resolved, _, reasons = _resolve_votes(base, evidence)
        self.assertEqual(resolved["gender"], "女")
        self.assertEqual(reasons["gender"], "抽样")

    def test_tie_without_sampling_unresolved(self) -> None:
        from trans_novel.agents.analyzer import _resolve_votes

        # target 平票且抽样无值 → 交 LLM 自由裁决（unresolved）；
        # 不再用「信息量最大」（长度≠信息量，是伪确定结论）。
        base = {}
        evidence = [{"target": "与野"}, {"target": "與野莉々子"}]
        resolved, unresolved, reasons = _resolve_votes(base, evidence)
        self.assertNotIn("target", resolved)
        self.assertIn("target", unresolved)
        self.assertNotIn("信息量最大", reasons.values())

    def test_tie_unresolved(self) -> None:
        from trans_novel.agents.analyzer import _resolve_votes

        # 平票 + 抽样无值 + 等长 → unresolved（交 LLM 自由裁决）
        base = {}
        evidence = [{"target": "与野"}, {"target": "莉子"}]
        resolved, unresolved, _ = _resolve_votes(base, evidence)
        self.assertNotIn("target", resolved)
        self.assertIn("target", unresolved)

    def test_yoshino_real_conflict_converges(self) -> None:
        """与野实证：8 章 5 种 target → 多数收敛单值。"""
        from trans_novel.agents.analyzer import _resolve_votes

        base = {"target": "与野"}
        evidence = [
            {"target": "与野"},
            {"target": "与野"},
            {"target": "与野"},
            {"target": "與野莉々子"},
            {"target": "莉々子"},
            {"target": "与野"},
            {"target": "与野莉々子"},
            {"target": "与野"},
        ]
        resolved, _, _ = _resolve_votes(base, evidence)
        self.assertEqual(resolved["target"], "与野")


class TestCanonicalize(unittest.TestCase):
    """Ticket 03 — LLM canonicalization（提案 / 失败 retryable / manual 不覆盖）。"""

    def _orch(self):
        fx = _OrchFixture()
        return fx.orch

    def test_proposal_shape(self) -> None:
        orch = self._orch()
        proposal = orch.analyzer.canonicalize_sources(
            sampling_chars={},
            sampling_terms={},
            char_sources=["波多江", "俺", "秀一", "波多江秀一"],
            term_sources=["全裸", "全裸生活"],
            glossary_aliases={"波多江": ["波多江秀一"]},
            existing={},
            book_brief="（无）",
        )
        self.assertIsNotNone(proposal)
        self.assertIn("波多江秀一", proposal["characters"])
        self.assertEqual(
            set(proposal["characters"]["波多江秀一"]["aliases"]), {"波多江", "俺", "秀一"}
        )
        self.assertIn("全裸", proposal["terms"])
        self.assertNotIn("波多江秀一", proposal["characters"]["波多江秀一"]["aliases"])

    def test_failure_returns_none(self) -> None:
        orch = self._orch()

        def boom(system, user, *, tier="strong", key=None, default=None, max_tokens=None):
            return default  # Agent 契约：失败回退默认值

        orch.analyzer._ask_json = boom  # type: ignore[method-assign]
        proposal = orch.analyzer.canonicalize_sources(
            sampling_chars={},
            sampling_terms={},
            char_sources=["A"],
            term_sources=[],
            glossary_aliases={},
            existing={},
            book_brief="",
        )
        self.assertIsNone(proposal)


class TestVoteMergeCharacter(unittest.TestCase):
    """Ticket 04 — vote_merge_character（逐角色 1 次 strong）。"""

    def test_identity_fields_vote_authoritative(self) -> None:
        fx = _OrchFixture()
        orch = fx.orch
        sampling = {"source": "与野", "target": "与野", "gender": "女"}
        evidence = [
            {"source": "与野", "target": "与野", "gender": "女"},
            {"source": "与野", "target": "与野", "gender": "女"},
            {"source": "与野", "target": "與野莉々子", "gender": "男"},
        ]
        merged, conflicts = orch.analyzer.vote_merge_character(
            "与野", sampling, evidence, aliases=["与野"], book_brief=""
        )
        # target 多数 → 权威（fake LLM 返回「波多江秀一」但身份字段投票覆盖）
        self.assertEqual(merged["source"], "与野")
        self.assertEqual(merged["target"], "与野")
        self.assertEqual(merged["aliases"], ["与野"])
        self.assertTrue(any(c["key"] == "gender" for c in conflicts))
        self.assertTrue(any(c["key"] == "target" for c in conflicts))

    def test_rich_fields_llm_preferred(self) -> None:
        fx = _OrchFixture()
        orch = fx.orch
        sampling = {"source": "A", "target": "甲", "gender": "男"}
        evidence = [{"source": "A", "target": "甲", "gender": "男", "note": "章内性格"}]
        merged, _ = orch.analyzer.vote_merge_character(
            "A", sampling, evidence, aliases=["A"], book_brief=""
        )
        # fake LLM 返回 rich 欄位（human=日本人 / age=大学生）→ 有值优先
        self.assertEqual(merged["human"], "日本人")
        self.assertEqual(merged["age"], "大学生")

    def test_no_evidence_returns_sampling(self) -> None:
        fx = _OrchFixture()
        sampling = {"source": "A", "target": "甲"}
        merged, conflicts = fx.orch.analyzer.vote_merge_character(
            "A", sampling, [], aliases=["A"], book_brief=""
        )
        self.assertEqual(merged, sampling)
        self.assertEqual(conflicts, [])

    def test_failure_falls_back_to_sampling_and_votes(self) -> None:
        fx = _OrchFixture()
        orch = fx.orch

        def boom(system, user, *, tier="strong", key=None, default=None, max_tokens=None):
            return default  # Agent 契约：失败回退默认值

        orch.analyzer._ask_json = boom  # type: ignore[method-assign]
        sampling = {"source": "与野", "target": "与野", "gender": "女"}
        evidence = [
            {"source": "与野", "target": "与野", "gender": "女"},
            {"source": "与野", "target": "与野", "gender": "女"},
            {"source": "与野", "target": "與野莉々子", "gender": "男"},
        ]
        merged, conflicts = orch.analyzer.vote_merge_character(
            "与野", sampling, evidence, aliases=["与野"], book_brief=""
        )
        self.assertEqual(merged["source"], "与野")
        self.assertEqual(merged["target"], "与野")  # 确定性投票结果
        self.assertEqual(merged["aliases"], ["与野"])
        self.assertTrue(conflicts)

    def test_empty_dict_keeps_known_values(self) -> None:
        fx = _OrchFixture()
        orch = fx.orch

        def empty(system, user, *, tier="strong", key=None, default=None, max_tokens=None):
            return {}  # 空 dict 視為失敗，不應靜默清空 SSOT

        orch.analyzer._ask_json = empty  # type: ignore[method-assign]
        # term 無 evidence_base 回退迴圈，{} 會清掉 sampling 的 target/reading/type
        sampling = {"source": "服食ウイルス", "target": "既有譯名", "reading": "ふくよう", "type": "术语"}
        evidence = [{"source": "服食ウイルス", "note": "多章术语"}]
        merged, _ = orch.analyzer.vote_merge_term(
            "服食ウイルス", sampling, evidence, aliases=["服食ウイルス"], book_brief=""
        )
        # 空 dict 回退：保留 sampling 已知值，不寫空串覆蓋
        self.assertEqual(merged["target"], "既有譯名")
        self.assertEqual(merged["reading"], "ふくよう")

    def test_nested_leaf_vote_converges(self) -> None:
        fx = _OrchFixture()
        orch = fx.orch
        sampling = {"source": "A", "target": "甲"}
        evidence = [
            {
                "source": "A",
                "target": "甲",
                "illustrate_reference": {"hair": "长发", "body": "高挑"},
            },
            {
                "source": "A",
                "target": "甲",
                "illustrate_reference": {"hair": "长发", "body": "丰满"},
            },
        ]
        merged, _ = orch.analyzer.vote_merge_character(
            "A", sampling, evidence, aliases=["A"], book_brief=""
        )
        # hair 多数 → 权威（fake LLM 返回 hair=长发 一致）；body 平票 → unresolved 交 LLM
        ir = merged["illustrate_reference"]
        self.assertIsInstance(ir, dict)
        self.assertEqual(ir["sub_attrs"]["hair"], "长发")
        self.assertIn("body", ir["sub_attrs"])
        self.assertIsInstance(ir.get("conflicts"), list)
        self.assertIsInstance(ir.get("evidence_refs"), list)


class TestVoteMergeTerm(unittest.TestCase):
    """Ticket 05 — vote_merge_term（多章术语投票）。"""

    def test_multi_chapter_term_vote(self) -> None:
        fx = _OrchFixture()
        orch = fx.orch
        sampling = {"source": "服食ウイルス", "target": "服食病毒"}
        evidence = [
            {"source": "服食ウイルス", "target": "服食病毒"},
            {"source": "服食ウイルス", "target": "服食病毒"},
            {"source": "服食ウイルス", "target": "服用病毒"},
        ]
        merged, conflicts = orch.analyzer.vote_merge_term(
            "服食ウイルス", sampling, evidence, aliases=["服食ウイルス"], book_brief=""
        )
        self.assertEqual(merged["source"], "服食ウイルス")
        self.assertEqual(merged["target"], "服食病毒")
        self.assertEqual(merged["aliases"], ["服食ウイルス"])
        self.assertTrue(any(c["key"] == "target" for c in conflicts))

    def test_failure_falls_back(self) -> None:
        fx = _OrchFixture()
        orch = fx.orch

        def boom(system, user, *, tier="strong", key=None, default=None, max_tokens=None):
            return default  # Agent 契约：失败回退默认值

        orch.analyzer._ask_json = boom  # type: ignore[method-assign]
        sampling = {"source": "T", "target": "译"}
        merged, _ = orch.analyzer.vote_merge_term(
            "T", sampling, [{"source": "T", "target": "译"}], aliases=["T"], book_brief=""
        )
        self.assertEqual(merged["target"], "译")


class TestReconcileBible(unittest.TestCase):
    """Ticket 06 — _reconcile_bible：canonicalize 门控 / digest 稳定 / manual 重 merge / gold fixture。"""

    @staticmethod
    def _identity_canonicalize(
        sampling_chars,
        sampling_terms,
        char_sources,
        term_sources,
        glossary_aliases,
        existing,
        book_brief="",
        drop_speech_marks=False,
    ):
        return {
            "characters": {s: {"aliases": []} for s in char_sources},
            "terms": {s: {"aliases": []} for s in term_sources},
        }

    def _install(self, orch, canonicalize=None, vote=None):
        orch.analyzer.canonicalize_sources = canonicalize or self._identity_canonicalize
        if vote is not None:
            orch.analyzer.vote_merge_character = vote

    def test_canonicalize_gating_unmapped_triggers(self):
        fx = _OrchFixture()
        calls: list[list[str]] = []

        def spy_canonicalize(
            sampling_chars,
            sampling_terms,
            char_sources,
            term_sources,
            glossary_aliases,
            existing,
            book_brief="",
            drop_speech_marks=False,
        ):
            calls.append(list(char_sources))
            return self._identity_canonicalize(
                sampling_chars,
                sampling_terms,
                char_sources,
                term_sources,
                glossary_aliases,
                existing,
                book_brief,
            )

        def fake_vote(source, sampling_entry, chapter_evidence, aliases, book_brief=""):
            return ({"source": source, "target": source, "aliases": list(aliases)}, [])

        self._install(fx.orch, canonicalize=spy_canonicalize, vote=fake_vote)
        fx.store.save_character_evidence(0, [{"source": "A", "target": "A"}])
        fx.und._reconcile_bible(fx.store, {}, "")
        self.assertEqual(len(calls), 1)  # 首轮（canonical 缺失）
        fx.store.save_character_evidence(1, [{"source": "B", "target": "B"}])
        fx.und._reconcile_bible(fx.store, fx.store.load_analysis() or {}, "")
        self.assertEqual(len(calls), 2)  # 未映射 B → 再 canonicalize
        self.assertEqual(sorted(calls[0]), ["A"])
        self.assertEqual(sorted(calls[1]), ["B"])  # 只传未映射 source

    def test_digest_stable_rerun_bit_identical_zero_llm(self):
        fx = _OrchFixture()
        self._install(
            fx.orch,
            vote=lambda source, sampling_entry, chapter_evidence, aliases, book_brief="": (
                {"source": source, "target": source, "aliases": list(aliases)},
                [],
            ),
        )
        fx.store.save_character_evidence(0, [{"source": "A", "target": "A"}])
        fx.store.save_character_evidence(1, [{"source": "A", "target": "A"}])
        result1, _ = fx.und._reconcile_bible(fx.store, {}, "")
        vote_calls: list[str] = []

        def spy_vote(source, sampling_entry, chapter_evidence, aliases, book_brief=""):
            vote_calls.append(source)
            return ({"source": source, "target": source, "aliases": list(aliases)}, [])

        fx.orch.analyzer.vote_merge_character = spy_vote
        result2, merged2 = fx.und._reconcile_bible(fx.store, fx.store.load_analysis() or {}, "")
        self.assertEqual(vote_calls, [])  # 零 LLM
        self.assertEqual(merged2, 0)
        self.assertEqual(result1, result2)  # 逐位元不变

    def test_manual_edit_triggers_remerge(self):
        fx = _OrchFixture()
        vote_calls: list[str] = []

        def spy_vote(source, sampling_entry, chapter_evidence, aliases, book_brief=""):
            vote_calls.append(source)
            return ({"source": source, "target": source, "aliases": list(aliases)}, [])

        self._install(fx.orch, vote=spy_vote)
        fx.store.save_character_evidence(0, [{"source": "A", "target": "A"}])
        fx.und._reconcile_bible(fx.store, {}, "")
        self.assertEqual(vote_calls, ["A"])
        # 手动 edit：A 加别名 → aliases 进 digest → 受影响角色重 merge（R3：角色 SSOT 在 analysis.json）
        analysis = fx.store.load_analysis() or {}
        for c in (analysis.get("characters") or []):
            if c.get("source") == "A":
                c["aliases"] = ["X"]
        fx.store.save_analysis(analysis)
        vote_calls.clear()
        fx.und._reconcile_bible(fx.store, fx.store.load_analysis() or {}, "")
        self.assertEqual(vote_calls, ["A"])

    def test_canonicalize_failure_marks_retryable_in_analysis(self):
        """R3/R11：canonicalize 失敗 → 角色 retryable 標在 analysis.json 記錄（非 canonical.json）。"""
        fx = _OrchFixture()
        self._install(fx.orch, canonicalize=lambda *a, **k: None)  # 失敗回 None
        fx.store.save_character_evidence(0, [{"source": "A", "target": "A"}])
        fx.und._reconcile_bible(fx.store, {}, "")
        analysis = fx.store.load_analysis() or {}
        rec = next(c for c in analysis.get("characters") or [] if c.get("source") == "A")
        self.assertTrue(rec.get("retryable"))
        canon = fx.store.load_canonical()
        # canonical.json 不再承載角色 retryable（R3）
        self.assertNotIn("A", (canon or {}).get("characters") or {})
        # 重跑：retryable 角色重入 canonicalize（gating 仍觸發）
        calls: list[list[str]] = []

        def spy_canonicalize(
            sampling_chars,
            sampling_terms,
            char_sources,
            term_sources,
            glossary_aliases,
            existing,
            book_brief="",
            drop_speech_marks=False,
        ):
            calls.append(list(char_sources))
            return self._identity_canonicalize(
                sampling_chars, sampling_terms, char_sources, term_sources, glossary_aliases,
                existing, book_brief,
            )

        self._install(fx.orch, canonicalize=spy_canonicalize)
        fx.und._reconcile_bible(fx.store, fx.store.load_analysis() or {}, "")
        self.assertEqual(sorted(calls[0]), ["A"])  # retryable source 重投

    def test_accepted_proposal_unions_aliases_and_clears_retryable(self):
        """R11：接受提案 → aliases 並集擴展（不丟舊別名）+ retryable 清除。"""
        fx = _OrchFixture()
        # 先造失敗 retryable 記錄 + 手動別名
        self._install(fx.orch, canonicalize=lambda *a, **k: None)
        fx.store.save_character_evidence(0, [{"source": "A", "target": "A"}])
        fx.und._reconcile_bible(fx.store, {}, "")
        analysis = fx.store.load_analysis() or {}
        for c in analysis.get("characters") or []:
            if c.get("source") == "A":
                c["aliases"] = ["舊別名"]
        fx.store.save_analysis(analysis)

        def proposal_canonicalize(
            sampling_chars,
            sampling_terms,
            char_sources,
            term_sources,
            glossary_aliases,
            existing,
            book_brief="",
            drop_speech_marks=False,
        ):
            return {
                "characters": {s: {"aliases": ["新別名"]} for s in char_sources},
                "terms": {s: {"aliases": []} for s in term_sources},
            }

        self._install(fx.orch, canonicalize=proposal_canonicalize)
        fx.und._reconcile_bible(fx.store, fx.store.load_analysis() or {}, "")
        analysis = fx.store.load_analysis() or {}
        rec = next(c for c in analysis.get("characters") or [] if c.get("source") == "A")
        self.assertEqual(set(rec["aliases"]), {"舊別名", "新別名"})  # ∪ 不丟舊別名
        self.assertFalse(rec.get("retryable"))  # accepted → 清 retryable

    def test_legacy_canonical_characters_migrated_once(self):
        """R7：舊 canonical.json["characters"] 一次性遷移進 analysis.json（標記防重複）。"""
        fx = _OrchFixture()
        fx.store.save_canonical(
            {
                "version": 1,
                "characters": {
                    "大海渡幸代": {
                        "aliases": ["大海渡女史", "大海渡幸代"],
                        "manual": True,
                    }
                },
                "terms": {},
                "conflicts": [],
            }
        )
        fx.store.save_character_evidence(0, [{"source": "B", "target": "B"}])
        fx.und._reconcile_bible(fx.store, {}, "")
        analysis = fx.store.load_analysis() or {}
        rec = next(c for c in analysis.get("characters") or [] if c.get("source") == "大海渡幸代")
        self.assertIn("大海渡女史", rec.get("aliases") or [])
        self.assertNotIn("大海渡幸代", rec.get("aliases") or [])  # self-alias 去除
        self.assertTrue(rec.get("manual"))
        self.assertTrue(analysis.get("canonical_characters_migrated"))
        # 再次重跑：標記生效，不重複導入——遷移後 canonical.json 新增的別名
        # 不會被再次拉進 analysis.json（canonical 僅遷移輸入，非權威）。
        canon = fx.store.load_canonical() or {}
        canon.setdefault("characters", {}).setdefault("大海渡幸代", {})["aliases"] = [
            "大海渡女史",
            "後加別名",
        ]
        fx.store.save_canonical(canon)
        fx.und._reconcile_bible(fx.store, fx.store.load_analysis() or {}, "")
        analysis2 = fx.store.load_analysis() or {}
        rec2 = next(
            c for c in analysis2.get("characters") or [] if c.get("source") == "大海渡幸代"
        )
        self.assertNotIn("後加別名", rec2.get("aliases") or [])  # 未被舊 canonical 復活

    def test_gold_fixture_converges_to_5_clusters(self):
        fx = _OrchFixture()
        gold = {
            "波多江秀一": ["波多江", "俺", "秀一"],
            "与野莉々子": ["与野", "莉々子", "莉々子ちゃん"],
            "大海渡幸代": ["大海渡女史", "大海渡幸代教授"],
            "柊木静音": ["柊木", "柊木さん", "静音", "静音さん"],
            "羽根田教授": ["羽根田", "羽根田先生"],
        }
        raw_sources = [c for c, a in gold.items() for c in [c] + a]

        def gold_canonicalize(
            sampling_chars,
            sampling_terms,
            char_sources,
            term_sources,
            glossary_aliases,
            existing,
            book_brief="",
            drop_speech_marks=False,
        ):
            return {
                "characters": {c: {"aliases": list(a)} for c, a in gold.items()},
                "terms": {},
            }

        def fake_vote(source, sampling_entry, chapter_evidence, aliases, book_brief=""):
            return (
                {
                    "source": source,
                    "target": source,
                    "aliases": list(aliases),
                    "gender": "女",
                },
                [
                    {
                        "canonical": source,
                        "key": "gender",
                        "values": {"女": 2, "男": 1},
                        "resolved": "女",
                        "reason": "多数",
                    }
                ],
            )

        self._install(fx.orch, canonicalize=gold_canonicalize, vote=fake_vote)
        for i, src in enumerate(raw_sources):
            fx.store.save_character_evidence(i, [{"source": src, "target": src}])
        analysis, _ = fx.und._reconcile_bible(fx.store, {}, "")
        chars = {c["source"]: c for c in analysis.get("characters", [])}
        self.assertEqual(set(chars), set(gold))  # 25 条 raw → 5 簇
        for canon, aliases in gold.items():
            self.assertEqual(set(chars[canon]["aliases"]), set(aliases))
        # R3：角色 conflict 落 analysis.json["character_conflicts"]（非 canonical.json）
        self.assertTrue(analysis.get("character_conflicts"))


class TestReduceTerms(unittest.TestCase):
    """Ticket 07 — _reduce_terms_v2：多章投票 / 单章收编 / per-canonical digest。"""

    def _install(self, orch, canonicalize, vote_term=None):
        orch.analyzer.canonicalize_sources = canonicalize
        if vote_term is not None:
            orch.analyzer.vote_merge_term = vote_term

    @staticmethod
    def _identity_canonicalize(
        sampling_chars,
        sampling_terms,
        char_sources,
        term_sources,
        glossary_aliases,
        existing,
        book_brief="",
        drop_speech_marks=False,
    ):
        return {
            "characters": {s: {"aliases": []} for s in char_sources},
            "terms": {s: {"aliases": []} for s in term_sources},
        }

    def test_multi_chapter_votes_single_chapter_absorbs(self):
        fx = _OrchFixture()
        fx.store.save_canonical(
            {
                "version": 1,
                "characters": {},
                "terms": {"T1": {"aliases": ["T1a"]}, "T2": {"aliases": []}},
                "conflicts": [],
            }
        )
        fx.store.save_term_evidence(
            0,
            [{"source": "T1", "target": "甲"}, {"source": "T2", "target": "乙"}],
        )
        fx.store.save_term_evidence(1, [{"source": "T1", "target": "甲"}])
        voted: list[str] = []

        def fake_vote(source, sampling_entry, term_evidence, aliases, book_brief=""):
            voted.append(source)
            return ({"source": source, "target": "甲", "aliases": list(aliases)}, [])

        self._install(fx.orch, canonicalize=self._identity_canonicalize, vote_term=fake_vote)
        analysis, _ = fx.und._reconcile_bible(fx.store, {}, "")
        self.assertEqual(voted, ["T1"])  # 多章才投票；T2 单章收编（零 LLM）
        terms = {t["source"]: t for t in analysis.get("terms", [])}
        self.assertIn("T1", terms)
        self.assertIn("T2", terms)
        self.assertEqual(set(terms["T1"]["aliases"]), {"T1a"})
        self.assertIsInstance(analysis.get("terms_digest"), dict)  # per-canonical dict
        self.assertIn("T1", analysis["terms_digest"])
        self.assertIn("T2", analysis["terms_digest"])

    def test_terms_digest_stable_rerun_no_revote(self):
        fx = _OrchFixture()
        fx.store.save_canonical(
            {
                "version": 1,
                "characters": {},
                "terms": {"T1": {"aliases": ["T1a"]}},
                "conflicts": [],
            }
        )
        fx.store.save_term_evidence(0, [{"source": "T1", "target": "甲"}])
        fx.store.save_term_evidence(1, [{"source": "T1", "target": "甲"}])
        voted: list[str] = []

        def fake_vote(source, sampling_entry, term_evidence, aliases, book_brief=""):
            voted.append(source)
            return ({"source": source, "target": "甲", "aliases": list(aliases)}, [])

        self._install(fx.orch, canonicalize=self._identity_canonicalize, vote_term=fake_vote)
        fx.und._reconcile_bible(fx.store, {}, "")
        self.assertEqual(voted, ["T1"])
        voted.clear()
        fx.und._reconcile_bible(fx.store, fx.store.load_analysis() or {}, "")
        self.assertEqual(voted, [])  # digest 命中 → 零重投


class TestGlossarySync(unittest.TestCase):
    """Ticket 09 — _sync_glossary_aliases：保留被并入行 / aliases ∪ / 独立译法保留 / term_conflicts。"""

    def test_character_aliases_unioned_and_rows_preserved(self):
        fx = _OrchFixture()
        from trans_novel.glossary.store import GlossaryStore, GlossaryTerm

        g = GlossaryStore(fx.store.glossary_path)
        try:
            g.upsert_term(GlossaryTerm(source="波多江秀一", target="波多江秀一"), chapter=1)
            g.upsert_term(GlossaryTerm(source="波多江", target="波多江"), chapter=1)
            g.upsert_term(GlossaryTerm(source="柊木さん", target="柊木小姐"), chapter=2)
        finally:
            g.close()
        canonical = {
            "version": 1,
            "characters": {"波多江秀一": {"aliases": ["波多江", "俺", "秀一"]}},
            "terms": {},
            "conflicts": [],
        }
        fx.und._sync_glossary_aliases(fx.store, canonical, [])
        g = GlossaryStore(fx.store.glossary_path)
        try:
            main = g.get_term("波多江秀一")
            self.assertIsNotNone(main)
            self.assertEqual(set(main.aliases), {"波多江", "俺", "秀一"})  # ∪ canonical aliases
            self.assertIsNotNone(g.get_term("波多江"))  # 被并入行保留
            indep = g.get_term("柊木さん")
            self.assertIsNotNone(indep)
            self.assertEqual(indep.target, "柊木小姐")  # 独立译法保留
        finally:
            g.close()

    def test_term_target_conflict_records_term_conflicts(self):
        fx = _OrchFixture()
        from trans_novel.glossary.store import GlossaryStore, GlossaryTerm

        g = GlossaryStore(fx.store.glossary_path)
        try:
            g.upsert_term(GlossaryTerm(source="全裸", target="全裸"), chapter=1)
        finally:
            g.close()
        canonical = {
            "version": 1,
            "characters": {},
            "terms": {"全裸": {"aliases": ["全裸生活"]}},
            "conflicts": [],
        }
        new_terms = [{"source": "全裸", "target": "裸体"}]
        fx.und._sync_glossary_aliases(fx.store, canonical, new_terms)
        g = GlossaryStore(fx.store.glossary_path)
        try:
            t = g.get_term("全裸")
            self.assertIsNotNone(t)
            self.assertEqual(t.target, "全裸")  # sacrosanct：不覆写既有 target
            conflicts = g.open_conflicts()
            self.assertTrue(
                any(c["source"] == "全裸" and c["proposed_target"] == "裸体" for c in conflicts)
            )
        finally:
            g.close()


class TestRenderAccumulated(unittest.TestCase):
    """Ticket 08 — _render_accumulated 渲染 canonical + aliases；bible 空退化 raw。"""

    def test_renders_canonical_name_and_aliases(self):
        fx = _OrchFixture()
        fx.store.save_analysis(
            {
                "characters": [
                    {
                        "source": "波多江秀一",
                        "target": "波多江秀一",
                        "gender": "男",
                        "aliases": ["波多江", "俺", "秀一"],
                    }
                ],
                "terms": [],
            }
        )
        out = fx.und._render_accumulated(fx.store)
        self.assertIn("波多江秀一", out)
        self.assertIn("别名", out)
        self.assertIn("波多江", out)

    def test_empty_bible_falls_back_to_raw_evidence(self):
        fx = _OrchFixture()
        fx.store.save_character_evidence(0, [{"source": "A", "target": "甲"}])
        out = fx.und._render_accumulated(fx.store)
        self.assertIn("甲", out)
        self.assertIn("A", out)


class TestCanonicalCli(unittest.TestCase):
    """Ticket 10 — CLI canonical list/edit。"""

    def test_cli_list_shows_mapping_and_conflicts(self):
        fx = _OrchFixture()
        fx.store.save_canonical(
            {
                "version": 1,
                "characters": {"波多江秀一": {"aliases": ["波多江", "俺"], "manual": True}},
                "terms": {},
                "conflicts": [
                    {
                        "canonical": "波多江秀一",
                        "key": "gender",
                        "values": {"男": 3, "女": 1},
                        "resolved": "男",
                        "reason": "多数",
                    }
                ],
            }
        )
        _write_manifest(fx.store)
        with (
            patch("trans_novel.cli._load_config", return_value=fx.cfg),
            patch("trans_novel.cli._runstore_for", return_value=fx.store),
        ):
            result = CliRunner().invoke(app, ["canonical", "list", "input.txt"])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("波多江秀一", result.output)
        self.assertIn("波多江", result.output)
        self.assertIn("冲突", result.output)

    def test_cli_edit_sets_manual_and_moves_source(self):
        fx = _OrchFixture()
        fx.store.save_canonical(
            {
                "version": 1,
                "characters": {"波多江秀一": {"aliases": [], "manual": True}},
                "terms": {},
                "conflicts": [],
            }
        )
        _write_manifest(fx.store)
        with (
            patch("trans_novel.cli._load_config", return_value=fx.cfg),
            patch("trans_novel.cli._runstore_for", return_value=fx.store),
        ):
            result = CliRunner().invoke(
                app,
                [
                    "canonical",
                    "edit",
                    "input.txt",
                    "波多江",
                    "--canonical",
                    "波多江秀一",
                    "--type",
                    "character",
                    "--alias",
                    "俺",
                ],
            )
        self.assertEqual(result.exit_code, 0, result.output)
        canon = fx.store.load_canonical()
        target = canon["characters"]["波多江秀一"]
        self.assertTrue(target["manual"])
        self.assertIn("波多江", target["aliases"])
        self.assertIn("俺", target["aliases"])
        # source 不再是 master key（已从 characters 簇移除）
        self.assertNotIn("波多江", canon["characters"])

    def test_cli_edit_invalid_type_exits_2(self):
        fx = _OrchFixture()
        fx.store.save_canonical({"version": 1, "characters": {}, "terms": {}, "conflicts": []})
        _write_manifest(fx.store)
        with (
            patch("trans_novel.cli._load_config", return_value=fx.cfg),
            patch("trans_novel.cli._runstore_for", return_value=fx.store),
        ):
            result = CliRunner().invoke(
                app,
                [
                    "canonical",
                    "edit",
                    "input.txt",
                    "A",
                    "--canonical",
                    "C",
                    "--type",
                    "typo",
                ],
            )
        self.assertEqual(result.exit_code, 2)  # F3：非法 --type exit 2


class TestCanonicalConfig(unittest.TestCase):
    """R6 — canonical.drop_speech_marks 開關（預設關，長篇開）。"""

    def test_default_off(self):
        cfg = _config("/tmp/state")
        self.assertFalse(cfg.canonical.drop_speech_marks)

    def test_from_dict_on(self):
        cfg = Config.from_dict(
            {
                "language": {"source": "ja", "target": "zh"},
                "llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}},
                "canonical": {"drop_speech_marks": True},
                "paths": {"state_dir": "/tmp/state"},
            }
        )
        self.assertTrue(cfg.canonical.drop_speech_marks)


class TestSpeechMarksPrompt(unittest.TestCase):
    """R6 — drop_speech_marks=True 時 canonicalize prompt 注入口癖/敬語規則。"""

    def _capture_system(self, drop: bool) -> str:
        fx = _OrchFixture()
        captured: dict[str, str] = {}

        def spy(system, user, *, tier="strong", key=None, default=None, max_tokens=None):
            captured["system"] = system
            return {"characters": {}, "terms": {}}

        fx.orch.analyzer._ask_json = spy  # type: ignore[method-assign]
        fx.orch.analyzer.canonicalize_sources(
            sampling_chars={},
            sampling_terms={},
            char_sources=["波多江秀一", "俺"],
            term_sources=[],
            glossary_aliases={},
            existing={},
            book_brief="",
            drop_speech_marks=drop,
        )
        return captured["system"]

    def test_rule_injected_when_on(self):
        system = self._capture_system(True)
        self.assertIn("口癖/敬語", system)
        self.assertIn("俺", system)
        self.assertIn("波多江くん", system)

    def test_rule_absent_when_off(self):
        system = self._capture_system(False)
        self.assertNotIn("口癖/敬語", system)


class TestSpeechMarksGlossaryFilter(unittest.TestCase):
    """R6 — drop_speech_marks=True 時口癖/敬語主條目不同步為獨立行。"""

    def test_speech_mark_main_skipped_when_on(self):
        fx = _OrchFixture()
        from trans_novel.glossary.store import GlossaryStore, GlossaryTerm

        g = GlossaryStore(fx.store.glossary_path)
        try:
            g.upsert_term(GlossaryTerm(source="俺", target="俺"), chapter=1)
            g.upsert_term(GlossaryTerm(source="波多江くん", target="波多江君"), chapter=1)
            g.upsert_term(GlossaryTerm(source="波多江秀一", target="波多江秀一"), chapter=1)
        finally:
            g.close()
        canonical = {
            "version": 1,
            "characters": {
                "俺": {"aliases": ["波多江"]},
                "波多江くん": {"aliases": ["波多江"]},
                "波多江秀一": {"aliases": ["波多江", "秀一"]},
            },
            "terms": {},
            "conflicts": [],
        }
        fx.und._sync_glossary_aliases(fx.store, canonical, [], drop_speech_marks=True)
        g = GlossaryStore(fx.store.glossary_path)
        try:
            ore = g.get_term("俺")
            self.assertIsNotNone(ore)
            self.assertEqual(ore.aliases, [])  # 口癖主條目被過濾，不同步
            kunn = g.get_term("波多江くん")
            self.assertIsNotNone(kunn)
            self.assertEqual(kunn.aliases, [])  # 人名+敬語被過濾
            main = g.get_term("波多江秀一")
            self.assertIsNotNone(main)
            self.assertEqual(set(main.aliases), {"波多江", "秀一"})  # 正常主條目照常同步
        finally:
            g.close()

    def test_speech_mark_synced_when_off(self):
        fx = _OrchFixture()
        from trans_novel.glossary.store import GlossaryStore, GlossaryTerm

        g = GlossaryStore(fx.store.glossary_path)
        try:
            g.upsert_term(GlossaryTerm(source="俺", target="俺"), chapter=1)
        finally:
            g.close()
        canonical = {
            "version": 1,
            "characters": {"俺": {"aliases": ["波多江"]}},
            "terms": {},
            "conflicts": [],
        }
        fx.und._sync_glossary_aliases(fx.store, canonical, [], drop_speech_marks=False)
        g = GlossaryStore(fx.store.glossary_path)
        try:
            ore = g.get_term("俺")
            self.assertIsNotNone(ore)
            self.assertEqual(set(ore.aliases), {"波多江"})  # 關閉時照舊同步
        finally:
            g.close()


class TestConflictsPreserved(unittest.TestCase):
    """F1 — 術語變更不清空既有角色 conflict。"""

    @staticmethod
    def _identity_canonicalize(
        sampling_chars,
        sampling_terms,
        char_sources,
        term_sources,
        glossary_aliases,
        existing,
        book_brief="",
        drop_speech_marks=False,
    ):
        return {
            "characters": {s: {"aliases": []} for s in char_sources},
            "terms": {s: {"aliases": []} for s in term_sources},
        }

    def test_term_only_rerun_keeps_character_conflicts(self):
        fx = _OrchFixture()

        def fake_vote(source, sampling_entry, chapter_evidence, aliases, book_brief=""):
            return (
                {"source": source, "target": source, "aliases": list(aliases)},
                [
                    {
                        "canonical": source,
                        "key": "gender",
                        "values": {"男": 1, "女": 1},
                        "resolved": "男",
                        "reason": "多数",
                    }
                ],
            )

        fx.orch.analyzer.canonicalize_sources = self._identity_canonicalize
        fx.orch.analyzer.vote_merge_character = fake_vote
        fx.store.save_character_evidence(0, [{"source": "A", "target": "A"}])
        analysis, _ = fx.und._reconcile_bible(fx.store, {}, "")
        # R3：角色 conflict 落 analysis.json["character_conflicts"]（非 canonical.json）
        self.assertEqual(len(analysis.get("character_conflicts") or []), 1)
        # 第二輪：新增術語（角色證據不變）→ 角色 digest 命中，不重 merge
        fx.store.save_term_evidence(0, [{"source": "T", "target": "甲"}])
        fx.store.save_term_evidence(1, [{"source": "T", "target": "甲"}])

        def fake_vote_term(source, sampling_entry, term_evidence, aliases, book_brief=""):
            return ({"source": source, "target": "甲", "aliases": list(aliases)}, [])

        fx.orch.analyzer.vote_merge_term = fake_vote_term
        analysis, _ = fx.und._reconcile_bible(fx.store, fx.store.load_analysis() or {}, "")
        self.assertTrue(
            any(c.get("canonical") == "A" for c in (analysis.get("character_conflicts") or []))
        )  # F1 保留


class TestFinalSyncAfterSeed(unittest.TestCase):
    """F2 — glossary alias 同步為 seed_glossary(final=True) 後單一 checkpoint。"""

    def test_reconcile_does_not_sync_but_final_sync_does(self):
        fx = _OrchFixture()
        from trans_novel.glossary.store import GlossaryStore, GlossaryTerm

        g = GlossaryStore(fx.store.glossary_path)
        try:
            g.upsert_term(GlossaryTerm(source="波多江秀一", target="波多江秀一"), chapter=1)
        finally:
            g.close()
        canonical = {
            "version": 1,
            "characters": {"波多江秀一": {"aliases": ["波多江", "俺", "秀一"]}},
            "terms": {},
            "conflicts": [],
        }
        fx.store.save_canonical(canonical)
        fx.orch.analyzer.canonicalize_sources = lambda *a, **k: {
            "characters": {s: {"aliases": []} for s in a[2]},
            "terms": {s: {"aliases": []} for s in a[3]},
        }
        fx.orch.analyzer.vote_merge_character = (
            lambda source, sampling_entry, chapter_evidence, aliases, book_brief="": (
                {"source": source, "target": source, "aliases": list(aliases)},
                [],
            )
        )
        fx.store.save_character_evidence(0, [{"source": "波多江秀一", "target": "波多江秀一"}])
        fx.und._reconcile_bible(fx.store, {}, "")
        g = GlossaryStore(fx.store.glossary_path)
        try:
            main = g.get_term("波多江秀一")
            self.assertIsNotNone(main)
            self.assertEqual(main.aliases, [])  # reconcile 內不再 sync（F2）
        finally:
            g.close()
        # 最終 checkpoint（seed 後）→ aliases ∪
        fx.und._sync_glossary_aliases(fx.store, fx.store.load_canonical(), [])
        g = GlossaryStore(fx.store.glossary_path)
        try:
            main = g.get_term("波多江秀一")
            self.assertEqual(set(main.aliases), {"波多江", "俺", "秀一"})
        finally:
            g.close()


class TestRichFieldHelpers(unittest.TestCase):
    """Ticket 06 — rich 欄位結構化解析 / 渲染 / 回退（design.md 3.1/3.2）。"""

    def test_parse_structured_dict(self) -> None:
        raw = {
            "sub_attrs": {"hair": "长发", "body": "高挑"},
            "conflicts": [
                {"dimension": "body", "values": {"高挑": 1, "丰满": 1}, "evidence_refs": [1, 2]}
            ],
            "evidence_refs": [1, 2],
        }
        out = _parse_rich_field(raw, None)
        self.assertEqual(out["sub_attrs"]["hair"], "长发")
        self.assertEqual(out["conflicts"][0]["dimension"], "body")
        self.assertEqual(out["evidence_refs"], [1, 2])

    def test_parse_legacy_nested_wrapped(self) -> None:
        raw = {"hair": "长发", "body": "丰满"}
        out = _parse_rich_field(raw, None)
        self.assertEqual(out["sub_attrs"]["hair"], "长发")
        self.assertEqual(out["conflicts"], [])
        self.assertEqual(out["evidence_refs"], [])

    def test_parse_malformed_falls_back_to_base(self) -> None:
        base = {"sub_attrs": {"hair": "短发"}, "conflicts": [], "evidence_refs": []}
        # 畸形（非 dict 結構）→ 回退 base
        self.assertEqual(_parse_rich_field(123, base), base)
        # 結構化但全空 → 回退 base
        self.assertEqual(_parse_rich_field({"sub_attrs": {}}, base), base)
        # 結構化 conflicts 缺 dimension → 丟棄該條，全空 → 回退 base
        self.assertEqual(_parse_rich_field({"conflicts": [{"values": {}}]}, base), base)

    def test_parse_string_migration(self) -> None:
        # 舊字符串格式遷移：原樣保留
        self.assertEqual(_parse_rich_field("日本人", None), "日本人")
        # 空串 → 回退 base（字符串）
        self.assertEqual(_parse_rich_field("", "日本人"), "日本人")

    def test_rich_to_text_renders(self) -> None:
        self.assertEqual(_rich_to_text("日本人"), "日本人")
        self.assertEqual(
            _rich_to_text({"sub_attrs": {"hair": "长发", "body": "高挑"}}), "hair: 长发；body: 高挑"
        )
        self.assertEqual(_rich_to_text({"hair": "长发"}), "hair: 长发")
        self.assertEqual(_rich_to_text(None), "")
        self.assertEqual(_rich_to_text({"sub_attrs": {}}), "")


if __name__ == "__main__":
    unittest.main()
