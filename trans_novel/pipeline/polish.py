"""章节级 polish（mutation stage）领域服务。

polish 是唯一写回正文的阶段：委托 Polisher（等长契约）同拓扑改写指定章
target，段级解耦（非 full 且存在未润色段时只补跑这些段），每次运行前后把
整章快照写入 polishes/ 目录（before 快照即回滚源）。

由 CLI ``polish`` 命令直接构造与调用，不经 Orchestrator（v0.4 add-on 迁移，
B2；Orchestrator.run_polish 已标 DEPRECATED，待 unify 任务清理）。
"""

from __future__ import annotations

from ..agents.polisher import POLISH_MODES
from ..glossary.store import GlossaryStore
from ..llm.usage import usage_delta
from ..nlp.digest import RENDER_VERSION, nlp_digest_for_v2
from ..nlp.refine import strip_inline_ner
from .polish_run import PolishOutcome, PolishRunStore
from .preparation import PreparationService, ProgressFn
from .runstore import STATUS_DONE, content_digest
from .runtime import PipelineRuntime


class PolishService:
    """章节级 polish（mutation stage）领域服务。"""

    def __init__(self, runtime: PipelineRuntime):
        self._runtime = runtime
        self._preparation = PreparationService(runtime)
        # PipelineRuntime 是唯一 Agent 持有者；run_dir 是单次调用期间的调试
        # 输出位置，调用前设置即可，不另建 Polisher。
        self.polisher = self._runtime.polisher

    def _check_translation_fresh(self, chapter_obj) -> None:
        """polish 前校驗（R3）：重算 v2 戳記，任已譯段 ``meta.nlp_digest`` 不符 →
        翻譯過期，拋錯指引先重譯（拒絕靜默潤舊譯）。"""
        text_segs = chapter_obj.text_segments
        pairs = [(s.source, s.annotated_or_empty()) for s in text_segs]
        n = max(0, int(self._runtime.config.pipeline.rolling_context_segments))
        for pos, seg in enumerate(text_segs):
            if not (seg.target and seg.target.strip()):
                continue
            fresh = nlp_digest_for_v2(pairs, pos, n, RENDER_VERSION)
            if seg.meta.get("nlp_digest") != fresh:
                raise ValueError(
                    f"章節 {chapter_obj.index} 第 {seg.index} 段翻譯已過期（source/標注已變），"
                    "請先重譯該章再潤色。"
                )

    def run(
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
                manifest.get("source_lang") or self._runtime.config.source_lang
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
            self._check_translation_fresh(chapter_obj)
            analysis = store.load_analysis() or {}
            style = self._runtime.analyzer.style_brief(analysis)
            terms = GlossaryStore.load_active_readonly(store.glossary_path)
            if self._runtime.config.pipeline.glossary_scope == "chapter":
                src_text = "\n".join(s.eff for s in chapter_obj.text_segments)
                hit = {t.source for t in GlossaryStore.terms_in(terms, src_text)}
                term_snapshot = [t for t in terms if t.source in hit]
            else:
                term_snapshot = terms

            if mode not in POLISH_MODES:
                raise ValueError(f"未知润色模式：{mode}（可选 {' / '.join(POLISH_MODES)}）")

            text_segs = chapter_obj.text_segments
            unpolished = chapter_obj.unpolished_segments
            use_subset = (not full) and bool(unpolished)
            sub_segs = unpolished if use_subset else text_segs
            targets = [s.target or "" for s in sub_segs]
            sources = [s.eff for s in sub_segs]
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
                    characters=analysis.get("characters") or None,
                    speakers=[(s.meta or {}).get("speaker") for s in sub_segs],
                    statuses=[(s.meta or {}).get("status") for s in sub_segs],
                )
                # F2 洩漏網：源文（eff）含 <X-NER> 標注，譯文必須純淨（R4）。
                polished = [strip_inline_ner(t) for t in polished]
                for segment, new_target in zip(sub_segs, polished):
                    # 字形純化（10-29-llm-zh-glyph-purity）：潤色結果寫回前統一過閘。
                    segment.target = self._runtime.purify_target_text(new_target)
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


__all__ = ["PolishService"]
