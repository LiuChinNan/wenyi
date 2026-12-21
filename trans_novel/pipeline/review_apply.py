"""review-apply（mutation stage）：把 Review 影子修改建议落进正式章节。

Review 是只读阶段（``review_workflow.py`` 头部契约）：每轮 Fix 只更新内存
overlay 与 ``reviews/<id>/result.json`` 的 ``changes[]``，正式
``chapters/ch<N>.json`` 永不被改。本服务是 ``changes[].suggested_target``
唯一的落盘入口——纯落盘、零 LLM：

1. 来源闸：``changes`` 非空即可套（2026-10-26 task
   ``10-26-review-apply-any-status`` 定案：**``status`` 不参与判定**——
   Review 对 ``chapters/`` 是只读阶段，running/failed 记录与 completed 有
   同样的 write-once 语义；且 ``changes`` 只在 Review ``finish`` 时写进
   ``result.json``，未完成记录必然零 changes，自然落「没有修改建议」。用户
   可见的剔除理由标真实状态（跑完零建议 ≠ 未跑完），菜单对非 completed 来源
   打「未完成」标记，仅提示不阻擋）；
2. 逐段新鲜度闸（2026-10-26 task ``10-26-review-apply-segment-gate``）：
   判据是**每段**的 ``base_target``（Review 当时该段正式译文）对当前
   ``segment.target`` 的三态 diff，而不是整本正文 digest。旧做法（全书
   ``review_content_digest`` 比对）粒度远大于套用粒度：套 1 段即污染全书
   digest，同一次 Review 其余章的整批建议立刻全数被剔——逐章人工 apply
   工作流被整批冻结（真书实证 apply-20261026-082108-199324）。三态：
   ``current == suggested`` → 幂等跳过（``skipped_idempotent``）；
   ``current == base_target`` → 可套用；其余（正文已被人工改过）→
   静默跳过并计 ``stale_skipped``（不列行、不写入）。
   **旧格式记录**（``changes[]`` 无 ``base_target``）不整批判过期：走
   ``_SnapshotChain`` 从 ``applies/`` 快照链回推各段审校当时的 target
   （见该类 docstring），回推不能证明者才计 ``stale_skipped``；
3. 坐标：``(chapter, index)`` 的 ``index`` 是 Review 侧
   ``enumerate(chapter.text_segments)`` 的位置，**不是** ``Segment.index``
   字段（``text_segments`` 过滤空白源文段，两者可分歧）；
4. 只改 ``segment.target``（``polished`` / ``source`` / 段拓扑不动）；
5. 有变更的章写 ``applies/apply-<ts>/before|after/ch<N>.json`` 整章快照
   （before 即回滚源），``write_json_atomic`` 原子落盘；
6. 摘要另帶 ``unresolved_issues[]``（照抄來源 ``result.json["issues"]``，即
   Review 最終輪仍未解的問題）：這些 issue **沒有對應改寫**——真語料實證
   （2026-10-28，``state/`` 5 本書全部 review record）135/135 條 issue 的
   ``issue_key`` 都不與任何 ``changes[].issue_keys`` 相交，故本服務無從下手，
   只能重跑 review。CLI 據此措辭，避免讀成「套用跳過了它們」。

2026-10-26（task ``10-26-review-apply-selection-display``）：来源不再「默认
只取最新一次 completed」，而是**候选集 + 可多选合并**：

- ``_list_candidates`` 枚举全部 viable review（``changes`` 非空，**status 不参与
  判定**），其余连同剔除原因一起返回给菜单显示（正文 digest 也不再参与
  viability，见下条）；
- ``_merge_results`` 逐源（stamp 升序）求并 ``(chapter, index)``；同位置
  different suggested → 较新的覆盖（``superseded_count``）；same suggested →
  折叠（``folded_count``）；行携带 ``base_target`` 供逐段三态闸使用；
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
from .preparation import PreparationService, ProgressFn
from .review_salvage import SALVAGED_RESULT, load_catalog, salvageable_count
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


def parse_chapter_ranges(raw: str) -> frozenset[int]:
    """把章范围语法解析成章集合：``"2-5,7"`` → ``frozenset({2,3,4,5,7})``。

    规则（0 起、范围含头含尾，与 ``--chapter`` 同口径）：

    - 片段以 ``,`` 分隔，容忍前后空白与尾逗号；
    - ``a`` = 单章 ``a``；``a-b`` = 闭区间；
    - 负数、非数字、``5-2``（起 > 止）、空片段以外的空字串 → ``ValueError``
      （消息带原文，CLI 直接打印）。

    空输入（``""`` / 只有空白与逗号）同样报错——**不得**静默当成「全部章」。
    """
    text = raw.strip()
    if not text:
        raise ValueError("章范围为空，请写如 2-5,7")
    chapters: set[int] = set()
    for chunk in text.split(","):
        part = chunk.strip()
        if not part:
            continue
        if "-" in part:
            left, _, right = part.partition("-")
            start_text, end_text = left.strip(), right.strip()
            if not start_text.isdigit() or not end_text.isdigit():
                raise ValueError(f"章范围 {part!r} 格式非法，应为 起始-结束（如 2-5）")
            start, end = int(start_text), int(end_text)
            if start > end:
                raise ValueError(f"章范围 {part!r} 起大于止（{start} > {end}）")
        else:
            if not part.isdigit():
                raise ValueError(f"章范围 {part!r} 格式非法，应为非负整数")
            start = end = int(part)
        chapters.update(range(start, end + 1))
    if not chapters:
        raise ValueError("章范围为空，请写如 2-5,7")
    return frozenset(chapters)


def _scope_label(chapters: set[int] | frozenset[int] | None) -> str:
    """把章集合转成用户可见标签：``全书`` / ``第 3 章`` / ``第 2、3 章``。"""
    if not chapters:
        return "全书"
    ordered = sorted(chapters)
    if len(ordered) == 1:
        return f"第 {ordered[0]} 章"
    return "第 " + "、".join(str(ci) for ci in ordered) + " 章"


def _opt_int(value: Any) -> int | None:
    """Review issue 行的 ``chapter``/``index`` 归一为 int；缺失或畸形回 ``None``。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


