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

    def test_tie_without_sampling_union(self) -> None:
        from trans_novel.agents.analyzer import _resolve_votes

        # 非身份字段（pragmatics.tenor）平票且抽样无值 → 确定性 union（並存），零 LLM
        base = {}
        evidence = [
            {"pragmatics": {"tenor": "平輩口語"}},
            {"pragmatics": {"tenor": "正式語域"}},
        ]
        resolved, unresolved, reasons = _resolve_votes(base, evidence)
        self.assertEqual(resolved["pragmatics.tenor"], "平輩口語。正式語域")  # 等長 → 字串序
        self.assertEqual(reasons["pragmatics.tenor"], "並存")
        self.assertEqual(unresolved, [])

    def test_tie_union(self) -> None:
        from trans_novel.agents.analyzer import _resolve_votes

        # 非身份字段平票 + 抽样无值 → 确定性 union（並存）
        base = {}
        evidence = [
            {"pragmatics": {"tenor": "甲"}},
            {"pragmatics": {"tenor": "乙"}},
        ]
        resolved, unresolved, reasons = _resolve_votes(base, evidence)
        self.assertEqual(resolved["pragmatics.tenor"], "乙。甲")  # 等 specificity → 字串序
        self.assertEqual(reasons["pragmatics.tenor"], "並存")
        self.assertEqual(unresolved, [])

    def test_identity_tie_no_union(self) -> None:
        """R7：身份字段（target/reading/gender）平票 + 抽样无值 → 不並存，交 LLM 自由裁决。"""
        from trans_novel.agents.analyzer import _resolve_votes

        # 身份字段 target 平票且抽样无值 → unresolved（不並存，永不以 `。` 連接）
        base = {}
        evidence = [{"target": "与野"}, {"target": "與野莉々子"}]
        resolved, unresolved, reasons = _resolve_votes(base, evidence)
        self.assertNotIn("target", resolved)
        self.assertEqual(unresolved, ["target"])
        # R7 回歸：身份字段平票 + 无抽样 → 交 LLM，絕不並存
        self.assertNotIn("。", resolved.get("target", ""))

        # reading 同機制（live bug：reading 平票被並存成 `。` 連接的垃圾值）
        base2 = {}
        evidence2 = [
            {"reading": "おおみわたるこうよしろじゅう"},
            {"reading": "おおあみわた ゆきしろ"},
        ]
        resolved2, unresolved2, _ = _resolve_votes(base2, evidence2)
        self.assertNotIn("reading", resolved2)
        self.assertEqual(unresolved2, ["reading"])
        self.assertNotIn("。", resolved2.get("reading", ""))

        # R7 回歸（live 4-way tie）：reading 4 個互斥候選平票 + 抽樣無值 →
        # unresolved 交 LLM，絕不並存成 `。` 連接
        base3 = {}
        evidence3 = [
            {"reading": "おおみわたるこうよしろ"},
            {"reading": "おおあみわた ゆきしろ"},
            {"reading": "おおみわた ゆきよ"},
            {"reading": "おおみわとう こうよ"},
        ]
        resolved3, unresolved3, reasons3 = _resolve_votes(base3, evidence3)
        self.assertNotIn("reading", resolved3)
        self.assertEqual(unresolved3, ["reading"])
        self.assertNotIn("reading", reasons3)

        # gender 同為身份字段：平票 + 抽樣無值 → unresolved
        base4 = {}
        evidence4 = [
            {"gender": "男", "pragmatics": {"tenor": "口語"}},
            {"gender": "女", "pragmatics": {"tenor": "正式"}},
        ]
        resolved4, unresolved4, _ = _resolve_votes(base4, evidence4)
        self.assertNotIn("gender", resolved4)
        self.assertIn("gender", unresolved4)
        # 身份字段平票與非身份字段平票可共存：pragmatics 走 union、gender 不並存
        self.assertIn("pragmatics.tenor", resolved4)
        self.assertNotIn("。", resolved4.get("gender", ""))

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
        # 2026-09-17：target/reading 不走多數投票；gender 仍投票（女 2 票 vs 男 1 票 → 女）
        self.assertEqual(merged["source"], "与野")
        # target 保留 LLM 值（不走投票覆寫）
        self.assertEqual(merged["target"], "波多江秀一")
        self.assertEqual(merged["gender"], "女")
        self.assertEqual(merged["aliases"], ["与野"])
        # gender 衝突（女 2 vs 男 1）→ 有衝突記錄；target 不再產生衝突
        self.assertTrue(any(c["key"] == "gender" for c in conflicts))
        self.assertFalse(any(c["key"] == "target" for c in conflicts))

    def test_target_reading_excluded_from_vote_and_union(self) -> None:
        """2026-09-17 主上裁示：角色 target/reading 不走多數投票。

        平票 + 抽樣無值時不得落入非身份 union 分支（產生 `与野。波多江`
        式拼接垃圾）；gender 仍走投票鏈。
        """
        fx = _OrchFixture()
        orch = fx.orch
        sampling = {"source": "与野"}  # 抽樣無 target/reading
        evidence = [
            {"source": "与野", "target": "与野", "reading": "よの", "gender": "女"},
            {"source": "与野", "target": "與野莉々子", "reading": "よのりりこ", "gender": "女"},
        ]
        merged, conflicts = orch.analyzer.vote_merge_character(
            "与野", sampling, evidence, aliases=["与野"], book_brief=""
        )
        # target/reading 平票 → 不 union、不權威覆寫（保留 LLM 回傳值）
        self.assertNotIn("。", str(merged.get("target", "")))
        self.assertNotIn("。", str(merged.get("reading", "")))
        self.assertFalse(any(c["key"].startswith("target") for c in conflicts))
        self.assertFalse(any(c["key"].startswith("reading") for c in conflicts))
        # gender 一致 → 無 gender 衝突；target/reading 衝突被過濾
        self.assertFalse(any(c["key"] == "gender" for c in conflicts))

    def test_resolve_votes_exclude_fields(self) -> None:
        """_resolve_votes exclude_fields：leaf 完全跳過（不 resolved/unresolved）。"""
        from trans_novel.agents.analyzer import _resolve_votes

        base = {}
        evidence = [
            {"target": "与野", "gender": "女"},
            {"target": "與野莉々子", "gender": "女"},
        ]
        resolved, unresolved, _ = _resolve_votes(
            base, evidence, ("gender",), exclude_fields=("target", "reading")
        )
        self.assertNotIn("target", resolved)
        self.assertNotIn("target", unresolved)
        self.assertEqual(resolved.get("gender"), "女")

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

    def test_malformed_characters_list_falls_back(self) -> None:
        """POC R3：LLM 回錯形（頂層 {"characters":[...]}）→ 走抽樣+確定性投票回退，不寫已處理 digest。"""
        fx = _OrchFixture()
        orch = fx.orch

        def malformed(system, user, *, tier="strong", key=None, default=None, max_tokens=None):
            return {"characters": [{"source": "与野", "target": "与野", "gender": "女"}]}

        orch.analyzer._ask_json = malformed  # type: ignore[method-assign]
        sampling = {"source": "与野", "target": "与野", "gender": "女"}
        evidence = [
            {"source": "与野", "target": "与野", "gender": "女"},
            {"source": "与野", "target": "与野", "gender": "女"},
            {"source": "与野", "target": "與野莉々子", "gender": "男"},
        ]
        merged, conflicts = orch.analyzer.vote_merge_character(
            "与野", sampling, evidence, aliases=["与野"], book_brief=""
        )
        # 錯形 → 回退抽樣 + 確定性投票結果（不寫已處理 digest）
        self.assertEqual(merged["source"], "与野")
        self.assertEqual(merged["target"], "与野")  # 抽樣值（target 不走投票）
        self.assertEqual(merged["gender"], "女")  # 多數票（女 2 vs 男 1）
        self.assertEqual(merged["aliases"], ["与野"])
        self.assertTrue(any(c["key"] == "gender" for c in conflicts))  # 衝突記錄保留

    def test_source_mismatch_fallback_records_fallback_out(self) -> None:
        """POC R3 follow-up：LLM 回傳非空 source 且 ≠ requested canonical → 走回退，
        fallback_out 記錄該 canonical（使 reconcile 不寫新 digest、重跑可重試）。"""
        fx = _OrchFixture()
        orch = fx.orch

        def mismatch(system, user, *, tier="strong", key=None, default=None, max_tokens=None):
            # LLM 回傳的 source 與請求 canonical 不符（歷史 65 筆實證 pattern）
            return {"source": "与野莉々子", "target": "与野", "gender": "女"}

        orch.analyzer._ask_json = mismatch  # type: ignore[method-assign]
        sampling = {"source": "与野", "target": "与野", "gender": "女"}
        evidence = [
            {"source": "与野", "target": "与野", "gender": "女"},
            {"source": "与野", "target": "与野", "gender": "女"},
        ]
        fallbacks: list[str] = []
        merged, _ = orch.analyzer.vote_merge_character(
            "与野", sampling, evidence, aliases=["与野"], book_brief="", fallback_out=fallbacks
        )
        # source 不符 → 走回退；fallback_out 記錄該 canonical
        self.assertEqual(fallbacks, ["与野"])
        self.assertEqual(merged["source"], "与野")  # host 設為 requested
        self.assertEqual(merged["target"], "与野")  # 抽樣值（target 不走投票）
        self.assertEqual(merged["gender"], "女")  # 多數票
        self.assertEqual(merged["aliases"], ["与野"])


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

    def test_malformed_terms_list_falls_back(self) -> None:
        """POC R3：LLM 回錯形（頂層 {"terms":[...]}）→ 走抽樣+確定性投票回退。"""
        fx = _OrchFixture()
        orch = fx.orch

        def malformed(system, user, *, tier="strong", key=None, default=None, max_tokens=None):
            return {"terms": [{"source": "服食ウイルス", "target": "服食病毒"}]}

        orch.analyzer._ask_json = malformed  # type: ignore[method-assign]
        sampling = {"source": "服食ウイルス", "target": "既有譯名", "reading": "ふくよう", "type": "术语"}
        evidence = [
            {"source": "服食ウイルス", "target": "服食病毒"},
            {"source": "服食ウイルス", "target": "服食病毒"},
            {"source": "服食ウイルス", "target": "服用病毒"},
        ]
        merged, _ = orch.analyzer.vote_merge_term(
            "服食ウイルス", sampling, evidence, aliases=["服食ウイルス"], book_brief=""
        )
        # 錯形 → 回退抽樣 + 確定性投票結果
        self.assertEqual(merged["source"], "服食ウイルス")
        self.assertEqual(merged["target"], "服食病毒")  # 多數票（服食病毒 2 vs 服用病毒 1）
        self.assertEqual(merged["reading"], "ふくよう")  # 抽樣值保留（reading 不走投票）
        self.assertEqual(merged["type"], "术语")
        self.assertEqual(merged["aliases"], ["服食ウイルス"])

    def test_term_source_mismatch_fallback_records_fallback_out(self) -> None:
        """POC R3 follow-up：術語 vote LLM 回傳非空 source ≠ requested → 走回退 + fallback_out 記錄。"""
        fx = _OrchFixture()
        orch = fx.orch

        def mismatch(system, user, *, tier="strong", key=None, default=None, max_tokens=None):
            # LLM 回傳的 source 與請求 canonical 不符
            return {"source": "別名X", "target": "服食病毒", "type": "术语"}

        orch.analyzer._ask_json = mismatch  # type: ignore[method-assign]
        sampling = {"source": "服食ウイルス", "target": "既有譯名", "reading": "ふくよう", "type": "术语"}
        evidence = [
            {"source": "服食ウイルス", "target": "服食病毒"},
            {"source": "服食ウイルス", "target": "服食病毒"},
        ]
        fallbacks: list[str] = []
        merged, _ = orch.analyzer.vote_merge_term(
            "服食ウイルス", sampling, evidence, aliases=["服食ウイルス"], book_brief="",
            fallback_out=fallbacks,
        )
        # source 不符 → 走回退；fallback_out 記錄該 canonical
        self.assertEqual(fallbacks, ["服食ウイルス"])
        self.assertEqual(merged["source"], "服食ウイルス")  # host 設為 requested
        self.assertEqual(merged["target"], "服食病毒")  # 多數票
        self.assertEqual(merged["reading"], "ふくよう")  # 抽樣值保留
        self.assertEqual(merged["aliases"], ["服食ウイルス"])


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

        def fake_vote(source, sampling_entry, chapter_evidence, aliases, book_brief="", fallback_out=None):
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
            vote=lambda source, sampling_entry, chapter_evidence, aliases, book_brief="", fallback_out=None: (
                {"source": source, "target": source, "aliases": list(aliases)},
                [],
            ),
        )
        fx.store.save_character_evidence(0, [{"source": "A", "target": "A"}])
        fx.store.save_character_evidence(1, [{"source": "A", "target": "A"}])
        result1, _ = fx.und._reconcile_bible(fx.store, {}, "")
        vote_calls: list[str] = []

        def spy_vote(source, sampling_entry, chapter_evidence, aliases, book_brief="", fallback_out=None):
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

        def spy_vote(source, sampling_entry, chapter_evidence, aliases, book_brief="", fallback_out=None):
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

        def fake_vote(source, sampling_entry, chapter_evidence, aliases, book_brief="", fallback_out=None):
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
        # 角色 conflict 落点：canonical.json["conflicts"]（本 task：角色 vote 冲突唯一落点）
        canon_data = fx.store.load_canonical() or {}
        self.assertTrue(canon_data.get("conflicts"))
        # analysis.json 不再含 character_conflicts 键
        self.assertNotIn("character_conflicts", analysis)

    def test_existing_master_identity_keep_wins(self):
        """R7b — 既有 master 的已知 target/reading 永不覆寫（fill-only 語意）。

        live bug：master 命名是手動的（nlp-fix），且僅 2/18 記錄帶 manual 旗標
        → flag-gating 不足；merge 的 vote/LLM 不得覆寫既有身份欄位。
        """
        fx = _OrchFixture()

        def bad_vote(source, sampling_entry, chapter_evidence, aliases, book_brief="", fallback_out=None):
            # 模擬 vote/LLM 產出錯誤身份值
            return (
                {"source": source, "target": "錯誤新名", "reading": "wrong-kana", "aliases": list(aliases)},
                [],
            )

        self._install(
            fx.orch,
            canonicalize=lambda *a, **k: {"characters": {}, "terms": {}},
            vote=bad_vote,
        )
        analysis = {
            "characters": [
                {"source": "M", "aliases": ["A"], "target": "正名", "reading": "カナ"},
            ],
            "terms": [],
        }
        fx.store.save_character_evidence(0, [{"source": "A", "target": "A"}])
        result, _ = fx.und._reconcile_bible(fx.store, analysis, "")
        rec = next(c for c in result["characters"] if c["source"] == "M")
        self.assertEqual(rec["target"], "正名")  # 既有 target 永不覆寫
        self.assertEqual(rec["reading"], "カナ")  # 既有 reading 永不覆寫

        # fill-only：既有記錄缺 reading → vote 值 FILL（不視為覆寫）
        analysis2 = {"characters": [{"source": "M", "aliases": ["A"], "target": "正名"}], "terms": []}
        result2, _ = fx.und._reconcile_bible(fx.store, analysis2, "")
        rec2 = next(c for c in result2["characters"] if c["source"] == "M")
        self.assertEqual(rec2["target"], "正名")
        self.assertEqual(rec2["reading"], "wrong-kana")  # 缺值 → FILL

    def test_digest_kept_for_canon_not_raw_source(self):
        """R9 — canon master 名不是任何 raw source 時 digest 不被丟失。

        live bug：save 過濾用 all_char_sources（raw 集）→ master 名≠raw source
        的 canon digest 被靜默丟失（7 主角 full re-merge 後丟失 digest）。
        """
        fx = _OrchFixture()
        votes: list[str] = []

        def fake_vote(source, sampling_entry, chapter_evidence, aliases, book_brief="", fallback_out=None):
            votes.append(source)
            return ({"source": source, "target": source, "aliases": list(aliases)}, [])

        self._install(
            fx.orch,
            canonicalize=lambda *a, **k: {"characters": {}, "terms": {}},
            vote=fake_vote,
        )
        # pre-seed master M + alias A（master 名 M 不是 raw source）
        analysis = {"characters": [{"source": "M", "aliases": ["A"], "target": "M"}], "terms": []}
        fx.store.save_character_evidence(0, [{"source": "A", "target": "A"}])
        result1, _ = fx.und._reconcile_bible(fx.store, analysis, "")
        self.assertIn("M", result1.get("characters_digest") or {})  # digest 保留（非丟失）
        self.assertTrue(any(c["source"] == "M" for c in result1["characters"]))

        # 重跑（證據不變）→ digest 命中 early-exit、零 LLM、master 記錄保留
        votes.clear()
        result2, merged2 = fx.und._reconcile_bible(fx.store, fx.store.load_analysis() or {}, "")
        self.assertEqual(votes, [])  # 零 LLM
        self.assertEqual(merged2, 0)
        self.assertTrue(any(c["source"] == "M" for c in result2["characters"]))  # 不被清空
        self.assertEqual(
            result2["characters_digest"].get("M"), result1["characters_digest"]["M"]
        )

    def test_conflict_remap_and_orphan_drop(self):
        """R10 — stale canonical 名 remap 到當前 master；orphan 丟棄 + event。

        live bug：character_conflicts 同時累積 stale 短名（波多江/柊木…）與
        現名，F1 只認現名 → stale 行無界累積（177 行實證）。
        """
        fx = _OrchFixture()

        def fake_vote(source, sampling_entry, chapter_evidence, aliases, book_brief="", fallback_out=None):
            return ({"source": source, "target": source, "aliases": list(aliases)}, [])

        self._install(
            fx.orch,
            canonicalize=lambda *a, **k: {"characters": {}, "terms": {}},
            vote=fake_vote,
        )
        # 第一輪：建立 M1/M2 master + 存 digest
        analysis = {
            "characters": [
                {"source": "M1", "aliases": ["A1"], "target": "M1"},
                {"source": "M2", "aliases": ["A2"], "target": "M2"},
            ],
            "terms": [],
        }
        fx.store.save_character_evidence(0, [{"source": "A1", "target": "A1"}])
        fx.store.save_character_evidence(1, [{"source": "A2", "target": "A2"}])
        fx.und._reconcile_bible(fx.store, analysis, "")
        saved = fx.store.load_analysis() or {}
        self.assertIn("M1", saved.get("characters_digest") or {})
        self.assertIn("M2", saved.get("characters_digest") or {})

        # 注入 stale conflict（A2 = M2 的 alias；幽靈 = 無對應 orphan）
        # + 改 A1 證據 → 第二輪 M1 重 merge、M2 digest 命中
        # 舊落點 character_conflicts 會經一次性遷移併入 canonical.json["conflicts"] 並從 analysis 刪鍵
        saved["character_conflicts"] = [
            {"canonical": "A2", "key": "gender", "values": {"女": 1}, "resolved": "女", "reason": "多数"},
            {"canonical": "幽靈", "key": "gender", "values": {"男": 1}, "resolved": "男", "reason": "多数"},
        ]
        fx.store.save_analysis(saved)
        fx.store.save_character_evidence(0, [{"source": "A1", "target": "A1改"}])
        result, _ = fx.und._reconcile_bible(fx.store, fx.store.load_analysis() or {}, "")
        # 角色 conflict 落点：canonical.json["conflicts"]（本 task）
        confs = (fx.store.load_canonical() or {}).get("conflicts") or []
        # analysis.json 不再含 character_conflicts 键
        self.assertNotIn("character_conflicts", result)
        # stale A2 → remap 到 M2；M2 不在 needs_merge → 行保留且 canonical 已更新為 M2
        self.assertTrue(any(c["canonical"] == "M2" and c["key"] == "gender" for c in confs))
        self.assertFalse(any(c.get("canonical") == "A2" for c in confs))
        # orphan（無 master 也無 alias）→ 丟棄
        self.assertFalse(any(c.get("canonical") == "幽靈" for c in confs))
        # orphan drop 有 log event
        import json

        with open(fx.store.event_log_path, encoding="utf-8") as f:
            events = [json.loads(line) for line in f if line.strip()]
        self.assertTrue(any(e.get("event") == "conflict_orphan_dropped" for e in events))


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

        def fake_vote(source, sampling_entry, term_evidence, aliases, book_brief="", fallback_out=None):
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

        def fake_vote(source, sampling_entry, term_evidence, aliases, book_brief="", fallback_out=None):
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

        def fake_vote(source, sampling_entry, chapter_evidence, aliases, book_brief="", fallback_out=None):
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
        # 角色 conflict 落点：canonical.json["conflicts"]（本 task：角色 vote 冲突唯一落点）
        canon1 = fx.store.load_canonical() or {}
        self.assertEqual(len(canon1.get("conflicts") or []), 1)
        self.assertNotIn("character_conflicts", analysis)
        # 第二輪：新增術語（角色證據不變）→ 角色 digest 命中，不重 merge
        fx.store.save_term_evidence(0, [{"source": "T", "target": "甲"}])
        fx.store.save_term_evidence(1, [{"source": "T", "target": "甲"}])

        def fake_vote_term(source, sampling_entry, term_evidence, aliases, book_brief="", fallback_out=None):
            return ({"source": source, "target": "甲", "aliases": list(aliases)}, [])

        fx.orch.analyzer.vote_merge_term = fake_vote_term
        analysis, _ = fx.und._reconcile_bible(fx.store, fx.store.load_analysis() or {}, "")
        canon2 = fx.store.load_canonical() or {}
        self.assertTrue(
            any(c.get("canonical") == "A" for c in (canon2.get("conflicts") or []))
        )  # F1 保留（角色 conflict 在 canonical.json，术语变更不清空历史角色 conflict）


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
            lambda source, sampling_entry, chapter_evidence, aliases, book_brief="", fallback_out=None: (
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


class TestPlaceholderAbsence(unittest.TestCase):
    """R1 — 占位值在投票中視為 absence，不得贏票。"""

    def test_placeholders_not_counted(self) -> None:
        from trans_novel.agents.analyzer import _count_votes

        entries = [
            {"target": "与野", "note": "未在本章直接描寫"},
            {"target": "与野", "note": "未詳述"},
            {"target": "与野", "note": "冷静"},
        ]
        counts = _count_votes(entries)
        # note 是 rich 字段，host 不計票；但 target 計票
        self.assertEqual(counts["target"], {"与野": 3})
        # 占位值不進 counts（rich 字段整體排除，但標量字段會過濾）

    def test_placeholder_values_are_absence(self) -> None:
        from trans_novel.agents.analyzer import _is_unknown_value

        self.assertTrue(_is_unknown_value("未在本章直接描寫"))
        self.assertTrue(_is_unknown_value("未詳述"))
        self.assertTrue(_is_unknown_value("不明"))
        self.assertTrue(_is_unknown_value("未知"))
        self.assertTrue(_is_unknown_value(""))
        self.assertTrue(_is_unknown_value(None))
        self.assertFalse(_is_unknown_value("冷静"))
        self.assertFalse(_is_unknown_value("女"))

    def test_placeholder_family_corpus_anchored(self) -> None:
        """R8 — 占位家族判定：corpus 實證變體（含 日常中未描寫）皆為 absence。

        錨點：research/merge-dataset-review.md 占位普查 + ch5.json:7559
        「電視訪談中正式語域；日常中未描寫」。
        """
        from trans_novel.agents.analyzer import _is_unknown_value

        # corpus 實證家族變體（未 + 占位動詞）
        for placeholder in (
            "日常中未描寫",
            "未直接呈現",
            "未在本章詳述",
            "未直接登場",
            "未出現",
            "未在本章直接展現",
        ):
            self.assertTrue(_is_unknown_value(placeholder), placeholder)
        # 否定例：含「未」但無占位動詞的真實值 → 非 absence
        self.assertFalse(_is_unknown_value("未來"))
        self.assertFalse(_is_unknown_value("尚未決定立場"))
        self.assertFalse(_is_unknown_value("女"))

    def test_funnel_compound_keeps_real_segment(self) -> None:
        """R8 — compound 值（corpus ch5.json:7559）拆子句後保留真實段。"""
        from trans_novel.agents.analyzer import _funnel_unknown_variants

        self.assertEqual(
            _funnel_unknown_variants("電視訪談中正式語域；日常中未描寫"),
            "電視訪談中正式語域",
        )
        # 全占位 → 歸一為 不明
        self.assertEqual(_funnel_unknown_variants("日常中未描寫"), "不明")
        # 真實值含「未」但無占位動詞 → 原樣保留
        self.assertEqual(_funnel_unknown_variants("未來的發展方向"), "未來的發展方向")

    def test_funnel_normalizes_variants(self) -> None:
        from trans_novel.agents.analyzer import _funnel_unknown_variants

        self.assertEqual(_funnel_unknown_variants("未在本章直接描寫"), "不明")
        self.assertEqual(_funnel_unknown_variants("未詳述"), "不明")
        # compound 值：拆子句、丟棄占位段、保留真實段
        self.assertEqual(
            _funnel_unknown_variants("第一人稱未詳述；稱呼主角用「波多江」"),
            "稱呼主角用「波多江」",
        )
        # 非占位值原樣返回
        self.assertEqual(_funnel_unknown_variants("冷靜"), "冷靜")


class TestUnionCap(unittest.TestCase):
    """R5 — 多子句 union 上限 N=3，specificity 排序。"""

    def test_specificity_orders_union(self) -> None:
        from trans_novel.agents.analyzer import _union_clauses

        # E CUP (5 alnum) 勝過 巨乳 (2 CJK)
        values = ["E CUP", "巨乳"]
        vote_counts = {"E CUP": 1, "巨乳": 1}
        result = _union_clauses(values, vote_counts)
        # E CUP specificity=5 (E,C,U,P + space? no, alnum only: E,C,U,P = 4... wait)
        # Actually "E CUP" has E,C,U,P = 4 alnum chars; "巨乳" has 2 CJK chars
        # E CUP wins on specificity
        self.assertEqual(result, "E CUP。巨乳")

    def test_union_capped_at_3(self) -> None:
        from trans_novel.agents.analyzer import _union_clauses

        values = ["甲", "乙", "丙", "丁", "戊"]
        vote_counts = {v: 1 for v in values}
        result = _union_clauses(values, vote_counts)
        # 5 個等票等長 → 字串 Unicode 序取前 3（丁 U+4E01, 丙 U+4E19, 乙 U+4E59）
        self.assertEqual(result, "丁。丙。乙")

    def test_single_clause_wins_directly(self) -> None:
        from trans_novel.agents.analyzer import _union_clauses

        # 所有值拆子句後只剩 1 個不同子句 → 直接贏
        values = ["未在本章直接描寫；冷靜", "冷靜"]
        vote_counts = {"未在本章直接描寫；冷靜": 1, "冷靜": 1}
        result = _union_clauses(values, vote_counts)
        # "未在本章直接描寫；冷靜" 拆成 ["未在本章直接描寫", "冷靜"]，占位丟棄 → 剩 "冷靜"
        # "冷靜" 本身就是 "冷靜"
        # 去重後只有 "冷靜" 一個子句 → 直接贏
        self.assertEqual(result, "冷靜")


class TestPragmaticsRescue(unittest.TestCase):
    """R3 — LLM 回空 pragmatics 時，逐子鍵從章節證據補救。"""

    def test_rescue_fills_empty_pragmatics_from_evidence(self) -> None:
        fx = _OrchFixture()
        orch = fx.orch

        def empty_llm(system, user, *, tier="strong", key=None, default=None, max_tokens=None):
            # 模擬 LLM 回 truthy-but-empty pragmatics dict（7 欄全空）
            return {
                "source": "大海渡幸代",
                "pragmatics": {
                    "tenor": "", "deixis": "", "stance": "",
                    "act": "", "modality": "", "register": "", "target_voice": "",
                },
            }

        orch.analyzer._ask_json = empty_llm  # type: ignore[method-assign]
        sampling = {"source": "大海渡幸代", "target": "大海渡幸代"}
        evidence = [
            {
                "source": "大海渡幸代",
                "pragmatics": {
                    "tenor": "電視新聞正式語域",
                    "deixis": "用「幸代」稱呼",
                    "stance": "權威姿態",
                    "act": "提問/追問",
                    "modality": "確定性高",
                    "register": "正式學術語域",
                    "target_voice": "台灣繁中正式口語",
                },
            },
            {
                "source": "大海渡幸代",
                "pragmatics": {
                    "tenor": "未在本章直接描寫",
                    "deixis": "未在本章直接描寫",
                    "stance": "未在本章直接描寫",
                    "act": "未在本章直接描寫",
                    "modality": "未在本章直接描寫",
                    "register": "未在本章直接描寫",
                    "target_voice": "未在本章直接描寫",
                },
            },
        ]
        merged, _ = orch.analyzer.vote_merge_character(
            "大海渡幸代", sampling, evidence, aliases=["大海渡幸代"], book_brief=""
        )
        prag = merged.get("pragmatics")
        self.assertIsInstance(prag, dict)
        # 7 欄應從證據補救（非空）
        for key in ("tenor", "deixis", "stance", "act", "modality", "register", "target_voice"):
            self.assertNotEqual(prag.get(key, ""), "", f"pragmatics.{key} 不應為空")
            self.assertNotIn(prag.get(key, ""), ("未在本章直接描寫", "未詳述", "不明", "未知"))


class TestCharacterConflictsCanonical(unittest.TestCase):
    """本 task：角色 vote 冲突唯一落点 = canonical.json["conflicts"]；
    analysis.json 不再含 character_conflicts 键。覆盖去重 / 删键 / 重放收敛。"""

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

    def _install(self, orch, vote):
        orch.analyzer.canonicalize_sources = self._identity_canonicalize
        orch.analyzer.vote_merge_character = vote

    @staticmethod
    def _gender_conflict(source):
        return {
            "canonical": source,
            "key": "gender",
            "values": {"男": 1, "女": 1},
            "resolved": "男",
            "reason": "多数",
        }

    def test_conflict_lands_in_canonical_and_key_deleted(self):
        fx = _OrchFixture()

        def vote(source, sampling_entry, chapter_evidence, aliases, book_brief="", fallback_out=None):
            return (
                {"source": source, "target": source, "aliases": list(aliases)},
                [self._gender_conflict(source)],
            )

        self._install(fx.orch, vote)
        fx.store.save_character_evidence(0, [{"source": "A", "target": "A"}])
        analysis, _ = fx.und._reconcile_bible(fx.store, {}, "")
        # analysis.json 不再含 character_conflicts 键
        self.assertNotIn("character_conflicts", analysis)
        # 角色 conflict 落 canonical.json["conflicts"]
        canon = fx.store.load_canonical() or {}
        self.assertEqual(len(canon.get("conflicts") or []), 1)
        self.assertEqual(canon["conflicts"][0]["canonical"], "A")

    def test_conflict_dedup_no_duplicates(self):
        fx = _OrchFixture()

        def vote(source, sampling_entry, chapter_evidence, aliases, book_brief="", fallback_out=None):
            return (
                {"source": source, "target": source, "aliases": list(aliases)},
                [self._gender_conflict(source)],
            )

        self._install(fx.orch, vote)
        fx.store.save_character_evidence(0, [{"source": "A", "target": "A"}])
        fx.und._reconcile_bible(fx.store, {}, "")
        # 第二輪：新增術語（角色證據不變）→ 角色 digest 命中，不重 merge
        fx.store.save_term_evidence(0, [{"source": "T", "target": "甲"}])
        fx.store.save_term_evidence(1, [{"source": "T", "target": "甲"}])
        fx.orch.analyzer.vote_merge_term = (
            lambda source, sampling_entry, term_evidence, aliases, book_brief="", fallback_out=None: (
                {"source": source, "target": "甲", "aliases": list(aliases)},
                [],
            )
        )
        fx.und._reconcile_bible(fx.store, fx.store.load_analysis() or {}, "")
        canon = fx.store.load_canonical() or {}
        conflicts = canon.get("conflicts") or []
        keys = [(str(c.get("canonical", "")), str(c.get("key", ""))) for c in conflicts]
        self.assertEqual(len(keys), len(set(keys)), "conflicts 不得有重复 (canonical,key)")
        # F1：角色 conflict 保留（术语变更不清空历史角色 conflict）
        self.assertTrue(any(c.get("canonical") == "A" for c in conflicts))

    def test_rerun_convergence_byte_identical(self):
        fx = _OrchFixture()
        calls = []

        def vote(source, sampling_entry, chapter_evidence, aliases, book_brief="", fallback_out=None):
            calls.append(source)
            return (
                {"source": source, "target": source, "aliases": list(aliases)},
                [self._gender_conflict(source)],
            )

        self._install(fx.orch, vote)
        fx.store.save_character_evidence(0, [{"source": "A", "target": "A"}])
        fx.und._reconcile_bible(fx.store, {}, "")
        analysis_before = fx.store.load_analysis()
        canonical_before = fx.store.load_canonical()
        calls_before = len(calls)
        # 证据不变重跑 → 零 LLM（vote 不再被调用）+ 两文件逐位元不变
        fx.und._reconcile_bible(fx.store, fx.store.load_analysis() or {}, "")
        self.assertEqual(len(calls), calls_before, "证据不变重跑应零 LLM")
        self.assertEqual(fx.store.load_analysis(), analysis_before)
        self.assertEqual(fx.store.load_canonical(), canonical_before)


class TestDeixisSubkeyVote(unittest.TestCase):
    """P0 — 莉々子 deixis sub-key 投票：7x アタシ vs 1x あたし → self=アタシ。"""

    def test_deixis_self_majority_wins(self) -> None:
        """最小樣本：8 條 deixis（7x アタシ句式各異 + 1x あたし），
        斷言 pragmatics.deixis.self resolved=アタシ，合回字串不含「自稱「あたし」」。"""
        from trans_novel.agents.analyzer import (
            _count_votes,
            _parse_deixis_subkeys,
            _reconstruct_deixis_string,
            _resolve_votes,
        )

        # 模擬 8 條章證據（7 章含 アタシ，1 章含 あたし）
        evidence = [
            {"source": "与野莉々子", "pragmatics": {"deixis": "稱主角「秀一」，自稱「アタシ」"}},
            {"source": "与野莉々子", "pragmatics": {"deixis": "用「アタシ」自稱，稱對方「お前」"}},
            {"source": "与野莉々子", "pragmatics": {"deixis": "自稱「アタシ」，稱波多江為「秀一」"}},
            {"source": "与野莉々子", "pragmatics": {"deixis": "自稱「アタシ」"}},
            {"source": "与野莉々子", "pragmatics": {"deixis": "自稱「アタシ」，稱波多江為「秀一くん」"}},
            {"source": "与野莉々子", "pragmatics": {"deixis": "自稱「アタシ」"}},
            {"source": "与野莉々子", "pragmatics": {"deixis": "自稱「アタシ」，稱波多江為「秀一」"}},
            {"source": "与野莉々子", "pragmatics": {"deixis": "自稱「あたし」，稱波多江為「秀一くん」"}},
        ]

        # 1. 驗證 _parse_deixis_subkeys 正確解析
        parsed = _parse_deixis_subkeys("自稱「アタシ」，稱波多江為「秀一」")
        self.assertEqual(parsed.get("self"), "アタシ")
        self.assertEqual(parsed.get("波多江"), "秀一")

        # 2. 驗證 _count_votes 對 pragmatics.deixis 走 sub-key 計票
        counts = _count_votes(evidence)
        # self 子鍵：アタシ 7 票，あたし 1 票
        self.assertEqual(counts.get("pragmatics.deixis.self", {}).get("アタシ"), 7)
        self.assertEqual(counts.get("pragmatics.deixis.self", {}).get("あたし"), 1)

        # 3. 驗證 _resolve_votes：self 多數贏（アタシ 7 票 vs あたし 1 票）
        base = {"source": "与野莉々子", "pragmatics": {"deixis": "自稱「あたし」"}}
        resolved, unresolved, reasons = _resolve_votes(
            base, evidence, ("gender",), exclude_fields=("target", "reading")
        )
        # self 子鍵多數贏
        self.assertEqual(resolved.get("pragmatics.deixis.self"), "アタシ")
        self.assertEqual(reasons.get("pragmatics.deixis.self"), "多数")

        # 4. 驗證 _reconstruct_deixis_string 合回字串
        deixis_str = _reconstruct_deixis_string(resolved)
        self.assertIn("アタシ", deixis_str)
        self.assertNotIn("あたし", deixis_str)
        # 合回字串應含「自稱「アタシ」」
        self.assertIn("自稱「アタシ」", deixis_str)

    def test_deixis_unresolved_subkey_filled_from_fallback(self) -> None:
        """check 修：resolved sub-key 權威；unresolved relation sub-key 由
        fallback（LLM 裁決字串）補入，不得被 reconstruct 靜默丟棄。"""
        from trans_novel.agents.analyzer import _reconstruct_deixis_string

        resolved = {"pragmatics.deixis.self": "アタシ"}
        unresolved = ["pragmatics.deixis.波多江"]
        fallback = "自稱「あたし」，稱波多江為「秀一くん」"
        s = _reconstruct_deixis_string(
            resolved, unresolved=unresolved, fallback_deixis=fallback
        )
        self.assertIn("自稱「アタシ」", s)          # resolved 權威
        self.assertNotIn("自稱「あたし」", s)       # 抽樣污染值不得回灌 resolved 鍵
        self.assertIn("稱波多江為「秀一くん」", s)   # unresolved 由 LLM 裁決補入

    def test_deixis_raw_fallback_not_duplicated(self) -> None:
        """resolved sub-key 存在時，fallback 的 raw 整串不得重複併入。"""
        from trans_novel.agents.analyzer import _reconstruct_deixis_string

        resolved = {"pragmatics.deixis.self": "アタシ"}
        fallback = "自稱「アタシ」（語焉不詳）"
        s = _reconstruct_deixis_string(
            resolved, unresolved=["pragmatics.deixis.raw"], fallback_deixis=fallback
        )
        self.assertEqual(s, "自稱「アタシ」")

    def test_deixis_kana_relation_parsed(self) -> None:
        """check 修：relation 名含片假名/平假名（リリ/ママ）必須解析，不得丟失。"""
        from trans_novel.agents.analyzer import _parse_deixis_subkeys

        parsed = _parse_deixis_subkeys("自稱「アタシ」，稱リリ為「リリちゃん」")
        self.assertEqual(parsed.get("self"), "アタシ")
        self.assertEqual(parsed.get("リリ"), "リリちゃん")

    def test_deixis_sampling_guard_membership(self) -> None:
        """check 修：deixis sub-key 平票時，抽樣值必須是候選值之一才可用；
        抽樣值不在票倉 → unresolved（不覆寫 surface 證據）。"""
        from trans_novel.agents.analyzer import _resolve_votes

        evidence = [
            {"pragmatics": {"deixis": "自稱「アタシ」"}},
            {"pragmatics": {"deixis": "自稱「わたし」"}},
        ]
        # base deixis 呈結構形狀（dict）→ 通用抽樣 tie-break 若先跑會無護欄覆寫
        base = {"pragmatics": {"deixis": {"self": "あたし"}}}
        resolved, unresolved, _reasons = _resolve_votes(
            base, evidence, ("gender",), exclude_fields=("target", "reading")
        )
        # あたし 不在票倉（{アタシ:1, わたし:1}）→ 不得覆寫 → unresolved
        self.assertNotIn("pragmatics.deixis.self", resolved)
        self.assertIn("pragmatics.deixis.self", unresolved)


if __name__ == "__main__":
    unittest.main()
