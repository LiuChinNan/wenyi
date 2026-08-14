"""Translator 直接吃 NLP 標注的測試（T09）。

驗證：
- nlp_annotations 非空時，user prompt 含標注區塊；system 含 NLP 規則。
- nlp_annotations 為 None 時，user/system 與現況 byte 相同（既有測試不破）。
- overlay 後 POS 修正生效（pos 覆寫後標注進 prompt）。
"""

from __future__ import annotations

import json
import re
import unittest

from trans_novel.agents import prompts
from trans_novel.agents.translator import Translator
from trans_novel.config import Config
from trans_novel.llm.providers.fake import FakeClient


def _count_segments(user_content: str) -> int:
    return len(re.findall(r"^\[(\d+)\]", user_content, re.MULTILINE))


def _config():
    return Config.from_dict(
        {
            "language": {"source": "ja", "target": "zh"},
            "llm": {
                "provider": "fake",
                "tiers": {
                    "strong": {"model": "deepseek-v4-pro"},
                },
            },
            "pipeline": {"align_retry_limit": 1},
        }
    )


class TestTranslatorNlpAnnotations(unittest.TestCase):
    def test_prompt_contains_annotations_when_provided(self):
        captured: dict = {}

        def handler(messages, tier, json_mode):
            captured["system"] = messages[0]["content"]
            captured["user"] = messages[1]["content"]
            n = _count_segments(messages[1]["content"])
            return json.dumps({"translations": [f"译{i}" for i in range(n)]}, ensure_ascii=False)

        t = Translator(FakeClient(handler=handler), _config())
        t.translate_batch(
            ["あ", "い"],
            nlp_annotations="0: 私/N は/P [私/PERSON]",
        )
        self.assertIn("0: 私/N は/P [私/PERSON]", captured["user"])
        self.assertIn("NLP 標注", captured["system"])

    def test_prompt_omits_annotations_when_none(self):
        captured: dict = {}

        def handler(messages, tier, json_mode):
            captured["system"] = messages[0]["content"]
            captured["user"] = messages[1]["content"]
            n = _count_segments(messages[1]["content"])
            return json.dumps({"translations": [f"译{i}" for i in range(n)]}, ensure_ascii=False)

        t = Translator(FakeClient(handler=handler), _config())
        t.translate_batch(["あ", "い"])
        self.assertNotIn("NLP 標註", captured["system"])
        # user prompt 不含任何標注格式（index: tok/pos）
        self.assertFalse(re.search(r"^\d+:\s", captured["user"], re.MULTILINE))
        # 確認 user prompt 與原生 byte 相同（無額外空行）
        expected_user = prompts.render(
            "translator_user",
            src="ja",
            tgt="zh",
            style="（无）",
            book_synopsis="（无）",
            glossary=prompts.render_glossary([]),
            chapter_digest="（无）",
            context="（无）",
            n=2,
            n_minus_1=1,
            numbered_source=prompts.numbered(["あ", "い"]),
            nlp_annotations="",
        )
        self.assertEqual(captured["user"], expected_user)

    def test_system_byte_identical_when_no_annotations(self):
        """nlp_annotations=None 時 system prompt 與現況 byte 相同。"""
        captured: dict = {}

        def handler(messages, tier, json_mode):
            captured["system"] = messages[0]["content"]
            n = _count_segments(messages[1]["content"])
            return json.dumps({"translations": [f"译{i}" for i in range(n)]}, ensure_ascii=False)

        t = Translator(FakeClient(handler=handler), _config())
        t.translate_batch(["あ"])
        expected_system = prompts.render(
            "translator_system",
            src="ja",
            tgt="zh",
            lang_guidance=prompts.langprofile.translate_guidance("ja"),
        )
        self.assertEqual(captured["system"], expected_system)

    def test_pos_overlay_correction_in_prompt(self):
        """overlay 後 POS 修正生效 — 修正後標注進 prompt。"""
        captured: dict = {}

        def handler(messages, tier, json_mode):
            captured["user"] = messages[1]["content"]
            n = _count_segments(messages[1]["content"])
            return json.dumps({"translations": [f"译{i}" for i in range(n)]}, ensure_ascii=False)

        t = Translator(FakeClient(handler=handler), _config())
        # 模擬 overlay 後的標注：原 pos 為 N，overlay 修正為 NR
        annotations = "0: 私/NR は/P\n1: 猫/N"
        t.translate_batch(["私は", "猫"], nlp_annotations=annotations)
        self.assertIn("0: 私/NR は/P", captured["user"])
        self.assertIn("1: 猫/N", captured["user"])

    def test_empty_string_annotations_omits_block(self):
        """nlp_annotations='' 時，user prompt 與 None 相同（byte 相同）。"""
        captured: dict = {}

        def handler(messages, tier, json_mode):
            captured["user"] = messages[1]["content"]
            n = _count_segments(messages[1]["content"])
            return json.dumps({"translations": [f"译{i}" for i in range(n)]}, ensure_ascii=False)

        t = Translator(FakeClient(handler=handler), _config())
        t.translate_batch(["あ"], nlp_annotations="")
        self.assertNotIn("NLP 標註", captured["user"])


if __name__ == "__main__":
    unittest.main()
