"""翻译服务：批次续跑、章/批翻译、润色、滚动上下文、术语快照与抽取、标题翻译。

服务接收已经生成的全书概览，在调用方持有书级锁时执行正文翻译。保持章内及跨章串行，
不增加并行化。每批精确顺序：

    翻译 → 批次译文落盘 → 注释定位并落盘 → 更新上下文 → batch 事件
    → 术语抽取/checkpoint → 更新历史索引 → 下一批

章末仍执行剩余标点规范化、全章术语兜底，并用 save_chapter_with_status
原子发布正文和 done。已有译文但缺失 glossary checkpoint 时只补抽术语，不重新翻译
或覆盖译文。
"""

from __future__ import annotations

import os
import random
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from ..agents.analyzer import render_character_rich_brief
from ..agents.char_index import char_keys, normalize_text, select_chapter_characters
from ..agents.polisher import PolisherError
from ..glossary.extractor import TranslatedSegmentEvidence
from ..glossary.lookup_names_ja import (
    MAX_LOOKUP_REQUESTS_PER_RUN,
    load_lookup_cache,
    lookup_ja_reading,
    merge_lookup_cache,
    write_lookup_cache,
)
from ..glossary.store import GlossaryStore
from ..ingest.epub_reader import strip_ruby_markers
from ..ingest.models import Chapter, Segment
from ..ingest.segmenter import batch_segments
from ..llm.budget import (
    _PROMPT_CHARS_PER_TOKEN as _PROMPT_CHARS_PER_TOKEN,  # noqa: F401 re-export（测试导入路径）
)
from ..llm.budget import (
    CLAMP_FLOOR,
    input_budget_for,
    probe_server_window,
    split_batch_by_budget,
)
from ..llm.budget import (
    estimate_prompt_tokens as estimate_prompt_tokens,  # noqa: F401 re-export（测试导入路径）
)
from ..llm.errors import EmptyContentError
from ..postprocess.punct import (
    count_missing_dialogue_quotes,
    logical_group_spans,
    normalize_zh_segments,
    restore_missing_dialogue_quotes,
)
from ..regional.render import render_terms
from .context import RollingContext
from .docx_styles import DocxStyleService
from .runstore import STATUS_DONE, RunStore

if TYPE_CHECKING:
    from .annotations import AnnotationService
    from .runtime import PipelineRuntime

ProgressFn = Callable[[int, int, str], None]


