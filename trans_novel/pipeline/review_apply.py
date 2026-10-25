"""review-apply（mutation stage）：把 Review 影子修改建议落进正式章节。

Review 是只读阶段（``review_workflow.py`` 头部契约）：每轮 Fix 只更新内存
overlay 与 ``reviews/<id>/result.json`` 的 ``changes[]``，正式
``chapters/ch<N>.json`` 永不被改。本服务是 ``changes[].suggested_target``
唯一的落盘入口——纯落盘、零 LLM：

1. 来源闸：只接受 ``status=completed`` 的 Review（running/failed 的
   issues/changes 残缺，误用会套用到半成品）；
2. 新鲜度闸：重算 ``review_content_digest``（``eff`` + ``target`` 基）与
   record 的 ``content_digests`` 比对，不一致即拒绝（零写入）；
3. 坐标：``(chapter, index)`` 的 ``index`` 是 Review 侧
   ``enumerate(chapter.text_segments)`` 的位置，**不是** ``Segment.index``
   字段（``text_segments`` 过滤空白源文段，两者可分歧）；
4. 只改 ``segment.target``（``polished`` / ``source`` / 段拓扑不动）；
5. 有变更的章写 ``applies/apply-<ts>/before|after/ch<N>.json`` 整章快照
   （before 即回滚源），``write_json_atomic`` 原子落盘。

由 CLI ``review-apply`` 命令直接构造与调用（与 ``polish`` / ``review`` 同型，
不经 Orchestrator）。
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from ..errors import error_record
from ..ingest.models import Chapter
from .preparation import PreparationService, ProgressFn
from .runstore import (
    STATUS_DONE,
    StageRun,
    _review_scope_chapter,
    review_content_digest,
    write_json_atomic,
)
from .runtime import PipelineRuntime

SelectorFn = Callable[[list[dict[str, Any]]], set[int]]


@dataclass(frozen=True)
class ReviewApplyOutcome:
    """一次已完成 review-apply 的正式结果及目录。"""

    run_dir: str
    result: dict[str, Any]
    usage: dict[str, Any]


class ApplyRunStore(StageRun):
    """管理一次 review-apply 的 before/after 快照、结果、事件与用量。

    目录：``<book>/applies/apply-<ts>/``，含 ``before/ch<N>.json``（覆写前整章，
    回滚源）、``after/ch<N>.json``（覆写后整章）、``result.json``、
    ``events.jsonl``、``usage.json``。**只有真正被改的章**才建 before/after
    （零变更不建，避免空快照污染回滚源）。
    """

    usage_event_name = "apply_usage_recorded"

    def __init__(self, book_run_dir: str, *, now: datetime | None = None):
        super().__init__(book_run_dir, prefix="apply", root_name="applies", now=now)
        self.apply_id = self.run_id
        self._scope: dict[str, Any] = {"chapter": None}
        self._source_review_id = ""

    # ── 快照 ──────────────────────────────────────────────────────────────
    def before_path(self, chapter: int) -> str:
        """返回指定章覆写前整章快照路径（回滚源）。"""
        return os.path.join(self.run_dir, "before", f"ch{chapter}.json")

    def after_path(self, chapter: int) -> str:
        """返回指定章覆写后整章快照路径。"""
        return os.path.join(self.run_dir, "after", f"ch{chapter}.json")

    def write_before(self, chapter: int, snapshot: dict[str, Any]) -> str:
        """原子保存覆写前整章快照并返回路径。"""
        write_json_atomic(self.before_path(chapter), snapshot)
        return self.before_path(chapter)

    def write_after(self, chapter: int, snapshot: dict[str, Any]) -> str:
        """原子保存覆写后整章快照并返回路径。"""
        write_json_atomic(self.after_path(chapter), snapshot)
        return self.after_path(chapter)

    # ── 结果 ──────────────────────────────────────────────────────────────
    def start(
        self,
        *,
        scope: dict[str, Any],
        source_review_id: str,
        change_count: int,
    ) -> None:
        """创建运行中结果（``result.json`` 契约见 design.md §2）。"""
        self._scope = dict(scope)
        self._source_review_id = source_review_id
        self.write_result(
            {
                "apply_id": self.apply_id,
                "status": "running",
                "termination": "not_started",
                "scope": dict(self._scope),
                "content_digests": {"subject": "", "context": ""},
                "source_review_id": source_review_id,
                "started_at": self.started_at,
                "summary": {
                    "applied": 0,
                    "skipped_idempotent": 0,
                    "change_count": change_count,
                },
                "applied": [],
            }
        )
        self.log_event(
            "review_apply_started",
            apply_id=self.apply_id,
            source_review_id=source_review_id,
            scope=dict(self._scope),
            change_count=change_count,
        )

    def finish(
        self,
        *,
        status: str,
        termination: str,
        summary: dict[str, Any],
        subject_content_digest: str,
        context_content_digest: str,
        applied: list[dict[str, Any]],
        error: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """写入最终统一结果并返回其内存副本。"""
        result: dict[str, Any] = {
            "apply_id": self.apply_id,
            "status": status,
            "termination": termination,
            "scope": dict(self._scope),
            "content_digests": {
                "subject": subject_content_digest,
                "context": context_content_digest,
            },
            "source_review_id": self._source_review_id,
            "started_at": self.started_at,
            "finished_at": datetime.now().astimezone().isoformat(timespec="microseconds"),
            "summary": dict(summary),
            "applied": list(applied),
        }
        if error is not None:
            result["error"] = dict(error)
        self.write_result(result)
        self.log_event(
            "review_apply_finished",
            apply_id=self.apply_id,
            status=status,
            termination=termination,
            applied=len(applied),
        )
        return result


class ReviewApplyService:
    """把 Review 的 ``changes`` 落进正式章节（mutation stage，零 LLM）。"""

    def __init__(self, runtime: PipelineRuntime):
        self._runtime = runtime
        self._preparation = PreparationService(runtime)

    # ── 来源解析（R1）────────────────────────────────────────────────────
    @staticmethod
    def _review_result_path(store, review_id: str) -> tuple[str, str]:
        """把 ``--review-id`` 归一为 review 目录名并返回 (name, result.json 路径)。"""
        name = review_id.strip()
        if not name or name in {".", ".."} or "/" in name or "\\" in name:
            raise ValueError(f"--review-id 非法：{review_id!r}（只接受 review 目录名或时间戳）")
        if not name.startswith("review-"):
            name = f"review-{name}"
        path = os.path.join(store.reviews_dir, name, "result.json")
        if not os.path.isfile(path):
            raise ValueError(f"找不到指定 Review：{name}（reviews/{name}/result.json 不存在）")
        return name, path

    @staticmethod
    def _require_completed(name: str, result: dict[str, Any]) -> None:
        """来源闸（R1）：只有 ``status=completed`` 的 Review 可套用。"""
        status = result.get("status")
        if status != "completed":
            raise ValueError(
                f"Review {name} 状态为 {status or 'unknown'}，只有 status=completed 的结果可套用"
                "（running/failed 运行的 changes/issues 残缺）。"
            )

    def _load_review(self, store, review_id: str | None) -> tuple[str, dict[str, Any]]:
        """解析来源 Review：显式 id 或按目录时间倒序取最新 completed。

        排序 SSOT 复用 ``RunStore._iter_review_results_newest``（review 目录
        时间倒序）：不得另写一份目录排序，否则「最新」语义分叉。
        """
        if review_id:
            name, path = self._review_result_path(store, review_id)
            try:
                with open(path, encoding="utf-8") as f:
                    result = json.load(f)
            except (OSError, json.JSONDecodeError) as error:
                raise ValueError(f"Review {name} 的 result.json 无法读取：{error}") from None
            if not isinstance(result, dict):
                raise ValueError(f"Review {name} 的 result.json 格式非法（需为对象）。")
            self._require_completed(name, result)
            return name, result

        rejected: list[str] = []
        for name, result in store._iter_review_results_newest():
            if result.get("status") == "completed":
                return name, result
            rejected.append(f"{name}({result.get('status') or 'unknown'})")
        if not rejected:
            raise ValueError("本书尚无 Review 运行，请先运行 review 再套用建议。")
        detail = "、".join(rejected[:5])
        suffix = "…" if len(rejected) > 5 else ""
        raise ValueError(
            "没有可用的 Review 结果（仅 completed 可用）；已有运行："
            f"{detail}{suffix}。请先完成一次 review。"
        )

    # ── changes 与闸门 ───────────────────────────────────────────────────
    @staticmethod
    def _select_changes(review_result: dict[str, Any], *, chapter: int | None) -> list[dict]:
        """抽取可用 ``changes``（条目级丢弃畸形项，不静默改坐标）。"""
        raw = review_result.get("changes")
        changes: list[dict[str, Any]] = []
        for change in raw if isinstance(raw, list) else []:
            if not isinstance(change, dict):
                continue
            ci = change.get("chapter")
            index = change.get("index")
            suggested = change.get("suggested_target")
            if not isinstance(ci, int) or isinstance(ci, bool):
                continue
            if not isinstance(index, int) or isinstance(index, bool):
                continue
            if not isinstance(suggested, str) or not suggested:
                continue
            if chapter is not None and ci != chapter:
                continue
            keys = [k for k in change.get("issue_keys") or [] if isinstance(k, str) and k]
            changes.append(
                {
                    "chapter": ci,
                    "index": index,
                    "suggested_target": suggested,
                    "review_result": str(change.get("review_result") or ""),
                    "issue_key_count": len(keys),
                }
            )
        return changes

    @staticmethod
    def _check_fresh(
        review_result: dict[str, Any],
        loaded: list[Chapter],
        source_review_id: str,
    ) -> None:
        """新鲜度闸（R3）：正文在审校后被改 → 拒绝（零写入）。

        ``content_digests.context`` 是 Review 当时的全书摘要；全书 run 的
        subject == context，章级 run 的 subject 只覆盖该章，故另比该章。
        """
        digests = review_result.get("content_digests")
        digests = digests if isinstance(digests, dict) else {}
        expected_context = str(digests.get("context") or "")
        if not expected_context:
            raise ValueError(
                f"Review {source_review_id} 缺少 content_digests.context，无法校验新鲜度；"
                "请重跑 review 再套用。"
            )
        if review_content_digest(loaded) != expected_context:
            raise ValueError(
                f"正文在 Review {source_review_id} 之后已被修改，建议已过期，拒绝写入（零改动）。"
                "请先重跑 review 再套用。"
            )
        scope_chapter = _review_scope_chapter(review_result)
        if scope_chapter is None:
            return
        expected_subject = str(digests.get("subject") or "")
        chapter_obj = next((c for c in loaded if c.index == scope_chapter), None)
        if chapter_obj is None or not expected_subject:
            raise ValueError(
                f"Review {source_review_id} 的章级摘要缺失（第 {scope_chapter} 章），"
                "无法校验新鲜度；请重跑 review。"
            )
        if review_content_digest([chapter_obj]) != expected_subject:
            raise ValueError(
                f"第 {scope_chapter} 章在 Review {source_review_id} 之后已被修改，建议已过期，"
                "拒绝写入（零改动）。请先重跑该章 review。"
            )

    # ── 主流程 ───────────────────────────────────────────────────────────
    def run(
        self,
        input_path: str,
        *,
        review_id: str | None = None,
        chapter: int | None = None,
        apply_all: bool = False,
        select: SelectorFn | None = None,
        progress: ProgressFn | None = None,
    ) -> ReviewApplyOutcome:
        """把选定 Review 的 ``changes`` 写回正式章节。

        ``select`` 是交互选号回调（1-based 序号集合，CLI 负责打印与 stdin）；
        ``apply_all=True`` 等价于全选。两者皆无 → 零写入但**仍落 result.json**
        （安全默认：service 不自作主张改正文）。
        """
        store = self._preparation.locate_existing(input_path, progress=progress)
        manifest = store.load_manifest()
        loaded = [store.load_chapter(item["index"]) for item in manifest.get("chapters", [])]
        source_review_id, review_result = self._load_review(store, review_id)

        scope_chapter = _review_scope_chapter(review_result)
        if chapter is not None and scope_chapter not in (None, chapter):
            raise ValueError(
                f"Review {source_review_id} 的审校范围是第 {scope_chapter} 章，"
                f"不能用 --chapter {chapter} 套用。"
            )

        changes = self._select_changes(review_result, chapter=chapter)
        if not changes:
            scope_hint = f"第 {chapter} 章" if chapter is not None else "全书"
            raise ValueError(
                f"Review {source_review_id} 在{scope_hint}没有修改建议（changes 为空），无需套用。"
            )
        self._check_fresh(review_result, loaded, source_review_id)

        # 行表 = 用户可选的候选（1-based 序号）；幂等项提前剔除并计数（R4）。
        chapter_map = {ch.index: ch for ch in loaded}
        rows: list[dict[str, Any]] = []
        skipped_idempotent = 0
        for change in changes:
            ci = change["chapter"]
            chapter_obj = chapter_map.get(ci)
            if chapter_obj is None:
                raise ValueError(f"Review 记录指向不存在的章 {ci}，请重跑 review。")
            segments = chapter_obj.text_segments
            pos = change["index"]
            if not 0 <= pos < len(segments):
                raise ValueError(
                    f"Review 记录坐标越界：ch{ci} 位置 {pos}（该章 {len(segments)} 段），请重跑 review。"
                )
            current = segments[pos].target or ""
            if current == change["suggested_target"]:
                skipped_idempotent += 1
                continue
            rows.append(
                {
                    "chapter": ci,
                    "index": pos,
                    "segment_index": segments[pos].index,
                    "current": current,
                    "suggested": change["suggested_target"],
                    "review_result": change["review_result"],
                    "issue_key_count": change["issue_key_count"],
                }
            )

        # 交互选号在建立 apply 目录之前：用户中断（EOF / 拒绝）不留 running 残档。
        chosen: set[int] = set()
        if apply_all:
            chosen = set(range(1, len(rows) + 1))
        elif select is not None:
            chosen = {int(n) for n in select(rows) if isinstance(n, int)}
        pending = [rows[n - 1] for n in sorted(chosen) if 1 <= n <= len(rows)]

        scope = {"chapter": chapter}
        run = ApplyRunStore(store.run_dir)
        run.start(scope=scope, source_review_id=source_review_id, change_count=len(rows))
        store.log_event(
            "review_apply_started",
            apply_id=run.apply_id,
            source_review_id=source_review_id,
            scope=scope,
            change_count=len(rows),
            skipped_idempotent=skipped_idempotent,
        )

        applied: list[dict[str, Any]] = []
        touched: list[int] = []
        unresolved = len([i for i in (review_result.get("issues") or []) if isinstance(i, dict)])
        try:
            # fcntl 不可重入：锁内只做 load/save_chapter 与快照，不回调本流程。
            with store.lock():
                manifest = store.load_manifest()
                statuses = {
                    item["index"]: item.get("status") for item in manifest.get("chapters", [])
                }
                by_chapter: dict[int, list[dict[str, Any]]] = {}
                for row in pending:
                    by_chapter.setdefault(row["chapter"], []).append(row)
                # 前置闸：先验完全部将触发的章，全过才开始写——否则前面章已落盘、
                # 后面章 raise = 半套用（设计 §4 步骤 1 的 status 检查是前置条件）。
                blocked = [
                    (ci, statuses.get(ci))
                    for ci in sorted(by_chapter)
                    if statuses.get(ci) != STATUS_DONE
                ]
                if blocked:
                    detail = "、".join(
                        f"章节 {ci}（status={status or 'unknown'}）" for ci, status in blocked
                    )
                    raise ValueError(
                        f"{detail} 尚未完成翻译，无法套用审校建议（零写入）。请先完成该章翻译。"
                    )
                for ci in sorted(by_chapter):
                    chapter_obj = store.load_chapter(ci)
                    segments = chapter_obj.text_segments
                    targets: list[tuple[int, dict[str, Any]]] = []
                    for row in by_chapter[ci]:
                        pos = row["index"]
                        if not 0 <= pos < len(segments):
                            raise ValueError(
                                f"Review 记录坐标越界：ch{ci} 位置 {pos}"
                                f"（该章 {len(segments)} 段），请重跑 review。"
                            )
                        if (segments[pos].target or "") == row["suggested"]:
                            skipped_idempotent += 1
                            continue
                        targets.append((pos, row))
                    if not targets:
                        continue
                    run.write_before(ci, chapter_obj.to_dict())
                    for pos, row in targets:
                        segments[pos].target = row["suggested"]
                        applied.append(
                            {
                                "chapter": ci,
                                "index": pos,
                                "review_result": row["review_result"],
                                "issue_key_count": row["issue_key_count"],
                            }
                        )
                    store.save_chapter(chapter_obj)
                    run.write_after(ci, chapter_obj.to_dict())
                    touched.append(ci)
                loaded_after = [
                    store.load_chapter(item["index"]) for item in manifest.get("chapters", [])
                ]

            after_map = {ch.index: ch for ch in loaded_after}
            subject_digest = (
                review_content_digest([after_map[ci] for ci in touched]) if touched else ""
            )
            context_digest = review_content_digest(loaded_after)
            summary = {
                "applied": len(applied),
                "skipped_idempotent": skipped_idempotent,
                "change_count": len(rows),
                "unresolved_issue_count": unresolved,
            }
            usage: dict[str, Any] = {"totals": {}}
            run.save_usage(usage)
            result = run.finish(
                status="succeeded",
                termination="completed",
                summary=summary,
                subject_content_digest=subject_digest,
                context_content_digest=context_digest,
                applied=applied,
            )
            store.log_event(
                "review_apply_finished",
                apply_id=run.apply_id,
                status="succeeded",
                applied=len(applied),
                skipped_idempotent=skipped_idempotent,
                source_review_id=source_review_id,
                chapters=touched,
            )
            return ReviewApplyOutcome(run_dir=run.run_dir, result=result, usage=usage)
        except Exception as error:  # noqa: BLE001 - 先落盘失败记录，再原样抛出
            record = error_record(error)  # SSOT：{code, error_type}，不含原始 message
            run.finish(
                status="failed",
                termination="error",
                summary={
                    "applied": len(applied),
                    "skipped_idempotent": skipped_idempotent,
                    "change_count": len(rows),
                    "unresolved_issue_count": unresolved,
                },
                subject_content_digest="",
                context_content_digest="",
                applied=applied,
                error=record,
            )
            store.log_event(
                "review_apply_finished",
                apply_id=run.apply_id,
                status="failed",
                applied=len(applied),
                source_review_id=source_review_id,
                error_code=record["code"],
                error_type=record["error_type"],
            )
            raise


__all__ = ["ApplyRunStore", "ReviewApplyOutcome", "ReviewApplyService"]