@dataclass(frozen=True)
class ReviewCandidate:
    """一次可当作 review-apply 来源的 Review（已过 viable 闸）。

    ``context_digest`` 仅供人读/统计（Review 当时全书正文摘要），
    **不再参与 viability 或合并判定**（2026-10-26 逐段新鲜度闸）。
    """

    review_id: str
    result: dict[str, Any]
    scope_chapter: int | None
    termination: str
    issue_count: int
    change_count: int
    context_digest: str
    started_at: str = ""
    status: str = ""
    #: 中断记录可抢救的 issue 数（``changes`` 为空时才解析，见 review_salvage）。
    salvageable_count: int = 0
    #: 來源最終輪仍未解的問題（``result.json["issues"]``）：fixer 未產出改寫，
    #: 本服務無從下手（見模組 docstring 第 6 點與真語料實證）。元素為緊湊行
    #: ``{review_id, chapter, segment_index, type, detail, suggestion}``——
    #: ``detail``/``suggestion`` 全量保留（LLM 產出不因長度丟棄），完整清單另見
    #: ``applies/<id>/result.json`` 的 ``summary.unresolved_issues``。
    unresolved_issues: tuple[dict[str, Any], ...] = ()

    def display_row(self) -> dict[str, Any]:
        """返回来源菜单显示字段（不含完整 result，避免把整份 record 交给前端）。"""
        return {
            "review_id": self.review_id,
            "scope_chapter": self.scope_chapter,
            "status": self.status,
            "termination": self.termination,
            "issue_count": self.issue_count,
            "change_count": self.change_count,
            "salvageable_count": self.salvageable_count,
        }


#: apply 目录名前缀（``applies/apply-<stamp>``，与 ``StageRun`` 同构）。
_APPLY_DIR_PREFIX = "apply-"

#: stage 目录名时间戳格式（``StageRun`` / ``ReviewRunStore`` 共用）。
_STAMP_FORMAT = "%Y%m%d-%H%M%S-%f"


def _parse_moment(value: Any) -> datetime | None:
    """把 ISO 时间串解析成带时区的 ``datetime``；缺失或畸形回 ``None``。"""
    if not isinstance(value, str) or not value:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else moment.astimezone()


def _stamp_moment(stamp: str) -> datetime | None:
    """按目录名时间戳（本地时区）解析时刻；malformed 回 ``None``。"""
    try:
        return datetime.strptime(stamp, _STAMP_FORMAT).astimezone()
    except ValueError:
        return None


@dataclass(frozen=True)
class _ApplyRecord:
    """一次 review-apply 的可核对信息（旧格式 base 重建用）。

    ``touched`` 为 ``None`` 代表 ``result.json`` 缺失/损坏——触碰面不可知，
    调用端把 ``unverified_chapters`` 内的段判为「无法核对」（fail-soft），
    不冒充「没动过」。
    """

    apply_id: str
    stamp: str
    finished_at: datetime | None
    order: float
    touched: frozenset[tuple[int, int]] | None
    unverified_chapters: frozenset[int]


