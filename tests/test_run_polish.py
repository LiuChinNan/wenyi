"""run_polish / CLI polish / review --chapter 测试（离线）。

覆盖：
- Ticket 03：Orchestrator.run_polish 三 mode 写回、before/after 快照、
  digest、未翻译章拒绝、LLM 失败 → run failed + 正文未写。
- Ticket 04：CLI polish 命令骨架 + 摘要 + stale 提示。
- Ticket 05：review --chapter 双 digest、章级工作项、RunStore.chapter_digest。
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch

from typer.testing import CliRunner

from tests.sample_data import write_sample_txt
from trans_novel.agents.polisher import PolisherError
from trans_novel.cli import app
from trans_novel.config import Config
from trans_novel.glossary.store import GlossaryStore
from trans_novel.ingest.models import Chapter, Document, Segment
from trans_novel.llm.providers.fake import FakeClient
from trans_novel.nlp.digest import RENDER_VERSION, nlp_digest_for_v2
from trans_novel.pipeline.orchestrator import Orchestrator
from trans_novel.pipeline.polish import PolishService
from trans_novel.pipeline.runstore import STATUS_DONE, RunStore, content_digest
from trans_novel.pipeline.runtime import PipelineRuntime
from trans_novel.review.run_store import ReviewRunStore


def _cfg(state_dir: str) -> Config:
    return Config.from_dict(
        {
            "language": {"source": "ja", "target": "zh"},
            "llm": {
                "provider": "fake",
                "tiers": {"strong": {"model": "p"}, "cheap": {"model": "f"}},
            },
            "pipeline": {
                "review_concurrency": 1,
                "review_fix_loop": False,
            },
            "paths": {"state_dir": state_dir},
        }
    )


def _seed_book(directory: str, *, done: tuple[int, ...] = (0, 1)) -> RunStore:
    """构造两章已就绪的测试书（txt 文件名 novel → 状态目录 state/novel）。"""
    state_dir = os.path.join(directory, "state")
    store = RunStore(os.path.join(state_dir, "novel"))
    chapters = [
        Chapter(
            index=0,
            title="第一章",
            segments=[
                Segment(index=0, source="源文甲", target="译文甲", anchor="tn0_0"),
                Segment(index=1, source="源文乙", target="译文乙", anchor="tn0_1"),
            ],
        ),
        Chapter(
            index=1,
            title="第二章",
            segments=[Segment(index=0, source="源文丙", target="译文丙", anchor="tn1_0")],
        ),
    ]
    doc = Document(
        title="novel",
        fmt="text",
        source_path="novel.txt",
        source_lang="ja",
        target_lang="zh",
        chapters=chapters,
    )
    manifest = store.stage_document(doc)
    store.save_manifest(manifest)
    # v2：為每段寫入與當前 source+標注匹配的 nlp_digest（polish 前 stale 校驗需匹配）。
    n = 6  # rolling_context_segments 默認值
    for c in manifest["chapters"]:
        ci = c["index"]
        ch = store.load_chapter(ci)
        pairs = [(s.source, s.annotated_or_empty()) for s in ch.text_segments]
        for pos, seg in enumerate(ch.text_segments):
            seg.meta["nlp_digest"] = nlp_digest_for_v2(pairs, pos, n, RENDER_VERSION)
        store.save_chapter(ch)
    for ci in done:
        store.set_chapter_status(ci, STATUS_DONE)
    # 真实书籍状态目录必然有 glossary.db（prepare/translate 时创建）；
    # 只读术语快照（load_terms_readonly）依赖其存在。
    glossary = GlossaryStore(store.glossary_path)
    glossary.close()
    return store


def _numbered_count(user: str) -> int:
    # 优先读「共 N 段」头部：润色 prompt 现在同时含译文与原文两个编号块，
    # 逐行计数会把原文块也数进去导致翻倍。
    match = re.search(r"共 (\d+) 段", user)
    if match:
        return int(match.group(1))
    return len(re.findall(r"^\[(\d+)\]", user, re.MULTILINE))


def _polished_handler(prefix: str):
    """返回等长 polished 列表的 handler（按编号段数）。"""

    def handler(messages, tier, json_mode):
        system = messages[0]["content"]
        user = messages[-1]["content"]
        if "潤色编辑" in system or "润色编辑" in system:
            n = _numbered_count(user)
            return json.dumps(
                {"polished": [{"i": i, "text": f"{prefix}{i}"} for i in range(n)]},
                ensure_ascii=False,
            )
        return "{}"

    return handler


class TestReviewChapter(unittest.TestCase):
    def _review_handler(self, seen: list[str]):
        def handler(messages, tier, json_mode):
            system = messages[0]["content"]
            user = messages[-1]["content"]
            if "译文审校" in system:
                seen.append(user)
                n = _numbered_count(user)
                return json.dumps(
                    {
                        "issues": [],
                        "reviewed_segments": n,
                        "complete": True,
                    },
                    ensure_ascii=False,
                )
            return "{}"

        return handler

    def test_review_chapter_records_dual_digests_and_limits_work_items(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            seen: list[str] = []
            cfg = _cfg(os.path.join(d, "state"))
            orch = Orchestrator(cfg, client=FakeClient(handler=self._review_handler(seen)))

            result = orch.run_review(txt, chapter=0)

            review_result = result["review_result"]
            self.assertEqual(review_result["scope"], {"chapter": 0})
            # 双 digest：subject=章、context=全书（新版 content_digests 内）
            self.assertEqual(
                review_result["content_digests"]["subject"],
                content_digest([store.load_chapter(0)]),
            )
            book_digest = content_digest([store.load_chapter(0), store.load_chapter(1)])
            self.assertEqual(review_result["content_digests"]["context"], book_digest)
            # 工作项限该章：第二章源文从未进入审校调用
            self.assertTrue(seen)
            self.assertTrue(all("源文丙" not in user for user in seen))
            self.assertTrue(all("源文甲" in user or "源文乙" in user for user in seen))

    def test_full_book_review_keeps_chapter_none_and_single_digest(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            cfg = _cfg(os.path.join(d, "state"))
            orch = Orchestrator(cfg, client=FakeClient(handler=self._review_handler([])))

            result = orch.run_review(txt)

            review_result = result["review_result"]
            self.assertEqual(review_result["scope"], {"chapter": None})
            book_digest = content_digest([store.load_chapter(0), store.load_chapter(1)])
            self.assertEqual(review_result["content_digests"]["subject"], book_digest)
            self.assertEqual(review_result["content_digests"]["context"], book_digest)


class TestReviewRunStoreDualDigest(unittest.TestCase):
    def test_start_finish_record_scope_and_dual_digests(self):
        with tempfile.TemporaryDirectory() as d:
            debug = ReviewRunStore(d)
            debug.start(
                scope={"chapter": 0},
                subject_content_digest="ch0",
                context_content_digest="book",
                metadata={"chapter": 0},
            )
            result = debug.finish(
                status="completed",
                termination="clean_confirmed",
                summary={"issue_count": 0, "change_count": 0},
                issues=[],
                changes=[],
            )

            self.assertEqual(result["scope"], {"chapter": 0})
            self.assertEqual(result["content_digests"]["subject"], "ch0")
            self.assertEqual(result["content_digests"]["context"], "book")
            running = json.loads(
                open(os.path.join(debug.run_dir, "result.json"), encoding="utf-8").read()
            )
            self.assertEqual(running["content_digests"]["subject"], "ch0")
            # 新 schema 不再写顶层旧字段
            self.assertNotIn("reviewed_content_digest", result)
            self.assertNotIn("chapter", result)

    def test_full_book_start_writes_null_chapter_scope(self):
        with tempfile.TemporaryDirectory() as d:
            debug = ReviewRunStore(d)
            debug.start(
                scope={"chapter": None},
                subject_content_digest="book",
                context_content_digest="book",
                metadata={},
            )
            result = debug.finish(
                status="completed",
                termination="clean_confirmed",
                summary={},
                issues=[],
                changes=[],
            )
            self.assertEqual(result["scope"], {"chapter": None})
            self.assertEqual(result["content_digests"]["subject"], "book")
            self.assertEqual(result["content_digests"]["context"], "book")


class TestRunStoreChapterDigest(unittest.TestCase):
    def test_matches_content_digest_ssot(self):
        with tempfile.TemporaryDirectory() as d:
            store = _seed_book(d)
            self.assertEqual(
                store.chapter_digest(0),
                content_digest([store.load_chapter(0)]),
            )
            # 修改 target 后 digest 变化（stale 可侦测）
            chapter = store.load_chapter(0)
            before = store.chapter_digest(0)
            chapter.text_segments[0].target = "改后译文"
            store.save_chapter(chapter)
            self.assertNotEqual(store.chapter_digest(0), before)


class TestRunStoreScopedLatestReview(unittest.TestCase):
    """P1-1 回归：章级 stale 判定必须取该章最近一次记录。"""

    @staticmethod
    def _write_review_result(store: RunStore, name: str, result: dict) -> None:
        path = os.path.join(store.reviews_dir, name, "result.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False)

    def test_chapter_filter_skips_newer_other_chapter_records(self):
        # 场景：review ch3 → polish 3 → review ch2 → 全局最新是 ch2；
        # 查询 ch3 必须仍返回 ch3 最近一次，否则 stale 判定漏报。
        with tempfile.TemporaryDirectory() as d:
            store = _seed_book(d)
            self._write_review_result(
                store,
                "review-2",
                {"review_id": "r2", "chapter": 2, "status": "succeeded"},
            )
            self._write_review_result(
                store,
                "review-1",
                {"review_id": "r1", "chapter": 3, "status": "succeeded"},
            )
            global_latest = store.load_latest_review_result()
            assert global_latest is not None
            self.assertEqual(global_latest["review_id"], "r2")
            latest = store.load_latest_review_result(chapter=3)
            assert latest is not None
            self.assertEqual(latest["review_id"], "r1")

    def test_chapter_filter_handles_new_scope_schema(self):
        with tempfile.TemporaryDirectory() as d:
            store = _seed_book(d)
            self._write_review_result(
                store,
                "review-new",
                {
                    "review_id": "r-new",
                    "scope": {"chapter": 3},
                    "content_digests": {"subject": "s", "context": "c"},
                    "status": "succeeded",
                },
            )
            latest = store.load_latest_review_result(chapter=3)
            assert latest is not None
            self.assertEqual(latest["review_id"], "r-new")
            self.assertIsNone(store.load_latest_review_result(chapter=0))

    def test_full_book_review_covers_every_chapter(self):
        with tempfile.TemporaryDirectory() as d:
            store = _seed_book(d)
            self._write_review_result(
                store,
                "review-full",
                {"review_id": "r-full", "chapter": None, "status": "succeeded"},
            )
            # 全书 Review（scope.chapter=None）覆盖全部章：章级 stale 判定必须命中
            latest = store.latest_review_covering(chapter=3)
            assert latest is not None
            self.assertEqual(latest["review_id"], "r-full")
            covering_ch0 = store.latest_review_covering(chapter=0)
            assert covering_ch0 is not None
            self.assertEqual(covering_ch0["review_id"], "r-full")
            # 旧接口 load_latest_review_result 仍保持严格章级匹配（不回退全书）
            self.assertIsNone(store.load_latest_review_result(chapter=3))


class FakeReviewStore:
    """CLI 测试用的伪 store：制造「上次审校已过期」证据。

    ``latest_review_covering`` 模拟 RunStore 的章级过滤（兼容旧字段
    ``chapter`` 与新版 ``scope.chapter``；全书 Review 覆盖全部章）。
    """

    def __init__(self, latest):
        self._latest = latest

    def exists(self):
        return True

    def latest_review_covering(self, chapter=None):
        if not isinstance(self._latest, dict):
            return None
        scope = self._latest.get("scope")
        record_chapter = (
            scope.get("chapter") if isinstance(scope, dict) else self._latest.get("chapter")
        )
        if chapter is not None and record_chapter not in (None, chapter):
            return None
        return self._latest

    def chapter_digest(self, ci):
        return "current-digest"

    def lock(self):
        return nullcontext()


class TestPolishCli(unittest.TestCase):
    def test_polish_command_summary_and_stale_hint(self):
        cfg = Config.from_dict(
            {
                "llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}},
                "paths": {"state_dir": "/tmp/state"},
            }
        )
        captured = {}

        class FakePolishService:
            def __init__(self, runtime):
                captured["runtime"] = runtime

            def run(self, input_path, *, chapter, mode, full=False, progress=None):
                captured["chapter"] = chapter
                captured["mode"] = mode
                return SimpleNamespace(
                    run_dir="/tmp/state/novel/polishes/polish-1",
                    result={
                        "status": "succeeded",
                        "summary": {"mode": mode, "segment_count": 2},
                        "content_digests": {"subject": "abc123", "context": "def456"},
                    },
                    usage={"totals": {}},
                )

        latest = {
            "review_id": "review-old",
            "chapter": 3,
            "subject_content_digest": "old-digest",
        }
        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.pipeline.polish.PolishService", FakePolishService),
            patch("trans_novel.cli._runstore_for", return_value=FakeReviewStore(latest)),
            patch("trans_novel.cli.os.path.isfile", return_value=True),
        ):
            result = CliRunner().invoke(
                app,
                ["polish", "input.txt", "--chapter", "3", "--mode", "expand"],
            )

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(captured["chapter"], 3)
        self.assertEqual(captured["mode"], "expand")
        self.assertIn("润色完成", result.output)
        self.assertIn("已过期", result.output)

    def test_polish_command_full_flag_forwarded(self):
        cfg = Config.from_dict(
            {"llm": {"provider": "fake", "tiers": {"strong": {"model": "p"}}}}
        )
        captured = {}

        class FakePolishService:
            def __init__(self, runtime):
                pass

            def run(self, input_path, *, chapter, mode, full=False, progress=None):
                captured["full"] = full
                return SimpleNamespace(
                    run_dir="/tmp/state/novel/polishes/polish-1",
                    result={
                        "status": "succeeded",
                        "summary": {"mode": mode, "segment_count": 2},
                        "content_digests": {"subject": "abc", "context": "def"},
                    },
                    usage={"totals": {}},
                )

        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.pipeline.polish.PolishService", FakePolishService),
            patch("trans_novel.cli._runstore_for", return_value=FakeReviewStore({"review_id": "r"})),
            patch("trans_novel.cli.os.path.isfile", return_value=True),
        ):
            result = CliRunner().invoke(
                app, ["polish", "input.txt", "--chapter", "2", "--full"]
            )

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertTrue(captured["full"], "--full 應轉發為 full=True")

    def test_polish_command_error_exits_one(self):
        cfg = Config.from_dict({"llm": {"provider": "fake"}})

        class FailingPolishService:
            def __init__(self, runtime):
                pass

            def run(self, input_path, *, chapter, mode, full=False, progress=None):
                raise PolisherError("malformed_json")

        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.pipeline.polish.PolishService", FailingPolishService),
            patch("trans_novel.cli.os.path.isfile", return_value=True),
        ):
            result = CliRunner().invoke(app, ["polish", "input.txt", "--chapter", "0"])

        self.assertEqual(result.exit_code, 1)
        self.assertIn("润色输出协议错误", result.output)


class TestPolishServiceBehavior(unittest.TestCase):
    """P1-5：直接调用 PolishService.run()，覆盖写回/快照/失败不写/full/子集润色。

    原 TestRunPolish 行为测试经 Orchestrator.run_polish（DEPRECATED）已删；
    本类改由 PolishService 直接驱动（Runtime 为唯一 Agent 持有者）。
    """

    def _service(self, directory: str, handler=None):
        cfg = _cfg(os.path.join(directory, "state"))
        runtime = PipelineRuntime(cfg, FakeClient(handler=handler or _polished_handler("润")))
        return PolishService(runtime)

    def test_polish_writes_back_body(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            service = self._service(d)
            outcome = service.run(txt, chapter=0, mode="polish")

            chapter = store.load_chapter(0)
            # 正文写回：两段 target 被改写，polished 翻 True
            self.assertEqual([s.target for s in chapter.text_segments], ["润0", "润1"])
            self.assertTrue(all(s.polished for s in chapter.text_segments))
            # 拓扑不变：index/anchor/source 全不动
            self.assertEqual([s.index for s in chapter.text_segments], [0, 1])
            self.assertEqual([s.anchor for s in chapter.text_segments], ["tn0_0", "tn0_1"])
            self.assertEqual([s.source for s in chapter.text_segments], ["源文甲", "源文乙"])
            self.assertEqual(outcome.result["status"], "succeeded")
            self.assertEqual(outcome.result["termination"], "completed")
            self.assertEqual(outcome.result["scope"], {"chapter": 0})

    def test_polish_creates_before_after_snapshots(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            _seed_book(d)
            service = self._service(d)
            outcome = service.run(txt, chapter=0, mode="polish")

            before = json.loads(
                open(os.path.join(outcome.run_dir, "before", "chapter.json"), encoding="utf-8").read()
            )
            after = json.loads(
                open(os.path.join(outcome.run_dir, "after", "chapter.json"), encoding="utf-8").read()
            )
            # before 快照 = 覆写前整章（回滚源），after = 覆写后整章
            self.assertEqual(before["segments"][0]["target"], "译文甲")
            self.assertEqual(after["segments"][0]["target"], "润0")
            self.assertEqual(before["segments"][0]["anchor"], after["segments"][0]["anchor"])
            # 快照目录存在
            self.assertTrue(os.path.isdir(os.path.join(d, "state", "novel", "polishes")))

    def test_polish_failure_does_not_write_body(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            service = self._service(d, handler=lambda m, t, j: "")
            with self.assertRaises(PolisherError):
                service.run(txt, chapter=0, mode="polish")

            # 失败不写正文：target 保持原译文
            self.assertEqual(
                [s.target for s in store.load_chapter(0).text_segments],
                ["译文甲", "译文乙"],
            )
            # run 标 failed + 错误码
            run_dir = os.path.join(d, "state", "novel", "polishes")
            name = sorted(os.listdir(run_dir))[-1]
            result = json.loads(
                open(os.path.join(run_dir, name, "result.json"), encoding="utf-8").read()
            )
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["termination"], "error")
            self.assertEqual(result["error"]["code"], "malformed_json")

    def test_polish_stale_translation_refuses_silently_polishing(self):
        """R3：translation DONE 后标注变化（digest miss）→ polish 拒绝静默润旧译，
        抛错指引先重译；正文与 run 记录均不动。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            # translation 完成后跑 nlp fix 加标注 → 已译段 digest 不再匹配
            ch = store.load_chapter(0)
            ch.text_segments[0].source_annotated = '<X-NER type="PERSON">源文甲</X-NER>'
            store.save_chapter(ch)
            service = self._service(d, handler=_polished_handler("润"))
            with self.assertRaisesRegex(ValueError, "重譯|重译"):
                service.run(txt, chapter=0, mode="polish")

            # 拒绝静默润旧译：target 保持原译文，polished 旗标不动
            chapter = store.load_chapter(0)
            self.assertEqual(
                [s.target for s in chapter.text_segments],
                ["译文甲", "译文乙"],
            )
            self.assertTrue(all(s.polished is None for s in chapter.text_segments))
            # 校验发生在 run.start 之前：无 polishes 运行记录
            self.assertFalse(os.path.isdir(os.path.join(d, "state", "novel", "polishes")))

    def test_polish_full_repolishes_all_segments(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            ch = store.load_chapter(0)
            ch.segments[0].polished = False
            ch.segments[1].polished = True
            store.save_chapter(ch)

            service = self._service(d, handler=_polished_handler("全"))
            outcome = service.run(txt, chapter=0, mode="polish", full=True)
            reloaded = store.load_chapter(0)
            # full=True：忽略 polished 旗标，两段全量重润
            self.assertEqual([s.target for s in reloaded.text_segments], ["全0", "全1"])
            self.assertTrue(all(s.polished for s in reloaded.text_segments))
            self.assertEqual(outcome.result["status"], "succeeded")

    def test_polish_subset_only_unpolished_segments(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            ch = store.load_chapter(0)
            ch.segments[0].polished = False
            ch.segments[1].polished = True
            store.save_chapter(ch)

            service = self._service(d, handler=_polished_handler("子"))
            outcome = service.run(txt, chapter=0, mode="polish")
            reloaded = store.load_chapter(0)
            # 子集润色：只补跑未润色段（第 0 段），已润色段（第 1 段）保持原译文
            self.assertEqual(reloaded.text_segments[0].target, "子0")
            self.assertEqual(reloaded.text_segments[1].target, "译文乙")
            self.assertTrue(reloaded.text_segments[0].polished)
            self.assertEqual(outcome.result["status"], "succeeded")


class TestReviewCliChapter(unittest.TestCase):
    def test_review_chapter_prints_stale_hint_before_running(self):
        cfg = Config.from_dict({"llm": {"provider": "fake"}})
        captured = {}

        class FakePreparationService:
            def __init__(self, runtime):
                pass

            def activate(self, store):
                pass

        class FakeReviewService:
            def __init__(self, runtime):
                pass

            def session_terms(self, store):
                return []

            def run_session(self, store, terms, *, chapter=None, progress=None):
                captured["chapter"] = chapter
                return SimpleNamespace(
                    result={
                        "termination": "clean_confirmed",
                        "summary": {"issue_count": 0, "change_count": 0},
                    },
                    run_dir="/tmp/review-1",
                )

        latest = {
            "review_id": "review-old",
            "chapter": 3,
            "subject_content_digest": "old-digest",
        }
        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.pipeline.preparation.PreparationService", FakePreparationService),
            patch("trans_novel.pipeline.review_workflow.ReviewService", FakeReviewService),
            patch("trans_novel.cli._runstore_for", return_value=FakeReviewStore(latest)),
            patch("trans_novel.cli.os.path.isfile", return_value=True),
        ):
            result = CliRunner().invoke(app, ["review", "input.txt", "--chapter", "3"])

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(captured["chapter"], 3)
        self.assertIn("已过期", result.output)
        self.assertIn("Agent 审校完成", result.output)

    def test_review_chapter_stale_hint_ignores_other_chapter_latest(self):
        # P1-1 回归：最新记录是其它章 → 该章不打印过期提示（也不误用其它章 digest）
        cfg = Config.from_dict({"llm": {"provider": "fake"}})
        captured = {}

        class FakePreparationService:
            def __init__(self, runtime):
                pass

            def activate(self, store):
                pass

        class FakeReviewService:
            def __init__(self, runtime):
                pass

            def session_terms(self, store):
                return []

            def run_session(self, store, terms, *, chapter=None, progress=None):
                captured["chapter"] = chapter
                return SimpleNamespace(
                    result={
                        "termination": "clean_confirmed",
                        "summary": {"issue_count": 0, "change_count": 0},
                    },
                    run_dir="/tmp/review-1",
                )

        latest = {
            "review_id": "review-ch2",
            "chapter": 2,
            "subject_content_digest": "old-digest",
        }
        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.pipeline.preparation.PreparationService", FakePreparationService),
            patch("trans_novel.pipeline.review_workflow.ReviewService", FakeReviewService),
            patch("trans_novel.cli._runstore_for", return_value=FakeReviewStore(latest)),
            patch("trans_novel.cli.os.path.isfile", return_value=True),
        ):
            result = CliRunner().invoke(app, ["review", "input.txt", "--chapter", "3"])

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(captured["chapter"], 3)
        self.assertNotIn("已过期", result.output)

    def test_review_chapter_stale_hint_reads_new_scope_schema(self):
        # 新版 record：scope.chapter + content_digests.subject
        cfg = Config.from_dict({"llm": {"provider": "fake"}})
        captured = {}

        class FakePreparationService:
            def __init__(self, runtime):
                pass

            def activate(self, store):
                pass

        class FakeReviewService:
            def __init__(self, runtime):
                pass

            def session_terms(self, store):
                return []

            def run_session(self, store, terms, *, chapter=None, progress=None):
                captured["chapter"] = chapter
                return SimpleNamespace(
                    result={
                        "termination": "clean_confirmed",
                        "summary": {"issue_count": 0, "change_count": 0},
                    },
                    run_dir="/tmp/review-1",
                )

        latest = {
            "review_id": "review-new",
            "scope": {"chapter": 3},
            "content_digests": {"subject": "old-digest", "context": "book-digest"},
        }
        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.pipeline.preparation.PreparationService", FakePreparationService),
            patch("trans_novel.pipeline.review_workflow.ReviewService", FakeReviewService),
            patch("trans_novel.cli._runstore_for", return_value=FakeReviewStore(latest)),
            patch("trans_novel.cli.os.path.isfile", return_value=True),
        ):
            result = CliRunner().invoke(app, ["review", "input.txt", "--chapter", "3"])

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(captured["chapter"], 3)
        self.assertIn("已过期", result.output)


if __name__ == "__main__":
    unittest.main()
