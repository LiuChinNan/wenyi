"""统一 no-content 章判定 + digest 回填 + prepare 报数修正（09-02-scope-skip-consistency）。

覆盖 PRD F1/F2/F3：
- F1：`PreparationService.sample_text` 改用 `_is_meta_chapter` SSOT 过滤章（200–999 字
  偽敘事章排除；全书皆 meta 回退不排除）。
- F2：`_map_chapter_evidence` 对「chapter_analysis 六键齐全但 source_digest 空」的章做
  digest-only 回填（只补 digest，不重跑分析，零 analyze 请求；既有 digest 完整章 0 请求）。
- F3：CLI prepare 报数分母 = 叙事章数（排除 meta 章），meta 章数附注。
"""

from __future__ import annotations

import os
import tempfile
import unittest
from contextlib import nullcontext
from unittest.mock import patch

from typer.testing import CliRunner

from tests.fake_llm import routing_handler
from trans_novel.cli import app
from trans_novel.config import Config
from trans_novel.ingest.models import Chapter, Document, Segment
from trans_novel.llm.providers.fake import FakeClient
from trans_novel.pipeline.orchestrator import Orchestrator
from trans_novel.pipeline.preparation import PreparationService
from trans_novel.pipeline.runstore import RunStore
from trans_novel.pipeline.understanding import UnderstandingService