class _SnapshotChain:
    """（服务私有）旧格式 Review 的逐段 ``base_target`` 重建。

    背景：2026-10-26 之前落盘的 Review record，``changes[]`` 里没有
    ``base_target``（该字段是本 task 才写入的），若整批视作过期，真书 8 条
    旧记录的建议**全部不可用**。但 review-apply 自身留下了可回推的证据：
    每次 apply 只 mutate ``result.applied[]`` 列到的段，并为每个被改章留
    ``before/ch<N>.json``（覆写前整章）与 ``finished_at``。于是对 ``(章, 段位置)``：

    1. 没有任何「晚于该 Review 开始」的 apply 动过它 → 自审校以来未经 apply
       改动 → base = 当前值（可套用）；
    2. 有 → 取**最后一次**动过它的 apply 的 ``before`` 快照同位置值（即那次
       覆写前的正文 = 当时的基线）；
    3. 快照缺失/记录损坏/Review 缺 ``started_at`` → 无法核对 → 回 ``None``
       + 原因，调用端计 ``stale_skipped``（fail-soft，与三态同语义）。

    **位置语义**（易错）：``before/ch<N>.json`` 是整章 ``to_dict()``，含空白
    源文段；而 ``applied[].index`` / Review 的 ``index`` 是
    ``enumerate(text_segments)`` 位置。故读值前先按「非空 ``source``」过滤，
    与审校/套用侧同口径。

    已知局限（设计已接受）：只认 apply 通道的改动。若用户在 Review 之后
    **手工**改过某段且该段从未被 apply 触碰过，本回推看不到这次改动
    （旧格式记录本就没有基线可比），仍会判可套用。新格式记录走
    ``base_target`` 快路径，不受此限。
    """

    def __init__(self, book_run_dir: str, review_started_at: str):
        self._applies_dir = os.path.join(book_run_dir, "applies")
        self._started = _parse_moment(review_started_at)
        self._start_stamp = (
            self._started.strftime(_STAMP_FORMAT) if self._started is not None else ""
        )
        self._records: list[_ApplyRecord] | None = None

    # ── 记录扫描（每次 run 只扫一次，命中才建实例）──────────────────────
    @staticmethod
    def _snapshot_chapters(run_dir: str) -> frozenset[int]:
        """从 ``before/`` 快照文件名反推该 apply 触碰过的章集合。"""
        chapters: set[int] = set()
        try:
            names = os.listdir(os.path.join(run_dir, "before"))
        except OSError:
            return frozenset()
        for name in names:
            if not (name.startswith("ch") and name.endswith(".json")):
                continue
            stem = name[2:-5]
            if stem.isdigit():
                chapters.add(int(stem))
        return frozenset(chapters)

    def _load_record(self, name: str) -> _ApplyRecord:
        """读取一条 apply 目录的时点与触碰面（坏记录退化为「不可核对」）。"""
        run_dir = os.path.join(self._applies_dir, name)
        stamp = name[len(_APPLY_DIR_PREFIX) :] if name.startswith(_APPLY_DIR_PREFIX) else name
        data: Any = None
        try:
            with open(os.path.join(run_dir, "result.json"), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError):
            data = None
        finished: datetime | None = None
        touched: frozenset[tuple[int, int]] | None = None
        if isinstance(data, dict):
            finished = _parse_moment(data.get("finished_at"))
            applied = data.get("applied")
            if isinstance(applied, list):
                pairs: set[tuple[int, int]] = set()
                for row in applied:
                    if not isinstance(row, dict):
                        continue
                    ci, pos = row.get("chapter"), row.get("index")
                    if isinstance(ci, int) and not isinstance(ci, bool):
                        if isinstance(pos, int) and not isinstance(pos, bool):
                            pairs.add((ci, pos))
                touched = frozenset(pairs)
        snapshots = self._snapshot_chapters(run_dir)
        # 有快照却不在 applied[] 的章 = 记录与快照不一致（半套用/损坏）→ 不可核对。
        unverified = snapshots if touched is None else snapshots - {ci for ci, _ in touched}
        moment = _stamp_moment(stamp)
        order = (
            finished.timestamp()
            if finished is not None
            else (moment.timestamp() if moment is not None else 0.0)
        )
        return _ApplyRecord(
            apply_id=name,
            stamp=stamp,
            finished_at=finished,
            order=order,
            touched=touched,
            unverified_chapters=frozenset(unverified),
        )

    def _all_records(self) -> list[_ApplyRecord]:
        """按目录名升序返回全部 apply 记录（惰性、单次缓存）。"""
        if self._records is not None:
            return self._records
        records: list[_ApplyRecord] = []
        try:
            names = sorted(os.listdir(self._applies_dir))
        except OSError:
            self._records = records
            return records
        for name in names:
            if not name.startswith(_APPLY_DIR_PREFIX):
                continue
            if not os.path.isdir(os.path.join(self._applies_dir, name)):
                continue
            records.append(self._load_record(name))
        self._records = records
        return records

    def _is_after_review(self, record: _ApplyRecord) -> bool:
        """该 apply 是否晚于来源 Review 开始（无时点信息时保守判「晚于」）。"""
        if self._started is None:
            return True
        if record.finished_at is not None:
            return record.finished_at > self._started
        return record.stamp > self._start_stamp

    def _before_target(self, apply_id: str, chapter: int, index: int) -> str | None:
        """读某次 apply 的 ``before/ch<N>.json`` 在 ``text_segments`` 位置的值。"""
        path = os.path.join(self._applies_dir, apply_id, "before", f"ch{chapter}.json")
        try:
            with open(path, encoding="utf-8") as f:
                snapshot = json.load(f)
        except (OSError, json.JSONDecodeError):
            return None
        segments = snapshot.get("segments") if isinstance(snapshot, dict) else None
        if not isinstance(segments, list):
            return None
        texts = [
            segment
            for segment in segments
            if isinstance(segment, dict) and str(segment.get("source") or "").strip()
        ]
        if not 0 <= index < len(texts):
            return None
        target = texts[index].get("target")
        if target is None:
            return ""
        return target if isinstance(target, str) else None

    # ── 对外：回推单段 base ───────────────────────────────────────────────
    def resolve(self, chapter: int, index: int, current: str) -> tuple[str | None, str]:
        """回推 ``(章, 段位置)`` 审校当时的 target；不可核对回 ``(None, 原因)``。"""
        if self._started is None:
            return None, "来源 Review 缺 started_at，无法比对 apply 快照时序"
        post = [record for record in self._all_records() if self._is_after_review(record)]
        for record in post:
            if chapter in record.unverified_chapters:
                return None, f"apply {record.apply_id} 记录/快照损坏无法核对"
        hits = [
            record
            for record in post
            if record.touched is not None and (chapter, index) in record.touched
        ]
        if not hits:
            # 无 apply 触碰 → 自审校以来该段未经 apply 改动。
            return current, ""
        newest = max(hits, key=lambda record: record.order)
        value = self._before_target(newest.apply_id, chapter, index)
        if value is None:
            return None, f"apply {newest.apply_id} 的 before 快照缺失无法核对"
        return value, ""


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

    def _load_review(self, store, review_id: str) -> tuple[str, dict[str, Any]]:
        """解析显式 ``--review-id`` 的单源 Review（任意 status 皆可）。"""
        name, path = self._review_result_path(store, review_id)
        try:
            with open(path, encoding="utf-8") as f:
                result = json.load(f)
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError(f"Review {name} 的 result.json 无法读取：{error}") from None
        if not isinstance(result, dict):
            raise ValueError(f"Review {name} 的 result.json 格式非法（需为对象）。")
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

    def _build_candidate(
        self,
        name: str,
        result: dict[str, Any],
        *,
        run_dir: str = "",
        current_of: Any | None = None,
    ) -> ReviewCandidate:
        """把一条已读入的 Review record 包装成候选（不做 viable 判定）。

        ``changes`` 为空的记录才去解析抢救残料（中断 Review 的 issues，见
        ``review_salvage``）——有 changes 的来源永不抢救，也就不产生额外 IO。
        """
        digests = result.get("content_digests")
        digests = digests if isinstance(digests, dict) else {}
        changes = self._select_changes(result, chapter=None)
        started_at = str(result.get("started_at") or "")
        # ``issues`` = Review 最終輪仍未解項（無對應改寫，故無法套用）；同时是
        # ``issue_count`` 與 ``unresolved_issues`` 的唯一來源，避免兩處各數一次。
        issues = [i for i in (result.get("issues") or []) if isinstance(i, dict)]
        unresolved = tuple(
            {
                "review_id": name,
                "chapter": _opt_int(issue.get("chapter")),
                "segment_index": _opt_int(issue.get("index")),
                "type": str(issue.get("type") or ""),
                "detail": str(issue.get("detail") or ""),
                "suggestion": str(issue.get("suggestion") or ""),
            }
            for issue in issues
        )
        salvageable = 0
        if not changes and run_dir and started_at:
            # current_of 讓差量式建議能安全落地、片段級建議被擋掉（真書事故後收緊）。
            salvageable = salvageable_count(run_dir, name, started_at, current_of=current_of)
        return ReviewCandidate(
            review_id=name,
            result=result,
            scope_chapter=_review_scope_chapter(result),
            termination=str(result.get("termination") or ""),
            issue_count=len(issues),
            change_count=len(changes),
            context_digest=str(digests.get("context") or ""),
            started_at=started_at,
            status=str(result.get("status") or ""),
            salvageable_count=salvageable,
            unresolved_issues=unresolved,
        )

    def _list_candidates(
        self,
        store,
        *,
        current_of: Any | None = None,
    ) -> tuple[list[ReviewCandidate], list[ReviewCandidate], list[dict[str, str]]]:
        """枚举来源：viable / 可抢救（salvageable）/ 剔除清单（名字 + 原因）。

        viable ⇔ ``changes`` 非空——**``status`` 不参与判定**（2026-10-26 task
        ``10-26-review-apply-any-status``：任何状态都可套用），也**与正文 digest
        无关**（逐段闸改造：正文新鲜度在 ``run`` 里逐段核 ``base_target``，见模块
        docstring）。排序 SSOT 复用 ``RunStore._iter_review_results_newest``
        （最新在前）：菜单 ``[1]`` 即最新。

        第三类 **salvageable**（2026-10-26 task ``10-26-review-apply-salvage``）：
        ``changes`` 为空但 chunks/rounds 里留有带完整改写文本的 issues——已跑完
        部分的审校工作的残料。**显式 opt-in**：交互选号即同意，`--all`/`--review-id`
        需 `--salvage`（见 ``run``）。
        """
        viable: list[ReviewCandidate] = []
        salvageable: list[ReviewCandidate] = []
        excluded: list[dict[str, str]] = []
        run_dir = str(getattr(store, "run_dir", "") or "")
        for name, result in store._iter_review_results_newest():
            candidate = self._build_candidate(name, result, run_dir=run_dir, current_of=current_of)
            if candidate.change_count:
                viable.append(candidate)
                continue
            if candidate.salvageable_count:
                salvageable.append(candidate)
                continue
            # 剔除理由标真实状态：跑完但零建议 ≠ 未跑完（用户据此判断要不要重跑）。
            status = candidate.status
            reason = (
                "没有修改建议（changes 为空）"
                if status == "completed"
                else f"没有修改建议（状态 {status or 'unknown'}，未跑完即中止）"
            )
            excluded.append({"name": name, "reason": reason})
        return viable, salvageable, excluded

    @staticmethod
    def _no_source_message(excluded: list[dict[str, str]], *, salvageable: int = 0) -> str:
        """构造「无可用来源」的 fail-loud 消息（含每条剔除原因）。"""
        if not excluded:
            return "本书尚无 Review 运行，请先运行 review 再套用建议。"
        detail = "、".join(f"{row['name']}（{row['reason']}）" for row in excluded[:8])
        suffix = "…" if len(excluded) > 8 else ""
        salvage_hint = (
            f"另有 {salvageable} 个中断记录可抢救（加 --salvage 纳入）。" if salvageable else ""
        )
        return (
            "没有可用的 Review 结果（需含修改建议）；"
            f"已排除：{detail}{suffix}。{salvage_hint}请先完成 review 或重跑 review 再套用。"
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
                    "stale_skipped": 0,
                    "stale_superseded": 0,
                    "salvaged_count": 0,
                    "salvage_conflict_count": 0,
                    "salvage_skipped": 0,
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
    def _select_changes(
        review_result: dict[str, Any],
        *,
        chapter: int | None = None,
        chapters: frozenset[int] | None = None,
    ) -> list[dict]:
        """抽取可用 ``changes``（条目级丢弃畸形项，不静默改坐标）。

        ``base_target`` 是 Review 当时该段正式译文（旧格式记录无此字段 →
        ``None``，由 ``_SnapshotChain`` 从 apply 快照链回推，见 ``run``）。
        缺失即 ``None``，不做补算（补算等于用今天的正文冒充审校基线，会掩盖
        人工改动）。
        """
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
            if chapters is not None:
                if ci not in chapters:
                    continue
            elif chapter is not None and ci != chapter:
                continue
            keys = [k for k in change.get("issue_keys") or [] if isinstance(k, str) and k]
            base_target = change.get("base_target")
            changes.append(
                {
                    "chapter": ci,
                    "index": index,
                    "base_target": base_target if isinstance(base_target, str) else None,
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
        chapters: frozenset[int] | None = None,
        store: Any | None = None,
        current_of: Any | None = None,
    ) -> dict[str, Any]:
        """多源 ``changes`` 求并 + newer-win 折叠 + 理由 join（R2/R5）。

        行为契约：

        - 选中集**不再做 context digest 互检**（2026-10-26 逐段闸改造：正文
          新鲜度按段核 ``base_target``，跨源合并只需坐标可对齐）；
        - 按 stamp **升序**遍历（``candidates`` 是最新在前，故反向）：同
          ``(chapter, index)`` 后写覆盖前写；suggested 不同 → ``superseded_count``，
          suggested 相同 → ``folded_count``（不重复列行，来源 id 合并）；
          行保留胜出来源的 ``base_target`` 与 ``review_started_at``（旧格式
          来源 ``base_target`` 为 ``None`` 时，折叠中若较新来源有基线则顶替，
          省一次快照链回推）；
        - 每行 ``reasons[]`` 只 join **被选** review 的 issue 池（按
          ``issue_key`` 匹配，缺键安静跳过、去重），最多 ``MAX_REASONS`` 条，
          总数记 ``reason_total`` 供 CLI 显示「…等 N 條」；
        - issue 池 = ``rounds/*/final_issues.json``（历史轮次）∪
          ``result.json["issues"]``（权威）。只给 ``store`` 时才读历史轮次
          （viable 候选才走到这里，不给 store 的调用端不产生额外 IO）。
        """
        reviews_dir = str(getattr(store, "reviews_dir", "") or "") if store is not None else ""
        run_dir = str(getattr(store, "run_dir", "") or "") if store is not None else ""
        merged: dict[tuple[int, int], dict[str, Any]] = {}
        superseded = 0
        folded = 0
        salvage_conflicts = 0
        pools: list[dict[str, dict[str, Any]]] = []
        for candidate in reversed(candidates):  # stamp 升序：较新的后写覆盖较旧的
            pools.append(self._issue_pool(candidate, reviews_dir))
            started_at = candidate.started_at
            changes_here = self._select_changes(
                candidate.result, chapter=chapter, chapters=chapters
            )
            if not changes_here and candidate.salvageable_count and run_dir:
                # 中断记录（changes 恒为空）：把 chunks/rounds 的残料升格成 change 行。
                catalog = load_catalog(
                    run_dir, candidate.review_id, started_at, current_of=current_of
                )
                salvage_conflicts += catalog.conflicts
                changes_here = [
                    {key: value for key, value in row.items() if key != "salvage_issue"}
                    for row in catalog.changes
                    if (
                        row["chapter"] in chapters
                        if chapters is not None
                        else chapter is None or row["chapter"] == chapter
                    )
                ]
                salvage_pool = {
                    row["issue_keys"][0]: row["salvage_issue"]
                    for row in catalog.changes
                    if row.get("salvage_issue") and row["issue_keys"]
                }
                if salvage_pool:
                    pools.append(salvage_pool)
            for change in changes_here:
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
                    # 折叠时优先用**较新**来源已知的基线：旧格式来源 base 为 None 时
                    # 由新来源顶替，省掉一次快照链回推（仍是审校当时真值）。
                    if existing["base_target"] is None and change["base_target"] is not None:
                        existing["base_target"] = change["base_target"]
                        existing["review_started_at"] = started_at
                    continue
                if existing is not None:
                    superseded += 1
                merged[key] = {
                    "chapter": change["chapter"],
                    "index": change["index"],
                    "base_target": change["base_target"],
                    "review_started_at": started_at,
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
            "salvage_conflict_count": salvage_conflicts,
        }

    # ── 主流程 ───────────────────────────────────────────────────────────
    def run(
        self,
        input_path: str,
        *,
        review_id: str | None = None,
        chapter: int | None = None,
        chapters: frozenset[int] | None = None,
        apply_all: bool = False,
        salvage: bool = False,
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

        ``salvage``（2026-10-26 task ``10-26-review-apply-salvage``）：纳入
        ``changes`` 为空但留有残料的**中断 Review**（running/failed 的 chunks
        issues，见 ``review_salvage``）。**显式 opt-in**：``--all`` / 无回呼时只看
        此旗标；交互来源菜单会把抢救来源一并列出（选号 = 明确同意）；
        ``--review-id`` 遇零 changes 且可抢救时，未带旗标即报错并提示。

        ``select`` 是行级选号回调（1-based 序号集合，CLI 负责打印与 stdin），
        ``apply_all=True`` 时行级也不交互（全选）。无行级选号 → 零写入但
        **仍落 result.json**（安全默认：service 不自作主张改正文）。
        ``--chapter`` 过滤器作用在**合并后**的 changes 上。

        新鲜度（2026-10-26 起逐段）：每个 change 与**当前该段**做三态 diff
        （``current == suggested`` → 幂等；``current == base_target`` → 可套用；
        其余 → ``stale_skipped`` 静默跳过），锁外先筛一次供行选号，锁内
        ``load_chapter`` 后以同一语义复核一次（防选号期间的并发/人工改动）。
        旧格式记录（无 ``base_target``）的 base 由 ``_SnapshotChain`` 从
        ``applies/`` 快照链回推；回推不出（快照/记录损坏、Review 缺
        ``started_at``）才判 ``stale_skipped``——不再整批按过期处理。
        """
        if chapter is not None and chapters is not None:
            raise ValueError("chapter 与 chapters 互斥，请择一使用。")
        selected: frozenset[int] | None = (
            chapters
            if chapters is not None
            else (frozenset({chapter}) if chapter is not None else None)
        )
        store = self._preparation.locate_existing(input_path, progress=progress)
        manifest = store.load_manifest()
        loaded = [store.load_chapter(item["index"]) for item in manifest.get("chapters", [])]
        chapter_map = {ch.index: ch for ch in loaded}

        def current_of(ci: int, pos: int) -> str | None:
            """当前正式译文（抢救建议解析用；缺章/越界回 None）。"""
            chapter_obj = chapter_map.get(ci)
            if chapter_obj is None:
                return None
            segments = chapter_obj.text_segments
            if not 0 <= pos < len(segments):
                return None
            return segments[pos].target or ""

        excluded: list[dict[str, str]] = []
        salvage_skipped = 0
        if review_id:
            name, result = self._load_review(store, review_id)
            scope_chapter = _review_scope_chapter(result)
            if selected is not None and scope_chapter not in (None, *selected):
                raise ValueError(
                    f"Review {name} 的审校范围是第 {scope_chapter} 章，"
                    f"不能用{_scope_label(selected)}的范围套用。"
                )
            candidate = self._build_candidate(
                name, result, run_dir=store.run_dir, current_of=current_of
            )
            if not candidate.change_count and not candidate.salvageable_count:
                # 唯一判据是「有没有可套的东西」；状态只进文案（跑完零建议 ≠ 未跑完）。
                status = candidate.status
                label = "" if status == "completed" else f"，状态 {status or 'unknown'}"
                raise ValueError(f"Review {name} 没有可套用的修改建议（changes 为空{label}）。")
            if not candidate.change_count and not salvage:
                raise ValueError(
                    f"Review {name} 没有 fix 阶段后的修改建议（changes 为空），"
                    f"但可从中断记录抢救 {candidate.salvageable_count} 条建议"
                    "（未经 fix 阶段；核对后加 --salvage 纳入）。"
                )
            candidates = [candidate]
            # 单源直通仍要看全部 viable 源：现値可能来自别次 Review 的建议（跨批
            # 取代判定需要这份索引），见下方 superseded 注記。
            viable_all, _, _ = self._list_candidates(store, current_of=current_of)
        else:
            viable, salvageable_sources, excluded = self._list_candidates(
                store, current_of=current_of
            )
            if apply_all or select_reviews is None:
                # 非交互才谈「跳过」：交互菜单本就把搶救來源列出来供选号。
                salvage_skipped = 0 if salvage else len(salvageable_sources)
                candidates = list(viable) + (list(salvageable_sources) if salvage else [])
                if not candidates:
                    raise ValueError(
                        self._no_source_message(excluded, salvageable=len(salvageable_sources))
                    )
            else:
                # 交互菜单：抢救来源一并列出，选号即明确同意（见 design §4）。
                presented = list(viable) + list(salvageable_sources)
                if not presented:
                    raise ValueError(
                        self._no_source_message(excluded, salvageable=len(salvageable_sources))
                    )
                chosen = {
                    int(n)
                    for n in select_reviews([c.display_row() for c in presented], excluded)
                    if isinstance(n, int)
                }
                picked = [presented[n - 1] for n in sorted(chosen) if 1 <= n <= len(presented)]
                if not picked:
                    return self._cancelled_outcome()
                candidates = picked
            viable_all = viable + salvageable_sources

        merged = self._merge_results(
            candidates, chapters=selected, store=store, current_of=current_of
        )
        changes = merged["changes"]
        source_reviews = [candidate.review_id for candidate in candidates]
        # 范围覆盖检查与 changes 是否为空无关：请求了源没审过的章 = 用法错，零写入。
        uncovered = [
            ci
            for ci in sorted(selected or ())
            if all(candidate.scope_chapter not in (None, ci) for candidate in candidates)
        ]
        if uncovered:
            sources = "、".join(source_reviews)
            raise ValueError(
                f"Review {sources} 的审校范围不含{_scope_label(set(uncovered))}，"
                "不能用此章范围套用。"
            )
        if not changes:
            sources = "、".join(source_reviews)
            scope_hint = _scope_label(selected)
            raise ValueError(
                f"Review {sources} 在{scope_hint}没有修改建议（changes 为空），无需套用。"
            )

        # 行表 = 用户可选的候选（1-based 序号）；幂等/过期项提前剔除并计数（R3）。
        rows: list[dict[str, Any]] = []
        skipped_idempotent = 0
        stale_skipped = 0
        stale_superseded = 0
        stale_unverifiable = 0
        unverifiable_reasons: set[str] = set()
        # 每个来源 Review 的 ``started_at`` 各建一条快照链（多源合并时旧格式行
        # 可能来自不同来源，时序闸不能用同一个 cutoff）。
        chains: dict[str, _SnapshotChain] = {}
        # 跨批取代索引：``(chapter, index) -> 各 viable 源的 suggested``。过期段若
        # 现値命中**别源**建议（且不等于本行建议），即「已被较新建议取代」——
        # 只影响尾訊息措辞与 ``stale_superseded`` 计數，不改变任何写入决策。
        suggestion_index: dict[tuple[int, int], set[str]] = {}
        for candidate in viable_all:
            for other in self._select_changes(candidate.result, chapter=None):
                key = (other["chapter"], other["index"])
                suggestion_index.setdefault(key, set()).add(other["suggested_target"])

        def _note_stale(ci: int, pos: int, current: str, suggested: str) -> None:
            """记一次过期跳过；现値命中别源建议时额外计「已被取代」。"""
            nonlocal stale_skipped, stale_superseded
            stale_skipped += 1
            others = suggestion_index.get((ci, pos)) or ()
            if any(item != suggested and item == current for item in others):
                stale_superseded += 1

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
                # 先判幂等：base_target == suggested_target 的退化记录也不会被当成
                # 「待套用」重复写入（保住 e9aacff 的计数字义）。
                skipped_idempotent += 1
                continue
            base = change["base_target"]
            if base is None:
                # 旧格式记录（Review 未写 base_target）：从 applies/ 快照链回推
                # 审校当时的该段值（见 _SnapshotChain）；回推不出才判过期。
                started_at = change["review_started_at"]
                chain = chains.get(started_at)
                if chain is None:
                    chain = chains[started_at] = _SnapshotChain(store.run_dir, started_at)
                base, reason = chain.resolve(ci, pos, current)
                if base is None:
                    _note_stale(ci, pos, current, change["suggested_target"])
                    stale_unverifiable += 1
                    if reason:
                        unverifiable_reasons.add(reason)
                    continue
            if current != base:
                _note_stale(ci, pos, current, change["suggested_target"])
                continue
            rows.append(
                {
                    "chapter": ci,
                    "index": pos,
                    "segment_index": segments[pos].index,
                    "source": segments[pos].eff,
                    "current": current,
                    "base_target": base,
                    "suggested": change["suggested_target"],
                    "review_result": change["review_result"],
                    "issue_key_count": len(change["issue_keys"]),
                    "source_ids": list(change["source_ids"]),
                    "reasons": list(change["reasons"]),
                    "reason_total": change["reason_total"],
                }
            )

        if not rows:
            sources = "、".join(source_reviews)
            scope_hint = _scope_label(selected)
            missing_hint = ""
            if stale_unverifiable:
                reasons_text = "；".join(sorted(unverifiable_reasons)[:3]) or "旧格式记录无基线"
                missing_hint = f"（其中 {stale_unverifiable} 段因快照链无法核对：{reasons_text}）"
            superseded_hint = (
                f"（其中 {stale_superseded} 段已被较新建议取代）" if stale_superseded else ""
            )
            raise ValueError(
                f"Review {sources} 在{scope_hint}没有可套用的修改建议："
                f"过期跳过 {stale_skipped} 段{superseded_hint}{missing_hint}、"
                f"幂等跳过 {skipped_idempotent} 段（changes 共 {len(changes)} 项，零写入）。"
                "请重跑 review 或核对正文。"
            )

        # 交互选号在建立 apply 目录之前：用户中断（EOF / 拒绝）不留 running 残档。
        chosen: set[int] = set()
        if apply_all:
            chosen = set(range(1, len(rows) + 1))
        elif select is not None:
            chosen = {int(n) for n in select(rows) if isinstance(n, int)}
        pending = [rows[n - 1] for n in sorted(chosen) if 1 <= n <= len(rows)]

        scope = {
            "chapter": chapter if chapter is not None else None,
            "chapters": sorted(selected) if selected else None,
        }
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
            stale_skipped=stale_skipped,
            superseded_count=merged["superseded_count"],
            folded_count=merged["folded_count"],
        )

        applied: list[dict[str, Any]] = []
        touched: list[int] = []
        unresolved_issues = [
            dict(row) for candidate in candidates for row in candidate.unresolved_issues
        ]
        unresolved = len(unresolved_issues)

        def _summary() -> dict[str, Any]:
            """终局/失败摘要（R6：新增 ``stale_skipped``，其余沿用 e9aacff/R7）。"""
            salvaged = sum(1 for item in applied if item.get("review_result") == SALVAGED_RESULT)
            return {
                "applied": len(applied),
                "skipped_idempotent": skipped_idempotent,
                "stale_skipped": stale_skipped,
                "stale_superseded": stale_superseded,
                "salvaged_count": salvaged,
                "salvage_conflict_count": merged.get("salvage_conflict_count", 0),
                "salvage_skipped": salvage_skipped,
                "change_count": len(rows),
                "unresolved_issue_count": unresolved,
                "unresolved_issues": [dict(row) for row in unresolved_issues],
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
                        # 锁内复核（同一三态语义）：选号到此刻之间正文可能被改，
                        # 已到建议值 → 幂等；已偏离 base_target → 过期跳过（不写）。
                        current = segments[pos].target or ""
                        if current == row["suggested"]:
                            skipped_idempotent += 1
                            continue
                        if current != row["base_target"]:
                            _note_stale(ci, pos, current, row["suggested"])
                            continue
                        targets.append((pos, row))
                    if not targets:
                        continue
                    run.write_before(ci, chapter_obj.to_dict())
                    for pos, row in targets:
                        # 字形純化（10-29-llm-zh-glyph-purity）：review 建議值寫回前過閘；
                        # 冪等比較（current == suggested）已在上方用純化前值判定。
                        segments[pos].target = self._runtime.purify_target_text(
                            row["suggested"]
                        )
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
                stale_skipped=stale_skipped,
                stale_superseded=stale_superseded,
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
