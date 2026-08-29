"""真實 HanLP 整合測試（需要 hanlp+torch 已安裝；未安裝則 skip）。

驗證「NLP 產出有生產力」：真實模型解析**真實小說源文**（取自 repo 內
state/ 既有書目），tok/POS 確實命中 R-18 身體詞，章級聚合確實含該詞。

源文出處：
- zh：《那些年，属于我的校园女神(改写)》ch4（state/…/chapters/ch4.json）
- ja：《美人課長 お仕置きゲーム》ch4（state/…/chapters/ch4.json）

已知限制（真實模型行為，測試如實鎖定，不理想化）：
- 斷詞不穩定：同一詞在長句開頭成詞、句中可能被拆散（肉棒→肉+棒、
  クリトリス→ク/リト/リ/ス），單字 token 被聚合過濾 → 該次聚合漏詞。
  這是 seed-glossary 的輸入品質風險，由本測試暴露而非掩蓋。

執行：uv run pytest tests/test_nlp_real.py -v
（安裝：uv pip install "hanlp>=2.1,<3" "transformers<5" torch；模型快取於 ~/.hanlp）
"""

from __future__ import annotations

import os
import tempfile
import unittest

import pytest

hanlp = pytest.importorskip("hanlp")

from trans_novel.nlp.runner import HanLPRunner  # noqa: E402

# 真实 HanLP 模型测试：默认跳过，需 `pytest --with-llm` 才运行（避免每次测试跑重模型）。
pytestmark = pytest.mark.llm

# 真實小說源文（見 docstring 出處；斷行保留原文，僅去掉前後空白）
ZH_REAL = (
    "仿佛是突破了一个无比紧实的腔壁和阻挡，我喘着粗气停了下来，感觉到我的肉棒还在诗雅的体内"
    "一颤一颤的，但我已经突破了诗雅守了十七年的处女膜，正停留在诗雅阴道深处那从来没有男人"
    "到达过的地方，是这个理科女神最神秘却又却美妙的地方。"
)
ZH_REAL_2 = (
    "我把自己慢慢软下来的肉棒从诗雅身上抽离了出来，而诗雅的阴腔却还在紧紧的吮吸着我的龟头，"
    "在抽出的一瞬间，那种对射精后敏感龟头的摩挲，让我差点再次快感心跳到要上天堂。"
)
JA_REAL = (
    "指でクリトリスをいじめ、薔薇の花弁のように複雑にほころんだ膣道をこすり、大声を上げた。"
    "二つの穴から垂れ落ちた自然薯の汁が剥き出しになったクリトリスを腫らせる。"
    "ほんの少し触っただけでも、背中を快感が貫く。"
)


