"""CLI 配置覆盖行为测试。"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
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

    def lock(self):
        return nullcontext()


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

    def test_understand_command_runs_full_build_with_chapter_filter(self):
        """understand 命令：解析 --chapters → run_understanding（retry_empty_confirmed=True）。"""
        cfg = Config.from_dict(
            {
                "llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}},
            }
        )
        captured = {}

        class UnderstoodStore(FakeStore):
            def load_manifest(self):
                return {"chapters": [{"index": 0}, {"index": 1}, {"index": 2}]}

            def load_analysis(self):
                return {"book_synopsis": "全书概览"}

        class FakeOrchestrator:
            def __init__(self, config):
                captured["config"] = config

            def run_understanding(self, input_path, chapters=None, progress=None):
                captured["input_path"] = input_path
                captured["chapters"] = chapters
                return UnderstoodStore()

        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.pipeline.orchestrator.Orchestrator", FakeOrchestrator),
            patch("trans_novel.cli.os.path.isfile", return_value=True),
        ):
            result = CliRunner().invoke(
                app,
                ["understand", "input.txt", "--chapters", "2,3"],
            )

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(captured["input_path"], "input.txt")
        self.assertEqual(captured["chapters"], [2, 3])
        self.assertIn("全书理解完成", result.output)
        self.assertIn("已生成", result.output)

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

        class FakePreparationService:
            def __init__(self, runtime):
                captured["runtime"] = runtime

            def activate(self, store):
                captured["activated"] = store

        class FakeReviewService:
            def __init__(self, runtime):
                captured["service_runtime"] = runtime

            def session_terms(self, store):
                captured["terms_store"] = store
                return []

            def run_session(self, store, terms, **kwargs):
                captured["store"] = store
                captured["terms"] = terms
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
                return SimpleNamespace(
                    result={
                        "termination": "max_rounds",
                        "summary": {"issue_count": 1, "change_count": 1},
                    },
                    run_dir="/tmp/reviews/review-20260801-120000",
                )

        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.pipeline.preparation.PreparationService", FakePreparationService),
            patch("trans_novel.pipeline.review_workflow.ReviewService", FakeReviewService),
            patch("trans_novel.cli._runstore_for", return_value=FakeReviewCliStore()),
            patch("trans_novel.cli.os.path.isfile", return_value=True),
        ):
            result = CliRunner().invoke(app, ["review", "input.txt"])

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIs(captured["runtime"], captured["service_runtime"])
        self.assertIs(captured["activated"], captured["store"])
        self.assertEqual(captured["terms"], [])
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
        },
    )
    return store


def _write_txt(d: str) -> str:
    src = os.path.join(d, "novel.txt")
    with open(src, "w", encoding="utf-8") as f:
        f.write("彼女は微笑んだ。\nペニスが痛い。\n")
    return src


def _make_nlp_util_store(d: str, book: str = "book"):
    """nlp-util 測試用 RunStore：ch0 含新格式（sentences==source）與舊格式
    （無 sentences，tok 串接 fallback）段；ch1 供 --chapter 篩選。

    - seg0（新格式）：羽根/田 跨 tok 邊界；sentences == source；含 PU
    - seg1（舊格式，無 sentences）：tok 串接 fallback；羽根/田 跨邊界
    - seg2（空段）：source 空白
    - seg3（新格式）：PUL/PUR 多命中（case-insensitive / OR 測試）
    - seg4（新格式）：多命中並集視窗（PUR 命中 tok 3/8）
    """
    from trans_novel.pipeline.runstore import RunStore

    store = RunStore(os.path.join(d, "state", book))
    store.save_manifest(
        {
            "title": "測試",
            "fmt": "txt",
            "source_lang": "ja",
            "target_lang": "zh",
            "chapters": [
                {"index": 0, "title": "第一章", "status": "done"},
                {"index": 1, "title": "第二章", "status": "done"},
            ],
        }
    )
    store.save_nlp_chapter(
        0,
        {
            "chapter": 0,
            "analyzer_id": "stub-ja",
            "source_digest": "abc",
            "segments": [
                {
                    "index": 0,
                    "tok": ["羽根", "田", "ゼミ", "の", "皆", "さん", "こんにちは", "！"],
                    "pos": ["NN", "NN", "NN", "P", "N", "N", "N", "PU"],
                    "ner": [],
                    "sentences": ["羽根田ゼミの皆さんこんにちは！"],
                },
                {
                    "index": 1,
                    "tok": ["…", "…", "ああ", "っ", "、", "気持ち", "いい", "……", "羽根", "田", "先生", "……"],
                    "pos": ["PU", "PU", "N", "N", "PU", "N", "N", "PU", "NN", "NN", "NN", "PU"],
                    "ner": [],
                },
                {"index": 2, "tok": [], "pos": [], "ner": []},
                {
                    "index": 3,
                    "tok": ["「", "こんにちは", "！」", "「", "おはよう", "。」"],
                    "pos": ["PUL", "N", "PUR", "PUL", "N", "PUR"],
                    "ner": [],
                    "sentences": ["「こんにちは！」「おはよう。」"],
                },
                {
                    "index": 4,
                    "tok": ["あ", "い", "う", "え", "お", "か", "き", "く", "け", "こ", "さ"],
                    "pos": ["X", "X", "X", "PUR", "X", "X", "X", "X", "PUR", "X", "X"],
                    "ner": [],
                    "sentences": ["あいうえおかきくけこさ"],
                },
            ],
        },
    )
    store.save_nlp_chapter(
        1,
        {
            "chapter": 1,
            "analyzer_id": "stub-ja",
            "source_digest": "abc",
            "segments": [
                {
                    "index": 0,
                    "tok": ["羽根田ゼミ"],
                    "pos": ["NN"],
                    "ner": [],
                    "sentences": ["羽根田ゼミ"],
                },
            ],
        },
    )
    return store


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
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})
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
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})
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
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})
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
                self.assertTrue(ledger.is_refined(corrections, 0, ["pos"], source_digest="abc"))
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
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})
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
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})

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
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})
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
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})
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
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})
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
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})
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
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})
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
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})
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
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})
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

    def test_nlp_fix_all_idx_anchor_not_in_nlp_sidecar(self):
        """--idx 錨點在 NLP sidecar 不存在 → 早退 Exit 2（不寫 term、不 keep=1）。"""
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})
        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = _make_nlp_store(d)
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                result = CliRunner().invoke(
                    app, ["nlp", "fix-all", src, "大海渡", "--idx", "999/999/999"]
                )
            # ch=999 無 sidecar → 錨點不存在 → 早退 Exit 2
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("在 NLP 侧不存在", result.output)


def _book_arg(d: str, book: str) -> str:
    """book 參數轉換：path-like（. / .. / 含分隔符 / 已存在檔案）原樣返回；純書名 → 造同名標題 sample epub 並回傳其路徑。

    源檔路徑契約（spec「書參數契約非資料夾」）：book = 原始書檔
    （``*.epub``），``_runstore_for`` 從 epub metadata title 推 state 目錄
    （slugify(title)）。純書名（如 ``zhbook``）自動造 ``<d>/<book>.epub``
    （title=book），讓 slugify 結果 = store 目錄名。
    """
    if book in (".", "..") or os.path.sep in book or os.path.isfile(book):
        return book
    from tests.sample_data import write_sample_epub

    epub = os.path.join(d, f"{book}.epub")
    write_sample_epub(epub, title=book)
    return epub


def _make_fix_nlp_store(d: str, book: str = "book"):
    """A2 fix-nlp 測試用：含真書 ch4 型態 1-4 案例的 RunStore（ja）。

    型態 1：seg199/335（羽根/田）、型態 3：seg342 第 1 次（……羽根田）、
    型態 2：seg342 第 2 次（羽根/田先生……）、型態 4：seg379（羽根/田先生、す）。
    """
    from trans_novel.ingest.models import Chapter, Segment
    from trans_novel.pipeline.runstore import RunStore

    store = RunStore(os.path.join(d, "state", book))
    store.save_chapter(
        Chapter(
            index=0,
            title="第四章",
            segments=[
                Segment(
                    index=199,
                    source="……俺は今までの学生生活で、羽根田先生のことを恋愛対象として見たことは一度としてなかった。",
                ),
                Segment(index=335, source="「ああっ、気持ちいい……気持ちいいですっ、羽根田先生……」"),
                Segment(index=342, source="「はあ、はあ、はあ……羽根田先生……羽根田先生……」"),
                Segment(
                    index=379,
                    source="「はあ、はあ、はあ、はあ……ああ……羽根田先生、すげえ気持ちよかった、です……」",
                ),
                Segment(index=400, source="秀一が来た。"),
            ],
        )
    )
    store.save_manifest(
        {
            "title": "測試",
            "fmt": "txt",
            "source_lang": "ja",
            "target_lang": "zh",
            "chapters": [{"index": 0, "title": "第四章", "status": "done"}],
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
                {
                    "index": 199,
                    "tok": [
                        "…",
                        "…",
                        "俺",
                        "は",
                        "今",
                        "ま",
                        "で",
                        "の",
                        "学",
                        "生生",
                        "活",
                        "で、",
                        "羽根",
                        "田",
                        "先",
                        "生のこ",
                        "とを",
                        "恋",
                        "愛対",
                        "象",
                        "とし",
                        "て見",
                        "た",
                        "こと",
                        "は一",
                        "度と",
                        "し",
                        "て",
                        "な",
                        "か",
                        "った",
                        "。",
                        "",
                    ],
                    "pos": [],
                    "ner": [["生のこ", "PERSON", 15, 16]],
                },
                {
                    "index": 335,
                    "tok": [
                        "「",
                        "ああ",
                        "っ",
                        "、",
                        "気持ち",
                        "いい",
                        "……",
                        "気",
                        "持",
                        "ち",
                        "い",
                        "いです",
                        "っ、",
                        "羽根",
                        "田",
                        "先",
                        "生……",
                        "」",
                        "",
                        "",
                        "",
                        "",
                    ],
                    "pos": [],
                    "ner": [],
                },
                {
                    "index": 342,
                    "tok": [
                        "「",
                        "はあ",
                        "、",
                        "はあ",
                        "、",
                        "はあ",
                        "……羽根田",
                        "先",
                        "生……",
                        "羽根",
                        "田先生……",
                        "」",
                        "",
                        "",
                        "",
                        "",
                        "",
                    ],
                    "pos": [],
                    "ner": [],
                },
                {
                    "index": 379,
                    "tok": [
                        "「",
                        "はあ",
                        "、",
                        "はあ",
                        "、",
                        "はあ",
                        "、",
                        "はあ",
                        "……ああ…",
                        "…",
                        "羽根",
                        "田先生、す",
                        "げ",
                        "え気持",
                        "ちよ",
                        "か",
                        "った、",
                        "です…",
                        "…」",
                        "",
                        "",
                        "",
                        "",
                        "",
                    ],
                    "pos": [],
                    "ner": [],
                },
                {"index": 400, "tok": ["秀一", "が", "来た", "。"], "pos": [], "ner": []},
            ],
            "lexical_evidence": {
                "entities": [{"surface": "羽根田", "label": "PERSON", "occurrence_count": 4}],
                "nouns": [{"surface": "羽根田", "occurrence_count": 4}],
            },
        },
    )
    return store


def _make_fix_nlp_zh_store(d: str, book: str = "zhbook"):
    """A2 zh 分流測試：zh 書 tok/pos 通道保留。"""
    from trans_novel.ingest.models import Chapter, Segment
    from trans_novel.pipeline.runstore import RunStore

    store = RunStore(os.path.join(d, "state", book))
    store.save_chapter(
        Chapter(
            index=0,
            title="第一章",
            segments=[Segment(index=0, source="商品和服务行业。")],
        )
    )
    store.save_manifest(
        {
            "title": "中文書",
            "fmt": "txt",
            "source_lang": "zh",
            "target_lang": "en",
            "chapters": [{"index": 0, "title": "第一章", "status": "done"}],
        }
    )
    store.save_nlp_chapter(
        0,
        {
            "chapter": 0,
            "source_lang": "zh",
            "analyzer_id": "stub-zh",
            "source_digest": "abc",
            "segments": [{"index": 0, "tok": ["商品", "和服", "务行业"], "pos": [], "ner": []}],
            "lexical_evidence": {"nouns": [], "entities": []},
        },
    )
    return store


def _make_fix_nlp_partial_store(d: str, book: str = "partialbook"):
    """partial 錨定測試用：エピローグ標題（join != source，缺結尾 ``】``）。

    ch1 seg6/seg7 為エピローグ標題段——HanLP tok 錯切（``ルート`` 切碎、缺
    ``】`` token），``"".join(tok) != source``；surface ``与野莉々子`` /
    ``柊木静音`` 的 minimal covering window 帶 partial 偏移（surface_offset=1）。
    """
    from trans_novel.ingest.models import Chapter, Segment
    from trans_novel.pipeline.runstore import RunStore

    store = RunStore(os.path.join(d, "state", book))
    store.save_chapter(
        Chapter(
            index=1,
            title="エピローグ",
            segments=[
                Segment(index=6, source="【エピローグ\u3000柊木静音ルート】"),
                Segment(index=7, source="【エピローグ\u3000与野莉々子ルート】"),
                Segment(index=8, source="与野莉々子は微笑んだ。"),
            ],
        )
    )
    store.save_manifest(
        {
            "title": "partial 測試",
            "fmt": "txt",
            "source_lang": "ja",
            "target_lang": "zh",
            "chapters": [{"index": 1, "title": "エピローグ", "status": "done"}],
        }
    )
    store.save_nlp_chapter(
        1,
        {
            "chapter": 1,
            "source_lang": "ja",
            "analyzer_id": "stub-ja",
            "source_digest": "abc",
            "segments": [
                {
                    "index": 6,
                    "tok": ["【", "エピローグ", "\u3000柊", "木静", "音ルー", "ト"],
                    "pos": [],
                    "ner": [],
                },
                {
                    "index": 7,
                    "tok": ["【", "エピローグ", "\u3000与", "野莉々", "子ルー", "ト"],
                    "pos": [],
                    "ner": [],
                },
                {
                    "index": 8,
                    "tok": ["与野莉々", "子", "は", "微笑", "んだ", "。"],
                    "pos": [],
                    "ner": [],
                },
            ],
            "lexical_evidence": {
                "entities": [{"surface": "与野莉々子", "label": "PERSON", "occurrence_count": 2}],
                "nouns": [{"surface": "与野莉々子", "occurrence_count": 2}],
            },
        },
    )
    return store


def _make_fix_nlp_offset0_partial_store(d: str, book: str = "offset0book"):
    """offset=0 partial 案例：錯切段 surface 恰從窗口首 token 開頭。

    ch2 seg0：source ``"foobarX"`` / tok ``["foo", "bar"]``——段 join
    ``"foobar"`` != source（缺 surface 後方 ``X``），但 surface ``foobar``
    從窗口首 token 開頭、surface_offset=0。render-only 判準是段級 join
    錯切（is_partial=True）、非 offset>0（2026-08-16 修正）。

    ch2 seg1：source ``"foobar"`` / tok ``["foo", "bar"]``——join==source
    完整段（同窗口同 offset=0）——與 seg0 構成「既有無 offset 完整項 vs
    offset=0 partial 同鍵碰撞」案例（復審 2026-08-16）。
    """
    from trans_novel.ingest.models import Chapter, Segment
    from trans_novel.pipeline.runstore import RunStore

    store = RunStore(os.path.join(d, "state", book))
    store.save_chapter(
        Chapter(
            index=2,
            title="測試",
            segments=[
                Segment(index=0, source="foobarX"),
                Segment(index=1, source="foobar"),
            ],
        )
    )
    store.save_manifest(
        {
            "title": "offset0 測試",
            "fmt": "txt",
            "source_lang": "ja",
            "target_lang": "zh",
            "chapters": [{"index": 2, "title": "測試", "status": "done"}],
        }
    )
    store.save_nlp_chapter(
        2,
        {
            "chapter": 2,
            "source_lang": "ja",
            "analyzer_id": "stub-ja",
            "source_digest": "abc",
            "segments": [
                {"index": 0, "tok": ["foo", "bar"], "pos": [], "ner": []},
                {"index": 1, "tok": ["foo", "bar"], "pos": [], "ner": []},
            ],
        },
    )
    return store


class TestFixNlpCommand(unittest.TestCase):
    """fix-nlp（A2 重造）命令測試：--idx/--to/--tag + 全書錯切型態掃描。

    A2 語意：--idx 錨 = --to surface 的 grep 錨；occurrence = 全書錯切出現
    （主上裁示 B）；reviewed SSOT = manual dict occurrences（主上裁示 A）；
    ja tok/pos 通道移除（A2-4）；zh/en 保留、--idx 語法統一。
    """

    def _invoke(self, d: str, *args: str, book: str = "book"):
        cfg = Config.from_dict(
            {
                "paths": {"state_dir": os.path.join(d, "state")},
                "llm": {"provider": "fake"},
            }
        )
        with patch("trans_novel.cli._load_config", return_value=cfg):
            return CliRunner().invoke(app, ["fix-nlp", _book_arg(d, book), *args])

    def _manual(self, store):
        manual_path = os.path.join(store.run_dir, "nlp_dict.manual.json")
        with open(manual_path, encoding="utf-8") as f:
            return json.load(f)

    def test_fix_nlp_ner_writes_a2_entries_and_csv(self):
        """--idx 錨 + --to/--tag → manual dict ner 段（tokens/tags/surface/label/occurrences）+ csv。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            result = self._invoke(
                d, "--idx", "0/199/12", "--to", "羽根田", "--tag", "PERSON:FEMALE"
            )
            self.assertEqual(result.exit_code, 0, result.output)
            manual = self._manual(store)
            by_key = {tuple(item["tokens"]): item for item in manual["ner"]}
            # 型態 1-4 各一條（minimal covering window = 實際錯切 token）
            self.assertEqual(
                set(by_key),
                {
                    ("羽根", "田"),
                    ("羽根", "田先生……"),
                    ("……羽根田",),
                    ("羽根", "田先生、す"),
                },
            )
            entry = by_key[("羽根", "田")]
            self.assertEqual(entry["tags"], ["B-PERSON:FEMALE", "E-PERSON:FEMALE"])
            self.assertEqual(entry["surface"], "羽根田")
            self.assertEqual(entry["label"], "PERSON:FEMALE")
            self.assertEqual(
                entry["occurrences"],
                [
                    {"chapter": 0, "segment": 199, "occurrence": 1},
                    {"chapter": 0, "segment": 335, "occurrence": 1},
                ],
            )
            # 型態 3（……羽根田）S tag
            self.assertEqual(by_key[("……羽根田",)]["tags"], ["S-PERSON:FEMALE"])
            # 型態 3（join==source，surface_offset=2）不帶 surface_offset——
            # 維持既有 dict_tags 行為（flow-diagrams D2；判準是段級 join
            # 錯切、非 offset>0，regression 防護 2026-08-16）
            self.assertNotIn("surface_offset", by_key[("……羽根田",)])
            self.assertNotIn("surface_offset", by_key[("羽根", "田")])
            # csv 全書錯切出現（5 個出現：199/335/342×2/379）
            csv_path = os.path.join(store.run_dir, "ner_candidates.csv")
            self.assertTrue(os.path.isfile(csv_path))
            with open(csv_path, encoding="utf-8") as f:
                import csv as _csv

                rows = list(_csv.DictReader(f))
            self.assertEqual(len(rows), 5)
            self.assertEqual(rows[0]["chapter"], "0")
            self.assertEqual(rows[0]["reviewed"], "true")
            self.assertEqual(rows[0]["label"], "PERSON:FEMALE")
            # 本命令只寫手動白名單 + csv；不產 corrections（sidecar 亦不變）
            self.assertFalse(os.path.isfile(store.nlp_corrections_path))

    def test_fix_nlp_ner_extra_stored_in_entry_and_csv(self):
        """--extra 寫入 manual dict ner entry 與 ner_candidates.csv 的 extra 列（render-only）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            result = self._invoke(
                d,
                "--idx",
                "0/199/12",
                "--to",
                "羽根田",
                "--tag",
                "PERSON:MALE",
                "--extra",
                "full name",
            )
            self.assertEqual(result.exit_code, 0, result.output)
            manual = self._manual(store)
            by_key = {tuple(item["tokens"]): item for item in manual["ner"]}
            entry = by_key[("羽根", "田")]
            self.assertEqual(entry["extra"], "full name")
            # 不進 HanLP dict_tags（ner_dict_tags_for_hanlp 只取 tokens/tags）
            from trans_novel.nlp import ledger

            hanlp = ledger.ner_dict_tags_for_hanlp({"ner_dict_tags": manual["ner"]})
            self.assertNotIn("extra", hanlp)
            # csv 含 extra 列
            csv_path = os.path.join(store.run_dir, "ner_candidates.csv")
            with open(csv_path, encoding="utf-8") as f:
                import csv as _csv

                rows = list(_csv.DictReader(f))
            self.assertEqual(rows[0]["extra"], "full name")
            self.assertEqual(rows[0]["label"], "PERSON:MALE")

    def test_fix_nlp_ner_extra_default_empty(self):
        """無 --extra 時 entry 的 extra 為空字串（不省略 key）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            result = self._invoke(d, "--idx", "0/199/12", "--to", "羽根田", "--tag", "PERSON:FEMALE")
            self.assertEqual(result.exit_code, 0, result.output)
            manual = self._manual(store)
            entry = next(item for item in manual["ner"] if tuple(item["tokens"]) == ("羽根", "田"))
            self.assertEqual(entry.get("extra", "MISSING"), "")

    def test_fix_nlp_ner_extra_merge_updates_existing(self):
        """既有同 tokens+tags 條目重跑 fix-nlp --extra X → dict entry extra 更新為 X、CSV 行 extra=X（P1-1）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            self._invoke(d, "--idx", "0/199/12", "--to", "羽根田", "--tag", "PERSON:MALE", "--extra", "v1")
            result = self._invoke(d, "--idx", "0/199/12", "--to", "羽根田", "--tag", "PERSON:MALE", "--extra", "v2")
            self.assertEqual(result.exit_code, 0, result.output)
            manual = self._manual(store)
            entry = next(item for item in manual["ner"] if tuple(item["tokens"]) == ("羽根", "田"))
            self.assertEqual(entry["extra"], "v2")
            # CSV 必須與 dict 最終狀態一致
            csv_path = os.path.join(store.run_dir, "ner_candidates.csv")
            with open(csv_path, encoding="utf-8") as f:
                import csv as _csv

                rows = list(_csv.DictReader(f))
            self.assertEqual(rows[0]["extra"], "v2")

    def test_fix_nlp_ner_extra_merge_clear_with_empty(self):
        """既有條目重跑 fix-nlp --extra "" → extra 明確清空為空字串、CSV 行同步（P1-1）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            self._invoke(d, "--idx", "0/199/12", "--to", "羽根田", "--tag", "PERSON:MALE", "--extra", "v1")
            result = self._invoke(d, "--idx", "0/199/12", "--to", "羽根田", "--tag", "PERSON:MALE", "--extra", "")
            self.assertEqual(result.exit_code, 0, result.output)
            manual = self._manual(store)
            entry = next(item for item in manual["ner"] if tuple(item["tokens"]) == ("羽根", "田"))
            self.assertEqual(entry["extra"], "")
            csv_path = os.path.join(store.run_dir, "ner_candidates.csv")
            with open(csv_path, encoding="utf-8") as f:
                import csv as _csv

                rows = list(_csv.DictReader(f))
            self.assertEqual(rows[0]["extra"], "")

    def test_fix_nlp_ner_extra_merge_none_unchanged(self):
        """既有條目重跑 fix-nlp 不帶 --extra（None）→ extra 保持原值不變、CSV 行同步（P1-1）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            self._invoke(d, "--idx", "0/199/12", "--to", "羽根田", "--tag", "PERSON:MALE", "--extra", "v1")
            result = self._invoke(d, "--idx", "0/199/12", "--to", "羽根田", "--tag", "PERSON:MALE")
            self.assertEqual(result.exit_code, 0, result.output)
            manual = self._manual(store)
            entry = next(item for item in manual["ner"] if tuple(item["tokens"]) == ("羽根", "田"))
            self.assertEqual(entry["extra"], "v1")
            csv_path = os.path.join(store.run_dir, "ner_candidates.csv")
            with open(csv_path, encoding="utf-8") as f:
                import csv as _csv

                rows = list(_csv.DictReader(f))
            self.assertEqual(rows[0]["extra"], "v1")

    def test_fix_nlp_ner_free_label_body(self):
        """自由 label（BODY）寫入生效（_BMESO_TAG_RE 放寬）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            result = self._invoke(d, "--idx", "0/342/6", "--to", "羽根田", "--tag", "BODY")
            self.assertEqual(result.exit_code, 0, result.output)
            manual = self._manual(store)
            by_key = {tuple(item["tokens"]): item for item in manual["ner"]}
            self.assertEqual(by_key[("……羽根田",)]["tags"], ["S-BODY"])
            self.assertEqual(by_key[("……羽根田",)]["label"], "BODY")

    def test_fix_nlp_partial_epilogue_title_write(self):
        """エピローグ標題（join != source）：partial 錨定成功，entry 帶 surface_offset。

        ``--idx 1/7/2`` 錨 token ``\u3000与``（落在 ``与野莉々子`` 的 minimal
        covering window 內）；型態帶 surface_offset=1（render-only entry）。
        """
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_partial_store(d)
            result = self._invoke(
                d,
                "--idx",
                "1/7/2",
                "--to",
                "与野莉々子",
                "--tag",
                "PERSON:FEMALE",
                book="partialbook",
            )
            self.assertEqual(result.exit_code, 0, result.output)
            manual = self._manual(store)
            by_key = {tuple(item["tokens"]): item for item in manual["ner"]}
            self.assertEqual(
                set(by_key),
                {
                    ("\u3000与", "野莉々", "子ルー"),
                    ("与野莉々", "子"),
                },
            )
            entry = by_key[("\u3000与", "野莉々", "子ルー")]
            self.assertEqual(
                entry["tags"], ["B-PERSON:FEMALE", "M-PERSON:FEMALE", "E-PERSON:FEMALE"]
            )
            self.assertEqual(entry["surface"], "与野莉々子")
            self.assertEqual(entry["surface_offset"], 1)
            self.assertEqual(
                entry["occurrences"],
                [{"chapter": 1, "segment": 7, "occurrence": 1}],
            )
            # join==source 型態（与野莉々/子）不帶 surface_offset（既有 dict_tags 行為）
            full = by_key[("与野莉々", "子")]
            self.assertNotIn("surface_offset", full)
            self.assertEqual(
                full["occurrences"],
                [{"chapter": 1, "segment": 8, "occurrence": 1}],
            )

    def test_fix_nlp_partial_epilogue_other_name(self):
        """柊木静音 同理可錨定（--idx 1/6/2 或等效）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_partial_store(d)
            result = self._invoke(
                d,
                "--idx",
                "1/6/2",
                "--to",
                "柊木静音",
                "--tag",
                "PERSON:FEMALE",
                book="partialbook",
            )
            self.assertEqual(result.exit_code, 0, result.output)
            manual = self._manual(store)
            by_key = {tuple(item["tokens"]): item for item in manual["ner"]}
            entry = by_key[("\u3000柊", "木静", "音ルー")]
            self.assertEqual(entry["surface"], "柊木静音")
            self.assertEqual(entry["surface_offset"], 1)

    def test_fix_nlp_idx_format_error(self):
        """--idx 格式非法 → Exit 2。"""
        with tempfile.TemporaryDirectory() as d:
            _make_fix_nlp_store(d)
            result = self._invoke(d, "--idx", "0/199", "--to", "羽根田", "--tag", "PERSON")
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("--idx", result.output)

    def test_fix_nlp_no_sidecar(self):
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            os.remove(store.nlp_path(0))
            result = self._invoke(d, "--idx", "0/199/12", "--to", "羽根田", "--tag", "PERSON")
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("無 nlp sidecar", result.output)

    def test_fix_nlp_anchor_token_not_in_surface_window(self):
        """錨 token 不在 surface 的錯切窗口內 → Exit 2（錨未命中）。"""
        with tempfile.TemporaryDirectory() as d:
            _make_fix_nlp_store(d)
            result = self._invoke(d, "--idx", "0/199/2", "--to", "羽根田", "--tag", "PERSON")
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("錯切窗口", result.output)

    def test_fix_nlp_surface_not_in_anchor_segment(self):
        with tempfile.TemporaryDirectory() as d:
            _make_fix_nlp_store(d)
            result = self._invoke(d, "--idx", "0/400/0", "--to", "羽根田", "--tag", "PERSON")
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("錯切窗口", result.output)

    def test_fix_nlp_invalid_label(self):
        """--tag 含空格（非 [A-Za-z0-9_:]）→ Exit 2（label 非法）。"""
        with tempfile.TemporaryDirectory() as d:
            _make_fix_nlp_store(d)
            result = self._invoke(d, "--idx", "0/199/12", "--to", "羽根田", "--tag", "BAD TAG")
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("label", result.output)

    def test_fix_nlp_missing_idx(self):
        """缺 --idx → Exit 2。"""
        with tempfile.TemporaryDirectory() as d:
            _make_fix_nlp_store(d)
            result = self._invoke(d, "--to", "羽根田", "--tag", "PERSON")
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("--idx", result.output)

    def test_fix_nlp_list_new_removed(self):
        """已移除的 ``--list-new`` flag 由 Click 拒絕。"""
        with tempfile.TemporaryDirectory() as d:
            _make_fix_nlp_store(d)
            result = self._invoke(d, "--list-new")
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("No such option", result.output)

    def test_fix_nlp_conflict_keeps_existing(self):
        """同 tokens 不同 tags → 保留既有（人工白名單為最高權威）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            manual_path = os.path.join(store.run_dir, "nlp_dict.manual.json")
            from trans_novel.pipeline.runstore import write_json_atomic

            write_json_atomic(
                manual_path,
                {
                    "ner": [
                        {
                            "tokens": ["羽根", "田"],
                            "tags": ["B-LOCATION", "E-LOCATION"],
                            "surface": "羽根田",
                            "label": "LOCATION",
                            "occurrences": [{"chapter": 0, "segment": 199, "occurrence": 1}],
                        }
                    ],
                    "tok": [],
                    "pos": [],
                },
            )
            result = self._invoke(
                d, "--idx", "0/199/12", "--to", "羽根田", "--tag", "PERSON:FEMALE"
            )
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("conflict", result.output)
            manual = self._manual(store)
            by_key = {tuple(item["tokens"]): item for item in manual["ner"]}
            self.assertEqual(by_key[("羽根", "田")]["tags"], ["B-LOCATION", "E-LOCATION"])

    def test_fix_nlp_unchanged_merges_occurrences(self):
        """同 tokens 同 tags → unchanged 但合併新 occurrences（apply-nlp 全標）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            manual_path = os.path.join(store.run_dir, "nlp_dict.manual.json")
            from trans_novel.pipeline.runstore import write_json_atomic

            write_json_atomic(
                manual_path,
                {
                    "ner": [
                        {
                            "tokens": ["羽根", "田"],
                            "tags": ["B-PERSON:FEMALE", "E-PERSON:FEMALE"],
                            "surface": "羽根田",
                            "label": "PERSON:FEMALE",
                            "occurrences": [{"chapter": 0, "segment": 199, "occurrence": 1}],
                        }
                    ],
                    "tok": [],
                    "pos": [],
                },
            )
            result = self._invoke(
                d, "--idx", "0/199/12", "--to", "羽根田", "--tag", "PERSON:FEMALE"
            )
            self.assertEqual(result.exit_code, 0, result.output)
            manual = self._manual(store)
            entry = next(item for item in manual["ner"] if tuple(item["tokens"]) == ("羽根", "田"))
            self.assertEqual(
                entry["occurrences"],
                [
                    {"chapter": 0, "segment": 199, "occurrence": 1},
                    {"chapter": 0, "segment": 335, "occurrence": 1},
                ],
            )

    def test_fix_nlp_ja_tok_channel_removed(self):
        """ja tok 通道已移除（A2-4）→ Exit 2 明確報錯。"""
        with tempfile.TemporaryDirectory() as d:
            _make_fix_nlp_store(d)
            result = self._invoke(
                d, "--idx", "0/199/12", "--tok", "羽根田ゼミ", "--split", "羽根田,ゼミ"
            )
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("已移除", result.output)

    def test_fix_nlp_ja_pos_channel_removed(self):
        with tempfile.TemporaryDirectory() as d:
            _make_fix_nlp_store(d)
            result = self._invoke(d, "--idx", "0/199/12", "--pos", "羽根田", "--tag", "NN")
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("已移除", result.output)

    def test_fix_nlp_zh_tok_channel_works(self):
        """zh tok 通道保留（--idx 語法統一）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_zh_store(d)
            result = self._invoke(
                d,
                "--idx",
                "0/0/0",
                "--tok",
                "和服",
                "--split",
                "和,服",
                book="zhbook",
            )
            self.assertEqual(result.exit_code, 0, result.output)
            manual = self._manual(store)
            self.assertEqual(manual["tok"], [{"tokens": ["和服"], "split": ["和", "服"]}])

    def test_fix_nlp_zh_pos_channel_works(self):
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_zh_store(d)
            result = self._invoke(
                d,
                "--idx",
                "0/0/0",
                "--pos",
                "商品",
                "--tag",
                "NN",
                book="zhbook",
            )
            self.assertEqual(result.exit_code, 0, result.output)
            manual = self._manual(store)
            self.assertEqual(manual["pos"], [{"tokens": ["商品"], "tags": ["NN"]}])

    def test_fix_nlp_accepts_epub_path(self):
        """fix-nlp 接受 epub 源文件路徑（glob 展開形式）→ 解析到既有 state 目錄。

        2026-08-18 契約對齊：book 參數 = 源檔路徑（spec「書參數契約非資料夾」，
        與 prepare-nlp 相同）——``_runstore_for`` 從 epub metadata title →
        slugify 推 state 目錄。
        """
        from tests.sample_data import write_sample_epub

        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d, book="サンプル小説")
            epub = os.path.join(d, "ID119844961.epub")
            write_sample_epub(epub)
            result = self._invoke(
                d,
                "--idx",
                "0/199/12",
                "--to",
                "羽根田",
                "--tag",
                "PERSON:FEMALE",
                book=epub,
            )
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertNotIn("尚無進度", result.output)
            manual = self._manual(store)
            self.assertTrue(any(item.get("surface") == "羽根田" for item in manual["ner"]))
            self.assertTrue(
                os.path.isfile(os.path.join(store.run_dir, "ner_candidates.csv"))
            )

    def test_fix_nlp_directory_name_rejected(self):
        """目錄名契約已移除（spec「書參數契約非資料夾」）：book = state 目錄路徑 → 输入文件不存在。"""
        with tempfile.TemporaryDirectory() as d:
            _make_fix_nlp_store(d)
            result = self._invoke(
                d,
                "--idx",
                "0/199/12",
                "--to",
                "羽根田",
                "--tag",
                "PERSON:FEMALE",
                book=os.path.join(d, "state", "book"),
            )
            self.assertEqual(result.exit_code, 1, result.output)
            self.assertIn("输入文件不存在", result.output)

    def test_fix_nlp_missing_epub_still_no_progress(self):
        """不存在的 epub 路徑 → 输入文件不存在（Exit 1，與 prepare-nlp 同契約）。"""
        with tempfile.TemporaryDirectory() as d:
            _make_fix_nlp_store(d)
            result = self._invoke(
                d,
                "--idx",
                "0/199/12",
                "--to",
                "羽根田",
                "--tag",
                "PERSON",
                book=os.path.join(d, "missing.epub"),
            )
            self.assertEqual(result.exit_code, 1, result.output)
            self.assertIn("输入文件不存在", result.output)

    def test_fix_nlp_dot_dot_rejected(self):
        """P2-1：``..`` 非檔案（路徑逃逸形式）→ 输入文件不存在（Exit 1）。"""
        with tempfile.TemporaryDirectory() as d:
            _make_fix_nlp_store(d)
            result = self._invoke(
                d,
                "--idx",
                "0/199/12",
                "--to",
                "羽根田",
                "--tag",
                "PERSON",
                book="..",
            )
            self.assertEqual(result.exit_code, 1, result.output)
            self.assertIn("输入文件不存在", result.output)

    def test_fix_nlp_markup_term_not_interpreted(self):
        """P2-2：--to 含 Rich markup → 原樣輸出（Text() 關閉解讀）。"""
        with tempfile.TemporaryDirectory() as d:
            _make_fix_nlp_store(d)
            result = self._invoke(
                d, "--idx", "0/400/0", "--to", "[bold]INJECTED[/]", "--tag", "PERSON"
            )
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("[bold]INJECTED[/]", result.output)

    def test_fix_nlp_malformed_manual_rejected(self):
        """P1-b：manual 檔含畸形 item（[{}]）→ fix-nlp 明確報錯 Exit(1)。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            manual_path = os.path.join(store.run_dir, "nlp_dict.manual.json")
            from trans_novel.pipeline.runstore import write_json_atomic

            write_json_atomic(manual_path, {"ner": [{}], "tok": [], "pos": []})
            result = self._invoke(d, "--idx", "0/199/12", "--to", "羽根田", "--tag", "PERSON")
            self.assertEqual(result.exit_code, 1, result.output)
            self.assertIn("错误", result.output)


class TestLexiconCommand(unittest.TestCase):
    """lexicon（2026-08-17 新命令）：全書 lexical_evidence 四組檢視（new/reviewed）。

    承接 fix-nlp --list-new 職責（主上裁示 C）：``--side new`` 輸出 console
    + ner_candidates.csv（reviewed=false）；``--side reviewed`` 輸出已審核側。
    reviewed 判定 = manual dict ner surface（reviewed SSOT = manual dict
    occurrences，consumer 讀取時比對，不寫回 nlp.json）。
    """

    def _invoke(self, d: str, *args: str, book: str = "book"):
        cfg = Config.from_dict(
            {
                "paths": {"state_dir": os.path.join(d, "state")},
                "llm": {"provider": "fake"},
            }
        )
        with patch("trans_novel.cli._load_config", return_value=cfg):
            return CliRunner().invoke(app, ["lexicon", _book_arg(d, book), *args])

    def _fix(self, d: str, *args: str, book: str = "book"):
        """先跑 fix-nlp 寫入 reviewed manual dict。"""
        cfg = Config.from_dict(
            {
                "paths": {"state_dir": os.path.join(d, "state")},
                "llm": {"provider": "fake"},
            }
        )
        with patch("trans_novel.cli._load_config", return_value=cfg):
            return CliRunner().invoke(app, ["fix-nlp", _book_arg(d, book), *args])

    def _csv_rows(self, store):
        import csv as _csv

        with open(os.path.join(store.run_dir, "ner_candidates.csv"), encoding="utf-8") as f:
            return list(_csv.DictReader(f))

    def test_side_new_accepts_epub_path(self):
        """lexicon 接受 epub 源文件路徑（glob 展開形式）→ 解析到既有 state 目錄。

        2026-08-18 契約對齊：book 參數 = 源檔路徑（spec「書參數契約非資料夾」，
        與 fix-nlp / prepare-nlp 相同）——``_runstore_for`` 從 epub metadata
        title → slugify 推 state 目錄。
        """
        from tests.sample_data import write_sample_epub

        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d, book="サンプル小説")
            epub = os.path.join(d, "ID119844961.epub")
            write_sample_epub(epub)
            result = self._invoke(d, "--side", "new", book=epub)
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertNotIn("尚無進度", result.output)
            self.assertIn("羽根田", result.output)
            self.assertTrue(os.path.isfile(os.path.join(store.run_dir, "ner_candidates.csv")))

    def test_side_new_directory_name_rejected(self):
        """目錄名契約已移除（spec「書參數契約非資料夾」）：book = state 目錄路徑 → 输入文件不存在。"""
        with tempfile.TemporaryDirectory() as d:
            _make_fix_nlp_store(d)
            result = self._invoke(d, "--side", "new", book=os.path.join(d, "state", "book"))
            self.assertEqual(result.exit_code, 1, result.output)
            self.assertIn("输入文件不存在", result.output)

    def test_side_new_missing_epub_still_no_progress(self):
        """不存在的 epub 路徑 → 输入文件不存在（Exit 1，與 prepare-nlp 同契約）。"""
        with tempfile.TemporaryDirectory() as d:
            _make_fix_nlp_store(d)
            result = self._invoke(d, "--side", "new", book=os.path.join(d, "missing.epub"))
            self.assertEqual(result.exit_code, 1, result.output)
            self.assertIn("输入文件不存在", result.output)

    def test_side_new_writes_csv(self):
        """--side new：entities/nouns new 待辦清單 + ner_candidates.csv（reviewed=false）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            result = self._invoke(d, "--side", "new")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("new 待辦", result.output)
            self.assertTrue(os.path.isfile(os.path.join(store.run_dir, "ner_candidates.csv")))
            rows = self._csv_rows(store)
            self.assertTrue(rows)
            self.assertTrue(all(row["reviewed"] == "false" for row in rows))
            self.assertTrue(any(row["surface"] == "羽根田" for row in rows))

    def test_side_new_reviewed_excluded(self):
        """--side new：已 fix 的 surface 不列（reviewed = csv reviewed SSOT）。

        08-18-csv-glossary-ner 更新：csv 是 reviewed SSOT（glossary 管線讀取
        源）——fix 後跑 --side new 不得把已 fix surface 當 noreview 待辦列出
        （reviewed=False 行不得出現），但 reviewed=true 行保留（merge helper
        防覆寫，lexicon --side reviewed / extractor 仍消費）。
        """
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            self._fix(d, "--idx", "0/199/12", "--to", "羽根田", "--tag", "PERSON:FEMALE")
            result = self._invoke(d, "--side", "new")
            self.assertEqual(result.exit_code, 0, result.output)
            rows = self._csv_rows(store)
            # 已 fix surface 不再以 noreview 待辦出現
            self.assertFalse(
                any(row["surface"] == "羽根田" and row["reviewed"] == "false" for row in rows)
            )
            # reviewed=true 行保留（csv = reviewed SSOT 不變式）
            self.assertTrue(
                any(row["surface"] == "羽根田" and row["reviewed"] == "true" for row in rows)
            )

    def test_side_reviewed_lists_fixed(self):
        """--side reviewed：已 fix 的 surface 列出（manual dict surface 命中）。"""
        with tempfile.TemporaryDirectory() as d:
            _make_fix_nlp_store(d)
            self._fix(d, "--idx", "0/199/12", "--to", "羽根田", "--tag", "PERSON:FEMALE")
            result = self._invoke(d, "--side", "reviewed")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("羽根田", result.output)
            self.assertIn("/ PERSON", result.output)

    def test_side_reviewed_after_two_surface_fixes_keeps_both(self):
        """多面修正不互相覆蓋：fix 羽根田 後 fix 秀一 → csv 保留兩面 reviewed 行。

        08-18-csv-glossary-ner regression：fix-nlp 的 csv_rows 每 run 從空開始
        + ``_write_ner_candidates_csv`` 整檔覆寫 → 第二次 fix 把第一面 csv 行
        清掉 → lexicon --side reviewed（csv 源）只看到秀一、羽根田消失（與
        manual dict 不一致）。修法：fix-nlp 寫 csv 前合併既有行（保留其他
        surface 的 reviewed 行，只取代當前 surface 行）。
        """
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            self._fix(d, "--idx", "0/199/12", "--to", "羽根田", "--tag", "PERSON:FEMALE")
            fix2 = self._fix(d, "--idx", "0/400/0", "--to", "秀一", "--tag", "PERSON:MALE")
            self.assertEqual(fix2.exit_code, 0, fix2.output)
            rows = self._csv_rows(store)
            surfaces = sorted({row["surface"] for row in rows})
            self.assertEqual(surfaces, ["秀一", "羽根田"])
            self.assertTrue(all(row["reviewed"] == "true" for row in rows))
            result = self._invoke(d, "--side", "reviewed")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("羽根田", result.output)

    def test_side_new_preserves_existing_reviewed_rows(self):
        """lexicon --side new 不覆蓋既有 reviewed 行：fix 後跑 --side new → csv 仍含 reviewed 行。

        08-18-csv-glossary-ner regression：``_lexicon_impl --side new`` 只寫
        noreview 行整檔覆寫 → reviewed 行被清 → 後續 ``lexicon --side reviewed``
        （csv 源）看不到已 fix surface。修法：--side new 寫 csv 前合併既有
        reviewed 行（保留，只加新 noreview 行）。
        """
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            self._fix(d, "--idx", "0/199/12", "--to", "羽根田", "--tag", "PERSON:FEMALE")
            result_new = self._invoke(d, "--side", "new")
            self.assertEqual(result_new.exit_code, 0, result_new.output)
            rows = self._csv_rows(store)
            self.assertTrue(any(row["surface"] == "羽根田" and row["reviewed"] == "true" for row in rows))
            result = self._invoke(d, "--side", "reviewed")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("羽根田", result.output)

    def test_side_required(self):
        """--side 必填：缺省 → typer Exit 2。"""
        with tempfile.TemporaryDirectory() as d:
            _make_fix_nlp_store(d)
            result = self._invoke(d)
            self.assertEqual(result.exit_code, 2, result.output)

    def test_side_invalid_value(self):
        """--side 非法值 → Exit 2。"""
        with tempfile.TemporaryDirectory() as d:
            _make_fix_nlp_store(d)
            result = self._invoke(d, "--side", "noreview")
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("--side 須為 new 或 reviewed", result.output)

    def test_kind_invalid_value(self):
        """--kind 非法值 → Exit 2。"""
        with tempfile.TemporaryDirectory() as d:
            _make_fix_nlp_store(d)
            result = self._invoke(d, "--side", "new", "--kind", "bogus")
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("--kind 須為 nouns / entities / all", result.output)

    def test_no_manual_dict_reviewed_empty_new_all(self):
        """無 manual dict：reviewed 側空、new 側全列。"""
        with tempfile.TemporaryDirectory() as d:
            _make_fix_nlp_store(d)
            result = self._invoke(d, "--side", "reviewed")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("沒有 reviewed surface", result.output)
            self.assertNotIn("羽根田", result.output)
            result = self._invoke(d, "--side", "new")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("羽根田", result.output)

    def test_kind_filter(self):
        """--kind nouns|entities 過濾正確。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            # 擴充 lexical_evidence：entities 秀一 + nouns おっぱい（distinct surfaces）
            sidecar = store.load_nlp_chapter(0)
            assert sidecar is not None
            sidecar["lexical_evidence"] = {
                "entities": [
                    {"surface": "羽根田", "label": "PERSON", "occurrence_count": 4},
                    {"surface": "秀一", "label": "PERSON", "occurrence_count": 1},
                ],
                "nouns": [
                    {"surface": "羽根田", "occurrence_count": 4},
                    {"surface": "おっぱい", "occurrence_count": 2},
                ],
            }
            store.save_nlp_chapter(0, sidecar)
            result = self._invoke(d, "--side", "new", "--kind", "entities")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("羽根田", result.output)
            self.assertIn("秀一", result.output)
            self.assertNotIn("おっぱい", result.output)
            result = self._invoke(d, "--side", "new", "--kind", "nouns")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("羽根田", result.output)
            self.assertIn("おっぱい", result.output)
            self.assertNotIn("秀一", result.output)

    def test_no_sidecar(self):
        """無 sidecar 章：new 側無資料明確提示。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            os.remove(store.nlp_path(0))
            result = self._invoke(d, "--side", "new")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("沒有 new 待辦", result.output)


