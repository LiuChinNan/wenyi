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
    resolve_suggestion,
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


class TestResolveSuggestion(unittest.TestCase):
    """真書 2026-10-26 事故回歸：改寫指令不得被當成整段譯文寫入正文。"""

    def test_full_rewrite_passes(self):
        self.assertEqual(
            resolve_suggestion("勉強還穿著衣服，但背心跟熱褲把那豐滿肉感的身段刻意亮出來的少女。",
                               "勉強還算穿著衣服，但背心跟熱褲把那豐滿肉感的肢體刻意展示出來的少女。"),
            "勉強還穿著衣服，但背心跟熱褲把那豐滿肉感的身段刻意亮出來的少女。",
        )

    def test_arrow_diff_is_applied_to_current_not_written_verbatim(self):
        current = "正因如此，即便在又緊又充滿壓力的穴肉裡，滑潤度依然极好，我的雞巴順順利利地往裡鑽。"
        self.assertEqual(
            resolve_suggestion("滑潤度依然极好 → 滑潤度依然極好", current),
            current.replace("滑潤度依然极好", "滑潤度依然極好"),
        )

    def test_arrow_with_absent_left_side_is_rejected(self):
        current = "「唔唔……啊啊……人家……在跟男生親熱……」"
        self.assertIsNone(resolve_suggestion("嗯嗯……啊啊…… → 唔唔……啊啊……", current))

    def test_arrow_with_ambiguous_left_side_is_rejected(self):
        current = "唔唔，唔唔，別這樣"
        self.assertIsNone(resolve_suggestion("唔唔 → 嗯嗯", current))

    def test_arrow_without_current_is_rejected(self):
        self.assertIsNone(resolve_suggestion("A → B", None))

    def test_instruction_forms_are_rejected(self):
        current = "菜実閉著雙眼，像是在享受那沉沉地一路頂進來的雞巴觸感似的。"
        for suggestion in (
            "改為「觸感」",
            "將「菜鳥」改為「剛抵達的我」或「剛下飛機的我」",
            "（见上条合并修改）将「小跑」改为「狂奔」",
        ):
            with self.subTest(suggestion=suggestion):
                self.assertIsNone(resolve_suggestion(suggestion, current))

    def test_snippet_length_guard_rejects_short_fragment(self):
        current = "「唔嗯……唔嗯……好深……♡ 呀……不要啦，人家會發出好奇怪的聲音的……唔……好激烈……♡」"
        self.assertIsNone(resolve_suggestion("才不要啦", current))

    def test_length_guard_allows_normal_rewrite_band(self):
        current = "译文甲"
        self.assertEqual(resolve_suggestion("新译甲乙", current), "新译甲乙")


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

    def test_instructional_suggestions_are_skipped_and_counted(self):
        """事故回歸：chunk 內混入「改為「…」」指令 → 不進搶救清單，計 instructional。"""
        with tempfile.TemporaryDirectory() as run_dir:
            review_dir = os.path.join(run_dir, "reviews", _REVIEW_ID)
            _write_json(
                os.path.join(review_dir, "chunks", "r1-ch7-base0-n100.json"),
                {
                    "issues": [
                        _issue(chapter=7, index=9, suggestion="滑潤度依然极好 → 滑潤度依然極好"),
                        _issue(chapter=7, index=18, suggestion="像被陽光刺到了一樣 → 像被什麼刺到了一樣"),
                        _issue(chapter=7, index=60, suggestion="菜実一臉疑惑地發出聲音 → 菜実發出疑惑的聲音"),
                        _issue(chapter=8, index=2, suggestion="改為「觸感」"),
                        _issue(chapter=4, index=6, suggestion="將「菜鳥」改為「剛抵達的我」"),
                        _issue(chapter=9, index=1, suggestion="全新的整段譯文內容"),
                    ],
                    "dismissed": [],
                },
            )
            currents = {
                (7, 9): "正因如此，即便在又緊又充滿壓力的穴肉裡，滑潤度依然极好，我的雞巴往裡鑽。",
                (7, 18): "菜実用手擋在臉前，像被陽光刺到了一樣，抬起頭仰望我。",
                (7, 60): "菜実疑惑地輕哼了一聲，但我已經無視她，再度扭動起腰來。",
                (8, 2): "菜実閉著雙眼，像是在享受那沉沉地一路頂進來的雞巴觸感似的。",
                (4, 6): "远超日本人平均值、又粗又翹的雞巴，確實把我這個剛下飛機的菜鳥的心折得粉碎。",
                (9, 1): "舊譯文內容範例",
            }

            catalog = load_catalog(
                run_dir, _REVIEW_ID, _STARTED_AT, current_of=lambda ci, idx: currents.get((ci, idx))
            )

            # 箭頭左側不在現譯(7,60) + 「改為」(8,2) + 「將…改為」(4,6) = 3 條被判指令
            self.assertEqual(catalog.instructional, 3)
            self.assertEqual(catalog.count, 3)
            by_key = {(row["chapter"], row["index"]): row["suggested_target"] for row in catalog.changes}
            self.assertEqual(
                by_key[(7, 9)],
                "正因如此，即便在又緊又充滿壓力的穴肉裡，滑潤度依然極好，我的雞巴往裡鑽。",
            )
            self.assertNotIn((7, 60), by_key, "左側不在當前譯文 → 不能硬套")
            self.assertNotIn((8, 2), by_key)
            self.assertNotIn((4, 6), by_key)
            self.assertEqual(by_key[(9, 1)], "全新的整段譯文內容")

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
