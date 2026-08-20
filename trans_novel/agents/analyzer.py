"""全局分析 Agent（强档）。

通读样章，产出风格指南、角色圣经（含性别/语气）、初始术语候选，
并把角色/术语种入术语库，作为全书翻译的统一基准。
"""

from __future__ import annotations

import unicodedata
from typing import Any

from ..glossary.store import TYPE_PERSON, GlossaryStore, GlossaryTerm, source_matches_text
from . import prompts
from .base import Agent

# 逐章证据准入：source/target 长度上限与 glossary store 一致（防模型无界写入）。
_MAX_TERM_LEN = 64

# 逐章证据 schema 字段（非 schema 字段一律丢弃，防模型注入无关数据）。
# 含主上自调的 sexual/illustrate_reference 巢状字段——须保留，勿删减。
_CHARACTER_FIELDS = (
    "source",
    "target",
    "reading",
    "gender",
    "note",
    "human",
    "age",
    "sexual_excitation_cues",
    "sexual_inhibition_cues",
    "sexual_desire_and_arousal",
    "illustrate_reference",
)
_TERM_FIELDS = ("source", "target", "reading", "type", "note")


def _text(value: Any, default: str = "") -> str:
    """把模型字段规整为文本；嵌套对象等非标量值直接回退。"""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return default


def _has_control_char(text: str) -> bool:
    """判断文本是否含控制字符（C0/C1），防模型输出写入不可见字符。"""
    return any(unicodedata.category(ch) == "Cc" for ch in text)


