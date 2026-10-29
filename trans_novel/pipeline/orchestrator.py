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

from collections.abc import Callable
from typing import Any

from trans_novel.agents.review_loop import (
    ReviewConflictArbiter,  # noqa: F401  # 测试 patch 目标：orchestrator.ReviewConflictArbiter
)
from trans_novel.ingest.segmenter import load_document  # noqa: F401  # 測試 patch 目標
from trans_novel.llm.factory import build_client

from ..config import Config
from .annotations import AnnotationService
from .editor_notes_run import EditorNotesService
from .finalization import AssemblyService, ReportService
from .preparation import PreparationService
from .review_workflow import ReviewService
from .runstore import RunStore
from .runtime import LLMClient, PipelineRuntime, _record_pipeline_metrics, _record_run_metrics
from .translation import TranslationService

ProgressFn = Callable[[int, int, str], None]


class Orchestrator:
    """编排 façade：装配运行时与服务，只保留步骤路由和锁作用域控制。"""

    # 可选步骤 / 连续全流程
    ALL_STEPS = ("translate", "notes", "review", "report", "assemble")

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
        self._editor_notes = EditorNotesService(self._runtime)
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
                self._preparation.run_nlp_annotate(store, store.load_chapters(), source_lang, progress)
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
        polish_force: bool = False,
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
                polish_force=polish_force,
            )
            self._runtime.capture_metrics_state(store)
            return result

    def _run_locked(
        self,
        store: RunStore,
        *,
        only_chapter: int | None,
        progress: ProgressFn | None,
        polish_force: bool = False,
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
        self._translation.dict_state_fn = self._preparation.resolve_ner_dict_state
        self._translation.digest_fn = lambda ch: self._translation.nlp_digest_map(store, ch)
        return self._translation.run(
            store,
            book_synopsis=book_synopsis,
            only_chapter=only_chapter,
            progress=progress,
            polish_force=polish_force,
        )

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
                self._review.run_backtranslate_sample(store, outcome.issues, backtranslate_sample)
            if consistency_qa:
                self._review.run_consistency_qa(store)
            self._runtime.capture_metrics_state(store)
        return {
            "store": store,
            "review_issues": outcome.issues,
            "review_changes": outcome.changes,
            "review_result": outcome.result,
            "review_dir": outcome.run_dir,
            # 註記層與 review 解耦（10-29 主上定案）：review 指令不再順帶產生註記，
            # 鍵保留為 None 以維持回傳形狀穩定。
            "editor_notes": None,
        }

    @_record_run_metrics("editor_notes", ["editor_notes"], invocation_fields=("chapter",))
    def run_editor_notes(
        self,
        input_path: str,
        *,
        chapter: int | None = None,
        progress: ProgressFn | None = None,
        clear: bool = False,
        assume_yes: bool = False,
    ) -> dict[str, Any]:
        """獨立 `editor-notes` 命令入口：只產生/重跑編者註記層，不動正文。

        與主流程 hook 共用 `EditorNotesService`（單一 SSOT）。`chapter` 非 None
        時只處理該章（單章迭代）；總閘關閉時回 `summary.enabled=False`。
        """
        store = self._runtime.measure_stage_call(
            "prepare",
            self._preparation.locate_existing,
            input_path,
            progress=progress,
        )
        with store.lock():
            self._preparation.activate(store)
            summary = self._editor_notes.run(
                store, chapters=chapter, progress=progress,
                clear=clear, assume_yes=assume_yes,
            )
            self._runtime.flush_usage(store, scope="editor_notes")
            self._runtime.capture_metrics_state(store)
        return {"store": store, "summary": summary}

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
            "editor_notes": None,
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
        polish_force: bool = False,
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
                "editor_notes": reviewed["editor_notes"],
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
            store = self.run(input_path, progress=progress, polish_force=polish_force)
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
        notes_summary: dict[str, Any] | None = None
        # 編者註記層 step（10-29 hardening）：只依賴定稿譯文，故排在 review **之前**
        # （2026-10-29 主上定案：notes 不需要等 review）。總閘關閉 → 零 LLM no-op。
        if "notes" in steps:
            notes_summary = self._editor_notes.run_if_enabled(store, progress=progress)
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
                    qa_issues = self._review.run_consistency_qa(store)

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

        # 編者註記層在 review 之前就跑完（見上方 notes step），此處不再隱式觸發。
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
            "editor_notes": notes_summary,
        }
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
        polish_force: bool = False,
    ) -> dict[str, Any]:
        """翻译 → 编者注记 → 最终审校 → 一致性 QA → 报告 → 回填，返回结果汇总。"""
        steps = {"translate", "report", "assemble"}
        # 註記只依賴定稿譯文（translate＋polish），不依賴 review → 排在 review 之前執行。
        if self.config.editor_notes:
            steps.add("notes")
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
            polish_force=polish_force,
        )

    @_record_run_metrics("understand", ["understand"])
    def run_understanding(
        self,
        input_path: str,
        chapters: list[int] | None = None,
        progress: ProgressFn | None = None,
        extract: bool = True,
        dialog: bool = True,
        reduce: bool = True,
    ) -> RunStore:
        """独立可续跑的 understand 命令：跑完整 UnderstandingService.build()。

        含 migrate/finalize/glossary 同步（非半截）。取 run lock，
        默认对 ``empty_confirmed`` 章重试（``retry_empty_confirmed=True``，主上定案）。
        ``chapters`` 限定时只对该范围做 recovery epoch；未选章 0 请求。
        ``extract``/``dialog``/``reduce`` 控制三步开关（默认全开）。
        """
        from .understanding import UnderstandingRunOptions

        store = self._runtime.measure_stage_call(
            "prepare",
            self._preparation.prepare,
            input_path,
            progress=progress,
        )
        with store.lock():
            self._preparation.activate(store)
            options = UnderstandingRunOptions(
                chapter_indices=chapters,
                retry_empty_confirmed=True,
                run_extract=extract,
                run_dialog=dialog,
                run_reduce=reduce,
            )
            self._runtime.measure_stage_call(
                "understand",
                self._preparation.ensure_understanding,
                store,
                progress=progress,
                options=options,
            )
            self._runtime.flush_usage(store, scope="understand")
            self._runtime.capture_metrics_state(store)
        return store
