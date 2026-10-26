"""review_salvage（抢救通道解析）单元测试。

覆盖 prd.md：
- AC1 残料解析（rounds/final 优先、chunks fallback）
- AC3 仲裁驳回（dismissed）不得复活
- AC4 同位置冲突取 review_round 较大者并计数
- 型别守门（畸形条目 → invalid，不静默改座标）
- fail-soft：缺档／坏档／非 list → 空 catalog
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from trans_novel.pipeline.review_salvage import (
    SALVAGED_RESULT,
    load_catalog,
    salvageable_count,
)

_REVIEW_ID = "review-20261025-155503-220690"
_STARTED_AT = "2026-10-25T15:55:03.220690+08:00"


def _write_json(path: str, data) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False)


def _issue(**overrides) -> dict:
    base = {
        "chapter": 0,
        "index": 1,
        "type": "mistranslation",
        "detail": "理由",
        "suggestion": "新译",
        "candidate_id": "r1-ch0-base0-candidate1",
        "review_round": 1,
    }
    base.update(overrides)
    return base


class TestReviewSalvageCatalog(unittest.TestCase):
    def test_empty_review_dir_returns_empty_catalog(self):
        with tempfile.TemporaryDirectory() as run_dir:
            catalog = load_catalog(run_dir, _REVIEW_ID, _STARTED_AT)

            self.assertEqual(catalog.count, 0)
            self.assertEqual(catalog.source, "")
            self.assertEqual(salvageable_count(run_dir, _REVIEW_ID, _STARTED_AT), 0)

    def test_chunks_issues_become_salvaged_changes(self):
        """AC1：chunks 的 initial_issues → change 行（旧格式基線走快照鏈）。"""
        with tempfile.TemporaryDirectory() as run_dir:
            review_dir = os.path.join(run_dir, "reviews", _REVIEW_ID)
            _write_json(
                os.path.join(review_dir, "chunks", "r1-ch0-base0-n10.json"),
                {"issues": [], "initial_issues": [_issue()], "dismissed": []},
            )

            catalog = load_catalog(run_dir, _REVIEW_ID, _STARTED_AT)

            self.assertEqual(catalog.source, "chunks")
            self.assertEqual(catalog.count, 1)
            row = catalog.changes[0]
            self.assertEqual((row["chapter"], row["index"]), (0, 1))
            self.assertEqual(row["suggested_target"], "新译")
            self.assertIsNone(row["base_target"], "抢救行无竞品基线 → 快照链回推")
            self.assertEqual(row["review_result"], SALVAGED_RESULT)
            self.assertEqual(row["issue_keys"], ["r1-ch0-base0-candidate1"])
            self.assertEqual(row["review_started_at"], _STARTED_AT)

    def test_rounds_final_takes_precedence_over_chunks(self):
        with tempfile.TemporaryDirectory() as run_dir:
            review_dir = os.path.join(run_dir, "reviews", _REVIEW_ID)
            _write_json(
                os.path.join(review_dir, "chunks", "r1-ch0-base0-n10.json"),
                {"initial_issues": [_issue(suggestion="chunk 版")], "dismissed": []},
            )
            _write_json(
                os.path.join(review_dir, "rounds", "final", "initial_issues.json"),
                [_issue(suggestion="final 版")],
            )

            catalog = load_catalog(run_dir, _REVIEW_ID, _STARTED_AT)

            self.assertEqual(catalog.source, "rounds_final")
            self.assertEqual(catalog.changes[0]["suggested_target"], "final 版")

    def test_chunks_dedupe_identical_issues(self):
        with tempfile.TemporaryDirectory() as run_dir:
            review_dir = os.path.join(run_dir, "reviews", _REVIEW_ID)
            for name in ("r1-ch0-base0-n10.json", "r1-ch0-base0-n10-copy.json"):
                _write_json(
                    os.path.join(review_dir, "chunks", name),
                    {"initial_issues": [_issue()], "issues": []},
                )

            catalog = load_catalog(run_dir, _REVIEW_ID, _STARTED_AT)

            self.assertEqual(catalog.count, 1, "同 (章,位置,理由) 只收一條")

    def test_dismissed_candidates_never_revived(self):
        """AC3：仲裁驳回的候选（依 candidate_id）不得出现在抢救行。"""
        with tempfile.TemporaryDirectory() as run_dir:
            review_dir = os.path.join(run_dir, "reviews", _REVIEW_ID)
            _write_json(
                os.path.join(review_dir, "chunks", "r1-ch0-base0-n10.json"),
                {
                    "initial_issues": [_issue(), _issue(index=2, candidate_id="c2")],
                    "dismissed": [],
                },
            )
            _write_json(
                os.path.join(review_dir, "rounds", "final", "dismissed_issues.json"),
                [_issue()],
            )

            catalog = load_catalog(run_dir, _REVIEW_ID, _STARTED_AT)

            self.assertEqual([row["index"] for row in catalog.changes], [2])

    def test_dismissed_matched_by_position_and_detail_without_candidate_id(self):
        with tempfile.TemporaryDirectory() as run_dir:
            review_dir = os.path.join(run_dir, "reviews", _REVIEW_ID)
            issue = _issue()
            issue.pop("candidate_id")
            _write_json(
                os.path.join(review_dir, "chunks", "r1-ch0-base0-n10.json"),
                {"initial_issues": [issue], "dismissed": [_issue()]},
            )

            catalog = load_catalog(run_dir, _REVIEW_ID, _STARTED_AT)

            self.assertEqual(catalog.count, 0)

    def test_malformed_issues_are_counted_invalid(self):
        with tempfile.TemporaryDirectory() as run_dir:
            review_dir = os.path.join(run_dir, "reviews", _REVIEW_ID)
            _write_json(
                os.path.join(review_dir, "chunks", "r1-ch0-base0-n10.json"),
                {
                    "initial_issues": [
                        _issue(suggestion="   "),  # 空建议
                        _issue(index="2"),  # 非 int
                        _issue(index=True),  # bool 不算 int
                        _issue(chapter=None),  # 缺章
                        "not-a-dict",
                        _issue(index=5),  # 唯一有效
                    ],
                    "dismissed": [],
                },
            )

            catalog = load_catalog(run_dir, _REVIEW_ID, _STARTED_AT)

            self.assertEqual([row["index"] for row in catalog.changes], [5])
            self.assertEqual(catalog.invalid, 4, "非 dict 條目直接跳過（不計 invalid）")

    def test_same_position_conflict_keeps_higher_round_and_counts(self):
        """AC4：同 (章,位置) 不同建议 → 留 review_round 大者，冲突计 1。"""
        with tempfile.TemporaryDirectory() as run_dir:
            review_dir = os.path.join(run_dir, "reviews", _REVIEW_ID)
            _write_json(
                os.path.join(review_dir, "chunks", "r1-ch0-base0-n10.json"),
                {
                    "initial_issues": [
                        _issue(suggestion="旧版", review_round=1, candidate_id="old"),
                        _issue(suggestion="新版", review_round=2, candidate_id="new"),
                    ],
                    "dismissed": [],
                },
            )

            catalog = load_catalog(run_dir, _REVIEW_ID, _STARTED_AT)

            self.assertEqual(catalog.count, 1)
            self.assertEqual(catalog.changes[0]["suggested_target"], "新版")
            self.assertEqual(catalog.changes[0]["issue_keys"], ["new"])
            self.assertEqual(catalog.conflicts, 1)

    def test_same_position_same_suggestion_is_not_a_conflict(self):
        with tempfile.TemporaryDirectory() as run_dir:
            review_dir = os.path.join(run_dir, "reviews", _REVIEW_ID)
            _write_json(
                os.path.join(review_dir, "chunks", "r1-ch0-base0-n10.json"),
                {
                    "initial_issues": [_issue(), _issue()],
                    "dismissed": [],
                },
            )

            catalog = load_catalog(run_dir, _REVIEW_ID, _STARTED_AT)

            self.assertEqual(catalog.conflicts, 0)
            self.assertEqual(catalog.count, 1)

    def test_corrupt_and_non_list_files_are_skipped(self):
        with tempfile.TemporaryDirectory() as run_dir:
            review_dir = os.path.join(run_dir, "reviews", _REVIEW_ID)
            chunk_dir = os.path.join(review_dir, "chunks")
            os.makedirs(chunk_dir)
            with open(os.path.join(chunk_dir, "broken.json"), "w", encoding="utf-8") as handle:
                handle.write("{not json")
            _write_json(os.path.join(chunk_dir, "shape.json"), {"initial_issues": "oops"})
            _write_json(os.path.join(review_dir, "rounds", "final", "initial_issues.json"), {})

            catalog = load_catalog(run_dir, _REVIEW_ID, _STARTED_AT)

            self.assertEqual(catalog.count, 0)
            self.assertEqual(catalog.invalid, 0)

    def test_initial_issues_use_chunk_relative_index_plus_base(self):
        """真書語義：``initial_issues`` 的 index 是 chunk 內相對位置 → 加 base。"""
        with tempfile.TemporaryDirectory() as run_dir:
            review_dir = os.path.join(run_dir, "reviews", _REVIEW_ID)
            raw = _issue(index=0)
            raw.pop("chapter")  # 模型原吐沒有 chapter（檔名帶）
            raw.pop("candidate_id")
            _write_json(
                os.path.join(review_dir, "chunks", "r1-ch2-base156-n46.json"),
                {"initial_issues": [raw], "dismissed": []},
            )

            catalog = load_catalog(run_dir, _REVIEW_ID, _STARTED_AT)

            row = catalog.changes[0]
            self.assertEqual((row["chapter"], row["index"]), (2, 156))

    def test_processed_issues_take_precedence_and_are_already_absolute(self):
        """``issues``（帶 candidate_id）已是絕對位置 → 不重複加 base。"""
        with tempfile.TemporaryDirectory() as run_dir:
            review_dir = os.path.join(run_dir, "reviews", _REVIEW_ID)
            _write_json(
                os.path.join(review_dir, "chunks", "r1-ch2-base156-n46.json"),
                {
                    "initial_issues": [_issue(index=0, suggestion="原吐版")],
                    "issues": [_issue(index=156, suggestion="後處理版")],
                    "dismissed": [],
                },
            )

            catalog = load_catalog(run_dir, _REVIEW_ID, _STARTED_AT)

            self.assertEqual(catalog.count, 1)
            self.assertEqual(catalog.changes[0]["index"], 156)
            self.assertEqual(catalog.changes[0]["suggested_target"], "後處理版")

    def test_synthetic_key_when_candidate_id_missing(self):
        with tempfile.TemporaryDirectory() as run_dir:
            review_dir = os.path.join(run_dir, "reviews", _REVIEW_ID)
            issue = _issue(chapter=3, index=7)
            issue.pop("candidate_id")
            _write_json(
                os.path.join(review_dir, "chunks", "r1-ch3-base0-n10.json"),
                {"initial_issues": [issue], "dismissed": []},
            )

            catalog = load_catalog(run_dir, _REVIEW_ID, _STARTED_AT)

            self.assertEqual(catalog.changes[0]["issue_keys"], ["salvage:ch3:7"])


if __name__ == "__main__":
    unittest.main()
