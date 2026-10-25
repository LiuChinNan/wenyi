"""regional 模組離線測試：文件載入、stage 編譯、sqlite seed 與命中。"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from trans_novel.config import Config
from trans_novel.llm.providers.fake import FakeClient
from trans_novel.pipeline.runtime import PipelineRuntime
from trans_novel.regional.context import RegionalContext
from trans_novel.regional.loader import VENDOR_FILE_IDS, load_vendor_docs
from trans_novel.regional.manifest import SHELL, compile_stage
from trans_novel.regional.store import (
    RegionalTerm,
    count_rows,
    rows_in,
    seed_from_vendor,
    seed_rows,
)

VENDOR = Path(
    os.environ.get(
        "LOCALIZATION_TW_PATH",
        Path(__file__).resolve().parents[2]
        / "github.ai.translate.localization-tw",
    )
)


@unittest.skipUnless(
    (VENDOR / "references/vocabulary.md").is_file(),
    "localization-tw vendor 目錄不存在",
)
class TestRegionalLoader(unittest.TestCase):
    def test_loads_all_nine_ids_and_strips_skill_frontmatter(self):
        docs = load_vendor_docs(VENDOR)

        self.assertEqual(set(docs), set(VENDOR_FILE_IDS))
        self.assertFalse(docs["skill"].startswith("---"))
        self.assertIn("# 正體中文", docs["skill"])
        self.assertTrue(docs["translation_challenges"])
        self.assertTrue(docs["tools_resources"])


class TestRegionalManifest(unittest.TestCase):
    def test_shell_first_and_declared_order(self):
        docs = {"skill": "SKILL", "vocabulary": "VOCAB"}
        out = compile_stage(
            "translate",
            docs,
            stage_files={"ALL": ("skill",), "translate": ("vocabulary",)},
        )

        self.assertTrue(out.startswith(SHELL))
        self.assertLess(out.index("【參考文件：skill】"), out.index("【參考文件：vocabulary】"))

    def test_unknown_file_id_is_configuration_error(self):
        with self.assertRaisesRegex(ValueError, "未知的 regional file_id"):
            compile_stage(
                "translate",
                {"skill": "S"},
                stage_files={"ALL": ("skill",), "translate": ("not_a_file",)},
            )

    def test_all_missing_is_empty(self):
        self.assertEqual(
            compile_stage(
                "translate",
                {},
                stage_files={"ALL": ("skill",), "translate": ("vocabulary",)},
            ),
            "",
        )

    def test_src_condition_file_is_included_only_for_matching_source(self):
        docs = {"english": "ENGLISH"}
        stage_files = {"ALL": (), "translate": ("english@en",)}
        self.assertIn(
            "【參考文件：english】",
            compile_stage("translate", docs, stage_files, src="en"),
        )
        self.assertEqual(compile_stage("translate", docs, stage_files, src="ja"), "")

    def test_japanese_reference_is_ja_only(self):
        docs = {"japanese": "JAPANESE", "vocabulary": "VOCAB"}
        stage_files = {"translate": ("japanese@ja",)}
        self.assertIn(
            "【參考文件：japanese】",
            compile_stage("translate", docs, stage_files, src="ja"),
        )
        self.assertNotIn(
            "【參考文件：japanese】",
            compile_stage("translate", docs, stage_files, src="zh"),
        )


@unittest.skipUnless(
    (VENDOR / "references/vocabulary.md").is_file(),
    "localization-tw vendor 目錄不存在",
)
class TestRegionalStore(unittest.TestCase):
    def test_seed_is_idempotent_and_only_zh_pair(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "regional.db"
            first = seed_from_vendor(db, VENDOR)
            second = seed_from_vendor(db, VENDOR)

            self.assertGreater(first.get("zh->zh_TW", 0), 0)
            self.assertNotIn("ja->zh_TW", first)
            self.assertEqual(first, second)
            self.assertEqual(count_rows(db), first)

    def test_rows_in_matches_only_requested_pair(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "regional.db"
            seed_from_vendor(db, VENDOR)

            zh_hits = rows_in(db, "zh->zh_TW", "這個軟件和服務器", limit=20)
            self.assertTrue(any(row.target == "軟體" for row in zh_hits))
            self.assertTrue(any(row.target == "伺服器" for row in zh_hits))
            self.assertEqual(rows_in(db, "ja->zh_TW", "這個軟件和服務器"), [])

    def test_simplified_source_matches_when_zhconv_available(self):
        try:
            import zhconv  # noqa: F401 - 只在有 build-time converter 時驗證
        except ImportError:
            self.skipTest("zhconv 未安裝")

        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "regional.db"
            seed_from_vendor(db, VENDOR)

            hits = rows_in(db, "zh->zh_TW", "这个软件和服务器", limit=20)
            self.assertTrue(any(row.target == "軟體" for row in hits))
            self.assertTrue(any(row.target == "伺服器" for row in hits))

    def test_seed_rows_supports_curated_ja_but_rejects_kana_target(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "regional.db"
            inserted = seed_rows(
                db,
                [
                    RegionalTerm("ja->zh_TW", "彼女", "她", "人物"),
                    RegionalTerm("ja->zh_TW", "サーバー", "サーバー", "電腦"),
                ],
            )

            self.assertEqual(inserted, 1)
            self.assertEqual(rows_in(db, "ja->zh_TW", "彼女が来た"), [
                RegionalTerm("ja->zh_TW", "彼女", "她", "人物")
            ])

    def test_seed_from_vendor_preserves_curated_ja_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "regional.db"
            seed_rows(db, [RegionalTerm("ja->zh_TW", "彼女", "她", "人物")])
            seed_from_vendor(db, VENDOR)

            self.assertEqual(
                rows_in(db, "ja->zh_TW", "彼女が来た"),
                [RegionalTerm("ja->zh_TW", "彼女", "她", "人物")],
            )

    def test_missing_db_logs_warning_and_returns_empty(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "missing.db"
            with self.assertLogs("trans_novel.regional.store", level="WARNING"):
                self.assertEqual(rows_in(missing, "zh->zh_TW", "软件"), [])


class TestRegionalConfigAndRuntime(unittest.TestCase):
    def test_default_config_is_disabled_and_keeps_existing_behavior(self):
        config = Config.from_dict(
            {
                "language": {"source": "ja", "target": "zh_TW"},
                "llm": {"provider": "fake"},
            }
        )

        self.assertFalse(config.regional.enabled)
        self.assertEqual(config.regional.db_path, "state/regional_reference.db")
        self.assertEqual(config.regional.stage_files, {})
        self.assertFalse(RegionalContext.from_config(config).enabled)

    def test_target_langs_gates_regional_context(self):
        base = {
            "language": {"source": "ja", "target": "zh_TW"},
            "llm": {"provider": "fake"},
            "regional": {"enabled": True, "vendor_path": str(VENDOR)},
        }
        disabled = Config.from_dict(
            {**base, "regional": {**base["regional"], "target_langs": ["zh"]}}
        )
        enabled = Config.from_dict(
            {**base, "regional": {**base["regional"], "target_langs": ["zh_TW"]}}
        )
        hant = Config.from_dict(
            {
                **base,
                "language": {"source": "ja", "target": "zh-Hant"},
                "regional": {**base["regional"], "target_langs": ["zh_TW"]},
            }
        )

        self.assertFalse(RegionalContext.from_config(disabled).enabled)
        self.assertTrue(RegionalContext.from_config(enabled).enabled)
        self.assertTrue(RegionalContext.from_config(hant).enabled)

    @unittest.skipUnless(
        (VENDOR / "references/vocabulary.md").is_file(),
        "localization-tw vendor 目錄不存在",
    )
    def test_runtime_attaches_stage_blocks_and_refreshes_target(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "regional.db"
            seed_from_vendor(db, VENDOR)
            config = Config.from_dict(
                {
                    "language": {"source": "ja", "target": "zh_TW"},
                    "llm": {"provider": "fake"},
                    "regional": {
                        "enabled": True,
                        "vendor_path": str(VENDOR),
                        "db_path": str(db),
                    },
                }
            )
            runtime = PipelineRuntime(config, client=FakeClient())

            self.assertTrue(runtime.regional.enabled)
            self.assertEqual(runtime.translator.regional_block, "")
            self.assertEqual(runtime.reviewer.regional_block, "")
            self.assertEqual(
                [row.target for row in runtime.regional.rows_for("zh_CN", "zh_TW", "这个软件")],
                ["軟體"],
            )

            runtime.apply_manifest_languages({"source_lang": "ja", "target_lang": "zh"})
            self.assertFalse(runtime.regional.enabled)
            self.assertEqual(runtime.translator.regional_block, "")
            self.assertIsNone(runtime.translator.regional_lookup)

    @unittest.skipUnless(
        (VENDOR / "references/vocabulary.md").is_file(),
        "localization-tw vendor 目錄不存在",
    )
    def test_translator_injects_stage_block_and_matched_rows(self):
        def handler(messages, tier, json_mode):
            del messages, tier, json_mode
            return json.dumps({"translations": ["這個軟體和伺服器。"]}, ensure_ascii=False)

        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "regional.db"
            seed_from_vendor(db, VENDOR)
            config = Config.from_dict(
                {
                    "language": {"source": "zh", "target": "zh_TW"},
                    "llm": {"provider": "fake"},
                    "regional": {
                        "enabled": True,
                        "vendor_path": str(VENDOR),
                        "db_path": str(db),
                    },
                }
            )
            client = FakeClient(handler=handler)
            runtime = PipelineRuntime(config, client=client)
            runtime.translator.translate_batch(["这个软件和服务器"])

            system = client.calls[-1]["messages"][0]["content"]
            user = client.calls[-1]["messages"][1]["content"]
            self.assertNotIn("【台灣用語規範包", system)
            self.assertNotIn("【參考文件：", system)
            self.assertIn("【區域用語參考", user)
            self.assertIn("软件 → 軟體", user)
            self.assertIn("服务器 → 伺服器", user)

    def test_disabled_regional_does_not_change_translator_prompt(self):
        def handler(messages, tier, json_mode):
            del messages, tier, json_mode
            return json.dumps({"translations": ["譯文"]}, ensure_ascii=False)

        config = Config.from_dict(
            {
                "language": {"source": "zh", "target": "zh_TW"},
                "llm": {"provider": "fake"},
            }
        )
        client = FakeClient(handler=handler)
        runtime = PipelineRuntime(config, client=client)
        runtime.translator.translate_batch(["这个软件"])

        system = client.calls[-1]["messages"][0]["content"]
        user = client.calls[-1]["messages"][1]["content"]
        self.assertNotIn("【台灣用語規範包", system)
        self.assertNotIn("【區域用語參考", user)

    @unittest.skipUnless(
        (VENDOR / "references/vocabulary.md").is_file(),
        "localization-tw vendor 目錄不存在",
    )
    def test_english_reference_only_for_en_source(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "regional.db"
            config = Config.from_dict(
                {
                    "language": {"source": "en", "target": "zh_TW"},
                    "llm": {"provider": "fake"},
                    "regional": {
                        "enabled": True,
                        "vendor_path": str(VENDOR),
                        "db_path": str(db),
                        "stage_files": {"translate": ("english@en",)},
                    },
                }
            )
            runtime = PipelineRuntime(config, client=FakeClient())

            self.assertIn("【參考文件：english】", runtime.translator.regional_block)
            runtime.apply_language("ja")
            self.assertNotIn("【參考文件：english】", runtime.translator.regional_block)

    @unittest.skipUnless(
        (VENDOR / "references/vocabulary.md").is_file(),
        "localization-tw vendor 目錄不存在",
    )
    def test_reviewer_does_not_inject_vendor_reference_or_rows(self):
        def handler(messages, tier, json_mode):
            del messages, tier, json_mode
            return json.dumps(
                {"issues": [], "reviewed_segments": 1, "complete": True},
                ensure_ascii=False,
            )

        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "regional.db"
            seed_from_vendor(db, VENDOR)
            config = Config.from_dict(
                {
                    "language": {"source": "zh", "target": "zh_TW"},
                    "llm": {"provider": "fake"},
                    "regional": {
                        "enabled": True,
                        "vendor_path": str(VENDOR),
                        "db_path": str(db),
                    },
                }
            )
            client = FakeClient(handler=handler)
            runtime = PipelineRuntime(config, client=client)
            runtime.reviewer.review_result(["这个软件"], ["这个软件"])

            system = client.calls[-1]["messages"][0]["content"]
            user = client.calls[-1]["messages"][1]["content"]
            self.assertNotIn("【台灣用語規範包", system)
            self.assertNotIn("【參考文件：", system)
            self.assertNotIn("【日文小說稱呼與聲音表演】", system)
            self.assertLess(len(system), 6000)
            self.assertNotIn("| English", system)
            self.assertNotIn("【區域用語參考", user)


if __name__ == "__main__":
    unittest.main()
