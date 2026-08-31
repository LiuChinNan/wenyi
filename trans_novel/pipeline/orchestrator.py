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

import logging
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from trans_novel.agents.review_loop import (
    ReviewConflictArbiter,  # noqa: F401  # 测试 patch 目标：orchestrator.ReviewConflictArbiter
)
from trans_novel.ingest.models import Chapter
from trans_novel.ingest.segmenter import (  # noqa: F401  # load_document 為測試 patch 目標
    batch_segments,
    load_document,
)
from trans_novel.llm.factory import build_client

from ..config import Config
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
    ner_entities_from_csv,
    nlp_digest_for,
    read_ner_candidates_csv,
    resolve_dict_state,
    reviewed_surfaces,
    reviewed_surfaces_from_csv,
    split_lexical_evidence,
)
from .annotations import AnnotationService
from .finalization import AssemblyService, ReportService
from .preparation import PreparationService
from .review_workflow import ReviewService
from .runstore import RunStore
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


def _resume_batches(
    segments,
    max_chars: int,
    retainable: Callable[[Any], bool] | None = None,
) -> list[list]:
    """按字符预算分批后，再沿“已完成/待翻译”边界切开。

    用户调整批次预算时，新的批次可能同时包含已有译文和空译文。若直接重跑
    该混合批次会覆盖已确认内容；按完成状态分组可只补译缺失段。

    ``retainable`` 可选（T04 REDESIGN）：nlp_digest 机制下「完成」=
    target 非空 **且** 戳记匹配（digest_map 重算 == 存储值）；缺省 =
    仅 target 非空（既有行为，向后兼容）。
    """
    batches: list[list] = []
    for raw_batch in batch_segments(segments, max_chars):
        current: list = []
        current_done: bool | None = None
        for segment in raw_batch:
            done = (
                retainable(segment)
                if retainable is not None
                else bool(segment.target and segment.target.strip())
            )
            if current and done != current_done:
                batches.append(current)
                current = []
            current.append(segment)
            current_done = done
        if current:
            batches.append(current)
    return batches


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
        # 全书理解（逐章证据 + 圣经归并）默认走 UnderstandingService（B3 迁移），
        # 由 PreparationService 自行装配；此处不再注入 legacy lambda。
        # Agent 统一由 PipelineRuntime 持有（单一来源），Orchestrator 不再自建。
        self.extractor = self._runtime.extractor
        self.synopsizer = self._runtime.synopsizer
        self.annotation_aligner = self._runtime.annotation_aligner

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
        # nlp_digest 戳记函数经服务属性注入（保持 run() 调用形状与编排契约一致）。
        self._translation.digest_fn = lambda ch: self._nlp_digest_map(store, ch)
        return self._translation.run(
            store,
            book_synopsis=book_synopsis,
            only_chapter=only_chapter,
            progress=progress,
        )

    # DEPRECATED: review 现经 ReviewService.review_chapter 执行；本方法保留至 unify 任务清理。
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

        快路径：locate_existing 定位既有状态 → 书级锁内委托 ReviewService
        会话（Review→临时 Fix→盲复审循环）。``chapter`` 非 None 时工作项限
        该章（证据索引仍为全书）；backtranslate_sample / consistency_qa 控制
        回译抽检与跨章一致性收尾扫描（缺省读 config.pipeline）。
        """
        if backtranslate_sample is None:
            backtranslate_sample = self.config.pipeline.backtranslate_sample
        if consistency_qa is None:
            consistency_qa = self.config.pipeline.consistency_qa
        store = self._preparation.locate_existing(input_path, progress=progress)
        with store.lock():
            self._preparation.activate(store)
            terms = self._review.session_terms(store)
            session_kwargs: dict[str, Any] = {"progress": progress}
            if chapter is not None:
                session_kwargs["chapter"] = chapter
            outcome = self._review.run_session(store, terms, **session_kwargs)
            if backtranslate_sample and outcome.issues:
                self._review.run_backtranslate_sample(store, outcome.issues, backtranslate_sample, progress)
            if consistency_qa:
                self._review.run_consistency_qa(store, outcome.issues, progress)
            self._runtime.capture_metrics_state(store)
        return {
            "store": store,
            "review_issues": outcome.issues,
            "review_changes": outcome.changes,
            "review_result": outcome.result,
            "review_dir": outcome.run_dir,
        }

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
        qa_issues: list[dict] = []
        report: dict[str, Any] | None = None
        with self._report.glossary_scope(store, "report" in steps or "qa" in steps) as glossary:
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

                if "qa" in steps:
                    if glossary is None:  # pragma: no cover - 由 needs 条件保证
                        raise RuntimeError("QA 需要术语库")
                    if progress:
                        progress(0, 0, "一致性 QA…")
                    qa_issues = self._review.run_consistency_qa(store, [], progress)

                self._runtime.flush_usage(store, scope="pipeline")
                if "report" in steps:
                    if glossary is None:  # pragma: no cover - 由 needs 条件保证
                        raise RuntimeError("报告生成需要术语库")
                    report = self._report.build_and_save(
                        store,
                        glossary,
                        progress=progress,
                    )
                    if "qa" in steps:
                        report["consistency_issues"] = qa_issues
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
            qa_issue_count=len(qa_issues),
        )
        result = {
            "store": store,
            "output": outputs[0] if outputs else None,
            "outputs": outputs,
            "report": report,
            "review_issues": review_issues,
            "review_changes": review_changes,
            "review_result": review_result,
            "review_dir": review_dir,
        }
        if "qa" in steps:
            result["qa_issues"] = qa_issues
        return result

    def run_all(
        self,
        input_path: str,
        *,
        progress: ProgressFn | None = None,
        out_format: str = "epub",
        out_path: str | None = None,
        do_qa: bool | None = None,
        pdf_engine: str = "weasyprint",
    ) -> dict[str, Any]:
        """翻译 → 最终审校 → 一致性 QA → 报告 → 回填，返回结果汇总。"""
        steps = {"translate", "report", "assemble"}
        if self.config.pipeline.review:
            steps.add("review")
        if do_qa if do_qa is not None else self.config.pipeline.consistency_qa:
            steps.add("qa")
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

    def _punctuation_enabled(self) -> bool:
        """判断当前目标语言是否应启用中文标点规范化。"""
        target = (self.config.target_lang or "").lower().replace("_", "-")
        return self.config.punctuation_normalize and (target == "zh" or target.startswith("zh-"))


    def _load_lexical_evidence(
        self,
        store: RunStore,
        chapter: int,
        *,
        chapter_obj: Chapter | None = None,
    ) -> Any | None:
        """加载指定章节的 NLP 词汇证据；缺文件/校驗不符返回 None。

        委託 ``RunStore.nlp_chapter_is_valid`` 進行 sidecar 校驗（單一 SSOT）；
        校驗通過時回傳 ``lexical_evidence``，否則返回 None 使 extractor 退化為不注入。

        T06：analyzer_id 併入 dict identity（同一 identity 貫穿 runner 與
        三 consumer）——dict 變 → aid 變 → sidecar 判無效重標註。

        **A2（2026-08-16 主上裁示 A）**：回傳前拆四組
        ``entities/nouns × reviewed/noreview``（``split_lexical_evidence``
        ——reviewed 判定 = csv reviewed surface 集合；consumer 讀取時比對，
        **不寫回 nlp.json**）。extractor 只吃 ``*_reviewed``；``*_noreview``
        退待辦（``lexicon --side new``，2026-08-17 主上裁示 C）。

        **08-18-csv-glossary-ner（机制 B）**：reviewed 實體源改由
        ``ner_candidates.csv`` 直接驅動（不经 lexical_evidence 候选池，避免
        analyzer 重跑導致 csv surface 失配的 staleness trap）。nouns 仍走
        lexical_evidence（csv 無名詞通道）。``ner_scope`` 控制聚合範圍
        （``all``=全书 / ``chapter``=仅本章）；chapter scope 下 reviewed
        surface 必須出現於章節源文，否則視為 stale 跳過 + warning。
        """
        _, _, _, dict_identity, _ = self._resolve_ner_dict_state(store)
        aid = analyzer_id_for(self.config.source_lang, self.config.nlp, dict_identity=dict_identity)
        if not store.nlp_chapter_is_valid(chapter, analyzer_id=aid, chapter_obj=chapter_obj):
            return None
        nlp_data = store.load_nlp_chapter(chapter)
        if not isinstance(nlp_data, dict):
            return None
        lexical_evidence = nlp_data.get("lexical_evidence")
        if not isinstance(lexical_evidence, dict):
            return None
        # manual dict 仍保留（apply-nlp / HanLP dict_tags 路徑用），本管線不再依賴它。
        _ = load_manual_dicts(os.path.join(store.run_dir, MANUAL_DICT_FILE))

        scope = self.config.pipeline.ner_scope
        csv_path = os.path.join(store.run_dir, "ner_candidates.csv")
        rows = read_ner_candidates_csv(csv_path)  # 缺文件 → []，實體空但名詞仍流

        entities = ner_entities_from_csv(rows, scope=scope, chapter=chapter)
        reviewed_set = reviewed_surfaces_from_csv(rows, scope=scope, chapter=chapter)

        # chapter scope：reviewed surface 必須出現於章節源文，否則 stale 跳過
        if scope == "chapter" and entities["entities_reviewed"]:
            chapter_text = self._chapter_source_text(chapter_obj, store, chapter)
            kept = []
            for ent in entities["entities_reviewed"]:
                if ent["surface"] in chapter_text:
                    kept.append(ent)
                else:
                    logging.getLogger(__name__).warning(
                        "ner_candidates.csv 實體 %r 不在第 %d 章源文，視為 stale 跳過（不注入 extractor prompt）",
                        ent["surface"],
                        chapter,
                    )
            entities["entities_reviewed"] = kept

        nouns = split_lexical_evidence(lexical_evidence, reviewed_set)
        return {
            "entities_reviewed": entities["entities_reviewed"],
            "entities_noreview": entities["entities_noreview"],
            "nouns_reviewed": nouns["nouns_reviewed"],
            "nouns_noreview": nouns["nouns_noreview"],
        }

    @staticmethod
    def _chapter_source_text(
        chapter_obj: Chapter | None,
        store: RunStore,
        chapter: int,
    ) -> str:
        """章節源文拼接（chapter scope stale 校驗用）。

        ``chapter_obj`` 優先；為 None 時從 store 載入（``_load_lexical_evidence``
        呼叫方多已傳入，避免重複 IO）。
        """
        if chapter_obj is None:
            try:
                chapter_obj = store.load_chapter(chapter)
            except (OSError, KeyError, TypeError, ValueError):
                return ""
        if not isinstance(chapter_obj, Chapter):
            return ""
        return "\n".join(s.source for s in chapter_obj.segments)


    def _sample_text(doc, *, labeled: bool = True) -> str:
        """取风格分析样章。

        - labeled=True（风格分析）：多点采样（开头/中部/结尾各一段，带中文标注），
          让分析覆盖全书风格全貌；优先用内联标注后的 ``source_annotated``（F2 意图），
          回退原始 ``source``，保留实体标注供风格分析参考。
        - labeled=False（语言检测）：必须基于纯 ``source``，禁止混入 ``<X-NER>`` /
          ``<PERSON:...>`` 等标注标签（否则语言检测契约被违背），故只取 ``s.source``。
        """
        if labeled:
            # F2：样章优先用内联标注后的 source_annotated，回退原始 source。
            texts = [
                "\n".join(s.source_annotated or s.source for s in ch.text_segments)
                for ch in doc.chapters
            ]
        else:
            # 语言检测用纯源文，不能混入中文标注标签。
            texts = ["\n".join(s.source for s in ch.text_segments) for ch in doc.chapters]
        texts = [t for t in texts if len(t) > 200]
        if not texts:  # 兜底：全书都是短章
            if labeled:
                joined = "\n".join(
                    s.source_annotated or s.source
                    for ch in doc.chapters[:2]
                    for s in ch.text_segments
                )
            else:
                joined = "\n".join(s.source for ch in doc.chapters[:2] for s in ch.text_segments)
            return joined[:6000]
        if not labeled:
            return texts[0][:6000]
        picks = [
            (0, "开头样章"),
            (len(texts) // 2, "中部样章"),
            (len(texts) - 1, "结尾样章"),
        ]
        parts: list[str] = []
        seen: set[int] = set()
        for idx, tag in picks:
            if idx in seen:  # 短书（1-2 章）去重，不重复取同一章
                continue
            seen.add(idx)
            t = texts[idx]
            chunk = t[-2800:] if tag == "结尾样章" else t[:2800]
            parts.append(f"【{tag}】\n{chunk}")
        return "\n\n".join(parts)


