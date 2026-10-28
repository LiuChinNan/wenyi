"""SQLite 术语库。

两张表：
- glossary：专有名词对照表（source 唯一）。同 source 出现不同 target 时保留当前
  译法，并把候选译法记入 term_conflicts，等待人工裁决。
- term_conflicts：待裁决的译法冲突日志，供人工复核。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import tempfile
import time
import unicodedata
from dataclasses import dataclass, field, replace
from typing import Any

# 术语主要类型 SSOT（新词表，2026-08-26 取代旧中文 TERM_TYPE_ORDER）。
# 命名实体 → OntoNotes 5.0 NER 类型；非 NER 词汇 → 受控 enum。
# 旧中文类型（人物/地名/组织/术语/招式/称谓/敬称/口癖/固定表达）为 legacy 值，
# 读取时容忍不炸（from_row），新写入一律此词表；白名单外归一到 TYPE_TERM。
TERM_TYPE_PRIMARY_ORDER = (
    # OntoNotes 5.0 NER 类型
    "PERSON", "GPE", "ORG", "LOCATION", "FAC", "LOC",
    "WORK_OF_ART", "EVENT", "NORP", "PRODUCT", "LANGUAGE",
    "DATE", "TIME", "CARDINAL", "ORDINAL", "PERCENT", "MONEY", "QUANTITY",
    # 非 NER 受控 enum
    "TERM", "CONCEPT", "SETTING", "BODY_PART", "ACTION", "STATE", "TITLE", "ITEM",
    # 外國語（09-04-foreign-lang-extract-type）：外語在源文直出或經源文文字/片假名轉寫
    "FOREIGN_LANG",
    # 成語/俗語/歌詞/劇文/文化承載詞（09-05-glossary-idiom-split）：不建議直翻的
    # 文化承載短語；出現 1 次亦收（豁免日常通用詞不收門檻）。
    "IDIOM",
)
TERM_TYPE_PRIMARY_SET: frozenset[str] = frozenset(TERM_TYPE_PRIMARY_ORDER)

# 約束分級（10-28-glossary-binding-tier）：專名類 type 採硬錨（譯法與所指必須全書一致），
# 其餘（描述性/擬聲擬態/狀態/動作/稱謂/外語/成語等）採語義錨（target 為語義錨點，可語境化）。
# binding 純派生，不落 DB 欄；僅此一處定義分級集合，禁止在 prompt 或他模組再複製。
# SETTING 入硬錨：設定名所指即世界觀本體，漂移 = 世界觀漂移。
# PRODUCT/ITEM/TITLE 不入：PRODUCT 多為通名混入，TITLE 敬稱/稱謂准許隨場景。
TERM_TYPE_RIGID_SET: frozenset[str] = frozenset({
    "PERSON", "GPE", "ORG", "LOCATION", "FAC", "LOC",
    "WORK_OF_ART", "EVENT", "NORP", "SETTING",
})


def binding_of(term_type: str) -> str:
    """回傳 type 的約束等級：``"rigid"``（專名硬錨）或 ``"anchor"``（描述性語義錨）。

    白名單外／legacy／未知值一律落 ``"anchor"``（寬鬆方向：不把描述詞誤鎖成硬約束）。
    """
    return "rigid" if term_type in TERM_TYPE_RIGID_SET else "anchor"


# ── note 樣板剝離（10-28-note-boilerplate-ingest-gate）─────────────────────────
# note 欄位的「譯法一致性約束」（全書統一/須一致…）與「批內 provenance 噪聲」
# （本批出現/譯為…）對下游 prompt 毫無資訊價值，卻每輪被注入。此處是全倉唯一
# 一份 pattern（prompts.render_glossary 只呼叫函數，不持有常數）。
# 硬排除（違反即缺陷）：含 `原語:` 的句子——validate_term_claim 的 FOREIGN_LANG
# 閘依賴它；含 `理由` 的句子——merge 的合併裁決理由屬關聯資訊，非約束樣板。
# 樣本核對見 .trellis/tasks/10-28-note-boilerplate-ingest-gate/research/pattern-samples.md
_NOTE_SENTENCE_DELIMITERS = "。！？；\n."
# 子句切分（2026-10-28 修訂：句級 → 子句級，全庫量測依據見 PRD 修訂記錄）：
# 句內「語義子句，約束子句」混合時，句級會連語義一起丟（主庫 6.3%／那些年 17.0%
# 整條 note 被剝成空）；子句級只丟命中子句（1.2%／0.0%）。
# 括註內的切分符一律不切（`（含日文假名，違反純中文規則）`、`（「小淫賊，週末…？」）`
# 類）——否則會把成對括號切斷，留下 `違反純中文規則）與…` 這種殘句
# （全庫實測 7 條：主庫 3、那些年 4；括註感知後 0 條）。
_NOTE_CLAUSE_DELIMITERS = "，,"
_NOTE_PAREN_OPEN = "（("
_NOTE_PAREN_CLOSE = "）)"
# 剝離後尾端懸掛的分隔符（刪掉尾句/尾子句留下的 `；`）：僅在確實有移除時清除。
_NOTE_TRAILING_DELIMITERS = "；;，,、"
_NOTE_HARD_EXCLUDE = ("原語:", "理由")
# P1 一致性約束句：全書/通篇/全文/整本 + 一致/統一
_NOTE_CONSISTENCY_SCOPE = re.compile(r"全書|全书|通篇|全文|整本")
_NOTE_CONSISTENCY_WORD = re.compile(r"一致|統一|统一")
# P1 一致性約束句：統一/一致 + 為/为/成/用/作 + 譯法/譯名/用語/拼寫/寫法/譯文
# `作` 與 `譯文` 皆為實證補入（2/40）：`譯文統一作「靜音」`／`譯文統一作「色色」`
# 曾漏剝離，缺的是動詞 `作` **且** 名詞集缺 `譯文`（該兩句無 譯名/譯法/用語/寫法）。
# 見 research/pattern-samples.md #13 #18。
_NOTE_CONSISTENCY_VERB = re.compile(r"為|为|成|用|作")
_NOTE_CONSISTENCY_TERM = re.compile(
    r"譯法|译法|譯名|译名|用語|用语|拼寫|拼写|寫法|写法|譯文|译文"
)
# P1 一致性約束句：必須/需/須/應/務必 + 一致/統一
# `須` 為全庫量測補入（`若後續章節再出現須統一` 類，PRD 修訂記錄）。
_NOTE_CONSISTENCY_MODAL = re.compile(r"必須|必须|需|須|须|應|应|務必")
# P1d 對照表 provenance 確認句：對照表 + 一致/統一
# （`與既有對照表「X」一致`／`確認譯名「X」與既有對照表一致`；PRD 修訂記錄）
_NOTE_CONSISTENCY_REFERENCE = re.compile(r"對照表|对照表")
# P2 批內 provenance 噪聲：本批/本章/本輪/本次 + 確認/出現/譯為/譯作/統一/用「
_NOTE_PROVENANCE_SCOPE = re.compile(r"本批|本章|本輪|本轮|本次")
_NOTE_PROVENANCE_TOKEN = re.compile(r"確認|确认|出現|出现|譯為|译为|譯作|译作|統一|统一|用「")


def _is_note_boilerplate(clause: str) -> bool:
    """判斷單一子句是否為可剝離的樣板（一致性約束 / 批內 provenance）。"""
    if any(marker in clause for marker in _NOTE_HARD_EXCLUDE):
        return False
    has_consistency_word = _NOTE_CONSISTENCY_WORD.search(clause) is not None
    if has_consistency_word and (
        _NOTE_CONSISTENCY_SCOPE.search(clause)
        or (
            _NOTE_CONSISTENCY_VERB.search(clause)
            and _NOTE_CONSISTENCY_TERM.search(clause)
        )
        or _NOTE_CONSISTENCY_MODAL.search(clause)
        or _NOTE_CONSISTENCY_REFERENCE.search(clause)  # P1d
    ):
        return True
    return bool(
        _NOTE_PROVENANCE_SCOPE.search(clause) and _NOTE_PROVENANCE_TOKEN.search(clause)
    )


def _split_keeping(text: str, delimiters: str) -> list[str]:
    """以 ``delimiters`` 任一字符切段（段含分隔符）；**括註內的切分符不切**。

    括註（`（）`/`()`）是語義註記，其內的逗號/句號不構成子句或句界；不感知括註會
    把成對括號切斷（實測 7 條殘句）。
    """
    parts: list[str] = []
    depth = 0
    start = 0
    for index, char in enumerate(text):
        if char in _NOTE_PAREN_OPEN:
            depth += 1
        elif char in _NOTE_PAREN_CLOSE:
            depth = max(depth - 1, 0)
        elif char in delimiters and depth == 0:
            parts.append(text[start : index + 1])
            start = index + 1
    tail = text[start:]
    if tail:
        parts.append(tail)
    return parts


def _strip_clauses(sentence: str) -> tuple[str, bool]:
    """逐子句剝離；回傳 (保留後句子, 是否移除過子句)。

    無任何子句命中時**原樣回傳整句**（保住「無樣板逐字不動」）；一句內全部子句
    命中時回空字串（呼叫端據此視為整句移除）。
    """
    clauses = _split_keeping(sentence, _NOTE_CLAUSE_DELIMITERS)
    kept = [clause for clause in clauses if not _is_note_boilerplate(clause)]
    if len(kept) == len(clauses):
        return sentence, False
    return "".join(kept), True


def strip_note_boilerplate(note: str) -> str:
    """剝離 note 中「譯法一致性約束」與「批內 provenance 噪聲」樣板子句。

    **子句級**處理（2026-10-28 修訂）：先以 ``。！？；\\n`` 與 ASCII ``.`` 切句，
    再以 ``，``／``,`` 切子句；**只移除命中的子句**，其餘子句逐字保留（含標點）；
    一句內全部子句命中才丟整句。最後 ``strip()``。全部命中回空字串（合法，不拋錯）。
    冪等：``strip(strip(x)) == strip(x)``。純函數、零 I/O。

    為何不用句級：句內「語義子句，約束子句」混合時，句級會連語義一起丟——全庫量測
    主庫 6.3%／那些年 17.0% 的 note 被整條剝成空（實例：`泉鏡花`、`げっ`、
    `コメンテーター`），子句級降至 1.2%／0.0%。見 PRD 修訂記錄。

    含 ``原語:`` 或 ``理由`` 的子句一律不剝離（前者為 FOREIGN_LANG 硬閘依賴，
    後者為 merge 的裁決理由）。空白 note 原樣返回；無子句被移除時逐字不動。

    僅在**確實移除過子句**時，才對結果 ``rstrip("；;，,、")``——否則刪掉尾句後
    會留下懸掛的 `；`（如 `原語: 英語 prank；`）。無移除時不碰尾端標點，保住
    「無樣板原樣返回」與冪等語義。

    本函數是全倉唯一允許丟棄 LLM 輸出的內容閘（LLM 輸出保護原則的 glossary
    例外），且**僅限 note 欄位**：source/target/aliases/extra/reading 一律不動。
    """
    if not note.strip():
        return note
    kept: list[str] = []
    removed = False
    for sentence in _split_keeping(note, _NOTE_SENTENCE_DELIMITERS):
        sentence_kept, sentence_removed = _strip_clauses(sentence)
        removed = removed or sentence_removed
        kept.append(sentence_kept)
    stripped = "".join(kept).strip()
    return stripped.rstrip(_NOTE_TRAILING_DELIMITERS).strip() if removed else stripped


# 泛型归一到此值（取代旧「术语」）；属新词表，白名单内。
TYPE_TERM = "TERM"

# 角色类型（新词表命名实体）。
TYPE_PERSON = "PERSON"

# 外國語類型（09-04-foreign-lang-extract-type）。供 FOREIGN_LANG 硬閘引用，
# 避免跨模組字面量漂移。（09-06-glossary-dump-trim 返工：prompt 注入層已改
# 有值必 export、不分 type，不再引用本常量。）
TYPE_FOREIGN_LANG = "FOREIGN_LANG"

# legacy 中文类型常量（DEPRECATED by 2026-08-26 新词表）：仅保留供旧资料
# 读取与匹配向后兼容（_SOURCE_ONLY_TYPES 旧列相容），
# 新代码与 prompt 不得再引入第二份中文清单。
TYPE_APPELLATION_LEGACY = "称谓"
TYPE_HONORIFIC_LEGACY = "敬称"
TYPE_SPEECH_LEGACY = "口癖"
TYPE_FIXED_EXPR_LEGACY = "固定表达"

_SOURCE_ONLY_TYPES = {
    TYPE_APPELLATION_LEGACY, TYPE_HONORIFIC_LEGACY,
    TYPE_SPEECH_LEGACY, TYPE_FIXED_EXPR_LEGACY,
}

_MAX_TERM_LEN = 64

# R2（08-25-glossary-extract-gates）：抽取端結構性拒收。
# 整句 / 超長 source 直接整條拒收，不截斷（遵循 LLM-OUTPUT-PRESERVATION 的
# glossary SSOT 鍵例外先例：_MAX_TERM_LEN 是既有的長度上限先例）。
# 由 extractor 與 review_term_verdict 共用（extractor 反向 import 本 predicate，
# 避免 store↔extractor 循環依賴，F4 2026-08-26）。
_SENTENCE_FINAL = ("。", "！", "？", "…", "!", "?", "｡")


def _is_structural_reject(source: str) -> bool:
    """整句或超長 source 視為結構無效，整條拒收（不截斷）。"""
    text = source.rstrip()
    if not text:
        return True
    if text.endswith(_SENTENCE_FINAL):
        return True
    if len(text) > _MAX_TERM_LEN:
        return True
    return False


# target 硬规：必须为台湾繁体中文译法，不得含日文（含假名即结构性错误）。
# 写入边界只校验语言对不变量（LANGUAGE_PAIR_RULES），违规直接拒收——绝不
# 启发式改写（salvage 已废弃，08-26-term-write-boundary-sanitize v2）。


def _has_control_char(text: str) -> bool:
    """判断文本是否含控制字符（C0/C1），防模型输出写入不可见字符。"""
    return any(unicodedata.category(ch) == "Cc" for ch in text)


def _contains_kana(text: str) -> bool:
    """判断文本是否含日文假名（平假名/片假名，含 ヴ）。

    刻意不含长音符「ー」：中文破折号/外来语中文写法可能误伤，且单独「ー」
    无假名语义（design.md 决策 1）。
    """
    return bool(re.search(r"[ぁ-んァ-ンヴ]", text))


@dataclass(frozen=True)
class LanguagePairRules:
    """语言对 target 不变量（资料驱动，非硬编码）。

    本轮回填 ``ja->zh-TW``；其它语言对（eng/zh-CN->zh-TW、zh-TW->ja）日後加
    dict 条目即可，结构已支援。``forbidden_scripts`` 为字元类正则（如假名区间）；
    ``forbidden_chars`` 为精确禁用字符（如 々）；``annotation_regexes`` 为括註
    形态正则（括註内含禁用语言即拒收）。
    """

    pair: str
    forbidden_scripts: tuple[str, ...] = ()
    forbidden_chars: tuple[str, ...] = ()
    annotation_regexes: tuple[str, ...] = ()
    note: str = ""


# 语言对 target 不变量 SSOT（08-26-term-write-boundary-sanitize v2）。
# 仅 ja->zh 回填；其它对日後加数据即可（结构已支援）。
# 同一条规则同时挂 "ja->zh-TW"（设计文档键名）与 "ja->zh"（本专案实际
# config.target_lang="zh" 推导出的语言对键），避免接线时键名不匹配导致
# 规则被静默跳过。
_JA_ZH_RULES = LanguagePairRules(
    pair="ja->zh",
    forbidden_scripts=(r"[ぁ-んァ-ヶ]",),
    forbidden_chars=("々",),
    annotation_regexes=(r"[（(][^）)]*[ぁ-んァ-ヶ々][^）)]*[)）]",),
    note="target 必须为台湾繁体中文译法，不得含日文假名、々 或含日文的括註。",
)
LANGUAGE_PAIR_RULES: dict[str, LanguagePairRules] = {
    "ja->zh-TW": _JA_ZH_RULES,
    "ja->zh": _JA_ZH_RULES,
}


def _normalize_pair_key(pair: str | None) -> str | None:
    """通用語言對鍵正規化（大小寫/底線不敏感）。

    把 ``src->tgt`` 雙方鍵各自 ``strip().lower().replace("_", "-")`` 後以
    ``->`` 重新拼接；無 ``->`` 分隔或空值回傳 None。這讓 ``ja->zh-tw`` /
    ``JA->zh_tw`` / ``ja->zh-TW`` 都命中同一把 SSOT 鑰匙，且未來任何新語言
    對（如 ``en->fr``）皆能正確查詢，不須為特定對寫死鑰匙。
    """
    if not pair:
        return None
    parts = pair.strip().split("->")
    if len(parts) != 2:
        return None
    return "->".join(p.strip().lower().replace("_", "-") for p in parts)


def get_pair_rules(pair: str | None) -> LanguagePairRules | None:
    """查詢語言對 target 不變量規則（通用鍵正規化，無 over-fit）。

    正規化雙方鍵後比對 ``LANGUAGE_PAIR_RULES`` SSOT；該語言對無規則資料
    （含 ``None``、無 ``->`` 分隔、未登記對）一律回傳 None，不拋錯。
    ``LANGUAGE_PAIR_RULES`` 資料本身不動（SSOT 鍵保持原樣），此處對查詢鍵
    與各 dict 鍵皆做正規化後比對，故底線/大小寫變體皆能命中。
    """
    if not pair:
        return None
    key = _normalize_pair_key(pair)
    if key is None:
        return None
    for rule_key, rules in LANGUAGE_PAIR_RULES.items():
        if _normalize_pair_key(rule_key) == key:
            return rules
    return None


def validate_target_for_pair(
    target: str, rules: LanguagePairRules | None
) -> str | None:
    """校验 target 是否符合语言对不变量；None=valid，非 None=机器可读 rejection reason。

    纯 predicate，不回传替代 target（绝不启发式改写）。空 target 直接 valid
    （source_only 条目，跳過 target 规则）。``rules`` 为 None（该语言对无规则数据）
    时一律 valid。
    """
    if not target:
        return None
    if rules is None:
        return None
    for script in rules.forbidden_scripts:
        if re.search(script, target):
            return f"forbidden_script:{script}"
    for ch in rules.forbidden_chars:
        if ch in target:
            return f"forbidden_char:{ch}"
    for anno in rules.annotation_regexes:
        if re.search(anno, target):
            return f"annotation_japanese:{anno}"
    return None


def review_term_verdict(
    term: GlossaryTerm, pair: str = "ja->zh-TW", source_evidence: str | None = None
) -> tuple[str, str]:
    """术语审校确定性 verdict：('keep'|'noise', reason)。

    规则（08-26-term-write-boundary-sanitize v2 R3 + R5）：逐条确定性检查，
    pass → keep；任一 fail → noise（带机器可读原因）。检查项：
    1. source 字段级：长度（_MAX_TERM_LEN）/ 控制字符 / 结构性拒收（句末标点等，
       与 extractor 同源 ``_is_structural_reject``）；
    2. target 非空时：长度 / 控制字符 / 语言对不变量（validate_target_for_pair）；
    3. type 不在白名单 → noise；
    4. source_evidence 提供且非空时，source 须命中源文（发生性校验）。
    空 target（source_only）合法 → 跳过 target 规则。人工白名单（keep=1）由调用方
    在外部无条件判 keep，此处不处理。
    """
    # 1) source 字段级校验（与 extractor 同源规则）
    if not (0 < len(term.source) <= _MAX_TERM_LEN):
        return "noise", f"source_length:{len(term.source)}"
    if _has_control_char(term.source):
        return "noise", "source_control_char"
    if _is_structural_reject(term.source):
        return "noise", "source_structural"
    # 代名词/敬语 stoplist（09-04-speech-dialog-attrib）：命中即 noise，
    # 使 glossary-review --apply 经既有 retire_term 安全停用（软删，不物理删）。
    if is_speech_marker(term.source):
        return "noise", "speech_marker"
    # 2) target 校验
    if term.target:
        if not (0 < len(term.target) <= _MAX_TERM_LEN):
            return "noise", f"target_length:{len(term.target)}"
        if _has_control_char(term.target):
            return "noise", "target_control_char"
        if _is_structural_reject(term.target):
            return "noise", "target_structural"
        reason = validate_target_for_pair(term.target, get_pair_rules(pair))
        if reason is not None:
            return "noise", f"target_rule:{reason}"
    # 3) type 白名单
    if term.type not in TERM_TYPE_PRIMARY_SET and term.type not in _SOURCE_ONLY_TYPES:
        return "noise", f"type_not_whitelisted:{term.type}"
    # 4) source 发生性（有证据时）
    if source_evidence and not source_matches_text(term.source, source_evidence):
        return "noise", "source_not_in_evidence"
    return "keep", ""


def _normalize_term_type(raw: str) -> str:
    """把 type 归一到白名单（SSOT，08-26-term-type-primary-note-split）。

    新词表（TERM_TYPE_PRIMARY_SET）与向后兼容的特殊类型（_SOURCE_ONLY_TYPES：
    称谓/敬称/口癖/固定表达，匹配逻辑依赖）原样保留；其余（幻覺 enum、旧中文
    enum、legacy 残留、空值）一律归 TYPE_TERM。这是 primary-type 的唯一归一化
    规则：validate_term_claim 与 upsert_term 共用，使 analyzer 直写路径
    （绕过 validate_term_claim）亦受其覆盖。
    """
    normalized = (raw or "").strip()
    if normalized in TERM_TYPE_PRIMARY_SET or normalized in _SOURCE_ONLY_TYPES:
        return normalized
    return TYPE_TERM


@dataclass
class GlossaryTerm:
    source: str
    target: str
    reading: str = ""
    type: str = TYPE_TERM
    type_secondary: str = ""
    gender: str = ""
    aliases: list[str] = field(default_factory=list)
    first_chapter: int | None = None
    note: str = ""
    extra: str = ""
    status: str = "ok"
    provenance: str = "unknown"
    # 人工白名单标记（glossary-review 审校时无条件判 keep）；不入 upsert 写入路径，
    # 仅由 ``set_keep`` 管理，避免常规抽取/合并流程洗掉人工标记。
    keep: bool = False

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> GlossaryTerm:
        """把 SQLite 行转换为术语对象，并恢复 JSON 编码的别名。"""
        return cls(
            source=row["source"],
            target=row["target"],
            reading=row["reading"] or "",
            type=row["type"] or TYPE_TERM,
            type_secondary=row["type_secondary"] if "type_secondary" in row.keys() else "",
            gender=row["gender"] or "",
            aliases=json.loads(row["aliases"] or "[]"),
            first_chapter=row["first_chapter"],
            note=row["note"] or "",
            extra=(row["extra"] or "") if "extra" in row.keys() else "",
            status=row["status"] or "ok",
            provenance=row["provenance"] if "provenance" in row.keys() else "unknown",
            keep=bool(row["keep"]) if "keep" in row.keys() else False,
        )


_CREATE_GLOSSARY_TABLE = """
CREATE TABLE IF NOT EXISTS glossary (
    source        TEXT PRIMARY KEY,
    target        TEXT NOT NULL,
    reading       TEXT,
    type          TEXT,
    gender        TEXT,
    aliases       TEXT,
    first_chapter INTEGER,
    note          TEXT,
    status        TEXT DEFAULT 'ok',
    provenance    TEXT DEFAULT 'unknown',
    updated_at    REAL
)
"""

_SCHEMA = (
    _CREATE_GLOSSARY_TABLE
    + ";"
    + """
