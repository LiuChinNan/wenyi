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

import hashlib
import json
import os
import random
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from threading import Lock
from typing import Any

from trans_novel.errors import error_record

from ..agents.analyzer import _STYLE_KEYS
from ..agents.consistency import ConsistencyChecker
from ..agents.polisher import POLISH_MODES, Polisher, PolisherError
from ..agents.review_loop import ReviewAgentLoop
from ..agents.reviewer import BackTranslator, Reviewer, ReviewOutputError
from ..agents.translator import Translator
from ..config import Config
from ..glossary.store import GlossaryStore, GlossaryTerm, source_matches_text
from ..ingest.models import Chapter, Segment
from ..llm.errors import EmptyContentError
from ..llm.factory import build_client
from ..llm.usage import usage_delta
from ..nlp import (
    MANUAL_DICT_FILE,
    NER_BLACKLIST_FILE,
    HanLPRunner,
    UnsupportedLanguageError,
    analyzer_id_for,
    apply_pos_overlay,
    load_corrections,
    load_manual_dicts,
    load_ner_blacklist,
    ner_blacklist_identity_suffix,
    nlp_digest_for,
    resolve_dict_state,
    reviewed_surfaces,
)
from .annotations import AnnotationService
from .finalization import AssemblyService, ReportService
from .polish_run import PolishOutcome, PolishRunStore
from .preparation import PreparationService
from .review_evidence import BookEvidenceIndex
from .review_run import ReviewRunStore
from .review_workflow import ReviewService
from .runstore import STATUS_DONE, RunStore, content_digest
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


_SPEECH_MARK_PRONOUNS = frozenset(
    {"俺", "僕", "私", "君", "お前", "あたし", "わし", "自分", "拙者", "我輩", "うち"}
)
_SPEECH_MARK_SUFFIXES = ("さん", "くん", "ちゃん", "君", "様", "殿", "先生")


