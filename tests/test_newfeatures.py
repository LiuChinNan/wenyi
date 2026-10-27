"""新功能测试（离线）：模型语言检测、标点规范化、术语 AI 审计统一、连续全流程。"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
import zipfile

from tests.fake_llm import routing_handler
from tests.sample_data import write_sample_txt
from trans_novel.agents import prompts
from trans_novel.agents.langprofile import honorific_rule, translate_guidance
from trans_novel.config import Config
from trans_novel.llm.providers.fake import FakeClient
from trans_novel.pipeline.orchestrator import Orchestrator
from trans_novel.postprocess.punct import (
    count_missing_dialogue_quotes,
    normalize_zh,
    normalize_zh_segments,
    restore_missing_dialogue_quotes,
)


class TestModelLanguageDetection(unittest.TestCase):
    def _cfg(self, state: str) -> Config:
        return Config.from_dict(
            {
                "language": {"source": "auto", "target": "zh"},
                "llm": {
                    "provider": "fake",
                    "tiers": {"strong": {"model": "p"}, "cheap": {"model": "f"}},
                },
                "pipeline": {"book_understanding": False},
                "paths": {"state_dir": state},
            }
        )

    def test_auto_uses_model_detection(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = self._cfg(os.path.join(d, "state"))

            def handler(messages, tier, json_mode):
                if "语言识别器" in messages[0]["content"]:
                    return json.dumps({"language": "russian"}, ensure_ascii=False)
                return routing_handler(messages, tier, json_mode)

            store = Orchestrator(cfg, client=FakeClient(handler=handler)).prepare(txt)
            self.assertEqual(cfg.source_lang, "ru")
            self.assertEqual(store.load_manifest()["source_lang"], "ru")

    def test_auto_detection_failure_requires_user_source(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = self._cfg(os.path.join(d, "state"))

            def handler(messages, tier, json_mode):
                if "语言识别器" in messages[0]["content"]:
                    return json.dumps({"language": ""}, ensure_ascii=False)
                return routing_handler(messages, tier, json_mode)

            with self.assertRaisesRegex(RuntimeError, "language.source"):
                Orchestrator(cfg, client=FakeClient(handler=handler)).prepare(txt)

    def test_explicit_same_source_and_target_stops_before_model_calls(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = Config.from_dict(
                {
                    "language": {"source": "ja", "target": "ja-JP"},
                    "llm": {"provider": "fake"},
                    "paths": {"state_dir": os.path.join(d, "state")},
                }
            )
            client = FakeClient(handler=routing_handler)

            with self.assertRaisesRegex(ValueError, "源语言与目标语言相同（ja）"):
                Orchestrator(cfg, client=client).prepare(txt)

            self.assertEqual(client.calls, [])

    def test_auto_detected_source_matching_target_stops_before_analysis(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            cfg = self._cfg(os.path.join(d, "state"))

            def handler(messages, tier, json_mode):
                if "语言识别器" in messages[0]["content"]:
                    return json.dumps({"language": "chinese"}, ensure_ascii=False)
                raise AssertionError("相同语言不应继续进入分析或翻译")

            with self.assertRaisesRegex(ValueError, "源语言与目标语言相同（zh）"):
                Orchestrator(cfg, client=FakeClient(handler=handler)).prepare(txt)


class TestPunct(unittest.TestCase):
    def test_japanese_quotes_are_canonical_in_tw(self):
        self.assertEqual(normalize_zh("「你好」"), "「你好」")
        self.assertEqual(normalize_zh("『书名』"), "『书名』")
        self.assertEqual(normalize_zh("「外『內』」"), "「外『內』」")

    def test_curly_quotes_converge_to_tw_corner_quotes(self):
        self.assertEqual(normalize_zh("“你好”"), "「你好」")
        self.assertEqual(normalize_zh("‘书名’"), "『书名』")

    def test_halfwidth_to_full_in_cjk(self):
        self.assertEqual(normalize_zh("他说,真的吗?"), "他说，真的吗？")

    def test_no_harm_to_english_numbers(self):
        self.assertEqual(normalize_zh("9.11 vs 9.8"), "9.11 vs 9.8")
        self.assertEqual(normalize_zh("Mr.王"), "Mr.王")

    def test_ellipsis_and_dash(self):
        self.assertEqual(normalize_zh("等等...走了--他笑了"), "等等……走了——他笑了")

    def test_word_final_apostrophe_is_a_right_apostrophe(self):
        self.assertEqual(normalize_zh("James' book"), "James’ book")

    def test_quotes_are_paired_across_split_continuations(self):
        self.assertEqual(
            normalize_zh_segments(
                ['"第一段', '第二段"', '"下一句"'],
                [False, True, False],
            ),
            ["「第一段", "第二段」", "「下一句」"],
        )

    def test_unmatched_quote_does_not_leak_into_next_paragraph(self):
        self.assertEqual(
            normalize_zh_segments(
                ['"缺少右引号', '"新的完整对话"'],
                [False, False],
            ),
            ["「缺少右引号", "「新的完整对话」"],
        )

    def test_continuation_flags_must_align_with_texts(self):
        with self.assertRaisesRegex(ValueError, "数量必须一致"):
            normalize_zh_segments(["第一段"], [])

    # ── 確定性補引號（10-28-seg55-quote-loss-rootcause）──────────────────
    def test_full_shell_source_restores_missing_corner_quotes(self):
        self.assertEqual(
            normalize_zh_segments(["真的吗"], [False], ["「本当に？」"]),
            ["「真的吗」"],
        )
        self.assertEqual(restore_missing_dialogue_quotes("真的吗", "「本当に？」"), ("「真的吗」", True))

    def test_any_existing_quote_glyph_blocks_restoration(self):
        # 全集合陷阱回歸點：只測左引號會把 」-only ／ ‘’ 誤判為漏失。
        for target in [
            "「真的吗」",
            "“真的吗”",
            "『真的吗』",
            "真的吗”",
            "真的吗’",
            "真的吗』",
            '真的吗"',
            "真的'吗",
        ]:
            self.assertEqual(
                normalize_zh_segments([target], [False], ["「本当に？」"]),
                [normalize_zh(target)],
                msg=target,
            )

    def test_inline_term_source_is_not_wrapped(self):
        self.assertEqual(
            normalize_zh_segments(
                ["為了跟他們聊聊戀愛話題"],
                [False],
                ["幼なじみのよしみで、「恋バナ」をさせてもらうためだった。"],
            ),
            ["為了跟他們聊聊戀愛話題"],
        )

    def test_source_shell_followed_by_narration_is_not_wrapped(self):
        self.assertEqual(
            normalize_zh_segments(["真的吗。他说道"], [False], ["「本当に？」と言った。"]),
            ["真的吗。他说道"],
        )

    def test_restoration_wraps_first_and_last_part_of_continuation(self):
        self.assertEqual(
            normalize_zh_segments(["真的", "吗"], [False, True], ["「本当に", "？」"]),
            ["「真的", "吗」"],
        )

    def test_restoration_is_idempotent(self):
        once = normalize_zh_segments(["真的吗"], [False], ["「本当に？」"])
        self.assertEqual(normalize_zh_segments(once, [False], ["「本当に？」"]), once)

    def test_restoration_keeps_inner_content_intact(self):
        # LLM 輸出保護：只准首尾加字，不得刪除或截斷既有內容。
        source = "「本当に？」"
        target = "真的，我吗……天哪"
        wrapped = normalize_zh_segments([target], [False], [source])[0]
        self.assertTrue(wrapped.startswith("「") and wrapped.endswith("」"))
        self.assertIn("真的，我吗……天哪", wrapped)

    def test_sources_default_preserves_legacy_behavior(self):
        texts = ['"第一段', '第二段"', '"下一句"']
        conts = [False, True, False]
        self.assertEqual(
            normalize_zh_segments(texts, conts),
            normalize_zh_segments(texts, conts, None),
        )

    def test_normalize_does_not_mutate_input_texts(self):
        texts = ["真的吗"]
        normalize_zh_segments(texts, [False], ["「本当に？」"])
        self.assertEqual(texts, ["真的吗"])

    def test_source_count_must_align_with_texts(self):
        with self.assertRaisesRegex(ValueError, "数量必须一致"):
            normalize_zh_segments(["第一段"], [False], [])
        with self.assertRaisesRegex(ValueError, "数量必须一致"):
            count_missing_dialogue_quotes(["第一段"], [])

    def test_counter_detects_without_mutating(self):
        texts = ["真的吗", "他继续说着", "下一句"]
        sources = ["「本当に？」", "彼は語り続けた。", "「次の台詞」"]
        snapshot = list(texts)
        self.assertEqual(count_missing_dialogue_quotes(texts, sources), 2)
        self.assertEqual(texts, snapshot)
        self.assertEqual(
            count_missing_dialogue_quotes(["真的", "吗"], ["「本当に", "？」"], [False, True]),
            1,
        )

    def test_non_chinese_target_does_not_enable_chinese_normalization(self):
        with tempfile.TemporaryDirectory() as directory:
            cfg = Config.from_dict(
                {
                    "language": {"source": "zh", "target": "en"},
                    "llm": {"provider": "fake"},
                    "paths": {"state_dir": os.path.join(directory, "state")},
                }
            )
            orchestrator = Orchestrator(cfg, client=FakeClient())

        self.assertFalse(orchestrator._runtime.punctuation_enabled())


class TestLanguageProfile(unittest.TestCase):
    def test_keep_style_requires_stable_honorific_choice(self):
        rule = honorific_rule("keep_style")

        self.assertIn("确定后同一关系全书沿用", rule)
        self.assertNotIn("可酌情保留", rule)

    def test_zh_guidance_is_short_and_high_entropy(self):
        rule = translate_guidance("zh", tgt="zh_TW")

        # 高熵：具體可替換詞，不是「符合中文習慣」這種泛化句。
        for marker in ("軟體", "影片", "資訊", "伺服器", "計程車"):
            self.assertIn(marker, rule)
        self.assertIn("不得只做字形转换", rule)
        self.assertIn("行程", rule)
        self.assertLess(len(rule), 600)

    def test_pair_guides_include_source_rules_and_zh_tw_pivot(self):
        ja = translate_guidance("ja", tgt="zh_TW")
        en = translate_guidance("en", tgt="zh_TW")
        zh = translate_guidance("zh", tgt="zh_TW")

        self.assertIn("敬语阶层", ja)
        self.assertIn("情态、时态、冠词", en)
        for guide in (ja, en, zh):
            self.assertIn("若流程經過中文中介", guide)
            self.assertIn("軟件→軟體", guide)
        self.assertNotIn("日文漢字詞", en)
        self.assertNotIn("若流程經過中文中介", translate_guidance("ja", tgt="zh"))

    def test_target_usage_is_injected_only_for_zh_tw(self):
        for name in (
            "translator_system",
            "reviewer_system",
            "polisher_system",
            "polisher_expand_system",
            "polisher_drill_system",
            "review_fixer_system",
            "title_translator_system",
        ):
            zh_tw = prompts.render(name, src="ja", tgt="zh_TW")
            zh = prompts.render(name, src="ja", tgt="zh")
            self.assertIn("【目標語契約】", zh_tw, name)
            self.assertNotIn("【目標語契約】", zh, name)

    def test_honorific_prosody_policy_is_ja_only(self):
        ja = prompts.render("reviewer_system", src="ja", tgt="zh_TW")
        zh = prompts.render("reviewer_system", src="zh", tgt="zh_TW")

        self.assertIn("日文小說稱呼與聲音表演", ja)
        self.assertNotIn("日文小說稱呼與聲音表演", zh)


class TestRunAll(unittest.TestCase):
    def test_continuous_pipeline_outputs_epub(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            state = os.path.join(d, "state")
            cfg = Config.from_dict(
                {
                    "language": {"source": "auto", "target": "zh"},
                    "llm": {
                        "provider": "fake",
                        "tiers": {"strong": {"model": "p"}, "cheap": {"model": "f"}},
                    },
                    "pipeline": {
                        "review": True,
                        "backtranslate_sample": 0.0,
                        "consistency_qa": True,
                    },
                    "paths": {"state_dir": state},
                }
            )
            seen = []
            orch = Orchestrator(cfg, client=FakeClient(handler=routing_handler))
            result = orch.run_all(
                txt,
                progress=lambda done, total, label: seen.append((done, total)),
                out_format="epub",
            )
            self.assertTrue(result["output"].endswith(".epub"))
            self.assertTrue(zipfile.is_zipfile(result["output"]))
            # 进度回调被触发，且最终 done==total
            self.assertTrue(seen)
            self.assertEqual(seen[-1][0], seen[-1][1])
            # auto 通过模型检测把源语言定为 ja
            self.assertEqual(cfg.source_lang, "ja")
            # 报告含一致性字段。
            self.assertIn("consistency_issues", result["report"])
            with open(result["store"].event_log_path, "r", encoding="utf-8") as f:
                events = [json.loads(line) for line in f if line.strip()]
            event_names = [e["event"] for e in events]
            self.assertIn("run_initialized", event_names)
            self.assertIn("batch_translated", event_names)
            self.assertIn("report_saved", event_names)
            self.assertIn("assembled", event_names)
            translated = next(e for e in events if e["event"] == "batch_translated")
            self.assertTrue(translated["segments"])
            self.assertIn("source", translated["segments"][0])
            self.assertIn("target", translated["segments"][0])


if __name__ == "__main__":
    unittest.main()