class TestRealHanLPRunner(unittest.TestCase):
    """真實模型端到端：真實小說源文，R-18 詞必須被 tok/POS 命中並進入聚合。"""

    def test_zh_real_novel_parse_hits_r18_terms(self):
        """zh 真實小說句子：肉棒/阴道 必須被 tok 命中（此句龜头不出現）。"""
        runner = HanLPRunner("zh")
        parsed = runner.parse_segment(ZH_REAL)
        self.assertTrue(parsed["tok"], "tok 不得為空")
        self.assertTrue(parsed["pos"], "pos 不得為空")
        flat_tok = "".join(parsed["tok"])
        for term in ("肉棒", "阴道"):
            self.assertIn(term, flat_tok, f"真實源文應命中 {term}")

    def test_zh_real_novel_parse_hits_guotou_in_second(self):
        """zh 真實小說第二句：龟头 必須被 tok 命中（肉棒在此句被拆散，不要求）。"""
        runner = HanLPRunner("zh")
        parsed = runner.parse_segment(ZH_REAL_2)
        flat_tok = "".join(parsed["tok"])
        self.assertIn("龟头", flat_tok, "第二句應命中 龟头")

    def test_zh_real_novel_aggregate_contains_r18(self):
        """zh 真實小說兩句聚合：至少含 肉棒×1 與 龟头×1（肉棒第二句被拆散，故 ≥1 非 ≥2）。"""
        runner = HanLPRunner("zh")
        aggregate = runner.aggregate_chapter(
            [
                {"index": 0, **runner.parse_segment(ZH_REAL)},
                {"index": 1, **runner.parse_segment(ZH_REAL_2)},
            ]
        )
        nouns = {item["surface"]: item["occurrence_count"] for item in aggregate["nouns"]}
        self.assertIn("肉棒", nouns)
        self.assertGreaterEqual(nouns["肉棒"], 1)
        self.assertIn("龟头", nouns)
        self.assertGreaterEqual(nouns["龟头"], 1)

    def test_ja_real_novel_parse_hits_r18_terms(self):
        """ja 真實小說句子：クリトリス/膣道 必須被 tok 命中。"""
        runner = HanLPRunner("ja")
        parsed = runner.parse_segment(JA_REAL)
        self.assertTrue(parsed["tok"], "tok 不得為空")
        self.assertTrue(parsed["pos"], "pos 不得為空")
        flat_tok = "".join(parsed["tok"])
        self.assertIn("クリトリス", flat_tok)
        self.assertIn("膣道", flat_tok)

    def test_ja_real_novel_aggregate_contains_r18(self):
        """ja 真實小說聚合：至少含 クリトリス×1（第二次出現被拆散，故 ≥1 非 ≥2）。"""
        runner = HanLPRunner("ja")
        aggregate = runner.aggregate_chapter([{"index": 0, **runner.parse_segment(JA_REAL)}])
        nouns = {item["surface"]: item["occurrence_count"] for item in aggregate["nouns"]}
        self.assertIn("クリトリス", nouns)
        self.assertGreaterEqual(nouns["クリトリス"], 1)

    def test_real_run_document_writes_nlp_files(self):
        """真實模型 run_document：逐章落盤 nlp JSON，lexical_evidence 非空且含 R-18 詞。"""
        from trans_novel.ingest.models import Chapter, Document, Segment

        doc = Document(
            title="测试",
            source_lang="zh",
            target_lang="zh",
            fmt="text",
            chapters=[
                Chapter(
                    index=0,
                    title="第一章",
                    segments=[
                        Segment(index=0, source=ZH_REAL, kind="text"),
                        Segment(index=1, source=ZH_REAL_2, kind="text"),
                    ],
                )
            ],
        )
        with tempfile.TemporaryDirectory() as d:
            from trans_novel.pipeline.runstore import (
                RunStore,
                source_chapter_digest,
            )

            store = RunStore(os.path.join(d, "state", "book"))
            runner = HanLPRunner("zh")
            stats = runner.run_document(doc.chapters, store)
            self.assertGreaterEqual(stats["chapters"], 1)
            data = store.load_nlp_chapter(0)
            self.assertIsNotNone(data)
            assert data is not None
            self.assertTrue(data["lexical_evidence"]["nouns"], "聚合名詞不得為空")
            nouns = {item["surface"]: item["occurrence_count"] for item in data["lexical_evidence"]["nouns"]}
            self.assertIn("肉棒", nouns)
            # T05：sidecar 不再含 schema_version / source_lang；digest/analyzer 保留
            self.assertNotIn("schema_version", data)
            self.assertNotIn("source_lang", data)
            self.assertEqual(data["analyzer_id"], runner.analyzer_id)
            self.assertEqual(data["source_digest"], source_chapter_digest(doc.chapters[0]))
            # 冪等：重跑 run_document 不重新解析
            stats2 = runner.run_document(doc.chapters, store)
            self.assertEqual(stats2["segments"], 0)


def _live_llm_available() -> bool:
    """真 provider smoke 前置：需 TRANSNOVEL_LIVE_LLM=1 且憑證可驗證。"""
    if not os.environ.get("TRANSNOVEL_LIVE_LLM"):
        return False
    try:
        from trans_novel.config import Config
        from trans_novel.llm.factory import build_client

        build_client(Config()).validate_credentials()
        return True
    except Exception:  # noqa: BLE001 - 缺 key / 配置錯誤皆視為不可用
        return False