def _is_speech_mark(canon: str) -> bool:
    """判断 canonical 主条目是否为口癖/敬语（R6）。"""
    return canon in _SPEECH_MARK_PRONOUNS or any(canon.endswith(s) for s in _SPEECH_MARK_SUFFIXES)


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
        # 用户分支：章节级风格/术语分析代理（vote_merge_style / canonicalize_sources 等）
        self.analyzer = self._runtime.analyzer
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
    def _render_accumulated(self, store: RunStore) -> str:
        """把归并后的 bible（优先）或累积 raw 证据渲染成给逐章分析师的回馈情境文本。

        优先读 ``analysis["characters"]``（已归并的规范圣经），使模型看到规范化名字/
        别名；bible 为空时退化为 raw 证据累积（向后兼容）。
        """
        analysis = store.load_analysis() or {}
        bible_chars = analysis.get("characters") or []
        bible_terms = analysis.get("terms") or []
        if bible_chars or bible_terms:
            lines: list[str] = []
            if bible_chars:
                lines.append("角色：")
                for c in bible_chars:
                    if not isinstance(c, dict):
                        continue
                    name = c.get("target") or c.get("source") or ""
                    g = f"，{c.get('gender')}" if c.get("gender") else ""
                    alias = c.get("aliases")
                    alias_txt = ""
                    if isinstance(alias, list) and alias:
                        alias_txt = f" [别名: {'、'.join(alias)}]"
                    lines.append(f"  - {name}({c.get('source', '')}{g}){alias_txt}")
            if bible_terms:
                lines.append("术语：")
                for t in bible_terms:
                    if not isinstance(t, dict):
                        continue
                    alias = t.get("aliases")
                    alias_txt = ""
                    if isinstance(alias, list) and alias:
                        alias_txt = f" [别名: {'、'.join(alias)}]"
                    lines.append(f"  - {t.get('target', '')}({t.get('source', '')}){alias_txt}")
            return "\n".join(lines)
        # fallback：原始证据累积（向后兼容）
        chars, terms = self._accumulate_evidence(
            store.load_character_evidence(),
            store.load_term_evidence(),
        )
        lines = []
        if chars:
            lines.append("角色：")
            for c in chars:
                name = c.get("target") or c.get("source") or ""
                g = f"，{c.get('gender')}" if c.get("gender") else ""
                lines.append(f"  - {name}({c.get('source', '')}{g})")
        if terms:
            lines.append("术语：")
            for t in terms:
                lines.append(f"  - {t.get('target', '')}({t.get('source', '')})")
        return "\n".join(lines)

    @staticmethod

    def _accumulate_evidence(
        character_data: dict, term_data: dict
    ) -> tuple[list[dict], list[dict]]:
        """纯 Python 从逐章暂存 derive 累积 merged {character/term}（零 LLM）。

        按 source 归一去重：identity 字段（source/target/reading/gender/type）
        first-wins；rich 字段（note/age/sexual cues/illustrate_reference 等）
        收集非「不明」/非空值（drop_unknown）。返回 (characters, terms) 供下一章
        分析作回馈情境。
        """
        from ..agents.analyzer import drop_unknown  # 局部导入避免顶层循环

        def collect(data: dict, identity_fields: tuple, rich_fields: tuple) -> list[dict]:
            by_source: dict[str, dict] = {}
            for entries in data.values():
                for e in entries if isinstance(entries, list) else []:
                    if not isinstance(e, dict) or not e.get("source"):
                        continue
                    src = e["source"]
                    entry = by_source.setdefault(src, {})
                    for k in identity_fields:
                        if k not in entry and e.get(k):
                            entry[k] = e.get(k)
                    for k in rich_fields:
                        if k not in entry:
                            v = drop_unknown(e.get(k))
                            if v is not None:
                                entry[k] = v
                    fc = e.get("first_chapter")
                    if isinstance(fc, int):
                        entry["first_chapter"] = (
                            fc if "first_chapter" not in entry else min(entry["first_chapter"], fc)
                        )
            return list(by_source.values())

        chars = collect(
            character_data,
            ("source", "target", "reading", "gender"),
            (
                "human",
                "age",
                "sexual_excitation_cues",
                "sexual_inhibition_cues",
                "sexual_desire_and_arousal",
                "illustrate_reference",
                "note",
            ),
        )
        terms = collect(term_data, ("source", "target", "reading", "type"), ("note",))
        return chars, terms


    @staticmethod
    def _evidence_digest(entries: list) -> str:
        """对证据条目列表做确定性 hash（sort_keys + 紧凑分隔符，逐位元稳定）。"""
        canonical = json.dumps(entries, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @staticmethod

    def _build_canonical_maps(
        canonical: dict | None,
    ) -> tuple[
        dict[str, str],
        dict[str, list[str]],
        dict[str, str],
        dict[str, list[str]],
    ]:
        """从 canonical 映射构建 raw→canonical 索引 + 簇 aliases（純函數，R1）。

        返回 (char_canon_map, char_aliases, term_canon_map, term_aliases)；
        僅含 canonical 條目本身與其 aliases（未映射 source 的自為 canonical
        由調用方依證據集合補齊）。
        """
        char_canon_map: dict[str, str] = {}
        char_aliases: dict[str, list[str]] = {}
        term_canon_map: dict[str, str] = {}
        term_aliases: dict[str, list[str]] = {}
        for group, canon_map, aliases in (
            ("characters", char_canon_map, char_aliases),
            ("terms", term_canon_map, term_aliases),
        ):
            for canon, entry in ((canonical or {}).get(group) or {}).items():
                if not isinstance(entry, dict):
                    continue
                al = [a for a in entry.get("aliases", []) if isinstance(a, str)]
                aliases[str(canon)] = al
                canon_map[str(canon)] = str(canon)
                for a in al:
                    canon_map[a] = str(canon)
        return char_canon_map, char_aliases, term_canon_map, term_aliases


    def _reconcile_bible(
        self, store: RunStore, analysis: dict, book_brief: str
    ) -> tuple[dict, int]:
        """digest 驱动的角色/术语归并核心（终局与逐章增量共用，R1-R5）。

        - canonical 层（R1）：证据先经 canonical 映射 de-alias 归一到 canonical
          source，digest 按 canonical 计（先 de-alias 再 digest）。
        - 投票归并（R2/R4）：逐 canonical 角色/术语调 ``vote_merge_character`` /
          ``vote_merge_term``（MAJOR VOTING：多数 → 抽样 tie-break → 信息量最大
          → LLM 自由裁决 + conflict）。
        - 门控（R3）：证据 digest 变 OR canonical 映射 hash 变（手动 edit）→
          重 merge；两者不变 → 不 save、逐位元不变、零 LLM。
        - conflict 落点（Q-G）：角色 → canonical.json["conflicts"]；术语 →
          term_conflicts（glossary 同步时记录）。
        - 返回 ``(analysis, merged_count)``；analysis 若有变化已 save_analysis。
        """
        analysis = dict(analysis) if analysis else {}
        character_data = store.load_character_evidence()
        term_data = store.load_term_evidence()

        # 抽样 seed（Phase 1 抽样热身的 rich 圣经）：优先用已保存的
        # ``sampling_characters``/``sampling_terms``（merge 后 analysis["characters"]
        # 被覆写为 merged bible，seed 需另存保留），否则首次运行取当前 characters
        # （此时即 seed）。
        sampling_chars = analysis.get("sampling_characters")
        if not isinstance(sampling_chars, dict):
            sampling_chars = {
                str(c.get("source")): c
                for c in self.analyzer.dict_items(analysis.get("characters"))
                if isinstance(c, dict) and c.get("source")
            }
        sampling_terms = analysis.get("sampling_terms")
        if not isinstance(sampling_terms, dict):
            sampling_terms = {
                str(t.get("source")): t
                for t in self.analyzer.dict_items(analysis.get("terms"))
                if isinstance(t, dict) and t.get("source")
            }

        char_evidence: dict[str, list[dict]] = {}
        for chapter_key, entries in character_data.items():
            chapter_index = int(chapter_key) if str(chapter_key).isdigit() else None
            for e in entries if isinstance(entries, list) else []:
                if isinstance(e, dict) and e.get("source"):
                    evidence = dict(e)
                    if chapter_index is not None:
                        evidence.setdefault("first_chapter", chapter_index)
                    char_evidence.setdefault(str(e["source"]), []).append(evidence)
        term_evidence: dict[str, list[dict]] = {}
        for chapter_key, entries in term_data.items():
            chapter_index = int(chapter_key) if str(chapter_key).isdigit() else None
            for e in entries if isinstance(entries, list) else []:
                if isinstance(e, dict) and e.get("source"):
                    evidence = dict(e)
                    if chapter_index is not None:
                        evidence.setdefault("first_chapter", chapter_index)
                    term_evidence.setdefault(str(e["source"]), []).append(evidence)

        # ---- R1 canonical 层（gating：缺失 / 未映射 source / retryable → LLM）----
        canonical = store.load_canonical()
        all_char_sources = set(sampling_chars) | set(char_evidence)
        all_term_sources = set(sampling_terms) | set(term_evidence)

        def _mapped_sources(canon: dict | None) -> set[str]:
            mapped: set[str] = set()
            if not isinstance(canon, dict):
                return mapped
            for grp in ("characters", "terms"):
                for c, e in (canon.get(grp) or {}).items():
                    mapped.add(str(c))
                    if isinstance(e, dict):
                        mapped.update(str(a) for a in e.get("aliases", []) if isinstance(a, str))
            return mapped

        mapped = _mapped_sources(canonical)
        unmapped_chars = [s for s in all_char_sources if s not in mapped]
        unmapped_terms = [s for s in all_term_sources if s not in mapped]
        retryable_chars = [
            c
            for c, e in (canonical or {}).get("characters", {}).items()
            if isinstance(e, dict) and e.get("retryable")
        ]
        retryable_terms = [
            c
            for c, e in (canonical or {}).get("terms", {}).items()
            if isinstance(e, dict) and e.get("retryable")
        ]
        needs_canonicalize = (
            canonical is None
            or bool(unmapped_chars or unmapped_terms)
            or bool(retryable_chars or retryable_terms)
        )
        if needs_canonicalize:
            if canonical is None:
                canonical = {"version": 1, "characters": {}, "terms": {}, "conflicts": []}
            first_run = not (canonical.get("characters") or canonical.get("terms"))
            proposal = self.analyzer.canonicalize_sources(
                sampling_chars,
                sampling_terms,
                (unmapped_chars + retryable_chars) if not first_run else list(all_char_sources),
                (unmapped_terms + retryable_terms) if not first_run else list(all_term_sources),
                self._glossary_aliases(store),
                existing=canonical,
                book_brief=book_brief,
                drop_speech_marks=self.config.canonical.drop_speech_marks,
            )
            if proposal is None:
                # 失败：保留既有；未映射/retryable source 标 retryable，
                # 不写 accepted（重跑收敛，零中断）。
                for s in unmapped_chars + retryable_chars:
                    canonical["characters"].setdefault(
                        s, {"aliases": [], "manual": False, "retryable": True}
                    )
                for s in unmapped_terms + retryable_terms:
                    canonical["terms"].setdefault(
                        s, {"aliases": [], "manual": False, "retryable": True}
                    )
                store.save_canonical(canonical)
                store.log_event(
                    "canonical_canonicalize_failed",
                    retryable=bool(
                        unmapped_chars or unmapped_terms or retryable_chars or retryable_terms
                    ),
                )
            else:
                for field in ("characters", "terms"):
                    cur = canonical.setdefault(field, {})
                    for c, entry in (proposal.get(field) or {}).items():
                        if not isinstance(entry, dict):
                            continue
                        if c in cur and isinstance(cur[c], dict) and cur[c].get("manual"):
                            continue  # manual 条目 LLM 不覆写
                        if c in cur and isinstance(cur[c], dict):
                            # 扩展既有 canonical 的 aliases（并集，不丢旧别名）。
                            merged_aliases = sorted(
                                set(cur[c].get("aliases", [])) | set(entry.get("aliases", []))
                            )
                            cur[c] = {
                                "aliases": merged_aliases,
                                "manual": cur[c].get("manual", False),
                            }
                        else:
                            cur[c] = {"aliases": list(entry.get("aliases", [])), "manual": False}
                store.save_canonical(canonical)
                store.log_event(
                    "canonical_proposed",
                    characters=len(canonical.get("characters", {})),
                    terms=len(canonical.get("terms", {})),
                )
                # 空提案（无簇）或既有 canonical 未覆盖的 source：对「有章节证据」的
                # source 补 identity 条目，使下一轮它们已被 mapped，避免重复
                # canonicalize（破坏终局幂等契约，见
                # tests/test_evidence_merge.py::test_stable_rerun_byte_identical_no_merge）。
                # 仅覆盖有证据者（char_evidence / term_evidence），不覆盖仅抽样 seed
                # 的 source——后者应可在后续从 sampling 移除时被 bible 剔除
                # （见同文件 test_removed_evidence_character_is_removed_from_bible）。
                _represented: set[str] = set()
                for _grp in ("characters", "terms"):
                    for _c, _e in (canonical.get(_grp) or {}).items():
                        _represented.add(str(_c))
                        if isinstance(_e, dict):
                            _represented.update(
                                str(_a) for _a in _e.get("aliases", []) if isinstance(_a, str)
                            )
                for _src in char_evidence:
                    _s = str(_src)
                    if _s not in _represented:
                        canonical["characters"].setdefault(_s, {"aliases": [], "manual": False})
                        _represented.add(_s)
                for _src in term_evidence:
                    _s = str(_src)
                    if _s not in _represented:
                        canonical["terms"].setdefault(_s, {"aliases": [], "manual": False})
                        _represented.add(_s)
                store.save_canonical(canonical)

        # 防御：needs_canonicalize 为 False 时 canonical 已非 None；此处兜底。
        if canonical is None:
            canonical = {"version": 1, "characters": {}, "terms": {}, "conflicts": []}

        # 构建 raw→canonical 映射 + 簇 aliases（manual 条目优先，LLM 不覆盖）。
        char_canon_map, char_aliases, term_canon_map, term_aliases = self._build_canonical_maps(
            canonical
        )
        # raw 不在任何簇 → 自为 canonical。
        for src in set(sampling_chars) | set(char_evidence):
            char_canon_map.setdefault(str(src), str(src))
            char_aliases.setdefault(str(src), [])
        for src in set(sampling_terms) | set(term_evidence):
            term_canon_map.setdefault(str(src), str(src))
            term_aliases.setdefault(str(src), [])

        # 证据归一到 canonical + digest（先 de-alias 再 digest）。
        # digest 输入 = 抽样 entry + 簇内全部章证据 + aliases（vote LLM 的
        # prompt 输入，主上裁示 based-prompt hash）；aliases 变（手动 edit）→
        # digest 变 → 受影响 canonical 角色重 merge。
        all_char_canons = set(char_canon_map.values())
        stored_digests = analysis.get("characters_digest")
        if not isinstance(stored_digests, dict):
            stored_digests = {}

        needs_merge: dict[str, str] = {}
        for canon in sorted(all_char_canons):
            digest_input: list[dict] = []
            for raw, evs in char_evidence.items():
                if char_canon_map.get(raw) == canon:
                    digest_input.extend(evs)
            # 抽样 entry：canonical 自身或簇内任一 raw 的抽样 entry。
            sampling_entry = sampling_chars.get(canon, {})
            if not sampling_entry:
                for raw in char_canon_map:
                    if char_canon_map[raw] == canon and raw in sampling_chars:
                        sampling_entry = sampling_chars[raw]
                        break
            if sampling_entry:
                digest_input.insert(0, sampling_entry)
            digest_input.append({"__aliases__": sorted(char_aliases.get(canon, []))})
            digest = self._evidence_digest(digest_input)
            if stored_digests.get(canon) != digest:
                needs_merge[canon] = digest

        # 术语（R4）：多章出现走 vote_merge_term，单章直接收编。
        stored_term_digests = analysis.get("terms_digest")
        if not isinstance(stored_term_digests, dict):
            stored_term_digests = {}
        new_terms, terms_digest, term_merged = self._reduce_terms_v2(
            sampling_terms,
            term_evidence,
            term_canon_map,
            term_aliases,
            book_brief,
            stored_digests=stored_term_digests,
            existing_terms=analysis.get("terms"),
        )

        chars_changed = bool(needs_merge) or set(stored_digests) != all_char_canons
        terms_changed = (
            bool(terms_digest) != bool(stored_term_digests)
            or set(terms_digest) != set(stored_term_digests)
            or any(terms_digest.get(k) != v for k, v in stored_term_digests.items())
        )

        if not chars_changed and not terms_changed:
            # 证据不变 + aliases 不变 → 不重 merge、不 save（逐位元不变、零 LLM）。
            store.log_event("bible_merge_skipped", reason="digest_hit")
            return analysis, 0

        merged_chars: dict[str, dict] = {}
        all_conflicts: list[dict] = []
        for canon, digest in needs_merge.items():
            # 抽样 entry（同上逻辑）。
            sampling_entry = sampling_chars.get(canon, {})
            if not sampling_entry:
                for raw in char_canon_map:
                    if char_canon_map[raw] == canon and raw in sampling_chars:
                        sampling_entry = sampling_chars[raw]
                        break
            cluster_evidence = [
                e
                for raw, evs in char_evidence.items()
                if char_canon_map.get(raw) == canon
                for e in evs
            ]
            merged, conflicts = self.analyzer.vote_merge_character(
                canon,
                sampling_entry,
                cluster_evidence,
                char_aliases.get(canon, []),
                book_brief=book_brief,
            )
            first_chapters = [
                evidence["first_chapter"]
                for evidence in cluster_evidence
                if isinstance(evidence.get("first_chapter"), int)
            ]
            if first_chapters:
                merged["first_chapter"] = min(first_chapters)
            merged_chars[canon] = merged
            all_conflicts.extend(conflicts)
            store.log_event("bible_character_merged", source=canon, digest=digest)

        # 角色 conflict 落点：canonical.json["conflicts"]（Q-G=A）。
        # F1：只移除 needs_merge 角色的旧 conflict 再合并本轮——术语变更
        # 不得清空历史角色 conflict。
        canonical = store.load_canonical() or {
            "version": 1,
            "characters": {},
            "terms": {},
            "conflicts": [],
        }
        old_conflicts = [
            c
            for c in (canonical.get("conflicts") or [])
            if isinstance(c, dict) and c.get("canonical") not in needs_merge
        ]
        canonical["conflicts"] = old_conflicts + all_conflicts
        store.save_canonical(canonical)

        existing = analysis.get("characters")
        existing = existing if isinstance(existing, list) else []
        new_chars: list[dict] = []
        seen: set[str] = set()
        for c in existing:
            if not isinstance(c, dict) or not c.get("source"):
                continue
            src = c["source"]
            if src not in all_char_canons:
                continue
            seen.add(src)
            new_chars.append(merged_chars.get(src, c))
        for src in sorted(all_char_canons - seen):
            new_chars.append(merged_chars.get(src, sampling_chars.get(src, {})))

        analysis["characters"] = new_chars
        analysis["characters_digest"] = {
            k: v for k, v in {**stored_digests, **needs_merge}.items() if k in all_char_canons
        }
        # 保留抽样 seed（merge 后 characters 已是 merged bible，seed 另存供 digest 稳定）。
        analysis["sampling_characters"] = sampling_chars
        analysis["sampling_terms"] = sampling_terms
        analysis["terms"] = new_terms
        analysis["terms_digest"] = terms_digest
        store.save_analysis(analysis)
        # R5 glossary 同步改為 seed_glossary(final=True) 後單一 checkpoint
        # （F2）：reconcile 內不再同步——逐章時 canonical 主列多未建，
        # 同步為空操作；final seed 後主列齊全再補 aliases ∪。
        return analysis, len(needs_merge) + term_merged


    def _finalize_style(
        self,
        store: RunStore,
        analysis: dict,
        loaded: dict,
        chapters: list,
        book_brief: str,
    ) -> bool:
        """终局风格投票 + digest 门控（design.md 3.3/3.4）。

        逐章 6 键（排除 meta 章）+ 抽样 6 键 + meta 排除集算 digest：
        命中 → 不重投、不 save、analysis.json 逐位元不变；变 → 1 次
        ``vote_merge_style`` 覆写 6 键 + style_guide + style_conflicts + style_digest。
        返回是否发生了写入。
        """
        chapter_values, meta_indices = self._gather_style_evidence(loaded, chapters)
        # 无风格证据且未初始化 → 不污染 analysis.json（保持既有逐位元不变契约）。
        if not any(chapter_values.values()) and "style_digest" not in analysis:
            return False
        # 采样快照：优先读已固化的 style_sampling（稳定引用），否则取当前 6 键
        # （首跑/老 analysis）。投票会覆写 analysis[6 键]，故必须快照以保证
        # digest 跨重跑稳定（design.md 3.4「证据不变重跑 → 零 LLM」）。
        snapshot = analysis.get("style_sampling")
        if not isinstance(snapshot, dict):
            snapshot = {k: analysis.get(k, "") for k in _STYLE_KEYS}
        style_digest = self._style_evidence_digest(chapter_values, snapshot, meta_indices)
        if analysis.get("style_digest") == style_digest:
            return False
        voted = self.analyzer.vote_merge_style(chapter_values, snapshot, book_brief)
        for k in _STYLE_KEYS:
            analysis[k] = voted.get(k, snapshot.get(k, ""))
        analysis["style_sampling"] = snapshot
        analysis["style_guide"] = voted.get("style_guide", "")
        analysis["style_conflicts"] = voted.get("style_conflicts", [])
        analysis["style_digest"] = style_digest
        store.save_analysis(analysis)
        return True


    def _narrative_source_corpus(self, loaded: dict, chapters: list) -> tuple[str, set[str]]:
        """叙事章语料（用于 purge 谓词）。

        返回 ``(narrative_text, narrative_term_sources)``：
        - ``narrative_text`` = 所有叙事章源文拼接（source 字面命中，如 ``全裸``）；
        - ``narrative_term_sources`` = 所有叙事章 ``chapter_analysis["terms"]`` 的 source 集合。
        """
        texts: list[str] = []
        term_srcs: set[str] = set()
        for i, c in enumerate(chapters):
            ci = c.get("index", i)
            ch = loaded.get(ci)
            if ch is None:
                continue
            if self._is_meta_chapter(ch):
                continue  # 元文本章排除（design.md 3.2）：其源文/术语不得进入叙事语料
            # 叙事章源文無條件進語料：即使未分析/中斷，亦避免合法 auto 術語被誤 purge
            texts.append("\n".join(s.source or "" for s in ch.text_segments))
            ca = ch.meta.get("chapter_analysis")
            if not isinstance(ca, dict):
                continue
            for t in ca.get("terms", []) or []:
                if isinstance(t, dict) and t.get("source"):
                    term_srcs.add(t["source"])
        return "\n".join(texts), term_srcs

    @staticmethod

    def _term_kept(source: str, narrative_text: str, narrative_term_srcs: set[str]) -> bool:
        """purge 谓词：术语 source 命中任一叙事章源文/证据则保留。"""
        if source in narrative_term_srcs:
            return True
        return source_matches_text(source, narrative_text)


    def _plan_meta_purge(
        self, store: RunStore, loaded: dict, chapters: list, analysis: dict
    ) -> dict:
        """规划元文本章 purge 四层（不落盘，供确认后执行）。

        谓词（design.md 3.2 / PRD 谓词验收）：仅由非叙事章贡献、且不命中任一
        叙事章源文/证据的术语删除；``全裸`` 等命中叙事源文者保留。
        """
        meta_indices: set[int] = set()
        for i, c in enumerate(chapters):
            ci = c.get("index", i)
            ch = loaded.get(ci)
            if isinstance(ch, Chapter) and self._is_meta_chapter(ch):
                meta_indices.add(ci)
        narrative_text, narrative_term_srcs = self._narrative_source_corpus(loaded, chapters)

        meta_chapters_with_ca = [
            ci for ci in meta_indices
            if isinstance(loaded.get(ci), Chapter)
            and isinstance(loaded[ci].meta.get("chapter_analysis"), dict)
        ]
        # 第 3 层：analysis terms/sampling_terms/sampling_characters 中仅元文本证据。
        # 形状保全：terms 為 list；sampling_terms/sampling_characters 為 dict，
        # 迭代 .items() 以 key 為 source，保留 value 元資料。
        remove_terms: list[str] = []
        _LIST_BUCKETS = ("terms",)
        _DICT_BUCKETS = ("sampling_terms", "sampling_characters")
        for bucket in _LIST_BUCKETS:
            for t in analysis.get(bucket, []) or []:
                src = t.get("source") if isinstance(t, dict) else None
                if src and not self._term_kept(src, narrative_text, narrative_term_srcs):
                    remove_terms.append(src)
        for bucket in _DICT_BUCKETS:
            val = analysis.get(bucket)
            if isinstance(val, dict):
                for src, _dv in val.items():
                    if not self._term_kept(src, narrative_text, narrative_term_srcs):
                        remove_terms.append(src)
            elif isinstance(val, list):
                for t in val:
                    src = t.get("source") if isinstance(t, dict) else None
                    if src and not self._term_kept(src, narrative_text, narrative_term_srcs):
                        remove_terms.append(src)
        # 第 4 层：glossary.db provenance=auto 条目中仅元文本证据者。
        glossary_delete: list[str] = []
        try:
            glossary = GlossaryStore(store.glossary_path)
            try:
                for term in glossary.all_terms():
                    if term.provenance != "auto":
                        continue
                    if not self._term_kept(term.source, narrative_text, narrative_term_srcs):
                        glossary_delete.append(term.source)
            finally:
                glossary.close()
        except Exception:
            pass
        return {
            "meta_chapters_with_ca": sorted(meta_chapters_with_ca),
            "meta_ci": sorted(meta_indices),
            "analysis_terms_remove": sorted(set(remove_terms)),
            "glossary_delete": sorted(set(glossary_delete)),
        }


    def purge_meta_evidence(
        self,
        store: RunStore,
        loaded: dict,
        chapters: list,
        analysis: dict,
        *,
        confirmed: bool = False,
    ) -> dict:
        """元文本章存量 purge（四层）。

        ``confirmed=False`` → 仅返回 plan（AGENTS.md 硬门：删除清单先展示确认）。
        ``confirmed=True`` → 执行四层 purge 并落盘。
        """
        plan = self._plan_meta_purge(store, loaded, chapters, analysis)
        if not confirmed:
            return {"plan": plan, "applied": False}
        # 第 1 层：清 meta 章 chapter_analysis。
        for ci in plan["meta_chapters_with_ca"]:
            ch = loaded.get(ci)
            if isinstance(ch, Chapter):
                ch.meta["chapter_analysis"] = {}
                store.save_chapter(ch)
        # 第 2 层：从暂存移除 meta 章证据。
        for ci in plan["meta_ci"]:
            store.save_character_evidence(ci, [])
            store.save_term_evidence(ci, [])
        # 第 3 层：analysis terms/sampling_terms/sampling_characters。
        # 形状保全：list 桶用 list-comprehension；dict 桶用 dict-comprehension 保留 value。
        remove_set = set(plan["analysis_terms_remove"])

        def _kept(src: str) -> bool:
            return src not in remove_set

        for bucket in ("terms",):
            if bucket in analysis:
                analysis[bucket] = [
                    t for t in analysis[bucket]
                    if not (isinstance(t, dict) and t.get("source") in remove_set)
                ]
        for bucket in ("sampling_terms", "sampling_characters"):
            if bucket in analysis:
                val = analysis[bucket]
                if isinstance(val, dict):
                    analysis[bucket] = {
                        src: dv for src, dv in val.items()
                        if _kept(src)
                    }
                elif isinstance(val, list):
                    analysis[bucket] = [
                        t for t in val
                        if not (isinstance(t, dict) and t.get("source") in remove_set)
                    ]
        store.save_analysis(analysis)
        # 第 4 层：glossary.db 自动条目。
        if plan["glossary_delete"]:
            glossary = GlossaryStore(store.glossary_path)
            try:
                for src in plan["glossary_delete"]:
                    glossary.delete_term(src)
            finally:
                glossary.close()
        return {"plan": plan, "applied": True}


    def _reduce_terms(
        sampling_terms: dict[str, dict],
        term_evidence: dict[str, list[dict]],
    ) -> tuple[list[dict], str]:
        """纯 Python reduce 术语（零 LLM）：抽样 + 逐章证据按 source 归一去重。

        identity 字段 first-wins，note 取非「不明」且较长者，first_chapter 取最早。
        返回 (merged_terms, terms_digest)。
        """
        from ..agents.analyzer import drop_unknown  # 局部导入避免顶层循环

        all_sources = set(sampling_terms) | set(term_evidence)
        merged: dict[str, dict] = {}
        for source in all_sources:
            entries = [sampling_terms.get(source, {})] + term_evidence.get(source, [])
            entry: dict = {}
            first_chapter: int | None = None
            for e in entries:
                if not isinstance(e, dict):
                    continue
                for k in ("source", "target", "reading", "type"):
                    if k not in entry and e.get(k):
                        entry[k] = e.get(k)
                note = drop_unknown(e.get("note"))
                if note is not None:
                    cur = entry.get("note")
                    if not cur or len(note) > len(cur):
                        entry["note"] = note
                fc = e.get("first_chapter")
                if isinstance(fc, int):
                    first_chapter = fc if first_chapter is None else min(first_chapter, fc)
            if first_chapter is not None:
                entry["first_chapter"] = first_chapter
            merged[source] = entry
        order = [s for s in sampling_terms if s in merged] + sorted(
            set(merged) - set(sampling_terms)
        )
        result = [merged[s] for s in order]
        flat_evidence = [e for entries in term_evidence.values() for e in entries]
        digest_input = sorted(sampling_terms.values(), key=lambda t: t.get("source", "")) + sorted(
            flat_evidence, key=lambda e: e.get("source", "")
        )
        return result, Orchestrator._evidence_digest(digest_input)

    def _reduce_terms_v2(
        self,
        sampling_terms: dict[str, dict],
        term_evidence: dict[str, list[dict]],
        term_canon_map: dict[str, str],
        term_aliases: dict[str, list[str]],
        book_brief: str,
        stored_digests: dict[str, str] | None = None,
        existing_terms: list[dict] | None = None,
    ) -> tuple[list[dict], dict[str, str], int]:
        """术语归并（R4）：多章出现术语走 vote_merge_term，单章直接收编。

        - 证据经 canonical 映射归一到 canonical source。
        - 多章出现（簇证据来自 ≥2 章）→ ``vote_merge_term``（strong，投票）。
        - 单章 → 纯 Python 收编（first-wins，零 LLM）。
        - 返回 (merged_terms, terms_digest, merged_count)。
        """
        from ..agents.analyzer import drop_unknown  # 局部导入避免顶层循环

        # 按 canonical 分组簇证据 + 章数。
        canon_evidence: dict[str, list[dict]] = {}
        canon_chapters: dict[str, set[int]] = {}
        for raw, evs in term_evidence.items():
            canon = term_canon_map.get(raw, raw)
            bucket = canon_evidence.setdefault(canon, [])
            chapters = canon_chapters.setdefault(canon, set())
            for e in evs:
                bucket.append(e)
                fc = e.get("first_chapter")
                if isinstance(fc, int):
                    chapters.add(fc)
        all_canons = set(term_canon_map.values()) | set(canon_evidence)

        merged: dict[str, dict] = {}
        merged_count = 0
        term_digests: dict[str, str] = {}
        for canon in sorted(all_canons):
            evidence = canon_evidence.get(canon, [])
            sampling_entry = sampling_terms.get(canon, {})
            if not sampling_entry:
                for raw in term_canon_map:
                    if term_canon_map[raw] == canon and raw in sampling_terms:
                        sampling_entry = sampling_terms[raw]
                        break
            # per-canonical digest（含 aliases，使 alias 编辑触发重 merge）。
            _digest_input = []
            if sampling_entry:
                _digest_input.append(sampling_entry)
            _digest_input.extend(evidence)
            _digest_input.append({"__aliases__": sorted(term_aliases.get(canon, []))})
            digest = Orchestrator._evidence_digest(_digest_input)
            term_digests[canon] = digest
            prev = (stored_digests or {}).get(canon)
            if prev == digest and existing_terms:
                # digest 命中：复用既有 merged 条目（不重投，零 LLM）。
                entry = next(
                    (t for t in existing_terms if isinstance(t, dict) and t.get("source") == canon),
                    None,
                )
                if entry:
                    merged[canon] = entry
                    continue
            if len(canon_chapters.get(canon, set())) >= 2 and evidence:
                entry, _conflicts = self.analyzer.vote_merge_term(
                    canon,
                    sampling_entry,
                    evidence,
                    term_aliases.get(canon, []),
                    book_brief=book_brief,
                )
                merged_count += 1
            else:
                # 单章收编：first-wins + note 取较长者（旧 _reduce_terms 语义）。
                entry = dict(sampling_entry) if isinstance(sampling_entry, dict) else {}
                first_chapter: int | None = None
                for e in [sampling_entry] + evidence:
                    if not isinstance(e, dict):
                        continue
                    for k in ("source", "target", "reading", "type"):
                        if k not in entry and e.get(k):
                            entry[k] = e.get(k)
                    note = drop_unknown(e.get("note"))
                    if note is not None:
                        cur = entry.get("note")
                        if not cur or len(note) > len(cur):
                            entry["note"] = note
                    fc = e.get("first_chapter")
                    if isinstance(fc, int):
                        first_chapter = fc if first_chapter is None else min(first_chapter, fc)
                if first_chapter is not None:
                    entry["first_chapter"] = first_chapter
                if "aliases" not in entry and term_aliases.get(canon):
                    entry["aliases"] = list(term_aliases[canon])
            if entry:
                merged[canon] = entry
        order = [s for s in sampling_terms if s in merged] + sorted(
            set(merged) - set(sampling_terms)
        )
        result = [merged[s] for s in order]
        return result, term_digests, merged_count

    def _glossary_aliases(self, store: RunStore) -> dict[str, list[str]]:
        """读 glossary.db 既有 aliases（R1 三源之一）。失败回退空 dict。"""
        try:
            glossary = GlossaryStore(store.glossary_path)
            try:
                return {str(t.source): list(t.aliases) for t in glossary.all_terms() if t.aliases}
            finally:
                glossary.close()
        except Exception:
            return {}


    def _sync_glossary_aliases(
        self,
        store: RunStore,
        canonical: dict | None,
        new_terms: list[dict] | None = None,
        *,
        drop_speech_marks: bool = False,
    ) -> None:
        """R5 glossary 同步：canonical 主条目 upsert aliases（∪ canonical aliases）。

        - **不删被并入行**（terms_in 按 source+aliases 匹配，删行丢正文命中）。
        - 不覆写既有 target（sacrosanct）；target 冲突记 term_conflicts。
        - 独立译法行（柊木さん→柊木小姐）保留。
        - ``drop_speech_marks=True``（R6）：口癖/敬語主條目（俺/君/ちゃん 等）
          不同步為獨立行（既有行保留）。
        """
        try:
            glossary = GlossaryStore(store.glossary_path)
            try:
                for canon, aliases in ((canonical or {}).get("characters") or {}).items():
                    if not isinstance(aliases, dict) or not aliases.get("aliases"):
                        continue
                    if drop_speech_marks and _is_speech_mark(str(canon)):
                        continue  # R6：口癖/敬語主條目不同步為獨立行
                    existing = glossary.get_term(str(canon))
                    if existing is None:
                        continue
                    merged_aliases = sorted(set(existing.aliases) | set(aliases["aliases"]))
                    if set(existing.aliases) == set(merged_aliases):
                        continue
                    new_term = GlossaryTerm(
                        source=existing.source,
                        target=existing.target,
                        reading=existing.reading,
                        type=existing.type,
                        type_secondary=existing.type_secondary,
                        gender=existing.gender,
                        aliases=merged_aliases,
                        first_chapter=existing.first_chapter,
                        note=existing.note,
                        status=existing.status,
                    )
                    try:
                        validated = glossary.validate_term_input(new_term, origin="manual")
                        glossary.upsert_term(validated, chapter=existing.first_chapter)
                    except ValueError:
                        continue
                # 术语 aliases 同步 + target 冲突记 term_conflicts（R5）。
                merged_by_source = {
                    str(t.get("source")): t for t in (new_terms or []) if isinstance(t, dict)
                }
                for canon, entry in ((canonical or {}).get("terms") or {}).items():
                    if not isinstance(entry, dict) or not entry.get("aliases"):
                        continue
                    if drop_speech_marks and _is_speech_mark(str(canon)):
                        continue  # R6：口癖/敬語主條目不同步為獨立行
                    existing = glossary.get_term(str(canon))
                    if existing is None:
                        # 主条目不在 glossary → 保留独立译法行，不擅自插入。
                        continue
                    merged = merged_by_source.get(str(canon))
                    merged_aliases = sorted(set(existing.aliases) | set(entry["aliases"]))
                    _mt = merged.get("target") if isinstance(merged, dict) else None
                    proposed_target = _mt if isinstance(_mt, str) and _mt else existing.target
                    _mr = merged.get("reading") if isinstance(merged, dict) else None
                    _reading = _mr if isinstance(_mr, str) and _mr else existing.reading
                    _mty = merged.get("type") if isinstance(merged, dict) else None
                    _type = _mty if isinstance(_mty, str) and _mty else existing.type
                    new_term = GlossaryTerm(
                        source=existing.source,
                        target=proposed_target,  # 与 existing.target 不同 → upsert_term 记 term_conflicts（sacrosanct 不覆写）
                        reading=_reading,
                        type=_type,
                        type_secondary=existing.type_secondary,
                        gender=existing.gender,
                        aliases=merged_aliases,
                        first_chapter=existing.first_chapter,
                        note=existing.note,
                        status=existing.status,
                    )
                    try:
                        validated = glossary.validate_term_input(new_term, origin="manual")
                        glossary.upsert_term(validated, chapter=existing.first_chapter)
                    except ValueError:
                        continue
            finally:
                glossary.close()
        except Exception:
            return

    @staticmethod

    def _is_meta_chapter(ch: Chapter) -> bool:
        """元文本章判定（SSOT，所有消费者只读此结果）。

        - 主信号：源文字符数 < 1000（实证：meta 最长 225 chars，叙事最短
          4704 chars，间隔清晰；design.md 3.2）。
        - 兜底签名：首 3 段命中出版字段（著者/発行/Cover Illustration/
          電子版発行）。
        - **禁止 `^【` 签名**：真实叙事章首段全为「【第一章…】」标题格式
          （Oracle 审查实证），`^【` 会误杀全部叙事章。
        """
        if not isinstance(ch, Chapter):
            return True
        total = sum(len(s.source or "") for s in ch.text_segments)
        if total < 1000:
            return True
        heads = [s.source or "" for s in ch.text_segments[:3]]
        import re as _re

        if any(_re.search(r"著者|発行|Cover Illustration|電子版発行", h) for h in heads):
            return True
        return False

    @staticmethod

    def _collect_style_notes(loaded: dict, chapters: list) -> list[str]:
        """纯 Python 聚合逐章 style_note（维持现状：去重、保序）。"""
        notes: list[str] = []
        seen: set[str] = set()
        all_meta = bool(chapters) and all(
            (ch := loaded.get(c.get("index", i))) is not None
            and Orchestrator._is_meta_chapter(ch)
            for i, c in enumerate(chapters)
        )
        for i, c in enumerate(chapters):
            ch = loaded.get(c.get("index", i))
            if not isinstance(ch, Chapter):
                continue
            if not all_meta and Orchestrator._is_meta_chapter(ch):
                continue  # 元文本章排除（design.md 3.2）
            ca = ch.meta.get("chapter_analysis")
            if not isinstance(ca, dict):
                continue
            note = str(ca.get("style_note") or "").strip()
            if note and note not in seen:
                seen.add(note)
                notes.append(note)
        return notes

    @staticmethod

    def _gather_style_evidence(loaded: dict, chapters: list) -> tuple[dict[str, list[str]], set[int]]:
        """从 narrative 章 ``chapter_analysis`` 收集逐章 6 风格键值（排除 meta 章）。

        返回 ``(chapter_values, meta_indices)``：``chapter_values`` 为每键的值列表，
        ``meta_indices`` 为被排除的元文本章序号集合（参与 digest）。
        """
        chapter_values: dict[str, list[str]] = {k: [] for k in _STYLE_KEYS}
        meta_indices: set[int] = set()
        all_meta = bool(chapters) and all(
            (ch := loaded.get(c.get("index", i))) is not None
            and Orchestrator._is_meta_chapter(ch)
            for i, c in enumerate(chapters)
        )
        for i, c in enumerate(chapters):
            ci = c.get("index", i)
            ch = loaded.get(ci)
            if not isinstance(ch, Chapter):
                continue
            if not all_meta and Orchestrator._is_meta_chapter(ch):
                meta_indices.add(ci)
                continue
            ca = ch.meta.get("chapter_analysis")
            if not isinstance(ca, dict):
                continue
            for k in _STYLE_KEYS:
                v = ca.get(k)
                if isinstance(v, str) and v.strip():
                    chapter_values[k].append(v.strip())
        return chapter_values, meta_indices

    @staticmethod

    def _style_evidence_digest(
        chapter_values: dict[str, list[str]],
        sampling: dict[str, str],
        meta_indices: set[int],
    ) -> str:
        """风格证据 digest = hash(逐章 6 键 + 抽样 6 键 + meta 排除集)。

        证据不变 → 同值；任一变化（含 meta 排除集）→ 异值（触发重投）。
        """
        payload = {
            "cv": {k: chapter_values.get(k, []) for k in _STYLE_KEYS},
            "sp": {k: sampling.get(k, "") for k in _STYLE_KEYS},
            "meta": sorted(meta_indices),
        }
        return hashlib.sha256(
            json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()

    @staticmethod

    def _reduce_chapter_evidence(loaded: dict, chapters: list) -> dict:
        """纯 Python 归并逐章证据（零 LLM）：角色/术语按 source 归一去重，风格偏差聚合。

        遍历 manifest 章序的 ``meta["chapter_analysis"]``；同名角色/术语合并：
        ``first_chapter`` 取最早出现章序，note 冲突时优先非空且较长者，gender 非空优先。
        无任何证据时返回空结构（不崩）。返回
        ``{"characters": [...], "terms": [...], "style_notes": [...]}``。
        """
        characters: dict[str, dict] = {}
        terms: dict[str, dict] = {}
        style_notes: list[str] = []
        seen_notes: set[str] = set()

        def _norm(value: Any) -> str:
            """把模型字段规整为文本；非标量值回退空串。"""
            if isinstance(value, str):
                return value.strip()
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return str(value)
            return ""

        for i, c in enumerate(chapters):
            ci = c.get("index", i)
            ch = loaded.get(ci)
            if ch is None:
                continue
            ca = ch.meta.get("chapter_analysis")
            if not isinstance(ca, dict):
                continue
            for item in ca.get("characters", []) or []:
                if not isinstance(item, dict):
                    continue
                source = _norm(item.get("source"))
                if not source:
                    continue
                entry = characters.get(source)
                if entry is None:
                    characters[source] = dict(item)
                    characters[source]["source"] = source
                    characters[source]["first_chapter"] = ci
                    continue
                # 同名合并：first_chapter 取最早出现章序。
                entry["first_chapter"] = min(entry.get("first_chapter", ci), ci)
                # note 冲突：优先非空且较长者。
                cur_note = _norm(entry.get("note"))
                new_note = _norm(item.get("note"))
                if new_note and (not cur_note or len(new_note) > len(cur_note)):
                    entry["note"] = new_note
                # gender：非空优先。
                if not _norm(entry.get("gender")) and _norm(item.get("gender")):
                    entry["gender"] = _norm(item.get("gender"))
            for item in ca.get("terms", []) or []:
                if not isinstance(item, dict):
                    continue
                source = _norm(item.get("source"))
                if not source:
                    continue
                entry = terms.get(source)
                if entry is None:
                    terms[source] = dict(item)
                    terms[source]["source"] = source
                    terms[source]["first_chapter"] = ci
                    continue
                entry["first_chapter"] = min(entry.get("first_chapter", ci), ci)
                cur_note = _norm(entry.get("note"))
                new_note = _norm(item.get("note"))
                if new_note and (not cur_note or len(new_note) > len(cur_note)):
                    entry["note"] = new_note
            note = _norm(ca.get("style_note"))
            if note and note not in seen_notes:
                seen_notes.add(note)
                style_notes.append(note)
        return {
            "characters": list(characters.values()),
            "terms": list(terms.values()),
            "style_notes": style_notes,
        }

    # ── 章节标题 / 目录项翻译（书名保持原文）──────────────────────────────
