"""翻译 Agent（强档）。

核心保证：句段对齐——输入 N 段，输出必须是 N 段，一一对应。
策略：
1. 整批翻译并要求等长 JSON 数组；
2. 段数不符则重试（最多 align_retry_limit 次）；
3. 仍不符则逐段单独翻译兜底，从结构上保证 1:1，杜绝整段漏译。
"""

from __future__ import annotations

from typing import Callable

from ..glossary.store import GlossaryStore, GlossaryTerm
from ..llm.json_parser import JsonParseError
from ..nlp import refine
from . import langprofile, prompts
from .analyzer import render_character_rich_brief
from .base import Agent


class AlignmentError(Exception):
    pass


class Translator(Agent):
    @staticmethod
    def _needs_translation(source: str) -> bool:
        """仅把含语言文字的非空段落发送给模型。

        PDF 表格经常把 ``-``、纯数字或其它占位符解析为独立段落。模型可能
        把这些内容返回为空字符串，进而触发对齐失败；这类段落原样保留即可。
        ``str.isalpha`` 覆盖拉丁、中文、日文、韩文等 Unicode 字母。
        """
        stripped = source.strip()
        return bool(stripped) and any(character.isalpha() for character in stripped)

    @staticmethod
    def _validate_annotation_contexts(
        sources: list[str],
        annotation_contexts: list[list[dict[str, str]]] | None,
    ) -> list[list[dict[str, str]]]:
        """校验逐段注释资料，并裁剪为提示词实际使用的稳定字段。"""
        if annotation_contexts is None:
            return [[] for _ in sources]
        if not isinstance(annotation_contexts, list) or len(annotation_contexts) != len(sources):
            actual = len(annotation_contexts) if isinstance(annotation_contexts, list) else "非列表"
            raise ValueError(f"注释上下文数量不匹配：期望 {len(sources)} 组，实际 {actual} 组")

        normalized: list[list[dict[str, str]]] = []
        for segment_index, items in enumerate(annotation_contexts):
            if not isinstance(items, list):
                raise ValueError(f"第 {segment_index} 段的注释上下文必须是列表")
            segment_items: list[dict[str, str]] = []
            for item_index, item in enumerate(items):
                if not isinstance(item, dict):
                    raise ValueError(f"第 {segment_index} 段第 {item_index} 条注释上下文必须是对象")
                target_key = item.get("target_key")
                source = item.get("source")
                if not isinstance(target_key, str) or not target_key.strip():
                    raise ValueError(
                        f"第 {segment_index} 段第 {item_index} 条注释上下文缺少有效 target_key"
                    )
                if not isinstance(source, str):
                    raise ValueError(
                        f"第 {segment_index} 段第 {item_index} 条注释上下文缺少字符串 source"
                    )
                segment_items.append({"target_key": target_key, "source": source})
            normalized.append(segment_items)
        return normalized

    def _filter_batch_terms(
        self,
        glossary_terms: list[GlossaryTerm],
        sources: list[str],
    ) -> list[GlossaryTerm]:
        """R1 批級術語 grep：只保留 source/別名命中本批源文本的術語。

        複用 ``GlossaryStore.terms_in``（NFKC 正規化 + alias 匹配 + provisional
        過濾內建，SSOT；禁止另寫 matcher）。本過濾屬「性質選擇」（grep），
        非長度截斷——不違反 LLM 輸出保護原則（其審計結論明列「截斷餵給 LLM 的
        INPUT」不在此限）。
        """
        if not glossary_terms:
            return []
        return GlossaryStore.terms_in(glossary_terms, "\n".join(sources))

    def _call_batch(
        self,
        sources: list[str],
        glossary_terms: list[GlossaryTerm],
        style: str,
        context: str,
        book_synopsis: str = "",
        chapter_digest: str = "",
        annotation_contexts: list[list[dict[str, str]]] | None = None,
        nlp_annotations: str | None = None,
        characters: list[dict] | None = None,
        speakers: list[str | None] | None = None,
        statuses: list[str | None] | None = None,
    ) -> list[str]:
        """调用一次批量翻译，并严格校验输出类型、数量和非空性。"""
        n = len(sources)
        # R1：批級術語 grep——只保留 source/別名命中本批源文本的術語（複用 terms_in SSOT）。
        glossary_terms = self._filter_batch_terms(glossary_terms or [], sources)
        system = prompts.render(
            "translator_system",
            src=self.src,
            tgt=self.tgt,
            lang_guidance=langprofile.translate_guidance(
                self.src,
                self.config.honorific_strategy,
                tgt=self.tgt,
            ),
            emotion_gain_clause=prompts.emotion_gain_clause(self.config.emotion_gain),
        )
        system = self._with_regional_system(system)
        # 前缀缓存：NLP 与内联标注规则恒在 system（规则内含「无标注则忽略」语义），
        # 使 system 前缀逐 token 稳定，vLLM 自动前缀缓存跨章命中。
        system += "\n" + prompts.NLP_ANNOTATION_RULE
        system += "\n" + prompts.INLINE_ANNOTATION_RULE
        # 角色語用鎖規則恆在 system（規則內含「無角色語用資料則忽略」語義，前綴穩定）。
        system += "\n" + prompts.PRAGMATICS_RULE
        # R2（10-22 batch-grep-prefix OQ1）：characters 為上游傳入的章級提及集合
        # （source+別名 NFKC grep，不含 target）。09-06 批級說話人預過濾決策被
        # 本 chapter 級決策取代：
        # - rich：以章級集合整體渲染（render_character_rich_brief include_note=False）；
        # - lock：render_pragmatics_lock 逐段 speaker/status 邏輯一字不動
        #   （unresolved/mixed 段豁免強規則、note_once 注入、speaker 匹配維持
        #   char_keys(include_target=True) 三鍵口徑，在 lock 渲染內完成）。
        # - 章內跨批穩定：characters 集合在章級固定 → prompt 前綴 byte 穩定，護前綴快取。
        rich_text = ""
        lock_text = ""
        if characters:
            rich_text = render_character_rich_brief(
                characters, include_note=False, header="【說話人角色檔（rich）】"
            )
            lock_text = prompts.render_pragmatics_lock(
                characters, speakers, statuses, note_once=True
            )
        # 角色語用鎖區塊：rich + lock 串接；兩者皆空 → 空串（向後相容，與現況 byte 相同）。
        pragmatics_lock = "\n".join(x for x in (rich_text, lock_text) if x)
        user = prompts.render(
            "translator_user",
            src=self.src,
            tgt=self.tgt,
            style=style or "（无）",
            book_synopsis=book_synopsis or "（无）",
            glossary=prompts.render_glossary(glossary_terms),
            # 无任何注释资料时渲染为空串（不是 "[]"），保持无注释 prompt 与
            # 既有 byte 相同（T09 向后兼容契约）。
            annotation_contexts=(
                prompts.render_annotation_contexts(annotation_contexts)
                if annotation_contexts and any(annotation_contexts)
                else ""
            ),
            chapter_digest=chapter_digest or "（无）",
            context=context or "（无）",
            n=n,
            n_minus_1=n - 1,
            numbered_source=prompts.numbered(sources),
            nlp_annotations=nlp_annotations or "",
            pragmatics_lock=pragmatics_lock,
        )
        user = self._with_regional_terms(user, "\n".join(sources))
        # Provider 瞬时错误只由传输层重试；这里仅把成功响应中的 JSON
        # 协议错误归入对齐恢复，避免 401/403/5xx 被业务层再次放大。
        try:
            items = self._ask_json(system, user, tier="strong", key="translations")
        except JsonParseError as error:
            raise AlignmentError("模型返回的译文 JSON 无法解析") from error
        if not isinstance(items, list):
            raise AlignmentError("模型未返回译文数组")
        if len(items) != n:
            raise AlignmentError(f"译文数量不匹配：期望 {n} 段，实际 {len(items)} 段")
        if any(not isinstance(item, str) or not item.strip() for item in items):
            raise AlignmentError("模型返回了空译文或非字符串译文")
        # F2：强制剥离译文里残留的内联 NER 标签（泄漏安全网），保持纯中文译文。
        return [refine.strip_inline_ner(item) for item in items]

    def _translate_one(
        self,
        source,
        glossary_terms,
        style,
        context,
        book_synopsis,
        chapter_digest,
        annotation_context,
        nlp_annotations: str | None = None,
        characters: list[dict] | None = None,
        speakers: list[str | None] | None = None,
        statuses: list[str | None] | None = None,
    ) -> str:
        """借用批量协议翻译单段，作为批量对齐失败后的最终兜底。"""
        out = self._call_batch(
            [source],
            glossary_terms,
            style,
            context,
            book_synopsis,
            chapter_digest,
            [annotation_context],
            nlp_annotations=nlp_annotations,
            characters=characters,
            speakers=[speakers[0]] if speakers else None,
            statuses=[statuses[0]] if statuses else None,
        )
        return out[0]

    def translate_batch(
        self,
        sources: list[str],
        *,
        raw_sources: list[str] | None = None,
        glossary_terms: list[GlossaryTerm] | None = None,
        style: str = "",
        context: str = "",
        book_synopsis: str = "",
        chapter_digest: str = "",
        annotation_contexts: list[list[dict[str, str]]] | None = None,
        nlp_annotations: str | None = None,
        characters: list[dict] | None = None,
        speakers: list[str | None] | None = None,
        statuses: list[str | None] | None = None,
        on_align_fallback: Callable[[dict], None] | None = None,
    ) -> list[str]:
        """翻译一批源段，返回与之等长的译文列表。

        ``sources`` 为喂给 LLM 的源文（R1 用 ``eff``）；``raw_sources`` 为原始
        ``source``，供 ``_needs_translation`` 过滤（R1：过滤仍看 raw source，
        避免 ``<X-NER>`` 标签内的字母让纯数字/符号段被误判为需翻译）。

        ``on_align_fallback``：整批用尽重试、进入逐段兜底前恰回调一次（R5 可观测）；
        payload 含 start_index/count/attempts/reason，chapter 由调用端闭包补。
        """
        glossary_terms = glossary_terms or []
        n = len(sources)
        if raw_sources is not None and len(raw_sources) != n:
            raise ValueError(f"raw_sources 长度（{len(raw_sources)}）与 sources（{n}）不一致")
        annotation_contexts = self._validate_annotation_contexts(sources, annotation_contexts)
        if n == 0:
            return []

        # R1：_needs_translation 仍看 raw source（raw_sources 缺省回退 sources）。
        filter_sources = raw_sources if raw_sources is not None else sources
        translated_indices = [
            index for index, source in enumerate(filter_sources) if self._needs_translation(source)
        ]
        if not translated_indices:
            return list(sources)
        translated_sources = [sources[index] for index in translated_indices]
        translated_annotation_contexts = [
            annotation_contexts[index] for index in translated_indices
        ]

        # 角色語音鎖：speakers/statuses 與 sources 等長，按需翻譯段下標裁剪後喂入。
        translated_speakers = [speakers[i] for i in translated_indices] if speakers else None
        translated_statuses = [statuses[i] for i in translated_indices] if statuses else None

        attempts = self.config.pipeline.align_retry_limit + 1
        targets = list(sources)
        last_error: AlignmentError | None = None
        for attempt in range(attempts):
            if attempt == 2 and attempts >= 3:
                # R4：attempt 3 按下標中點拆兩半，各呼一次 _call_batch（半批內術語/
                # 角色隨半批文本重濾，R1/R2）；成功半按原下標 zip 回填；半批失敗
                # 不重試半批——未成功半進逐段兜底（YAGNI，不做遞歸深拆）。
                n_src = len(translated_sources)
                mid = n_src // 2
                split_done: set[int] = set()
                split_failed = False
                for start, end in ((0, mid), (mid, n_src)):
                    if start == end:
                        continue
                    sub_indices = [translated_indices[i] for i in range(start, end)]
                    sub_speakers = (
                        [translated_speakers[i] for i in range(start, end)]
                        if translated_speakers is not None
                        else None
                    )
                    sub_statuses = (
                        [translated_statuses[i] for i in range(start, end)]
                        if translated_statuses is not None
                        else None
                    )
                    try:
                        sub_translated = self._call_batch(
                            translated_sources[start:end],
                            glossary_terms,
                            style,
                            context,
                            book_synopsis,
                            chapter_digest,
                            translated_annotation_contexts[start:end],
                            nlp_annotations=nlp_annotations,
                            characters=characters,
                            speakers=sub_speakers,
                            statuses=sub_statuses,
                        )
                        for index, target in zip(sub_indices, sub_translated):
                            targets[index] = target
                            split_done.add(index)
                    except AlignmentError as error:
                        last_error = error
                        split_failed = True
                # R5：進逐段兜底前恰記一筆事件（未注入回調靜默，向後相容）。
                if split_failed and on_align_fallback is not None:
                    on_align_fallback(
                        {
                            "start_index": translated_indices[0] if translated_indices else 0,
                            "count": len(sources),
                            "attempts": attempts,
                            "reason": str(last_error),
                        }
                    )
                for i in range(len(translated_sources)):
                    index = translated_indices[i]
                    if index in split_done:
                        continue
                    try:
                        targets[index] = self._translate_one(
                            translated_sources[i],
                            glossary_terms,
                            style,
                            context,
                            book_synopsis,
                            chapter_digest,
                            translated_annotation_contexts[i],
                            nlp_annotations=nlp_annotations,
                            characters=characters,
                            speakers=[speakers[index]] if speakers else None,
                            statuses=[statuses[index]] if statuses else None,
                        )
                    except Exception as error:
                        raise AlignmentError(f"逐段兜底翻译在第 {index} 段失败") from error
                return targets
            try:
                translated = self._call_batch(
                    translated_sources,
                    glossary_terms,
                    style,
                    context,
                    book_synopsis,
                    chapter_digest,
                    translated_annotation_contexts,
                    nlp_annotations=nlp_annotations,
                    characters=characters,
                    speakers=translated_speakers,
                    statuses=translated_statuses,
                )
                for index, target in zip(translated_indices, translated):
                    targets[index] = target
                return targets
            except AlignmentError as error:
                # 只恢复模型输出协议/对齐错误；传输错误已由 provider 统一处理。
                last_error = error
                continue

        # 整批重試用盡 → 兜底：逐段翻译。任一段仍失败时显式中断，保留已落盘
        # 批次供续跑；不能用空字符串占位，否则章节会被错误标记为已完成。
        # R5：進兜底前恰記一筆事件（未注入回調靜默，向後相容）。
        if last_error is not None and on_align_fallback is not None:
            on_align_fallback(
                {
                    "start_index": translated_indices[0] if translated_indices else 0,
                    "count": len(sources),
                    "attempts": attempts,
                    "reason": str(last_error),
                }
            )
        for index, source, annotation_context in zip(
            translated_indices,
            translated_sources,
            translated_annotation_contexts,
        ):
            try:
                targets[index] = self._translate_one(
                    source,
                    glossary_terms,
                    style,
                    context,
                    book_synopsis,
                    chapter_digest,
                    annotation_context,
                    nlp_annotations=nlp_annotations,
                    characters=characters,
                    speakers=[speakers[index]] if speakers else None,
                    statuses=[statuses[index]] if statuses else None,
                )
            except Exception as error:
                raise AlignmentError(f"逐段兜底翻译在第 {index} 段失败") from error
        return targets
