"""RunStore.latest_review_covering 回归测试（离线）。

Oracle finding P1-2：全书 Review（``scope.chapter`` 为 None）必须被视为覆盖任意章，
而旧逻辑 ``load_latest_review_result(chapter=X)`` 因 ``None != X`` 会漏掉，导致 stale hint 错判。
本测试锁定「covering 语义」与「strict 语义」的差异。
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from trans_novel.pipeline.runstore import RunStore


def _write_review(run_dir: str, name: str, scope_chapter) -> None:
    path = os.path.join(run_dir, "reviews", name, "result.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"scope": {"chapter": scope_chapter}, "issues": []}, f)


class TestLatestReviewCovering(unittest.TestCase):
    def test_full_book_review_covers_arbitrary_chapter(self):
        with tempfile.TemporaryDirectory() as d:
            store = RunStore(d)
            # 旧：全书 Review（scope.chapter=None）
            _write_review(d, "review-0001", None)
            # 新：仅章 5 的章级 Review
            _write_review(d, "review-0002", 5)

            # covering：全书（None）覆盖章 2 -> 回传 review-0001
            covering = store.latest_review_covering(chapter=2)
            self.assertIsNotNone(covering)
            assert covering is not None
            self.assertIsNone(covering["scope"]["chapter"])

            # strict：load_latest_review_result(chapter=2) 不应回传全书记录
            # （None != 2），旧逻辑会因此漏判 stale。
            strict = store.load_latest_review_result(chapter=2)
            self.assertIsNone(strict)

    def test_chapter_level_takes_precedence_when_present(self):
        with tempfile.TemporaryDirectory() as d:
            store = RunStore(d)
            _write_review(d, "review-0001", None)  # 全书，较旧
            _write_review(d, "review-0002", 2)  # 章 2，较新
            covering = store.latest_review_covering(chapter=2)
            assert covering is not None
            self.assertEqual(covering["scope"]["chapter"], 2)


if __name__ == "__main__":
    unittest.main()