def _clean_field(value: Any) -> Any:
    """把模型字段规整为文本；嵌套 dict/list 保留原样（sexual/illustrate_reference 巢状）；非标量标量回退空串。"""
    if isinstance(value, dict):
        return {k: _clean_field(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean_field(v) for v in value]
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return ""


def _valid_claim(source: str, fields: list[Any], source_text: str) -> bool:
    """准入判定：source 须命中章源文；所有**字符串**字段无控制字符、不超长。

    巢状 dict/list 字段（sexual_desire_and_arousal / illustrate_reference）递归校验
    其字符串值，不因长度 >64 丢弃（那是给插画师的自由文本，非 SSOT 身份字段）。
    """
    if not source or not source_matches_text(source, source_text):
        return False
    for field in fields:
        if isinstance(field, str):
            if _has_control_char(field) or len(field) > _MAX_TERM_LEN:
                return False
        elif isinstance(field, dict):
            if not _valid_claim_recursive(field):
                return False
        elif isinstance(field, list):
            if not _valid_claim_recursive(field):
                return False
    return True


def _valid_claim_recursive(value: Any) -> bool:
    """递归校验巢状结构：字符串值无控制字符即可（不设长度上限）。"""
    if isinstance(value, str):
        return not _has_control_char(value)
    if isinstance(value, dict):
        return all(_valid_claim_recursive(v) for v in value.values())
    if isinstance(value, list):
        return all(_valid_claim_recursive(v) for v in value)
    return True


def normalize_chapter_evidence(source_text: str, raw: Any) -> dict[str, Any]:
    """逐章证据准入闸（纯函数，零 LLM）：清洗并校验模型输出的章节证据。

    丢弃（不崩溃、不静默截断、绝不写入无效数据）：
    - ``source`` 未出现在章源文的角色/术语（模型捏造实体）；
    - 任一字符串字段含控制字符（Cc）；
    - source/target 超长（> ``_MAX_TERM_LEN``=64）；
    - 非 schema 字段。

    仅保留 ``characters`` / ``terms`` / ``style_note`` 三个 schema 字段。
    """
    if not isinstance(raw, dict):
        return {}
    source_text = source_text or ""
    characters: list[dict[str, str]] = []
    raw_characters = raw.get("characters")
    for item in raw_characters if isinstance(raw_characters, list) else []:
        if not isinstance(item, dict):
            continue
        cleaned = {k: _clean_field(item.get(k)) for k in _CHARACTER_FIELDS}
        if not _valid_claim(cleaned["source"], list(cleaned.values()), source_text):
            continue
        characters.append(cleaned)
    terms: list[dict[str, str]] = []
    raw_terms = raw.get("terms")
    for item in raw_terms if isinstance(raw_terms, list) else []:
        if not isinstance(item, dict):
            continue
        cleaned = {k: _clean_field(item.get(k)) for k in _TERM_FIELDS}
        if not _valid_claim(cleaned["source"], list(cleaned.values()), source_text):
            continue
        terms.append(cleaned)
    style_note = _clean_field(raw.get("style_note"))
    if _has_control_char(style_note) or len(style_note) > _MAX_TERM_LEN:
        style_note = ""
    out: dict[str, Any] = {"characters": characters, "terms": terms}
    if style_note:
        out["style_note"] = style_note
    return out


class Analyzer(Agent):
    def analyze(self, sample_text: str) -> dict[str, Any]:
        """分析样本文本，并返回经过类型清洗的风格、角色和术语信息。"""
        system = prompts.render("analyzer_system", src=self.src, tgt=self.tgt)
        # F2：样章含内联 <X-NER> 标注时，附加内联标注理解规则。
        if "<X-NER" in sample_text:
            system += "\n" + prompts.INLINE_ANNOTATION_RULE
        user = prompts.render("analyzer_user", src=self.src, tgt=self.tgt, sample=sample_text)
        # 不传 default：分析失败照常抛出，由调用方决定（prepare 阶段失败应显式暴露）
        data = self._ask_json(system, user, tier="strong")
        if not isinstance(data, dict):
            data = {}
        for key in (
            "genre",
            "tone",
            "style_guide",
            "narration",
            "pacing",
            "register",
            "dialogue_style",
            "rhetoric",
        ):
            data[key] = _text(data.get(key))
        data["characters"] = self.dict_items(data.get("characters"))
        data["terms"] = self.dict_items(data.get("terms"))
        return data

    def seed_glossary(
        self,
        store: GlossaryStore,
        analysis: dict[str, Any],
        *,
        final: bool = False,
    ) -> int:
        """把分析得到的角色/术语种入术语库，返回写入条目数。

        ``final=False``（抽样热身，PROVISIONAL）：写 ``status="provisional"``
        占位（待书级汇总覆写），``first_chapter`` 硬编码 0（历史行为）。
        ``final=True``（书级汇总，FINAL）：逐条读 entry 自带的
        ``first_chapter``，经 ``upsert_term(replace_provisional=True)`` 覆写
        抽样热身占位（target/first_chapter 全量替换、状态转 ``ok``），但
        绝不覆写人工/已核准（status=ok/conflict）的既有条目——target 不同
        则记冲突（sacrosanct）。
        """
        count = 0
        for ch in self.dict_items(analysis.get("characters")):
            source = _text(ch.get("source"))
            target = _text(ch.get("target"))
            if not source or not target:
                continue
            fc = int(ch.get("first_chapter", 0)) if final else 0
            store.upsert_term(
                GlossaryTerm(
                    source=source,
                    target=target,
                    reading=_text(ch.get("reading")),
                    type=TYPE_PERSON,
                    gender=_text(ch.get("gender")),
                    note=_text(ch.get("note")),
                    first_chapter=fc,
                    status="ok" if final else "provisional",
                ),
                chapter=fc,
                replace_provisional=final,
            )
            count += 1
        for tm in self.dict_items(analysis.get("terms")):
            source = _text(tm.get("source"))
            target = _text(tm.get("target"))
            if not source or not target:
                continue
            fc = int(tm.get("first_chapter", 0)) if final else 0
            store.upsert_term(
                GlossaryTerm(
                    source=source,
                    target=target,
                    reading=_text(tm.get("reading")),
                    type=_text(tm.get("type"), "术语"),
                    note=_text(tm.get("note")),
                    first_chapter=fc,
                    status="ok" if final else "provisional",
                ),
                chapter=fc,
                replace_provisional=final,
            )
            count += 1
        return count

    def analyze_chapter(self, source_text: str, book_brief: str) -> dict[str, Any]:
        """逐章分析（cheap tier）：该章角色/术语/风格偏差。失败回退 {}。

        返回结果经 ``normalize_chapter_evidence`` 准入闸清洗（纯函数）：捏造
        source / 控制字符 / 超长 / 非 schema 字段一律丢弃，绝不写入无效数据。
        """
        if not source_text.strip():
            return {}
        system = prompts.render("analyzer_chapter_system", src=self.src, tgt=self.tgt)
        # F2：章源文含内联 <X-NER> 标注时，附加内联标注理解规则。
        if "<X-NER" in source_text:
            system += "\n" + prompts.INLINE_ANNOTATION_RULE
        user = prompts.render(
            "analyzer_chapter_user",
            src=self.src,
            tgt=self.tgt,
            book_brief=book_brief or "（无）",
            source=source_text[:8000],
        )
        data = self._ask_json(system, user, tier="cheap", default={})
        return normalize_chapter_evidence(source_text, data)

    def style_brief(self, analysis: dict[str, Any]) -> str:
        """把分析结果浓缩成给译者注入的风格/角色简报。"""
        lines = []
        if analysis.get("genre"):
            lines.append(f"体裁：{analysis['genre']}")
        if analysis.get("tone"):
            lines.append(f"语气文体：{analysis['tone']}")
        if analysis.get("style_guide"):
            lines.append(f"风格指南：{analysis['style_guide']}")
        # 细粒度风格维度（旧 analysis.json 缺字段时自动跳过，向后兼容）
        for key, tag in (
            ("narration", "叙事"),
            ("pacing", "句式节奏"),
            ("register", "语域"),
            ("dialogue_style", "对话风格"),
            ("rhetoric", "修辞"),
        ):
            if analysis.get(key):
                lines.append(f"{tag}：{analysis[key]}")
        chars = self.dict_items(analysis.get("characters"))
        if chars:
            lines.append("角色：")
            for c in chars:
                g = f"，{c.get('gender')}" if c.get("gender") else ""
                note = f"，{c.get('note')}" if c.get("note") else ""
                lines.append(
                    f"  - {c.get('target', c.get('source', ''))}({c.get('source', '')}{g}{note})"
                )
        return "\n".join(lines)
