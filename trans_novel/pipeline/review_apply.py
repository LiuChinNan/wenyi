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

2026-10-26（task ``10-26-review-apply-selection-display``）：来源不再「默认
只取最新一次 completed」，而是**候选集 + 可多选合并**：

- ``_list_candidates`` 枚举全部 viable review（completed + context digest
  与当前正文相等 + changes 非空），其余连同剔除原因一起返回给菜单显示；
- ``_merge_results`` 逐源（stamp 升序）求并 ``(chapter, index)``；同位置
  different suggested → 较新的覆盖（``superseded_count``）；same suggested →
  折叠（``folded_count``）；选中集 context digest 互不一致 → 整批拒绝；
- 行表附带 ``source``（``Segment.eff`` 全文）、``reasons[]``（按
  ``issue_key`` 跨源 join 的审校理由，服务侧封顶 3 条 + ``reason_total``）
  与 ``source_ids``（provenance），CLI 因此可在终端内展示四要素；理由池 =
  ``rounds/*/final_issues.json``（历史轮次，``changes[].issue_keys`` 可能
  指向这些）+ ``result.json["issues"]``（权威），缺键安静跳过；
- 交互分两层：来源菜单（CLI 持 console/stdin，回空集 = 取消 → 零写入零
  目录）与行选号（沿用 e9aacff 契约：零套用≠零记录）。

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

#: 行级选号回调：入参是行表，回传 1-based 序号集合。
SelectorFn = Callable[[list[dict[str, Any]]], set[int]]

#: 来源菜单回调：入参是 viable 行表与剔除清单（含原因），回传 1-based 序号集合。
#: 回空集 = 取消（service 不建 apply 目录、不写任何档）。
ReviewSelectorFn = Callable[[list[dict[str, Any]], list[dict[str, str]]], set[int]]

#: 单行显示的审校理由条数上限（其余折叠成 ``reason_total`` 差额，由 CLI 显示
#: 「…等 N 條」）。显示密度可控，且不让一份 result.json 里堆几十条理由。
MAX_REASONS = 3


@dataclass(frozen=True)
class ReviewApplyOutcome:
    """一次已完成 review-apply 的正式结果及目录。

    取消（来源菜单回空集）时 ``run_dir`` 为空串、``result["status"]`` 为
    ``"cancelled"``，代表零写入零目录。
    """

    run_dir: str
    result: dict[str, Any]
    usage: dict[str, Any]


@dataclass(frozen=True)
class ReviewCandidate:
    """一次可当作 review-apply 来源的 Review（已过 viable 闸）。"""

    review_id: str
    result: dict[str, Any]
    scope_chapter: int | None
    termination: str
    issue_count: int
    change_count: int
    context_digest: str

    def display_row(self) -> dict[str, Any]:
        """返回来源菜单显示字段（不含完整 result，避免把整份 record 交给前端）。"""
        return {
            "review_id": self.review_id,
            "scope_chapter": self.scope_chapter,
            "termination": self.termination,
            "issue_count": self.issue_count,
            "change_count": self.change_count,
        }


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

    # ── 来源解析（R1-R3）──────────────────────────────────────────────────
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

    def _load_review(self, store, review_id: str) -> tuple[str, dict[str, Any]]:
        """解析显式 ``--review-id`` 的单源 Review（含 completed 闸）。"""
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

    @staticmethod
    def _index_issues(
        raw: Any,
        pool: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, dict[str, Any]]:
        """把一组 issue dict 按 ``issue_key`` 索引进 ``pool``（同键先到先得）。

        缺失/畸形的键与条目安静跳过（「缺键安静跳过」契约）；``pool`` 传入时
        原地补充并返回，便于把多轮 issues 叠加进同一张表。
        """
        target = {} if pool is None else pool
        for issue in raw if isinstance(raw, list) else []:
            if not isinstance(issue, dict):
                continue
            key = issue.get("issue_key")
            if not isinstance(key, str) or not key or key in target:
                continue
            target[key] = {
                "type": str(issue.get("type") or ""),
                "detail": str(issue.get("detail") or ""),
                "suggestion": str(issue.get("suggestion") or ""),
            }
        return target

    @classmethod
    def _public_issues(cls, review_result: dict[str, Any]) -> dict[str, dict[str, Any]]:
        """按 ``issue_key`` 索引 result.json 的 public issues（权威版本）。"""
        return cls._index_issues(review_result.get("issues"))

    @classmethod
    def _round_issues(cls, review_dir: str) -> dict[str, dict[str, Any]]:
        """读取 ``<review_dir>/rounds/*/final_issues.json`` 的历史轮次问题。

        背景（真书实证）：``changes[].issue_keys`` 指向**任意轮**提出的问题，
        而 ``result.json["issues"]`` 只保留最终轮仍未解的那些；只用后者 join，
        review-apply 的行理由会大片空白、行头也没有 ``type×N``。例：
        ``review-20261026-003017-232725`` 的 ``changes[0].issue_keys``
        （``review-issue-5d47edd9…``, ch2 seg63）只出现在
        ``rounds/002/final_issues.json``，result.json 只有 seg73/74 两条。

        容错：``rounds/`` 缺目录、缺 ``final_issues.json``、JSON 解析失败一律
        静默跳过（与「缺键安静跳过」同口径）；轮次按目录名升序，同键先到先得。
        """
        pool: dict[str, dict[str, Any]] = {}
        rounds_dir = os.path.join(review_dir, "rounds")
        try:
            names = sorted(os.listdir(rounds_dir))
        except OSError:
            return pool
        for name in names:
            path = os.path.join(rounds_dir, name, "final_issues.json")
            if not os.path.isfile(path):
                continue
            try:
                with open(path, encoding="utf-8") as f:
                    raw = json.load(f)
            except (OSError, json.JSONDecodeError):
                continue
            cls._index_issues(raw, pool)
        return pool

    def _issue_pool(
        self,
        candidate: ReviewCandidate,
        reviews_dir: str,
    ) -> dict[str, dict[str, Any]]:
        """单个来源的完整 issue 池：历史轮次 ∪ result.json（后者权威覆盖）。"""
        pool: dict[str, dict[str, Any]] = {}
        if reviews_dir:
            pool = self._round_issues(os.path.join(reviews_dir, candidate.review_id))
        # result.json 的 public issues 对同键覆盖历史轮次（权威版本）。
        pool.update(self._public_issues(candidate.result))
        return pool

    def _build_candidate(self, name: str, result: dict[str, Any]) -> ReviewCandidate:
        """把一条已读入的 Review record 包装成候选（不做 viable 判定）。"""
        digests = result.get("content_digests")
        digests = digests if isinstance(digests, dict) else {}
        return ReviewCandidate(
            review_id=name,
            result=result,
            scope_chapter=_review_scope_chapter(result),
            termination=str(result.get("termination") or ""),
            issue_count=len([i for i in (result.get("issues") or []) if isinstance(i, dict)]),
            change_count=len(self._select_changes(result, chapter=None)),
            context_digest=str(digests.get("context") or ""),
        )

    def _list_candidates(
        self,
        store,
        loaded: list[Chapter] | None = None,
    ) -> tuple[list[ReviewCandidate], list[dict[str, str]]]:
        """枚举可用来源（R1）：viable 列表 + 剔除清单（名字 + 原因）。

        viable ⇔ ``status=completed`` 且 ``content_digests.context`` 等于当前
        正文摘要（新鲜度闸上移到候选层）且 ``changes`` 非空。排序 SSOT 复用
        ``RunStore._iter_review_results_newest``（最新在前）：菜单 ``[1]`` 即最新。
        """
        if loaded is None:
            manifest = store.load_manifest()
            loaded = [store.load_chapter(item["index"]) for item in manifest.get("chapters", [])]
        current = review_content_digest(loaded)
        viable: list[ReviewCandidate] = []
        excluded: list[dict[str, str]] = []
        for name, result in store._iter_review_results_newest():
            candidate = self._build_candidate(name, result)
            status = result.get("status")
            if status != "completed":
                excluded.append(
                    {"name": name, "reason": f"状态 {status or 'unknown'}（仅 completed 可套用）"}
                )
                continue
            if not candidate.context_digest:
                excluded.append(
                    {"name": name, "reason": "缺少 content_digests.context（无法校验新鲜度）"}
                )
                continue
            if candidate.context_digest != current:
                excluded.append({"name": name, "reason": "正文自审校后已变更（digest 不符）"})
                continue
            if not candidate.change_count:
                excluded.append({"name": name, "reason": "没有修改建议（changes 为空）"})
                continue
            viable.append(candidate)
        return viable, excluded

    @staticmethod
    def _no_source_message(excluded: list[dict[str, str]]) -> str:
        """构造「无可用来源」的 fail-loud 消息（含每条剔除原因）。"""
        if not excluded:
            return "本书尚无 Review 运行，请先运行 review 再套用建议。"
        detail = "、".join(f"{row['name']}（{row['reason']}）" for row in excluded[:8])
        suffix = "…" if len(excluded) > 8 else ""
        return (
            "没有可用的 Review 结果（仅 completed、正文未变更〔未过期〕且含修改建议的可用）；"
            f"已排除：{detail}{suffix}。请先完成 review 或重跑 review 再套用。"
        )

    @staticmethod
    def _cancelled_outcome() -> ReviewApplyOutcome:
        """来源菜单取消：零写入、零目录（不建 ApplyRunStore）。"""
        return ReviewApplyOutcome(
            run_dir="",
            result={
                "status": "cancelled",
                "termination": "cancelled",
                "source_review_id": "",
                "summary": {
                    "applied": 0,
                    "skipped_idempotent": 0,
                    "change_count": 0,
                    "source_reviews": [],
                    "superseded_count": 0,
                    "folded_count": 0,
                    "excluded_reviews": [],
                },
                "applied": [],
            },
            usage={"totals": {}},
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
                    "issue_keys": keys,
                    "issue_key_count": len(keys),
                }
            )
        return changes

    def _merge_results(
        self,
        candidates: list[ReviewCandidate],
        *,
        chapter: int | None = None,
        store: Any | None = None,
    ) -> dict[str, Any]:
        """多源 ``changes`` 求并 + newer-win 折叠 + 理由 join（R2/R5）。

        行为契约：

        - 选中集各自 ``context_digest`` 必须两两相等，否则整批 ``ValueError``
          （上下文互检：防「一次请求内容变化后 partial」导致半套用）；
        - 按 stamp **升序**遍历（``candidates`` 是最新在前，故反向）：同
          ``(chapter, index)`` 后写覆盖前写；suggested 不同 → ``superseded_count``，
          suggested 相同 → ``folded_count``（不重复列行，来源 id 合并）；
        - 每行 ``reasons[]`` 只 join **被选** review 的 issue 池（按
          ``issue_key`` 匹配，缺键安静跳过、去重），最多 ``MAX_REASONS`` 条，
          总数记 ``reason_total`` 供 CLI 显示「…等 N 條」；
        - issue 池 = ``rounds/*/final_issues.json``（历史轮次）∪
          ``result.json["issues"]``（权威）。只给 ``store`` 时才读历史轮次
          （viable 候选才走到这里，不给 store 的调用端不产生额外 IO）。
        """
        contexts = {candidate.context_digest for candidate in candidates}
        if len(contexts) > 1:
            raise ValueError(
                "选中的 Review 来自不同的正文状态（context digest 不一致），拒绝合并"
                "（零写入）。请重跑 review 后再套用。"
            )

        reviews_dir = str(getattr(store, "reviews_dir", "") or "") if store is not None else ""
        merged: dict[tuple[int, int], dict[str, Any]] = {}
        superseded = 0
        folded = 0
        pools: list[dict[str, dict[str, Any]]] = []
        for candidate in reversed(candidates):  # stamp 升序：较新的后写覆盖较旧的
            pools.append(self._issue_pool(candidate, reviews_dir))
            for change in self._select_changes(candidate.result, chapter=chapter):
                key = (change["chapter"], change["index"])
                existing = merged.get(key)
                if (
                    existing is not None
                    and existing["suggested_target"] == change["suggested_target"]
                ):
                    folded += 1
                    existing["issue_keys"] = sorted(
                        set(existing["issue_keys"]) | set(change["issue_keys"])
                    )
                    if candidate.review_id not in existing["source_ids"]:
                        existing["source_ids"].append(candidate.review_id)
                    continue
                if existing is not None:
                    superseded += 1
                merged[key] = {
                    "chapter": change["chapter"],
                    "index": change["index"],
                    "suggested_target": change["suggested_target"],
                    "review_result": change["review_result"],
                    "issue_keys": list(change["issue_keys"]),
                    "source_ids": [candidate.review_id],
                }

        for row in merged.values():
            row["source_ids"] = sorted(set(row["source_ids"]), reverse=True)  # 新→舊（stamp 可比）
            reasons: list[dict[str, str]] = []
            for pool in pools:
                for issue_key in row["issue_keys"]:  # sorted 列表 → 输出确定
                    issue = pool.get(issue_key)
                    if issue is None:
                        continue
                    entry = {
                        "type": issue["type"],
                        "detail": issue["detail"],
                        "suggestion": issue["suggestion"],
                    }
                    if entry not in reasons:
                        reasons.append(entry)
            row["reasons"] = reasons[:MAX_REASONS]
            row["reason_total"] = len(reasons)

        return {
            "changes": [merged[key] for key in sorted(merged)],
            "superseded_count": superseded,
            "folded_count": folded,
        }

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
        select_reviews: ReviewSelectorFn | None = None,
        select: SelectorFn | None = None,
        progress: ProgressFn | None = None,
    ) -> ReviewApplyOutcome:
        """把选定 Review 的 ``changes`` 写回正式章节。

        来源解析（R1-R4；2026-10-26 起不再「默认只取最新」）：

        - ``review_id`` 给了 → 单源直通（``select_reviews`` 被忽略）；
        - ``apply_all=True`` → 合并全部 viable review，免来源菜单；
        - ``select_reviews`` 回调 → 来源菜单（CLI 持 console/stdin）；回调回
          空集 = 取消 → **零写入零目录**；
        - 三者皆无 → 合并全部 viable（API 安全默认：仍靠行级选号决定写不写）。

        ``select`` 是行级选号回调（1-based 序号集合，CLI 负责打印与 stdin），
        ``apply_all=True`` 时行级也不交互（全选）。无行级选号 → 零写入但
        **仍落 result.json**（安全默认：service 不自作主张改正文）。
        ``--chapter`` 过滤器作用在**合并后**的 changes 上。
        """
        store = self._preparation.locate_existing(input_path, progress=progress)
        manifest = store.load_manifest()
        loaded = [store.load_chapter(item["index"]) for item in manifest.get("chapters", [])]

        excluded: list[dict[str, str]] = []
        if review_id:
            name, result = self._load_review(store, review_id)
            self._check_fresh(result, loaded, name)
            scope_chapter = _review_scope_chapter(result)
            if chapter is not None and scope_chapter not in (None, chapter):
                raise ValueError(
                    f"Review {name} 的审校范围是第 {scope_chapter} 章，"
                    f"不能用 --chapter {chapter} 套用。"
                )
            candidates = [self._build_candidate(name, result)]
        else:
            viable, excluded = self._list_candidates(store, loaded)
            if not viable:
                raise ValueError(self._no_source_message(excluded))
            if apply_all or select_reviews is None:
                candidates = list(viable)
            else:
                chosen = {
                    int(n)
                    for n in select_reviews([c.display_row() for c in viable], excluded)
                    if isinstance(n, int)
                }
                picked = [viable[n - 1] for n in sorted(chosen) if 1 <= n <= len(viable)]
                if not picked:
                    return self._cancelled_outcome()
                candidates = picked
            for candidate in candidates:
                self._check_fresh(candidate.result, loaded, candidate.review_id)

        merged = self._merge_results(candidates, chapter=chapter, store=store)
        changes = merged["changes"]
        source_reviews = [candidate.review_id for candidate in candidates]
        if not changes:
            sources = "、".join(source_reviews)
            scope_hint = f"第 {chapter} 章" if chapter is not None else "全书"
            if chapter is not None and all(
                candidate.scope_chapter not in (None, chapter) for candidate in candidates
            ):
                raise ValueError(
                    f"Review {sources} 的审校范围不含第 {chapter} 章，"
                    f"不能用 --chapter {chapter} 套用。"
                )
            raise ValueError(
                f"Review {sources} 在{scope_hint}没有修改建议（changes 为空），无需套用。"
            )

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
                    "source": segments[pos].eff,
                    "current": current,
                    "suggested": change["suggested_target"],
                    "review_result": change["review_result"],
                    "issue_key_count": len(change["issue_keys"]),
                    "source_ids": list(change["source_ids"]),
                    "reasons": list(change["reasons"]),
                    "reason_total": change["reason_total"],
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
        source_review_id = source_reviews[0]
        run = ApplyRunStore(store.run_dir)
        run.start(scope=scope, source_review_id=source_review_id, change_count=len(rows))
        store.log_event(
            "review_apply_started",
            apply_id=run.apply_id,
            source_review_id=source_review_id,
            source_reviews=list(source_reviews),
            scope=scope,
            change_count=len(rows),
            skipped_idempotent=skipped_idempotent,
            superseded_count=merged["superseded_count"],
            folded_count=merged["folded_count"],
        )

        applied: list[dict[str, Any]] = []
        touched: list[int] = []
        unresolved = sum(candidate.issue_count for candidate in candidates)

        def _summary() -> dict[str, Any]:
            """终局/失败摘要（R7：新增来源与合并统计，其余字段沿用 e9aacff）。"""
            return {
                "applied": len(applied),
                "skipped_idempotent": skipped_idempotent,
                "change_count": len(rows),
                "unresolved_issue_count": unresolved,
                "source_reviews": list(source_reviews),
                "superseded_count": merged["superseded_count"],
                "folded_count": merged["folded_count"],
                "excluded_reviews": [dict(row) for row in excluded],
            }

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
            summary = _summary()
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
                source_reviews=list(source_reviews),
                chapters=touched,
            )
            return ReviewApplyOutcome(run_dir=run.run_dir, result=result, usage=usage)
        except Exception as error:  # noqa: BLE001 - 先落盘失败记录，再原样抛出
            record = error_record(error)  # SSOT：{code, error_type}，不含原始 message
            run.finish(
                status="failed",
                termination="error",
                summary=_summary(),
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
                source_reviews=list(source_reviews),
                error_code=record["code"],
                error_type=record["error_type"],
            )
            raise


__all__ = [
    "ApplyRunStore",
    "ReviewApplyOutcome",
    "ReviewApplyService",
    "ReviewCandidate",
]
