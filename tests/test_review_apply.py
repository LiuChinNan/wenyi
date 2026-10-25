"""review-apply 命令测试（离线）。

覆盖（对照 prd.md Acceptance Criteria）：
- AC1 R4 幂等：``suggested_target`` == 現行 target 的段 0 寫入且計數正確。
- AC2 R3 新鮮度閘：手動改一段 target 後 apply 被拒（ValueError）、零寫入。
- AC3 選號：``1,2 3-5`` / ``1-31 -11`` / ``a -5`` / ``r`` / 回車的
  selected / excluded 折算（``parse_selection`` 決定性測試）+ CLI 交互輸入。
- AC4 快照：被改章的 before 快照存在，且 diff 只含 ``target``。
- AC5 最小寫入：未選段 / 未觸章 byte 級不變；``polished`` / source 不動。
- AC6 來源閘：``status=running`` 的 review 拒用（run-20261025-211021 反例）。

座標契約：``changes[].index`` 是 Review 側 ``enumerate(text_segments)`` 的
位置，不是 ``Segment.index`` 欄位。
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from typer.testing import CliRunner

from tests.sample_data import write_sample_txt
from trans_novel.cli import app
from trans_novel.config import Config
from trans_novel.ingest.models import Chapter, Document, Segment
from trans_novel.nlp.grep import parse_selection
from trans_novel.pipeline.review_apply import ReviewApplyService
from trans_novel.pipeline.runstore import STATUS_DONE, RunStore, review_content_digest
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
    for ci in done:
        store.set_chapter_status(ci, STATUS_DONE)
    return store


def _service(directory: str) -> ReviewApplyService:
    return ReviewApplyService(PipelineRuntime(_cfg(os.path.join(directory, "state"))))


def _record_review(
    store: RunStore,
    changes: list[dict],
    *,
    chapter: int | None = None,
    status: str = "completed",
    issues: list[dict] | None = None,
) -> str:
    """按正式路径写一条 Review record（digest 由 SSOT 函数算），返回 review_id。"""
    loaded = [store.load_chapter(item["index"]) for item in store.load_manifest()["chapters"]]
    review_chapters = [c for c in loaded if c.index == chapter] if chapter is not None else loaded
    debug = ReviewRunStore(store.run_dir)
    debug.start(
        scope={"chapter": chapter},
        subject_content_digest=review_content_digest(review_chapters),
        context_content_digest=review_content_digest(loaded),
        metadata={"chapter": chapter},
    )
    if status == "running":
        return debug.review_id
    debug.finish(
        status=status,
        termination="clean_confirmed",
        summary={"issue_count": len(issues or []), "change_count": len(changes)},
        issues=list(issues or []),
        changes=list(changes),
    )
    return debug.review_id


def _applies(store: RunStore) -> list[str]:
    root = os.path.join(store.run_dir, "applies")
    if not os.path.isdir(root):
        return []
    return sorted(os.listdir(root))


def _read_json(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _events(path: str) -> list[dict]:
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


class TestParseSelectionExclusion(unittest.TestCase):
    """AC3：`-N` 排除語法（SSOT ``nlp.grep.parse_selection``，回傳 4-tuple）。"""

    def test_mixed_ranges_and_exclusion(self):
        selected, accept_all, reject_all, excluded = parse_selection("1,2 3-5 -11")
        self.assertEqual(selected, {1, 2, 3, 4, 5})
        self.assertEqual(excluded, {11})
        self.assertFalse(accept_all)
        self.assertFalse(reject_all)

    def test_exclusion_range_subtracts_from_selection(self):
        selected, _, _, excluded = parse_selection("1-31 -11")
        self.assertEqual(excluded, {11})
        self.assertEqual(selected, set(range(1, 32)) - {11})

    def test_exclusion_range_syntax(self):
        selected, _, _, excluded = parse_selection("1-10 -8-9")
        self.assertEqual(excluded, {8, 9})
        self.assertEqual(selected, {1, 2, 3, 4, 5, 6, 7, 10})

    def test_accept_all_with_exclusion_folds_at_caller(self):
        selected, accept_all, _, excluded = parse_selection("a -5")
        self.assertTrue(accept_all)
        self.assertEqual(selected, set())
        # 呼叫端以總數 N 折算（CLI 語義）
        self.assertEqual(set(range(1, 8)) - excluded, {1, 2, 3, 4, 6, 7})

    def test_reject_all_and_empty_unchanged(self):
        self.assertEqual(parse_selection("r"), (set(), False, True, set()))
        self.assertEqual(parse_selection(""), (set(), False, True, set()))

    def test_legacy_syntax_unchanged(self):
        self.assertEqual(parse_selection("1,2 3-5")[0], {1, 2, 3, 4, 5})
        self.assertEqual(parse_selection("3-5")[0], {3, 4, 5})
        self.assertEqual(parse_selection("a")[1], True)


class TestReviewApplyService(unittest.TestCase):
    def test_apply_all_writes_targets_snapshots_and_records(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            rid = _record_review(
                store,
                [
                    {
                        "chapter": 0,
                        "index": 0,
                        "suggested_target": "新译甲",
                        "issue_keys": ["k1", "k2"],
                        "review_result": "fixed",
                    },
                    {
                        "chapter": 1,
                        "index": 0,
                        "suggested_target": "新译丙",
                        "issue_keys": [],
                        "review_result": "provisional",
                    },
                ],
            )

            outcome = _service(d).run(txt, apply_all=True)

            ch0 = store.load_chapter(0)
            self.assertEqual(ch0.text_segments[0].target, "新译甲")
            self.assertEqual(store.load_chapter(1).text_segments[0].target, "新译丙")
            # R7：只改 target，polished 不動（seed 為 None）
            self.assertIsNone(ch0.text_segments[0].polished)

            result = outcome.result
            self.assertEqual(result["status"], "succeeded")
            self.assertEqual(result["source_review_id"], rid)
            self.assertEqual(result["summary"]["applied"], 2)
            self.assertEqual(result["summary"]["skipped_idempotent"], 0)
            self.assertEqual(result["scope"], {"chapter": None})
            self.assertEqual(
                result["content_digests"]["context"],
                review_content_digest([store.load_chapter(0), store.load_chapter(1)]),
            )
            # applied[] 不复制 suggested_target（SSOT 仍在 reviews/*/result.json）
            self.assertEqual(len(result["applied"]), 2)
            for row in result["applied"]:
                self.assertEqual(set(row), {"chapter", "index", "review_result", "issue_key_count"})
            self.assertEqual(result["applied"][0]["issue_key_count"], 2)

            # AC4：每被改章都有 before/after 快照，且 diff 只含 target
            run_dir = outcome.run_dir
            before = _read_json(os.path.join(run_dir, "before", "ch0.json"))
            after = _read_json(os.path.join(run_dir, "after", "ch0.json"))
            self.assertEqual(before["segments"][0]["target"], "译文甲")
            self.assertEqual(after["segments"][0]["target"], "新译甲")
            for seg_before, seg_after in zip(before["segments"], after["segments"]):
                diff = {
                    key
                    for key in set(seg_before) | set(seg_after)
                    if seg_before.get(key) != seg_after.get(key)
                }
                self.assertTrue(diff <= {"target"}, f"非 target 欄位被改：{diff}")
            self.assertTrue(os.path.isfile(os.path.join(run_dir, "before", "ch1.json")))
            self.assertTrue(os.path.isfile(os.path.join(run_dir, "after", "ch1.json")))
            # usage：零 LLM，寫一次空增量
            self.assertEqual(_read_json(os.path.join(run_dir, "usage.json")), {"totals": {}})
            # 事件：本次目錄 + 書級鏡像
            run_events = [row["event"] for row in _events(os.path.join(run_dir, "events.jsonl"))]
            self.assertIn("review_apply_started", run_events)
            self.assertIn("review_apply_finished", run_events)
            book_events = [row["event"] for row in _events(store.event_log_path)]
            self.assertIn("review_apply_started", book_events)
            self.assertIn("review_apply_finished", book_events)

    def test_idempotent_suggestion_is_counted_and_not_rewritten(self):
        """AC1：suggested == 現值 → 0 寫入 + 計數；其餘照套。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            _record_review(
                store,
                [
                    {"chapter": 0, "index": 0, "suggested_target": "译文甲"},  # 與現值相同
                    {"chapter": 0, "index": 1, "suggested_target": "新译乙"},
                ],
            )

            outcome = _service(d).run(txt, apply_all=True)

            self.assertEqual(store.load_chapter(0).text_segments[0].target, "译文甲")
            self.assertEqual(store.load_chapter(0).text_segments[1].target, "新译乙")
            self.assertEqual(outcome.result["summary"]["applied"], 1)
            self.assertEqual(outcome.result["summary"]["skipped_idempotent"], 1)
            self.assertEqual(len(outcome.result["applied"]), 1)
            self.assertEqual(outcome.result["applied"][0]["index"], 1)

    def test_freshness_gate_rejects_after_manual_body_change(self):
        """AC2：正文在 Review 後被改 → 拒絕、Exit 1 語義、零寫入。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            _record_review(
                store,
                [{"chapter": 0, "index": 0, "suggested_target": "新译甲"}],
            )
            # 手動改一段（模擬使用者直接改章檔）
            chapter = store.load_chapter(0)
            chapter.text_segments[1].target = "手改乙"
            store.save_chapter(chapter)

            with self.assertRaises(ValueError) as ctx:
                _service(d).run(txt, apply_all=True)

            self.assertIn("过期", str(ctx.exception))
            self.assertEqual(store.load_chapter(0).text_segments[0].target, "译文甲")
            self.assertEqual(store.load_chapter(0).text_segments[1].target, "手改乙")
            self.assertEqual(_applies(store), [])  # 閘門在建目錄前 → 無 apply 目錄

    def test_chapter_filter_limits_scope_and_keeps_other_chapter_bytes(self):
        """AC5：`--chapter` 只動該章；未觸及章 byte 級不變。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            ch1_path = store.chapter_path(1)
            with open(ch1_path, "rb") as f:
                ch1_bytes = f.read()
            _record_review(
                store,
                [
                    {"chapter": 0, "index": 0, "suggested_target": "新译甲"},
                    {"chapter": 1, "index": 0, "suggested_target": "新译丙"},
                ],
            )

            outcome = _service(d).run(txt, chapter=0, apply_all=True)

            self.assertEqual(store.load_chapter(0).text_segments[0].target, "新译甲")
            with open(ch1_path, "rb") as f:
                self.assertEqual(f.read(), ch1_bytes, "未觸及的章必須 byte 級不變")
            self.assertEqual(outcome.result["summary"]["applied"], 1)
            self.assertEqual(outcome.result["scope"]["chapter"], 0)
            self.assertFalse(os.path.exists(os.path.join(outcome.run_dir, "before", "ch1.json")))

    def test_selector_returns_subset_only(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            _record_review(
                store,
                [
                    {"chapter": 0, "index": 0, "suggested_target": "新译甲"},
                    {"chapter": 0, "index": 1, "suggested_target": "新译乙"},
                    {"chapter": 1, "index": 0, "suggested_target": "新译丙"},
                ],
            )
            seen: list[list[dict]] = []

            def select(rows):
                seen.append(rows)
                return {2}

            outcome = _service(d).run(txt, select=select)

            self.assertEqual(len(seen), 1)
            self.assertEqual(len(seen[0]), 3)
            self.assertEqual(seen[0][1]["chapter"], 0)
            self.assertEqual(seen[0][1]["segment_index"], 1)
            self.assertEqual(store.load_chapter(0).text_segments[0].target, "译文甲")
            self.assertEqual(store.load_chapter(0).text_segments[1].target, "新译乙")
            self.assertEqual(store.load_chapter(1).text_segments[0].target, "译文丙")
            self.assertEqual(outcome.result["summary"]["applied"], 1)

    def test_no_selector_and_no_all_writes_zero_but_records_result(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            _record_review(store, [{"chapter": 0, "index": 0, "suggested_target": "新译甲"}])
            before_bytes = open(store.chapter_path(0), "rb").read()

            outcome = _service(d).run(txt)

            with open(store.chapter_path(0), "rb") as f:
                self.assertEqual(f.read(), before_bytes)
            self.assertEqual(outcome.result["summary"]["applied"], 0)
            self.assertEqual(_applies(store), [os.path.basename(outcome.run_dir)])

    def test_running_review_is_rejected(self):
        """AC6：running 運行的 changes 殘缺 → 拒用（run-20261025-211021 反例）。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            rid = _record_review(
                store,
                [{"chapter": 0, "index": 0, "suggested_target": "新译甲"}],
                status="running",
            )

            with self.assertRaises(ValueError) as default_ctx:
                _service(d).run(txt, apply_all=True)
            self.assertIn("completed", str(default_ctx.exception))

            with self.assertRaises(ValueError) as explicit_ctx:
                _service(d).run(txt, review_id=rid, apply_all=True)
            self.assertIn("running", str(explicit_ctx.exception))
            self.assertEqual(store.load_chapter(0).text_segments[0].target, "译文甲")
            self.assertEqual(_applies(store), [])

    def test_default_source_skips_newer_running_review(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            completed_id = _record_review(
                store,
                [{"chapter": 0, "index": 0, "suggested_target": "完成甲"}],
            )
            _record_review(
                store,
                [{"chapter": 0, "index": 1, "suggested_target": "殘缺乙"}],
                status="running",
            )

            outcome = _service(d).run(txt, apply_all=True)

            self.assertEqual(outcome.result["source_review_id"], completed_id)
            self.assertEqual(store.load_chapter(0).text_segments[0].target, "完成甲")
            self.assertEqual(store.load_chapter(0).text_segments[1].target, "译文乙")

    def test_chapter_filter_matching_chapter_scoped_review(self):
        """章級 Review：--chapter 相同章可用（subject 另比該章）。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            _record_review(
                store,
                [{"chapter": 0, "index": 0, "suggested_target": "新译甲"}],
                chapter=0,
            )

            outcome = _service(d).run(txt, chapter=0, apply_all=True)

            self.assertEqual(store.load_chapter(0).text_segments[0].target, "新译甲")
            self.assertEqual(outcome.result["summary"]["applied"], 1)

    def test_chapter_filter_rejects_other_chapter_scoped_review(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            _record_review(
                store,
                [{"chapter": 0, "index": 0, "suggested_target": "新译甲"}],
                chapter=0,
            )

            with self.assertRaises(ValueError) as ctx:
                _service(d).run(txt, chapter=1, apply_all=True)
            self.assertIn("审校范围", str(ctx.exception))

    def test_empty_changes_raises(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            _record_review(store, [])

            with self.assertRaises(ValueError) as ctx:
                _service(d).run(txt, apply_all=True)
            self.assertIn("没有修改建议", str(ctx.exception))
            self.assertEqual(_applies(store), [])

    def test_untranslated_chapter_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d, done=(0,))
            _record_review(
                store,
                [{"chapter": 1, "index": 0, "suggested_target": "新译丙"}],
            )

            with self.assertRaises(ValueError) as ctx:
                _service(d).run(txt, apply_all=True)
            self.assertIn("尚未完成翻译", str(ctx.exception))
            self.assertEqual(store.load_chapter(1).text_segments[0].target, "译文丙")

    def test_untranslated_chapter_blocks_all_writes(self):
        """status 闸是前置条件：任一将触发的章未 DONE → 零写入（不得半套用）。

        反例（修前实锤）：ch0 已 DONE 先被写入，ch1 才 raise → 半套用。
        """
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d, done=(0,))
            _record_review(
                store,
                [
                    {"chapter": 0, "index": 0, "suggested_target": "新译甲"},
                    {"chapter": 1, "index": 0, "suggested_target": "新译丙"},
                ],
            )

            with self.assertRaises(ValueError) as ctx:
                _service(d).run(txt, apply_all=True)

            self.assertIn("尚未完成翻译", str(ctx.exception))
            self.assertEqual(store.load_chapter(0).text_segments[0].target, "译文甲")
            self.assertEqual(store.load_chapter(1).text_segments[0].target, "译文丙")
            applies = _applies(store)
            self.assertEqual(len(applies), 1)  # 失败记录保留（先落盘再抛）
            result = _read_json(os.path.join(store.run_dir, "applies", applies[0], "result.json"))
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["applied"], [])


class TestReviewApplyCli(unittest.TestCase):
    def _fake_service(self, captured: dict, *, applied: int = 2):
        class FakeService:
            def __init__(self, runtime):
                captured["runtime"] = runtime

            def run(self, input_path, *, review_id, chapter, apply_all, select=None, progress=None):
                captured["review_id"] = review_id
                captured["chapter"] = chapter
                captured["apply_all"] = apply_all
                captured["select"] = select
                if select is not None:
                    rows = [
                        {
                            "chapter": 0,
                            "index": 0,
                            "segment_index": 0,
                            "current": "译文甲",
                            "suggested": "新译甲",
                            "review_result": "fixed",
                            "issue_key_count": 1,
                        },
                        {
                            "chapter": 0,
                            "index": 1,
                            "segment_index": 1,
                            "current": "译文乙",
                            "suggested": "新译乙",
                            "review_result": "fixed",
                            "issue_key_count": 0,
                        },
                    ]
                    chosen = select(rows)
                    captured["chosen"] = chosen
                    applied_n = len(chosen)
                else:
                    applied_n = applied
                return SimpleNamespace(
                    run_dir="/tmp/state/novel/applies/apply-1",
                    result={
                        "status": "succeeded",
                        "source_review_id": "review-1",
                        "summary": {
                            "applied": applied_n,
                            "skipped_idempotent": 0,
                            "change_count": applied_n,
                            "unresolved_issue_count": 3,
                        },
                    },
                    usage={"totals": {}},
                )

        return FakeService

    def test_cli_all_flag_is_non_interactive(self):
        cfg = _cfg("/tmp/state")
        captured: dict = {}
        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.cli._require_input_file"),
            patch(
                "trans_novel.pipeline.review_apply.ReviewApplyService", self._fake_service(captured)
            ),
        ):
            result = CliRunner().invoke(app, ["review-apply", "input.txt", "--all"])

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertTrue(captured["apply_all"])
        self.assertIsNone(captured["select"])
        self.assertIn("套用 2 段", result.output)
        self.assertIn("issues 3 项", result.output)
        self.assertIn("assemble", result.output)

    def test_cli_interactive_selection_with_exclusion(self):
        cfg = _cfg("/tmp/state")
        captured: dict = {}
        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.cli._require_input_file"),
            patch(
                "trans_novel.pipeline.review_apply.ReviewApplyService", self._fake_service(captured)
            ),
        ):
            result = CliRunner().invoke(
                app,
                ["review-apply", "input.txt"],
                input="1 -2\n",
            )

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertFalse(captured["apply_all"])
        self.assertEqual(captured["chosen"], {1})
        self.assertIn("套用 1 段", result.output)

    def test_cli_reject_all_applies_zero(self):
        cfg = _cfg("/tmp/state")
        captured: dict = {}
        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.cli._require_input_file"),
            patch(
                "trans_novel.pipeline.review_apply.ReviewApplyService", self._fake_service(captured)
            ),
        ):
            result = CliRunner().invoke(app, ["review-apply", "input.txt"], input="\n")

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(captured["chosen"], set())
        self.assertIn("套用 0 段", result.output)

    def test_cli_error_exits_one(self):
        cfg = _cfg("/tmp/state")

        class FailingService:
            def __init__(self, runtime):
                pass

            def run(self, input_path, **kwargs):
                raise ValueError("正文在 Review 之后已被修改")

        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.cli._require_input_file"),
            patch("trans_novel.pipeline.review_apply.ReviewApplyService", FailingService),
        ):
            result = CliRunner().invoke(app, ["review-apply", "input.txt", "--all"])

        self.assertEqual(result.exit_code, 1)
        self.assertIn("已被修改", result.output)


if __name__ == "__main__":
    unittest.main()
