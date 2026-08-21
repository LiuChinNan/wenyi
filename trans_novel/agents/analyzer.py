"""全局分析 Agent（强档）。

通读样章，产出风格指南、角色圣经（含性别/语气）、初始术语候选，
并把角色/术语种入术语库，作为全书翻译的统一基准。
"""

from __future__ import annotations

import json
import unicodedata
from typing import Any

from ..glossary.store import TYPE_PERSON, GlossaryStore, GlossaryTerm, source_matches_text
from . import prompts
from .base import Agent

# 逐章证据准入：LLM 产出昂贵，除 glossary SSOT 键外，不得因长度丢弃任何栏位。
# 仅守三道闸：① source 字面命中章源文（防捏造实体）② 控制字符（防注入）
# ③ schema 白名单（防越权栏位）。长度上限是 glossary store 的 SSOT 键约束
# （store.py:_MAX_TERM_LEN），证据层不重复施加长度闸。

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
    """准入判定：source 须命中章源文；所有字符串字段无控制字符。

    不对字段长度设限——LLM 产出昂贵，描述性栏位（note/age/sexual_*）本就该写长。
    巢状 dict/list 字段（sexual_desire_and_arousal / illustrate_reference）递归校验
    其字符串值的控制字符。长度上限由 glossary store 的 SSOT 键约束负责。
    """
    if not source or not source_matches_text(source, source_text):
        return False
    for field in fields:
        if isinstance(field, str):
            if _has_control_char(field):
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


def drop_unknown(value: Any) -> Any:
    """递归丢弃「不明」/空值（预滤波，纯函数，零 LLM）。

    - 字符串为「不明」或空白 → None；
    - 巢状 dict/list 递归过滤，空结果 → None；
    - 数字/布尔等标量原样保留。
    cheap 累積与 merge 输入共用此滤波，保证「不明」/空值不进入 rich 圣经。
    """
    if isinstance(value, str):
        s = value.strip()
        if not s or s == "不明":
            return None
        return s
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for k, v in value.items():
            cv = drop_unknown(v)
            if cv is not None:
                cleaned[k] = cv
        return cleaned if cleaned else None
    if isinstance(value, list):
        cleaned_list = [drop_unknown(v) for v in value]
        cleaned_list = [v for v in cleaned_list if v is not None]
        return cleaned_list if cleaned_list else None
    if value is None:
        return None
    return value


def _prefer_known(base: Any, override: Any) -> Any:
    """merge 语义（递归）：override 有值（非「不明」/非空）取 override，否则取 base（若有值）。

    保证「『不明』視為 absence，優先保留抽樣/任一章有值者」——LLM merge 輸出
    把 rich 欄位填「不明」時，不覆寫抽樣或既有章節證據的有值者。
    """
    if isinstance(override, dict) or isinstance(base, dict):
        b = base if isinstance(base, dict) else {}
        o = override if isinstance(override, dict) else {}
        result: dict[str, Any] = {}
        for k in set(b) | set(o):
            r = _prefer_known(b.get(k), o.get(k))
            if r is not None:
                result[k] = r
        return result if result else None
    ov = drop_unknown(override)
    if ov is not None:
        return ov
    return drop_unknown(base)