CREATE TABLE IF NOT EXISTS term_conflicts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    source          TEXT NOT NULL,
    existing_target TEXT,
    proposed_target TEXT,
    chapter         INTEGER,
    note            TEXT,
    resolved        INTEGER DEFAULT 0,
    created_at      REAL
);
"""
)


# 与 epub_reader 写入 Segment.source 的振假名标记一致；匹配前剥离以免拆散子串。
_RUBY_MARK_RE = re.compile(r"〘[^〙]*〙")


def _match_text(text: str) -> str:
    """Normalize width/compatibility forms and case for glossary matching.

    同时去掉正文里的振假名标记 ``漢字〘かんじ〙`` → ``漢字``，否则
    ``与り`` 无法命中 ``与〘あずか〙り``。
    """
    if "〘" in text:
        text = _RUBY_MARK_RE.sub("", text)
    return unicodedata.normalize("NFKC", text).casefold()


_WORD_BOUNDARY_SCRIPTS = ("LATIN", "GREEK", "CYRILLIC")


def _source_pattern(key: str) -> re.Pattern[str] | None:
    """为空格分词文字构造边界正则；连续书写文字返回 None 使用子串匹配。"""
    if key.isascii():
        return re.compile(rf"(?<![a-z0-9_]){re.escape(key)}(?![a-z0-9_])")

    letters = [char for char in key if char.isalpha()]
    if not letters or not all(
        any(script in unicodedata.name(char, "") for script in _WORD_BOUNDARY_SCRIPTS)
        for char in letters
    ):
        return None

    left_boundary = r"(?<!\w)" if key[0].isalnum() else ""
    right_boundary = r"(?!\w)" if key[-1].isalnum() else ""
    return re.compile(f"{left_boundary}{re.escape(key)}{right_boundary}")


def source_matches_text(source: str, text: str) -> bool:
    """判断术语原文是否出现，并避免空格分词文字命中更长单词。

    CJK 等连续书写文字沿用规范化子串匹配；ASCII、拉丁、希腊和西里尔文字
    检查单词边界，避免 ``Ann`` 命中 ``Anna``、``гад`` 命中 ``гадкий``。
    """
    key = _match_text(source).strip()
    if not key:
        return False
    normalized_text = _match_text(text)
    if pattern := _source_pattern(key):
        return pattern.search(normalized_text) is not None
    return key in normalized_text


# 代名词/敬语/口癖 stoplist（09-04-speech-dialog-attrib + 09-05-speech-marker-ssot）：
# 这些词是说话标记（第一/第二人称代名词 + 敬语后缀），不该成为 glossary 主条目——
# 只可作人名 alias。stoplist 经 _match_text 规范化（NFKC + casefold）后比对，与
# source_matches_text 同一归一。
#
# SSOT 并集（09-05-speech-marker-ssot）：合并 store 侧与 understanding 侧两套表，
# 消除双源漂移。代名词取并集（Q1-A，主上 2026-09-05 确认）；敬语后缀两处一致。
_SPEECH_PRONOUNS_RAW = (
    # 第一人称代名词
    "俺", "僕", "私", "あたし", "わたし", "アタシ",
    # 第二人称代名词
    "お前", "きみ", "君", "おまえ",
    # 第二人称代名词变体（state 实证：あんた/テメェ 曾以 ok 入库污染 SSOT）
    "あんた", "テメェ", "てめえ",
    # 指示代名词（state 实证：ヤツ 以 ok 入库）
    "ヤツ", "やつ",
    # 并集新增（Q1-A）：understanding 侧代名词并入 store 准入
    "自分", "拙者", "我輩", "うち", "わし",
)
_HONORIFIC_SUFFIXES_RAW = (
    "さん", "くん", "ちゃん", "君", "様", "殿", "先生",
)
_SPEECH_MARKER_STOPLIST: frozenset = frozenset(
    _match_text(s) for s in (*_SPEECH_PRONOUNS_RAW, *_HONORIFIC_SUFFIXES_RAW)
)


def is_speech_marker(source: str) -> bool:
    """判断 source 是否命中代名词/敬语 stoplist（命中即不该作 glossary 主条目）。

    与 ``source_matches_text`` 同一 ``_match_text`` 归一（NFKC + casefold），
    使「アタシ」/「アタシ」大小写/全半角变体都能命中。
    """
    return _match_text(source).strip() in _SPEECH_MARKER_STOPLIST


def is_speech_mark(canon: str) -> bool:
    """判断 canonical 主条目是否为口癖/敬语（R6）。

    由 ``understanding._is_speech_mark`` 上移公开化：裸词精确命中，或归一后
    ``endswith`` 任一敬语后缀（如 田中さん）。与 ``is_speech_marker`` 同一
    ``_match_text`` 归一（NFKC + casefold），半角/兼容变体新命中属预期收紧。
    """
    normalized = _match_text(canon).strip()
    if normalized in _SPEECH_MARKER_STOPLIST:
        return True
    return any(normalized.endswith(_match_text(s)) for s in _HONORIFIC_SUFFIXES_RAW)


# 注入閘 alias 鍵止血（10-24-terms-in-alias-match-guard）：旧库存量 aliases
# 被代詞/單字污染（`我` x125 等），`terms_in` 拿 alias 掃源文時把無關條目大量
# 注入 prompt。新提案由 extractor 硬規把關，此處只管存量匹配面。
_ALIAS_PRONOUN_STOPLIST: frozenset = frozenset(
    _match_text(s)
    for s in (
        # zh 人称代詞（簡繁並列；_match_text 不做簡繁轉換）
        "我", "你", "妳", "您", "他", "她", "它", "牠",
        "咱", "俺", "咱们", "咱們",
        "我们", "我們", "你们", "你們", "妳们", "妳們",
        "他们", "他們", "她们", "她們", "它们", "它們",
        # ja 人称代詞：沿用 _SPEECH_PRONOUNS_RAW（敬語後綴不在此表）
        *_SPEECH_PRONOUNS_RAW,
        # en 人称代詞（歸一 casefold 後比對，不分大小寫）
        "i", "me", "my", "mine", "myself",
        "you", "your", "yours", "yourself", "yourselves",
        "he", "him", "his", "himself",
        "she", "her", "hers", "herself",
        "it", "its", "itself",
        "we", "us", "our", "ours", "ourselves",
        "they", "them", "their", "theirs", "themselves",
    )
)


def _alias_key_allowed(key: str) -> bool:
    """判断 alias 键是否允许参与 `terms_in` 注入匹配。

    代詞或單字 alias 鑑別力為零（`我` 出現於第一人稱敘述全文），放行只會
    把無關條目注入 prompt；source 本體鍵不受此限（呼叫方保證只傳 alias）。
    """
    normalized = _match_text(key).strip()
    if not normalized:
        return False
    if normalized in _ALIAS_PRONOUN_STOPLIST:
        return False
    return len(normalized) > 1


_PAREN_SPLIT = re.compile(r"^\s*(.+?)\s*[（(]\s*(.+?)\s*[)）]\s*$")


def split_parenthetical_source(
    source: str, source_text: str
) -> tuple[str, str] | None:
    """清理被污染源：`xxx(yyy)` 形如「原文標籤(譯文標籤)」塞進 source。

    僅當內層 ``xxx`` 真的命中源文（mapping source first）才拆，回傳
    ``(inner, outer)``；否則回 ``None``（合法括號術語不動）。用於提取前哨
    （A）與審校側拆分（C）。
    """
    m = _PAREN_SPLIT.match((source or "").strip())
    if not m:
        return None
    inner, outer = m.group(1).strip(), m.group(2).strip()
    if not inner or not outer:
        return None
    if not source_matches_text(inner, source_text):
        return None
    return inner, outer


def term_match_sources(term: GlossaryTerm) -> list[str]:
    """返回术语在源文中的允许匹配写法。

    称谓、敬称、口癖和固定表达只按完整 source 匹配，避免其裸名 alias
    把带语气/场景的派生译法注入普通称呼；其它实体可同时匹配 aliases。
    """
    if term.type in _SOURCE_ONLY_TYPES:
        return [term.source]
    return [term.source, *term.aliases]


def _source_occurrence_spans(source: str, normalized_text: str) -> list[tuple[int, int]]:
    """返回术语在已规范化文本中的非重叠命中区间。"""
    key = _match_text(source).strip()
    if not key:
        return []
    if pattern := _source_pattern(key):
        return [match.span() for match in pattern.finditer(normalized_text)]

    spans: list[tuple[int, int]] = []
    start = 0
    while (index := normalized_text.find(key, start)) != -1:
        end = index + len(key)
        spans.append((index, end))
        start = end
    return spans


def _merged_occurrence_count(spans: set[tuple[int, int]]) -> int:
    """把 source 与 alias 在同一处产生的重叠命中合并为一次正文提及。"""
    count = 0
    active_end = -1
    for start, end in sorted(spans):
        if start >= active_end:
            count += 1
            active_end = end
        else:
            active_end = max(active_end, end)
    return count


class GlossaryOccurrenceMatcher:
    """复用一份规范化全文，按 source/alias 判断术语是否重复出现。"""

    def __init__(self, text: str):
        self.normalized_text = _match_text(text)

    def recurring_terms(
        self,
        terms: list[GlossaryTerm],
        *,
        min_occurrences: int = 2,
    ) -> list[GlossaryTerm]:
        """筛出 source/alias 在全文累计出现至少指定次数的术语。"""
        if min_occurrences <= 1:
            return GlossaryStore.terms_in(terms, self.normalized_text)

        recurring: list[GlossaryTerm] = []
        for term in terms:
            raw_keys = term_match_sources(term)
            keys = {normalized for key in raw_keys if (normalized := _match_text(key).strip())}
            spans: set[tuple[int, int]] = set()
            for key in keys:
                spans.update(_source_occurrence_spans(key, self.normalized_text))
            if _merged_occurrence_count(spans) >= min_occurrences:
                recurring.append(term)
        return recurring


class GlossaryStore:
    def __init__(self, db_path: str, pair: str = "ja->zh-TW"):
        """打开术语数据库并初始化当前版本的表结构。

        ``pair`` 为语言对键（如 ``"ja->zh-TW"``），用于解析 target 不变量规则
        （LANGUAGE_PAIR_RULES）。仅回填 ja->zh-TW；其它对无规则数据时跳过校验。
        """
        self.db_path = db_path
        self.pair = pair
        self.conn = sqlite3.connect(db_path)
        self.conn.row_factory = sqlite3.Row
        # 并发写等待，避免 Web 编辑与翻译 worker 同写时报 "database is locked"
        self.conn.execute("PRAGMA busy_timeout = 5000")
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.executescript(_SCHEMA)
        # 向后兼容：旧 glossary.db 若无 provenance 列则新增。
        self._add_column_if_missing()
        self.conn.commit()

    def _add_column_if_missing(self) -> None:
        """在旧 glossary.db 上补充缺失列（向后兼容）。"""
        self._add_col_if_missing("provenance", "TEXT DEFAULT 'unknown'")
        self._add_col_if_missing("reading", "TEXT")
        self._add_col_if_missing("type", "TEXT")
        self._add_col_if_missing("gender", "TEXT")
        self._add_col_if_missing("aliases", "TEXT")
        self._add_col_if_missing("first_chapter", "INTEGER")
        # 人工白名单标记：1=审校时无条件判 keep（glossary-review --keep 写入）。
        self._add_col_if_missing("keep", "INTEGER DEFAULT 0")
        self._add_col_if_missing("note", "TEXT")
        self._add_col_if_missing("type_secondary", "TEXT")
        self._add_col_if_missing("extra", "TEXT")
        self._add_col_if_missing("updated_at", "REAL")

    def _add_col_if_missing(self, col: str, definition: str) -> None:
        """条件性新增单列，列已存在则忽略。"""
        try:
            self.conn.execute(f"ALTER TABLE glossary ADD COLUMN {col} {definition}")
        except sqlite3.OperationalError:
            pass

    def close(self) -> None:
        """关闭底层 SQLite 连接。"""
        self.conn.close()

    @classmethod
    def load_terms_readonly(cls, db_path: str) -> list[GlossaryTerm]:
        """从临时文件快照读取术语，不触碰正式数据库及其 WAL 锁文件。

        ``immutable=1`` 虽不会创建 ``-shm``，却会忽略尚未 checkpoint 的
        已提交 WAL。这里把数据库和现存 WAL 复制到临时目录，再让 SQLite
        在副本上恢复完整视图；副本产生的 ``-shm``/checkpoint 也不会污染
        书籍的正式状态目录。
        """
        with tempfile.TemporaryDirectory(prefix="wenyi-glossary-review-") as directory:
            snapshot_path = f"{directory}/glossary.db"
            wal_path = f"{db_path}-wal"
            snapshot_wal_path = f"{snapshot_path}-wal"

            def signature(path: str) -> tuple[int, int, int, int] | None:
                """返回足以发现复制期间文件变化的轻量签名。"""
                try:
                    stat = os.stat(path)
                except FileNotFoundError:
                    return None
                return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns

            # DB 与 WAL 是两个文件，不能把一次顺序 copy 当作原子快照。复制前后
            # 签名一致才接受；若恰逢 checkpoint/写入则丢弃副本并重试。
            for _attempt in range(5):
                before = signature(db_path), signature(wal_path)
                try:
                    shutil.copy2(db_path, snapshot_path)
                    if before[1] is not None:
                        shutil.copy2(wal_path, snapshot_wal_path)
                    elif os.path.exists(snapshot_wal_path):
                        os.unlink(snapshot_wal_path)
                except FileNotFoundError:
                    continue
                after = signature(db_path), signature(wal_path)
                if before == after:
                    break
            else:
                raise RuntimeError("术语库在只读快照期间持续变化，请稍后重试 Review")

            conn = sqlite3.connect(snapshot_path)
            conn.row_factory = sqlite3.Row
            try:
                # 按入库顺序（rowid）返回，而非按 type/source 字母序：后者会让新增词条
                # 插进已有列表中间，使注入 prompt 的对照表整体错位，白白打掉前缀缓存。
                rows = conn.execute("SELECT * FROM glossary ORDER BY rowid").fetchall()
                return [GlossaryTerm.from_row(row) for row in rows]
            finally:
                conn.close()

    @classmethod
    def load_active_readonly(cls, db_path: str) -> list[GlossaryTerm]:
        """load_terms_readonly 的变体：过滤掉 status='retired' 的停用条目。

        用于只读快照场景下取「活跃」术语（翻译注入 / 审校扫描），避免噪音/
        已合并条目泄漏进翻译或重复审校。
        """
        return [t for t in cls.load_terms_readonly(db_path) if t.status != "retired"]

    # ── 术语 ──────────────────────────────────────────────────────────────
    def get_term(self, source: str) -> GlossaryTerm | None:
        """按原文精确查询术语；不存在时返回 None。"""
        row = self.conn.execute("SELECT * FROM glossary WHERE source = ?", (source,)).fetchone()
        return GlossaryTerm.from_row(row) if row else None

    def validate_term_input(
        self,
        term: GlossaryTerm,
        *,
        source_text: str | None = None,
        target_text: str | None = None,
        origin: str = "manual",
    ) -> GlossaryTerm:
        """验证并规范化准备写入 glossary.db 的术语；不合法抛 ValueError。

        集中所有 writer（extractor / refiner）的入库前防御：长度上限、
        控制字符拒绝、alias 去重；``origin="extractor"`` 时 alias 必须命中
        源文（避免把模型捏造的别名写进 SSOT）。type/gender 不做白名单强制，
        避免误杀既有合法数据。
        """
        if not (0 < len(term.source) <= _MAX_TERM_LEN):
            raise ValueError(f"invalid_term_source_length:{len(term.source)}")
        # source 控制字符检查：永遠執行，與 target 是否為空無關（#2 修復：
        # 舊實作把 source 控制字元檢查放在 target 非空分支內，導致空 target
        # 條目（source_only）可夾帶控制字元過關）。
        if _has_control_char(term.source):
            raise ValueError("invalid_term_control_char")
        # target 语言对不变量校验（08-26-term-write-boundary-sanitize v2）。
        # 空 target：仅 manual 路径允许（source_only 条目），extractor/refiner
        # 仍须非空；违规直接拒收，绝不启发式改写。
        target = term.target
        if not target:
            if origin != "manual":
                raise ValueError("invalid_term_target_length:0")
            # source_only 条目：跳过 target 规则，status 标 source_only。
            if term.status == "ok":
                term = replace(term, status="source_only")
        else:
            if not (0 < len(target) <= _MAX_TERM_LEN):
                raise ValueError(f"invalid_term_target_length:{len(target)}")
            if _has_control_char(target):
                raise ValueError("invalid_term_control_char")
            reason = validate_target_for_pair(target, get_pair_rules(self.pair))
            if reason is not None:
                raise ValueError(f"invalid_term_target_rule:{reason}")

        cleaned: list[str] = []
        seen: set[str] = set()
        for alias in term.aliases:
            a = alias.strip()
            if not a or len(a) > _MAX_TERM_LEN or a in seen:
                continue
            if _has_control_char(a):
                continue
            if (
                origin == "extractor"
                and source_text is not None
                and not (source_matches_text(a, source_text) or term.source in a)
            ):
                continue
            seen.add(a)
            cleaned.append(a)
        # note 樣板剝離（10-28-note-boilerplate-ingest-gate）：覆蓋 extractor / refiner
        # 兩條路徑；只動 note，其餘欄位原樣（LLM 輸出保護原則的 glossary 例外）。
        # manual（人工顯式意圖）豁免（PRD R3.3）：呼叫鏈 review_loop.py:127 →
        # upsert_term(manual=True)、cli.py:3371、nlp/fix_io.py:244 皆走此路徑，
        # 若在此剝離，下層的 manual=True 豁免即形同失效。豁免安全，因為
        # render_glossary 的渲染端遮蔽（10-28-legacy-note-render-mask）是人工路徑的
        # backstop——manual 條目就算存了樣板，進 prompt 前仍會被遮蔽。
        note = strip_note_boilerplate(term.note) if origin != "manual" else term.note
        return replace(term, aliases=cleaned, note=note)

    def validate_term_claim(
        self,
        term: GlossaryTerm,
        *,
        writer: str,
        expected_source: str | None = None,
        source_evidence: str | None = None,
        target_evidence: str | None = None,
    ) -> GlossaryTerm:
        """集中化术语声明准入：字段校验 + identity binding + 发生性证据 + alias 规则。

        这是 extractor/refiner/manual 三条写入路径的统一入口，内部最终调用
        ``validate_term_input`` 作为最后一道闸。

        Parameters
        ----------
        term: 待写入的术语声明。
        writer: 来源标识，取值 "extractor" | "refiner" | "manual"。
        expected_source: 期望的 source（PK），用于 identity binding。extractor/refiner
            必须提供，防止模型输出换掉 source；manual 可选。
        source_evidence: 源文证据文本。extractor 必须提供，用于 source 发生性校验；
            refiner/manual 不校验发生性。
        target_evidence: 译文证据文本。extractor 必须提供，用于 target 发生性校验；
            refiner/manual 不校验发生性。

        Raises
        ------
        ValueError: 任一校验不通过，错误码与 ``validate_term_input`` 一致。
        """
        # 0) type 归一到白名单（R1，08-25-glossary-extract-gates）：幻覺 type 归一到 TYPE_TERM。
        #    SSOT 规则见 _normalize_term_type（upsert_term 亦调用，analyzer 直写路径同受其覆盖）。
        term = replace(term, type=_normalize_term_type(term.type))

        # 0.5) FOREIGN_LANG 硬閘（09-05-glossary-idiom-split，Q2 note 原語約定）：
        #    type 歸一後為 FOREIGN_LANG 且 note 未標 `原語: <語言> <原字拼寫>` → 拒收。
        #    目的：外語術語必須可追溯原文拼寫，防止「外語轉寫卻不知原字」的條目進 SSOT。
        if term.type == TYPE_FOREIGN_LANG and "原語:" not in (term.note or ""):
            raise ValueError("missing_orig_spelling")

        # 1) writer 合法性
        if writer not in ("extractor", "refiner", "manual"):
            raise ValueError(f"invalid_writer:{writer}")

        # 代名词/敬语 stoplist（09-04-speech-dialog-attrib）：auto writer
        # （extractor/refiner）的 source 命中 stoplist → 拒收，不進 SSOT 主条目；
        # 人工 manual 覆写路径不拦截（人工显式意图，保留）。
        if writer in ("extractor", "refiner") and is_speech_marker(term.source):
            raise ValueError("speech_marker")

        # 2) identity binding：extractor/refiner 必须显式声明 expected_source 且与 term.source 一致
        if writer in ("extractor", "refiner"):
            if expected_source is None:
                raise ValueError("missing_expected_source")
            if expected_source != term.source:
                raise ValueError("source_mismatch")

        # 3) 发生性证据：仅 extractor 校验 source 是否真实出现在证据文本中
        #    target 发生性由 extract() 的 deterministic gate 负责（检查模型原始输出）；
        #    历史对齐后的 target 可能不在当前批次译文中，不在此处复核。
        if writer == "extractor":
            if source_evidence is None:
                raise ValueError("missing_evidence_text")
            if not source_matches_text(term.source, source_evidence):
                raise ValueError("source_not_in_evidence")

        # 4) 统一走 validate_term_input 做字段级校验（长度、控制字符、alias 清洗）
        #    origin 映射：extractor -> "extractor"，refiner -> "refiner"，manual -> "manual"
        origin_map = {"extractor": "extractor", "refiner": "refiner", "manual": "manual"}
        validated = self.validate_term_input(
            term,
            source_text=source_evidence if writer == "extractor" else None,
            target_text=None,  # validate_term_input 当前不使用 target_text
            origin=origin_map[writer],
        )
        return validated

    def upsert_term(
        self,
        term: GlossaryTerm,
        chapter: int | None = None,
        *,
        replace_provisional: bool = False,
        manual: bool = False,
    ) -> str:
        """插入或更新术语，返回 'inserted'|'unchanged'|'conflict'|'replaced'。

        同 source 已存在且 target 不同时保留当前译法，把新译法作为候选记录，
        避免自动提取结果在无人确认时改写术语表。

        ``replace_provisional=True``（书级最终 scope 同步）：仅当既有条目为
        抽样热身写入的 ``status='provisional'`` 时，才全量覆写其
        target/reading/gender/aliases/first_chapter/note 并把状态转 ``ok``
        （PROVISIONAL → FINAL）；对 status=ok/conflict 的人工/已核准条目
        绝不覆写 target——不同则记冲突（sacrosanct）。

        ``manual=True``（人工覆写路径）：既有条目存在时显式覆写全部提供
        字段（target/reading/type/type_secondary/gender/aliases/first_chapter/
        note/status/provenance），不标 conflict、不保留旧值——与 extractor
        直写路径（走冲突保护）区分；仍经方法顶部的 target 语言对校验与
        type 归一（§1.9 人工显式覆写语义）。
        """
        # 写库前校验 target 语言对不变量（08-26-term-write-boundary-sanitize v2）。
        # 空 target 合法（source_only 条目）；违规直接拒收，绝不启发式改写。
        # 覆盖所有写路径（analyzer 直写 / extractor / refiner / manual）。
        if term.target:
            reason = validate_target_for_pair(term.target, get_pair_rules(self.pair))
            if reason is not None:
                return "rejected"
        # type 归一到白名单（SSOT 见 _normalize_term_type）；analyzer 直写路径绕过
        # validate_term_claim，故在此兜底，三处写入路径共用同一规则（P1-4a）。
        if _normalize_term_type(term.type) != term.type:
            term = replace(term, type=_normalize_term_type(term.type))
        # note 樣板剝離（10-28-note-boilerplate-ingest-gate）：analyzer 直寫路徑繞過
        # validate_term_claim，故在此兜底；manual=True 為人工顯式意圖，完全豁免。
        if not manual:
            term = replace(term, note=strip_note_boilerplate(term.note))
        try:
            # 锁在读取 existing 之前取得，保证两个连接不会同时基于旧快照决策。
            self.conn.execute("BEGIN IMMEDIATE")
            existing = self.get_term(term.source)
            now = time.time()
            if existing is None:
                self.conn.execute(
                    """INSERT INTO glossary
                       (source,target,reading,type,type_secondary,gender,aliases,
                        first_chapter,note,extra,status,provenance,updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        term.source,
                        term.target,
                        term.reading,
                        term.type,
                        term.type_secondary,
                        term.gender,
                        json.dumps(term.aliases, ensure_ascii=False),
                        term.first_chapter if term.first_chapter is not None else chapter,
                        term.note,
                        term.extra,
                        term.status,
                        term.provenance,
                        now,
                    ),
                )
                result = "inserted"
            elif manual:
                # 人工覆写路径：显式覆写全部提供字段，不标 conflict、不保留旧值。
                # extractor 直写路径（manual=False）仍走冲突保护（target 不同 → conflict）。
                self.conn.execute(
                    """UPDATE glossary SET target=?, reading=?, type=?, type_secondary=?,
                        gender=?, aliases=?, first_chapter=?, note=?, extra=?,
                        status=?, provenance=?, updated_at=? WHERE source=?""",
                    (
                        term.target,
                        term.reading,
                        term.type,
                        term.type_secondary,
                        term.gender,
                        json.dumps(term.aliases, ensure_ascii=False),
                        term.first_chapter if term.first_chapter is not None else chapter,
                        term.note,
                        term.extra,
                        term.status,
                        term.provenance,
                        now,
                        term.source,
                    ),
                )
                result = "replaced"
            elif existing.status == "provisional" and replace_provisional:
                # 书级最终 scope 覆写抽样热身占位（PROVISIONAL → FINAL）。
                self.conn.execute(
                    """UPDATE glossary SET target=?, reading=?, type=?, type_secondary=?, gender=?,
                        aliases=?, first_chapter=?, note=?, extra=?, status=?, updated_at=?
                        WHERE source=?""",
                    (
                        term.target,
                        term.reading,
                        term.type,
                        term.type_secondary,
                        term.gender,
                        json.dumps(term.aliases, ensure_ascii=False),
                        term.first_chapter if term.first_chapter is not None else chapter,
                        term.note,
                        term.extra,
                        term.status,
                        now,
                        term.source,
                    ),
                )
                result = "replaced"
            elif replace_provisional:
                # FINAL 同步不可改写人工/已核准条目。target 不同时仅记录冲突；
                # target 相同时也不合并 metadata，避免静默改掉人工字段。
                if existing.target != term.target:
                    self._log_conflict(term.source, existing.target, term.target, chapter)
                    self.conn.execute(
                        "UPDATE glossary SET status='conflict', updated_at=? WHERE source=?",
                        (now, term.source),
                    )
                    result = "conflict"
                else:
                    result = "unchanged"
            elif existing.target == term.target:
                # 常规 writer 合并别名 / 补全字段，不算冲突。
                merged_aliases = sorted(set(existing.aliases) | set(term.aliases))
                self.conn.execute(
                    """UPDATE glossary SET reading=COALESCE(NULLIF(?,''),reading),
                       gender=COALESCE(NULLIF(?,''),gender), aliases=?,
                       first_chapter=CASE WHEN ? THEN ? ELSE first_chapter END,
                       note=COALESCE(NULLIF(?,''),note),
                       extra=COALESCE(NULLIF(?,''),extra),
                       status=CASE WHEN ?='conflict' THEN 'conflict' ELSE status END,
                       updated_at=? WHERE source=?""",
                    (
                        term.reading,
                        term.gender,
                        json.dumps(merged_aliases, ensure_ascii=False),
                        replace_provisional,
                        term.first_chapter if term.first_chapter is not None else chapter,
                        term.note,
                        term.extra,
                        term.status,
                        now,
                        term.source,
                    ),
                )
                result = "unchanged"
            else:
                # target 不同：保留当前译法，记录候选译法等待人工裁决。
                self._log_conflict(term.source, existing.target, term.target, chapter)
                self.conn.execute(
                    "UPDATE glossary SET status='conflict', updated_at=? WHERE source=?",
                    (now, term.source),
                )
                result = "conflict"
            self.conn.commit()
            return result
        except Exception:
            self.conn.rollback()
            raise

    def _log_conflict(self, source, existing_target, proposed_target, chapter):
        """在当前事务中记录一次候选译法冲突。"""
        self.conn.execute(
            """INSERT INTO term_conflicts
               (source,existing_target,proposed_target,chapter,created_at)
               VALUES (?,?,?,?,?)""",
            (source, existing_target, proposed_target, chapter, time.time()),
        )

    def _validate_target_write(self, target: str) -> None:
        """人工覆写 target 前的共用校验：长度 / 控制字符 / 语言对规则。违规抛 ValueError。

        供 ``resolve_term`` 与 ``set_term_field(target=...)`` 复用，确保所有非空
        target 写路径都过 pair validator（#1 不變式）。空 target 由调用方决定语义，
        此处跳过。机器可读错误码与 ``validate_term_input`` 一致。
        """
        if not target:
            return
        if not (0 < len(target) <= _MAX_TERM_LEN):
            raise ValueError(f"invalid_term_target_length:{len(target)}")
        if _has_control_char(target):
            raise ValueError("invalid_term_control_char")
        reason = validate_target_for_pair(target, get_pair_rules(self.pair))
        if reason is not None:
            raise ValueError(f"invalid_term_target_rule:{reason}")

    def resolve_term(self, source: str, target: str) -> bool:
        """人工裁定最终译法并恢复正常状态，返回术语是否存在。"""
        # 人工显式覆写仍须过 target 规则与长度/控制字符检查（#1）。
        self._validate_target_write(target)
        cur = self.conn.execute(
            "UPDATE glossary SET target=?, status='ok', provenance='human', updated_at=? WHERE source=?",
            (target, time.time(), source),
        )
        self.conn.commit()
        return cur.rowcount > 0

    def set_term_field(self, source: str, field: str, value: str) -> bool:
        """人工显式覆写术语字段（Q6 2026-08-15：glossary set 命令）。

        与 ``upsert_term`` 的 COALESCE 语意不同：set 是**显式覆写**
        （不合并、不冲突、不 COALESCE）——主上裁示 ``glossary set TERM
        --gender 女`` 直接改字段。gender 值域 ``男/女/未知``（Q6 定案）。
        返回术语是否存在（False = 无此术语，未写入）。
        """
        if field == "gender" and value not in ("男", "女", "未知"):
            raise ValueError(f"invalid_gender:{value}")
        if field not in ("target", "reading", "type", "type_secondary", "gender", "note", "extra"):
            raise ValueError(f"invalid_field:{field}")
        # target 字段：人工覆写仍须过 pair validator 与长度/控制字符检查（#1）。
        if field == "target":
            self._validate_target_write(value)
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            cur = self.conn.execute(
                f"UPDATE glossary SET {field}=?, provenance='human', updated_at=? WHERE source=?",
                (value, time.time(), source),
            )
            self.conn.commit()
            return cur.rowcount > 0
        except Exception:
            self.conn.rollback()
            raise

    def all_terms(self) -> list[GlossaryTerm]:
        """按入库顺序（rowid）返回全部术语。

        这是几乎所有翻译/审校/润色 prompt 注入术语表的唯一数据源：按 rowid
        排序保证既有词条位置恒定，新词条只会追加在末尾，改动最小化才能让
        DeepSeek 等按前缀匹配的缓存持续命中；不得改回按 type/source 字母序
        （新词插入表中间会让后面所有词条错位，整段前缀失效）。人类浏览用的
        字母序分组排序应在展示层（如 CLI）自行 sorted()，不要动这里。
        """
        rows = self.conn.execute("SELECT * FROM glossary ORDER BY rowid").fetchall()
        return [GlossaryTerm.from_row(r) for r in rows]

    def terms_active(self) -> list[GlossaryTerm]:
        """返回未停用（status != 'retired'）的全部术语，供翻译注入与审校扫描。

        retired 为软删除的噪音/已合并条目，不应再注入翻译 prompt，也不应在
        glossary-review / glossary-merge 中重复审校。provisional 草稿保留
        （由 terms_in 与各消费方自行决定是否注入）。

        排序用 rowid（与 all_terms 前缀缓存契约一致）：新词只追加末尾，
        既有行逐位元不动，保证 LLM 前缀缓存持续命中。
        """
        rows = self.conn.execute(
            "SELECT * FROM glossary WHERE status != 'retired' ORDER BY rowid"
        ).fetchall()
        return [GlossaryTerm.from_row(r) for r in rows]

    def delete_term(self, source: str) -> bool:
        """删除指定原文术语（purge 用）。返回是否有行被删。"""
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            self.conn.execute("DELETE FROM glossary WHERE source=?", (source,))
            rowcount = self.conn.total_changes
            self.conn.commit()
            return rowcount > 0
        except Exception:
            self.conn.rollback()
            raise

    def set_keep(self, source: str, kept: bool) -> bool:
        """设置人工白名单标记（keep=1/0）；返回是否有行被改（False = 无此术语）。

        白名单是 glossary-review 审校的人工覆盖 SSOT：标记持久化在库中，
        后续每次审校自动生效，无需重复传参。仅此方法与 ``--unkeep`` 写入。
        """
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            cur = self.conn.execute(
                "UPDATE glossary SET keep=?, updated_at=? WHERE source=?",
                (1 if kept else 0, time.time(), source),
            )
            self.conn.commit()
            return cur.rowcount > 0
        except Exception:
            self.conn.rollback()
            raise

    def mark_all_nonreviewed(self) -> int:
        """全量置 keep=0（非審標記），回傳被改行數。

        人治術語閉環：`export` 後先跑此方法，確保所有條目從「已審」歸零，
        人審後逐條 `set_keep(1)` 復活。
        """
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            cur = self.conn.execute(
                "UPDATE glossary SET keep=0, updated_at=?",
                (time.time(),),
            )
            self.conn.commit()
            return cur.rowcount
        except Exception:
            self.conn.rollback()
            raise

    def retire_term(self, source: str, note_append: str | None = None) -> bool:
        """把指定原文术语标记为停用（status='retired'），不物理删除。

        供 glossary-review --apply 与 glossary-merge --apply 使用：噪音/被合并
        条目标记停用而非删除，保留历史译法与人工复核可能。``note_append`` 给定时
        追加到现有 note（换行连接）。返回是否有行被改（False = 无此术语）。
        """
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            existing = self.get_term(source)
            if existing is None:
                self.conn.rollback()
                return False
            new_note = existing.note
            if note_append:
                new_note = f"{existing.note}\n{note_append}" if existing.note else note_append
            cur = self.conn.execute(
                "UPDATE glossary SET status='retired', note=?, updated_at=? WHERE source=?",
                (new_note, time.time(), source),
            )
            self.conn.commit()
            return cur.rowcount > 0
        except Exception:
            self.conn.rollback()
            raise

    def merge_absorb(
        self,
        canonical_source: str,
        *,
        aliases: list[str] | None = None,
        reading: str | None = None,
        note_append: str | None = None,
        target: str | None = None,
    ) -> bool:
        """canonical 条目吸收合并成员的独有别名/reading/note；target 冲突仅记冲突不覆写。

        供 glossary-merge --apply 使用：canonical 保留当前 target（若 LLM 建议
        target 不同则记 term_conflicts 待人工裁决，不直接覆写），吸收成员独有
        aliases（追加去重）、缺失的 reading、以及合并理由 note 片段。返回是否有
        行被改（False = 无此 canonical 条目）。不物理删除任何条目。
        """
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            existing = self.get_term(canonical_source)
            if existing is None:
                self.conn.rollback()
                return False
            now = time.time()
            new_aliases = list(existing.aliases)
            for a in aliases or []:
                a = (a or "").strip()
                if (
                    a
                    and a != canonical_source
                    and a not in new_aliases
                    and len(a) <= _MAX_TERM_LEN
                    and not _has_control_char(a)
                ):
                    new_aliases.append(a)
            new_reading = existing.reading or (reading or "")
            new_note = existing.note
            if note_append:
                new_note = (
                    f"{existing.note}\n{note_append}" if existing.note else note_append
                )
            # target 冲突：记 term_conflicts，不覆写 canonical target
            if target is not None and target and target != existing.target:
                self._log_conflict(canonical_source, existing.target, target, None)
            self.conn.execute(
                "UPDATE glossary SET reading=?, aliases=?, note=?, updated_at=? "
                "WHERE source=?",
                (
                    new_reading,
                    json.dumps(new_aliases, ensure_ascii=False),
                    new_note,
                    now,
                    canonical_source,
                ),
            )
            self.conn.commit()
            return True
        except Exception:
            self.conn.rollback()
            raise

    @staticmethod
    def terms_in(terms: list[GlossaryTerm], text: str) -> list[GlossaryTerm]:
        """从给定术语列表里筛出 source 或任一别名在 text 中出现的项。

        与 terms_in_text 同义，但接受预取的术语快照，避免逐批重复查库（章内术语表不变）。

        跳过 ``status='provisional'`` 的草稿（抽样热身写入、尚未经书级 reduce
        确认的占位）；``ok``（已确认）与 ``conflict``（保留现译待裁决）照常
        注入。provisional 草稿仍留在 ``all_terms()`` 供 ``glossary list``
        检视与人工 ``resolve`` 收敛。
        """
        out: list[GlossaryTerm] = []
        normalized_text = _match_text(text)
        for term in terms:
            if term.status == "provisional":
                continue
            # 称谓/口癖/固定表达是带语气或场景的派生写法，不能因为 alias
            # 命中裸名就把派生译法注入到普通称呼处。
            keys = term_match_sources(term)
            # 匹配面止血：alias 鍵若為代詞/單字不參與命中；source 本體鍵永不剔除。
            source_key = _match_text(term.source).strip()
            keys = [
                key
                for key in keys
                if _match_text(key).strip() == source_key or _alias_key_allowed(key)
            ]
            if any(source_matches_text(k, normalized_text) for k in keys):
                out.append(term)
        return out

    @staticmethod
    def recurring_terms(
        terms: list[GlossaryTerm],
        text: str,
        *,
        min_occurrences: int = 2,
    ) -> list[GlossaryTerm]:
        """筛出 source/alias 在全文累计出现至少指定次数的术语。

        称谓、敬称、口癖和固定表达只按 source 统计，避免裸名 alias 让派生表达
        被误判为高频。其它类型会合并 source 与去重后的 aliases 出现次数。
        """
        return GlossaryOccurrenceMatcher(text).recurring_terms(
            terms,
            min_occurrences=min_occurrences,
        )

    def terms_in_text(self, text: str) -> list[GlossaryTerm]:
        """返回 source 或任一别名在 text 中出现的术语（注入翻译 prompt 用）。"""
        return self.terms_in(self.all_terms(), text)

    def mark_conflicts_resolved(self, source: str) -> None:
        """把指定原文术语的全部未决冲突标记为已处理。"""
        self.conn.execute("UPDATE term_conflicts SET resolved=1 WHERE source=?", (source,))
        self.conn.commit()

    def open_conflicts(self) -> list[dict[str, Any]]:
        """按发生时间返回仍待人工裁决的冲突记录。"""
        rows = self.conn.execute(
            "SELECT * FROM term_conflicts WHERE resolved=0 ORDER BY created_at"
        ).fetchall()
        return [dict(r) for r in rows]

    def term_conflicts(self, source: str) -> list[dict[str, Any]]:
        """返回指定术语的冲突记录（含未裁决与已裁决，按时间排序）。

        只读投影：Web glossary 面板的冲突展示用；裁决/合并写路径不在首版（design §2.2）。
        """
        rows = self.conn.execute(
            "SELECT * FROM term_conflicts WHERE source=? ORDER BY created_at",
            (source,),
        ).fetchall()
        return [dict(r) for r in rows]

    def stats(self) -> dict[str, int]:
        """返回术语数和未决冲突数。"""
        g = self.conn.execute("SELECT COUNT(*) FROM glossary").fetchone()[0]
        c = self.conn.execute("SELECT COUNT(*) FROM term_conflicts WHERE resolved=0").fetchone()[0]
        return {"terms": g, "open_conflicts": c}