def _config(state_dir: str) -> Config:
    return Config.from_dict(
        {
            "language": {"source": "ja", "target": "zh"},
            "llm": {
                "provider": "fake",
                "tiers": {
                    "strong": {"model": "p"},
                    "cheap": {"model": "f"},
                    "fast": {"model": "q"},
                },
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


def _complete_analysis() -> dict:
    """构造六风格键齐全的 chapter_analysis（F2 用）。"""
    return {
        "characters": [{"source": "綾小路", "target": "绫小路", "gender": "男"}],
        "terms": [],
        "style_note": "冷峻克制",
        "tone": "冷峻",
        "narration": "克制",
        "pacing": "缓慢",
        "register": "书面",
        "dialogue_style": "简洁",
        "rhetoric": "少用",
    }


class TestSampleTextMetaExclusion(unittest.TestCase):
    """F1：sample_text 改用 _is_meta_chapter SSOT 过滤章。"""

    def test_excludes_pseudo_narrative_meta_chapter(self):
        """200–999 字偽敘事章（<1000 → meta）不入样；叙事章（≥1000）入样。"""
        doc = Document(
            title="t",
            source_lang="ja",
            target_lang="zh",
            fmt="txt",
            chapters=[
                Chapter(index=0, title="", segments=[Segment(index=0, source="叙" * 1200)]),
                Chapter(index=1, title="", segments=[Segment(index=0, source="偽" * 500)]),
                Chapter(index=2, title="", segments=[Segment(index=0, source="叙" * 1200)]),
            ],
        )
        sample = PreparationService.sample_text(doc)
        # 偽敘事章（500 字）被排除；叙事章被选入
        self.assertNotIn("偽", sample)
        self.assertIn("叙", sample)

    def test_all_meta_fallback_no_exclusion(self):
        """全书皆 meta（<1000 字）→ 回退不排除，样本仍产出（含全部章内容）。"""
        doc = Document(
            title="t",
            source_lang="ja",
            target_lang="zh",
            fmt="txt",
            chapters=[
                Chapter(index=0, title="", segments=[Segment(index=0, source="甲" * 300)]),
                Chapter(index=1, title="", segments=[Segment(index=0, source="乙" * 300)]),
            ],
        )
        sample = PreparationService.sample_text(doc)
        self.assertIn("甲", sample)
        self.assertIn("乙", sample)

    def test_labeled_false_uses_pure_source(self):
        """labeled=False（语言检测）：纯 source，且 meta 章同样被 _is_meta_chapter 排除。"""
        doc = Document(
            title="t",
            source_lang="ja",
            target_lang="zh",
            fmt="txt",
            chapters=[
                Chapter(index=0, title="", segments=[Segment(index=0, source="叙" * 1200)]),
                Chapter(index=1, title="", segments=[Segment(index=0, source="偽" * 500)]),
            ],
        )
        plain = PreparationService.sample_text(doc, labeled=False)
        self.assertNotIn("偽", plain)
        self.assertIn("叙", plain)


class TestDigestOnlyBackfill(unittest.TestCase):
    """F2：digest-only 回填——分析已完成但 digest 缺失的章，重跑只补 digest。"""

    def _seed_store(self, d: str, *, with_digest: bool) -> tuple[Config, RunStore, FakeClient]:
        state_dir = os.path.join(d, "state")
        cfg = _config(state_dir)
        store = RunStore(state_dir)
        # 构造 1 个叙事章（≥1000 字，非 meta）
        doc = Document(
            title="t",
            source_lang="ja",
            target_lang="zh",
            fmt="txt",
            chapters=[
                Chapter(index=0, title="", segments=[Segment(index=0, source="叙" * 1200)]),
            ],
        )
        manifest = store.stage_document(doc)
        store.save_manifest(manifest)
        ch = store.load_chapter(0)
        ch.meta["chapter_analysis"] = _complete_analysis()
        if with_digest:
            ch.meta["source_digest"] = "既有梗概"
        store.save_chapter(ch)
        store.save_analysis({"characters": [], "terms": []})
        client = FakeClient(handler=routing_handler)
        return cfg, store, client

    def test_digest_only_backfill_unified_scan_plus_fallback(self):
        """analysis 六键齐全但 source_digest 空 → 走統掃（analyze 1 次）+ digest 回退 1 次，digest 落盘，chapter_analysis 不变。"""
        with tempfile.TemporaryDirectory() as d:
            cfg, store, client = self._seed_store(d, with_digest=False)
            orch = Orchestrator(cfg, client=client)
            svc = UnderstandingService(orch._runtime)
            svc.build(store)

            digest_calls = [c for c in client.calls if "章節梗概員" in c["messages"][0]["content"]]
            analyze_calls = [c for c in client.calls if "逐章分析师" in c["messages"][0]["content"]]
            self.assertEqual(len(analyze_calls), 1)  # 統掃 1 次（取代舊 digest_chapter 並行支）
            self.assertEqual(len(digest_calls), 1)  # 統掃 digest 空 → 回退 digest_chapter 1 次

            ch = store.load_chapter(0)
            self.assertTrue(ch.meta.get("source_digest"))  # digest 落盘
            # chapter_analysis 未被覆写（既有证据逐位元不变）
            self.assertEqual(ch.meta["chapter_analysis"], _complete_analysis())

    def test_complete_analysis_with_digest_zero_requests(self):
        """既有 digest 完整的章 → 重跑 0 请求（幂等）。"""
        with tempfile.TemporaryDirectory() as d:
            cfg, store, client = self._seed_store(d, with_digest=True)
            orch = Orchestrator(cfg, client=client)
            svc = UnderstandingService(orch._runtime)
            svc.build(store)

            digest_calls = [c for c in client.calls if "章節梗概員" in c["messages"][0]["content"]]
            analyze_calls = [c for c in client.calls if "逐章分析师" in c["messages"][0]["content"]]
            self.assertEqual(len(digest_calls), 0)
            self.assertEqual(len(analyze_calls), 0)
            ch = store.load_chapter(0)
            self.assertEqual(ch.meta.get("source_digest"), "既有梗概")  # 既有 digest 不变


class TestPrepareReportDenominator(unittest.TestCase):
    """F3：CLI prepare 报数分母 = 叙事章数，meta 章附注。"""

    def test_prepare_report_denominator_excludes_meta(self):
        """含 meta 章的書：预扫分母 = 叙事章数，meta 章数附注。"""
        cfg = Config.from_dict(
            {
                "llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}},
            }
        )
        captured = {}

        # 2 个叙事章（≥1000 字，有 digest）+ 1 个 meta 章（<1000 字，无 digest）
        narrative_src = "叙" * 1200
        meta_src = "元" * 300

        class PreparedStore:
            run_dir = "state/book"

            @staticmethod
            def load_manifest():
                return {"chapters": [{"index": 0}, {"index": 1}, {"index": 2}]}

            @staticmethod
            def load_analysis():
                return {"book_synopsis": "overview"}

            @staticmethod
            def load_chapter(index):
                if index == 2:
                    return Chapter(index=2, title="", segments=[Segment(index=0, source=meta_src)])
                return Chapter(
                    index=index,
                    title="",
                    segments=[Segment(index=0, source=narrative_src)],
                    meta={"source_digest": f"digest-{index}"},
                )

            def load_usage(self):
                return None

            def lock(self):
                return nullcontext()

        class FakeOrchestrator:
            def __init__(self, config):
                captured["config"] = config

            def prepare_for_translation(self, input_path, **kwargs):
                captured["input_path"] = input_path
                captured["prepare"] = kwargs
                return PreparedStore()

        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.pipeline.orchestrator.Orchestrator", FakeOrchestrator),
            patch("trans_novel.cli.os.path.isfile", return_value=True),
        ):
            result = CliRunner().invoke(app, ["prepare", "input.txt"])

        self.assertEqual(result.exit_code, 0, result.output)
        # 分母 = 叙事章数 2（排除 1 个 meta 章），分子 = 2（2 个叙事章有 digest）
        self.assertIn("预扫 2/2 章", result.output)
        self.assertIn("（另 1 个元文本章不参与预扫）", result.output)


if __name__ == "__main__":
    unittest.main()


class TestChapterDigestSingleContract(unittest.TestCase):
    """10-29 chapter-digest-contract-razor：章節摘要 prompt 單一契約。

    razor 判定落地：主產出（統掃 `_UNIFIED_DIGEST_FIELD`）與備援
    （`CHAPTER_DIGEST_SYSTEM`）同源；長度上限吃 `DIGEST_MAX_CHARS`；
    digest 來源可觀測（`meta["source_digest_source"]`）。
    """

    def test_backup_prompt_shares_single_contract(self):
        """備援 prompt 吃同一份 digest 規格：進度＋衣著/道具＋同一長度上限。"""
        from trans_novel.agents import prompts

        system = prompts.render("chapter_digest_system", src="ja", tgt="繁體中文")
        user = prompts.render("chapter_digest_user", src="ja", tgt="繁體中文", source="x")
        for term in ("關係與性行為進度", "衣著", "隨身道具", "主要角色", "未述",
                     f"{prompts.DIGEST_MAX_CHARS} 字"):
            self.assertIn(term, system)
        # 舊的第二份契約（≤200 字）不得殘留
        self.assertNotIn("200 字", system)
        self.assertNotIn("200 字", user)
        # 主產出同樣吃常數（單一 SSOT）
        self.assertIn(f"{prompts.DIGEST_MAX_CHARS} 字", prompts._UNIFIED_DIGEST_FIELD)
        self.assertNotIn("首欄", prompts._UNIFIED_DIGEST_FIELD)

    def test_digest_chapter_never_truncates(self):
        """`digest_chapter` **不截斷**（llm-output-preservation）：400 是 prompt 契約，
        不是准出閘；超長由 understanding 發 `digest_over_cap` 事件。"""
        from trans_novel.agents import prompts
        from trans_novel.agents.synopsis import Synopsizer

        cfg = Config.from_dict({"language": {"source": "ja", "target": "zh"}})
        client = FakeClient(
            handler=lambda messages, tier, json_mode: (
                '{"digest": "' + "梗" * 100 + '", "state": {"甲": "' + "態" * 100
                + '", "乙": "' + "樣" * 100 + '"}}'
            )
        )
        with patch.object(prompts, "DIGEST_MAX_CHARS", 12), patch.object(
            prompts, "DIGEST_STATE_MAX_CHARS", 7
        ):
            digest, state, over = Synopsizer(client, cfg).digest_chapter("源文" * 50)
        self.assertEqual(len(digest), 100)  # 不截斷（原本會切到 12）
        # state **不截斷**（llm-output-preservation）：每角色各自 400 是 prompt 意圖，
        # 超長只回報 over_cap，不丟內容
        self.assertEqual(len(state), 2)
        self.assertTrue(all(len(v) == 100 for v in state.values()))
        self.assertEqual(sorted(over), ["乙", "甲"])
        # 輸入窗吃 DIGEST_SOURCE_WINDOW（值不變，只去魔數）
        self.assertEqual(prompts.DIGEST_SOURCE_WINDOW, 8000)
        self.assertEqual(prompts.NOTE_CONTEXT_WINDOW, 12000)

    def test_fallback_marks_digest_source(self):
        """統掃回空走備援 → meta 標 `fallback`；統掃有 digest → 標 `analyzer`。"""
        with tempfile.TemporaryDirectory() as d:
            cfg, store, _client = TestDigestOnlyBackfill()._seed_store(d, with_digest=False)
            orch = Orchestrator(cfg, client=FakeClient(handler=routing_handler))
            UnderstandingService(orch._runtime).build(store)
            self.assertEqual(
                store.load_chapter(0).meta.get("source_digest_source"), "fallback"
            )

        def handler(messages, tier, json_mode):
            system = messages[0]["content"]
            if "逐章分析师" in system:
                return (
                    '{"digest": "統掃梗概", "characters": [], "terms": [], '
                    '"style_note": ""}'
                )
            return routing_handler(messages, tier, json_mode)

        with tempfile.TemporaryDirectory() as d:
            cfg, store, _client = TestDigestOnlyBackfill()._seed_store(d, with_digest=False)
            orch = Orchestrator(cfg, client=FakeClient(handler=handler))
            UnderstandingService(orch._runtime).build(store)
            ch = store.load_chapter(0)
            self.assertEqual(ch.meta.get("source_digest"), "統掃梗概")
            self.assertEqual(ch.meta.get("source_digest_source"), "analyzer")

    def test_backup_max_tokens_covers_multi_character_state(self):
        """備援 max_tokens 依「情節一項＋每角色各自」預算，不以單角色封頂（P0）。"""
        from trans_novel.agents import prompts
        from trans_novel.agents.synopsis import Synopsizer

        cfg = Config.from_dict({"language": {"source": "ja", "target": "zh"}})
        client = FakeClient(handler=lambda m, t, j: '{"digest": "d", "state": {}}')
        Synopsizer(client, cfg).digest_chapter("源文" * 50)
        self.assertEqual(
            client.calls[-1]["max_tokens"],
            prompts.DIGEST_MAX_CHARS + prompts.DIGEST_STATE_MAX_CHARS * 4,
        )
        self.assertGreaterEqual(client.calls[-1]["max_tokens"], 2000)

    def test_digest_chapter_purifies_glyphs(self):
        """備援 digest 過字形純化（主路徑 analyzer 已過，備援曾漏）。"""
        from trans_novel.agents.synopsis import Synopsizer

        cfg = Config.from_dict({"language": {"source": "ja", "target": "zh-tw"}})
        client = FakeClient(
            handler=lambda messages, tier, json_mode: (
                '{"digest": "列举这个证据", "state": {"甲": "举证"}}'
            )
        )
        digest, state, _over = Synopsizer(client, cfg).digest_chapter("源文" * 50)
        self.assertIn("列舉", digest)
        self.assertNotIn("列举", digest)
        self.assertIn("舉證", state["甲"])
