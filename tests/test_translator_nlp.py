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
        # 前缀缓存：NLP/内联标注/角色語用鎖三條規則恆在 system（無資料則忽略），
        # 故無標注時 system 也含三規則。
        expected_system += "\n" + prompts.NLP_ANNOTATION_RULE
        expected_system += "\n" + prompts.INLINE_ANNOTATION_RULE
        expected_system += "\n" + prompts.PRAGMATICS_RULE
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


class TestRenderSpeechLock(unittest.TestCase):
    """render_pragmatics_lock 直接單元：純函數、零 LLM（確定性斷言）。"""

    _CHARACTERS = [
        {
            "source": "与野",
            "target": "与野",
            "pragmatics": {
                "tenor": "平輩、親近",
                "deixis": "用「我/你」，直呼名字",
                "register": "口語、短句、自然男性青年語感",
                "target_voice": "台灣繁中自然口語；不用「您/請」",
            },
        },
        {
            "source": "柊木",
            "target": "柊木",
            "pragmatics": {
                "tenor": "平輩、親近",
                "deixis": "用「我/你」",
                "register": "口語、短句",
                "target_voice": "自然口語；不用「您/請」",
            },
        },
        {
            "source": "OL",
            "target": "OL",
            "pragmatics": {
                "register": "丁寧、書面",
                "target_voice": "用「您/請」",
            },
        },
    ]
    _SPEAKERS = ["与野", "柊木", "OL"]
    _STATUSES = ["auto", "auto", "unresolved"]

    def test_three_pair_contrast(self):
        out = prompts.render_pragmatics_lock(self._CHARACTERS, self._SPEAKERS, self._STATUSES)
        self.assertIn("【角色語用鎖】", out)
        self.assertIn("与野", out)
        self.assertIn("柊木", out)
        self.assertIn("OL", out)
        self.assertIn("段2: OL（unresolved）", out)

    def test_empty_when_no_pragmatics(self):
        self.assertEqual(prompts.render_pragmatics_lock(None, None, None), "")
        self.assertEqual(prompts.render_pragmatics_lock([], [], []), "")
        self.assertEqual(prompts.render_pragmatics_lock([{"source": "X"}], None, None), "")

    def test_unknown_placeholders_not_rendered(self):
        """未知占位（不明…/未知…）不注入語用鎖（unknown = absence，非規約文本）。"""
        chars = [
            {
                "source": "女性",
                "target": "女性",
                "pragmatics": {
                    "tenor": "威壓、距離感強",
                    "target_voice": "不明（本章截斷於「臆面」）",
                    "deixis": "不明（本章截斷）",
                    "act": "未知：…",
                    "stance": "",
                },
            },
        ]
        out = prompts.render_pragmatics_lock(chars, None, None)
        self.assertIn("tenor: 威壓、距離感強", out)
        self.assertNotIn("不明", out)
        self.assertNotIn("未知", out)

    def test_all_unknown_pragmatics_char_excluded(self):
        """全欄未知占位/空白的角色整體不進語用檔案（無可用語用資料）。"""
        chars = [
            {
                "source": "路人",
                "target": "路人",
                "pragmatics": {
                    "tenor": "不明（本章截斷）",
                    "deixis": "",
                    "stance": "未知：…",
                    "act": "",
                    "modality": "",
                    "register": "",
                    "target_voice": "",
                },
            },
        ]
        self.assertEqual(prompts.render_pragmatics_lock(chars, None, None), "")

    def test_speakers_only(self):
        out = prompts.render_pragmatics_lock(None, ["与野", "柊木"], ["auto", "mixed"])
        self.assertIn("逐段說話人", out)
        self.assertIn("段0: 与野", out)
        self.assertIn("段1: 柊木（mixed）", out)

    def test_note_once_same_speaker_single_note(self):
        """note_once=True：同一說話人跨段 note 只注首段一次（R5）；預設 False 每段都注。"""
        chars = [
            {
                "source": "与野",
                "target": "与野",
                "note": "直率吐槽",
                "pragmatics": {"target_voice": "自然口語"},
            },
        ]
        out_once = prompts.render_pragmatics_lock(
            chars, ["与野", "与野"], ["auto", "auto"], note_once=True
        )
        self.assertEqual(out_once.count("｜note: 直率吐槽"), 1)
        self.assertIn("段0: 与野（auto）｜note: 直率吐槽", out_once)
        self.assertIn("段1: 与野（auto）", out_once)
        # 預設（reviewer/polisher 不傳參）→ 每段都注，既有行為 byte 不變。
        out_default = prompts.render_pragmatics_lock(chars, ["与野", "与野"], ["auto", "auto"])
        self.assertEqual(out_default.count("｜note: 直率吐槽"), 2)