def normalize_chapter_evidence(source_text: str, raw: Any) -> dict[str, Any]:
    """逐章证据准入闸（纯函数，零 LLM）：清洗并校验模型输出的章节证据。

    丢弃（不崩溃、不静默截断、绝不写入无效数据）：
    - ``source`` 未出现在章源文的角色/术语（模型捏造实体）；
    - 任一字符串字段含控制字符（Cc，防注入）；
    - 非 schema 字段（防模型注入无关数据）。

    不对栏位长度设限：LLM 产出昂贵，描述性栏位（note/age/sexual_*/style_note）
    允许写长；长度约束仅 glossary store 的 SSOT 键（source/target）负责。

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
    if _has_control_char(style_note):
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

    def analyze_chapter(
        self,
        source_text: str,
        book_brief: str,
        known_context: str = "",
    ) -> dict[str, Any]:
        """逐章分析（cheap tier）：该章角色/术语/风格偏差。失败回退 {}。

        ``known_context`` 为前序章节累积的 merged {character/term} 知识（纯
        Python derive，丢「不明」/空值），供本章分析参考（全回馈，Q1=A）。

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
            known_context=known_context or "（无）",
            source=source_text[:8000],
        )
        data = self._ask_json(system, user, tier="cheap", default={})
        return normalize_chapter_evidence(source_text, data)

    def merge_character_bible(
        self,
        source: str,
        sampling_entry: dict[str, Any],
        chapter_evidence: list[dict[str, Any]],
        book_brief: str = "",
    ) -> dict[str, Any]:
        """逐角色 strong LLM 高熵归并：以抽样圣经 entry 为基底，融合该角色全部
        章节证据，输出 merged rich entry。

        - 无章节证据 → 直接返回抽样 entry（零 LLM）。
        - LLM 失败 / 非对象 / 无有效输出 → 回退抽样 entry（不中断管线，
          error-handling.md Agent 契约）。
        - source 身份绑定：模型不得换掉 source（与 glossary 身份守卫生一致）。
        - 输出经 ``_prefer_known`` 融合：LLM 把 rich 欄位填「不明」/空值时不覆写
          抽樣/既有章節證據的有值者。
        """
        base = dict(sampling_entry) if isinstance(sampling_entry, dict) else {}
        if not chapter_evidence:
            return base
        system = prompts.render("merge_character_system", src=self.src, tgt=self.tgt)
        user = prompts.render(
            "merge_character_user",
            src=self.src,
            tgt=self.tgt,
            source=source,
            sampling=json.dumps(base, ensure_ascii=False, indent=2) if base else "（无）",
            chapter_evidence=json.dumps(chapter_evidence, ensure_ascii=False, indent=2),
            book_brief=book_brief or "（无）",
        )
        data = self._ask_json(system, user, tier="strong", default=None)
        if not isinstance(data, dict):
            return base
        merged = {k: _clean_field(data.get(k)) for k in _CHARACTER_FIELDS}
        # 身份绑定：source 以期望值为准（模型不得换掉 source）。
        merged["source"] = source
        # LLM 可能漏掉实际章证据中的 rich 字段；先以抽样为优先基底补全这些
        # 已知值，再让 LLM 的非空输出覆盖。这样「不明」或遗漏都不会抹掉证据。
        evidence_base = dict(base)
        for evidence in chapter_evidence:
            if not isinstance(evidence, dict):
                continue
            for key in _CHARACTER_FIELDS:
                evidence_base[key] = _prefer_known(evidence.get(key), evidence_base.get(key))
        evidence_base["source"] = source
        # 融合：override（LLM 输出）有值者优先，否则保留抽样或章节证据的有值者。
        result: dict[str, Any] = {}
        for k in _CHARACTER_FIELDS:
            r = _prefer_known(evidence_base.get(k), merged.get(k))
            if r is not None:
                result[k] = r
        return result if result else base

    def rich_bible_brief(self, analysis: dict[str, Any]) -> str:
        """把 merged rich 角色圣经渲染成给译者的 side-info（age/sexual cues/illustrate_reference/note）。

        仅当 analysis 含 rich 角色时返回非空串；每个角色一段，含完整 rich 字段
        （「不明」/空值跳过）。供翻译 prompt 注入，作为角色一致性 side-info。
        """
        chars = self.dict_items(analysis.get("characters"))
        if not chars:
            return ""
        lines = ["【角色圣经（rich）】"]
        for c in chars:
            name = c.get("target") or c.get("source") or ""
            lines.append(f"- {name}({c.get('source', '')})")
            for key, tag in (
                ("gender", "性别"),
                ("human", "种族"),
                ("age", "年龄"),
                ("note", "性格/语气"),
                ("sexual_excitation_cues", "性唤起线索"),
                ("sexual_inhibition_cues", "性抑制线索"),
                ("sexual_desire_and_arousal", "性欲与唤起"),
                ("illustrate_reference", "插画参考"),
            ):
                val = c.get(key)
                if val is None:
                    continue
                if isinstance(val, dict):
                    inner = "；".join(
                        f"{k}: {v}"
                        for k, v in val.items()
                        if v is not None and str(v).strip() and str(v).strip() != "不明"
                    )
                    if inner:
                        lines.append(f"  {tag}: {inner}")
                else:
                    s = str(val).strip()
                    if s and s != "不明":
                        lines.append(f"  {tag}: {s}")
        return "\n".join(lines)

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
