"""CLI 配置覆盖行为测试。"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from unittest.mock import patch

import typer
from rich.progress import Progress
from typer.testing import CliRunner

from trans_novel.cli import (
    _apply_store_languages,
    _configure_windows_console,
    _RichProgressBridge,
    _validate_pdf_engine,
    app,
)
from trans_novel.config import Config
from trans_novel.ingest.errors import MinerUError
from trans_novel.llm.providers.fake import FakeClient
from trans_novel.nlp import ledger


class FakeStore:
    run_dir = "state/book"

    def load_usage(self):
        return None


class FakeReviewCliStore:
    """review 命令前置 store 检查用的伪 store（无章级 review 证据）。"""

    def exists(self):
        return True

    def load_latest_review_result(self, chapter=None):
        return None

    def latest_review_covering(self, chapter=None):
        return None


class TestCliConfig(unittest.TestCase):
    def test_progress_bridge_reuses_one_task_across_review_stages(self):
        progress = Progress(disable=True)
        bridge = _RichProgressBridge(progress, "准备全书审校…")

        bridge(0, 6386, "全书审校 R1")
        bridge(6386, 6386, "全书审校 R1")
        bridge(0, 58, "影子修订 R1")
        bridge(58, 58, "影子修订 R1")
        bridge(0, 6386, "全书盲审 R2")

        self.assertEqual(len(progress.tasks), 1)
        task = progress.tasks[0]
        self.assertEqual(task.description, "全书盲审 R2")
        self.assertEqual(task.completed, 0)
        self.assertEqual(task.total, 6386)

    def test_pdf_engine_validation_accepts_both_backends(self):
        self.assertEqual(_validate_pdf_engine("WeasyPrint"), "weasyprint")
        self.assertEqual(_validate_pdf_engine(" fpdf2 "), "fpdf2")

    def test_pdf_engine_validation_rejects_unknown_backend(self):
        with self.assertRaises(typer.Exit) as raised:
            _validate_pdf_engine("unknown")

        self.assertEqual(raised.exception.exit_code, 2)

    def test_standalone_tools_restore_manifest_languages(self):
        cfg = Config.from_dict({"language": {"source": "auto", "target": "zh"}})

        class Store:
            @staticmethod
            def load_manifest():
                return {"source_lang": "ru", "target_lang": "en"}

        _apply_store_languages(cfg, Store())

        self.assertEqual(cfg.source_lang, "ru")
        self.assertEqual(cfg.target_lang, "en")

    def test_qa_binds_retry_events_to_book_log(self):
        """独立 QA 的 provider 重试事件也必须写入当前书籍日志。"""
        cfg = Config.from_dict({"llm": {"provider": "fake"}})
        recorded: list[tuple[str, dict[str, object]]] = []

        class Store:
            glossary_path = "glossary.db"

            @staticmethod
            def exists():
                return True

            @staticmethod
            def load_manifest():
                return {"source_lang": "en", "target_lang": "zh"}

            @staticmethod
            def log_event(event, **data):
                recorded.append((event, data))

        class Client:
            sink = None

            def set_event_sink(self, sink):
                self.sink = sink

        class Glossary:
            def __init__(self, path):
                self.path = path

            def close(self):
                pass

        client = Client()

        class Checker:
            def __init__(self, configured_client, config):
                del config
                self.client = configured_client

            def check(self, store, glossary):
                del store, glossary
                self.client.sink("llm_retry_wait", reason="http_502")
                return []

        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.cli._runstore_for", return_value=Store()),
            patch("trans_novel.llm.factory.build_client", return_value=client),
            patch("trans_novel.glossary.store.GlossaryStore", Glossary),
            patch("trans_novel.agents.consistency.ConsistencyChecker", Checker),
            patch("trans_novel.cli._validate_api_configuration"),
        ):
            result = CliRunner().invoke(app, ["qa", "input.epub"])

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(recorded, [("llm_retry_wait", {"reason": "http_502"})])

    def test_every_cli_start_checks_default_config(self):
        runner = CliRunner()
        with patch.object(Config, "create_default_file", return_value=True) as create:
            result = runner.invoke(app, ["--help"])

        self.assertEqual(result.exit_code, 0, result.output)
        create.assert_called_once_with("config.yaml")

    def test_cli_start_respects_custom_config_path(self):
        runner = CliRunner()
        with patch.object(Config, "create_default_file", return_value=True) as create:
            result = runner.invoke(
                app,
                ["--config", "settings/config.yaml", "--help"],
            )

        self.assertEqual(result.exit_code, 0, result.output)
        create.assert_called_once_with("settings/config.yaml")

    def test_version_reads_installed_package_metadata(self):
        with patch("trans_novel.cli.package_version", return_value="0.3.5"):
            result = CliRunner().invoke(app, ["--version"])

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(result.output.strip(), "0.3.5")

    def test_translate_defaults_keep_config_switches(self):
        cfg = Config.from_dict(
            {
                "llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}},
                "pipeline": {"consistency_qa": False},
            }
        )
        captured = {}

        class FakeOrchestrator:
            def __init__(self, config):
                captured["review"] = config.pipeline.review
                captured["polish"] = config.pipeline.polish

            def run_all(self, input_path, **kwargs):
                captured["run_all"] = kwargs
                return {
                    "report": {
                        "summary": {
                            "chapters_done": 1,
                            "chapters_total": 1,
                            "terms": 0,
                        }
                    },
                    "audit": [],
                    "qa_issues": [],
                    "output": "out.epub",
                    "store": FakeStore(),
                }

        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.pipeline.orchestrator.Orchestrator", FakeOrchestrator),
            patch("trans_novel.cli.os.path.isfile", return_value=True),
        ):
            result = CliRunner().invoke(app, ["translate", "input.txt"])

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertFalse(captured["review"])
        self.assertFalse(captured["polish"])
        self.assertIsNone(captured["run_all"]["do_qa"])

    def test_translate_flags_override_config_switches(self):
        cfg = Config.from_dict(
            {
                "llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}},
                "pipeline": {"consistency_qa": False},
            }
        )
        captured = {}

        class FakeOrchestrator:
            def __init__(self, config):
                captured["review"] = config.pipeline.review

            def run_all(self, input_path, **kwargs):
                captured["run_all"] = kwargs
                return {
                    "report": {
                        "summary": {
                            "chapters_done": 1,
                            "chapters_total": 1,
                            "terms": 0,
                        }
                    },
                    "audit": [],
                    "qa_issues": [],
                    "output": "out.epub",
                    "store": FakeStore(),
                }

        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.pipeline.orchestrator.Orchestrator", FakeOrchestrator),
            patch("trans_novel.cli.os.path.isfile", return_value=True),
        ):
            result = CliRunner().invoke(
                app,
                [
                    "translate",
                    "input.txt",
                    "--review",
                    "--qa",
                ],
            )

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertTrue(captured["review"])
        self.assertTrue(captured["run_all"]["do_qa"])

    def test_translate_polish_flags_override_config(self):
        cfg = Config.from_dict(
            {
                "llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}},
            }
        )
        captured = {}

        class FakeOrchestrator:
            def __init__(self, config):
                captured["polish"] = config.pipeline.polish

            def run_all(self, input_path, **kwargs):
                return {
                    "report": {
                        "summary": {
                            "chapters_done": 1,
                            "chapters_total": 1,
                            "terms": 0,
                        }
                    },
                    "audit": [],
                    "qa_issues": [],
                    "output": "out.epub",
                    "store": FakeStore(),
                }

        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.pipeline.orchestrator.Orchestrator", FakeOrchestrator),
            patch("trans_novel.cli.os.path.isfile", return_value=True),
        ):
            result = CliRunner().invoke(app, ["translate", "input.txt", "--polish"])

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertTrue(captured["polish"])

        captured = {}
        cfg.pipeline.polish = True
        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.pipeline.orchestrator.Orchestrator", FakeOrchestrator),
            patch("trans_novel.cli.os.path.isfile", return_value=True),
        ):
            result = CliRunner().invoke(app, ["translate", "input.txt", "--no-polish"])

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertFalse(captured["polish"])

    def test_prepare_stops_before_translation(self):
        cfg = Config.from_dict(
            {
                "llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}},
            }
        )
        captured = {}

        class PreparedStore(FakeStore):
            @staticmethod
            def load_manifest():
                return {"chapters": [{"index": 0}, {"index": 1}]}

            @staticmethod
            def load_analysis():
                return {"book_synopsis": "overview"}

            @staticmethod
            def load_chapter(index):
                class Chapter:
                    meta = {"source_digest": f"digest-{index}"}

                return Chapter()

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
            result = CliRunner().invoke(
                app,
                ["prepare", "input.txt"],
            )

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(captured["input_path"], "input.txt")
        self.assertIn("准备完成", result.output)
        self.assertIn("预扫 2/2 章", result.output)

    def test_translate_chapter_rejects_finish_options(self):
        cfg = Config.from_dict(
            {
                "llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}},
            }
        )
        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.cli.os.path.isfile", return_value=True),
        ):
            result = CliRunner().invoke(
                app,
                ["translate", "input.txt", "--chapter", "0", "--qa"],
            )

        self.assertEqual(result.exit_code, 1, result.output)
        self.assertIn("--chapter 只翻译并保存指定章节", result.output)
        self.assertIn("--qa/--no-qa", result.output)

    def test_top_level_help_exposes_workflow_without_duplicate_aliases(self):
        result = CliRunner().invoke(app, ["--help"])

        self.assertEqual(result.exit_code, 0, result.output)
        for command in (
            "translate",
            "prepare",
            "review",
            "qa",
            "report",
            "assemble",
            "status",
            "glossary",
        ):
            self.assertIn(command, result.output)
        self.assertNotIn("resume", result.output)
        self.assertNotIn("tools", result.output)

    def test_glossary_help_exposes_action_subcommands(self):
        result = CliRunner().invoke(app, ["glossary", "--help"])

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("list", result.output)
        self.assertIn("conflicts", result.output)
        self.assertIn("resolve", result.output)
        self.assertIn("set", result.output)

    def test_glossary_set_overrides_field(self):
        """Q6（2026-08-15）：glossary set 端到端——覆寫 gender 並提示重跑。"""
        from trans_novel.glossary.store import GlossaryStore, GlossaryTerm
        from trans_novel.pipeline.runstore import RunStore

        with tempfile.TemporaryDirectory() as d:
            cfg = Config.from_dict(
                {
                    "paths": {"state_dir": os.path.join(d, "state")},
                    "llm": {"provider": "fake"},
                }
            )
            store = RunStore(os.path.join(d, "state", "book"), create=False)
            store.save_manifest(
                {
                    "title": "測試",
                    "fmt": "txt",
                    "source_lang": "ja",
                    "target_lang": "zh",
                    "chapters": [],
                }
            )
            glossary = GlossaryStore(store.glossary_path)
            glossary.upsert_term(
                GlossaryTerm(source="綾小路", target="绫小路", gender="男"), chapter=0
            )
            glossary.close()
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                result = CliRunner().invoke(
                    app,
                    [
                        "glossary",
                        "set",
                        os.path.join(d, "novel.txt"),
                        "綾小路",
                        "--field",
                        "gender",
                        "--value",
                        "女",
                    ],
                )
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("已覆写 綾小路 的 gender → 女", result.output)
            self.assertIn("手动重跑", result.output)
            glossary = GlossaryStore(store.glossary_path)
            term = glossary.get_term("綾小路")
            assert term is not None
            self.assertEqual(term.gender, "女")

    def test_glossary_set_gender_flag(self):
        """主上裁示：--female 快捷 flag = --field gender --value 女。"""
        from trans_novel.glossary.store import GlossaryStore, GlossaryTerm
        from trans_novel.pipeline.runstore import RunStore

        with tempfile.TemporaryDirectory() as d:
            cfg = Config.from_dict(
                {"paths": {"state_dir": os.path.join(d, "state")}, "llm": {"provider": "fake"}}
            )
            store = RunStore(os.path.join(d, "state", "book"), create=False)
            store.save_manifest(
                {
                    "title": "測試",
                    "fmt": "txt",
                    "source_lang": "ja",
                    "target_lang": "zh",
                    "chapters": [],
                }
            )
            glossary = GlossaryStore(store.glossary_path)
            glossary.upsert_term(
                GlossaryTerm(source="綾小路", target="绫小路", gender="男"), chapter=0
            )
            glossary.close()
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                result = CliRunner().invoke(
                    app, ["glossary", "set", os.path.join(d, "novel.txt"), "綾小路", "--female"]
                )
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("已覆写 綾小路 的 gender → 女", result.output)
            glossary = GlossaryStore(store.glossary_path)
            term = glossary.get_term("綾小路")
            assert term is not None
            self.assertEqual(term.gender, "女")

    def test_glossary_set_gender_flags_conflict(self):
        """--female 與 --field 并存 / 多 flag 并存 → Exit(2)。"""
        from trans_novel.glossary.store import GlossaryStore, GlossaryTerm
        from trans_novel.pipeline.runstore import RunStore

        with tempfile.TemporaryDirectory() as d:
            cfg = Config.from_dict(
                {"paths": {"state_dir": os.path.join(d, "state")}, "llm": {"provider": "fake"}}
            )
            store = RunStore(os.path.join(d, "state", "book"), create=False)
            store.save_manifest(
                {
                    "title": "測試",
                    "fmt": "txt",
                    "source_lang": "ja",
                    "target_lang": "zh",
                    "chapters": [],
                }
            )
            glossary = GlossaryStore(store.glossary_path)
            glossary.upsert_term(
                GlossaryTerm(source="綾小路", target="绫小路", gender="男"), chapter=0
            )
            glossary.close()
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                # --female + --field → 衝突
                result = CliRunner().invoke(
                    app,
                    [
                        "glossary",
                        "set",
                        os.path.join(d, "novel.txt"),
                        "綾小路",
                        "--female",
                        "--field",
                        "note",
                        "--value",
                        "x",
                    ],
                )
                self.assertEqual(result.exit_code, 2, result.output)
                self.assertIn("并存", result.output)
                # --female + --male → 互斥
                result = CliRunner().invoke(
                    app,
                    [
                        "glossary",
                        "set",
                        os.path.join(d, "novel.txt"),
                        "綾小路",
                        "--female",
                        "--male",
                    ],
                )
                self.assertEqual(result.exit_code, 2, result.output)
                self.assertIn("互斥", result.output)
                # 缺 field/value 且無 flag → 錯誤
                result = CliRunner().invoke(
                    app, ["glossary", "set", os.path.join(d, "novel.txt"), "綾小路"]
                )
                self.assertEqual(result.exit_code, 2, result.output)

    def test_glossary_set_invalid_gender(self):
        """gender 值域外 → Exit(2)。"""
        from trans_novel.pipeline.runstore import RunStore

        with tempfile.TemporaryDirectory() as d:
            cfg = Config.from_dict(
                {"paths": {"state_dir": os.path.join(d, "state")}, "llm": {"provider": "fake"}}
            )
            store = RunStore(os.path.join(d, "state", "book"), create=False)
            store.save_manifest(
                {
                    "title": "測試",
                    "fmt": "txt",
                    "source_lang": "ja",
                    "target_lang": "zh",
                    "chapters": [],
                }
            )
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                result = CliRunner().invoke(
                    app,
                    [
                        "glossary",
                        "set",
                        os.path.join(d, "novel.txt"),
                        "綾小路",
                        "--field",
                        "gender",
                        "--value",
                        "其他",
                    ],
                )
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("invalid_gender", result.output)

    def test_api_preflight_covers_model_commands(self):
        for command in (
            "translate",
            "prepare",
            "review",
            "qa",
            "prepare-nlp",
            "review-nlp",
        ):
            with self.subTest(command=command):
                with patch(
                    "trans_novel.cli._validate_api_configuration",
                    side_effect=RuntimeError("missing key"),
                ) as validate:
                    result = CliRunner().invoke(app, [command])
                self.assertEqual(result.exit_code, 1, result.output)
                self.assertIn("missing key", result.output)
                validate.assert_called_once_with()

    def test_api_preflight_skips_local_commands(self):
        for args in (
            ["status", "missing.txt"],
            ["report", "missing.txt"],
            ["glossary", "list", "missing.txt"],
            ["glossary", "conflicts", "missing.txt"],
            [
                "glossary",
                "resolve",
                "missing.txt",
                "source",
                "target",
            ],
            ["assemble", "missing.txt"],
        ):
            with self.subTest(args=args):
                with patch(
                    "trans_novel.cli._validate_api_configuration",
                    side_effect=AssertionError(f"{args} must not validate credentials"),
                ) as validate:
                    result = CliRunner().invoke(app, args)
                self.assertEqual(result.exit_code, 1, result.output)
                self.assertIn("输入文件不存在", result.output)
                validate.assert_not_called()

    def test_api_preflight_skips_help_at_every_level(self):
        for args in (["--help"], ["translate", "--help"], ["glossary", "--help"]):
            with self.subTest(args=args):
                with patch(
                    "trans_novel.cli._validate_api_configuration",
                    side_effect=AssertionError("help must not validate credentials"),
                ) as validate:
                    result = CliRunner().invoke(app, args)
                self.assertEqual(result.exit_code, 0, result.output)
                validate.assert_not_called()

    def test_review_command_runs_full_read_only_review(self):
        cfg = Config.from_dict(
            {
                "llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}},
            }
        )
        captured = {}

        class FakeOrchestrator:
            def __init__(self, config):
                captured["config"] = config

            def run_review(self, input_path, **kwargs):
                captured["input_path"] = input_path
                captured["kwargs"] = kwargs
                progress = kwargs["progress"]
                progress(0, 4, "全书审校 R1")
                progress(2, 4, "全书审校 R1")
                progress(4, 4, "全书审校 R1")
                progress(0, 1, "影子修订 R1")
                progress(1, 1, "影子修订 R1")
                progress(0, 4, "全书盲审 R2")
                progress(4, 4, "全书盲审 R2")
                progress(1, 2, "干净确认")
                return {
                    "store": FakeStore(),
                    "review_issues": [{"index": 0, "type": "missing"}],
                    "review_changes": [{"chapter": 0, "index": 0}],
                    "review_result": {
                        "termination": "max_rounds",
                        "summary": {"issue_count": 1, "change_count": 1},
                    },
                    "review_dir": "/tmp/reviews/review-20260801-120000",
                }

        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.pipeline.orchestrator.Orchestrator", FakeOrchestrator),
            patch("trans_novel.cli._runstore_for", return_value=FakeReviewCliStore()),
            patch("trans_novel.cli.os.path.isfile", return_value=True),
        ):
            result = CliRunner().invoke(app, ["review", "input.txt"])

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(captured["input_path"], "input.txt")
        self.assertIn("progress", captured["kwargs"])
        self.assertIn("max_rounds", result.output)
        self.assertIn("仍有 1 项问题", result.output)
        self.assertIn("生成 1 项修改建议", result.output)
        self.assertIn("/tmp/reviews/review-20260801-120000", result.output)
        self.assertIn("干净确认", result.output)

    def test_translate_reports_missing_api_key_before_inspecting_input(self):
        missing = os.path.join(tempfile.gettempdir(), "trans-novel-missing.epub")
        cfg = Config.from_dict({"llm": {"provider": "deepseek"}})
        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch(
                "trans_novel.cli.os.path.isfile",
                side_effect=lambda p: p == "/etc/os-release",
            ) as isfile,
            patch.dict(os.environ, {}, clear=True),
        ):
            result = CliRunner().invoke(app, ["translate", missing])

        self.assertEqual(result.exit_code, 1, result.output)
        self.assertIn("DEEPSEEK_API_KEY", result.output)
        self.assertNotIn("输入文件不存在", result.output)
        self.assertNotIn("Traceback", result.output)
        # CLI 必须在检查 API key 之前不检查输入文件；忽略无关的
        # /etc/os-release 平台探测对 isfile 的调用。
        inspected = [c.args[0] for c in isfile.call_args_list]
        self.assertNotIn(missing, inspected)

    def test_assemble_skips_api_preflight(self):
        cfg = Config.from_dict({"llm": {"provider": "deepseek"}})
        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.cli.os.path.isfile", return_value=False),
            patch.dict(os.environ, {}, clear=True),
        ):
            result = CliRunner().invoke(app, ["assemble", "missing.epub"])

        self.assertEqual(result.exit_code, 1, result.output)
        self.assertIn("输入文件不存在", result.output)
        self.assertNotIn("DEEPSEEK_API_KEY", result.output)

    def test_translate_expected_errors_are_printed_without_traceback(self):
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})

        for error in (
            MinerUError("未设置 MINERU_API_KEY"),
            ValueError("不支持的输出格式：xml"),
        ):
            with self.subTest(error=type(error).__name__):

                class FakeOrchestrator:
                    def __init__(self, config):
                        pass

                    def run_all(self, input_path, **kwargs):
                        raise error

                with (
                    patch("trans_novel.cli._load_config", return_value=cfg),
                    patch(
                        "trans_novel.pipeline.orchestrator.Orchestrator",
                        FakeOrchestrator,
                    ),
                    patch("trans_novel.cli.os.path.isfile", return_value=True),
                ):
                    result = CliRunner().invoke(app, ["translate", "input.pdf"])

                self.assertEqual(result.exit_code, 1, result.output)
                self.assertIn(str(error), result.output)
                self.assertNotIn("Traceback", result.output)

    def test_translate_rejects_unknown_output_format_after_api_preflight(self):
        cfg = Config.from_dict({"llm": {"provider": "fake"}})
        with (
            patch("trans_novel.cli.os.path.isfile", return_value=True),
            patch("trans_novel.cli._load_config", return_value=cfg),
        ):
            result = CliRunner().invoke(app, ["translate", "input.txt", "--format", "docx"])

        self.assertEqual(result.exit_code, 2, result.output)
        self.assertIn("不支持的输出格式", result.output)

    def test_translate_reports_out_of_range_chapter_without_traceback(self):
        cfg = Config.from_dict({"llm": {"provider": "fake"}})

        class FakeOrchestrator:
            def __init__(self, config):
                pass

            def run(self, input_path, **kwargs):
                raise ValueError("章节编号 9 不存在；可用范围：0–1")

        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.pipeline.orchestrator.Orchestrator", FakeOrchestrator),
            patch("trans_novel.cli.os.path.isfile", return_value=True),
        ):
            result = CliRunner().invoke(app, ["translate", "input.txt", "--chapter", "9"])

        self.assertEqual(result.exit_code, 2, result.output)
        self.assertIn("章节编号 9 不存在", result.output)
        self.assertNotIn("Traceback", result.output)

    def test_status_does_not_create_state_directory(self):
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "novel.txt")
            state_dir = os.path.join(d, "state")
            with open(src, "w", encoding="utf-8") as f:
                f.write("第一段。\n")
            cfg = Config.from_dict(
                {
                    "language": {"source": "ja", "target": "zh"},
                    "llm": {"provider": "fake"},
                    "paths": {"state_dir": state_dir},
                }
            )

            with patch("trans_novel.cli._load_config", return_value=cfg):
                result = CliRunner().invoke(app, ["status", src])

            self.assertEqual(result.exit_code, 1, result.output)
            self.assertIn("尚无进度", result.output)
            self.assertFalse(os.path.exists(state_dir))


class TestWindowsConsoleEncoding(unittest.TestCase):
    class _Stream:
        def __init__(self):
            self.calls = []

        def reconfigure(self, **kwargs):
            self.calls.append(kwargs)

    def test_configures_utf8_for_windows_streams(self):
        out = self._Stream()
        err = self._Stream()

        _configure_windows_console((out, err), is_windows=True)

        self.assertEqual(out.calls, [{"encoding": "utf-8", "errors": "replace"}])
        self.assertEqual(err.calls, [{"encoding": "utf-8", "errors": "replace"}])


def _make_nlp_store(d: str):
    """建立含一章（source + 有效 sidecar）與 manifest 的 RunStore。"""
    from trans_novel.ingest.models import Chapter, Segment
    from trans_novel.pipeline.runstore import RunStore

    store = RunStore(os.path.join(d, "state", "book"))
    store.save_chapter(
        Chapter(
            index=0,
            title="第一章",
            segments=[
                Segment(index=0, source="彼女は微笑んだ。"),
                Segment(index=1, source="ペニスが痛い。"),
            ],
        )
    )
    store.save_manifest(
        {
            "title": "测试",
            "fmt": "txt",
            "source_lang": "ja",
            "target_lang": "zh",
            "chapters": [{"index": 0, "title": "第一章", "status": "done"}],
        }
    )
    store.save_nlp_chapter(
        0,
        {
            "chapter": 0,
            "source_lang": "ja",
            "analyzer_id": "stub-ja",
            "schema_version": 1,
            "source_digest": "abc",
            "segments": [
                {"index": 0, "tok": ["彼女", "は"], "pos": ["PN", "P"], "ner": []},
                {"index": 1, "tok": ["ペニス", "が"], "pos": ["NN", "P"], "ner": []},
            ],
            "lexical_evidence": {"nouns": [], "entities": []},
        }
    )
    return store


def _write_txt(d: str) -> str:
    src = os.path.join(d, "novel.txt")
    with open(src, "w", encoding="utf-8") as f:
        f.write("彼女は微笑んだ。\nペニスが痛い。\n")
    return src


class TestNlpCliCommands(unittest.TestCase):
    """prepare-nlp / review-nlp 命令（v12 閉環）路徑測試。

    v12 不變式：sidecar 只讀 raw——兩命令執行前後 sidecar 位元組不變
    （hash 比對）；修正只寫 corrections.json；review-nlp 不碰 chapters。
    """

    def _sidecar_digest(self, store):
        with open(store.nlp_path(0), "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()

    def _chapter_digest(self, store):
        with open(store.chapter_path(0), "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()

    def test_prepare_nlp_command_runs_refine_flow(self):
        cfg = Config.from_dict(
            {"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}}
        )
        client = FakeClient(handler=lambda m, t, j: '{"pos_fixes": []}')
        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = _make_nlp_store(d)
            sidecar_before = self._sidecar_digest(store)

            class FakeOrchestrator:
                def __init__(self, config):
                    self.config = config
                    self.client = client

                def prepare_for_translation(self, input_path, **kwargs):
                    return store

            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.pipeline.orchestrator.Orchestrator", FakeOrchestrator),
            ):
                result = CliRunner().invoke(app, ["prepare-nlp", src, "--force"])

            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("NLP 標注修正完成", result.output)
            self.assertIn("处理 1 章", result.output)
            # 全章 pass（即使無修正）也寫 corrections 並標 refined
            self.assertTrue(os.path.isfile(store.nlp_corrections_path))
            corrections = ledger.load_corrections(store.nlp_corrections_path)
            self.assertTrue(ledger.is_refined(corrections, 0, ["pos"], source_digest="abc"))
            # v12 硬改：sidecar 只讀，prepare-nlp 不得覆寫
            self.assertEqual(self._sidecar_digest(store), sidecar_before)

    def test_prepare_nlp_skips_chapters_without_sidecar(self):
        """零 sidecar = 標注層沒做事 → 明確報錯（防「处理 0 章」假成功）。

        2026-08-15 主上真書實錘：hanlp 缺失時 ``_run_nlp_annotate`` 靜默
        skip，prepare-nlp 卻 exit 0「处理 0 章」。此測試鎖定新行為——
        prepare-nlp 是顯式 NLP 命令，零 sidecar 產出即失敗。
        """
        cfg = Config.from_dict(
            {"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}}
        )
        client = FakeClient(handler=lambda m, t, j: '{"pos_fixes": []}')
        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = _make_nlp_store(d)
            # 移除 sidecar → 標注層零產出 → 命令必須報錯
            os.remove(store.nlp_path(0))

            class FakeOrchestrator:
                def __init__(self, config):
                    self.config = config
                    self.client = client

                def prepare_for_translation(self, input_path, **kwargs):
                    return store

            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.pipeline.orchestrator.Orchestrator", FakeOrchestrator),
            ):
                result = CliRunner().invoke(app, ["prepare-nlp", src, "--force"])

            self.assertEqual(result.exit_code, 1, result.output)
            self.assertIn("prepare-nlp 無法執行", result.output)

    def test_prepare_nlp_refine_disabled_skips_llm(self):
        """refine_enabled: false → prepare-nlp 只標注，跳過 LLM 修正。

        2026-08-15 主上需求：省 provider 用量時可只產 sidecar。
        """
        cfg = Config.from_dict(
            {
                "llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}},
                "nlp": {"refine_enabled": False},
            }
        )
        client = FakeClient(handler=lambda m, t, j: '{"pos_fixes": []}')
        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = _make_nlp_store(d)

            class FakeOrchestrator:
                def __init__(self, config):
                    self.config = config
                    self.client = client

                def prepare_for_translation(self, input_path, **kwargs):
                    return store

            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.pipeline.orchestrator.Orchestrator", FakeOrchestrator),
            ):
                result = CliRunner().invoke(app, ["prepare-nlp", src, "--force"])

            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("跳過 LLM 修正", result.output)
            # 只標注：不跑 refine → 不寫 corrections
            self.assertFalse(os.path.isfile(store.nlp_corrections_path))

    def test_prepare_nlp_no_cloud_gate(self):
        """C1′（2026-08-14 主上定案 A）：任何 provider 皆可跑 refine，不 gate 不警告。

        主上「我不信任 LLM or NLP」——信任綁機制（confidence 門檻 + 主上續修
        閉環），不綁 provider；fake/本地 provider 無需 --force、無 cloud 警告。
        S-3（2026-08-15）：fake provider 成功路徑——不 gate 之餘命令仍完整跑完
        refine（成功完成訊息出現），非被拒/空跑。
        """
        cfg = Config.from_dict(
            {"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}}
        )
        client = FakeClient(handler=lambda m, t, j: '{"pos_fixes": []}')
        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = _make_nlp_store(d)

            class FakeOrchestrator:
                def __init__(self, config):
                    self.config = config
                    self.client = client

                def prepare_for_translation(self, input_path, **kwargs):
                    return store

            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.pipeline.orchestrator.Orchestrator", FakeOrchestrator),
            ):
                result = CliRunner().invoke(app, ["prepare-nlp", src])

            self.assertEqual(result.exit_code, 0, result.output)
            # 無 cloud gate 警告輸出；fake provider 成功跑完 refine
            self.assertNotIn("cloud", result.output.lower())
            self.assertIn("NLP 標注修正完成", result.output)

    def test_prepare_nlp_force_reruns_refined_chapter(self):
        """P1-3：--force 名實相符——同時強制重跑 refine（忽略 refined 冪等）。"""
        cfg = Config.from_dict(
            {"llm": {"provider": "deepseek", "tiers": {"strong": {"model": "p"}}}}
        )
        calls = {"n": 0}

        def handler(messages, tier, json_mode):
            calls["n"] += 1
            return '{"pos_fixes": []}'

        client = FakeClient(handler=handler)
        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = _make_nlp_store(d)

            class FakeOrchestrator:
                def __init__(self, config):
                    self.config = config
                    self.client = client

                def prepare_for_translation(self, input_path, **kwargs):
                    return store

            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.pipeline.orchestrator.Orchestrator", FakeOrchestrator),
                patch("trans_novel.cli._validate_api_configuration"),
            ):
                # 第一次：無 refined 記錄 → 跑 refine
                result = CliRunner().invoke(app, ["prepare-nlp", src])
                self.assertEqual(result.exit_code, 0, result.output)
                self.assertIn("处理 1 章", result.output)
                first_calls = calls["n"]
                self.assertGreaterEqual(first_calls, 1)
                corrections = ledger.load_corrections(store.nlp_corrections_path)
                self.assertTrue(
                    ledger.is_refined(corrections, 0, ["pos"], source_digest="abc")
                )
                # 第二次：無 --force → refined 命中 → 跳過 LLM
                result2 = CliRunner().invoke(app, ["prepare-nlp", src])
                self.assertEqual(result2.exit_code, 0, result2.output)
                self.assertIn("跳过", result2.output)
                self.assertEqual(calls["n"], first_calls)
                # 第三次：--force → 強制重跑 refine
                result3 = CliRunner().invoke(app, ["prepare-nlp", src, "--force"])
                self.assertEqual(result3.exit_code, 0, result3.output)
                self.assertGreater(calls["n"], first_calls)

    def test_review_nlp_full_book_flow(self):
        cfg = Config.from_dict(
            {"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}}
        )
        client = FakeClient(handler=lambda m, t, j: '{"pos_fixes": []}')
        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = _make_nlp_store(d)
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
                patch("trans_novel.pipeline.orchestrator.build_client", return_value=client),
            ):
                result = CliRunner().invoke(app, ["review-nlp", src, "--force"])

            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("NLP 審校完成", result.output)
            self.assertIn("处理 1 章", result.output)

    def test_review_nlp_applies_fixes_and_keeps_sidecar_readonly(self):
        cfg = Config.from_dict(
            {"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}}
        )

        def handler(messages, tier, json_mode):
            return json.dumps(
                {
                    "pos_fixes": [
                        {
                            "kind": "pos",
                            "target": "ペニス",
                            "from": "NN",
                            "to": "NR",
                            "occurrences": [
                                {"chapter": 0, "text_index": 1, "segment_index": 1, "token": 0}
                            ],
                            "scope": "global",
                            "confidence": 0.97,
                            "comment": "器官專名",
                        }
                    ]
                },
                ensure_ascii=False,
            )

        client = FakeClient(handler=handler)
        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = _make_nlp_store(d)
            sidecar_before = self._sidecar_digest(store)
            chapter_before = self._chapter_digest(store)
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
                patch("trans_novel.pipeline.orchestrator.build_client", return_value=client),
            ):
                result = CliRunner().invoke(app, ["review-nlp", src, "--force"])

            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("ペニス NN→NR", result.output)
            # 修正寫 corrections.json（REDESIGN 結構 B：頂層 pos，無 kind）
            self.assertTrue(os.path.isfile(store.nlp_corrections_path))
            corrections = ledger.load_corrections(store.nlp_corrections_path)
            self.assertEqual(len(corrections["pos"]), 1)
            entry = corrections["pos"][0]
            self.assertNotIn("kind", entry)
            self.assertEqual(entry["to"], "NR")
            self.assertNotIn("applied", entry)
            # v12 硬改：review-nlp 不碰 sidecar、不碰 chapters
            self.assertEqual(self._sidecar_digest(store), sidecar_before)
            self.assertEqual(self._chapter_digest(store), chapter_before)

    def test_review_nlp_sentence_scope(self):
        cfg = Config.from_dict(
            {"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}}
        )
        client = FakeClient(handler=lambda m, t, j: '{"pos_fixes": []}')
        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = _make_nlp_store(d)
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
                patch("trans_novel.pipeline.orchestrator.build_client", return_value=client),
            ):
                result = CliRunner().invoke(
                    app, ["review-nlp", src, "--sentence", "ch0:text1:seg1", "--force"]
                )
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("处理 1 章", result.output)

    def test_review_nlp_invalid_sentence_format(self):
        cfg = Config.from_dict(
            {"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}}
        )
        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = _make_nlp_store(d)
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                result = CliRunner().invoke(
                    app, ["review-nlp", src, "--sentence", "ch0-text1-seg1"]
                )
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("格式須為", result.output)

    def test_review_nlp_sentence_chapter_conflict(self):
        cfg = Config.from_dict(
            {"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}}
        )
        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = _make_nlp_store(d)
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                result = CliRunner().invoke(
                    app, ["review-nlp", src, "--chapter", "1", "--sentence", "ch0:text1:seg1"]
                )
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("衝突", result.output)

    def test_review_nlp_sentence_paragraph_conflict(self):
        cfg = Config.from_dict(
            {"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}}
        )
        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = _make_nlp_store(d)
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                result = CliRunner().invoke(
                    app, ["review-nlp", src, "--sentence", "ch0:text1:seg1", "--paragraph", "0"]
                )
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("不能同時", result.output)

    def test_review_nlp_show_low(self):
        cfg = Config.from_dict(
            {"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}}
        )
        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = _make_nlp_store(d)
            corrections = ledger.empty_corrections()
            ledger.upsert_pos(
                corrections,
                {
                    "target": "橋",
                    "to": "NR",
                    "from": "NN",
                    "occurrences": [
                        {"chapter": 0, "text_index": 1, "segment_index": 1, "token": 0}
                    ],
                    "scope": "local",
                    "confidence": 0.5,
                    "comment": "人名（不確定）",
                    "source": "prepare-nlp",
                    "updated_at": "2026-08-13T10:00:00+08:00",
                },
            )
            ledger.write_corrections(store.nlp_corrections_path, corrections)
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                result = CliRunner().invoke(app, ["review-nlp", src, "--show-low"])
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("橋", result.output)
            self.assertIn("confidence 0.5", result.output)

    def test_review_nlp_no_progress(self):
        cfg = Config.from_dict(
            {"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}}
        )
        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            from trans_novel.pipeline.runstore import RunStore

            empty_store = RunStore(os.path.join(d, "state", "empty"), create=False)
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=empty_store),
            ):
                result = CliRunner().invoke(app, ["review-nlp", src])
            self.assertEqual(result.exit_code, 1, result.output)
            self.assertIn("尚無進度", result.output)

    def test_review_nlp_converges_revision_unchanged(self):
        """收斂（RD-6）：第一輪套用修正（revision+1）；第二輪無新修正 →
        revision 不變 → 停止（no-progress 語意的 revision 層面）。"""
        cfg = Config.from_dict(
            {"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}}
        )
        calls = {"n": 0}

        def handler(messages, tier, json_mode):
            calls["n"] += 1
            if calls["n"] == 1:
                return json.dumps(
                    {
                        "pos_fixes": [
                            {
                                "kind": "pos",
                                "target": "ペニス",
                                "from": "NN",
                                "to": "NR",
                                "occurrences": [
                                    {
                                        "chapter": 0,
                                        "text_index": 1,
                                        "segment_index": 1,
                                        "token": 0,
                                    }
                                ],
                                "scope": "global",
                                "confidence": 0.97,
                                "comment": "器官專名",
                            }
                        ]
                    },
                    ensure_ascii=False,
                )
            return '{"pos_fixes": []}'

        client = FakeClient(handler=handler)
        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = _make_nlp_store(d)
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
                patch("trans_novel.pipeline.orchestrator.build_client", return_value=client),
            ):
                result1 = CliRunner().invoke(app, ["review-nlp", src, "--force"])
                result2 = CliRunner().invoke(app, ["review-nlp", src, "--force"])

            self.assertEqual(result1.exit_code, 0, result1.output)
            self.assertEqual(result2.exit_code, 0, result2.output)
            corrections = ledger.load_corrections(store.nlp_corrections_path)
            # 第一輪 1 條有效修正 → revision 1；第二輪空修正 → 不遞增
            self.assertEqual(corrections["revision"], 1)


def _make_fix_nlp_store(d: str, book: str = "book"):
    """建立含一章（sidecar 含可擴散 term + 裸錨段）的 RunStore（fix-nlp 測試用）。"""
    from trans_novel.ingest.models import Chapter, Segment
    from trans_novel.pipeline.runstore import RunStore

    store = RunStore(os.path.join(d, "state", book))
    store.save_chapter(
        Chapter(
            index=0,
            title="第一章",
            segments=[
                Segment(index=0, source="美佳は服を着る。"),
                Segment(index=1, source="美佳は彼女を見る。"),
                Segment(index=2, source="美佳が生理になる。"),
                Segment(index=3, source="美佳"),
            ],
        )
    )
    store.save_manifest(
        {
            "title": "測試",
            "fmt": "txt",
            "source_lang": "ja",
            "target_lang": "zh",
            "chapters": [{"index": 0, "title": "第一章", "status": "done"}],
        }
    )
    store.save_nlp_chapter(
        0,
        {
            "chapter": 0,
            "source_lang": "ja",
            "analyzer_id": "stub-ja",
            "source_digest": "abc",
            "segments": [
                {"index": 0, "tok": ["美佳", "は", "服"], "pos": ["NPR", "P", "N"], "ner": []},
                {"index": 1, "tok": ["美佳", "は", "彼女"], "pos": ["NPR", "P", "N"], "ner": []},
                {"index": 2, "tok": ["美佳", "が", "生理"], "pos": ["NPR", "P", "N"], "ner": []},
                {"index": 3, "tok": ["美佳"], "pos": ["NPR"], "ner": []},
            ],
            "lexical_evidence": {"nouns": [], "entities": []},
        }
    )
    return store


def _make_fix_nlp_store_ambiguous(d: str):
    """fix-nlp --token-index 測試用：錨段 tok 含同 term 多次出現。"""
    from trans_novel.ingest.models import Chapter, Segment
    from trans_novel.pipeline.runstore import RunStore

    store = RunStore(os.path.join(d, "state", "book"))
    store.save_chapter(
        Chapter(
            index=0,
            title="第一章",
            segments=[
                Segment(index=0, source="美佳は服を着る。"),
                Segment(index=4, source="美佳は美佳を見る。"),
            ],
        )
    )
    store.save_manifest(
        {
            "title": "測試",
            "fmt": "txt",
            "source_lang": "ja",
            "target_lang": "zh",
            "chapters": [{"index": 0, "title": "第一章", "status": "done"}],
        }
    )
    store.save_nlp_chapter(
        0,
        {
            "chapter": 0,
            "source_lang": "ja",
            "analyzer_id": "stub-ja",
            "source_digest": "abc",
            "segments": [
                {"index": 0, "tok": ["美佳", "は", "服"], "pos": ["NPR", "P", "N"], "ner": []},
                {
                    "index": 4,
                    "tok": ["美佳", "は", "美佳", "を"],
                    "pos": ["NPR", "P", "NPR", "P"],
                    "ner": [],
                },
            ],
            "lexical_evidence": {"nouns": [], "entities": []},
        }
    )
    return store


class TestFixNlpCommand(unittest.TestCase):
    """fix-nlp 人工 NER/tok/pos 修正命令（Q5 A+B，2026-08-15）。

    消歧語意：錨段（--chapter/--stance）指定 → 全書共享 N-gram 語境擴散 →
    寫 ``nlp_dict.manual.json``（三通道 ner/tok/pos）；sidecar 只讀（本命令
    不碰 sidecar）。tok/pos 通道直寫白名單（不需錨段）。
    """

    def _invoke(self, d: str, *args: str, book: str = "book"):
        cfg = Config.from_dict(
            {
                "paths": {"state_dir": os.path.join(d, "state")},
                "llm": {"provider": "fake"},
            }
        )
        with patch("trans_novel.cli._load_config", return_value=cfg):
            return CliRunner().invoke(app, ["fix-nlp", book, *args])

    def _manual_dict(self, store):
        """讀三通道 manual 檔並回傳 ner 通道的 by-key。"""
        manual_path = os.path.join(store.nlp_dir, "nlp_dict.manual.json")
        with open(manual_path, encoding="utf-8") as f:
            manual = json.load(f)
        return {tuple(item["tokens"]): item["tags"] for item in manual["ner"]}

    def test_fix_nlp_writes_manual_whitelist(self):
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            sidecar_path = store.nlp_path(0)
            with open(sidecar_path, "rb") as f:
                raw_sidecar = f.read()
            result = self._invoke(
                d, "--chapter", "0", "--stance", "0", "--term", "美佳", "--type", "S-PERSON"
            )
            self.assertEqual(result.exit_code, 0, result.output)
            manual_path = os.path.join(store.nlp_dir, "nlp_dict.manual.json")
            self.assertTrue(os.path.isfile(manual_path))
            keys = self._manual_dict(store)
            # 錨 + 共享「美佳は」語境 → 2 條；「美佳が」不標（真書實錘消歧語意）
            self.assertEqual(
                keys,
                {
                    ("美佳", "は", "服"): ["S-PERSON", "O", "O"],
                    ("美佳", "は", "彼女"): ["S-PERSON", "O", "O"],
                },
            )
            with open(manual_path, encoding="utf-8") as f:
                manual = json.load(f)
            self.assertEqual(manual["tok"], [{"tokens": ["美佳"], "split": ["美佳"]}])
            self.assertEqual(manual["pos"], [{"tokens": ["美佳"], "tags": ["NN"]}])
            self.assertIn("fix-nlp 完成", result.output)
            self.assertIn("重跑 prepare-nlp", result.output)
            # 本命令只寫手動白名單；不產 corrections（sidecar 亦不變）
            self.assertFalse(os.path.isfile(store.nlp_corrections_path))
            with open(sidecar_path, "rb") as f:
                self.assertEqual(f.read(), raw_sidecar)

    def test_fix_nlp_merge_conflict_keeps_existing(self):
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            manual_path = os.path.join(store.nlp_dir, "nlp_dict.manual.json")
            from trans_novel.pipeline.runstore import write_json_atomic

            # 預置衝突：同一 key 既有不同 tags → 保留既有（manual-over-generated）
            write_json_atomic(
                manual_path,
                {
                    "ner": [{"tokens": ["美佳", "は", "服"], "tags": ["O", "O", "S-LOCATION"]}],
                    "tok": [],
                    "pos": [],
                },
            )
            result = self._invoke(
                d, "--chapter", "0", "--stance", "0", "--term", "美佳", "--type", "S-PERSON"
            )
            self.assertEqual(result.exit_code, 0, result.output)
            by_key = self._manual_dict(store)
            # 衝突保留既有 S-LOCATION；新共享語境條目寫入
            self.assertEqual(by_key[("美佳", "は", "服")], ["O", "O", "S-LOCATION"])
            self.assertEqual(by_key[("美佳", "は", "彼女")], ["S-PERSON", "O", "O"])

    def test_fix_nlp_bare_anchor_does_not_write(self):
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            # seg3 tok 只有「美佳」（無前後文）→ 錨無語境，拒絕安全擴散、不寫檔
            result = self._invoke(
                d, "--chapter", "0", "--stance", "3", "--term", "美佳", "--type", "S-PERSON"
            )
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("未找到可安全擴散的共享語境", result.output)
            self.assertFalse(
                os.path.isfile(os.path.join(store.nlp_dir, "nlp_dict.manual.json"))
            )

    def test_fix_nlp_term_not_in_anchor_segment(self):
        with tempfile.TemporaryDirectory() as d:
            _make_fix_nlp_store(d)
            result = self._invoke(
                d, "--chapter", "0", "--stance", "0", "--term", "不存在", "--type", "S-PERSON"
            )
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("找不到", result.output)

    def test_fix_nlp_invalid_type(self):
        with tempfile.TemporaryDirectory() as d:
            _make_fix_nlp_store(d)
            result = self._invoke(
                d, "--chapter", "0", "--stance", "0", "--term", "美佳", "--type", "WRONG"
            )
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("IOBES", result.output)

    def test_fix_nlp_no_sidecar(self):
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            os.remove(store.nlp_path(0))
            result = self._invoke(
                d, "--chapter", "0", "--stance", "0", "--term", "美佳", "--type", "S-PERSON"
            )
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("無 nlp sidecar", result.output)

    def test_fix_nlp_ambiguous_requires_token_index(self):
        """同段多次出現且未指定 --token-index → 明確錯誤（P1-2，非靜默取首個）。"""
        with tempfile.TemporaryDirectory() as d:
            _make_fix_nlp_store_ambiguous(d)
            result = self._invoke(
                d, "--chapter", "0", "--stance", "4", "--term", "美佳", "--type", "S-PERSON"
            )
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("--token-index", result.output)

    def test_fix_nlp_token_index_disambiguates(self):
        """--token-index 定位錨：index 0（suffix）→ 共享「美佳 は」語境擴散。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store_ambiguous(d)
            result = self._invoke(
                d,
                "--chapter", "0", "--stance", "4", "--term", "美佳", "--type", "S-PERSON",
                "--token-index", "0",
            )
            self.assertEqual(result.exit_code, 0, result.output)
            manual_path = os.path.join(store.nlp_dir, "nlp_dict.manual.json")
            with open(manual_path, encoding="utf-8") as f:
                manual = json.load(f)
            keys = {tuple(item["tokens"]): item["tags"] for item in manual["ner"]}
            # 錨自身窗口（美佳は美佳）+ seg0 共享「美佳 は」語境
            self.assertEqual(
                keys,
                {
                    ("美佳", "は", "美佳"): ["S-PERSON", "O", "O"],
                    ("美佳", "は", "服"): ["S-PERSON", "O", "O"],
                },
            )

    def test_fix_nlp_token_index_mismatch(self):
        """--token-index 指向非 term 位置 → 明確錯誤。"""
        with tempfile.TemporaryDirectory() as d:
            _make_fix_nlp_store_ambiguous(d)
            result = self._invoke(
                d,
                "--chapter", "0", "--stance", "4", "--term", "美佳", "--type", "S-PERSON",
                "--token-index", "1",
            )
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("--token-index", result.output)

    def test_fix_nlp_dot_dot_rejected(self):
        """P2-1：``..`` 逃逸 state 目錄 → 拒絕（原 basename 檢查只擋分隔符）。"""
        with tempfile.TemporaryDirectory() as d:
            _make_fix_nlp_store(d)
            result = self._invoke(
                d,
                "--chapter", "0", "--stance", "0", "--term", "美佳", "--type", "S-PERSON",
                book="..",
            )
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("書目名稱", result.output)

    def test_fix_nlp_markup_term_not_interpreted(self):
        """P2-2：term 含 Rich markup → 原樣輸出（Text() 關閉解讀，不當樣式渲染）。"""
        with tempfile.TemporaryDirectory() as d:
            _make_fix_nlp_store(d)
            result = self._invoke(
                d,
                "--chapter", "0", "--stance", "0", "--term", "[bold]INJECTED[/]",
                "--type", "S-PERSON",
            )
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("[bold]INJECTED[/]", result.output)

    def test_fix_nlp_markup_path_not_interpreted(self):
        """P2-2：book 名含 Rich markup → manual_path 輸出原樣（不解析樣式）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d, book="book[bold]INJECTED")
            result = self._invoke(
                d,
                "--chapter", "0", "--stance", "0", "--term", "美佳", "--type", "S-PERSON",
                book="book[bold]INJECTED",
            )
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("手動白名單", result.output)
            self.assertIn("book[bold]INJECTED", result.output)
            self.assertTrue(os.path.isfile(store.nlp_path(0)))

    def test_fix_nlp_tok_and_pos_channels_use_documented_options(self):
        """架構 C：``--tok/--split`` 與 ``--pos/--tag`` 可直接寫各自白名單。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            tok_result = self._invoke(
                d,
                "--chapter", "0", "--stance", "0",
                "--tok", "羽根田ゼミ", "--split", "羽根田,ゼミ",
            )
            self.assertEqual(tok_result.exit_code, 0, tok_result.output)
            pos_result = self._invoke(
                d,
                "--chapter", "0", "--stance", "0",
                "--pos", "美佳", "--tag", "NPR",
            )
            self.assertEqual(pos_result.exit_code, 0, pos_result.output)
            with open(os.path.join(store.nlp_dir, "nlp_dict.manual.json"), encoding="utf-8") as f:
                manual = json.load(f)
            self.assertEqual(manual["tok"], [{"tokens": ["羽根田ゼミ"], "split": ["羽根田", "ゼミ"]}])
            self.assertEqual(manual["pos"], [{"tokens": ["美佳"], "tags": ["NPR"]}])

    def test_fix_nlp_malformed_manual_rejected(self):
        """P1-b：manual 檔含畸形 item（[{}]）→ fix-nlp 明確報錯 Exit(1)，不靜默寫回。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            manual_path = os.path.join(store.nlp_dir, "nlp_dict.manual.json")
            from trans_novel.pipeline.runstore import write_json_atomic

            write_json_atomic(manual_path, {"ner": [{}], "tok": [], "pos": []})
            result = self._invoke(
                d, "--chapter", "0", "--stance", "0", "--term", "美佳", "--type", "S-PERSON"
            )
            self.assertEqual(result.exit_code, 1, result.output)
            self.assertIn("错误", result.output)


if __name__ == "__main__":
    unittest.main()