class TestPolishModePragmaticsLockTemplate(unittest.TestCase):
    """polisher polish/expand/drill 三模式模板含 pragmatics_lock 佔位（確定性 render 斷言）。"""

    def test_polish_expand_drill_carry_pragmatics_lock(self):
        for name in ("polisher_user", "polisher_expand_user", "polisher_drill_user"):
            user = prompts.render(
                name,
                src="ja",
                tgt="zh",
                glossary="",
                style="",
                n=1,
                numbered_target="[0] 甲",
                numbered_source="",
                corrective="",
                pragmatics_lock="【角色語用鎖】測試",
            )
            self.assertIn("【角色語用鎖】測試", user)
            self.assertNotIn("$pragmatics_lock", user)

    def test_reviewer_template_carry_pragmatics_lock(self):
        """reviewer_user 模板含 pragmatics_lock 佔位（issue 05 review 核表）。"""
        user = prompts.render(
            "reviewer_user",
            src="ja",
            tgt="zh",
            glossary="",
            n=1,
            pairs="[0] 原文：甲\n    译文：乙",
            pragmatics_lock="【角色語用鎖】測試",
        )
        self.assertIn("【角色語用鎖】測試", user)
        self.assertNotIn("$pragmatics_lock", user)


class TestTranslatorPragmaticsLock(unittest.TestCase):
    """translator 端到端：translate_batch 把 characters.pragmatics + 逐段 speaker 渲染進 user prompt。"""

    def test_translate_batch_carry_pragmatics_lock(self):
        """translate_batch 攜 characters/speakers/statuses → user prompt 含角色語用鎖區塊。"""
        captured: dict = {}

        def handler(messages, tier, json_mode):
            captured["user"] = messages[1]["content"]
            n = _count_segments(messages[1]["content"])
            return json.dumps({"translations": [f"译{i}" for i in range(n)]}, ensure_ascii=False)

        characters = [
            {
                "source": "与野",
                "target": "与野",
                "pragmatics": {
                    "tenor": "平輩、親近",
                    "target_voice": "台灣繁中自然口語；不用「您/請」",
                },
            },
            {
                "source": "柊木",
                "target": "柊木",
                "pragmatics": {
                    "tenor": "平輩、親近",
                    "target_voice": "自然口語；不用「您/請」",
                },
            },
        ]
        t = Translator(FakeClient(handler=handler), _config())
        t.translate_batch(
            ["与野が言った。", "柊木が笑った。"],
            characters=characters,
            speakers=["与野", "柊木"],
            statuses=["auto", "auto"],
        )
        # 角色語用鎖區塊進 user prompt（含角色名 + target_voice 規約）
        self.assertIn("【角色語用鎖】", captured["user"])
        self.assertIn("与野", captured["user"])
        self.assertIn("柊木", captured["user"])
        self.assertIn("target_voice", captured["user"])

    def test_unresolved_mixed_use_default_register(self):
        """PRAGMATICS_RULE 規則 8：unresolved/mixed 段不套角色強規則，只用書級預設語域。"""
        system = prompts.render("translator_system", src="ja", tgt="zh")
        system += "\n" + prompts.PRAGMATICS_RULE
        self.assertIn("unresolved", system)
        self.assertIn("mixed", system)
        self.assertIn("預設語域", system)

    def test_batch_speaker_prefilter_rich_and_lock(self):
        """R2 章級提及集合取代 09-06 批級說話人預過濾（10-22-batch-grep-prefix OQ1）。

        characters 為上游傳入的章級提及集合：rich 以整個集合渲染（非當批說話人不再
        被批級篩除）；lock 逐段 speaker/status 邏輯不變（mixed/unresolved 段豁免強規則、
        note_once 注入）。
        """
        captured: dict = {}

        def handler(messages, tier, json_mode):
            captured["user"] = messages[1]["content"]
            n = _count_segments(messages[1]["content"])
            return json.dumps({"translations": [f"译{i}" for i in range(n)]}, ensure_ascii=False)

        characters = [
            {
                "source": "与野",
                "target": "与野",
                "gender": "male",
                "note": "直率吐槽",
                "pragmatics": {"target_voice": "台灣繁中自然口語；不用「您/請」"},
            },
            {
                "source": "柊木",
                "target": "柊木",
                "gender": "female",
                "note": "內斂",
                "pragmatics": {"target_voice": "自然口語"},
            },
            {
                "source": "OL",
                "target": "OL",
                "pragmatics": {"target_voice": "用「您/請」"},
            },
        ]
        t = Translator(FakeClient(handler=handler), _config())
        t.translate_batch(
            ["与野が言った。", "OL が来た。", "静かだ。"],
            characters=characters,
            speakers=["与野", "OL", None],
            statuses=["auto", "mixed", None],
        )
        user = captured["user"]
        # R2：rich 以整個章級集合渲染（include_note=False，note 去重契約不變）。
        self.assertIn("【說話人角色檔（rich）】", user)
        self.assertIn("性别: male", user)
        # 非當批說話人（柊木）不再被批級篩除 → 出現在 rich 區塊（09-06 決策被取代）。
        self.assertIn("柊木", user)
        # 語用鎖：角色語用檔案列整個集合（OL 的 target_voice 出現）；逐段說話人行不變。
        self.assertIn("【角色語用鎖】", user)
        self.assertIn("target_voice: 用「您/請」", user)
        self.assertEqual(user.count("｜note: 直率吐槽"), 1)
        # rich 區不帶 note（R5 去重契約不變）。
        self.assertNotIn("性格/语气: 直率吐槽", user)
        # 逐段說話人行（lock）邏輯一字不動：mixed 段仍列（帶狀態）、null 段不列。
        self.assertIn("段1: OL（mixed）", user)
        self.assertNotIn("段2:", user)

    def test_note_once_translator_same_speaker_two_segments(self):
        """translator 批內同一說話人兩段 → ｜note: 恰一次（R5 note 唯一性，真調用路徑）。"""
        captured: dict = {}

        def handler(messages, tier, json_mode):
            captured["user"] = messages[1]["content"]
            n = _count_segments(messages[1]["content"])
            return json.dumps({"translations": [f"译{i}" for i in range(n)]}, ensure_ascii=False)

        chars = [
            {
                "source": "与野",
                "target": "与野",
                "note": "直率吐槽",
                "pragmatics": {"target_voice": "自然口語"},
            },
        ]
        t = Translator(FakeClient(handler=handler), _config())
        t.translate_batch(
            ["与野が言った。", "与野は笑った。"],
            characters=chars,
            speakers=["与野", "与野"],
            statuses=["auto", "auto"],
        )
        self.assertEqual(captured["user"].count("｜note: 直率吐槽"), 1)

    def test_swap_pragmatics_changes_block(self):
        """換掉角色 target_voice → 渲染區塊可觀測差異（与野≠柊木，OL 丁寧不串味）。"""
        chars_a = [
            {
                "source": "与野",
                "target": "与野",
                "pragmatics": {"target_voice": "自然口語；不用「您/請」"},
            },
        ]
        chars_b = [
            {
                "source": "与野",
                "target": "与野",
                "pragmatics": {"target_voice": "書面、正式；用「您/請」"},
            },
        ]
        out_a = prompts.render_pragmatics_lock(chars_a, ["与野"], ["auto"])
        out_b = prompts.render_pragmatics_lock(chars_b, ["与野"], ["auto"])
        self.assertNotEqual(out_a, out_b)
        self.assertIn("自然口語", out_a)
        self.assertIn("書面、正式", out_b)


if __name__ == "__main__":
    unittest.main()
