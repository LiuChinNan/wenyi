"""编排器：纯流程控制层，唯一公开的编排 façade。

Orchestrator 只负责：
  * 共享 runtime 与各具体服务（准备/翻译/注释/审校/收尾）的装配；
  * steps 路由、阶段顺序、锁作用域选择、metrics session 包裹、progress 转发；
  * 异常短路与异常传播、统一返回结构。

文档解析、LLM/Agent 调用、状态读写、线程池、术语处理、注释对齐、Review 状态机、
报告、导出、用量和指标等实际操作均位于各领域服务中。编排器不直接依赖
agents / ingest / glossary / assemble / ThreadPoolExecutor，也不直接读写任何
状态文件。依赖方向固定为：

    CLI → Orchestrator → Runtime / Preparation / Translation / Annotation /
                          Review / Finalization → agents / ingest / glossary /
                          assemble / RunStore

任何下层模块都不得反向导入本模块。
"""

from __future__ import annotations

import os
import random
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from threading import Lock
from typing import Any

from trans_novel.errors import error_record

from ..agents.consistency import ConsistencyChecker
from ..agents.polisher import POLISH_MODES, Polisher, PolisherError
from ..agents.reviewer import BackTranslator, Reviewer, ReviewOutputError
from ..agents.review_loop import ReviewAgentLoop
from ..agents.translator import Translator
from ..config import Config
from ..glossary.store import GlossaryStore
from ..ingest.models import Chapter, Segment
from ..llm.errors import EmptyContentError
from ..llm.factory import build_client
from ..nlp import (
    MANUAL_DICT_FILE,
    NER_BLACKLIST_FILE,
    HanLPRunner,
    UnsupportedLanguageError,
    analyzer_id_for,
    apply_pos_overlay,
    load_corrections,
    load_manual_dicts,
    nlp_digest_for,
    reviewed_surfaces,
    resolve_dict_state,
    load_ner_blacklist,
    ner_blacklist_identity_suffix,
)
from ..llm.usage import usage_delta
from .annotations import AnnotationService
from .finalization import AssemblyService, ReportService
from .polish_run import PolishOutcome, PolishRunStore
from .preparation import PreparationService
from .review_evidence import BookEvidenceIndex
from .review_workflow import ReviewService
from .review_run import ReviewRunStore
from .runstore import RunStore, STATUS_DONE, content_digest
from .runtime import LLMClient, PipelineRuntime, _record_pipeline_metrics, _record_run_metrics
from .translation import TranslationService

ProgressFn = Callable[[int, int, str], None]


@dataclass
class _BatchResult:
    """单批翻译结果：译文列表 + 可选回译样本。"""

    targets: list[str]
    bt_samples: list[tuple[str, str]] = field(default_factory=list)


# ── 语言归一化（用户分支风格层工具）────────────────────────────────────────
_LANG_ALIASES = {
    "japanese": "ja", "日语": "ja", "日文": "ja", "jp": "ja", "jpn": "ja",
    "english": "en", "英语": "en", "英文": "en", "eng": "en",
    "russian": "ru", "俄语": "ru", "俄文": "ru", "rus": "ru",
    "chinese": "zh", "中文": "zh", "汉语": "zh", "zh-cn": "zh", "zho": "zh",
    "korean": "ko", "韩语": "ko", "韩文": "ko", "kor": "ko",
    "french": "fr", "法语": "fr", "法文": "fr",
    "german": "de", "德语": "de", "德文": "de",
    "spanish": "es", "西班牙语": "es", "西班牙文": "es",
    "italian": "it", "意大利语": "it", "意大利文": "it",
    "portuguese": "pt", "葡萄牙语": "pt", "葡萄牙文": "pt",
    "zh_TW": "zh_TW", "台灣中文": "zh_TW",
}


def _normalize_lang(code: str) -> str:
    """把模型返回的语言名或别名规整为 ISO 639-1 两字母代码。"""
    c = (code or "").strip().lower()
    if not c or c in {"auto", "unknown", "und", "uncertain", "mixed", "多语言", "未知"}:
        return ""
    if c in _LANG_ALIASES:
        return _LANG_ALIASES[c]
    return c[:2] if c[:2].isalpha() else ""


