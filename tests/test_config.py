"""配置文件创建与加载测试。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from trans_novel.agents.prompts import EMOTION_GAIN_CLAUSES
from trans_novel.config import EMOTION_GAIN_DEFAULT, EMOTION_GAIN_PROFILES, Config, NlpConfig


class TestConfigFileCreation(unittest.TestCase):
    def test_create_default_file_can_be_loaded(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "nested" / "config.yaml"
            created = Config.create_default_file(str(path))
            cfg = Config.load(str(path))

            self.assertTrue(created)
            self.assertTrue(path.is_file())
            self.assertEqual(cfg.llm.provider, "deepseek")
            self.assertEqual(cfg.llm.base_url, "https://api.deepseek.com")
            self.assertEqual(cfg.llm.api_key_env, "DEEPSEEK_API_KEY")
            self.assertEqual(set(cfg.llm.tiers), {"strong", "cheap", "fast"})
            self.assertEqual(cfg.llm.tiers["strong"].model, "deepseek-v4-pro")
            self.assertEqual(cfg.llm.tiers["cheap"].model, "deepseek-v4-flash")
            self.assertEqual(cfg.llm.tiers["fast"].model, "deepseek-v4-flash")
            self.assertFalse(cfg.llm.tiers["fast"].options["thinking"])
            self.assertFalse(hasattr(cfg.llm, "api_key"))
            generated = path.read_text(encoding="utf-8")
            self.assertIn("# trans-novel 配置", generated)
            self.assertIn("  base_url: https://api.deepseek.com", generated)
            self.assertIn("  api_key_env: DEEPSEEK_API_KEY", generated)
            self.assertIn("  tiers:\n", generated)
            self.assertIn("output:\n", generated)
            self.assertTrue(cfg.output.mono)
            self.assertFalse(cfg.output.bilingual)
            self.assertEqual(cfg.output.bilingual_order, "target_first")
            self.assertFalse(cfg.output.bilingual_preserve_source_style)
            self.assertTrue(cfg.output.about_page)
            self.assertFalse(cfg.pipeline.review)
            self.assertFalse(cfg.pipeline.polish)
            self.assertEqual(cfg.pipeline.backtranslate_sample, 0.0)
            self.assertFalse(cfg.pipeline.consistency_qa)
            self.assertTrue(cfg.pipeline.annotation_alignment)
            self.assertEqual(cfg.pipeline.review_concurrency, 4)
            self.assertEqual(cfg.pipeline.review_output_retries, 2)
            self.assertTrue(cfg.pipeline.review_agent_loop)
            self.assertEqual(cfg.pipeline.review_agent_tier, "strong")
            self.assertEqual(cfg.pipeline.review_agent_max_evidence_rounds, 2)
            self.assertTrue(cfg.pipeline.review_conflict_arbitration)
            self.assertTrue(cfg.pipeline.review_fix_loop)
            self.assertEqual(cfg.pipeline.review_fix_max_rounds, 2)
            self.assertEqual(cfg.pipeline.review_clean_confirmations, 2)
            self.assertEqual(cfg.emotion_gain, EMOTION_GAIN_DEFAULT)
            self.assertIn("emotion_gain: faithful", generated)

    def test_emotion_gain_profiles_are_validated_and_match_prompt_clauses(self):
        """情緒增益設定拒絕非法值，且模板映射不與設定檔位漂移。"""
        self.assertEqual(set(EMOTION_GAIN_CLAUSES), set(EMOTION_GAIN_PROFILES))
        for profile in EMOTION_GAIN_PROFILES:
            self.assertEqual(
                Config.from_dict({"language": {"emotion_gain": profile}}).emotion_gain,
                profile,
            )
        with self.assertRaises(ValueError):
            Config.from_dict({"language": {"emotion_gain": "unknown"}})

    def test_load_never_overwrites_existing_config(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "config.yaml"
            path.write_text("language:\n  source: en\n  target: zh\n", encoding="utf-8")

            cfg = Config.load(str(path))

            self.assertEqual(cfg.source_lang, "en")
            self.assertEqual(
                path.read_text(encoding="utf-8"),
                "language:\n  source: en\n  target: zh\n",
            )

    def test_partial_config_uses_yaml_pipeline_defaults(self):
        """缺失的流水线字段必须与自动生成的 YAML 默认值一致。"""
        cfg = Config.from_dict({"pipeline": {"review": False}})

        self.assertFalse(cfg.pipeline.review)
        self.assertFalse(cfg.pipeline.polish)
        self.assertEqual(cfg.pipeline.backtranslate_sample, 0.0)
        self.assertFalse(cfg.pipeline.consistency_qa)
        self.assertTrue(cfg.pipeline.annotation_alignment)
        self.assertEqual(cfg.pipeline.review_concurrency, 4)
        self.assertEqual(cfg.pipeline.review_output_retries, 2)
        self.assertTrue(cfg.pipeline.review_agent_loop)
        self.assertEqual(cfg.pipeline.review_agent_tier, "strong")
        self.assertEqual(cfg.pipeline.review_agent_max_evidence_rounds, 2)
        self.assertTrue(cfg.pipeline.review_conflict_arbitration)
        self.assertTrue(cfg.pipeline.review_fix_loop)
        self.assertEqual(cfg.pipeline.review_fix_max_rounds, 2)
        self.assertEqual(cfg.pipeline.review_clean_confirmations, 2)

    def test_about_page_can_be_disabled(self):
        cfg = Config.from_dict({"output": {"about_page": False}})

        self.assertFalse(cfg.output.about_page)

    def test_pipeline_polish_yaml_override(self):
        cfg = Config.from_dict({"pipeline": {"polish": True}})

        self.assertTrue(cfg.pipeline.polish)

    def test_compatible_reasoning_style_is_loaded(self):
        cfg = Config.from_dict(
            {
                "llm": {
                    "provider": "openai-compatible",
                    "reasoning_style": "deepseek",
                }
            }
        )

        self.assertEqual(cfg.llm.reasoning_style, "deepseek")

    def test_qwen_reasoning_style_is_valid(self):
        cfg = Config.from_dict(
            {
                "llm": {
                    "provider": "openai-compatible",
                    "reasoning_style": "qwen",
                }
            }
        )

        self.assertEqual(cfg.llm.reasoning_style, "qwen")

    def test_max_tokens_field_parsed(self):
        cfg = Config.from_dict({"llm": {"max_tokens": 100000}})

        self.assertEqual(cfg.llm.max_tokens, 100000)

    def test_max_tokens_defaults_to_none(self):
        cfg = Config.from_dict({})

        self.assertIsNone(cfg.llm.max_tokens)

    def test_max_tokens_rejects_non_positive(self):
        from pydantic import ValidationError

        for bad in (0, -1):
            with self.assertRaises(ValidationError):
                Config.from_dict({"llm": {"max_tokens": bad}})


class TestNlpConfig(unittest.TestCase):
    def test_defaults(self):
        cfg = Config.from_dict({})

        self.assertEqual(cfg.nlp.token_mtl, "auto")
        self.assertEqual(cfg.nlp.models, {})
        self.assertTrue(cfg.nlp.refine_enabled)

    def test_refine_enabled_toggle(self):
        """refine_enabled: false → prepare-nlp 跳過 LLM 修正（只標注）。"""
        cfg = Config.from_dict({"nlp": {"refine_enabled": False}})
        self.assertFalse(cfg.nlp.refine_enabled)
        with self.assertRaises(Exception):
            Config.from_dict({"nlp": {"refine_enabled": "maybe"}})

    def test_no_nlp_section_is_backward_compatible(self):
        """無 nlp: 時行為等同現狀。"""
        cfg = Config.from_dict({"language": {"source": "zh", "target": "zh"}})

        self.assertEqual(cfg.nlp.token_mtl, "auto")
        self.assertEqual(cfg.nlp.models, {})

    def test_nlp_section_loaded_from_dict(self):
        cfg = Config.from_dict(
            {
                "nlp": {
                    "token_mtl": "no",
                    "models": {"zh": "CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_BASE_ZH"},
                }
            }
        )

        self.assertEqual(cfg.nlp.token_mtl, "no")
        self.assertEqual(
            cfg.nlp.models["zh"],
            "CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_BASE_ZH",
        )

    def test_nlp_config_extra_forbid(self):
        """NlpConfig 不允許未知欄位。"""
        with self.assertRaises(Exception):
            NlpConfig.model_validate({"token_mtl": "yes", "unknown_field": True})

    def test_removed_token_eos_is_rejected(self):
        """段內切句退役後，舊 token_eos 配置不可再被靜默接受。"""
        with self.assertRaises(Exception):
            NlpConfig.model_validate({"token_eos": "auto"})

    def test_default_yaml_contains_nlp_section(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "config.yaml"
            Config.create_default_file(str(path))
            generated = path.read_text(encoding="utf-8")

            self.assertIn("nlp:", generated)
            self.assertIn("token_mtl: auto", generated)
            self.assertNotIn("token_eos", generated)

    def test_phase_models_per_language_dict(self):
        """架構 C：models[lang] 的 dict 值 → 各 phase 模型（str | None）。"""
        cfg = Config.from_dict(
            {
                "nlp": {
                    "models": {
                        "zh": {
                            "tok": "COARSE_ELECTRA_SMALL_ZH",
                            "pos": "CTB9_POS_ELECTRA_SMALL",
                            "ner": "MSRA_NER_ELECTRA_SMALL_ZH",
                        }
                    }
                }
            }
        )
        phases = cfg.nlp.phase_models("zh")
        self.assertEqual(phases.tok, "COARSE_ELECTRA_SMALL_ZH")
        self.assertEqual(phases.pos, "CTB9_POS_ELECTRA_SMALL")
        self.assertEqual(phases.ner, "MSRA_NER_ELECTRA_SMALL_ZH")
        # 全 null dict → MTL 整包 fallback（與 legacy 字串語意相同）
        cfg2 = Config.from_dict(
            {"nlp": {"models": {"ja": {"tok": None, "pos": None, "ner": None}}}}
        )
        self.assertIsNone(cfg2.nlp.phase_models("ja").tok)
        # 未設定語言 → None（MTL 整包 fallback 語意）
        self.assertIsNone(cfg.nlp.phase_models("ja"))

    def test_phase_models_unknown_key_rejected(self):
        """per-phase dict 不允許未知 phase key（如 "srl"）。"""
        with self.assertRaises(Exception):
            Config.from_dict(
                {
                    "nlp": {
                        "models": {
                            "zh": {"tok": "COARSE_ELECTRA_SMALL_ZH", "srl": "X"}
                        }
                    }
                }
            )

    def test_phase_models_str_value_returns_none(self):
        """legacy 字串值（MTL 整包）→ phase_models 全 None（覆寫語意）。"""
        cfg = Config.from_dict(
            {"nlp": {"models": {"zh": "CLOSE_TOK_POS_NER_SRL_DEP_SDP_CON_ELECTRA_BASE_ZH"}}}
        )
        self.assertIsNone(cfg.nlp.phase_models("zh"))


if __name__ == "__main__":
    unittest.main()
