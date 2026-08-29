"""PolishRunStore / StageRun 基底测试（离线）。

PolishRunStore 是章节级 polish（mutation stage）的运行记录：
目录 polishes/polish-<ts>/，含 before/、after/、result.json、
events.jsonl、usage.json。before 是覆写正文前唯一回滚源。
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from trans_novel.pipeline.polish_run import PolishOutcome, PolishRunStore


def _chapter_dict(index: int = 3, targets=("译文甲", "译文乙")) -> dict:
    """构造一个可直接序列化的整章字典（镜像 Chapter.to_dict）。"""
    return {
        "index": index,
        "title": "第三章",
        "segments": [
            {
                "index": i,
                "source": f"源文{i}",
                "kind": "text",
                "target": target,
                "anchor": f"tn{index}_{i}",
                "resource_href": None,
                "cont": False,
                "meta": {},
            }
            for i, target in enumerate(targets)
        ],
        "href": None,
        "template": None,
        "meta": {},
    }


class TestPolishRunStoreDir(unittest.TestCase):
    def test_run_dir_created_under_polishes_with_stamp(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PolishRunStore(directory)

            self.assertTrue(os.path.isdir(store.run_dir))
            self.assertTrue(
                store.run_dir.startswith(os.path.join(directory, "polishes", "polish-"))
            )
            self.assertNotIn(":", os.path.basename(store.run_dir))
            self.assertEqual(store.polish_id, os.path.basename(store.run_dir))

    def test_equal_timestamps_never_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            moment = datetime(2026, 7, 27, 12, 30, tzinfo=timezone.utc)
            first = PolishRunStore(directory, now=moment)
            second = PolishRunStore(directory, now=moment)

            self.assertNotEqual(first.run_dir, second.run_dir)
            self.assertTrue(os.path.isdir(first.run_dir))
            self.assertTrue(os.path.isdir(second.run_dir))


class TestPolishRunStoreLifecycle(unittest.TestCase):
    def test_start_writes_before_snapshot_and_running_result(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PolishRunStore(directory)
            store.start(chapter=3, before=_chapter_dict())

            before = json.loads(Path(store.before_path).read_text(encoding="utf-8"))
            self.assertEqual(before["index"], 3)
            self.assertEqual(before["segments"][0]["target"], "译文甲")

            result = json.loads(Path(store.run_dir, "result.json").read_text(encoding="utf-8"))
            self.assertEqual(result["status"], "running")
            self.assertEqual(result["termination"], "not_started")
            self.assertEqual(result["scope"], {"chapter": 3})
            self.assertEqual(result["polish_id"], store.polish_id)
            self.assertIn("started_at", result)

    def test_write_after_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PolishRunStore(directory)
            store.start(chapter=3, before=_chapter_dict())
            store.write_after(_chapter_dict(targets=("润色甲", "润色乙")))

            saved = json.loads(Path(store.after_path).read_text(encoding="utf-8"))
            self.assertEqual(saved["segments"][0]["target"], "润色甲")

    def test_finish_writes_final_result_with_digests(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PolishRunStore(directory)
            store.start(chapter=3, before=_chapter_dict())
            store.write_after(_chapter_dict(targets=("润色甲", "润色乙")))
            result = store.finish(
                status="succeeded",
                termination="complete",
                summary={"segment_count": 2},
                subject_content_digest="digest-ch",
                context_content_digest="digest-book",
            )

            self.assertEqual(result["status"], "succeeded")
            self.assertEqual(result["termination"], "complete")
            self.assertEqual(result["scope"], {"chapter": 3})
            self.assertEqual(result["content_digests"]["subject"], "digest-ch")
            self.assertEqual(result["content_digests"]["context"], "digest-book")
            self.assertIn("finished_at", result)
            self.assertNotIn("error", result)

            saved = json.loads(Path(store.run_dir, "result.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["status"], "succeeded")
            self.assertEqual(saved["scope"], {"chapter": 3})

    def test_finish_with_error_records_error(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PolishRunStore(directory)
            store.start(chapter=3, before=_chapter_dict())
            result = store.finish(
                status="failed",
                termination="error",
                summary={"segment_count": 0},
                subject_content_digest="",
                context_content_digest="",
                error={"code": "polish_mismatch", "message": "段数不符"},
            )

            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["error"]["code"], "polish_mismatch")


class TestPolishRunStoreEventsAndUsage(unittest.TestCase):
    def test_events_are_structured_jsonl_with_sequence(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PolishRunStore(directory)
            store.start(chapter=3, before=_chapter_dict())
            store.finish(
                status="succeeded",
                termination="complete",
                summary={"segment_count": 2},
                subject_content_digest="c",
                context_content_digest="b",
            )

            events = [
                json.loads(line)
                for line in Path(store.run_dir, "events.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
            ]
            self.assertEqual(
                [event["event"] for event in events],
                ["polish_started", "polish_finished"],
            )
            self.assertEqual([event["seq"] for event in events], [1, 2])
            self.assertTrue(all("ts" in event for event in events))
            self.assertTrue(all(event["polish_id"] == store.polish_id for event in events))
            self.assertTrue(all(event["chapter"] == 3 for event in events))

    def test_save_usage_writes_usage_json_and_event(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PolishRunStore(directory)
            store.start(chapter=3, before=_chapter_dict())
            store.save_usage(
                {
                    "totals": {"prompt_tokens": 10, "completion_tokens": 5},
                    "by_tier": {},
                    "by_stage": {},
                }
            )

            usage = json.loads(Path(store.run_dir, "usage.json").read_text(encoding="utf-8"))
            self.assertEqual(usage["totals"]["prompt_tokens"], 10)

            events = [
                json.loads(line)
                for line in Path(store.run_dir, "events.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
            ]
            recorded = next(event for event in events if event["event"] == "polish_usage_recorded")
            self.assertEqual(recorded["prompt_tokens"], 10)


class TestPolishOutcome(unittest.TestCase):
    def test_holds_result_with_scope_and_content_digests(self):
        outcome = PolishOutcome(
            run_dir="/tmp/run",
            result={
                "status": "succeeded",
                "scope": {"chapter": 3},
                "content_digests": {"subject": "digest-ch", "context": "digest-book"},
            },
            usage={"totals": {}},
        )
        self.assertEqual(outcome.run_dir, "/tmp/run")
        self.assertEqual(outcome.result["scope"], {"chapter": 3})
        self.assertEqual(outcome.result["content_digests"]["subject"], "digest-ch")
        self.assertEqual(outcome.result["content_digests"]["context"], "digest-book")


if __name__ == "__main__":
    unittest.main()