class TestApplyNlpCommand(unittest.TestCase):
    """apply-nlp（A2 新命令）：REVIEWED NER → source string replace 渲染。

    主上裁示 2026-08-16：tokens-join length 定位（D2）、完整 free label
    （D3）、occurrence = 全書錯切出現（D4）、abs_off 降序逆向組裝（D5）、
    source 不被覆寫、Segment round-trip 保留 source_annotated。
    """

    def _invoke(self, d: str, *args: str, book: str = "book"):
        cfg = Config.from_dict(
            {
                "paths": {"state_dir": os.path.join(d, "state")},
                "llm": {"provider": "fake"},
            }
        )
        with patch("trans_novel.cli._load_config", return_value=cfg):
            return CliRunner().invoke(app, ["apply-nlp", _book_arg(d, book), *args])

    def _fix(self, d: str, *args: str, book: str = "book"):
        """先跑 fix-nlp 寫入 reviewed manual dict。"""
        cfg = Config.from_dict(
            {
                "paths": {"state_dir": os.path.join(d, "state")},
                "llm": {"provider": "fake"},
            }
        )
        with patch("trans_novel.cli._load_config", return_value=cfg):
            return CliRunner().invoke(app, ["fix-nlp", _book_arg(d, book), *args])

    def test_apply_nlp_renders_full_free_label(self):
        """fix-nlp → apply-nlp：型態 1-4 全產出 <PERSON:FEMALE>羽根田</PERSON:FEMALE>。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            fix = self._fix(d, "--idx", "0/199/12", "--to", "羽根田", "--tag", "PERSON:FEMALE")
            self.assertEqual(fix.exit_code, 0, fix.output)
            result = self._invoke(d)
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("apply-nlp 完成", result.output)
            chapter = store.load_chapter(0)
            seg199 = next(s for s in chapter.segments if s.index == 199)
            self.assertEqual(
                seg199.source_annotated,
                "……俺は今までの学生生活で、<X-NER type=\"PERSON:FEMALE\">羽根田</X-NER>先生のことを"
                "恋愛対象として見たことは一度としてなかった。",
            )
            # 完整 free label（非主 label PERSON）
            self.assertIn('<X-NER type="PERSON:FEMALE">', seg199.source_annotated)
            # 型態 3/4 同段兩 NER（seg342）
            seg342 = next(s for s in chapter.segments if s.index == 342)
            self.assertEqual(
                seg342.source_annotated,
                "「はあ、はあ、はあ……<X-NER type=\"PERSON:FEMALE\">羽根田</X-NER>先生……"
                "<X-NER type=\"PERSON:FEMALE\">羽根田</X-NER>先生……」",
            )
            # 非實體文字原樣（seg400 秀一）
            seg400 = next(s for s in chapter.segments if s.index == 400)
            self.assertIsNone(seg400.source_annotated)
            # source 不被覆寫
            self.assertEqual(
                seg199.source,
                "……俺は今までの学生生活で、羽根田先生のことを恋愛対象として見たことは一度としてなかった。",
            )

    def test_apply_nlp_renders_extra_and_escaping(self):
        """fix-nlp --extra → apply-nlp：<X-NER type=... attr=...> 且 XML 特殊字元轉義。

        extra 含雙引號 + ``&``：quoteattr 先轉 ``&``→``&amp;``，再因含 ``"``
        改以單引號包裹（``"`` 保留不轉 ``&quot;``）→ ``attr='a"b&amp;c'``。
        """
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            fix = self._fix(
                d,
                "--idx",
                "0/199/12",
                "--to",
                "羽根田",
                "--tag",
                "PERSON:MALE",
                "--extra",
                'a"b&c',
            )
            self.assertEqual(fix.exit_code, 0, fix.output)
            result = self._invoke(d)
            self.assertEqual(result.exit_code, 0, result.output)
            chapter = store.load_chapter(0)
            seg199 = next(s for s in chapter.segments if s.index == 199)
            self.assertIn(
                '<X-NER type="PERSON:MALE" attr=\'a"b&amp;c\'>羽根田</X-NER>',
                seg199.source_annotated,
            )
            self.assertIn("</X-NER>", seg199.source_annotated)

    def test_apply_nlp_no_extra_omits_attr(self):
        """無 extra → 省略 attr 屬性（<X-NER type="...">TERM</X-NER>）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            self._fix(d, "--idx", "0/199/12", "--to", "羽根田", "--tag", "PERSON:MALE")
            result = self._invoke(d)
            self.assertEqual(result.exit_code, 0, result.output)
            chapter = store.load_chapter(0)
            seg199 = next(s for s in chapter.segments if s.index == 199)
            self.assertIn('<X-NER type="PERSON:MALE">羽根田</X-NER>', seg199.source_annotated)
            self.assertNotIn("attr=", seg199.source_annotated)

    def test_apply_nlp_partial_epilogue_render(self):
        """fix-nlp partial → apply-nlp：エピローグ標題 source_annotated 精確渲染。

        ``source_annotated`` 含 ``<PERSON:FEMALE>与野莉々子</PERSON:FEMALE>``
        （只包 surface，不包 ``\u3000`` / ``ルー``）；``source`` 未被覆寫。
        """
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_partial_store(d)
            fix = self._fix(
                d,
                "--idx",
                "1/7/2",
                "--to",
                "与野莉々子",
                "--tag",
                "PERSON:FEMALE",
                book="partialbook",
            )
            self.assertEqual(fix.exit_code, 0, fix.output)
            result = self._invoke(d, book="partialbook")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("apply-nlp 完成", result.output)
            chapter = store.load_chapter(1)
            seg7 = next(s for s in chapter.segments if s.index == 7)
            self.assertEqual(
                seg7.source_annotated,
                "【エピローグ\u3000<X-NER type=\"PERSON:FEMALE\">与野莉々子</X-NER>ルート】",
            )
            # source 未被覆寫（原樣保留錯切前的完整標題）
            self.assertEqual(seg7.source, "【エピローグ\u3000与野莉々子ルート】")
            # join==source 型態（seg8 与野莉々子）也渲染
            seg8 = next(s for s in chapter.segments if s.index == 8)
            self.assertEqual(
                seg8.source_annotated,
                "<X-NER type=\"PERSON:FEMALE\">与野莉々子</X-NER>は微笑んだ。",
            )

    def test_apply_nlp_offset0_partial_render(self):
        """offset=0 真 partial（錯切段 surface 從窗口首 token 開頭）→ render-only。

        fix-nlp 寫 surface_offset=0（is_partial=True 判準，非 offset>0）→
        apply-nlp 直接對 source 找 occurrence 渲染 ``<PERSON>foobar</PERSON>``。
        """
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_offset0_partial_store(d)
            fix = self._fix(
                d,
                "--idx",
                "2/0/0",
                "--to",
                "foobar",
                "--tag",
                "PERSON",
                book="offset0book",
            )
            self.assertEqual(fix.exit_code, 0, fix.output)
            manual_path = os.path.join(store.run_dir, "nlp_dict.manual.json")
            with open(manual_path, encoding="utf-8") as f:
                manual = json.load(f)
            by_key = {tuple(item["tokens"]): item for item in manual["ner"]}
            entry = by_key[("foo", "bar")]
            self.assertEqual(entry["surface_offset"], 0)
            result = self._invoke(d, book="offset0book")
            self.assertEqual(result.exit_code, 0, result.output)
            chapter = store.load_chapter(2)
            seg0 = next(s for s in chapter.segments if s.index == 0)
            self.assertEqual(seg0.source_annotated, "<X-NER type=\"PERSON\">foobar</X-NER>X")
            self.assertEqual(seg0.source, "foobarX")

    def test_apply_nlp_offset0_partial_collision_upgrade(self):
        """既有無 offset 完整項遇 offset=0 partial 同鍵碰撞 → 升級補 surface_offset。

        模擬歷史遺留：manual dict 已有無 offset 完整項（join==source 段寫入、
        錯切段尚未存在）。後續錯切段出現 → fix-nlp 掃全書 → 同 (tokens,
        offset=0) key 碰撞。碰撞時須升級 prior 補 surface_offset=0
        （render-only），partial 才正確渲染；不升級則 partial 進 dict_tags
        且渲染 join!=source 跳過（復審 2026-08-16）。
        """
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_offset0_partial_store(d)
            # 預寫歷史遺留：無 surface_offset 完整項（occurrences 只含 seg1）
            manual_path = os.path.join(store.run_dir, "nlp_dict.manual.json")
            ledger.write_manual_dicts(
                manual_path,
                {
                    "ner": [
                        {
                            "tokens": ["foo", "bar"],
                            "tags": ["B-PERSON", "E-PERSON"],
                            "surface": "foobar",
                            "label": "PERSON",
                            "occurrences": [{"chapter": 2, "segment": 1, "occurrence": 1}],
                        }
                    ],
                    "tok": [],
                    "pos": [],
                },
            )
            # fix 錯切段（seg0 join != source）→ 同鍵碰撞 → 升級補 surface_offset=0
            fix = self._fix(
                d, "--idx", "2/0/0", "--to", "foobar", "--tag", "PERSON", book="offset0book"
            )
            self.assertEqual(fix.exit_code, 0, fix.output)
            with open(manual_path, encoding="utf-8") as f:
                manual = json.load(f)
            by_key = {tuple(item["tokens"]): item for item in manual["ner"]}
            entry = by_key[("foo", "bar")]
            self.assertEqual(entry["surface_offset"], 0)
            # occurrences 合併（seg0 partial + seg1 完整）
            self.assertEqual(
                entry["occurrences"],
                [
                    {"chapter": 2, "segment": 0, "occurrence": 1},
                    {"chapter": 2, "segment": 1, "occurrence": 1},
                ],
            )
            # apply-nlp：兩段都渲染（partial 走 source.find、完整段照常）
            result = self._invoke(d, book="offset0book")
            self.assertEqual(result.exit_code, 0, result.output)
            chapter = store.load_chapter(2)
            seg0 = next(s for s in chapter.segments if s.index == 0)
            self.assertEqual(seg0.source_annotated, "<X-NER type=\"PERSON\">foobar</X-NER>X")
            seg1 = next(s for s in chapter.segments if s.index == 1)
            self.assertEqual(seg1.source_annotated, "<X-NER type=\"PERSON\">foobar</X-NER>")

    def test_apply_nlp_full_rewrite_clears_stale_annotations(self):
        """apply-nlp 全面重写：删除某 NER 條目後重跑 → 原命中段 source_annotated 清空為 None、source 不變（Q1）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            self._fix(d, "--idx", "0/199/12", "--to", "羽根田", "--tag", "PERSON:FEMALE")
            result = self._invoke(d)
            self.assertEqual(result.exit_code, 0, result.output)
            chapter = store.load_chapter(0)
            seg199 = next(s for s in chapter.segments if s.index == 199)
            self.assertIsNotNone(seg199.source_annotated)
            # 模擬主上移除影響 seg199 的 NER 條目（保留其餘條目）
            manual_path = os.path.join(store.run_dir, "nlp_dict.manual.json")
            manual = ledger.load_manual_dicts(manual_path)
            manual["ner"] = [
                item for item in manual["ner"] if tuple(item.get("tokens") or []) != ("羽根", "田")
            ]
            ledger.write_manual_dicts(manual_path, manual)
            # 重跑 apply-nlp → 全面重写，seg199 不再命中 → 清空
            result2 = self._invoke(d)
            self.assertEqual(result2.exit_code, 0, result2.output)
            chapter2 = store.load_chapter(0)
            seg199b = next(s for s in chapter2.segments if s.index == 199)
            self.assertIsNone(seg199b.source_annotated)
            # source 不被覆寫
            self.assertEqual(
                seg199b.source,
                "……俺は今までの学生生活で、羽根田先生のことを恋愛対象として見たことは一度としてなかった。",
            )

    def test_apply_nlp_chapter_scope(self):
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            self._fix(d, "--idx", "0/199/12", "--to", "羽根田", "--tag", "PERSON")
            result = self._invoke(d, "--chapter", "0")
            self.assertEqual(result.exit_code, 0, result.output)
            chapter = store.load_chapter(0)
            rendered = [s for s in chapter.segments if s.source_annotated]
            self.assertTrue(rendered)

    def test_apply_nlp_invalid_chapter(self):
        with tempfile.TemporaryDirectory() as d:
            _make_fix_nlp_store(d)
            self._fix(d, "--idx", "0/199/12", "--to", "羽根田", "--tag", "PERSON")
            result = self._invoke(d, "--chapter", "9")
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("章节编号", result.output)

    def test_apply_nlp_no_entries(self):
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            result = self._invoke(d)
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("無 reviewed NER", result.output)
            chapter = store.load_chapter(0)
            self.assertTrue(all(s.source_annotated is None for s in chapter.segments))

    def test_apply_nlp_occurrence_shortage_skips(self):
        """同段不足 occurrence 序號 → 跳過該 occurrence（不靜默錯標）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            manual_path = os.path.join(store.run_dir, "nlp_dict.manual.json")
            from trans_novel.pipeline.runstore import write_json_atomic

            write_json_atomic(
                manual_path,
                {
                    "ner": [
                        {
                            "tokens": ["羽根", "田"],
                            "tags": ["B-PERSON", "E-PERSON"],
                            "surface": "羽根田",
                            "label": "PERSON",
                            # seg199 只有 1 次出現；occurrence=5 不足 → 跳過
                            "occurrences": [{"chapter": 0, "segment": 199, "occurrence": 5}],
                        }
                    ],
                    "tok": [],
                    "pos": [],
                },
            )
            result = self._invoke(d)
            self.assertEqual(result.exit_code, 0, result.output)
            chapter = store.load_chapter(0)
            self.assertTrue(all(s.source_annotated is None for s in chapter.segments))

    def test_apply_nlp_segment_roundtrip(self):
        """save_chapter → load_chapter 保留 source_annotated（真書 round-trip 實錘）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            self._fix(d, "--idx", "0/199/12", "--to", "羽根田", "--tag", "PERSON")
            self._invoke(d)
            chapter = store.load_chapter(0)
            seg199 = next(s for s in chapter.segments if s.index == 199)
            self.assertIn('<X-NER type="PERSON">羽根田</X-NER>', seg199.source_annotated or "")
            # 二次載入仍保留
            chapter2 = store.load_chapter(0)
            self.assertEqual(
                next(s for s in chapter2.segments if s.index == 199).source_annotated,
                seg199.source_annotated,
            )

    def test_apply_nlp_multi_ner_reverse_assembly(self):
        """同段多 NER（ch10 seg56 實錘）：兩條目同段 → 逆向組裝不偏移。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            manual_path = os.path.join(store.run_dir, "nlp_dict.manual.json")
            from trans_novel.pipeline.runstore import write_json_atomic

            write_json_atomic(
                manual_path,
                {
                    "ner": [
                        {
                            "tokens": ["……羽根田"],
                            "tags": ["S-PERSON:FEMALE"],
                            "surface": "羽根田",
                            "label": "PERSON:FEMALE",
                            "occurrences": [{"chapter": 0, "segment": 342, "occurrence": 1}],
                        },
                        {
                            "tokens": ["羽根", "田先生……"],
                            "tags": ["B-BODY", "E-BODY"],
                            "surface": "羽根田",
                            "label": "BODY",
                            "occurrences": [{"chapter": 0, "segment": 342, "occurrence": 2}],
                        },
                    ],
                    "tok": [],
                    "pos": [],
                },
            )
            result = self._invoke(d)
            self.assertEqual(result.exit_code, 0, result.output)
            chapter = store.load_chapter(0)
            seg342 = next(s for s in chapter.segments if s.index == 342)
            self.assertEqual(
                seg342.source_annotated,
                "「はあ、はあ、はあ……<X-NER type=\"PERSON:FEMALE\">羽根田</X-NER>先生……"
                "<X-NER type=\"BODY\">羽根田</X-NER>先生……」",
            )

    def test_apply_nlp_missing_sidecar_skips(self):
        """occurrence 章無 sidecar → 跳過（不渲染）。"""
        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d)
            manual_path = os.path.join(store.run_dir, "nlp_dict.manual.json")
            from trans_novel.pipeline.runstore import write_json_atomic

            write_json_atomic(
                manual_path,
                {
                    "ner": [
                        {
                            "tokens": ["羽根", "田"],
                            "tags": ["B-PERSON", "E-PERSON"],
                            "surface": "羽根田",
                            "label": "PERSON",
                            "occurrences": [{"chapter": 0, "segment": 199, "occurrence": 1}],
                        }
                    ],
                    "tok": [],
                    "pos": [],
                },
            )
            os.remove(store.nlp_path(0))
            result = self._invoke(d)
            self.assertEqual(result.exit_code, 0, result.output)
            chapter = store.load_chapter(0)
            self.assertTrue(all(s.source_annotated is None for s in chapter.segments))

    def test_apply_nlp_accepts_epub_path(self):
        """apply-nlp 接受 epub 源文件路徑（glob 展開形式）→ 解析到既有 state 目錄。

        2026-08-18 契約對齊：book 參數 = 源檔路徑（spec「書參數契約非資料夾」，
        與 lexicon/fix-nlp 相同）——``_runstore_for`` 從 epub metadata title
        → slugify 推 state 目錄。
        """
        from tests.sample_data import write_sample_epub

        with tempfile.TemporaryDirectory() as d:
            store = _make_fix_nlp_store(d, book="サンプル小説")
            epub = os.path.join(d, "ID119844961.epub")
            write_sample_epub(epub)
            fix = self._fix(
                d,
                "--idx",
                "0/199/12",
                "--to",
                "羽根田",
                "--tag",
                "PERSON:FEMALE",
                book=epub,
            )
            self.assertEqual(fix.exit_code, 0, fix.output)
            result = self._invoke(d, book=epub)
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertNotIn("尚無進度", result.output)
            self.assertIn("apply-nlp 完成", result.output)
            chapter = store.load_chapter(0)
            seg199 = next(s for s in chapter.segments if s.index == 199)
            self.assertIn('<X-NER type="PERSON:FEMALE">羽根田</X-NER>', seg199.source_annotated)

    def test_apply_nlp_missing_epub_still_no_progress(self):
        """不存在的 epub 路徑 → 输入文件不存在（Exit 1，與 prepare-nlp 同契約）。"""
        with tempfile.TemporaryDirectory() as d:
            _make_fix_nlp_store(d)
            result = self._invoke(d, book=os.path.join(d, "missing.epub"))
            self.assertEqual(result.exit_code, 1, result.output)
            self.assertIn("输入文件不存在", result.output)

    def test_prepare_nlp_apply_incremental_only_affected(self):
        """A2 --apply：surface 未命中 → orchestrator 回傳空 affected → 不重標（CLI 印未命中）。"""
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})
        calls = {"count": 0}

        class FakeOrchestrator:
            def __init__(self, config):
                self.config = config
                self.client = None

            def apply_nlp_annotate(self, store, *, progress=None):
                calls["count"] += 1
                return {"affected": [], "surfaces": {"羽根田"}}

        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = _make_nlp_store(d)
            # manual dict：surface 羽根田 命中章 0（彼女は微笑んだ。…不含；改寫章含）
            manual_path = os.path.join(store.run_dir, "nlp_dict.manual.json")
            from trans_novel.pipeline.runstore import write_json_atomic

            write_json_atomic(
                manual_path,
                {
                    "ner": [
                        {
                            "tokens": ["羽根", "田"],
                            "tags": ["B-PERSON", "E-PERSON"],
                            "surface": "羽根田",
                            "label": "PERSON",
                            "occurrences": [{"chapter": 0, "segment": 0, "occurrence": 1}],
                        }
                    ],
                    "tok": [],
                    "pos": [],
                },
            )
            # orchestrator 判定未命中 → affected 空 → CLI 印「未命中任何章節」
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.pipeline.orchestrator.Orchestrator", FakeOrchestrator),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                result = CliRunner().invoke(app, ["prepare-nlp", src, "--apply"])

            self.assertEqual(result.exit_code, 0, result.output)
            self.assertEqual(calls["count"], 1)
            self.assertIn("未命中任何章節", result.output)
            self.assertNotIn("增量重標", result.output)

    def test_prepare_nlp_apply_hits_affected_chapter(self):
        """A2 --apply：surface 命中章 → orchestrator 回傳 affected → CLI 印命中 N 章。"""
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})
        calls = {"count": 0}

        class FakeOrchestrator:
            def __init__(self, config):
                self.config = config
                self.client = None

            def apply_nlp_annotate(self, store, *, progress=None):
                calls["count"] += 1
                return {"affected": [0], "surfaces": {"ペニス"}}

        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = _make_nlp_store(d)
            manual_path = os.path.join(store.run_dir, "nlp_dict.manual.json")
            from trans_novel.pipeline.runstore import write_json_atomic

            write_json_atomic(
                manual_path,
                {
                    "ner": [
                        {
                            "tokens": ["ペニス"],
                            "tags": ["S-BODY"],
                            "surface": "ペニス",
                            "label": "BODY",
                            "occurrences": [{"chapter": 0, "segment": 1, "occurrence": 1}],
                        }
                    ],
                    "tok": [],
                    "pos": [],
                },
            )
            # orchestrator 判定命中章 0 → CLI 印「命中 1 章」「增量重標」
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.pipeline.orchestrator.Orchestrator", FakeOrchestrator),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                result = CliRunner().invoke(app, ["prepare-nlp", src, "--apply"])

            self.assertEqual(result.exit_code, 0, result.output)
            self.assertEqual(calls["count"], 1)
            self.assertIn("命中 1 章", result.output)
            self.assertIn("增量重標", result.output)

    def test_prepare_nlp_apply_no_manual_dict(self):
        """A2 --apply：manual dict 無 ner 條目 → orchestrator 回傳空 surfaces → 無需 apply。"""
        cfg = Config.from_dict({"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}})
        called = {"n": 0}

        class FakeOrchestrator:
            def __init__(self, config):
                self.config = config
                self.client = None

            def apply_nlp_annotate(self, store, *, progress=None):
                called["n"] += 1
                return {"affected": [], "surfaces": set()}

        with tempfile.TemporaryDirectory() as d:
            src = _write_txt(d)
            store = _make_nlp_store(d)
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.pipeline.orchestrator.Orchestrator", FakeOrchestrator),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                result = CliRunner().invoke(app, ["prepare-nlp", src, "--apply"])

            self.assertEqual(result.exit_code, 0, result.output)
            self.assertEqual(called["n"], 1)
            self.assertIn("無需 apply", result.output)


class TestNlpUtilCommand(unittest.TestCase):
    """nlp-util（2026-08-17 重造）：--grep 全文檢索 + --pos 通用篩選 + 對齊輸出。

    主上定案：--grep 檢索原文子字串（可跨 tok 邊界）；--pos 可重複（OR）、
    case-insensitive、任意 tag；--grep/--pos 互斥；上下文 token 單位限同段；
    缺省 --before 2 --after 2；對齊 = EAW 感知。
    """

    def _make_store(self, d: str):
        return _make_nlp_util_store(d)

    def _invoke(self, d: str, *args: str):
        from types import SimpleNamespace

        book = os.path.join(d, "book.epub")
        with open(book, "w", encoding="utf-8") as f:
            f.write("")
        cfg = Config.from_dict(
            {
                "paths": {"state_dir": os.path.join(d, "state")},
                "llm": {"provider": "fake"},
            }
        )
        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.cli.load_document", return_value=SimpleNamespace(title="book")),
        ):
            return CliRunner().invoke(app, ["nlp-util", book, *args])

    def test_grep_cross_token_boundary_with_context(self):
        """--grep 羽根田 跨 tok 邊界（羽根/田）→ 段標頭 + 兩命中 tok 都顯示。

        新格式段（sentences==source）與舊格式段（無 sentences → tok 串接
        fallback）都命中；缺省 --before 2 --after 2 帶上下文。
        """
        with tempfile.TemporaryDirectory() as d:
            self._make_store(d)
            result = self._invoke(d, "--grep", "羽根田")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("[ch0.nlp.json:0]", result.output)
            self.assertIn("[ch0.nlp.json:1]", result.output)
            # 跨 tok 邊界：兩個命中 tok 都顯示（seg0 的 0/1、seg1 的 8/9）
            self.assertIn("(0) 羽根", result.output)
            self.assertIn("(1) 田", result.output)
            self.assertIn("(8) 羽根", result.output)
            self.assertIn("(9) 田", result.output)
            # 缺省上下文 2/2：seg0 命中 0/1 → 視窗含 (2) ゼミ（後 2）
            self.assertIn("(2) ゼミ", result.output)

    def test_grep_window_zero_shows_hit_only(self):
        """--before 0 --after 0 → 只顯示命中 tok（窗口並集收斂）。"""
        with tempfile.TemporaryDirectory() as d:
            self._make_store(d)
            result = self._invoke(d, "--grep", "羽根田", "--before", "0", "--after", "0")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("(0) 羽根", result.output)
            self.assertIn("(1) 田", result.output)
            self.assertNotIn("(2) ゼミ", result.output)
            # seg1 命中 8/9 → (7) …… 不顯示
            self.assertNotIn("(7) ……", result.output)

    def test_grep_default_window_two(self):
        """缺省 --before 2 --after 2：命中 tok 6 → 視窗 [4,7]。"""
        with tempfile.TemporaryDirectory() as d:
            self._make_store(d)
            result = self._invoke(d, "--grep", "こんにちは")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("(4) 皆", result.output)
            self.assertIn("(7) ！", result.output)
            self.assertNotIn("(3) の", result.output)

    def test_grep_no_match_yellow_hint(self):
        """無命中 → 黃字提示（exit 0）。"""
        with tempfile.TemporaryDirectory() as d:
            self._make_store(d)
            result = self._invoke(d, "--grep", "不存在の言葉")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("無命中", result.output)

    def test_pos_case_insensitive(self):
        """--pos pul（小寫）→ 命中 PUL（case-insensitive）；窗口 0/0。"""
        with tempfile.TemporaryDirectory() as d:
            self._make_store(d)
            result = self._invoke(d, "--pos", "pul", "--before", "0", "--after", "0")
            self.assertEqual(result.exit_code, 0, result.output)
            # seg3：PUL 命中 tok 0/3 → 視窗 [0,3]；(4) おはよう 不顯示
            self.assertIn("[ch0.nlp.json:3]", result.output)
            self.assertIn("(0) 「", result.output)
            self.assertIn("(3) 「", result.output)
            self.assertNotIn("(4) おはよう", result.output)

    def test_pos_repeatable_or(self):
        """--pos 可重複（OR）：pul + pur → 兩類都命中。"""
        with tempfile.TemporaryDirectory() as d:
            self._make_store(d)
            result = self._invoke(d, "--pos", "pul", "--pos", "pur", "--before", "0", "--after", "0")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("(2) ！」", result.output)
            self.assertIn("(5) 。」", result.output)

    def test_pos_multi_hit_union_window(self):
        """多命中同段顯示一次：窗口 = 首命中前 N + 末命中後 M（並集）。

        seg4 命中 tok 3/8、--before 2 --after 1 → 視窗 [1,9]（不含 0/10）。
        """
        with tempfile.TemporaryDirectory() as d:
            self._make_store(d)
            result = self._invoke(d, "--pos", "pur", "--before", "2", "--after", "1")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("(1) い", result.output)
            self.assertIn("(9) こ", result.output)
            self.assertNotIn("(0) あ", result.output)
            self.assertNotIn("(10) さ", result.output)

    def test_alignment_eaw_aware(self):
        """對齊 = EAW 感知：pos 行右對齊到欄寬（tok 日文寬字元占 2）。

        單欄：`(6) こんにちは`（寬 4+10=14）→ pos `N` 前 13 空格。
        雙欄：`(5) さん`（寬 8）+ `(6) こんにちは`（寬 14）→ pos 行
        `       N               N`（7sp N 2sp 13sp N）。
        """
        with tempfile.TemporaryDirectory() as d:
            self._make_store(d)
            result = self._invoke(d, "--grep", "こんにちは", "--before", "0", "--after", "0")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("(6) こんにちは", result.output)
            self.assertIn("             N", result.output)
            result2 = self._invoke(d, "--grep", "こんにちは", "--before", "1", "--after", "0")
            self.assertEqual(result2.exit_code, 0, result2.output)
            self.assertIn("(5) さん  (6) こんにちは", result2.output)
            self.assertIn("       N               N", result2.output)

    def test_chapter_filter(self):
        """--chapter 1 → 只掃 ch1（與 fix-nlp --idx 章定位同 0 起）。"""
        with tempfile.TemporaryDirectory() as d:
            self._make_store(d)
            result = self._invoke(d, "--grep", "羽根田", "--chapter", "1")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("[ch1.nlp.json:0]", result.output)
            self.assertNotIn("[ch0.nlp.json:0]", result.output)

    def test_grep_and_pos_mutually_exclusive_exit2(self):
        with tempfile.TemporaryDirectory() as d:
            self._make_store(d)
            result = self._invoke(d, "--grep", "あ", "--pos", "PU")
            self.assertEqual(result.exit_code, 2, result.output)

    def test_no_condition_exit1(self):
        with tempfile.TemporaryDirectory() as d:
            self._make_store(d)
            result = self._invoke(d)
            self.assertEqual(result.exit_code, 1, result.output)
            self.assertIn("未指定篩選條件", result.output)

    def test_empty_grep_exit2(self):
        with tempfile.TemporaryDirectory() as d:
            self._make_store(d)
            result = self._invoke(d, "--grep", "")
            self.assertEqual(result.exit_code, 2, result.output)

    def test_empty_pos_exit2(self):
        with tempfile.TemporaryDirectory() as d:
            self._make_store(d)
            result = self._invoke(d, "--pos", "")
            self.assertEqual(result.exit_code, 2, result.output)

    # ── --skip-reviewed（2026-08-17 主上定案 A：grep↔fix-nlp 閉環）───────────

    def _write_manual_dict(self, d: str, ner_entries: list[dict]) -> None:
        """寫 fake manual dict（reviewed SSOT = ner 條目 occurrences）。"""
        path = os.path.join(d, "state", "book", "nlp_dict.manual.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"ner": ner_entries, "tok": [], "pos": []}, f, ensure_ascii=False)

    def test_skip_reviewed_skips_reviewed_segment(self):
        """命中段 (chapter, segment) ∈ manual dict ner occurrences → 跳過。

        ch0 seg0（羽根田 命中）已審核 → 隱藏；ch1 seg0（未審核）仍顯示。
        """
        with tempfile.TemporaryDirectory() as d:
            self._make_store(d)
            self._write_manual_dict(d, [
                {
                    "tokens": ["羽根", "田"],
                    "tags": ["NN", "NN"],
                    "surface": "羽根田",
                    "label": "PERSON",
                    "occurrences": [{"chapter": 0, "segment": 0, "occurrence": 1}],
                }
            ])
            result = self._invoke(d, "--grep", "羽根田", "--skip-reviewed")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertNotIn("[ch0.nlp.json:0]", result.output)
            self.assertIn("[ch1.nlp.json:0]", result.output)

    def test_skip_reviewed_shows_unreviewed_segments(self):
        """只跳過 occurrence 標記的段；同章其他命中段（未審核）仍顯示。"""
        with tempfile.TemporaryDirectory() as d:
            self._make_store(d)
            # 審核 ch0 seg3（こんにちは 命中段之一）→ 只隱藏 seg3，seg0 仍顯示
            self._write_manual_dict(d, [
                {
                    "tokens": ["こんにちは"],
                    "tags": ["N"],
                    "surface": "こんにちは",
                    "label": "WORD",
                    "occurrences": [{"chapter": 0, "segment": 3, "occurrence": 1}],
                }
            ])
            result = self._invoke(d, "--grep", "こんにちは", "--skip-reviewed")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("[ch0.nlp.json:0]", result.output)
            self.assertNotIn("[ch0.nlp.json:3]", result.output)

    def test_skip_reviewed_no_manual_dict_shows_all(self):
        """無 manual dict 檔案 → reviewed 集合空 → 全部顯示（不報錯不提示）。"""
        with tempfile.TemporaryDirectory() as d:
            self._make_store(d)
            result = self._invoke(d, "--grep", "羽根田", "--skip-reviewed")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("[ch0.nlp.json:0]", result.output)
            self.assertIn("[ch1.nlp.json:0]", result.output)

    def test_skip_reviewed_malformed_manual_dict_exit1(self):
        """畸形 manual dict 必須 fail-fast，且 CLI 顯示中文錯誤而非 traceback。"""
        with tempfile.TemporaryDirectory() as d:
            self._make_store(d)
            path = os.path.join(d, "state", "book", "nlp_dict.manual.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write("{")
            result = self._invoke(d, "--grep", "羽根田", "--skip-reviewed")
            self.assertEqual(result.exit_code, 1, result.output)
            self.assertIn("無法讀取手動白名單", result.output)

    def test_skip_reviewed_no_occurrence_entries_shows_all(self):
        """ner 條目存在但無 occurrences（tags-only，A2 前舊條目）→ 不構成
        reviewed → 全部顯示。occurrences 存在時 ledger 校驗強制非空
        （ledger.py:451），空 occurrences 條目不可能落盤。"""
        with tempfile.TemporaryDirectory() as d:
            self._make_store(d)
            self._write_manual_dict(d, [
                {"tokens": ["羽根", "田"], "tags": ["NN", "NN"]},
            ])
            result = self._invoke(d, "--grep", "羽根田", "--skip-reviewed")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("[ch0.nlp.json:0]", result.output)

    def test_pos_with_skip_reviewed_exit2(self):
        """--pos 與 --skip-reviewed 並用 → Exit 2（skip-reviewed 僅適用 --grep）。"""
        with tempfile.TemporaryDirectory() as d:
            self._make_store(d)
            result = self._invoke(d, "--pos", "PU", "--skip-reviewed")
            self.assertEqual(result.exit_code, 2, result.output)
            self.assertIn("僅適用於 --grep", result.output)

    def test_skip_reviewed_does_not_break_mutex(self):
        """--grep + --pos + --skip-reviewed → 仍 Exit 2（互斥優先，不受影響）。"""
        with tempfile.TemporaryDirectory() as d:
            self._make_store(d)
            result = self._invoke(d, "--grep", "羽根田", "--pos", "PU", "--skip-reviewed")
            self.assertEqual(result.exit_code, 2, result.output)

    def test_skip_reviewed_alone_no_condition_exit1(self):
        """--skip-reviewed 單獨給（無 grep/pos）→ 仍 Exit 1 未指定篩選條件。"""
        with tempfile.TemporaryDirectory() as d:
            self._make_store(d)
            result = self._invoke(d, "--skip-reviewed")
            self.assertEqual(result.exit_code, 1, result.output)
            self.assertIn("未指定篩選條件", result.output)

    def test_negative_context_window_exit2(self):
        """上下文是 token 數量，負值無效且不可反轉窗口。"""
        with tempfile.TemporaryDirectory() as d:
            self._make_store(d)
            result = self._invoke(d, "--grep", "羽根田", "--before", "-1")
            self.assertEqual(result.exit_code, 2, result.output)

    # ── 譯文顯示（09-02-nlp-util-grep-translation）────────────────────────

    def test_grep_shows_translation_line(self):
        """命中段已翻譯（chapters/ch0.json 段 target 非空）→ 命中段下方加印
        `→ 譯文：{target}`（全文段，非窗口截斷）。"""
        from trans_novel.ingest.models import Chapter, Segment

        with tempfile.TemporaryDirectory() as d:
            store = self._make_store(d)
            store.save_chapter(
                Chapter(
                    index=0,
                    title="第一章",
                    segments=[
                        Segment(
                            index=0,
                            source="羽根田ゼミの皆さんこんにちは！",
                            target="羽根田ゼミ的各位，你好！",
                        ),
                        Segment(
                            index=1,
                            source="気持ちいい",
                            target="心情不錯",
                        ),
                    ],
                )
            )
            result = self._invoke(d, "--grep", "羽根田")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("→ 譯文：", result.output)
            self.assertIn("→ 譯文：羽根田ゼミ的各位，你好！", result.output)
            self.assertIn("→ 譯文：心情不錯", result.output)

    def test_grep_untranslated_no_translation_line(self):
        """未翻譯（無 chapters/ch0.json）→ 命中段不印 `→ 譯文：` 行，tok/pos 仍正常顯示。"""
        with tempfile.TemporaryDirectory() as d:
            self._make_store(d)
            result = self._invoke(d, "--grep", "羽根田")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("[ch0.nlp.json:0]", result.output)
            self.assertNotIn("→ 譯文：", result.output)

    def test_pos_hit_also_shows_translation_line(self):
        """--pos 命中段與 --grep 共用譯文邏輯（PRD R3）：seg0 NN 命中且已翻譯 →
        顯示 `→ 譯文：` 行。"""
        from trans_novel.ingest.models import Chapter, Segment

        with tempfile.TemporaryDirectory() as d:
            store = self._make_store(d)
            store.save_chapter(
                Chapter(
                    index=0,
                    title="第一章",
                    segments=[
                        Segment(
                            index=0,
                            source="羽根田ゼミの皆さんこんにちは！",
                            target="羽根田ゼミ的各位，你好！",
                        ),
                    ],
                )
            )
            result = self._invoke(d, "--pos", "NN")
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertIn("[ch0.nlp.json:0]", result.output)
            self.assertIn("→ 譯文：羽根田ゼミ的各位，你好！", result.output)


class TestGlossaryCliBoundary(unittest.TestCase):
    """08-26-term-write-boundary-sanitize v2：glossary-set / glossary-refine / review 規則化。"""

    def _make_store(self, d: str):
        from trans_novel.config import Config
        from trans_novel.pipeline.runstore import RunStore

        cfg = Config.from_dict(
            {
                "paths": {"state_dir": os.path.join(d, "state")},
                "llm": {"provider": "fake"},
                "language": {"source": "ja", "target": "zh"},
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
        return cfg, store

    def test_glossary_set_writes_valid_target(self):
        """glossary-set 寫入合法 target；空 target 建 source_only。"""
        from trans_novel.glossary.store import GlossaryStore

        with tempfile.TemporaryDirectory() as d:
            cfg, store = self._make_store(d)
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                result = CliRunner().invoke(
                    app, ["glossary-set", "novel.txt", "冷蔵庫", "冰箱"]
                )
            self.assertEqual(result.exit_code, 0, result.output)
            g = GlossaryStore(store.glossary_path)
            t = g.get_term("冷蔵庫")
            self.assertIsNotNone(t)
            self.assertEqual(t.target, "冰箱")
            self.assertEqual(t.status, "ok")

    def test_glossary_set_rejects_invalid_target(self):
        """glossary-set 對違規 target 報錯不寫入（exit 2）。"""
        from trans_novel.glossary.store import GlossaryStore

        with tempfile.TemporaryDirectory() as d:
            cfg, store = self._make_store(d)
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                result = CliRunner().invoke(
                    app, ["glossary-set", "novel.txt", "媒體", "媒體（マスコミ）"]
                )
            self.assertEqual(result.exit_code, 2, result.output)
            g = GlossaryStore(store.glossary_path)
            self.assertIsNone(g.get_term("媒體"))

    def test_glossary_refine_dry_run_and_apply(self):
        """glossary-refine：dry-run 顯示舊→新提案不寫入；--apply 寫入並轉 ok。"""
        from trans_novel.glossary.refiner import RefineSuggestion
        from trans_novel.glossary.store import GlossaryStore, GlossaryTerm

        with tempfile.TemporaryDirectory() as d:
            cfg, store = self._make_store(d)
            g = GlossaryStore(store.glossary_path)
            g.upsert_term(
                GlossaryTerm(source="舊源", target="舊譯", type="TERM", status="ok"),
                chapter=0,
            )
            g.close()
            fixed = RefineSuggestion(
                source="舊源", target="新台譯", reading="", aliases=[], note="", rationale=""
            )
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
                patch(
                    "trans_novel.glossary.refiner.Refiner.research", return_value=fixed
                ),
            ):
                dry = CliRunner().invoke(app, ["glossary-refine", "novel.txt", "舊源"])
                self.assertEqual(dry.exit_code, 0, dry.output)
                self.assertIn("舊譯", dry.output)
                self.assertIn("新台譯", dry.output)
                # dry-run 不改庫
                g = GlossaryStore(store.glossary_path)
                self.assertEqual(g.get_term("舊源").target, "舊譯")
                g.close()
                # --apply 寫入
                apply = CliRunner().invoke(
                    app, ["glossary-refine", "novel.txt", "舊源", "--apply"]
                )
                self.assertEqual(apply.exit_code, 0, apply.output)
                g = GlossaryStore(store.glossary_path)
                t = g.get_term("舊源")
                self.assertEqual(t.target, "新台譯")
                self.assertEqual(t.status, "ok")

    def test_glossary_refine_apply_rejects_invalid_target(self):
        """#6b：--apply 先過完整 validate_term_input；違規 target 報錯不寫入（exit 2）。"""
        from trans_novel.glossary.refiner import RefineSuggestion
        from trans_novel.glossary.store import GlossaryStore, GlossaryTerm

        with tempfile.TemporaryDirectory() as d:
            cfg, store = self._make_store(d)
            g = GlossaryStore(store.glossary_path)
            g.upsert_term(
                GlossaryTerm(source="舊源", target="舊譯", type="TERM", status="ok"),
                chapter=0,
            )
            g.close()
            # 模型回傳含日文的違規 target
            bad = RefineSuggestion(
                source="舊源",
                target="新譯（マスコミ）",
                reading="",
                aliases=[],
                note="",
                rationale="",
            )
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
                patch(
                    "trans_novel.glossary.refiner.Refiner.research", return_value=bad
                ),
            ):
                apply = CliRunner().invoke(
                    app, ["glossary-refine", "novel.txt", "舊源", "--apply"]
                )
            self.assertEqual(apply.exit_code, 2, apply.output)
            g = GlossaryStore(store.glossary_path)
            self.assertEqual(g.get_term("舊源").target, "舊譯")  # 未變

    def test_glossary_review_rule_verdict(self):
        """glossary-review 走規則引擎：合法條目 keep；SQL 直插的日文 target 條目 noise→retired。"""
        import sqlite3

        from trans_novel.glossary.store import GlossaryStore, GlossaryTerm

        with tempfile.TemporaryDirectory() as d:
            cfg, store = self._make_store(d)
            g = GlossaryStore(store.glossary_path)
            g.upsert_term(
                GlossaryTerm(source="冰箱", target="冰箱", type="TERM", status="ok"),
                chapter=0,
            )
            g.close()
            # 直插一條違規 target（upsert 會拒收，故用裸 SQL 模擬存量污染）
            conn = sqlite3.connect(store.glossary_path)
            conn.execute(
                "INSERT INTO glossary (source,target,type,status) VALUES (?,?,?,?)",
                ("媒體", "媒體（マスコミ）", "TERM", "ok"),
            )
            conn.commit()
            conn.close()
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                result = CliRunner().invoke(app, ["glossary-review", "novel.txt", "--apply"])
            self.assertEqual(result.exit_code, 0, result.output)
            g = GlossaryStore(store.glossary_path)
            self.assertIsNotNone(g.get_term("冰箱"))  # keep
            media = g.get_term("媒體")
            self.assertIsNotNone(media)
            self.assertEqual(media.status, "retired")  # noise → 停用（软删除）

    def test_glossary_review_dead_source_retired(self):
        """规则化 review：keep 但 source 未命中全書源文（空 source_text）→ 停用。"""
        from trans_novel.glossary.store import GlossaryStore, GlossaryTerm

        with tempfile.TemporaryDirectory() as d:
            cfg, store = self._make_store(d)
            g = GlossaryStore(store.glossary_path)
            # target 合法（无日文）→ 规则判 keep；但 source 不出現在源文 → 死条目
            g.upsert_term(
                GlossaryTerm(
                    source="大胸（乳首）", target="某譯", type="TERM", status="ok"
                ),
                chapter=0,
            )
            g.close()
            with (
                patch("trans_novel.cli._load_config", return_value=cfg),
                patch("trans_novel.cli._runstore_for", return_value=store),
            ):
                result = CliRunner().invoke(
                    app, ["glossary-review", "novel.txt", "--apply"]
                )
            self.assertEqual(result.exit_code, 0, result.output)
            g = GlossaryStore(store.glossary_path)
            dead = g.get_term("大胸（乳首）")
            self.assertIsNotNone(dead)
            self.assertEqual(dead.status, "retired")  # 死条目 → 停用


if __name__ == "__main__":
    unittest.main()
