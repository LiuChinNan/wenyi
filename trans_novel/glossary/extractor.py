"""术语抽取 Agent（廉价档）+ 入库（含冲突记录）。

每翻完一章，从"原文 + 译文"里抽取应进表的专有名词，
依据实际译法入库；不同译法由 GlossaryStore.upsert_term 记录，等待人工裁决。
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass, replace

from ..agents import prompts
from ..agents.base import Agent
from ..config import Config
from ..llm.base import LLMClient
from .picker import pick
from .store import (
    GlossaryOccurrenceMatcher,
    GlossaryStore,
    GlossaryTerm,
    _is_structural_reject,
    is_speech_marker,
    source_matches_text,
    split_parenthetical_source,
)


def _text(value: object, default: str = "") -> str:
    """把模型返回的标量字段规整为字符串。"""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return default


def _render_lookup_hits(lookup_cache: dict, source_text: str) -> str:
    """從 lookup_cache 構建 $lookup_hits 注入段。

    只渲染 source_text 中出現的讀音對應的候選（命中源文才注入）。
    無命中時回傳空串（行為與未啟用 picker 完全一致）。
    """
    lines: list[str] = []
    for reading, entry in lookup_cache.items():
        if not isinstance(entry, dict) or entry.get("status") != "hit":
            continue
        candidates = entry.get("candidates") or []
        if not candidates:
            continue
        # 只注入 source_text 中出現的讀音（防全量注入炸 prompt）
        if reading not in source_text:
            continue
        # 件數降序（與注入段標頭一致；pick 亦取件數最高者）
        ranked = sorted(candidates, key=lambda c: c.get("count", 0), reverse=True)
        items = "、".join(f"{c.get('kanji')}({c.get('count', 0)}件)" for c in ranked)
        if items:
            lines.append(f"讀音「{reading}」：{items}")
    if not lines:
        return ""
    return "【聯網查詢候選（人名漢字，件數降序）】\n" + "\n".join(lines) + "\n"


def render_nlp_annotations(lexical_evidence: dict | None) -> str:
    """把章級 NLP 詞彙證據序列化為注入段；無資料時回空串（byte 相同退化）。

    注入段含標頭與換行，由模板佔位直接拼接；空串時輸出與未開 NLP 完全一致。

    **A2（2026-08-16 主上裁示）**：extractor 只吃 ``*_reviewed`` 組——
    ``entities_reviewed`` / ``nouns_reviewed``（reviewed = manual dict ner
    條目 surface，由 ``_load_lexical_evidence`` 拆分）；``*_noreview`` 退
    待辦（``lexicon --side new`` 顯示），**不注入 prompt**。舊兩組形狀
    （``entities`` / ``nouns``）向後相容照舊渲染。
    """
    if not isinstance(lexical_evidence, dict):
        return ""
    if "entities_reviewed" in lexical_evidence or "nouns_reviewed" in lexical_evidence:
        nouns = lexical_evidence.get("nouns_reviewed") or []
        entities = lexical_evidence.get("entities_reviewed") or []
    else:
        nouns = lexical_evidence.get("nouns") or []
        entities = lexical_evidence.get("entities") or []
    lines: list[str] = []
    if nouns:
        items = "、".join(
            f"{item.get('surface')}({item.get('occurrence_count', 0)})"
            for item in nouns
            if isinstance(item, dict) and item.get("surface")
        )
        if items:
            lines.append(f"高频名词（源文）：{items}")
    if entities:
        items = "、".join(
            f"{item.get('surface')}/{item.get('label')}({item.get('occurrence_count', 0)})"
            for item in entities
            if isinstance(item, dict) and item.get("surface")
        )
        if items:
            lines.append(f"命名实体（源文）：{items}")
    if not lines:
        return ""
    return (
        "【源文 NLP 標註（tok+pos+ner 聚合，供參考：源文名詞與實體）】\n"
        + "\n".join(lines)
        + "\n\n"
    )


@dataclass(frozen=True)
class TranslatedSegmentEvidence:
    """一个已翻译段落及其书内位置，供新术语回查首次译法。"""

    chapter: int
    segment: int
    source: str
    target: str


class GlossaryExtractor(Agent):
    def __init__(self, client: LLMClient, config: Config):
        super().__init__(client, config)
        self._recurrence_corpus: str | None = None
        self._recurrence_matcher: GlossaryOccurrenceMatcher | None = None
        self._recurrence_cache: dict[tuple[str, str, tuple[str, ...]], bool] = {}

    def _recurring_existing_terms(
        self,
        terms: list[GlossaryTerm],
        source_corpus: str,
    ) -> list[GlossaryTerm]:
        """返回全书至少出现两次的既有术语，并缓存逐条全文匹配结果。"""
        if source_corpus is not self._recurrence_corpus:
            self._recurrence_corpus = source_corpus
            self._recurrence_matcher = GlossaryOccurrenceMatcher(source_corpus)
            self._recurrence_cache.clear()

        assert self._recurrence_matcher is not None
        missing: list[GlossaryTerm] = []
        for term in terms:
            signature = (term.source, term.type, tuple(term.aliases))
            if signature not in self._recurrence_cache:
                missing.append(term)

        if missing:
            matched = {
                (term.source, term.type, tuple(term.aliases))
                for term in self._recurrence_matcher.recurring_terms(missing)
            }
            for term in missing:
                signature = (term.source, term.type, tuple(term.aliases))
                self._recurrence_cache[signature] = signature in matched

        return [
            term
            for term in terms
            if self._recurrence_cache[(term.source, term.type, tuple(term.aliases))]
        ]

    def extract(
        self,
        source_text: str,
        target_text: str,
        existing: list[GlossaryTerm],
        *,
        nlp_annotations: str | None = None,
        style: str = "",
        lookup_hits: str = "",
    ) -> list[GlossaryTerm]:
        """从一组原译文中抽取有效术语，并清洗模型返回的字段类型。

        ``nlp_annotations`` 為已序列化的源文 NLP 注入段（prepare --nlp 產出）；
        None 或空串時輸出與未開 NLP 完全一致。
        ``style`` 為书级风格简报（含分级/语域/角色表），供把握全书称呼习惯；
        空串時不注入，向后兼容旧调用方。
        ``lookup_hits`` 為聯網查詢結果注入段（term-target picker，09-07）；
        空串時不注入，行為與未啟用 picker 完全一致。
        """
        system = prompts.render("glossary_extractor_system", src=self.src, tgt=self.tgt)
        system = self._with_regional_system(system)
        user = prompts.render(
            "glossary_extractor_user",
            src=self.src,
            tgt=self.tgt,
            glossary=prompts.render_glossary(existing, note_max_len=24),
            source=source_text,
            target=target_text,
            nlp_annotations="",  # R4v2（08-25-glossary-extract-gates）：glossary 抽取端停用 NLP 注入
            style=style,
            lookup_hits=lookup_hits,
        )
        raw = self._ask_json(system, user, tier="cheap", key="terms", default=[])
        terms: list[GlossaryTerm] = []
        for d in self.dict_items(raw):
            source = _text(d.get("source"))
            target = _text(d.get("target"))
            # A（08-26-glossary-parenthetical-cleanup）：source 形如 `xxx(yyy)` 先拆，
            # 內層 xxx 須命中源文（mapping source first），否則不拆。outer 可補空 target。
            _split = split_parenthetical_source(source, source_text)
            if _split is not None:
                source, _outer = _split
                if not target:
                    target = _outer
            if not source or not target:
                continue
            # R2 結構性拒收：整句 / 超長 source 直接丟棄，不進 deterministic 驗證。
            if _is_structural_reject(source):
                continue
            # 代名詞/敬語 stoplist（09-04-speech-dialog-attrib）：說話標記不進
            # glossary 主條目，auto 抽取路徑在此丟棄（只可作人名 alias）。
            if is_speech_marker(source):
                continue
            # deterministic 驗證：source 必須命中源文、target 必須命中譯文，
            # 防止模型憑空捏造術語污染 glossary SSOT；未命中直接 reject。
            if not source_matches_text(source, source_text):
                continue
            if not source_matches_text(target, target_text):
                continue
            raw_aliases = d.get("aliases")
            aliases = raw_aliases if isinstance(raw_aliases, list) else []
            gender = _text(d.get("gender"))
            terms.append(
                GlossaryTerm(
                    source=source,
                    target=target,
                    reading=_text(d.get("reading")),
                    # 優先讀 type_primary（相容已跑過的中間版本 prompt），回退 type；
                    # 值過白名單由 validate_term_claim 歸一化。type_secondary 直接讀。
                    type=_text(d.get("type_primary")) or _text(d.get("type")) or "TERM",
                    type_secondary=_text(d.get("type_secondary")),
                    gender="" if gender == "未知" else gender,
                    aliases=[alias for a in aliases if (alias := _text(a))],
                    note=_text(d.get("note")),
                    provenance="auto",
                )
            )
        return terms

    @staticmethod
    def _first_occurrences(
        terms: list[GlossaryTerm],
        store: GlossaryStore,
        history: Iterable[TranslatedSegmentEvidence],
        before: tuple[int, int],
    ) -> dict[str, TranslatedSegmentEvidence]:
        """找到尚未入库术语在指定位置之前的首个已译段落。"""
        pending = {term.source for term in terms if store.get_term(term.source) is None}
        if not pending:
            return {}

        first: dict[str, TranslatedSegmentEvidence] = {}
        ordered_history = sorted(history, key=lambda item: (item.chapter, item.segment))
        for evidence in ordered_history:
            if (evidence.chapter, evidence.segment) >= before:
                continue
            for source in pending:
                if source in first:
                    continue
                if source_matches_text(source, evidence.source):
                    first[source] = evidence
            if len(first) == len(pending):
                break
        return first

    def _align_with_first_occurrences(
        self,
        terms: list[GlossaryTerm],
        occurrences: dict[str, TranslatedSegmentEvidence],
    ) -> tuple[list[GlossaryTerm], int, int]:
        """用首次译文校准候选译名；无法可靠判定的历史命中项暂不入库。"""
        if not occurrences:
            return terms, 0, 0

        candidates = []
        for term in terms:
            evidence = occurrences.get(term.source)
            if evidence is None:
                continue
            candidates.append(
                {
                    "source": term.source,
                    "proposed_target": term.target,
                    "first_occurrence": {
                        "chapter": evidence.chapter,
                        "segment": evidence.segment,
                        "source": evidence.source,
                        "target": evidence.target,
                    },
                }
            )

        system = prompts.render("glossary_history_system", src=self.src, tgt=self.tgt)
        system = self._with_regional_system(system)
        user = prompts.render(
            "glossary_history_user",
            src=self.src,
            tgt=self.tgt,
            candidates_json=json.dumps(candidates, ensure_ascii=False, indent=2),
        )
        raw = self._ask_json(system, user, tier="cheap", key="terms", default=[])
        resolved = {
            source: target
            for item in self.dict_items(raw)
            if (source := _text(item.get("source"))) in occurrences
            and (target := _text(item.get("target")))
        }

        aligned: list[GlossaryTerm] = []
        unresolved = 0
        for term in terms:
            if term.source not in occurrences:
                aligned.append(term)
                continue
            target = resolved.get(term.source)
            if not target:
                unresolved += 1
                continue
            aligned.append(replace(term, target=target))
        return aligned, len(resolved), unresolved

    def extract_and_store(
        self,
        store: GlossaryStore,
        source_text: str,
        target_text: str,
        chapter: int,
        *,
        history: Iterable[TranslatedSegmentEvidence] = (),
        before: tuple[int, int] | None = None,
        source_corpus: str | None = None,
        nlp_annotations: str | None = None,
        style: str = "",
        lookup_cache: dict | None = None,
    ) -> dict[str, int]:
        """抽取术语并入库；新术语优先沿用其首次历史译法。

        ``history`` 仅包含已有译文证据。若新术语在 ``before`` 位置之前出现，
        会先用首次出现的原译文校准 target；历史证据无法判定时暂不入库，
        避免把后出的候选译名锁定并污染后文。

        传入 ``source_corpus`` 时，抽取提示词只注入在全书源文中累计出现至少
        两次的既有术语。低频术语仍保留在数据库中，只是不再反复占用抽取上下文。

        ``nlp_annotations`` 為源文 NLP 注入段（prepare --nlp 產出），
        穿透給 ``extract``；None 時不注入。
        ``style`` 為书级风格简报，穿透給 ``extract``；空串時不注入。
        """
        all_existing = store.all_terms()
        existing = (
            self._recurring_existing_terms(all_existing, source_corpus)
            if source_corpus is not None
            else all_existing
        )
        # 只注入本批源文命中的既有术语：与 translator 的章级裁剪同机制，
        # 避免全量表（可 >100k 字元）随书增长主导每次抽取请求的 prompt。
        existing = GlossaryStore.terms_in(existing, source_text)
        # term-target picker：從 lookup_cache 構建 $lookup_hits 注入段（有命中才注入，
        # 無 cache 時空串 → 行為與未啟用 picker 完全一致）。
        lookup_hits_str = _render_lookup_hits(lookup_cache, source_text) if lookup_cache else ""
        terms = self.extract(
            source_text,
            target_text,
            existing,
            nlp_annotations="",  # R4v2：停用 NLP 注入（見 extract()）
            style=style,
            lookup_hits=lookup_hits_str,
        )
        occurrences = (
            self._first_occurrences(terms, store, history, before) if before is not None else {}
        )
        terms, aligned, unresolved = self._align_with_first_occurrences(terms, occurrences)
        summary = {
            "inserted": 0,
            "conflict": 0,
            "unchanged": 0,
            "history_matched": len(occurrences),
            "history_aligned": aligned,
            "history_unresolved": unresolved,
        }
        for t in terms:
            evidence = occurrences.get(t.source)
            t.first_chapter = evidence.chapter if evidence is not None else chapter
            # term-target picker（B 權威式）：字面證據 gate 之後、validate_term_claim 之前。
            # 有讀音的術語（如人名）走 picker 定稿；無讀音或無 cache 時保持 LLM 候選。
            if t.reading and lookup_cache:
                cached = lookup_cache.get(t.reading)
                hits: list[dict] = []
                if cached and cached.get("status") == "hit":
                    hits = cached.get("candidates") or []
                picked_target, _reason = pick(t.source, t.reading, t.type, hits, lang=self.src)
                if picked_target:
                    t = replace(t, target=picked_target)
            try:
                t = store.validate_term_claim(
                    t,
                    writer="extractor",
                    expected_source=t.source,
                    source_evidence=source_text,
                )
            except ValueError:
                continue
            result = store.upsert_term(t, chapter=chapter)
            summary[result] = summary.get(result, 0) + 1
        return summary