class TestRealNlpRefineLoop(unittest.TestCase):
    """真實 HanLP + LLM 修正閉環 smoke（Oracle #6）。"""

    def _doc(self):
        from trans_novel.ingest.models import Chapter, Document, Segment

        return Document(
            title="测试",
            source_lang="zh",
            target_lang="zh",
            fmt="text",
            chapters=[
                Chapter(
                    index=0,
                    title="第一章",
                    segments=[
                        Segment(index=0, source=ZH_REAL, kind="text"),
                        Segment(index=1, source=ZH_REAL_2, kind="text"),
                    ],
                )
            ],
        )

    def test_real_flow_prepare_nlp_with_fake_llm(self):
        """真 HanLP run_document → sidecar；FakeClient 無修正 → apply/overlay 確定性。"""
        from trans_novel.config import Config
        from trans_novel.llm.providers.fake import FakeClient
        from trans_novel.nlp import ledger
        from trans_novel.nlp.refine import (
            PosNerRefiner,
            annotate_text_indices,
            apply_fixes,
            apply_pos_overlay,
        )
        from trans_novel.pipeline.runstore import RunStore

        doc = self._doc()
        with tempfile.TemporaryDirectory() as d:
            store = RunStore(os.path.join(d, "state", "book"))
            runner = HanLPRunner("zh")
            runner.run_document(doc.chapters, store)
            sidecar = store.load_nlp_chapter(0)
            self.assertIsNotNone(sidecar)
            assert sidecar is not None

            cfg = Config.from_dict(
                {
                    "language": {"source": "zh", "target": "zh"},
                    "llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}},
                }
            )
            refiner = PosNerRefiner(
                FakeClient(handler=lambda m, t, j: '{"pos_fixes": []}'), cfg
            )
            fixes = refiner.refine_chapter(
                doc.chapters[0],
                {
                    "chapter": 0,
                    "segments": annotate_text_indices(
                        sidecar["segments"],
                        [s.index for s in doc.chapters[0].text_segments],
                    ),
                },
                ["pos"],
                0.9,
            )
            self.assertEqual(fixes, [])

            corrections = ledger.empty_corrections()
            applied, low_conf = apply_fixes(
                sidecar["segments"],
                fixes,
                corrections,
                chapter=0,
                kinds=["pos"],
                confidence_upper=0.9,
                source="prepare-nlp",
            )
            self.assertEqual(applied, [])
            self.assertEqual(low_conf, [])

            rebuilt = apply_pos_overlay(
                sidecar,
                corrections,
                text_segment_indices=[s.index for s in doc.chapters[0].text_segments],
            )
            # 契約欄位保留；確定性：重跑 overlay 結果相同；無修正 → segments 不變
            self.assertNotIn("schema_version", rebuilt)
            self.assertNotIn("source_lang", rebuilt)
            self.assertEqual(rebuilt["source_digest"], sidecar["source_digest"])
            self.assertEqual(rebuilt["analyzer_id"], sidecar["analyzer_id"])
            self.assertEqual(
                apply_pos_overlay(
                    sidecar,
                    corrections,
                    text_segment_indices=[s.index for s in doc.chapters[0].text_segments],
                ),
                rebuilt,
            )
            self.assertEqual(rebuilt["segments"], sidecar["segments"])

    @unittest.skipUnless(_live_llm_available(), "需要 TRANSNOVEL_LIVE_LLM=1 且可用 API key")
    def test_real_flow_prepare_nlp_with_real_llm(self):
        """真 HanLP + 真 provider 一輪 refine smoke（無 key 自動 skip，不破 CI）。"""
        from trans_novel.config import Config
        from trans_novel.llm.factory import build_client
        from trans_novel.nlp.refine import PosNerRefiner, annotate_text_indices
        from trans_novel.pipeline.runstore import RunStore

        doc = self._doc()
        with tempfile.TemporaryDirectory() as d:
            store = RunStore(os.path.join(d, "state", "book"))
            runner = HanLPRunner("zh")
            runner.run_document(doc.chapters, store)
            sidecar = store.load_nlp_chapter(0)
            self.assertIsNotNone(sidecar)
            assert sidecar is not None

            cfg = Config()
            refiner = PosNerRefiner(build_client(cfg), cfg)
            fixes = refiner.refine_chapter(
                doc.chapters[0],
                {
                    "chapter": 0,
                    "segments": annotate_text_indices(
                        sidecar["segments"],
                        [s.index for s in doc.chapters[0].text_segments],
                    ),
                },
                ["pos"],
                0.9,
            )
            self.assertIsInstance(fixes, list)


if __name__ == "__main__":
    unittest.main()
