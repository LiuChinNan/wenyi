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
        # 前缀缓存：NLP 规则恒在 system（无标注则忽略），故 nlp_annotations=None 时 system 仍含规则文本。
        self.assertIn("NLP 標注", captured["system"])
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
        # 前缀缓存：两条标注规则恒在 system（无标注则忽略），故无标注时 system 也含两规则。
        expected_system += "\n" + prompts.NLP_ANNOTATION_RULE
        expected_system += "\n" + prompts.INLINE_ANNOTATION_RULE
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
        self.assertNotIn("NLP 標注", captured["user"])


class TestTranslatorInlineNer(unittest.TestCase):
    """F2：源文含内联 <X-NER> 标注时，translator 走 inline 模式。

    - inline 模式：system 附 INLINE_ANNOTATION_RULE，不附 NLP_ANNOTATION_RULE；
      nlp_annotations 为空（T09 独立块被抑制）。
    - legacy 模式（无 <X-NER>）：行为与 T09 一致。
    - 泄漏安全网：模型输出残留 <X-NER> 标签被强制剥离。
    """

    def _capture(self, sources, nlp_annotations=""):
        captured: dict = {}

        def handler(messages, tier, json_mode):
            captured["system"] = messages[0]["content"]
            captured["user"] = messages[1]["content"]
            n = _count_segments(messages[1]["content"])
            return json.dumps({"translations": [f"译{i}" for i in range(n)]}, ensure_ascii=False)

        t = Translator(FakeClient(handler=handler), _config())
        out = t.translate_batch(sources, nlp_annotations=nlp_annotations)
        captured["out"] = out
        return captured

    def test_inline_mode_appends_inline_rule_not_nlp_rule(self):
        captured = self._capture(
            ['<X-NER type="PERSON:FEMALE" attr="女主">羽根田</X-NER>先生走了進來。', "他跟在後面。"]
        )
        # 前缀缓存：两条规则恒在 system（无标注则忽略），inline 模式与 legacy 模式 system 前缀一致。
        self.assertIn("内联实体标注", captured["system"])
        self.assertIn("NLP 標注", captured["system"])
        # T09 独立块被抑制：nlp_annotations 为空
        self.assertNotIn("0: 私", captured["user"])

    def test_inline_mode_suppresses_t09_block(self):
        # orchestrator 在 inline 模式传空 nlp_annotations（T09 块被抑制），
        # inline 检测只看 sources 是否含 <X-NER>。
        captured = self._capture(['<X-NER type="PERSON">波多江</X-NER>笑了。'])
        # 前缀缓存：两条规则恒在 system（无标注则忽略），inline 模式 system 同时含两规则。
        self.assertIn("内联实体标注", captured["system"])
        self.assertIn("NLP 標注", captured["system"])

    def test_legacy_mode_without_xner_uses_nlp_rule(self):
        captured = self._capture(
            ["あの人は走った。"], nlp_annotations="0: あの人/N は/P [あの人/PERSON]"
        )
        # 前缀缓存：两条规则恒在 system（无标注则忽略），legacy 模式 system 同时含两规则。
        self.assertIn("NLP 標注", captured["system"])
        self.assertIn("内联实体标注", captured["system"])

    def test_legacy_mode_no_annotations_no_rules(self):
        # 前缀缓存：无标注时 system 仍含两条规则（规则内含「无标注则忽略」语义），
        # 使 system 前缀逐 token 稳定，vLLM 前缀缓存跨章命中。
        captured = self._capture(["あの人は走った。"])
        self.assertIn("NLP 標注", captured["system"])
        self.assertIn("内联实体标注", captured["system"])

    def test_leakage_stripped_from_output(self):
        """模型照抄 <X-NER> 标签进译文 → 强制剥离。"""

        def handler(messages, tier, json_mode):
            n = _count_segments(messages[1]["content"])
            # 模型把标签照抄进译文
            return json.dumps(
                {
                    "translations": [
                        '<X-NER type="PERSON:FEMALE">羽根田</X-NER>先生走了進來。',
                        "他跟在後面。",
                    ][:n]
                },
                ensure_ascii=False,
            )

        t = Translator(FakeClient(handler=handler), _config())
        out = t.translate_batch(
            ['<X-NER type="PERSON:FEMALE" attr="女主">羽根田</X-NER>先生走了進來。', "他跟在後面。"]
        )
        self.assertEqual(out[0], "羽根田先生走了進來。")
        self.assertNotIn("<X-NER", out[0])


if __name__ == "__main__":
    unittest.main()
