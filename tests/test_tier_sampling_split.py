"""Stage→tier 映射回归测试（08-28-tier-sampling-split）。

确保各阶段落在正确的 tier，防止未来漂移。主上裁示三档语义：
- G1 生成 = strong：translate + polish
- G2 判断/取证 = cheap：书级 analyzer、merge ×5、review 比对、glossary-review、extractor
- G3/G4 机械 = fast：review-fix（next_tier_below(review_agent_tier)）、glossary-refine、digest

capture 方式：FakeClient 记录每次 complete 的 tier；handler 回传最小 JSON，
即便下游解析失败，tier 已在 complete 内被记录，断言不受影响。
"""
from __future__ import annotations

import unittest

from trans_novel.agents.analyzer import Analyzer
from trans_novel.agents.glossary_reviewer import GlossaryMerger
from trans_novel.agents.polisher import Polisher
from trans_novel.agents.review_fixer import ReviewFixer
from trans_novel.assemble.translator import Translator
from trans_novel.config import Config
from trans_novel.glossary.extractor import GlossaryExtractor
from trans_novel.glossary.refiner import Refiner
from trans_novel.glossary.store import GlossaryTerm
from trans_novel.llm.providers.fake import FakeClient


def _cfg(review_agent_tier: str = "cheap") -> Config:
    return Config.from_dict(
        {
            "language": {"source": "ja", "target": "zh"},
            "llm": {
                "provider": "fake",
                "tiers": {
                    "strong": {"model": "p"},
                    "cheap": {"model": "f"},
                    "fast": {"model": "x"},
                },
            },
            "pipeline": {"review_agent_tier": review_agent_tier},
        }
    )


def _spy_client(captured: list[str]) -> FakeClient:
    def handler(messages, tier, json_mode):
        captured.append(tier)
        return "{}"

    return FakeClient(handler=handler)


class TestStageTierMapping(unittest.TestCase):
    def test_book_analyzer_is_cheap(self):
        captured: list[str] = []
        Analyzer(_spy_client(captured), _cfg()).analyze("样章")
        self.assertEqual(captured, ["cheap"])

    def test_extractor_is_cheap(self):
        captured: list[str] = []
        GlossaryExtractor(_spy_client(captured), _cfg()).extract("原文", "译文", [])
        self.assertTrue(captured and all(t == "cheap" for t in captured))

    def test_glossary_review_is_cheap(self):
        captured: list[str] = []
        gm = GlossaryMerger(_spy_client(captured), _cfg())
        try:
            gm.merge_group(
                [GlossaryTerm(source="a", target="A"), GlossaryTerm(source="b", target="B")]
            )
        except Exception:
            pass
        self.assertEqual(captured, ["cheap"])

    def test_review_fix_is_fast(self):
        captured: list[str] = []
        rf = ReviewFixer(_spy_client(captured), _cfg())
        issues = [
            {
                "issue_id": "i1",
                "type": "fluency",
                "detail": "不通顺",
                "suggestion": "改译",
            }
        ]
        try:
            rf.propose(1, "s1", 0, 0, "原文", "译文", issues)
        except Exception:
            pass
        self.assertEqual(captured, ["fast"])

    def test_glossary_refine_is_strong(self):
        captured: list[str] = []
        r = Refiner(_spy_client(captured), _cfg())
        try:
            r.research("x")
        except Exception:
            pass
        self.assertEqual(captured, ["strong"])

    def test_polish_is_strong(self):
        captured: list[str] = []
        p = Polisher(_spy_client(captured), _cfg())
        try:
            p.rewrite("polish", ["译文"])
        except Exception:
            pass
        self.assertEqual(captured, ["strong"])

    def test_translate_is_strong(self):
        captured: list[str] = []

        def handler(messages, tier, json_mode):
            captured.append(tier)
            return '{"translations": ["译文"]}'

        translated = Translator(FakeClient(handler=handler), _cfg())._call_batch(
            ["原文"], [], "", ""
        )
        self.assertEqual(translated, ["译文"])
        self.assertEqual(captured, ["strong"])


if __name__ == "__main__":
    unittest.main()