class Orchestrator:
    """编排 façade：装配运行时与服务，只保留步骤路由和锁作用域控制。"""

    # 可选步骤 / 连续全流程
    ALL_STEPS = ("translate", "review", "report", "assemble")

    def __init__(self, config: Config, client: LLMClient | None = None):
        """装配共享 runtime 与各领域服务，不做任何领域 I/O。"""
        self.config = config
        # 在编排层解析 client（而非委托 PipelineRuntime 内部建構），
        # 以兼容测试对 ``trans_novel.pipeline.orchestrator.build_client`` 的 patch。
        self.client = client or build_client(config)
        self._runtime = PipelineRuntime(config, client=self.client)
        self._preparation = PreparationService(self._runtime)
        self._annotations = AnnotationService(self._runtime)
        self._translation = TranslationService(self._runtime, self._annotations)
        self._review = ReviewService(self._runtime)
        self._report = ReportService(self._runtime)
        self._assembly = AssemblyService(self._runtime)
        # 用户分支风格层：章节级 polish 代理（run_polish 使用）
        self.polisher = Polisher(self._runtime.client, config)
        self.backtrans = BackTranslator(self._runtime.client, config)
        self.reviewer = Reviewer(self._runtime.client, config)
        self.translator = Translator(self._runtime.client, config)

    # ── 公开入口 ──────────────────────────────────────────────────────────
    def prepare(
        self,
        input_path: str,
        *,
        nlp: bool = False,
        progress: ProgressFn | None = None,
    ) -> RunStore:
        """解析输入并定位状态目录；首次运行时在书级锁内完成初始化。

        ``nlp=True`` 時在準備完成後用 HanLP 逐章標註源文（tok/pos/ner）。
        """
        return self.prepare_for_translation(input_path, nlp=nlp, progress=progress)

    @_record_run_metrics("prepare", ["prepare", "understanding"])
    def prepare_for_translation(
        self,
         input_path: str,
         *,
         nlp: bool = False,
         progress: ProgressFn | None = None,
     ) -> RunStore:
        """完成全部译前准备并停止，不翻译正文。

        包括文档解析、语言识别、风格/初始术语分析，以及配置开启时的
        逐章预扫和全书概览。所有阶段均可续跑，再次调用会复用已落盘结果。
        """
        store = self._runtime.measure_stage_call(
            "prepare",
            self._preparation.prepare,
            input_path,
            progress=progress,
        )
        with store.lock():
            self._preparation.activate(store)
            try:
                self._runtime.measure_stage_call(
                    "understanding",
                    self._preparation.ensure_understanding,
                    store,
                    progress=progress,
                )
                self._runtime.log_event(
                    store,
                    "translation_prepared",
                    input_path=input_path,
                    book_understanding=self.config.pipeline.book_understanding,
                )
            finally:
                self._runtime.flush_usage(store, scope="prepare")
            self._runtime.capture_metrics_state(store)
            if nlp:
                source_lang = (
                    store.load_manifest().get("source_lang") or self.config.source_lang
                )
                self._run_nlp_annotate(store, store.load_chapters(), source_lang, progress)
        return store

    @_record_run_metrics(
        "translate",
        ["translate"],
        invocation_fields=("only_chapter",),
    )
    def run(
        self,
        input_path: str,
        *,
        only_chapter: int | None = None,
        progress: ProgressFn | None = None,
    ) -> RunStore:
        """准备运行状态并在书级锁内翻译待处理章节。"""
        store = self._runtime.measure_stage_call(
            "prepare",
            self._preparation.prepare,
            input_path,
            progress=progress,
        )
        with store.lock():
            result = self._run_locked(
                store,
                only_chapter=only_chapter,
                progress=progress,
            )
            self._runtime.capture_metrics_state(store)
            return result

    def _run_locked(
        self,
        store: RunStore,
        *,
        only_chapter: int | None,
        progress: ProgressFn | None,
    ) -> RunStore:
        """恢复语言、校验章节编号、生成全书概览，再委托正文翻译。"""
        manifest = self._preparation.activate(store)
        chapter_indices = {chapter.get("index") for chapter in manifest.get("chapters", [])}
        if only_chapter is not None and only_chapter not in chapter_indices:
            available = sorted(index for index in chapter_indices if isinstance(index, int))
            valid_range = f"0–{available[-1]}" if available else "无可翻译章节"
            raise ValueError(f"章节编号 {only_chapter} 不存在；可用范围：{valid_range}")
        book_synopsis = self._runtime.measure_stage_call(
            "understanding",
            self._preparation.ensure_understanding,
            store,
            progress=progress,
        )
        return self._translation.run(
            store,
            book_synopsis=book_synopsis,
            only_chapter=only_chapter,
            progress=progress,
            digest_fn=lambda ch: self._nlp_digest_map(store, ch),
        )

    def _review_chapter(
        self,
        text_segs,
        terms,
        *,
        chapter_index: int | None = None,
        evidence: BookEvidenceIndex | None = None,
        debug: ReviewRunStore | None = None,
        target_overrides: Mapping[tuple[int, int], str] | None = None,
        review_round: int | None = None,
        on_chunk_finished: Callable[[int], None] | None = None,
    ) -> list[dict]:
        """把一章切成连续块并行审校，返回映射到章内段号的问题。

        块 = 连续段序列（约 3 倍翻译批大小，减少调用次数与重复注入的输入 token）；
        块内 reviewer 返回的 index 是块内下标，加块首段偏移映射回章内段号；
        越界 index 直接丢弃（模型幻觉防御）。各块只读固定译文和术语快照，
        可并行调用；结构化输出畸形时递归拆半，单段按配置有限重试；
        结果始终按原块顺序合并，保持确定性。
        """
        budget = self.config.segment.max_chars_per_batch * 3
        chunks = self._pack_contiguous(text_segs, budget)
        if not chunks:
            return []

        jobs: list[tuple[int, list]] = []
        base = 0
        for chunk in chunks:
            jobs.append((base, chunk))
            base += len(chunk)

        recovery_events: list[dict[str, Any]] = []
        recovery_lock = Lock()

        def record_recovery(event: str, **data: Any) -> None:
            """线程安全地暂存恢复事件，待并行任务结束后由主线程写日志。"""
            with recovery_lock:
                recovery_events.append({"event": event, **data})

        def review_once(chunk_base: int, chunk: list, *, attempt: int = 1) -> list[dict]:
            """调用一次审校，并把合法块内索引映射为章内索引。"""
            srcs = [s.source for s in chunk]
            overrides = target_overrides or {}
            # 与 translator 的章级裁剪同机制：只注入本 chunk 源文命中的词条，
            # 避免全量术语表（可 >100k 字元）主导每个审校请求的 prompt。
            chunk_terms = GlossaryStore.terms_in(terms, "\n".join(srcs))

            def target_for(local_index: int, segment) -> str:
                """读取本轮影子译文；无章位置时回退正式译文。"""
                if chapter_index is None:
                    return segment.target or ""
                return overrides.get(
                    (chapter_index, chunk_base + local_index),
                    segment.target or "",
                )

            tgts = [target_for(local_index, segment) for local_index, segment in enumerate(chunk)]
            local_issues: list[dict] = []
            initial_trace: dict[str, Any] | None = None
            initial_path = ""
            if debug is not None:
                round_prefix = f"r{review_round}-" if review_round is not None else ""
                initial_id = (
                    f"initial-{round_prefix}ch{chapter_index}-base{chunk_base}"
                    f"-n{len(chunk)}-attempt{attempt}"
                )
                initial_path = f"initial/{initial_id}.json"
                initial_trace = {
                    "agent_id": initial_id,
                    "chapter": chapter_index,
                    "chunk_base": chunk_base,
                    "segment_count": len(chunk),
                    "attempt": attempt,
                    "status": "running",
                }
                debug.write_json(initial_path, initial_trace)

            def trace(event: str, data: dict[str, Any]) -> None:
                """逐步保存初审完整请求、原始响应或服务错误。"""
                if debug is None or initial_trace is None:
                    return
                initial_trace[event] = data
                debug.write_json(initial_path, initial_trace)

            try:
                review_result = self.reviewer.review_result(
                    srcs,
                    tgts,
                    chunk_terms,
                    trace=trace if debug is not None else None,
                )
            except Exception as error:
                if debug is not None and initial_trace is not None:
                    initial_trace["status"] = "failed"
                    initial_trace["error"] = error_record(error)
                    debug.write_json(initial_path, initial_trace)
                raise
            if review_result.repaired:
                record_recovery(
                    "review_json_repaired",
                    start_index=chunk_base,
                    count=len(chunk),
                )
            for it in review_result.issues:
                it = dict(it)
                idx = it.get("index")
                if isinstance(idx, int) and not isinstance(idx, bool) and 0 <= idx < len(chunk):
                    it["index"] = idx
                    local_issues.append(it)
                else:
                    raise ReviewOutputError("invalid_issue_index")
            if debug is not None and initial_trace is not None:
                initial_trace["status"] = "finished"
                initial_trace["json_repaired"] = review_result.repaired
                initial_trace["issues"] = local_issues
                debug.write_json(initial_path, initial_trace)
                if chapter_index is not None:
                    debug.record_initial_issues(
                        chapter=chapter_index,
                        chunk_base=chunk_base,
                        issues=local_issues,
                    )

            dismissed: list[dict[str, Any]] = []
            fallback_reason = ""
            if (
                local_issues
                and evidence is not None
                and debug is not None
                and self.config.pipeline.review_agent_loop
                and chapter_index is not None
            ):
                outcome = ReviewAgentLoop(
                    self._runtime.client,
                    self.config,
                    evidence,
                    debug,
                ).review_chunk(
                    chapter=chapter_index,
                    chunk_base=chunk_base,
                    sources=srcs,
                    targets=tgts,
                    initial_issues=local_issues,
                    review_round=review_round,
                )
                local_issues = outcome.issues
                dismissed = outcome.dismissed
                fallback_reason = outcome.fallback_reason
                debug.record_dismissed(
                    chapter=chapter_index,
                    chunk_base=chunk_base,
                    issues=dismissed,
                )

            round_prefix = f"r{review_round}-" if review_round is not None else ""
            chunk_id = f"{round_prefix}ch{chapter_index}-base{chunk_base}-n{len(chunk)}"
            mapped: list[dict[str, Any]] = []
            for issue in local_issues:
                local_index = issue.get("index")
                if (
                    isinstance(local_index, int)
                    and not isinstance(local_index, bool)
                    and 0 <= local_index < len(chunk)
                ):
                    issue = dict(issue)
                    issue["index"] = chunk_base + local_index
                    issue["_chunk_id"] = chunk_id
                    if fallback_reason:
                        issue["fallback_reason"] = fallback_reason
                    mapped.append(issue)
            if debug is not None:
                debug.log_event(
                    "review_leaf_finished",
                    chapter=chapter_index,
                    chunk_base=chunk_base,
                    segment_count=len(chunk),
                    initial_issue_count=len(review_result.issues),
                    final_issue_count=len(mapped),
                    dismissed_count=len(dismissed),
                    fallback=bool(fallback_reason),
                )
            return mapped

        def review_adaptive(chunk_base: int, chunk: list) -> list[dict]:
            """畸形输出时缩小请求；单段仍失败才进行有限同输入重试。"""
            try:
                return review_once(chunk_base, chunk)
            except (ReviewOutputError, EmptyContentError) as error:
                if len(chunk) > 1:
                    mid = len(chunk) // 2
                    record_recovery(
                        "review_chunk_split",
                        start_index=chunk_base,
                        count=len(chunk),
                        left_count=mid,
                        right_count=len(chunk) - mid,
                        reason=error.reason,
                    )
                    return review_adaptive(chunk_base, chunk[:mid]) + review_adaptive(
                        chunk_base + mid, chunk[mid:]
                    )

                last_error = error
                retries = self.config.pipeline.review_output_retries
                for attempt in range(1, retries + 1):
                    record_recovery(
                        "review_singleton_retry",
                        start_index=chunk_base,
                        count=1,
                        attempt=attempt,
                        max_retries=retries,
                        reason=last_error.reason,
                    )
                    try:
                        result = review_once(chunk_base, chunk, attempt=attempt + 1)
                    except (
                        ReviewOutputError,
                        EmptyContentError,
                    ) as retry_error:
                        last_error = retry_error
                        continue
                    record_recovery(
                        "review_singleton_recovered",
                        start_index=chunk_base,
                        count=1,
                        attempt=attempt,
                    )
                    return result
                record_recovery(
                    "review_singleton_failed",
                    start_index=chunk_base,
                    count=1,
                    attempts=retries + 1,
                    reason=last_error.reason,
                )
                raise last_error

        def review_one(job: tuple[int, list]) -> list[dict]:
            """审校一个初始连续块，并在必要时执行局部恢复。"""
            chunk_base, chunk = job
            return review_adaptive(chunk_base, chunk)

        workers = min(
            max(1, self.config.pipeline.review_concurrency),
            len(jobs),
        )
        try:
            if workers == 1:
                results = []
                for job in jobs:
                    results.append(review_one(job))
                    if on_chunk_finished:
                        on_chunk_finished(len(job[1]))
            else:
                ordered_results: list[list[dict] | None] = [None] * len(jobs)
                with ThreadPoolExecutor(max_workers=workers) as ex:
                    futures = {
                        ex.submit(review_one, job): (position, len(job[1]))
                        for position, job in enumerate(jobs)
                    }
                    for future in as_completed(futures):
                        position, segment_count = futures[future]
                        ordered_results[position] = future.result()
                        if on_chunk_finished:
                            on_chunk_finished(segment_count)
                results = [result for result in ordered_results if result is not None]
        finally:
            if debug is not None:
                with recovery_lock:
                    event_order = {
                        "review_json_repaired": 0,
                        "review_chunk_split": 0,
                        "review_singleton_retry": 1,
                        "review_singleton_recovered": 2,
                        "review_singleton_failed": 2,
                    }
                    pending_events = sorted(
                        recovery_events,
                        key=lambda row: (
                            row.get("start_index", -1),
                            -row.get("count", 0),
                            event_order.get(row.get("event", ""), 99),
                            row.get("attempt", 0),
                        ),
                    )
                for row in pending_events:
                    event = row["event"]
                    payload = {
                        "chapter": chapter_index,
                        **{key: value for key, value in row.items() if key != "event"},
                    }
                    debug.log_event(event, **payload)
        return [issue for chunk_issues in results for issue in chunk_issues]

    @staticmethod

    def _pack_contiguous(segs, budget: int) -> list[list]:
        """按源文字符预算把段保序打包成若干连续块。"""
        chunks: list[list] = []
        cur: list = []
        size = 0
        for s in segs:
            if cur and size + len(s.source) > budget:
                chunks.append(cur)
                cur, size = [], 0
            cur.append(s)
            size += len(s.source)
        if cur:
            chunks.append(cur)
        return chunks

    def _run_chapter_polish_pass(
        self,
        ci: int,
        store: RunStore,
        chapter: Chapter,
        text_segs: list[Segment],
        term_snapshot: list,
        style: str,
    ) -> None:
        """章末潤色遍（polished 段級解耦模型）。

        對未潤色段（polished is False）按字元預算打包成子批，逐子批呼叫
        ``Polisher.rewrite``；成功 → 置 ``polished=True`` 並 ``save_chapter``
        增量落盤。子批失敗（PolisherError / EmptyContentError）→ 記
        ``polish_deferred`` 事件、該子批保持 False、**其餘子批繼續**。
        潤色遍結果不影響章完成狀態（翻譯完成即 DONE）。
        """
        unpolished = [s for s in text_segs if s.polished is False]
        if not unpolished:
            return
        sub_batches = self._pack_contiguous(
            unpolished, self.config.segment.max_chars_per_batch
        )
        for sub in sub_batches:
            sources = [s.source for s in sub]
            targets = [s.target or "" for s in sub]
            try:
                polished_targets = self.polisher.rewrite(
                    "polish",
                    targets,
                    sources=sources,
                    glossary_terms=term_snapshot,
                    style=style,
                )
            except (PolisherError, EmptyContentError) as error:
                code = getattr(error, "reason", None) or type(error).__name__
                store.log_event(
                    "polish_deferred",
                    chapter=ci,
                    reason=str(code),
                    start_index=sub[0].index,
                    count=len(sub),
                )
                continue
            for s, new_t in zip(sub, polished_targets):
                s.target = new_t
                s.polished = True
            store.save_chapter(chapter)

    def _process_batch(
        self,
        batch,
        terms,
        ctx_text: str,
        style: str,
        book_synopsis: str = "",
        chapter_digest: str = "",
        nlp_annotations: str = "",
    ) -> _BatchResult:
        """单个批次：整批翻译。

        每段都在自身上下文里翻译，不跨位置复用译文（避免丢失语境信息）。
        全书概览/本章梗概作为恒定前缀注入，让译者把握全局。
        标点规范化在章末统一执行，以维持跨段引号状态。
        LLM 审校不在翻译批内做；全书完成后由独立 Review 阶段统一执行。
        润色与翻译解耦：本方法只产出译文（polished=False），章末独立润色遍
        按 pipeline.polish 配置对未润色段送 LLM；章节级精修用独立 polish 命令。
        """
        # F2：优先用内联标注后的 source_annotated；未修正段回退原始 source（堵 None 致命）。
        sources = [s.source_annotated or s.source for s in batch]
        targets = self.translator.translate_batch(
            sources,
            glossary_terms=terms,
            style=style,
            context=ctx_text,
            book_synopsis=book_synopsis,
            chapter_digest=chapter_digest,
            nlp_annotations=nlp_annotations,
        )

        bt_samples: list[tuple[str, str]] = []
        rate = self.config.pipeline.backtranslate_sample
        if rate > 0:
            for s, t in zip(sources, targets):
                if random.random() < rate:
                    bt_samples.append((s, t or ""))

        return _BatchResult(targets=targets, bt_samples=bt_samples)

    # ── 可选步骤 / 连续全流程 ────────────────────────────────────────────────
    ALL_STEPS = ("translate", "review", "qa", "report", "assemble")

    @_record_run_metrics("review", ["review"])
    def run_review(
        self,
        input_path: str,
        *,
        chapter: int | None = None,
        backtranslate_sample: float | None = None,
        consistency_qa: bool | None = None,
        progress: ProgressFn | None = None,
    ) -> dict[str, Any]:
        """执行只读 Review（全书或指定章），保存正式结果、事件与用量。

        用户分支风格层：chapter 非 None 时工作项限该章，record 存双 digest
        （subject=章 / context=全书）；backtranslate_sample / consistency_qa 控制
        回译抽检与跨章一致性收尾扫描（缺省读 config.pipeline）。
        """
        if backtranslate_sample is None:
            backtranslate_sample = self.config.pipeline.backtranslate_sample
        if consistency_qa is None:
            consistency_qa = self.config.pipeline.consistency_qa
        store = self._preparation.locate_existing(input_path, progress=progress)
        with store.lock():
            manifest = store.load_manifest()
            self._runtime.apply_language(
                manifest.get("source_lang") or self.config.source_lang
            )
            terms = GlossaryStore.load_active_readonly(store.glossary_path)
            chapters = manifest.get("chapters", [])
            targets = [c for c in chapters if chapter is None or c["index"] == chapter]

            loaded_all = [store.load_chapter(c["index"]) for c in chapters]
            book_digest = content_digest(loaded_all)
            subject_digest = (
                content_digest([store.load_chapter(chapter)]) if chapter is not None else book_digest
            )

            debug = ReviewRunStore(store.run_dir)
            debug.start(
                scope={"chapter": chapter},
                subject_content_digest=subject_digest,
                context_content_digest=book_digest,
                metadata={"chapter": chapter},
            )
            all_issues: list[dict[str, Any]] = []
            all_changes: list[dict[str, Any]] = []
            for ch in targets:
                segs = store.load_chapter(ch["index"]).text_segments
                issues = self._review_chapter(
                    segs,
                    terms,
                    chapter_index=ch["index"],
                    debug=debug,
                    review_round=1,
                )
                all_issues.extend(issues)

            result = debug.finish(
                status="completed",
                termination="clean_confirmed",
                summary={"issue_count": len(all_issues), "change_count": len(all_changes)},
                issues=all_issues,
                changes=all_changes,
            )
            if backtranslate_sample and all_issues:
                self._run_backtranslate_sample(store, all_issues, backtranslate_sample, progress)
            if consistency_qa:
                self._run_consistency_qa(store, all_issues, progress)
            self._runtime.capture_metrics_state(store)
        return {
            "store": store,
            "review_issues": all_issues,
            "review_changes": all_changes,
            "review_result": result,
            "review_dir": debug.run_dir,
        }

    def _run_backtranslate_sample(self, store, issues, rate: float, progress) -> None:
        """回译抽检：对部分 Review 候选做回译校验，结果写入事件日志。"""
        import random

        if not issues or rate <= 0:
            return
        sample_n = max(1, int(len(issues) * rate))
        sampled = random.sample(issues, min(sample_n, len(issues)))
        for issue in sampled:
            target = issue.get("target") or issue.get("proposed_value") or ""
            if not target:
                continue
            try:
                self.backtrans.backtranslate([target])
            except Exception as error:  # noqa: BLE001
                store.log_event("backtranslate_error", error=str(error))
        store.log_event("backtranslate_sampled", count=len(sampled))

    def _run_consistency_qa(self, store, issues, progress) -> None:
        """跨章一致性收尾扫描：对 Review 结果做全书一致性校验。"""
        try:
            checker = ConsistencyChecker(self._runtime.client, self.config)
            glossary = GlossaryStore(store.glossary_path)
            qa_issues = checker.check(store, glossary)
            store.log_event("consistency_qa_finished", count=len(qa_issues))
        except Exception as error:  # noqa: BLE001
            store.log_event("consistency_qa_error", error=str(error))

    def run_polish(
        self,
        input_path: str,
        *,
        chapter: int,
        mode: str = "polish",
        full: bool = False,
        progress: ProgressFn | None = None,
    ) -> PolishOutcome:
        """章节级 polish（mutation stage）：同拓扑改写指定章 target 并记录快照。

        用户分支风格层功能；委托 Polisher（等长契约）覆写正文，段级解耦：
        非 full 且存在未润色段时只补跑这些段。
        """
        store = self._preparation.locate_existing(input_path, progress=progress)
        self.polisher.run_dir = store.run_dir
        with store.lock():
            manifest = store.load_manifest()
            self._runtime.apply_language(
                manifest.get("source_lang") or self.config.source_lang
            )
            chapter_status = next(
                (
                    item["status"]
                    for item in manifest.get("chapters", [])
                    if item["index"] == chapter
                ),
                None,
            )
            if chapter_status != STATUS_DONE:
                raise ValueError(
                    f"章节 {chapter} 尚未完成翻译（status={chapter_status or 'unknown'}），"
                    "无法润色。请先完成该章翻译。"
                )
            chapter_obj = store.load_chapter(chapter)
            analysis = store.load_analysis() or {}
            style = self._runtime.analyzer.style_brief(analysis)
            terms = GlossaryStore.load_active_readonly(store.glossary_path)
            if self.config.pipeline.glossary_scope == "chapter":
                src_text = "\n".join(s.source for s in chapter_obj.text_segments)
                hit = {t.source for t in GlossaryStore.terms_in(terms, src_text)}
                term_snapshot = [t for t in terms if t.source in hit]
            else:
                term_snapshot = terms

            if mode not in POLISH_MODES:
                raise ValueError(f"未知润色模式：{mode}（可选 {' / '.join(POLISH_MODES)}）")

            text_segs = chapter_obj.text_segments
            has_false = any(s.polished is False for s in text_segs)
            use_subset = (not full) and has_false
            sub_segs = [s for s in text_segs if s.polished is False] if use_subset else text_segs
            targets = [s.target or "" for s in sub_segs]
            sources = [s.source for s in sub_segs]
            run = PolishRunStore(store.run_dir)
            run.start(chapter=chapter, before=chapter_obj.to_dict())
            store.log_event(
                "polish_started",
                chapter=chapter,
                mode=mode,
                subset=use_subset,
                segment_count=len(targets),
            )
            usage_before = self._runtime.client.usage_summary()
            try:
                polished = self.polisher.rewrite(
                    mode,
                    targets,
                    sources=sources,
                    glossary_terms=term_snapshot,
                    style=style,
                )
                for segment, new_target in zip(sub_segs, polished):
                    segment.target = new_target
                    segment.polished = True
                store.save_chapter(chapter_obj)
                run.write_after(chapter_obj.to_dict())
                subject_digest = content_digest([chapter_obj])
                loaded = [
                    store.load_chapter(item["index"]) for item in manifest.get("chapters", [])
                ]
                context_digest = content_digest(loaded)
                result = run.finish(
                    status="succeeded",
                    termination="completed",
                    summary={"mode": mode, "segment_count": len(targets)},
                    subject_content_digest=subject_digest,
                    context_content_digest=context_digest,
                )
                usage = usage_delta(self._runtime.client.usage_summary(), usage_before)
                run.save_usage(usage)
                self._runtime.flush_usage(store, scope="polish")
                store.log_event(
                    "polish_finished",
                    chapter=chapter,
                    mode=mode,
                    status="succeeded",
                    segment_count=len(targets),
                    subject_digest=subject_digest,
                    context_digest=context_digest,
                )
                return PolishOutcome(run_dir=run.run_dir, result=result, usage=usage)
            except Exception as error:  # noqa: BLE001
                usage = usage_delta(self._runtime.client.usage_summary(), usage_before)
                run.save_usage(usage)
                code = getattr(error, "reason", None) or type(error).__name__
                run.finish(
                    status="failed",
                    termination="error",
                    summary={"mode": mode, "segment_count": len(targets)},
                    subject_content_digest="",
                    context_content_digest="",
                    error={"code": str(code), "error_type": type(error).__name__},
                )
                self._runtime.flush_usage(store, scope="polish")
                store.log_event(
                    "polish_finished",
                    chapter=chapter,
                    mode=mode,
                    status="failed",
                    error_code=str(code),
                    error_type=type(error).__name__,
                )
                raise

    def _run_existing_steps(
        self,
        input_path: str,
        steps: set[str],
        *,
        progress: ProgressFn | None,
        out_format: str = "epub",
        out_path: str | None = None,
        pdf_engine: str = "weasyprint",
    ) -> dict[str, Any]:
        """仅从既有状态执行本地收尾阶段，不创建新的翻译任务。"""
        store = self._runtime.measure_stage_call(
            "prepare",
            self._preparation.locate_existing,
            input_path,
            progress=progress,
        )
        with store.lock():
            self._preparation.activate(store)
            result = self._finish_steps_locked(
                store,
                input_path=input_path,
                steps=steps,
                run_steps_input=sorted(steps),
                progress=progress,
                out_format=out_format,
                out_path=out_path,
                pdf_engine=pdf_engine,
            )
            self._runtime.capture_metrics_state(store)
            return result

    @_record_run_metrics("report", ["report"])
    def run_report(
        self,
        input_path: str,
        *,
        progress: ProgressFn | None = None,
    ) -> dict[str, Any]:
        """从既有状态重新生成报告，并记录独立运行指标。"""
        return self._run_existing_steps(
            input_path,
            {"report"},
            progress=progress,
        )

    @_record_run_metrics(
        "assemble",
        ["assemble"],
        invocation_fields=("out_format", "pdf_engine"),
    )
    def run_assemble(
        self,
        input_path: str,
        *,
        out_format: str = "epub",
        out_path: str | None = None,
        pdf_engine: str = "weasyprint",
        progress: ProgressFn | None = None,
    ) -> dict[str, Any]:
        """从既有状态快照导出成品，不等待正在进行的整本翻译。"""
        store = self._runtime.measure_stage_call(
            "prepare",
            self._preparation.locate_existing,
            input_path,
            progress=progress,
        )
        self._runtime.log_event(
            store,
            "run_steps_started",
            steps=["assemble"],
            input_path=input_path,
        )
        outputs = self._assembly.assemble_snapshot(
            store,
            input_path=input_path,
            progress=progress,
            out_format=out_format,
            out_path=out_path,
            pdf_engine=pdf_engine,
        )
        self._runtime.log_event(store, "run_steps_finished", steps=["assemble"], outputs=outputs)
        return {
            "store": store,
            "output": outputs[0] if outputs else None,
            "outputs": outputs,
            "report": None,
            "review_issues": [],
            "review_changes": [],
            "review_result": None,
            "review_dir": None,
        }

    @_record_pipeline_metrics
    def run_steps(
        self,
        input_path: str,
        steps,
        *,
        progress: ProgressFn | None = None,
        out_format: str = "epub",
        out_path: str | None = None,
        pdf_engine: str = "weasyprint",
    ) -> dict[str, Any]:
        """按需执行步骤子集（可单选可全选）。steps ⊆ ALL_STEPS。"""
        steps = set(steps)
        run_steps_input = sorted(steps)
        if steps == {"review"}:
            reviewed = self.run_review(input_path, progress=progress)
            return {
                "store": reviewed["store"],
                "output": None,
                "outputs": [],
                "report": None,
                "review_issues": reviewed["review_issues"],
                "review_changes": reviewed["review_changes"],
                "review_result": reviewed["review_result"],
                "review_dir": reviewed["review_dir"],
            }
        if steps == {"assemble"}:
            return self.run_assemble(
                input_path,
                out_format=out_format,
                out_path=out_path,
                pdf_engine=pdf_engine,
                progress=progress,
            )

        if "translate" in steps:
            store = self.run(input_path, progress=progress)
        else:
            store = self._runtime.measure_stage_call(
                "prepare",
                self._preparation.prepare,
                input_path,
                progress=progress,
            )
            self._preparation.activate(store)
        with store.lock():
            result = self._finish_steps_locked(
                store,
                input_path=input_path,
                steps=steps,
                run_steps_input=run_steps_input,
                progress=progress,
                out_format=out_format,
                out_path=out_path,
                pdf_engine=pdf_engine,
            )
            self._runtime.capture_metrics_state(store)
            return result

    def _finish_steps_locked(
        self,
        store: RunStore,
        *,
        input_path: str,
        steps: set[str],
        run_steps_input: list[str],
        progress: ProgressFn | None,
        out_format: str,
        out_path: str | None,
        pdf_engine: str,
    ) -> dict[str, Any]:
        """在书级锁内依次委托审校、报告和导出收尾步骤并返回结果汇总。"""
        self._runtime.log_event(
            store,
            "run_steps_started",
            steps=run_steps_input,
            input_path=input_path,
        )

        review_issues: list[dict] = []
        review_changes: list[dict] = []
        review_result: dict[str, Any] | None = None
        review_dir: str | None = None
        report: dict[str, Any] | None = None
        with self._report.glossary_scope(store, "report" in steps) as glossary:
            try:
                if "review" in steps:
                    # 先保存此前阶段的增量，使会话 usage.json 只包含 Review 调用。
                    self._runtime.flush_usage(store, scope="pipeline")
                    terms = self._review.session_terms(store, glossary)
                    outcome = self._runtime.measure_stage_call(
                        "review",
                        self._review.run_session,
                        store,
                        terms,
                        progress=progress,
                    )
                    review_issues = outcome.issues
                    review_changes = outcome.changes
                    review_result = outcome.result
                    review_dir = outcome.run_dir

                self._runtime.flush_usage(store, scope="pipeline")
                if "report" in steps:
                    if glossary is None:  # pragma: no cover - 由 needs 条件保证
                        raise RuntimeError("报告生成需要术语库")
                    report = self._report.build_and_save(
                        store,
                        glossary,
                        progress=progress,
                    )
            finally:
                self._runtime.flush_usage(store, scope="pipeline")

        outputs: list[str] = []
        if "assemble" in steps:
            outputs = self._assembly.assemble_live(
                store,
                input_path=input_path,
                progress=progress,
                out_format=out_format,
                out_path=out_path,
                pdf_engine=pdf_engine,
            )

        self._runtime.log_event(
            store,
            "run_steps_finished",
            steps=run_steps_input,
            outputs=outputs,
        )
        return {
            "store": store,
            "output": outputs[0] if outputs else None,
            "outputs": outputs,
            "report": report,
            "review_issues": review_issues,
            "review_changes": review_changes,
            "review_result": review_result,
            "review_dir": review_dir,
        }

    def run_all(
        self,
        input_path: str,
        *,
        progress: ProgressFn | None = None,
        out_format: str = "epub",
        out_path: str | None = None,
        pdf_engine: str = "weasyprint",
    ) -> dict[str, Any]:
        """翻译 → 最终审校 → 报告 → 回填，返回结果汇总。"""
        steps = {"translate", "report", "assemble"}
        if self.config.pipeline.review:
            steps.add("review")
        return self.run_steps(
            input_path,
            steps,
            progress=progress,
            out_format=out_format,
            out_path=out_path,
            pdf_engine=pdf_engine,
        )

    def _resolve_ner_dict_state(
        self, store: RunStore
    ) -> tuple[
        dict[tuple[str, ...], tuple[str, ...]],
        dict[tuple[str, ...], list[str]],
        dict[tuple[str, ...], tuple[str, ...]],
        str,
        set[str],
    ]:
        """T06 唯一注入 API：三通道白名單 + NER 黑名單合流 + 複合 identity。

        回傳 ``(ner_dict_tags, tok_dict, pos_dict_tags, dict_identity,
        ner_blacklist)``；merge/identity 邏輯由 ledger 純函數
        ``resolve_dict_state`` 所有（見 ``trans_novel.nlp.ledger``）。
        """
        ner_dict_tags, tok_dict, pos_dict_tags, dict_identity = resolve_dict_state(
            store.nlp_corrections_path, store.run_dir
        )
        blacklist = load_ner_blacklist(os.path.join(store.run_dir, NER_BLACKLIST_FILE))
        blk_suffix = ner_blacklist_identity_suffix(blacklist)
        if blk_suffix:
            dict_identity = f"{dict_identity}{blk_suffix}" if dict_identity else blk_suffix[1:]
        return ner_dict_tags, tok_dict, pos_dict_tags, dict_identity, blacklist

    def _run_nlp_annotate(
        self,
        store: RunStore,
        chapters: list[Chapter],
        source_lang: str,
        progress: ProgressFn | None,
    ) -> None:
        """用 HanLP 逐章標註源文（tok/pos/ner）並落盤 nlp/ch{N}.nlp.json。

        不支援語言或缺依賴時記錄事件並跳過（不失敗）。
        """
        try:
            ner_dict_tags, tok_dict, pos_dict_tags, dict_identity, ner_blacklist = (
                self._resolve_ner_dict_state(store)
            )
            runner = HanLPRunner(
                source_lang,
                nlp_config=self.config.nlp,
                dict_identity=dict_identity,
                dict_tags=ner_dict_tags,
                tok_dict=tok_dict,
                pos_dict_tags=pos_dict_tags,
                ner_blacklist=ner_blacklist,
            )
            stats = runner.run_document(chapters, store, progress=progress)
        except UnsupportedLanguageError:
            store.log_event(
                "nlp_parse_completed",
                chapters=0,
                skipped_lang=source_lang,
            )
            return
        except (ImportError, OSError, RuntimeError) as error:
            store.log_event(
                "nlp_parse_skipped",
                source_lang=source_lang,
                error_type=type(error).__name__,
            )
            return
        except ValueError as error:
            store.log_event(
                "nlp_parse_skipped",
                source_lang=source_lang,
                error_type="ValueError",
                error=str(error),
            )
            raise
        store.log_event(
            "nlp_parse_completed",
            chapters=stats["chapters"],
            segments=stats["segments"],
        )

    def apply_nlp_annotate(
        self,
        store: RunStore,
        *,
        progress: ProgressFn | None = None,
    ) -> dict:
        """``prepare-nlp --apply``（A2）：只重標 manual dict 影響的章節。

        回傳 ``{"affected": list[int], "surfaces": set[str]}``。
        """
        manual = load_manual_dicts(os.path.join(store.run_dir, MANUAL_DICT_FILE))
        surfaces = reviewed_surfaces(manual["ner"])
        if not surfaces:
            return {"affected": [], "surfaces": set()}
        manifest = store.load_manifest()
        affected: list[int] = []
        for item in manifest.get("chapters", []):
            ci = int(item["index"])
            try:
                chapter = store.load_chapter(ci)
            except (OSError, ValueError, KeyError, TypeError):
                continue
            if any(surface in seg.source for seg in chapter.segments for surface in surfaces):
                affected.append(ci)
        if not affected:
            return {"affected": [], "surfaces": surfaces}
        source_lang = manifest.get("source_lang") or self.config.source_lang
        chapters = [store.load_chapter(ci) for ci in affected]
        self._run_nlp_annotate(store, chapters, source_lang, progress)
        return {"affected": affected, "surfaces": surfaces}

    def _nlp_digest_map(self, store: RunStore, chapter: Chapter) -> dict[int, str] | None:
        """计算一章的 per-stance 翻译输入戳记（segment.index → nlp_digest）。

        T04 REDESIGN（prd 契约 6）：``nlp_digest[i] = sha256(analyzer_id +
        overlay 后标注[i-N..i])``，N = ``pipeline.rolling_context_segments``
        （既有 config，默认 6）。窗口含自己 + 前 N 段标注——标注第 k 段变
        → digest[k..k+N] 变、digest[k-1] 不变（只 +N 语意，主上裁示）。

        overlay 输入使用 ``apply_pos_overlay``：POS corrections 变 → overlay 变
        → digest 变 → 重译窗口。NER 不走 overlay；其修正已由 T06 的 HanLP
        ``dict_tags`` 重跑写入 raw sidecar，进而通过 sidecar 的 ``ner`` 数据
        参与戳记计算。

        回传 None = 本章无有效 sidecar（digest 机制不启动，沿用 target
        续跑既有行为）。修正档损坏（SSOT 破坏）→ 抛出 ValueError。
        """
        _, _, _, dict_identity, _ = self._resolve_ner_dict_state(store)
        aid = analyzer_id_for(self.config.source_lang, self.config.nlp, dict_identity=dict_identity)
        if aid is None:
            return None
        if not store.nlp_chapter_is_valid(chapter.index, analyzer_id=aid, chapter_obj=chapter):
            return None
        sidecar = store.load_nlp_chapter(chapter.index)
        if not isinstance(sidecar, dict):
            return None
        text_segs = chapter.text_segments
        corrections = load_corrections(store.nlp_corrections_path)
        overlay = apply_pos_overlay(
            sidecar,
            corrections,
            threshold=self.config.nlp.confidence_upper,
            text_segment_indices=[s.index for s in text_segs],
        )
        rows_by_index = {seg.get("index"): seg for seg in (overlay.get("segments") or [])}
        rows = [
            {
                "tok": (rows_by_index.get(s.index) or {}).get("tok") or [],
                "pos": (rows_by_index.get(s.index) or {}).get("pos") or [],
                "ner": (rows_by_index.get(s.index) or {}).get("ner") or [],
            }
            for s in text_segs
        ]
        n = max(0, int(self.config.pipeline.rolling_context_segments))
        digest_map: dict[int, str] = {}
        for pos, seg in enumerate(text_segs):
            digest = nlp_digest_for(aid, rows, pos, n)
            if digest is not None:
                digest_map[seg.index] = digest
        return digest_map

    def _load_overlay_annotations(
        self,
        store: RunStore,
        ci: int,
        *,
        chapter_obj: Chapter | None = None,
    ) -> list[dict] | None:
        """载入 overlay 后 sidecar segments（仅 POS，NER 已 dict 修正落 sidecar）。

        沿 ``_load_lexical_evidence`` 模式：``nlp_chapter_is_valid`` 校验 →
        ``load_nlp_chapter`` → ``apply_pos_overlay``（REDESIGN：只套 POS）→
        回传 overlay 后 segments 列表。无 sidecar / 无效 / 不支援语言 → None。
        """
        _, _, _, dict_identity, _ = self._resolve_ner_dict_state(store)
        aid = analyzer_id_for(self.config.source_lang, self.config.nlp, dict_identity=dict_identity)
        if aid is None:
            return None
        if not store.nlp_chapter_is_valid(ci, analyzer_id=aid, chapter_obj=chapter_obj):
            return None
        sidecar = store.load_nlp_chapter(ci)
        if not isinstance(sidecar, dict):
            return None
        chapter = chapter_obj or store.load_chapter(ci)
        text_segs = chapter.text_segments
        corrections = load_corrections(store.nlp_corrections_path)
        overlay = apply_pos_overlay(
            sidecar,
            corrections,
            threshold=self.config.nlp.confidence_upper,
            text_segment_indices=[s.index for s in text_segs],
        )
        return overlay.get("segments") or []
