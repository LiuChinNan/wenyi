"""review-apply 命令测试（离线）。

覆盖（对照 prd.md Acceptance Criteria）：
- AC1 幂等：``suggested_target`` == 現行 target 的段 0 寫入且計數正確。
- AC2 逐段新鲜度闸（2026-10-26 task ``10-26-review-apply-segment-gate``）：
  ``current == base_target`` 可套、``== suggested`` 冪等、人工已改段 →
  ``stale_skipped`` 静默跳过计数（不列行、零写入）；套用某章后同 review
  其他章仍可用（冻結杀除）。
- AC3 舊格式記錄（無 ``base_target``）→ 由 ``applies/`` 快照鏈回推基線：
  未經 post-review apply 動過 → 可套用；被動過 → 用該 apply 的 before 快照值
  比對；快照/記錄缺失或 Review 缺 ``started_at`` → 才計 ``stale_skipped``
  （fail-soft，訊息註明原因）。
- AC4 選號：``1,2 3-5`` / ``1-31 -11`` / ``a -5`` / ``r`` / 回車的
  selected / excluded 折算（``parse_selection`` 決定性測試）+ CLI 交互輸入。
- AC5 快照：被改章的 before 快照存在，且 diff 只含 ``target``。
- AC6 最小寫入：未選段 / 未觸章 byte 級不變；``polished`` / source 不動。
- AC7 來源閘（2026-10-26 起 status-agnostic）：任何 status 的 review 只要含
  ``changes`` 即可套用（running/failed 亦然）；未完成者被剔的唯一理由是
  「沒有修改建議」並附真實狀態，菜單對非 completed 來源打「未完成」標記。
- AC8 尾訊息拆分：過期段若現值命中**別源**建議 → 另計 ``stale_superseded``，
  尾訊息呈現「過期跳過 N 段（其中 M 段已被較新建議取代）」；寫入決策不變。
- AC9 未解問題措辭（2026-10-28）：來源 Review 最終輪沒拿到改寫的項 →
  ``summary.unresolved_issues`` 帶座標與理由/建議，終端列成「在來源 Review 就沒
  拿到改写」獨立段（舊措辭「未触及未解 issues N 项仍需 review」會被讀成套用跳過）。

座標契約：``changes[].index`` 是 Review 側 ``enumerate(text_segments)`` 的
位置，不是 ``Segment.index`` 欄位。
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from typer.testing import CliRunner

from tests.sample_data import write_sample_txt
from trans_novel.cli import app
from trans_novel.config import Config
from trans_novel.ingest.models import Chapter, Document, Segment
from trans_novel.nlp.grep import parse_selection
from trans_novel.pipeline.review_apply import (
    ReviewApplyService,
    ReviewCandidate,
    parse_chapter_ranges,
)
from trans_novel.pipeline.runstore import STATUS_DONE, RunStore, review_content_digest
from trans_novel.pipeline.runtime import PipelineRuntime
from trans_novel.review.run_store import ReviewRunStore

_STAMP_BASE = datetime(2026, 10, 26, 0, 0, 0, tzinfo=None).astimezone()


def _stamp(offset: int) -> datetime:
    """生成递増的时间戳（review 目录名 = stamp，排序 SSOT 依赖它）。"""
    return _STAMP_BASE + timedelta(seconds=offset)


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
    now: datetime | None = None,
    with_base: bool = True,
) -> str:
    """按正式路径写一条 Review record（digest 由 SSOT 函数算），返回 review_id。

    ``now`` 控制目录时间戳（合并测试需要确定的 stamp 先后，``newer-win`` 依赖它）。
    ``with_base`` 模拟管线 R1：为每条 change 补 ``base_target`` = 记录当时该段的
    正式译文（``_review_net_changes`` 的 baseline）；``False`` 则写成**旧格式**
    记录（无该字段 → apply 视作过期，见 AC3）。
    """
    loaded = [store.load_chapter(item["index"]) for item in store.load_manifest()["chapters"]]
    review_chapters = [c for c in loaded if c.index == chapter] if chapter is not None else loaded
    changes = [dict(change) for change in changes]
    if with_base:
        by_index = {item.index: item for item in loaded}
        for change in changes:
            if "base_target" in change:
                continue
            chapter_obj = by_index.get(change.get("chapter"))
            pos = change.get("index")
            if chapter_obj is None or not isinstance(pos, int) or isinstance(pos, bool):
                continue
            if not 0 <= pos < len(chapter_obj.text_segments):
                continue
            change["base_target"] = chapter_obj.text_segments[pos].target or ""
    debug = ReviewRunStore(store.run_dir, now=now)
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


def _write_salvage_issues(
    store: RunStore,
    review_id: str,
    issues: list[dict],
    *,
    dismissed: list[dict] | None = None,
    chunk: str = "r1-ch0-base0-n2",
) -> None:
    """在既有 review 目錄塞入殘料（模擬中斷：chunks 有 issues、result.json 零 changes）。

    ``ReviewRunStore`` 只在 ``finish`` 寫 ``changes``，故 running/failed 記錄的
    ``changes`` 恆為空——這正是 salvage 要處理的形狀。
    """
    chunk_dir = os.path.join(store.run_dir, "reviews", review_id, "chunks")
    os.makedirs(chunk_dir, exist_ok=True)
    _write_json(
        os.path.join(chunk_dir, f"{chunk}.json"),
        {"issues": [], "initial_issues": list(issues), "dismissed": list(dismissed or [])},
    )


def _salvage_issue(**overrides) -> dict:
    """構造一條 chunk 內的 issue（欄位同真書 chunks/*.json）。"""
    issue = {
        "chapter": 0,
        "index": 0,
        "type": "mistranslation",
        "detail": "理由",
        "suggestion": "新译甲",
        "candidate_id": "r1-ch0-base0-candidate0",
        "review_round": 1,
    }
    issue.update(overrides)
    return issue


def _patch_review_result(store: RunStore, review_id: str, **fields) -> None:
    """就地改寫既有 Review record（模擬未完成卻已有 changes 的來源）。

    ``ReviewRunStore.finish`` 是 ``changes`` 唯一的正式寫入點，所以「status 非
    completed 但含 changes」的記錄只能靠改寫 fixture 造出來——這正是來源閘
    改為 status-agnostic 後要支援的形狀（AC1/AC2）。
    """
    path = os.path.join(store.run_dir, "reviews", review_id, "result.json")
    data = _read_json(path)
    data.update(fields)
    _write_json(path, data)


def _applies(store: RunStore) -> list[str]:
    root = os.path.join(store.run_dir, "applies")
    if not os.path.isdir(root):
        return []
    return sorted(os.listdir(root))


def _read_json(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _write_json(path: str, data) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)


def _drop_started_at(store: RunStore, review_id: str) -> None:
    """把 Review record 的 ``started_at`` 拿掉（模拟更早期格式 / 损坏记录）。"""
    path = os.path.join(store.reviews_dir, review_id, "result.json")
    data = _read_json(path)
    data.pop("started_at", None)
    _write_json(path, data)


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
            self.assertEqual(result["scope"], {"chapter": None, "chapters": None})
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

    def test_summary_lists_source_issues_without_rewrite(self):
        """AC9：``unresolved_issues`` = 來源 ``result.json["issues"]`` 的緊湊行。

        座標（``chapter``/``index``）歸一為 int；``detail``/``suggestion`` 全量
        保留（LLM 產出不因長度丟棄）。
        """
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            long_detail = "引號缺失" + "詳" * 200
            rid = _record_review(
                store,
                [
                    {
                        "chapter": 0,
                        "index": 0,
                        "suggested_target": "新译甲",
                        "issue_keys": ["k1"],
                        "review_result": "fixed",
                    },
                ],
                issues=[
                    {
                        # 真書欄位座標是字串（ch14 seg96），且沒有對應 change。
                        "issue_key": "k2",
                        "chapter": "1",
                        "index": "0",
                        "type": "missing",
                        "detail": long_detail,
                        "suggestion": "补上引號",
                    }
                ],
            )

            summary = _service(d).run(txt, apply_all=True).result["summary"]

            self.assertEqual(summary["unresolved_issue_count"], 1)
            self.assertEqual(
                summary["unresolved_issues"],
                [
                    {
                        "review_id": rid,
                        "chapter": 1,
                        "segment_index": 0,
                        "type": "missing",
                        "detail": long_detail,
                        "suggestion": "补上引號",
                    }
                ],
            )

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

    def test_manually_edited_segment_is_stale_skipped(self):
        """AC2（逐段闸）：人工已改段 → ``stale_skipped`` 计数、不列行、零写入。

        全書 digest 闸时代这里会整批拒绝（含未动段）；2026-10-26 起只冻结
        那一段：同批其他段照套。
        """
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            _record_review(
                store,
                [
                    {"chapter": 0, "index": 0, "suggested_target": "新译甲"},
                    {"chapter": 0, "index": 1, "suggested_target": "新译乙"},
                ],
            )
            # 人工改掉 seg1（偏离 base_target），seg0 未动
            chapter = store.load_chapter(0)
            chapter.text_segments[1].target = "手改乙"
            store.save_chapter(chapter)

            rows_seen: list[list[dict]] = []

            def select(rows):
                rows_seen.append(rows)
                return set(range(1, len(rows) + 1))

            outcome = _service(d).run(txt, select=select)

            # 过期段不列行、不写入
            self.assertEqual(len(rows_seen[0]), 1)
            self.assertEqual(rows_seen[0][0]["index"], 0)
            self.assertEqual(store.load_chapter(0).text_segments[1].target, "手改乙")
            self.assertEqual(store.load_chapter(0).text_segments[0].target, "新译甲")
            summary = outcome.result["summary"]
            self.assertEqual(summary["applied"], 1)
            self.assertEqual(summary["stale_skipped"], 1)
            self.assertEqual(summary["stale_superseded"], 0, "人工改的不算被取代")
            self.assertEqual(summary["skipped_idempotent"], 0)

    def test_stale_row_superseded_by_newer_source_is_counted(self):
        """尾訊息拆分：過期段現值 == 別源建議 → 另計 ``stale_superseded``。

        跨批情境：先套了較新 review 的建議（seg0 = 「新版甲」），再回頭套較舊的
        review——舊源 seg0 判過期（現值已非它的 base），但現值正是別源的建議，
        故尾訊息要拆出「已被较新建议取代」，與「人為改壞」區分。寫入決策不變：
        該段不寫，其他段照套。
        """
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            older = _record_review(
                store,
                [
                    {"chapter": 0, "index": 0, "suggested_target": "旧版甲"},
                    {"chapter": 0, "index": 1, "suggested_target": "旧版乙"},
                ],
                now=_stamp(1),
            )
            newer = _record_review(
                store,
                [{"chapter": 0, "index": 0, "suggested_target": "新版甲"}],
                now=_stamp(2),
            )
            # 先套較新源（單源直通，避免 --all 把舊源的 seg1 一併套掉）
            _service(d).run(txt, review_id=newer, apply_all=True)
            self.assertEqual(store.load_chapter(0).text_segments[0].target, "新版甲")

            outcome = _service(d).run(txt, review_id=older, apply_all=True)

            summary = outcome.result["summary"]
            self.assertEqual(summary["applied"], 1)
            self.assertEqual(summary["stale_skipped"], 1)
            self.assertEqual(summary["stale_superseded"], 1)
            self.assertEqual(store.load_chapter(0).text_segments[0].target, "新版甲")
            self.assertEqual(store.load_chapter(0).text_segments[1].target, "旧版乙")

    def test_all_stale_superseded_message_breaks_down_count(self):
        """AC2：全數過期且都被取代 → ValueError 訊息含「已被较新建议取代」。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            older = _record_review(
                store, [{"chapter": 0, "index": 0, "suggested_target": "旧版甲"}], now=_stamp(1)
            )
            newer = _record_review(
                store, [{"chapter": 0, "index": 0, "suggested_target": "新版甲"}], now=_stamp(2)
            )
            _service(d).run(txt, review_id=newer, apply_all=True)

            with self.assertRaises(ValueError) as ctx:
                _service(d).run(txt, review_id=older, apply_all=True)

            message = str(ctx.exception)
            self.assertIn("过期跳过 1 段", message)
            self.assertIn("其中 1 段已被较新建议取代", message)
            self.assertEqual(store.load_chapter(0).text_segments[0].target, "新版甲")

    def test_in_lock_recheck_flips_row_to_stale_after_concurrent_edit(self):
        """兩層闸：選號期間正文被改 → 鎖內复核判過期、不寫入（計 ``stale_skipped``）。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            _record_review(store, [{"chapter": 0, "index": 0, "suggested_target": "新译甲"}])

            def select(rows):
                # 模擬選號期間的外部改動（人工編輯 / 另一個進程）
                chapter_obj = store.load_chapter(0)
                chapter_obj.text_segments[0].target = "手改甲"
                store.save_chapter(chapter_obj)
                return {1}

            outcome = _service(d).run(txt, select=select)

            self.assertEqual(store.load_chapter(0).text_segments[0].target, "手改甲")
            summary = outcome.result["summary"]
            self.assertEqual(summary["applied"], 0)
            self.assertEqual(summary["stale_skipped"], 1)
            self.assertFalse(
                os.path.exists(os.path.join(outcome.run_dir, "before", "ch0.json")),
                "零寫入的章不得留 before 快照",
            )

    def test_all_segments_stale_raises_with_counts_and_no_dir(self):
        """AC2/AC4：全部过期 → ValueError 含三态计数、不建 apply 目录、零写入。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            _record_review(
                store,
                [{"chapter": 0, "index": 0, "suggested_target": "新译甲"}],
            )
            chapter = store.load_chapter(0)
            chapter.text_segments[0].target = "手改甲"
            store.save_chapter(chapter)

            with self.assertRaises(ValueError) as ctx:
                _service(d).run(txt, apply_all=True)

            message = str(ctx.exception)
            self.assertIn("没有可套用的修改建议", message)
            self.assertIn("过期跳过 1 段", message)
            self.assertIn("幂等跳过 0 段", message)
            self.assertEqual(store.load_chapter(0).text_segments[0].target, "手改甲")
            self.assertEqual(_applies(store), [])  # 閘門在建目錄前 → 無 apply 目錄

    def test_legacy_record_without_base_target_stays_applicable(self):
        """AC（支援舊格式）：無 base_target 且無 post-review apply → 回推為可套用。

        舊語義是整批 stale（真書 8 條舊記錄全作廢）；快照鏈回推下「自審校以來
        未經 apply 動過」⇒ base 即現值 ⇒ 仍可套用（fail-soft 才有意義）。
        """
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            _record_review(
                store,
                [
                    {"chapter": 0, "index": 0, "suggested_target": "新译甲"},
                    {"chapter": 0, "index": 1, "suggested_target": "新译乙"},
                ],
                with_base=False,
            )

            outcome = _service(d).run(txt, apply_all=True)

            self.assertEqual(store.load_chapter(0).text_segments[0].target, "新译甲")
            self.assertEqual(store.load_chapter(0).text_segments[1].target, "新译乙")
            self.assertEqual(outcome.result["summary"]["applied"], 2)
            self.assertEqual(outcome.result["summary"]["stale_skipped"], 0)

    def test_all_idempotent_raises_with_counts_and_no_dir(self):
        """AC4：全部冪等 → ValueError 含冪等計數、不建 apply 目錄。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            _record_review(
                store,
                [
                    {"chapter": 0, "index": 0, "suggested_target": "译文甲"},
                    {"chapter": 0, "index": 1, "suggested_target": "译文乙"},
                ],
            )

            with self.assertRaises(ValueError) as ctx:
                _service(d).run(txt, apply_all=True)

            message = str(ctx.exception)
            self.assertIn("过期跳过 0 段", message)
            self.assertIn("幂等跳过 2 段", message)
            self.assertEqual(_applies(store), [])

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

    def test_running_review_without_changes_is_excluded_by_changes_gate(self):
        """AC3：status 不再是閘——running 記錄被剔的理由是「沒有修改建議」+ 真實狀態。

        Review 只在 finish 時把 ``changes`` 寫進 ``result.json``，所以未完成的
        記錄必然零 changes；狀態只影響用戶可見的理由措辭與菜單標記。
        """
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
            message = str(default_ctx.exception)
            self.assertIn("没有修改建议", message)
            self.assertIn("未跑完即中止", message)
            self.assertNotIn("仅 completed", message)

            with self.assertRaises(ValueError) as explicit_ctx:
                _service(d).run(txt, review_id=rid, apply_all=True)
            explicit = str(explicit_ctx.exception)
            self.assertIn("changes 为空", explicit)
            self.assertIn("running", explicit)
            self.assertEqual(store.load_chapter(0).text_segments[0].target, "译文甲")
            self.assertEqual(_applies(store), [])

    def test_running_review_with_changes_is_applyable(self):
        """AC1：status 不參與判定——running 記錄只要含 changes 即可套用寫回。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            rid = _record_review(store, [], status="running")
            _patch_review_result(
                store,
                rid,
                changes=[
                    {
                        "chapter": 0,
                        "index": 0,
                        "suggested_target": "新译甲",
                        "base_target": "译文甲",
                    }
                ],
            )

            outcome = _service(d).run(txt, review_id=rid, apply_all=True)

            self.assertEqual(store.load_chapter(0).text_segments[0].target, "新译甲")
            self.assertEqual(outcome.result["source_review_id"], rid)
            self.assertEqual(outcome.result["summary"]["applied"], 1)

    def test_failed_review_with_changes_is_applyable(self):
        """AC2：failed 記錄同樣可套用（失敗只代表該輪中止，不代表 changes 無效）。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            rid = _record_review(store, [], status="running")
            _patch_review_result(
                store,
                rid,
                status="failed",
                termination="error",
                changes=[
                    {
                        "chapter": 0,
                        "index": 1,
                        "suggested_target": "新译乙",
                        "base_target": "译文乙",
                    }
                ],
            )

            viable, salvageable, excluded = _service(d)._list_candidates(store)

            self.assertEqual([row.review_id for row in viable], [rid])
            self.assertEqual(excluded, [])
            outcome = _service(d).run(txt, apply_all=True)
            self.assertEqual(store.load_chapter(0).text_segments[1].target, "新译乙")
            self.assertEqual(outcome.result["summary"]["applied"], 1)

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


class TestLegacySnapshotChain(unittest.TestCase):
    """旧格式 Review（``changes[]`` 无 ``base_target``）的 base 回推（快照链）。

    契约（design.md「舊記錄— 快照鏈重建」）：apply 只 mutate ``applied[]`` 列到的
    段并留 ``before/ch<N>.json`` + ``finished_at``，故：

    1. 无 post-review apply 动过该段 → base = 当前值 → 可套用；
    2. 有 → base = 最后一次动过它那次 apply 的 before 值；
    3. 快照/记录缺失、Review 缺 ``started_at`` → 无法核对 → ``stale_skipped``
       并注明原因（fail-soft，不半套用、不炸）。
    """

    @staticmethod
    def _apply_through_new_review(
        directory: str,
        txt: str,
        store: RunStore,
        change: dict,
    ):
        """用一条新格式 Review 真的跑一次 apply，留下真实的快照链。"""
        newer = _record_review(store, [change])
        return _service(directory).run(txt, review_id=newer, apply_all=True)

    def test_each_source_uses_its_own_started_at_cutoff(self):
        """多源合併：舊格式行必須按**各自來源**的 ``started_at`` 判 apply 時序。

        反例（單一 chain 的實作）：兩條舊格式源共用較舊來源的 cutoff → 較新源
        被套用前就已存在的 apply 誤判成「審校後動過」→ 過期誤報。
        """
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            older = _record_review(
                store,
                [{"chapter": 0, "index": 0, "suggested_target": "新译甲"}],
                with_base=False,
            )
            # 兩條舊格式源之間夾一次 apply（動 seg1），之後才有較新的舊格式源
            self._apply_through_new_review(
                d, txt, store, {"chapter": 0, "index": 1, "suggested_target": "中间乙"}
            )
            newer = _record_review(
                store,
                [{"chapter": 0, "index": 1, "suggested_target": "新译乙"}],
                with_base=False,
            )

            outcome = _service(d).run(txt, apply_all=True)

            self.assertEqual(store.load_chapter(0).text_segments[0].target, "新译甲")
            self.assertEqual(store.load_chapter(0).text_segments[1].target, "新译乙")
            summary = outcome.result["summary"]
            self.assertIn(older, summary["source_reviews"])
            self.assertIn(newer, summary["source_reviews"])
            self.assertEqual(summary["applied"], 2)
            self.assertEqual(summary["stale_skipped"], 0)
            self.assertEqual(summary["superseded_count"], 1)

    def test_row_reverted_to_apply_before_value_stays_pending(self):
        """回推出的 base（該次 apply 的 before 值）== 現值 → 仍可套用。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            legacy = _record_review(
                store,
                [{"chapter": 0, "index": 0, "suggested_target": "新译甲"}],
                with_base=False,
            )
            self._apply_through_new_review(
                d, txt, store, {"chapter": 0, "index": 0, "suggested_target": "中间甲"}
            )
            self.assertEqual(store.load_chapter(0).text_segments[0].target, "中间甲")

            # 人工回退到該 apply 覆寫前的值（正是審校當時基線）
            chapter = store.load_chapter(0)
            chapter.text_segments[0].target = "译文甲"
            store.save_chapter(chapter)

            outcome = _service(d).run(txt, review_id=legacy, apply_all=True)

            self.assertEqual(store.load_chapter(0).text_segments[0].target, "新译甲")
            self.assertEqual(outcome.result["summary"]["applied"], 1)
            self.assertEqual(outcome.result["summary"]["stale_skipped"], 0)

    def test_row_touched_and_changed_since_is_stale(self):
        """回推出的 base != 現值 → 静默 stale（非「无法核对」，不算 unverifiable）。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            legacy = _record_review(
                store,
                [{"chapter": 0, "index": 0, "suggested_target": "新译甲"}],
                with_base=False,
            )
            self._apply_through_new_review(
                d, txt, store, {"chapter": 0, "index": 0, "suggested_target": "中间甲"}
            )

            with self.assertRaises(ValueError) as ctx:
                _service(d).run(txt, review_id=legacy, apply_all=True)

            message = str(ctx.exception)
            self.assertIn("过期跳过 1 段", message)
            self.assertNotIn("快照链无法核对", message)
            self.assertEqual(store.load_chapter(0).text_segments[0].target, "中间甲")
            self.assertEqual(len(_applies(store)), 1, "被判 stale 时零写入、不建新 apply 目录")

    def test_rows_untouched_by_other_chapter_apply_stay_pending(self):
        """apply 只动别的章 → 该行未被触碰 → 可套用（逐章工作流不受牵连）。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            legacy = _record_review(
                store,
                [
                    {"chapter": 0, "index": 0, "suggested_target": "新译甲"},
                    {"chapter": 1, "index": 0, "suggested_target": "新译丙"},
                ],
                with_base=False,
            )
            self._apply_through_new_review(
                d, txt, store, {"chapter": 1, "index": 0, "suggested_target": "中间丙"}
            )

            outcome = _service(d).run(txt, review_id=legacy, apply_all=True)

            self.assertEqual(store.load_chapter(0).text_segments[0].target, "新译甲")
            self.assertEqual(store.load_chapter(1).text_segments[0].target, "中间丙")
            summary = outcome.result["summary"]
            self.assertEqual(summary["applied"], 1)
            self.assertEqual(summary["stale_skipped"], 1)

    def test_missing_before_snapshot_is_stale_with_reason(self):
        """快照缺失 → 无法核对 → stale + 訊息註明原因（fail-soft，零写入）。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            legacy = _record_review(
                store,
                [{"chapter": 0, "index": 0, "suggested_target": "新译甲"}],
                with_base=False,
            )
            apply_outcome = self._apply_through_new_review(
                d, txt, store, {"chapter": 0, "index": 0, "suggested_target": "中间甲"}
            )
            os.remove(os.path.join(apply_outcome.run_dir, "before", "ch0.json"))

            with self.assertRaises(ValueError) as ctx:
                _service(d).run(txt, review_id=legacy, apply_all=True)

            message = str(ctx.exception)
            self.assertIn("过期跳过 1 段", message)
            self.assertIn("快照链无法核对", message)
            self.assertIn("快照缺失无法核对", message)
            self.assertEqual(store.load_chapter(0).text_segments[0].target, "中间甲")

    def test_corrupt_apply_record_marks_its_chapter_unverifiable(self):
        """apply 的 result.json 損壞 → 該章所有段無法核對 → stale（不冒充「沒動過」）。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            legacy = _record_review(
                store,
                [{"chapter": 0, "index": 0, "suggested_target": "新译甲"}],
                with_base=False,
            )
            apply_outcome = self._apply_through_new_review(
                d, txt, store, {"chapter": 0, "index": 0, "suggested_target": "中间甲"}
            )
            with open(
                os.path.join(apply_outcome.run_dir, "result.json"), "w", encoding="utf-8"
            ) as f:
                f.write("{ broken json")

            with self.assertRaises(ValueError) as ctx:
                _service(d).run(txt, review_id=legacy, apply_all=True)

            message = str(ctx.exception)
            self.assertIn("损坏无法核对", message)
            self.assertEqual(store.load_chapter(0).text_segments[0].target, "中间甲")

    def test_legacy_review_without_started_at_is_stale(self):
        """Review 缺 ``started_at`` → 无法比对 apply 时序 → stale + 原因。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            legacy = _record_review(
                store,
                [{"chapter": 0, "index": 0, "suggested_target": "新译甲"}],
                with_base=False,
            )
            _drop_started_at(store, legacy)

            with self.assertRaises(ValueError) as ctx:
                _service(d).run(txt, review_id=legacy, apply_all=True)

            message = str(ctx.exception)
            self.assertIn("缺 started_at", message)
            self.assertEqual(store.load_chapter(0).text_segments[0].target, "译文甲")
            self.assertEqual(_applies(store), [])

    def test_new_format_rows_never_scan_snapshot_chain(self):
        """新格式（有 ``base_target``）走快路徑：不建 ``_SnapshotChain``、零額外 IO。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            _record_review(store, [{"chapter": 0, "index": 0, "suggested_target": "新译甲"}])

            with patch(
                "trans_novel.pipeline.review_apply._SnapshotChain",
                side_effect=AssertionError("新格式不應掃描快照鏈"),
            ):
                outcome = _service(d).run(txt, apply_all=True)

            self.assertEqual(outcome.result["summary"]["applied"], 1)
            self.assertEqual(store.load_chapter(0).text_segments[0].target, "新译甲")

    def test_base_is_located_by_text_segment_position(self):
        """位置語義：before 快照含空白源文段，取值必須按 ``text_segments`` 位置。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            # 章內插入空白源文段：``segments`` 下標位移，``text_segments`` 位置不變
            chapter = store.load_chapter(0)
            chapter.segments.insert(0, Segment(index=99, source="   ", target=""))
            store.save_chapter(chapter)
            self.assertEqual(len(chapter.text_segments), 2)

            legacy = _record_review(
                store,
                [{"chapter": 0, "index": 0, "suggested_target": "新译甲"}],
                with_base=False,
            )
            self._apply_through_new_review(
                d, txt, store, {"chapter": 0, "index": 0, "suggested_target": "中间甲"}
            )
            chapter = store.load_chapter(0)
            chapter.text_segments[0].target = "译文甲"  # 回退到該 apply 的 before 值
            store.save_chapter(chapter)

            outcome = _service(d).run(txt, review_id=legacy, apply_all=True)

            self.assertEqual(store.load_chapter(0).text_segments[0].target, "新译甲")
            self.assertEqual(outcome.result["summary"]["applied"], 1)


class TestParseChapterRanges(unittest.TestCase):
    """章範圍語法（--chapters）：0 起、含頭含尾、非法輸入給出可讀原因。"""

    def test_single_and_range_and_mixed(self):
        self.assertEqual(parse_chapter_ranges("3"), frozenset({3}))
        self.assertEqual(parse_chapter_ranges("2-5"), frozenset({2, 3, 4, 5}))
        self.assertEqual(parse_chapter_ranges(" 2-3 , 7 ,9-10 "), frozenset({2, 3, 7, 9, 10}))

    def test_trailing_comma_and_duplicates_collapse(self):
        self.assertEqual(parse_chapter_ranges("2,2,1-2,"), frozenset({1, 2}))

    def test_zero_is_valid(self):
        self.assertEqual(parse_chapter_ranges("0-1"), frozenset({0, 1}))

    def test_invalid_inputs_raise_with_reason(self):
        for raw, expected in (
            ("", "为空"),
            ("   ", "为空"),
            (",,", "为空"),
            ("5-2", "起大于止"),
            ("a-3", "格式非法"),
            ("3-", "格式非法"),
            ("-3", "格式非法"),
            ("2.5", "格式非法"),
        ):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError) as ctx:
                    parse_chapter_ranges(raw)
                self.assertIn(expected, str(ctx.exception))


class TestReviewApplyChapterRanges(unittest.TestCase):
    """AC1-AC6：--chapters 過濾、互斥、覆蓋檢查與 scope 落盤。"""

    def _three_chapter_book(self, d: str) -> RunStore:
        """三章書（每章一段），全部 STATUS_DONE。"""
        store = RunStore(os.path.join(d, "state", "novel"))
        chapters = [
            Chapter(
                index=ci,
                title=f"第{ci}章",
                segments=[Segment(index=0, source=f"源{ci}", target=f"译{ci}", anchor=f"tn{ci}_0")],
            )
            for ci in range(3)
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
        for ci in range(3):
            store.set_chapter_status(ci, STATUS_DONE)
        return store

    def test_chapters_writes_only_selected_chapters(self):
        """AC1：0,2-3 只寫選中章，其他章 byte 級不變。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = self._three_chapter_book(d)
            _record_review(
                store,
                [
                    {"chapter": 0, "index": 0, "suggested_target": "新0"},
                    {"chapter": 1, "index": 0, "suggested_target": "新1"},
                    {"chapter": 2, "index": 0, "suggested_target": "新2"},
                ],
            )
            before1 = open(store.chapter_path(1), "rb").read()

            outcome = _service(d).run(txt, chapters=parse_chapter_ranges("0,2"), apply_all=True)

            self.assertEqual(store.load_chapter(0).text_segments[0].target, "新0")
            self.assertEqual(store.load_chapter(2).text_segments[0].target, "新2")
            with open(store.chapter_path(1), "rb") as handle:
                self.assertEqual(handle.read(), before1, "未選中章不得變動")
            self.assertEqual(outcome.result["scope"], {"chapter": None, "chapters": [0, 2]})

    def test_single_chapter_scope_keeps_both_fields(self):
        """AC6：--chapter 2 → scope.chapter=2 且 scope.chapters=[2]（舊讀者相容）。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = self._three_chapter_book(d)
            _record_review(store, [{"chapter": 2, "index": 0, "suggested_target": "新2"}])

            outcome = _service(d).run(txt, chapter=2, apply_all=True)

            self.assertEqual(outcome.result["scope"], {"chapter": 2, "chapters": [2]})

    def test_chapter_and_chapters_are_mutually_exclusive(self):
        """AC3：同時給 chapter 與 chapters → ValueError、零寫入。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = self._three_chapter_book(d)
            _record_review(store, [{"chapter": 0, "index": 0, "suggested_target": "新0"}])

            with self.assertRaises(ValueError) as ctx:
                _service(d).run(txt, chapter=0, chapters=frozenset({0}), apply_all=True)

            self.assertIn("互斥", str(ctx.exception))
            self.assertEqual(store.load_chapter(0).text_segments[0].target, "译0")
            self.assertEqual(_applies(store), [])

    def test_uncovered_chapters_are_listed_together(self):
        """AC5：章級來源只覆蓋 ch0 → 請求 0-2 時一次列出未覆蓋的 1、2。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = self._three_chapter_book(d)
            _record_review(
                store,
                [{"chapter": 0, "index": 0, "suggested_target": "新0"}],
                chapter=0,
            )

            with self.assertRaises(ValueError) as ctx:
                _service(d).run(txt, chapters=parse_chapter_ranges("0-2"), apply_all=True)

            message = str(ctx.exception)
            self.assertIn("审校范围不含第 1、2 章", message)
            self.assertEqual(store.load_chapter(0).text_segments[0].target, "译0")
            self.assertEqual(_applies(store), [])

    def test_scope_none_when_no_chapter_filter(self):
        """AC6：未指定章 → chapter=None、chapters=None（全書）。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = self._three_chapter_book(d)
            _record_review(store, [{"chapter": 0, "index": 0, "suggested_target": "新0"}])

            outcome = _service(d).run(txt, apply_all=True)

            self.assertEqual(outcome.result["scope"], {"chapter": None, "chapters": None})


class TestReviewApplySalvage(unittest.TestCase):
    """AC1-AC6：中断 review 的残料抢救通道（10-26-review-apply-salvage）。"""

    def _failed_with_residue(self, store: RunStore, issues: list[dict], **kwargs) -> str:
        """造一条「零 changes 但有残料」的中断记录（failed 形状）。"""
        rid = _record_review(store, [], status="running", **kwargs)
        _patch_review_result(store, rid, status="failed", termination="error")
        _write_salvage_issues(store, rid, issues)
        return rid

    def test_salvage_requires_explicit_flag_for_review_id(self):
        """AC2：`--review-id` 遇零 changes 但有残料 → 未带 --salvage 即报错并提示。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            rid = self._failed_with_residue(store, [_salvage_issue()])

            with self.assertRaises(ValueError) as ctx:
                _service(d).run(txt, review_id=rid, apply_all=True)

            message = str(ctx.exception)
            self.assertIn("抢救 1 条建议", message)
            self.assertIn("--salvage", message)
            self.assertEqual(store.load_chapter(0).text_segments[0].target, "译文甲")
            self.assertEqual(_applies(store), [])

    def test_salvage_applies_interrupted_review_issues(self):
        """AC1：`--salvage` → 残料落盘，applied[] 标 salvaged，summary 计数。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            rid = self._failed_with_residue(
                store,
                [
                    _salvage_issue(suggestion="新译甲"),
                    _salvage_issue(index=1, suggestion="新译乙", candidate_id="c1"),
                ],
            )

            outcome = _service(d).run(txt, review_id=rid, apply_all=True, salvage=True)

            chapter = store.load_chapter(0)
            self.assertEqual(chapter.text_segments[0].target, "新译甲")
            self.assertEqual(chapter.text_segments[1].target, "新译乙")
            self.assertEqual(
                [row["review_result"] for row in outcome.result["applied"]], ["salvaged"] * 2
            )
            summary = outcome.result["summary"]
            self.assertEqual(summary["applied"], 2)
            self.assertEqual(summary["salvaged_count"], 2)
            self.assertEqual(summary["salvage_conflict_count"], 0)

    def test_salvage_sources_are_skipped_by_all_without_flag(self):
        """AC2：`--all` 不自動納入搶救來源；跳過數進 summary 供 CLI 提示。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            _record_review(
                store, [{"chapter": 0, "index": 0, "suggested_target": "完成甲"}], now=_stamp(1)
            )
            self._failed_with_residue(store, [_salvage_issue(index=1)], now=_stamp(2))

            outcome = _service(d).run(txt, apply_all=True)

            self.assertEqual(store.load_chapter(0).text_segments[0].target, "完成甲")
            self.assertEqual(store.load_chapter(0).text_segments[1].target, "译文乙")
            summary = outcome.result["summary"]
            self.assertEqual(summary["salvaged_count"], 0)
            self.assertEqual(summary["salvage_skipped"], 1)

    def test_salvage_rows_respect_three_state_gate(self):
        """AC6：搶救行同受逐段閘約束（有 apply 通道改動比對 → stale；已達建議 → 冪等）。

        舊格式（無 base_target）靠 ``_SnapshotChain``：審校後有 apply 碰過該段 →
        base = 該 apply 的 before 值；現值偏離 → stale。純人工改動（無 apply 痕跡）
        回推看不到，屬 design §8 已知局限，不在本測試範圍。
        """
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            rid = self._failed_with_residue(
                store,
                [
                    _salvage_issue(index=0, suggestion="新译甲"),
                    _salvage_issue(index=1, suggestion="新译乙", candidate_id="c1"),
                ],
                now=_stamp(1),
            )
            # 審校後有一次 apply 動過 seg0（快照鏈才有 cutoff 可比）
            _record_review(
                store, [{"chapter": 0, "index": 0, "suggested_target": "别版甲"}], now=_stamp(2)
            )
            _service(d).run(txt, apply_all=True)
            chapter = store.load_chapter(0)
            chapter.text_segments[0].target = "手改甲"  # 偏離該 apply 的 before 值 → stale
            chapter.text_segments[1].target = "新译乙"  # 已達建議 → 冪等
            store.save_chapter(chapter)

            with self.assertRaises(ValueError) as ctx:
                _service(d).run(txt, review_id=rid, apply_all=True, salvage=True)

            message = str(ctx.exception)
            self.assertIn("过期跳过 1 段", message)
            self.assertIn("幂等跳过 1 段", message)
            self.assertEqual(store.load_chapter(0).text_segments[0].target, "手改甲")
            self.assertEqual(len(_applies(store)), 1, "搶救零寫入不得新建 apply 目錄")

    def test_dismissed_salvage_issue_never_applied(self):
        """AC3：仲裁駁回的候選不得復活（檔案層 dismissed 權威）。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            issue = _salvage_issue()
            rid = _record_review(store, [], status="running")
            _patch_review_result(store, rid, status="failed", termination="error")
            _write_salvage_issues(store, rid, [issue], dismissed=[issue])
            dismissed_path = os.path.join(
                store.run_dir, "reviews", rid, "rounds", "final", "dismissed_issues.json"
            )
            os.makedirs(os.path.dirname(dismissed_path), exist_ok=True)
            _write_json(dismissed_path, [issue])

            with self.assertRaises(ValueError) as ctx:
                _service(d).run(txt, review_id=rid, apply_all=True, salvage=True)

            self.assertIn("没有可套用的修改建议", str(ctx.exception))
            self.assertEqual(store.load_chapter(0).text_segments[0].target, "译文甲")

    def test_salvage_skips_instruction_suggestions_end_to_end(self):
        """事故回歸（真書 2026-10-26）：指令型建議不得被寫進正文，差量式安全落地。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            rid = self._failed_with_residue(
                store,
                [
                    # 差量式：左側在現譯恰一次 → 落地成替換後的整段
                    _salvage_issue(index=0, suggestion="译文甲 → 新译甲"),
                    # 指令式：不是整段文本 → 必須被跳過
                    _salvage_issue(index=1, suggestion="改為「乙」", candidate_id="c1"),
                ],
            )

            outcome = _service(d).run(txt, review_id=rid, apply_all=True, salvage=True)

            chapter = store.load_chapter(0)
            self.assertEqual(chapter.text_segments[0].target, "新译甲")
            self.assertEqual(chapter.text_segments[1].target, "译文乙", "指令不得寫入")
            self.assertEqual(outcome.result["summary"]["salvaged_count"], 1)

    def test_interactive_selection_does_not_report_skipped_salvage(self):
        """真書實測回歸：菜單選了搶救來源 → 不得再印「另跳过 M 个可抢救来源」。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            _record_review(
                store, [{"chapter": 0, "index": 0, "suggested_target": "完成甲"}], now=_stamp(1)
            )
            rid = self._failed_with_residue(
                store, [_salvage_issue(index=1, suggestion="新译乙")], now=_stamp(2)
            )

            def select_reviews(rows, excluded):
                ids = [row["review_id"] for row in rows]
                return {ids.index(rid) + 1}

            outcome = _service(d).run(
                txt,
                select_reviews=select_reviews,
                select=lambda rows: set(range(1, len(rows) + 1)),
            )

            summary = outcome.result["summary"]
            self.assertEqual(summary["salvage_skipped"], 0)
            self.assertEqual(summary["source_reviews"], [rid])
            self.assertEqual(summary["salvaged_count"], 1)
            self.assertEqual(store.load_chapter(0).text_segments[1].target, "新译乙")

    def test_candidate_lists_residue_sources_separately(self):
        """菜單契約：殘料來源進 salvageable（非 viable、非 excluded）。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            _record_review(
                store, [{"chapter": 0, "index": 0, "suggested_target": "完成甲"}], now=_stamp(1)
            )
            rid = self._failed_with_residue(store, [_salvage_issue(index=1)], now=_stamp(2))
            empty_id = _record_review(store, [], now=_stamp(3))

            viable, salvageable, excluded = _service(d)._list_candidates(store)

            self.assertEqual(len(viable), 1)
            self.assertEqual([row.review_id for row in salvageable], [rid])
            self.assertEqual(salvageable[0].salvageable_count, 1)
            self.assertEqual(salvageable[0].display_row()["salvageable_count"], 1)
            self.assertEqual({row["name"] for row in excluded}, {empty_id})

    def test_salvage_with_chapter_filter_only_takes_that_chapter(self):
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            rid = self._failed_with_residue(
                store,
                [
                    _salvage_issue(index=0, suggestion="新译甲"),
                    _salvage_issue(chapter=1, index=0, suggestion="新译丙", candidate_id="c9"),
                ],
            )

            outcome = _service(d).run(txt, review_id=rid, chapter=1, apply_all=True, salvage=True)

            self.assertEqual(store.load_chapter(0).text_segments[0].target, "译文甲")
            self.assertEqual(store.load_chapter(1).text_segments[0].target, "新译丙")
            self.assertEqual(outcome.result["summary"]["applied"], 1)


class TestReviewApplyCandidates(unittest.TestCase):
    """AC1-AC6：来源候选层（viable/剔除）、多源合并、行显示 enrichment。"""

    def test_list_candidates_separates_viable_from_excluded(self):
        """R1/R5：viable 只留 completed + changes 非空；正文 digest 不再剔除任何源。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            stale_id = _record_review(
                store,
                [{"chapter": 0, "index": 0, "suggested_target": "过期甲"}],
                now=_stamp(1),
            )
            chapter = store.load_chapter(0)
            chapter.text_segments[1].target = "手改乙"
            store.save_chapter(chapter)
            running_id = _record_review(
                store,
                [{"chapter": 0, "index": 0, "suggested_target": "残缺甲"}],
                status="running",
                now=_stamp(2),
            )
            empty_id = _record_review(store, [], now=_stamp(3))
            good_id = _record_review(
                store,
                [{"chapter": 0, "index": 0, "suggested_target": "新译甲"}],
                now=_stamp(4),
            )

            viable, salvageable, excluded = _service(d)._list_candidates(store)

            # 最新在前；正文已被改过的 completed 源仍在 viable（逐段闸在 run 里核）
            self.assertEqual([row.review_id for row in viable], [good_id, stale_id])
            self.assertEqual(viable[0].change_count, 1)
            self.assertEqual(salvageable, [], "無残料 → 不進搶救區")
            reasons = {row["name"]: row["reason"] for row in excluded}
            self.assertEqual(set(reasons), {running_id, empty_id})
            self.assertIn("running", reasons[running_id])
            self.assertIn("changes 为空", reasons[empty_id])
            self.assertFalse(any("digest" in row["reason"] for row in excluded))

    def test_explicit_review_id_uses_named_source_not_latest(self):
        """AC6：`--review-id` 直通指定源，不再走「最新」路径。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            older = _record_review(
                store,
                [{"chapter": 0, "index": 0, "suggested_target": "旧版甲"}],
                now=_stamp(1),
            )
            _record_review(
                store,
                [{"chapter": 0, "index": 0, "suggested_target": "新版甲"}],
                now=_stamp(2),
            )

            outcome = _service(d).run(txt, review_id=older, apply_all=True)

            self.assertEqual(store.load_chapter(0).text_segments[0].target, "旧版甲")
            self.assertEqual(outcome.result["source_review_id"], older)
            self.assertEqual(outcome.result["summary"]["source_reviews"], [older])

    def test_all_merges_every_viable_source(self):
        """R3/AC1：`--all` 合并全部 viable（互不重叠 → 全数套用）。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            first = _record_review(
                store,
                [{"chapter": 0, "index": 0, "suggested_target": "新译甲"}],
                now=_stamp(1),
            )
            second = _record_review(
                store,
                [{"chapter": 0, "index": 1, "suggested_target": "新译乙"}],
                now=_stamp(2),
            )

            outcome = _service(d).run(txt, apply_all=True)

            self.assertEqual(store.load_chapter(0).text_segments[0].target, "新译甲")
            self.assertEqual(store.load_chapter(0).text_segments[1].target, "新译乙")
            summary = outcome.result["summary"]
            self.assertEqual(summary["source_reviews"], [second, first])  # 最新在前
            self.assertEqual(summary["applied"], 2)
            self.assertEqual(summary["superseded_count"], 0)
            self.assertEqual(summary["folded_count"], 0)
            self.assertEqual(outcome.result["source_review_id"], second)

    def test_merge_newer_wins_and_counts_superseded(self):
        """AC2：同位置不同 suggested → 较新覆盖，superseded_count 計 1。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            _record_review(
                store,
                [{"chapter": 0, "index": 0, "suggested_target": "旧版甲"}],
                now=_stamp(1),
            )
            _record_review(
                store,
                [{"chapter": 0, "index": 0, "suggested_target": "新版甲"}],
                now=_stamp(2),
            )

            rows_seen: list[list[dict]] = []

            def select(rows):
                rows_seen.append(rows)
                return set(range(1, len(rows) + 1))

            outcome = _service(d).run(txt, select=select)

            self.assertEqual(store.load_chapter(0).text_segments[0].target, "新版甲")
            self.assertEqual(len(rows_seen[0]), 1, "同位置只列一行")
            summary = outcome.result["summary"]
            self.assertEqual(summary["superseded_count"], 1)
            self.assertEqual(summary["folded_count"], 0)

    def test_merge_same_suggestion_folds_sources_and_reasons(self):
        """AC2：同位置同 suggested → 折叠一行，来源 id 合并，理由跨源 join。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            older = _record_review(
                store,
                [
                    {
                        "chapter": 0,
                        "index": 0,
                        "suggested_target": "新译甲",
                        "issue_keys": ["k1"],
                    }
                ],
                issues=[
                    {
                        "issue_key": "k1",
                        "chapter": 0,
                        "index": 0,
                        "type": "mistranslation",
                        "detail": "旧理由",
                        "suggestion": "旧建议",
                    }
                ],
                now=_stamp(1),
            )
            newer = _record_review(
                store,
                [
                    {
                        "chapter": 0,
                        "index": 0,
                        "suggested_target": "新译甲",
                        "issue_keys": ["k2"],
                    }
                ],
                issues=[
                    {
                        "issue_key": "k2",
                        "chapter": 0,
                        "index": 0,
                        "type": "grammar",
                        "detail": "新理由",
                        "suggestion": "新建议",
                    }
                ],
                now=_stamp(2),
            )

            rows_seen: list[list[dict]] = []

            def select(rows):
                rows_seen.append(rows)
                return {1}

            outcome = _service(d).run(txt, select=select)

            row = rows_seen[0][0]
            self.assertEqual(len(rows_seen[0]), 1, "同值折疊，不重複列行")
            self.assertEqual(row["source_ids"], [newer, older])
            self.assertEqual(
                [reason["detail"] for reason in row["reasons"]],
                ["旧理由", "新理由"],  # 合并顺序 = stamp 升序（旧源先入池）
            )
            summary = outcome.result["summary"]
            self.assertEqual(summary["folded_count"], 1)
            self.assertEqual(summary["superseded_count"], 0)
            self.assertEqual(summary["applied"], 1)
            self.assertEqual(store.load_chapter(0).text_segments[0].target, "新译甲")

    def test_merge_ignores_context_digests(self):
        """AC1（单元）：不同 context digest 的源仍可合并（digest 不再参与判定）。"""
        with tempfile.TemporaryDirectory() as d:
            service = _service(d)
            candidates = [
                ReviewCandidate(
                    review_id="review-20261026-000002",
                    result={
                        "changes": [
                            {
                                "chapter": 0,
                                "index": 0,
                                "base_target": "甲",
                                "suggested_target": "乙",
                            }
                        ]
                    },
                    scope_chapter=None,
                    termination="clean",
                    issue_count=0,
                    change_count=1,
                    context_digest="aaa",
                ),
                ReviewCandidate(
                    review_id="review-20261026-000001",
                    result={
                        "changes": [
                            {
                                "chapter": 0,
                                "index": 1,
                                "base_target": "丙",
                                "suggested_target": "丁",
                            }
                        ]
                    },
                    scope_chapter=None,
                    termination="clean",
                    issue_count=0,
                    change_count=1,
                    context_digest="bbb",
                ),
            ]
            merged = service._merge_results(candidates)

            self.assertEqual(
                [(row["chapter"], row["index"]) for row in merged["changes"]],
                [(0, 0), (0, 1)],
            )
            self.assertEqual(merged["superseded_count"], 0)
            self.assertEqual(merged["folded_count"], 0)

    def test_merge_carries_base_target_from_winning_source(self):
        """R2：同位置 newer-win 時，行的 ``base_target`` 取勝出來源的那一份。"""
        with tempfile.TemporaryDirectory() as d:
            service = _service(d)
            candidates = [
                ReviewCandidate(
                    review_id="review-20261026-000002",
                    result={
                        "changes": [
                            {
                                "chapter": 0,
                                "index": 0,
                                "base_target": "新版基线",
                                "suggested_target": "新版甲",
                            }
                        ]
                    },
                    scope_chapter=None,
                    termination="clean",
                    issue_count=0,
                    change_count=1,
                    context_digest="bbb",
                ),
                ReviewCandidate(
                    review_id="review-20261026-000001",
                    result={
                        "changes": [
                            {
                                "chapter": 0,
                                "index": 0,
                                "base_target": "旧版基线",
                                "suggested_target": "旧版甲",
                            }
                        ]
                    },
                    scope_chapter=None,
                    termination="clean",
                    issue_count=0,
                    change_count=1,
                    context_digest="aaa",
                ),
            ]
            merged = service._merge_results(candidates)

            self.assertEqual(merged["superseded_count"], 1)
            self.assertEqual(merged["changes"][0]["base_target"], "新版基线")
            self.assertEqual(merged["changes"][0]["suggested_target"], "新版甲")

    def test_freeze_kill_apply_one_chapter_then_other_chapter_still_usable(self):
        """AC1（真書事故反例）：套用 ch2 一段後，同 review 的 ch3 建議仍可套。

        全書 digest 闸下第二次 apply 会被整批剔除（真书 apply-20261026-082108
        的 ch3-ch47 冻結）；逐段闸下只有已套用那段變幂等，其他段照常可套。
        """
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            rid = _record_review(
                store,
                [
                    {"chapter": 0, "index": 0, "suggested_target": "新译甲"},
                    {"chapter": 0, "index": 1, "suggested_target": "新译乙"},
                    {"chapter": 1, "index": 0, "suggested_target": "新译丙"},
                ],
            )

            first = _service(d).run(txt, review_id=rid, chapter=0, apply_all=True)
            self.assertEqual(first.result["summary"]["applied"], 2)
            self.assertEqual(store.load_chapter(1).text_segments[0].target, "译文丙")

            # 同一 review 再跑一次：ch1 的建議仍可套（未被 ch0 的套用冻結）
            second = _service(d).run(txt, review_id=rid, chapter=1, apply_all=True)
            self.assertEqual(second.result["summary"]["applied"], 1)
            self.assertEqual(second.result["summary"]["stale_skipped"], 0)
            self.assertEqual(store.load_chapter(1).text_segments[0].target, "新译丙")

            # 已套用过的章再跑 → 全幂等（ValueError 含計數），零写入
            with self.assertRaises(ValueError) as ctx:
                _service(d).run(txt, review_id=rid, chapter=0, apply_all=True)
            self.assertIn("幂等跳过 2 段", str(ctx.exception))
            self.assertEqual(store.load_chapter(0).text_segments[0].target, "新译甲")
            self.assertEqual(store.load_chapter(0).text_segments[1].target, "新译乙")

    def test_merged_changes_empty_raises_without_dir(self):
        """AC4：`--chapter` 过滤后合并结果为空 → ValueError，不建目录。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            _record_review(
                store,
                [{"chapter": 0, "index": 0, "suggested_target": "新译甲"}],
                now=_stamp(1),
            )
            _record_review(
                store,
                [{"chapter": 0, "index": 1, "suggested_target": "新译乙"}],
                now=_stamp(2),
            )

            with self.assertRaises(ValueError) as ctx:
                _service(d).run(txt, chapter=1, apply_all=True)

            self.assertIn("没有修改建议", str(ctx.exception))
            self.assertEqual(_applies(store), [])

    def test_cancel_from_review_menu_writes_nothing(self):
        """R4：来源菜单回空集 = 取消 → 零写入零目錄（不是錯誤）。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            _record_review(store, [{"chapter": 0, "index": 0, "suggested_target": "新译甲"}])

            seen: list[tuple[list[dict], list[dict]]] = []

            def select_reviews(rows, excluded):
                seen.append((rows, excluded))
                return set()

            outcome = _service(d).run(txt, select_reviews=select_reviews)

            self.assertEqual(len(seen), 1)
            self.assertEqual(len(seen[0][0]), 1)
            self.assertEqual(outcome.result["status"], "cancelled")
            self.assertEqual(outcome.run_dir, "")
            self.assertEqual(_applies(store), [])
            self.assertEqual(store.load_chapter(0).text_segments[0].target, "译文甲")

    def test_rows_carry_source_reasons_and_missing_key_is_skipped(self):
        """AC5：行带原文全文/理由/来源；issue_key 缺失安静跳过。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            _record_review(
                store,
                [
                    {
                        "chapter": 0,
                        "index": 0,
                        "suggested_target": "新译甲",
                        "issue_keys": ["k1", "k-missing"],
                    },
                    {
                        "chapter": 0,
                        "index": 1,
                        "suggested_target": "新译乙",
                        "issue_keys": ["nope"],
                    },
                ],
                issues=[
                    {
                        "issue_key": "k1",
                        "chapter": 0,
                        "index": 0,
                        "type": "mistranslation",
                        "detail": "理由全文",
                        "suggestion": "建议全文",
                    }
                ],
            )

            rows_seen: list[list[dict]] = []

            def select(rows):
                rows_seen.append(rows)
                return {1}

            _service(d).run(txt, select=select)

            first, second = rows_seen[0]
            self.assertEqual(first["source"], "源文甲")  # Segment.eff 全文
            self.assertEqual(first["current"], "译文甲")
            self.assertEqual(first["suggested"], "新译甲")
            self.assertEqual(first["issue_key_count"], 2)
            self.assertEqual(
                first["reasons"],
                [{"type": "mistranslation", "detail": "理由全文", "suggestion": "建议全文"}],
            )
            self.assertEqual(second["reasons"], [])
            self.assertEqual(second["reason_total"], 0)

    def test_reasons_fall_back_to_round_final_issues(self):
        """AC5 反例实证：issue_key 只在 ``rounds/*/final_issues.json`` → 理由仍要显示。

        真书实证（review-20261026-003017-232725）：``changes[].issue_keys`` 指向
        任意轮提出的问题，而 ``result.json["issues"]`` 只保留最终轮仍未解的那些；
        只 join 后者会让行理由全空、行头也没有 ``type×N``。
        """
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
                        "issue_keys": ["k-round"],
                    }
                ],
                issues=[],  # 最终轮已无未解项（与真书一致）
                now=_stamp(1),
            )
            round_dir = os.path.join(store.reviews_dir, rid, "rounds", "001")
            os.makedirs(round_dir, exist_ok=True)
            with open(os.path.join(round_dir, "final_issues.json"), "w", encoding="utf-8") as f:
                json.dump(
                    [
                        {
                            "issue_key": "k-round",
                            "chapter": 0,
                            "index": 0,
                            "type": "mistranslation",
                            "detail": "轮次理由",
                            "suggestion": "轮次建议",
                        }
                    ],
                    f,
                    ensure_ascii=False,
                )

            rows_seen: list[list[dict]] = []

            def select(rows):
                rows_seen.append(rows)
                return {1}

            _service(d).run(txt, select=select)

            row = rows_seen[0][0]
            self.assertEqual(
                row["reasons"],
                [{"type": "mistranslation", "detail": "轮次理由", "suggestion": "轮次建议"}],
            )
            self.assertEqual(row["reason_total"], 1)
            self.assertEqual(row["reasons"][0]["type"], "mistranslation")  # 行頭 type×1 來源
            self.assertEqual(store.load_chapter(0).text_segments[0].target, "新译甲")

    def test_result_json_issues_stay_authoritative_over_rounds(self):
        """result.json 的 public issues 对同键覆盖历史轮次（权威版本）。"""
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
                        "issue_keys": ["k-same"],
                    }
                ],
                issues=[
                    {
                        "issue_key": "k-same",
                        "chapter": 0,
                        "index": 0,
                        "type": "mistranslation",
                        "detail": "最终轮理由",
                        "suggestion": "最终轮建议",
                    }
                ],
                now=_stamp(1),
            )
            round_dir = os.path.join(store.reviews_dir, rid, "rounds", "002")
            os.makedirs(round_dir, exist_ok=True)
            with open(os.path.join(round_dir, "final_issues.json"), "w", encoding="utf-8") as f:
                json.dump(
                    [
                        {
                            "issue_key": "k-same",
                            "chapter": 0,
                            "index": 0,
                            "type": "grammar",
                            "detail": "过时轮次理由",
                            "suggestion": "过时建议",
                        }
                    ],
                    f,
                    ensure_ascii=False,
                )

            rows_seen: list[list[dict]] = []

            def select(rows):
                rows_seen.append(rows)
                return set()

            _service(d).run(txt, select=select)

            row = rows_seen[0][0]
            self.assertEqual([reason["detail"] for reason in row["reasons"]], ["最终轮理由"])
            self.assertEqual(row["reason_total"], 1)

    def test_missing_or_corrupt_round_issues_are_skipped_silently(self):
        """容错：無 round 目錄 / 壞 JSON → 安靜跳過（不中斷套用流程）。"""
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
                        "issue_keys": ["k-round"],
                    }
                ],
                issues=[],
                now=_stamp(1),
            )
            broken_dir = os.path.join(store.reviews_dir, rid, "rounds", "001")
            os.makedirs(broken_dir, exist_ok=True)
            with open(os.path.join(broken_dir, "final_issues.json"), "w", encoding="utf-8") as f:
                f.write("{ not json")

            rows_seen: list[list[dict]] = []

            def select(rows):
                rows_seen.append(rows)
                return {1}

            _service(d).run(txt, select=select)

            self.assertEqual(rows_seen[0][0]["reasons"], [])
            self.assertEqual(rows_seen[0][0]["reason_total"], 0)
            self.assertEqual(store.load_chapter(0).text_segments[0].target, "新译甲")

    def test_reasons_capped_at_three_with_total(self):
        """R5：理由列最多 3 条，其余折进 reason_total（CLI 顯示「…等 N 條」）。"""
        with tempfile.TemporaryDirectory() as d:
            txt = os.path.join(d, "novel.txt")
            write_sample_txt(txt)
            store = _seed_book(d)
            keys = [f"k{n}" for n in range(1, 6)]
            _record_review(
                store,
                [
                    {
                        "chapter": 0,
                        "index": 0,
                        "suggested_target": "新译甲",
                        "issue_keys": keys,
                    }
                ],
                issues=[
                    {
                        "issue_key": key,
                        "chapter": 0,
                        "index": 0,
                        "type": "t",
                        "detail": f"理由{key}",
                        "suggestion": "",
                    }
                    for key in keys
                ],
            )

            rows_seen: list[list[dict]] = []

            def select(rows):
                rows_seen.append(rows)
                return set()

            _service(d).run(txt, select=select)

            row = rows_seen[0][0]
            self.assertEqual(len(row["reasons"]), 3)
            self.assertEqual(row["reason_total"], 5)
            self.assertEqual(
                [reason["detail"] for reason in row["reasons"]], ["理由k1", "理由k2", "理由k3"]
            )


class TestReviewApplyCli(unittest.TestCase):
    def _fake_service(
        self,
        captured: dict,
        *,
        applied: int = 2,
        stale_skipped: int = 0,
        stale_superseded: int = 0,
        salvaged: int = 0,
        salvage_skipped: int = 0,
        with_salvage_row: bool = False,
        unresolved_rows: list[dict] | None = None,
    ):
        """仿 service：两层交互（来源菜单 → 行选号）皆由传回的 callbacks 触发。

        ``unresolved_rows`` 控制 ``summary.unresolved_issues``：給定即寫入清單
        （計數随之折算）；``None`` 沿用舊記錄形狀（只有計數 3、無清單欄位）。
        """

        class FakeService:
            def __init__(self, runtime):
                captured["runtime"] = runtime
                captured["called"] = True

            def run(
                self,
                input_path,
                *,
                review_id,
                chapter,
                chapters=None,
                apply_all,
                salvage=False,
                select_reviews=None,
                select=None,
                progress=None,
            ):
                captured["review_id"] = review_id
                captured["chapter"] = chapter
                captured["chapters"] = chapters
                captured["apply_all"] = apply_all
                captured["salvage"] = salvage
                captured["select_reviews"] = select_reviews
                captured["select"] = select
                applied_n = applied
                if select_reviews is not None:
                    picked = select_reviews(
                        [
                            {
                                "review_id": "review-20261026-000002",
                                "scope_chapter": None,
                                "status": "completed",
                                "termination": "clean_confirmed",
                                "issue_count": 4,
                                "change_count": 2,
                            },
                            {
                                "review_id": "review-20261026-000001",
                                "scope_chapter": 2,
                                "status": "running",
                                "termination": "max_rounds_reached",
                                "issue_count": 1,
                                "change_count": 1,
                            },
                        ]
                        + (
                            [
                                {
                                    "review_id": "review-20261025-999999",
                                    "scope_chapter": None,
                                    "status": "failed",
                                    "termination": "error",
                                    "issue_count": 0,
                                    "change_count": 0,
                                    "salvageable_count": 3,
                                }
                            ]
                            if with_salvage_row
                            else []
                        ),
                        [
                            {
                                "name": "review-20261025-000001",
                                "reason": "没有修改建议（状态 running，未跑完即中止）",
                            }
                        ],
                    )
                    captured["picked"] = picked
                    if not picked:
                        return SimpleNamespace(
                            run_dir="",
                            result={
                                "status": "cancelled",
                                "termination": "cancelled",
                                "source_review_id": "",
                                "summary": {
                                    "applied": 0,
                                    "skipped_idempotent": 0,
                                    "change_count": 0,
                                    "unresolved_issue_count": 0,
                                },
                                "applied": [],
                            },
                            usage={"totals": {}},
                        )
                if select is not None:
                    rows = [
                        {
                            "chapter": 0,
                            "index": 0,
                            "segment_index": 0,
                            "source": "源文甲",
                            "current": "译文甲",
                            "suggested": "新译甲",
                            "review_result": "fixed",
                            "issue_key_count": 1,
                            "source_ids": ["review-20261026-000002"],
                            "reasons": [
                                {
                                    "type": "mistranslation",
                                    "detail": "理由一",
                                    "suggestion": "建议一",
                                }
                            ],
                            "reason_total": 1,
                        },
                        {
                            "chapter": 0,
                            "index": 1,
                            "segment_index": 1,
                            "source": "源文乙",
                            "current": "译文乙",
                            "suggested": "新译乙",
                            "review_result": "fixed",
                            "issue_key_count": 0,
                            "source_ids": ["review-20261026-000002"],
                            "reasons": [],
                            "reason_total": 0,
                        },
                    ]
                    chosen = select(rows)
                    captured["chosen"] = chosen
                    applied_n = len(chosen)
                if unresolved_rows is None:
                    # 舊記錄形狀：只有計數、無清單（CLI 仍须正常收尾，不崩）.
                    unresolved_summary = {"unresolved_issue_count": 3}
                else:
                    unresolved_summary = {
                        "unresolved_issue_count": len(unresolved_rows),
                        "unresolved_issues": [dict(row) for row in unresolved_rows],
                    }
                return SimpleNamespace(
                    run_dir="/tmp/state/novel/applies/apply-1",
                    result={
                        "status": "succeeded",
                        "source_review_id": "review-20261026-000002",
                        "applied": [
                            {
                                "chapter": 0,
                                "index": i,
                                "review_result": "fixed",
                                "issue_key_count": 1,
                            }
                            for i in range(applied_n)
                        ],
                        "summary": {
                            "applied": applied_n,
                            "skipped_idempotent": 0,
                            "stale_skipped": stale_skipped,
                            "stale_superseded": stale_superseded,
                            "salvaged_count": salvaged,
                            "salvage_conflict_count": 0,
                            "salvage_skipped": salvage_skipped,
                            "change_count": applied_n,
                            **unresolved_summary,
                            "source_reviews": ["review-20261026-000002"],
                            "superseded_count": 1,
                            "folded_count": 0,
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
                "trans_novel.pipeline.review_apply.ReviewApplyService",
                self._fake_service(captured, stale_skipped=1),
            ),
        ):
            result = CliRunner().invoke(app, ["review-apply", "input.txt", "--all"])

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertTrue(captured["apply_all"])
        self.assertIsNone(captured["select"])
        self.assertIn("已写回 chapters/（ch0）共 2 段", result.output)
        self.assertIn("过期跳过 1 段", result.output)  # R6：stale_skipped 呈现
        self.assertIn("另有 3 项问题在来源 Review 就没拿到改写", result.output)  # AC9
        self.assertIn("assemble", result.output)

    def test_cli_hides_stale_note_when_zero(self):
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
        self.assertNotIn("过期跳过", result.output)

    def test_cli_stale_note_breaks_down_superseded_count(self):
        """尾訊息拆分：stale 與「已被較新建議取代」同句呈現，兩者皆不影響寫入。"""
        cfg = _cfg("/tmp/state")
        captured: dict = {}
        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.cli._require_input_file"),
            patch(
                "trans_novel.pipeline.review_apply.ReviewApplyService",
                self._fake_service(captured, stale_skipped=3, stale_superseded=2),
            ),
        ):
            result = CliRunner().invoke(app, ["review-apply", "input.txt", "--all"])

        self.assertEqual(result.exit_code, 0, result.output)
        flat = result.output.replace("\n", "")
        self.assertIn("过期跳过 3 段（其中 2 段已被较新建议取代）", flat)
        self.assertIn("已写回 chapters/（ch0）共 2 段", flat)

    def test_cli_stale_note_omits_superseded_when_none(self):
        """AC3：無被取代者 → 尾訊息維持原樣（不加空括號）。"""
        cfg = _cfg("/tmp/state")
        captured: dict = {}
        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.cli._require_input_file"),
            patch(
                "trans_novel.pipeline.review_apply.ReviewApplyService",
                self._fake_service(captured, stale_skipped=2),
            ),
        ):
            result = CliRunner().invoke(app, ["review-apply", "input.txt", "--all"])

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("过期跳过 2 段", result.output)
        self.assertNotIn("已被较新建议取代", result.output)
        self.assertNotIn("（）", result.output)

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
                input="1\n1 -2\n",  # 來源菜單選 1 → 行選號 1 -2
            )

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertFalse(captured["apply_all"])
        self.assertEqual(captured["picked"], {1})
        self.assertEqual(captured["chosen"], {1})
        self.assertIn("已写回 chapters/（ch0）共 1 段", result.output)
        # R6：行顯示四要素（原文 / 舊譯 / 新譯 / 理由）一次看完
        self.assertIn("原文：源文甲", result.output)
        self.assertIn("舊譯：译文甲", result.output)
        self.assertIn("新譯：新译甲", result.output)
        self.assertIn("理由：理由一；建議：建议一", result.output)
        self.assertIn("mistranslation×1", result.output)  # 行頭 type×N 依理由池生成
        self.assertIn("來自 review-20261026-000002", result.output)

    def test_cli_review_menu_merges_multi_selection(self):
        """AC1：來源菜單 `1,2` → 合併兩個來源（合併統計一併顯示）。"""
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
                input="1,2\na\n",
            )

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(captured["picked"], {1, 2})
        self.assertEqual(captured["chosen"], {1, 2})
        self.assertIn("问题 4 项 · 建议 2 项", result.output)
        self.assertIn("排除 review-20261025-000001：没有修改建议（状态 running", result.output)
        self.assertIn("合并覆盖 1 行", result.output)
        self.assertIn("已写回 chapters/（ch0）共 2 段", result.output)

    def test_cli_chapters_option_parses_ranges(self):
        """AC1：`--chapters 2-3,5` → service 收到 frozenset({2,3,5})。"""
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
                app, ["review-apply", "input.txt", "--all", "--chapters", "2-3,5"]
            )

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(captured["chapters"], frozenset({2, 3, 5}))
        self.assertIsNone(captured["chapter"])

    def test_cli_chapter_and_chapters_mutually_exclusive(self):
        """AC3：兩個旗標同時給 → Exit 1、不呼叫 service。"""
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
                app, ["review-apply", "input.txt", "--chapter", "2", "--chapters", "1-3"]
            )

        self.assertEqual(result.exit_code, 1)
        self.assertIn("互斥", result.output)
        self.assertFalse(captured.get("called"))

    def test_cli_invalid_chapters_syntax_exits(self):
        """AC4：非法語法 → Exit 1，訊息含原文/原因，零寫入。"""
        cfg = _cfg("/tmp/state")
        captured: dict = {}
        for raw, expected in (("5-2", "起大于止"), ("a-3", "格式非法"), ("", "为空")):
            with self.subTest(raw=raw):
                with (
                    patch("trans_novel.cli._load_config", return_value=cfg),
                    patch("trans_novel.cli._require_input_file"),
                    patch(
                        "trans_novel.pipeline.review_apply.ReviewApplyService",
                        self._fake_service(captured),
                    ),
                ):
                    result = CliRunner().invoke(
                        app, ["review-apply", "input.txt", "--all", "--chapters", raw]
                    )
                self.assertEqual(result.exit_code, 1, result.output)
                self.assertIn(expected, result.output)
                self.assertFalse(captured.get("called"))

    def test_cli_salvage_flag_passes_through(self):
        """AC2：`--salvage` 原樣傳給 service（顯式 opt-in）。"""
        cfg = _cfg("/tmp/state")
        captured: dict = {}
        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.cli._require_input_file"),
            patch(
                "trans_novel.pipeline.review_apply.ReviewApplyService", self._fake_service(captured)
            ),
        ):
            result = CliRunner().invoke(app, ["review-apply", "input.txt", "--all", "--salvage"])

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertTrue(captured["salvage"])

    def test_cli_review_menu_marks_salvage_sources(self):
        """菜單：殘料來源帶 `[可抢救 N 条]` 標記（選號即同意）。"""
        cfg = _cfg("/tmp/state")
        captured: dict = {}
        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.cli._require_input_file"),
            patch(
                "trans_novel.pipeline.review_apply.ReviewApplyService",
                self._fake_service(captured, with_salvage_row=True),
            ),
        ):
            result = CliRunner().invoke(app, ["review-apply", "input.txt"], input="r\n")

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("[可抢救 3 条]", result.output)

    def test_cli_reports_salvaged_and_skipped_counts(self):
        """R6：成功文案標明搶救條數；`--all` 略過的搶救來源另有提示。"""
        cfg = _cfg("/tmp/state")
        captured: dict = {}
        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.cli._require_input_file"),
            patch(
                "trans_novel.pipeline.review_apply.ReviewApplyService",
                self._fake_service(captured, salvaged=2, salvage_skipped=1),
            ),
        ):
            result = CliRunner().invoke(app, ["review-apply", "input.txt", "--all"])

        self.assertEqual(result.exit_code, 0, result.output)
        flat = result.output.replace("\n", "")
        self.assertIn("含抢救建议 2 条（未经 fix 阶段）", flat)
        self.assertIn("另跳过 1 个可抢救来源", flat)

    def test_cli_unresolved_issues_say_review_gap_not_apply_skip(self):
        """AC9：未解問題列成「來源 Review 就沒拿到改写」+ 座標與理由，不讀成套用跳過。"""
        cfg = _cfg("/tmp/state")
        captured: dict = {}
        rows = [
            {
                "review_id": "review-20261026-000002",
                "chapter": 14,
                "segment_index": 96,
                "type": "missing",
                "detail": "譯文完全缺少開頭與結尾引號",
                "suggestion": "「……減個肥……」",
            }
        ]
        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.cli._require_input_file"),
            patch(
                "trans_novel.pipeline.review_apply.ReviewApplyService",
                self._fake_service(captured, unresolved_rows=rows),
            ),
        ):
            result = CliRunner().invoke(app, ["review-apply", "input.txt", "--all"])

        self.assertEqual(result.exit_code, 0, result.output)
        flat = result.output.replace("\n", "")
        self.assertIn("1 项问题在来源 Review 就没拿到改写", flat)
        self.assertIn("重跑 review 才会修", flat)
        self.assertIn("ch14 seg96", flat)
        self.assertIn("譯文完全缺少開頭與結尾引號", flat)
        # 舊措辭（「未触及未解 issues N 项仍需 review」）把 Review 缺口讀成套用跳過。
        self.assertNotIn("仍需 review", flat)

    def test_cli_review_menu_marks_incomplete_sources(self):
        """AC4：非 completed 來源在菜單打「未完成」標記（僅提示，不阻擋）。"""
        cfg = _cfg("/tmp/state")
        captured: dict = {}
        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.cli._require_input_file"),
            patch(
                "trans_novel.pipeline.review_apply.ReviewApplyService", self._fake_service(captured)
            ),
        ):
            result = CliRunner().invoke(app, ["review-apply", "input.txt"], input="r\n")

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(result.output.count("[状态 running·未完成]"), 1)
        self.assertNotIn("[状态 completed·未完成]", result.output)

    def test_cli_review_menu_cancel_writes_nothing(self):
        """R4：來源菜單 `r` → 取消、零写入（未创建 apply 目录）。"""
        cfg = _cfg("/tmp/state")
        captured: dict = {}
        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.cli._require_input_file"),
            patch(
                "trans_novel.pipeline.review_apply.ReviewApplyService", self._fake_service(captured)
            ),
        ):
            result = CliRunner().invoke(app, ["review-apply", "input.txt"], input="r\n")

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(captured["picked"], set())
        self.assertIn("已取消", result.output)
        self.assertNotIn("套用目录", result.output)

    def test_cli_review_menu_empty_input_cancels(self):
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
        self.assertEqual(captured["picked"], set())
        self.assertIn("已取消", result.output)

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
            result = CliRunner().invoke(app, ["review-apply", "input.txt"], input="a\n\n")

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(captured["chosen"], set())
        self.assertIn("已写回 chapters/（无变更）共 0 段", result.output)

    def test_cli_review_id_skips_review_menu(self):
        """AC6：`--review-id` 直通單源（不進來源菜單，行選號照走）。"""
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
                ["review-apply", "input.txt", "--review-id", "review-20261026-000001"],
                input="1\n",
            )

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIsNone(captured["select_reviews"])
        self.assertIsNotNone(captured["select"])
        self.assertEqual(captured["chosen"], {1})

    def test_cli_review_id_and_all_are_mutually_exclusive(self):
        """AC6：`--review-id` 與 `--all` 互斥 → Exit 1，不调用 service。"""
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
                app, ["review-apply", "input.txt", "--review-id", "review-x", "--all"]
            )

        self.assertEqual(result.exit_code, 1)
        self.assertIn("互斥", result.output)
        self.assertNotIn("called", captured)

    def test_cli_error_exits_one(self):
        cfg = _cfg("/tmp/state")

        class FailingService:
            def __init__(self, runtime):
                pass

            def run(self, input_path, **kwargs):
                raise ValueError("没有可套用的修改建议：过期跳过 2 段（零写入）")

        with (
            patch("trans_novel.cli._load_config", return_value=cfg),
            patch("trans_novel.cli._require_input_file"),
            patch("trans_novel.pipeline.review_apply.ReviewApplyService", FailingService),
        ):
            result = CliRunner().invoke(app, ["review-apply", "input.txt", "--all"])

        self.assertEqual(result.exit_code, 1)
        self.assertIn("过期跳过 2 段", result.output)


if __name__ == "__main__":
    unittest.main()