def _resume_batches(segments, max_chars: int, retainable=None) -> list[list]:
    """按字符预算分批后，再沿“已完成/待翻译”边界切开。

    用户调整批次预算时，新的批次可能同时包含已有译文和空译文。若直接重跑
    该混合批次会覆盖已确认内容；按完成状态分组可只补译缺失段。

    ``retainable`` 可选（T04 REDESIGN）：传入时「完成」判定改为
    ``retainable(segment)``（nlp_digest 戳记匹配），否则沿用 target 非空。
    """
    batches: list[list] = []
    for raw_batch in batch_segments(segments, max_chars):
        current: list = []
        current_done: bool | None = None
        for segment in raw_batch:
            done = (
                bool(retainable(segment))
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


def _is_source_echo(source: str, target: str) -> bool:
    """判定模型把源文原样照抄为译文（简体 echo）。

    满足条件：去空白后 source == target，且 source 的中文字符数 > 6。
    调用处需另行判断 ``segment.kind == "text"``（heading/meta/目录类段
    target==source 属合法，不套守衛）。
    """
    src = (source or "").strip()
    tgt = (target or "").strip()
    if not src or src != tgt:
        return False
    cjk = sum(1 for ch in src if "\u4e00" <= ch <= "\u9fff")
    return cjk > 6


def _chapter_mentioned_characters(
    characters: list[dict] | None,
    text_segs: list[Segment],
) -> list[dict]:
    """R2 章級角色提及 grep（10-22-batch-grep-prefix OQ1）。

    匹配鍵 = ``char_keys(c, include_target=False)``（source + aliases，NFKC 正規化，
    不含 target）。任一鍵命中章文本（本章 source 拼接）即入選；本章零提及 → 空列表。
    集合在章首計算一次、章內各批一致 → 角色區塊跨批 byte 穩定，護前綴快取。
    匹配複用 ``char_index.char_keys`` / ``normalize_text``（SSOT）。
    """
    if not characters:
        return []
    ch_text = normalize_text("\n".join(s.eff for s in text_segs))
    mentioned: list[dict] = []
    for c in characters:
        if not isinstance(c, dict):
            continue
        keys = char_keys(c, include_target=False)
        if any(key and key in ch_text for key in keys):
            mentioned.append(c)
    return mentioned


# R3（2026-10-23）：prompt 字符→token 保守换算比与折半切分已抽至
# ``trans_novel.llm.budget``（三站共用）；此处 re-export 保既有测试导入路径。
# （原体注释见 budget.py；_split_title_batch 留薄壳保"标题批"文案字节断言。）


def _split_title_batch(
    batch: list[dict[str, object]],
    render_batch: Callable[[list[dict[str, object]]], tuple[str, str]],
    budget_tokens: int,
) -> list[list[dict[str, object]]]:
    """R3 标题批薄壳：委托共享折半（``item_label="标题批"`` 保 fail-loud 文案）。"""
    return split_batch_by_budget(batch, render_batch, budget_tokens, item_label="标题批")


def _titles_batch_digests(
    batch_items: list[dict[str, object]],
    digests_by_entry_id: dict[str, str],
    chapter_digests: dict[int, str],
) -> str:
    """R5：标题批【相邻章摘要】块内容生成（2026-10-23 title-batch-glossary-overflow）。

    摘要与待译标题按位置一一对应（模板声明）：TOC entry 项经 ``digests_by_entry_id``
    （manifest 章的 toc_entry_id → 章 meta 的 source_digest 反查）；spine 回退章项按
    ``chapter_digests`` 的章 index 取摘要；无对应章（扉页/版权项）→ 空摘要（空行，
    保持位置对齐）。摘要是 LLM 产物，依「LLM 输出保护」原则原样传入、不设长度上限。
    批内摘要全空 → 返回空串（与既有 setdefault 行为字节相容）。
    """
    digests: list[str] = []
    for item in batch_items:
        record = item["record"]
        entry_id = record.get("entry_id")
        if isinstance(entry_id, str):
            digests.append(digests_by_entry_id.get(entry_id, ""))
        else:
            index = record.get("index")
            if isinstance(index, int):
                digests.append(chapter_digests.get(index, ""))
            else:
                digests.append("")
    if any(digests):
        return "\n".join(digests)
    return ""


def _titles_batch_characters(
    characters: list[dict] | None,
    titles_text: str,
) -> list[dict]:
    """R4：标题批级角色提及 grep（2026-10-23 title-batch-glossary-overflow）。

    匹配键 = ``char_keys(c, include_target=False)``（source + aliases，NFKC 正规化，
    不含 target——与 10-22-batch-grep-prefix OQ1 同口径，不复用不另写 matcher）。
    匹配文本 = 该批 titles 换行拼接（标题批不是滚动正文，无跨批前缀缓存收益，
    取批级最小上下文）。零提及 → 空列表（prompt 新块自动省略，结构同现状）。
    """
    if not characters:
        return []
    text = normalize_text(titles_text)
    mentioned: list[dict] = []
    for c in characters:
        if not isinstance(c, dict):
            continue
        keys = char_keys(c, include_target=False)
        if any(key and key in text for key in keys):
            mentioned.append(c)
    return mentioned


class TranslationService:
    """正文翻译、术语抽取与标题/目录翻译的领域服务。"""

    def __init__(self, runtime: PipelineRuntime, annotations: AnnotationService):
        self._runtime = runtime
        self._annotations = annotations
        self._docx_styles = DocxStyleService(runtime)
        # nlp_digest 戳记函数（T04 REDESIGN）：由编排器在锁内注入；
        # None = 不做戳记校验（既有行为）。
        self.digest_fn: Callable[[Chapter], dict[int, str] | None] | None = None
        # NLP dict state 解析函数：由编排器注入（PreparationService.resolve_ner_dict_state）
        self.dict_state_fn: Callable[[RunStore], tuple] | None = None

    def _probe_server_window(self, store: RunStore) -> int | None:
        """R3 薄壳：委托共享 ``llm.budget.probe_server_window``。

        服务级实例缓存已删除（三调用方同享 budget 模块级 1-slot 缓存，
        design §1）。语义不变：无 base_url → None；探测失败 → 事件 + raise。
        """
        return probe_server_window(store, self._runtime.client)

    def nlp_digest_map(self, store: RunStore, chapter: Chapter) -> dict[int, str] | None:
        """计算一章的 per-segment 翻译输入戳记（segment.index → nlp_digest）。

        v2（R2）：基于 ``source + source_annotated``（经 ``Segment.eff`` /
        ``annotated_or_empty``），不依赖 sidecar / dict_state_fn。旧 tok/pos/ner
        戳记（``nlp_digest_for``）标 LEGACY。
        """
        from ..nlp.digest import RENDER_VERSION, nlp_digest_for_v2

        text_segs = chapter.text_segments
        pairs = [(s.source, s.annotated_or_empty()) for s in text_segs]
        n = max(0, int(self._runtime.config.pipeline.rolling_context_segments))
        digest_map: dict[int, str] = {}
        for pos, seg in enumerate(text_segs):
            digest_map[seg.index] = nlp_digest_for_v2(pairs, pos, n, RENDER_VERSION)
        return digest_map

    def run(
        self,
        store: RunStore,
        *,
        book_synopsis: str,
        only_chapter: int | None = None,
        progress: ProgressFn | None = None,
        digest_fn: Callable[[Chapter], dict[int, str] | None] | None = None,
        polish_force: bool = False,
    ) -> RunStore:
        """恢复语言和上下文，依次翻译章节并持续保存用量与进度。

        语言恢复、only_chapter 校验与全书概览生成由调用方（编排器）完成，
        本方法在书级锁内只执行正文翻译与标题翻译。
        """
        digest_fn = digest_fn if digest_fn is not None else self.digest_fn
        manifest = store.load_manifest()
        glossary = GlossaryStore(store.glossary_path)
        context = RollingContext.from_dict(
            store.load_context() or {},
            min_recent_keep=max(40, self._runtime.config.pipeline.rolling_context_segments),
        )
        analysis = store.load_analysis() or {}
        style = self._runtime.analyzer.style_brief(analysis)
        # 角色語用檔案（pragmatics）：從 analysis.json characters 提取，供翻譯批注入語用鎖。
        characters = analysis.get("characters") or []

        if only_chapter is not None:
            targets = [only_chapter]
            progress_chapters = targets
        else:
            targets = store.pending_chapters()
            progress_chapters = [chapter["index"] for chapter in manifest.get("chapters", [])]

        total, done = self.progress_counts(store, progress_chapters, self.digest_fn)
        # 全書重潤（--polish-force，PRD R2/R3）：潤色發生前把 run scope 內的
        # 段級 polished 旗標清零並原子落盤，之後既有章末遍 / 狀態重入自然全選。
        # 閘在有效 polish 上：CLI 已 fail fast，此處再守一次，避免 polish 關閉時
        # 把已潤色旗標清掉卻沒有任何潤色遍接手（狀態退化為永久 False）。
        if polish_force and self._runtime.config.pipeline.polish:
            self.force_polish_reset(store, only_chapter)
        translation_history, source_corpus = self.load_translation_inputs(store)
        annotation_context_registry = store.load_annotation_contexts()
        # term-target picker（F1）：加載/補全書級 name_lookup_cache（JA 源語言），
        # 供逐批術語抽取的 $lookup_hits 注入與 picker 定稿。
        lookup_cache = self._ensure_lookup_cache(store, glossary)
        store.log_event(
            "translate_run_started",
            only_chapter=only_chapter,
            chapters=targets,
            total_segments=total,
            lookup_cache_entries=len(lookup_cache),
        )
        try:
            with self._runtime.metric_stage("translate"):
                for ci in targets:
                    done = self.translate_chapter(
                        ci,
                        store,
                        glossary,
                        context,
                        style,
                        book_synopsis,
                        translation_history=translation_history,
                        source_corpus=source_corpus,
                        annotation_context_registry=annotation_context_registry,
                        progress=progress,
                        done=done,
                        total=total,
                        digest_map=self.digest_fn(store.load_chapter(ci))
                        if self.digest_fn
                        else None,
                        characters=characters,
                        lookup_cache=lookup_cache,
                    )
                    store.save_context(context.to_dict())
                    self._runtime.flush_usage(store, scope="chapter")
                # 潤色狀態重入（與 dialog 的 meta.status 驅動 re-entry 同構，
                # understanding.py:727-731）：以上迴圈只走 pending_chapters，
                # 而章末潤色遍只活在 translate_chapter 內 —— 章一旦 done，
                # 它的 polished=False 段就再也沒有入口。此處以既有的段級
                # polished 旗標（ingest/models.py:33-35）為工作偵測補跑：
                # 已全潤色的書 0 次 LLM 呼叫，重跑冪等。
                if self._runtime.config.pipeline.polish and only_chapter is None:
                    self.repolish_unpolished_chapters(
                        store,
                        glossary,
                        style,
                        characters,
                        progress=progress,
                    )
                # 全书译完后翻译各章标题和目录项（书名保持原文，借术语表保持专名一致）
                if not store.pending_chapters():
                    self.translate_titles(store, glossary, progress=progress)
        finally:
            glossary.close()
            self._runtime.flush_usage(store, scope="translate")
        if progress and total:
            progress(total, total, "翻译完成")
        store.log_event("translate_run_finished", total_segments=total)
        return store

    def force_polish_reset(self, store: RunStore, only_chapter: int | None = None) -> tuple[int, int]:
        """把 run scope 內各章的段級 ``polished`` 清零並原子落盤（``--polish-force``）。

        範圍跟隨 run scope：``only_chapter`` 非 None 只清該章，否則清 manifest
        全部章。**只動旗標**——``target``/``source``/``index``/anchor/段拓撲/
        chapter meta/manifest 完成態一律不動，``polishes/`` before 快照因此仍是
        回滾源（PRD R2/R5）。零 LLM：清零後由章末潤色遍或狀態重入自然全選。

        回傳 ``(章數, 段數)``；無任何變更時不寫盤、不記事件（冪等）。
        """
        if only_chapter is not None:
            indices = [only_chapter]
        else:
            indices = [
                item["index"]
                for item in store.load_manifest().get("chapters", [])
                if isinstance(item.get("index"), int)
            ]
        chapters = 0
        segments = 0
        for ci in indices:
            chapter = store.load_chapter(ci)
            flipped = self.reset_polished_flags(chapter)
            if not flipped:
                continue
            store.save_chapter(chapter)
            chapters += 1
            segments += flipped
        if segments:
            store.log_event(
                "polish_force_reset",
                chapters=chapters,
                segments=segments,
                only_chapter=only_chapter,
            )
        return chapters, segments

    @staticmethod
    def reset_polished_flags(chapter: Chapter) -> int:
        """把章內含 ``target`` 的段 ``polished`` 設 False，回傳翻旗段數。

        只動旗標：譯文、原文、序號與段拓撲逐字不動。空 ``target`` 段本來就
        沒有可重潤的正文，保持原狀（PRD A1）。
        """
        flipped = 0
        for segment in chapter.text_segments:
            if not (segment.target or "").strip():
                continue
            if segment.polished is False:
                continue
            segment.polished = False
            flipped += 1
        return flipped

    def repolish_unpolished_chapters(
        self,
        store: RunStore,
        glossary: GlossaryStore,
        style: str,
        characters: list[dict] | None = None,
        *,
        progress: ProgressFn | None = None,
    ) -> None:
        """對已 done 但仍含 ``polished is False`` 段的章補跑潤色。

        工作偵測複用既有段級旗標（``ingest/models.py:33-35``）：``None`` 是遺留段、
        視為已潤色，只有明確 ``False`` 才送 LLM。已全潤色的書 0 次呼叫，重跑冪等。
        逐章沿用 ``run_chapter_polish_pass``（子批失敗記 ``polish_deferred`` 續跑）。
        """
        unpolished: list[tuple[int, Chapter]] = []
        for item in store.load_manifest().get("chapters", []):
            if item.get("status") != STATUS_DONE:
                continue
            chapter = store.load_chapter(item["index"])
            if chapter.unpolished_segments:
                unpolished.append((item["index"], chapter))
        if not unpolished:
            return
        store.log_event("polish_reentry_started", chapters=[ci for ci, _ in unpolished])
        for pos, (ci, chapter) in enumerate(unpolished):
            if progress:
                progress(pos, len(unpolished), f"补润色第 {ci} 章…")
            self.run_chapter_polish_pass(
                ci,
                store,
                chapter,
                chapter.text_segments,
                self.chapter_term_snapshot(glossary, chapter.text_segments),
                style,
                characters=characters,
            )
        store.log_event("polish_reentry_finished", chapters=len(unpolished))

    @staticmethod
    def load_translation_inputs(
        store: RunStore,
    ) -> tuple[dict[tuple[int, int], TranslatedSegmentEvidence], str]:
        """一次读取章节，重建历史译文索引并拼接完整源文。

        历史索引（``history``）与源文语料（``source_corpus``）保持 raw
        ``source``（R4 打包/续跑按 ``len(source)`` 冻结；语料供术语复现匹配，
        不用 ``eff`` 以免 ``<X-NER>`` 标签污染术语匹配）。
        """
        history: dict[tuple[int, int], TranslatedSegmentEvidence] = {}
        source_parts: list[str] = []
        manifest = store.load_manifest()
        chapter_indices = sorted(
            chapter["index"]
            for chapter in manifest.get("chapters", [])
            if isinstance(chapter.get("index"), int)
        )
        for chapter_index in chapter_indices:
            chapter = store.load_chapter(chapter_index)
            for segment_index, segment in enumerate(chapter.text_segments):
                source_parts.append(segment.source)
                target = (segment.target or "").strip()
                if not target:
                    continue
                history[(chapter_index, segment_index)] = TranslatedSegmentEvidence(
                    chapter=chapter_index,
                    segment=segment_index,
                    source=segment.source,
                    target=target,
                )
        return history, "\n".join(source_parts)

    @staticmethod
    def update_translation_history(
        history: dict[tuple[int, int], TranslatedSegmentEvidence],
        chapter: int,
        start_index: int,
        segments,
    ) -> None:
        """把一批最新原译文写入内存位置索引。"""
        for offset, segment in enumerate(segments):
            target = (segment.target or "").strip()
            if not target:
                continue
            segment_index = start_index + offset
            history[(chapter, segment_index)] = TranslatedSegmentEvidence(
                chapter=chapter,
                segment=segment_index,
                source=segment.source,
                target=target,
            )

    def progress_counts(
        self,
        store: RunStore,
        chapter_indices: list[int],
        digest_fn: Callable[[Chapter], dict[int, str] | None] | None = None,
    ) -> tuple[int, int]:
        """按全书批次检查点计算进度，续跑从已有译文数量开始显示。

        只有整批译文齐全时才计入 done；不完整批次会整体重跑，提前计入其中
        个别已有段会导致完成数重复累加。``digest_fn`` 提供时按 nlp_digest
        戳记判定可保留段（T04 REDESIGN）。
        """
        total = 0
        done = 0
        for ci in chapter_indices:
            chapter = store.load_chapter(ci)
            segments = chapter.text_segments
            total += len(segments)
            digest_map = digest_fn(chapter) if digest_fn else None

            def _retainable(seg: Segment) -> bool:
                has_target = bool(seg.target and seg.target.strip())
                if digest_map is None:
                    return has_target
                return has_target and seg.meta.get("nlp_digest") == digest_map.get(seg.index)

            for batch in _resume_batches(
                segments, self._runtime.config.segment.max_chars_per_batch, retainable=_retainable
            ):
                if all(_retainable(segment) for segment in batch):
                    done += len(batch)
        return total, done

    def _chapter_char_index(
        self,
        ci: int,
        store: RunStore,
        characters: list[dict] | None,
        text_segs: list[Segment],
        style: str,
    ) -> tuple[list[dict], str]:
        """章級角色索引 + 章 style 重渲染（09-06-translator-rich-dedup）。

        四信號併集過濾書級 characters（章文本 = 本章全部 ``source`` 拼接 +
        ``annotated_or_empty()`` 拼接，X-NER 表面形在 annotated 內）：
        空索引 → 回退書級全量 + ``chapter_char_index_empty_fallback`` 事件；
        count ≤ 3 → 直通書級全量 + ``chapter_char_index_small_passthrough`` 事件；
        書級 characters 非空但回退後仍空 → ``ValueError``（永不空契約 R1，
        顯式報錯不靜默空注；書級本無 characters 的書不受影響）。
        章 style 以 ``include_note=False`` 重渲染（角色行只留身份短行，note 去重）。
        回傳 ``(ch_index, chapter_style)``。
        """
        ch_index, _ = select_chapter_characters(store.log_event, ci, characters, text_segs)
        if ch_index:
            chapter_style = self._runtime.analyzer.style_brief(
                {**(store.load_analysis() or {}), "characters": ch_index},
                include_note=False,
            )
        else:
            chapter_style = style
        return ch_index, chapter_style

    def translate_chapter(
        self,
        ci: int,
        store: RunStore,
        glossary: GlossaryStore,
        context: RollingContext,
        style: str,
        book_synopsis: str = "",
        *,
        translation_history: dict[tuple[int, int], TranslatedSegmentEvidence],
        source_corpus: str,
        annotation_context_registry: dict[str, Any] | None,
        progress: ProgressFn | None = None,
        done: int = 0,
        total: int = 0,
        digest_map: dict[int, str] | None = None,
        characters: list[dict] | None = None,
        lookup_cache: dict[str, Any] | None = None,
    ) -> int:
        """翻译、润色和抽取单章并落盘，返回更新后的完成段数。"""
        chapter = store.load_chapter(ci)
        text_segs = chapter.text_segments
        if not text_segs:
            store.set_chapter_status(ci, STATUS_DONE)
            store.log_event("chapter_skipped", chapter=ci, reason="empty")
            return done
        chapter_digest = chapter.meta.get("source_digest", "")
        annotation_contexts = self._annotations.annotation_contexts_for_segments(
            text_segs,
            annotation_context_registry,
        )

        # 章級角色索引 + 章 style 重渲染（09-06-translator-rich-dedup）。
        ch_index, chapter_style = self._chapter_char_index(ci, store, characters, text_segs, style)

        # T04 REDESIGN：nlp_digest 戳记感知续跑。digest_map 有效时，仅「target
        # 非空 AND 戳记匹配」的段视为可保留，否则重译（含其后 N 句窗口）。
        def _retainable(seg: Segment) -> bool:
            has_target = bool(seg.target and seg.target.strip())
            if digest_map is None:
                return has_target
            return has_target and seg.meta.get("nlp_digest") == digest_map.get(seg.index)

        batches = _resume_batches(
            text_segs,
            self._runtime.config.segment.max_chars_per_batch,
            retainable=_retainable,
        )
        label = self.chapter_progress_label(chapter.title, ci)
        # prepare() 的最后一个标签通常是“解析文档…”。续跑首批可能先恢复术语，
        # 若不在章首刷新，整个模型请求期间都会错误地显示成仍在解析源文件。
        if progress:
            progress(done, total, label)
        glossary_checkpoints = store.completed_batch_glossary_keys(ci)
        # 章首读一次术语快照供后续真译注入 prompt。glossary_scope=chapter 时按本章
        # 源文裁剪。之后仅在「术语库可能已变」且「下一批真要翻译」时惰性刷新：
        # 正常 skip（译文与术语 checkpoint 都在）不抽、不刷；缺 checkpoint 的已译
        # 批仍补抽并标记 stale，保证中途续跑不漏抽取、又不在纯 skip 上白刷整表。
        term_snapshot = self.chapter_term_snapshot(glossary, text_segs)
        # R2（10-22）：章級角色提及 grep（source+別名 NFKC 命中章文本，不含 target）；
        # 章內各批共用同一集合（前綴跨批 byte 穩定）。
        chapter_characters = _chapter_mentioned_characters(characters, text_segs)
        term_snapshot_stale = False

        # 逐批串行：每批渲染最新上下文 → 处理 → 立即把译文并入上下文供下一批参照。
        # 不再并发，换取章内跨批的代词/术语/语气连贯。
        # 断点续跑（段/批级）：上次中断前已译完并落盘的批次，整批跳过、不重翻，只重建上下文。
        seg_base = 0  # 当前批首段的章内段号（issue 批内下标 → 章内段号）
        bt_samples: list[tuple[str, str]] = []  # 回译抽检样本（源文, 初译）
        for b in batches:
            batch_start = seg_base
            glossary_key = store.batch_glossary_key(batch_start, len(b))
            existing_targets = [s.target for s in b if s.target and s.target.strip()]
            if digest_map is None and len(existing_targets) == len(b):
                skip = True
            elif digest_map is not None and all(_retainable(s) for s in b):
                skip = True
            else:
                skip = False
            if skip:
                # 该批上次已在原位、原上下文中译完 → 复用，重建滚动上下文后跳过
                self._annotations.align_annotations_after_batch(
                    ci,
                    chapter,
                    batch_start,
                    len(b),
                    store,
                )
                self._docx_styles.align_styles_after_batch(
                    ci,
                    chapter,
                    batch_start,
                    len(b),
                    store,
                )
                context.add_targets([s.target or "" for s in b])
                self.sync_context_chapter_prefix(
                    context,
                    text_segs,
                    batch_start + len(b),
                )
                if glossary_key in glossary_checkpoints:
                    summary = {
                        "inserted": 0,
                        "conflict": 0,
                        "unchanged": 0,
                        "updated": 0,
                        "skipped": 1,
                    }
                else:
                    # 译文在、术语 checkpoint 不在（旧状态/中断在抽取前）：补抽入库。
                    summary = self.extract_batch_glossary(
                        glossary,
                        store,
                        ci,
                        batch_start,
                        b,
                        translation_history,
                        source_corpus,
                        lookup_cache=lookup_cache,
                    )
                    glossary_checkpoints.add(glossary_key)
                    term_snapshot_stale = True
                store.log_event(
                    "batch_skipped",
                    chapter=ci,
                    start_index=batch_start,
                    count=len(b),
                    reason="already_translated",
                    glossary_extraction=summary,
                    segments=[
                        {"index": seg_base + i, "source": s.source, "target": s.target}
                        for i, s in enumerate(b)
                    ],
                )
                seg_base += len(b)
                if progress:
                    progress(done, total, label)
                continue

            if term_snapshot_stale:
                term_snapshot = self.chapter_term_snapshot(glossary, text_segs)
                term_snapshot_stale = False

            ctx_text = context.render(self._runtime.config.pipeline.rolling_context_segments)
            # 角色語音鎖：逐段說話人/狀態取自 segment.meta（dialog 預填產物）。
            batch_speakers = [s.meta.get("speaker") for s in b]
            batch_statuses = [s.meta.get("status") for s in b]
            targets = self.process_batch(
                b,
                term_snapshot,
                ctx_text,
                chapter_style,
                book_synopsis,
                chapter_digest,
                annotation_contexts=annotation_contexts[batch_start : batch_start + len(b)],
                characters=chapter_characters,
                speakers=batch_speakers,
                statuses=batch_statuses,
                store=store,
                ci=ci,
            )
            # 回译抽检抽样（rate>0 时按概率入样；章末统一回译比对）。
            rate = self._runtime.config.pipeline.backtranslate_sample
            if rate > 0:
                for s, t in zip(b, targets):
                    if random.random() < rate:
                        bt_samples.append((s.source, t or ""))
            # 簡體 echo 守衛（10-22-translate-echo-guard）：kind==text 段模型把源文照抄
            # 成 target → 判定 echo 失敗，不寫入，走既有單段重試通道重試一次；重試正譯
            # → 寫入；仍 echo → 拒寫（target 留空）+ 記 translate_echo_rejected 事件，不中斷管線。
            self._apply_and_retry_echoed(
                store,
                ci,
                b,
                targets,
                digest_map,
                term_snapshot,
                ctx_text,
                chapter_style,
                book_synopsis,
                chapter_digest,
                annotation_contexts,
                chapter_characters,
                batch_speakers,
                batch_statuses,
            )
            # 增量持久化译文，下次中断从此批之后续跑。
            store.save_chapter(chapter)
            # 只处理当前批次触及的注释逻辑段。多个注释段严格按原文顺序
            # 一段一次调用；若当前批只有超长段的前半部分，则等最后一个
            # cont 续段译完后再合并定位。
            self._annotations.align_annotations_after_batch(
                ci,
                chapter,
                batch_start,
                len(b),
                store,
            )
            self._docx_styles.align_styles_after_batch(
                ci,
                chapter,
                batch_start,
                len(b),
                store,
            )
            context.add_targets([s.target or "" for s in b])
            self.sync_context_chapter_prefix(
                context,
                text_segs,
                batch_start + len(b),
            )
            store.log_event(
                "batch_translated",
                chapter=ci,
                start_index=batch_start,
                count=len(b),
                polished=self._runtime.config.pipeline.polish,
                punctuation_normalized=self._runtime.punctuation_enabled(),
                segments=[
                    {
                        "index": batch_start + i,
                        "source": s.source,
                        "target": s.target,
                    }
                    for i, s in enumerate(b)
                ],
            )
            done += len(b)
            seg_base += len(b)
            if progress:
                progress(done, total, label)
            # 译文落盘后再抽取术语，避免中断时术语库领先章节产物。
            self.extract_batch_glossary(
                glossary,
                store,
                ci,
                batch_start,
                b,
                translation_history,
                source_corpus,
                lookup_cache=lookup_cache,
            )
            self.update_translation_history(translation_history, ci, batch_start, b)
            glossary_checkpoints.add(glossary_key)
            # 库可能已变；延迟到下一批真译前再刷，末批之后无需再刷。
            term_snapshot_stale = True

        # 不含注释的段落在章末统一完成标点规范化。含注释逻辑段已在其
        # 最后一个续段译完时用同一函数定稿；此处重复处理是幂等的。
        if self._runtime.punctuation_enabled():
            translated = [segment.target or "" for segment in text_segs]
            sources = [segment.source for segment in text_segs]
            continuations = [segment.cont for segment in text_segs]
            # 偵測閘（R3）：candidates = 翻譯端零引號的對話段數（不合規訊號，
            # 非錯誤）；repaired = 補引號動作在規範化後確實生效的段數。兩者
            # 理論等值，不等即代表補引號契約被標點規則破壞。
            candidates = count_missing_dialogue_quotes(translated, sources, continuations)
            normalized_targets = normalize_zh_segments(
                translated,
                continuations,
                sources,
            )
            if candidates:
                repaired = sum(
                    1
                    for start, stop in logical_group_spans(len(text_segs), continuations)
                    if restore_missing_dialogue_quotes(
                        "".join(translated[start:stop]),
                        "".join(sources[start:stop]),
                    )[1]
                    and "".join(normalized_targets[start:stop]).startswith("「")
                    and "".join(normalized_targets[start:stop]).endswith("」")
                )
                self._runtime.log_event(
                    store,
                    "punct_dialogue_quotes_restored",
                    chapter=ci,
                    candidates=candidates,
                    repaired=repaired,
                )
            for segment, normalized in zip(text_segs, normalized_targets):
                # 字形純化（10-29-llm-zh-glyph-purity）：標點規範化之後、寫回前，
                # 與 context 同步共用同一份純化結果（語言閘+冪等見 purify_zh_glyphs）。
                segment.target = self._runtime.purify_target_text(normalized)
            # 当前章译文已在逐批处理中加入滚动上下文；同步替换其保留在尾部的
            # 部分，确保下一章看到的是最终规范化版本。
            retained = min(len(normalized_targets), len(context.recent_targets))
            if retained:
                context.recent_targets[-retained:] = normalized_targets[-retained:]
            self.update_translation_history(translation_history, ci, 0, text_segs)
        else:
            # 標點規範化關閉時，字形純化仍須施加（兩者為獨立契約，純化在寫回層）；
            # 純化冪等，重複套用無害。
            for segment in text_segs:
                segment.target = self._runtime.purify_target_text(segment.target or "")
            self.update_translation_history(translation_history, ci, 0, text_segs)

        # 章末潤色遍（polished 段級解耦模型）：翻譯只產出 polished=False；
        # 此處對未潤色段按字元預算打包成子批逐批送 LLM，成功即翻旗並增量落盤。
        # 任何子批失敗（PolisherError / EmptyContentError）不影響章完成狀態。
        if self._runtime.config.pipeline.polish:
            self.run_chapter_polish_pass(
                ci, store, chapter, text_segs, term_snapshot, style, characters=characters
            )
            # 逐批翻译和标点规范化已将本章旧译文写入滚动上下文；章末润色会
            # 改写 target，必须在进入下一章前替换上下文尾部，并同步术语抽取
            # 所用的翻译历史。
            final_targets = [segment.target or "" for segment in text_segs]
            retained = min(len(final_targets), len(context.recent_targets))
            if retained:
                context.recent_targets[-retained:] = final_targets[-retained:]
            self.update_translation_history(translation_history, ci, 0, text_segs)

        # 全章术语抽取入库：保留为兜底，捕捉跨段才能确认的称呼/口癖/固定表达。
        # 最终 Review 会在全书翻译完成后读取此时已经稳定的最终术语库。
        src_text = "\n".join(s.source for s in text_segs)
        tgt_text = "\n".join(s.target or "" for s in text_segs)
        chapter_glossary_summary = self._runtime.extractor.extract_and_store(
            glossary,
            src_text,
            tgt_text,
            ci,
            history=translation_history.values(),
            before=(ci, len(text_segs)),
            source_corpus=source_corpus,
            lookup_cache=lookup_cache,
        )
        store.log_event(
            "chapter_glossary_extracted",
            chapter=ci,
            summary=chapter_glossary_summary,
        )

        # 回译抽检：对入样段做回译比对，偏离问题写入章 meta 与事件日志。
        bt_issues: list[dict] = []
        if bt_samples:
            srcs = [a for a, _ in bt_samples]
            tgts = [b for _, b in bt_samples]
            for it in self._runtime.backtrans.check(srcs, tgts):
                it["chapter"] = ci
                bt_issues.append(it)
            store.log_event(
                "chapter_backtranslation_checked",
                chapter=ci,
                sample_count=len(bt_samples),
                issue_count=len(bt_issues),
                issues=bt_issues,
            )
        chapter.meta["backtranslation_issues"] = bt_issues
        store.save_chapter(chapter)

        store.save_chapter_with_status(chapter, STATUS_DONE)
        store.log_event(
            "chapter_done",
            chapter=ci,
            title=chapter.title,
            segment_count=len(text_segs),
        )
        return done

    def chapter_term_snapshot(self, glossary: GlossaryStore, text_segs) -> list:
        """返回当前章节要注入的术语快照；实时入库后可重新调用刷新。"""
        terms = glossary.all_terms()
        if self._runtime.config.pipeline.glossary_scope != "chapter":
            return terms
        src_text = "\n".join(s.eff for s in text_segs)
        hit = {t.source for t in GlossaryStore.terms_in(terms, src_text)}
        return [t for t in terms if t.source in hit]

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

    def run_chapter_polish_pass(
        self,
        ci: int,
        store: RunStore,
        chapter: Chapter,
        text_segs: list[Segment],
        term_snapshot: list,
        style: str,
        polisher=None,
        characters: list[dict] | None = None,
    ) -> None:
        """章末潤色遍（polished 段級解耦模型）。

        對未潤色段（polished is False）按字元預算打包成子批，逐子批呼叫
        ``Polisher.rewrite``；成功 → 置 ``polished=True`` 並 ``save_chapter``
        增量落盤。子批失敗（PolisherError / EmptyContentError）→ 記
        ``polish_deferred`` 事件、該子批保持 False、**其餘子批繼續**。
        潤色遍結果不影響章完成狀態（翻譯完成即 DONE）。

        ``polisher`` 可注入（編排器傳入自身屬性，兼容測試替換）；
        缺省用 runtime 的潤色代理。
        """
        polisher = polisher or self._runtime.polisher
        unpolished = chapter.unpolished_segments
        if not unpolished:
            return
        sub_batches = self._pack_contiguous(
            unpolished, self._runtime.config.segment.max_chars_per_batch
        )
        for sub in sub_batches:
            sources = [s.source for s in sub]
            targets = [s.target or "" for s in sub]
            speakers = [(s.meta or {}).get("speaker") for s in sub]
            statuses = [(s.meta or {}).get("status") for s in sub]
            try:
                polished_targets = polisher.rewrite(
                    "polish",
                    targets,
                    sources=sources,
                    glossary_terms=term_snapshot,
                    style=style,
                    characters=characters,
                    speakers=speakers,
                    statuses=statuses,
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
                s.target = self._runtime.purify_target_text(new_t)
                s.polished = True
            store.save_chapter(chapter)

    @staticmethod
    def chapter_progress_label(title: str, index: int) -> str:
        """进度展示用章节名：优先用书内标题，避免内部序号与“第一章”等标题冲突。"""
        title = (title or "").strip()
        return title or f"章节 {index + 1}"

    def _ensure_lookup_cache(
        self,
        store: RunStore,
        glossary: GlossaryStore,
    ) -> dict[str, Any]:
        """加載書級 name_lookup_cache，對 cache 中缺失的讀音跑聯網查詢，合併後寫盤。

        鎖契約（caller-owns-lock）：本方法**不自取鎖**——唯一呼叫鏈是
        ``Orchestrator.run_translate``（orchestrator.py ``with store.lock():``
        → ``_run_locked`` → ``TranslationService.run``），書級鎖已由
        orchestrator 持有；``RunStore.lock`` 是 fcntl flock（不可重入），
        此處再取鎖會死鎖。寫盤（``write_lookup_cache``）因此合法。

        流程：
        1. 加載既有 cache
        2. 對 glossary 中帶 reading 的條目，若 reading 不在 cache → 跑
           ``lookup_ja_reading``（性別提示：男→m 頁、女/未知→f 頁；
           未知性別只查 f 頁為已知殘留——雙頁件數比信號留後續 slice）
        3. 純函數 ``merge_lookup_cache`` 合併（無 I/O）
        4. ``write_lookup_cache`` 寫盤（lock 內）
        5. 回傳合併後 cache（供 ``extract_and_store`` 消費）

        請求預算：每 run 至多 ``MAX_LOOKUP_REQUESTS_PER_RUN`` 次查詢；
        超出部分留待下一 run 漸進補查（miss 亦寫 cache → 每書每 reading
        每 host 至多一次 miss 請求，超限時記 ``lookup_budget_capped``
        metadata-only 事件）。查詢失敗（unavailable）不寫 cache，只記
        metadata-only 事件。僅 JA 源語言觸發。
        """
        manifest = store.load_manifest()
        source_lang = manifest.get("source_lang") or self._runtime.config.source_lang
        if source_lang != "ja":
            return {}
        cache_path = os.path.join(store.run_dir, "name_lookup_cache.json")
        cache = load_lookup_cache(str(cache_path))
        # 收集 glossary 中帶 reading 的條目；性別提示選 pon-navi f/m 頁
        # （男→m、女/未知→f；未知性別只查 f 頁為已知殘留，見 docstring）。
        reading_gender: dict[str, str] = {}
        for t in glossary.all_terms():
            if t.reading:
                reading_gender.setdefault(t.reading, "m" if t.gender == "男" else "f")
        # 待查清單排序（set 迭代序不定，排序保證跨 run 確定性 + cap 截斷可重現）
        pending = sorted(r for r in reading_gender if r not in cache)
        fetched = 0
        for reading in pending:
            if fetched >= MAX_LOOKUP_REQUESTS_PER_RUN:
                store.log_event(
                    "lookup_budget_capped",
                    host="pon-navi.net",
                    cap=MAX_LOOKUP_REQUESTS_PER_RUN,
                    pending=len(pending) - fetched,
                )
                break
            result = lookup_ja_reading(reading, gender=reading_gender[reading])
            fetched += 1
            if result.status == "unavailable":
                store.log_event(
                    "lookup_unavailable",
                    host="pon-navi.net",
                    status="unavailable",
                    reason=result.reason,
                )
                continue
            cache = merge_lookup_cache(cache, reading, result)
        # 寫盤（lock 內，caller 已持鎖）
        write_lookup_cache(str(cache_path), cache)
        return cache

    def extract_batch_glossary(
        self,
        glossary: GlossaryStore,
        store: RunStore,
        chapter: int,
        start_index: int,
        batch,
        translation_history: dict[tuple[int, int], TranslatedSegmentEvidence],
        source_corpus: str,
        lookup_cache: dict[str, Any] | None = None,
    ) -> dict[str, int]:
        """每批译完/续跑跳过后即时抽取术语，供同章后续批次使用。"""
        src_text = "\n".join(s.source for s in batch)
        tgt_text = "\n".join(s.target or "" for s in batch)
        summary = self._runtime.extractor.extract_and_store(
            glossary,
            src_text,
            tgt_text,
            chapter,
            history=translation_history.values(),
            before=(chapter, start_index),
            source_corpus=source_corpus,
            lookup_cache=lookup_cache,
        )
        store.log_event(
            "batch_glossary_extracted",
            chapter=chapter,
            start_index=start_index,
            count=len(batch),
            summary=summary,
        )
        return summary

    @staticmethod
    def sync_context_chapter_prefix(
        context: RollingContext,
        segments: list[Segment],
        end: int,
    ) -> None:
        """用当前章已完成前缀刷新滚动上下文尾部。

        注释逻辑段跨越批次时，最后一个续段完成后会同时定稿此前批次中的
        target。这里把这些更新同步回内存上下文，确保下一批看到的也是最终
        标点版本，而不是定位前的旧字符串。
        """
        prefix = segments[: max(0, min(end, len(segments)))]
        if not prefix or any(not (segment.target and segment.target.strip()) for segment in prefix):
            return
        targets = [segment.target or "" for segment in prefix]
        retained = min(len(targets), len(context.recent_targets))
        if retained:
            context.recent_targets[-retained:] = targets[-retained:]

    def translate_titles(
        self,
        store: RunStore,
        glossary: GlossaryStore,
        progress: ProgressFn | None = None,
    ) -> None:
        """翻译所有逻辑章标题和 NCX/NAV 目录节点并写回 manifest。

        目录节点若已定位到正文 heading Segment，直接复用完整译文，
        使正文与目录严格一致；其它标题再分批调用标题翻译器。每批立即
        落盘，续跑只处理尚未完成的项。书名始终保持原文。
        """
        from ..agents import prompts

        m = store.load_manifest()
        chapters = m.get("chapters", [])

        # 标题压成单行，避免内嵌换行破坏 numbered 对齐
        def _flat(s: object) -> str:
            """把标题压缩为不含换行和连续空白的单行文本。"""
            return " ".join(str(s or "").split())

        raw_meta = m.get("meta")
        meta = raw_meta if isinstance(raw_meta, dict) else {}
        raw_toc_entries = meta.get("toc_entries", [])
        toc_entry_items = raw_toc_entries if isinstance(raw_toc_entries, list) else []
        toc_entries = [
            entry
            for entry in toc_entry_items
            if isinstance(entry, dict) and _flat(entry.get("title", ""))
        ]

        # 长 heading 可能在摄取后被拆成首段 + cont；按 anchor 重新并回完整
        # 译文，且只允许 heading 被目录复用。
        anchor_targets: dict[str, tuple[str, str, str]] = {}
        loaded_chapters = {
            chapter.get("index"): store.load_chapter(chapter["index"])
            for chapter in chapters
            if isinstance(chapter.get("index"), int)
        }

        def flush_anchor(
            active_anchor: str | None,
            active_kind: str,
            complete: bool,
            source_parts: list[str],
            parts: list[str],
        ) -> None:
            """把一个 anchor 的续段译文合并进索引。"""
            if active_anchor and active_kind == "heading" and complete and parts:
                anchor_targets[active_anchor] = (
                    active_kind,
                    "".join(source_parts),
                    "".join(parts),
                )

        for chapter in loaded_chapters.values():
            active_anchor: str | None = None
            active_kind = ""
            parts: list[str] = []
            source_parts: list[str] = []
            complete = True

            for segment in chapter.text_segments:
                if segment.anchor:
                    flush_anchor(
                        active_anchor,
                        active_kind,
                        complete,
                        source_parts,
                        parts,
                    )
                    active_anchor = segment.anchor
                    active_kind = segment.kind
                    parts = [segment.target] if segment.target else []
                    source_parts = [segment.source]
                    complete = bool(segment.target and segment.target.strip())
                elif segment.cont and active_anchor:
                    source_parts.append(segment.source)
                    if segment.target and segment.target.strip():
                        parts.append(segment.target)
                    else:
                        complete = False
                else:
                    flush_anchor(
                        active_anchor,
                        active_kind,
                        complete,
                        source_parts,
                        parts,
                    )
                    active_anchor = None
                    active_kind = ""
                    parts = []
                    source_parts = []
                    complete = True
            flush_anchor(
                active_anchor,
                active_kind,
                complete,
                source_parts,
                parts,
            )

        changed = False
        for entry in toc_entries:
            if entry.get("title_translated"):
                continue
            anchor = entry.get("segment_anchor")
            linked = anchor_targets.get(anchor) if isinstance(anchor, str) else None
            can_reuse = bool(linked and _flat(linked[1]) == _flat(entry.get("title")))
            target = linked[2] if linked and can_reuse else ""
            if target.strip():
                entry["title_translated"] = target.strip()
                changed = True

        entry_by_id = {
            entry.get("entry_id"): entry
            for entry in toc_entries
            if isinstance(entry.get("entry_id"), str)
        }

        # R5：逐章摘要（prepare 预扫产物 source_digest，synopsizer 落盘）反查进标题批
        # 【相邻章摘要】槽位：TOC 项经 toc_entry_id 反查所属章；spine 回退章按 index 直取；
        # 无对应章（扉页/版权项）→ 空摘要。摘要是 LLM 产物，原样传入、不设长度上限。
        digests_by_entry_id: dict[str, str] = {}
        for manifest_chapter in chapters:
            eid = manifest_chapter.get("toc_entry_id")
            if isinstance(eid, str):
                loaded = loaded_chapters.get(manifest_chapter.get("index"))
                digests_by_entry_id[eid] = (
                    (loaded.meta.get("source_digest") or "") if loaded else ""
                )
        chapter_digests = {
            idx: loaded.meta.get("source_digest") or ""
            for idx, loaded in loaded_chapters.items()
        }

        def sync_chapter_titles() -> None:
            """让逻辑 Chapter 复用其起始目录节点的同一译名。"""
            nonlocal changed
            for manifest_chapter in chapters:
                if manifest_chapter.get("title_translated"):
                    continue
                entry = entry_by_id.get(manifest_chapter.get("toc_entry_id"))
                translated = entry.get("title_translated") if isinstance(entry, dict) else None
                if isinstance(translated, str) and translated.strip():
                    manifest_chapter["title_translated"] = translated.strip()
                    changed = True

        sync_chapter_titles()

        # spine 回退章没有 toc_entry_id；若章名就是首个 heading，同样复用
        # 正文译文，避免独立翻译后与页内标题不一致。
        for manifest_chapter in chapters:
            if manifest_chapter.get("title_translated"):
                continue
            chapter = loaded_chapters.get(manifest_chapter.get("index"))
            if chapter is None:
                continue
            first_heading = next(
                (segment for segment in chapter.text_segments if segment.kind == "heading"),
                None,
            )
            if (
                first_heading is not None
                and first_heading.anchor
                and _flat(first_heading.source) == _flat(manifest_chapter.get("title"))
            ):
                target = anchor_targets.get(first_heading.anchor, ("", "", ""))[2]
                if target.strip():
                    manifest_chapter["title_translated"] = target.strip()
                    changed = True

        pending: list[dict[str, object]] = []
        for entry in toc_entries:
            if not entry.get("title_translated"):
                pending.append({"record": entry, "source": _flat(entry.get("title"))})
        for chapter in chapters:
            if (
                _flat(chapter.get("title"))
                and not chapter.get("title_translated")
                and not chapter.get("toc_entry_id")
            ):
                pending.append({"record": chapter, "source": _flat(chapter.get("title"))})

        if changed:
            store.save_manifest(m)
        if not pending:
            store.log_event("titles_skipped", reason="already_translated_or_reused")
            return
        if progress:
            progress(0, len(pending), "翻译章节标题…")

        # 目录可能有数百项；同时限制项数和字符数，避免 JSON 输出被截断。
        batches: list[list[dict[str, object]]] = []
        current: list[dict[str, object]] = []
        current_chars = 0
        for item in pending:
            source = str(item["source"])
            if current and (len(current) >= 40 or current_chars + len(source) > 4000):
                batches.append(current)
                current = []
                current_chars = 0
            current.append(item)
            current_chars += len(source)
        if current:
            batches.append(current)

        completed = 0
        # 预取一次术语快照（保持 rowid 序与既有缓存契约）；每批循环内只用
        # terms_in 取命中本批标题的子集再渲染，避免全量 glossary 撑爆 180k 上限。
        terms = glossary.all_terms()
        # R4：角色批级 grep 数据——角色来源 = analysis.json 的 characters（与
        # 正文 translated 路径 translation.py 的 analysis.get("characters") 同源）；
        # 匹配键与匹配文本口径见 _titles_batch_characters 文档。
        analysis = store.load_analysis() or {}
        characters = analysis.get("characters") or []

        def render_title_batch(batch_items: list[dict[str, object]]) -> tuple[str, str]:
            """渲染一个标题批的 system/user prompt。

            术语子集、角色子集与逐章摘要均随批级重算（_split_title_batch 折半后
            对每个半批重新过滤/重新按位对应），只控批边界、不改 prompt 内容结构。
            """
            titles = [str(item["source"]) for item in batch_items]
            titles_text = "\n".join(titles)
            # 术语命中子集（与正文批次 terms_in 语义对齐：跳过 provisional、
            # source/alias 匹配源文）。空子集时 render_glossary 渲染占位。
            subset = GlossaryStore.terms_in(terms, titles_text)
            glossary_text = prompts.render_glossary(subset)
            # R4：批内标题 grep 命中角色 → 渲染 rich 角色檔；零命中 → 空串
            # （模板 $characters_rich 行渲染为空，无悬空标题，向后相容）。
            mentioned = _titles_batch_characters(characters, titles_text)
            characters_rich = (
                render_character_rich_brief(
                    mentioned, include_note=False, header="【标题提及角色檔（rich）】"
                )
                if mentioned
                else ""
            )
            # R5：逐章摘要按批内项位置一一对应（TOC 项经 toc_entry_id 反查所属章、
            # spine 回退章按 index 直取）；批内全空 → 空串（字节相容）。
            digests_text = _titles_batch_digests(batch_items, digests_by_entry_id, chapter_digests)
            system = prompts.render(
                "title_translator_system",
                src=self._runtime.config.source_lang,
                tgt=self._runtime.config.target_lang,
                n=len(titles),
            )
            regional_system = self._runtime.regional.block("title")
            if regional_system:
                system = f"{system}\n{regional_system}"
            user = prompts.render(
                "title_translator_user",
                src=self._runtime.config.source_lang,
                tgt=self._runtime.config.target_lang,
                glossary=glossary_text,
                characters_rich=characters_rich,
                digests=digests_text,
                n=len(titles),
                numbered_titles=prompts.numbered(titles),
            )
            regional_rows = self._runtime.regional.rows_for(
                self._runtime.config.source_lang,
                self._runtime.config.target_lang,
                titles_text,
            )
            regional_terms = render_terms(regional_rows)
            if regional_terms:
                user = f"{user}\n{regional_terms}"
            return system, user

        # R3/Option A（2026-10-23 总帐口径）：split 基准只依赖 ledger
        #（cfg.llm.max_tokens = 单请求 input+output 总帐），与 probe 解耦。
        # title_translate 未显式传 max_tokens → 输出下限 = clamp floor；
        # base.complete() 内 clamp 保证生效输出 = ledger − est（不足 floor 即 fail-loud）。
        ledger = self._runtime.config.llm.max_tokens
        input_budget_tokens: int | None = None
        if ledger is not None:
            try:
                input_budget_tokens = input_budget_for(ledger, CLAMP_FLOOR)
            except ValueError:
                store.log_event(
                    "titles_budget_invalid",
                    ledger=ledger,
                    output_need=CLAMP_FLOOR,
                )
                raise
            # probe 降级为服务端现实校验（warn-only）：ledger 超窗口只告警，
            # 不 raise；探针自身失败（事件已落）跳过校验，fail-loud 留给真实请求。
            try:
                max_model_len = self._probe_server_window(store)
            except ValueError:
                max_model_len = None
            if max_model_len is not None and ledger > max_model_len:
                store.log_event(
                    "prompt_over_server_window",
                    ledger=ledger,
                    max_model_len=max_model_len,
                )
        else:
            # LEGACY（ledger 未配置）：沿用 probe−reserve 路径，reserve=0；
            # 探针失败保持既有 raise 语义；无 base_url 回退粗分。
            max_model_len = self._probe_server_window(store)
            if max_model_len is not None:
                reserve = 0
                input_budget_tokens = max_model_len - reserve
                if input_budget_tokens <= 0:
                    store.log_event(
                        "titles_budget_invalid",
                        max_model_len=max_model_len,
                        reserve=reserve,
                    )
                    raise ValueError(
                        f"标题翻译输入预算 <= 0：max_model_len={max_model_len}，reserve={reserve}"
                    )

        final_batches: list[list[dict[str, object]]] = []
        for coarse in batches:
            if input_budget_tokens is None:
                # LEGACY（ledger 未配置）：沿用既有 40 项/4000 字符粗分
                final_batches.append(coarse)
            else:
                # 超预算批折半重算术语/角色子集，递归至每批达标
                final_batches.extend(
                    _split_title_batch(coarse, render_title_batch, input_budget_tokens)
                )
        if len(final_batches) > len(batches):
            store.log_event(
                "titles_batch_split",
                before=len(batches),
                after=len(final_batches),
            )

        for batch_index, batch in enumerate(final_batches):
            system, user = render_title_batch(batch)
            titles = [str(item["source"]) for item in batch]
            try:
                data = self._runtime.client.complete_json(
                    [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                    tier="strong",
                    stage="title_translate",
                )
            except Exception as error:
                store.log_event(
                    "titles_translation_failed",
                    batch=batch_index,
                    count=len(titles),
                    error=repr(error),
                )
                raise
            out = data.get("titles") if isinstance(data, dict) else data
            if not isinstance(out, list) or len(out) != len(titles):
                store.log_event(
                    "titles_translation_rejected",
                    batch=batch_index,
                    reason="count_mismatch",
                    expected=len(titles),
                    actual=len(out) if isinstance(out, list) else None,
                )
                raise RuntimeError(
                    "Chapter/TOC title translation returned an invalid number of items: "
                    f"expected {len(titles)}, got "
                    f"{len(out) if isinstance(out, list) else 'non-list'}"
                )
            translated = [str(title).strip() for title in out]
            for item, target in zip(batch, translated):
                record = item["record"]
                if isinstance(record, dict):
                    record["title_translated"] = target or item["source"]
            sync_chapter_titles()
            store.save_manifest(m)
            store.log_event(
                "titles_translated",
                batch=batch_index,
                titles=[
                    {"source": source, "target": target}
                    for source, target in zip(titles, translated)
                ],
            )
            completed += len(batch)
            if progress:
                progress(completed, len(pending), "翻译章节标题")

    def process_batch(
        self,
        batch,
        terms,
        ctx_text: str,
        style: str,
        book_synopsis: str = "",
        chapter_digest: str = "",
        annotation_contexts: list[list[dict[str, str]]] | None = None,
        characters: list[dict] | None = None,
        speakers: list[str | None] | None = None,
        statuses: list[str | None] | None = None,
        store=None,
        ci: int = 0,
    ) -> list[str]:
        """单个批次：整批翻译 → 润色。

        每段都在自身上下文里翻译，不跨位置复用译文（避免丢失语境信息）。
        全书概览/本章梗概作为恒定前缀注入，让译者把握全局。
        标点规范化在章末统一执行，以维持跨段引号状态。
        LLM 审校不在翻译批内做；全书完成后由独立 Review 阶段统一执行。

        R5（10-22）：``store``/``ci`` 注入 → 整批对齐失败进兜底前记
        ``batch_align_fallback`` 事件；未注入时静默（向后兼容）。
        """
        sources = [s.eff for s in batch]
        raw_sources = [s.source for s in batch]
        on_align_fallback = None
        if store is not None:
            def on_align_fallback(payload: dict) -> None:
                store.log_event("batch_align_fallback", chapter=ci, **payload)
        targets = self._runtime.translator.translate_batch(
            sources,
            raw_sources=raw_sources,
            glossary_terms=terms,
            style=style,
            context=ctx_text,
            book_synopsis=book_synopsis,
            chapter_digest=chapter_digest,
            annotation_contexts=annotation_contexts,
            characters=characters,
            speakers=speakers,
            statuses=statuses,
            on_align_fallback=on_align_fallback,
        )
        # 模型偶发把源文注音标记〘假名〙抄进译文时剥掉。
        targets = [strip_ruby_markers(target) for target in targets]

        return targets

    def _apply_segment_target(
        self,
        segment: Segment,
        target: str,
        digest_map: dict[int, str] | None,
    ) -> None:
        """写入单段译文 + 潤色旗標 + digest（正常/echo 重試共用入口）。

        字形純化在此統一施加（echo 守衛已在呼叫端用**純化前**的 raw target 判定，
        日文源文照抄不受純化干擾）。
        """
        segment.target = self._runtime.purify_target_text(target)
        # 段級潤色旗標：翻譯只產出 polished=False，章末潤色遍成功才翻 True。
        segment.polished = False
        if digest_map is not None:
            segment.meta["nlp_digest"] = digest_map.get(segment.index)

    def _retry_single_segment(
        self,
        segment: Segment,
        term_snapshot,
        ctx_text: str,
        style: str,
        book_synopsis: str,
        chapter_digest: str,
        annotation_context,
        characters,
        speaker: str | None,
        status: str | None,
        store=None,
        ci: int = 0,
    ) -> str:
        """既有单段重試通道：複用 translator 的单段翻译兜底重投一次。

        R5（10-22）：``store``/``ci`` 注入 → 单段批对齐失败进兜底前记
        ``batch_align_fallback`` 事件；未注入时静默（向后兼容）。
        """
        on_align_fallback = None
        if store is not None:
            def on_align_fallback(payload: dict) -> None:
                store.log_event("batch_align_fallback", chapter=ci, **payload)
        targets = self._runtime.translator.translate_batch(
            [segment.eff],
            raw_sources=[segment.source],
            glossary_terms=term_snapshot,
            style=style,
            context=ctx_text,
            book_synopsis=book_synopsis,
            chapter_digest=chapter_digest,
            annotation_contexts=[annotation_context],
            characters=characters,
            speakers=[speaker],
            statuses=[status],
            on_align_fallback=on_align_fallback,
        )
        return [strip_ruby_markers(target) for target in targets][0]

    def _apply_and_retry_echoed(
        self,
        store,
        ci: int,
        batch,
        targets: list[str],
        digest_map: dict[int, str] | None,
        term_snapshot,
        ctx_text: str,
        chapter_style: str,
        book_synopsis: str,
        chapter_digest: str,
        annotation_contexts,
        chapter_characters,
        batch_speakers,
        batch_statuses,
    ) -> None:
        """写入批次译文 + 簡體 echo 守衛（10-22-translate-echo-guard）。

        kind==text 且模型把源文照抄成 target（中文字符數 > 6）的段判定為 echo
        失敗，不寫入該段，改走既有單段重試通道重試一次；重試為正譯 → 寫入；
        仍 echo → 拒寫（target 留空）+ 記 ``translate_echo_rejected`` 事件，不中斷管線
        （拒寫段下次 resume 時 target 為空，自然重譯）。
        """
        echoed: list[tuple[Segment, str, int]] = []
        for i, s in enumerate(batch):
            target = targets[i]
            if s.kind == "text" and _is_source_echo(s.source, target):
                echoed.append((s, target, i))
                continue
            self._apply_segment_target(s, target, digest_map)
        for s, _echoed_target, i in echoed:
            retry_target = self._retry_single_segment(
                s,
                term_snapshot,
                ctx_text,
                chapter_style,
                book_synopsis,
                chapter_digest,
                annotation_contexts[s.index],
                chapter_characters,
                batch_speakers[i],
                batch_statuses[i],
                store=store,
                ci=ci,
            )
            if s.kind == "text" and _is_source_echo(s.source, retry_target):
                store.log_event(
                    "translate_echo_rejected",
                    chapter=ci,
                    segment=s.index,
                    reason="echo_persisted",
                )
            else:
                self._apply_segment_target(s, retry_target, digest_map)
