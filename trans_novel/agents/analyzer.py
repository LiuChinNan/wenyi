"""全局分析 Agent（强档）。

通读样章，产出风格指南、角色圣经（含性别/语气）、初始术语候选，
并把角色/术语种入术语库，作为全书翻译的统一基准。
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Iterator
from typing import Any

from ..glossary.store import (
    TYPE_PERSON,
    GlossaryStore,
    GlossaryTerm,
    get_pair_rules,
    is_speech_marker,
    source_matches_text,
    validate_target_for_pair,
)
from ..llm.errors import EmptyContentError
from ..postprocess.glyph import purify_zh_glyphs
from . import prompts
from .base import Agent
from .digest_state import normalize_state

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
    "pragmatics",
)
_TERM_FIELDS = ("source", "target", "reading", "type", "type_secondary", "note")

# pragmatics 7 欄固定白名單（design.md D1，扁平字串 schema）。
# 准入閘按此白名單收口：白名單外子鍵（含舊 speech schema 的
# jishou/keigo/habits 等 source-echo 欄位）一律丟棄，防模型把日語本位
# 欄位塞回 state（D1a 禁 source echo）。
_PRAGMATICS_FIELDS = (
    "tenor",
    "deixis",
    "stance",
    "act",
    "modality",
    "register",
    "target_voice",
)

# 逐章绝对风格键（本章实际风格观察，短值；与书级 style 主栏位同名）。
# 投票 merge 时以逐章值为证据、抽样值为 tie-break 权威（design.md 3.3）。
_STYLE_KEYS = ("tone", "narration", "pacing", "register", "dialogue_style", "rhetoric")

# analyze() 顶层文本键（content_rating/genre/style_guide + 6 个绝对风格键）：
# 归一化循环与白名单共用此序列，避免多处枚举漂移（单一事实来源）。
# content_rating（2026-09-01 修復）：prompt schema 一直要求輸出、
# rich_bible_brief（analyzer.py:1071）一直消費，卻被舊白名單靜默丟棄——補入。
# world_setting（2026-10-31）：世界觀的性規範與男凝賣點（公開全裸是否合法、誰在看、
# 違規後果…）。book-level 顯式抽取，供章節摘要的規範落差與編者註記使用。
_ANALYSIS_TEXT_KEYS = (
    "content_rating",
    "genre",
    "world_setting",
    # R-18 清單（2026-10-31）：行為／場景／淫語三份清單，book-level 抽取一次，
    # 供章節摘要與編者註記直接選目標（不再是每章各自猜）。
    "r18_acts",
    "r18_scenes",
    "r18_dirty_talk",
    "tone",
    "style_guide",
    *_STYLE_KEYS,
)

# analyze() 顶层键白名单：LLM 回传的 analysis 顶层只保留这 11 个合法键；
# json_repair 宽松修复产生的垃圾键（如 "," / ""）在此统一丢弃（单一事实来源）。
_ANALYSIS_TOP_LEVEL_KEYS = {*_ANALYSIS_TEXT_KEYS, "characters", "terms"}

# MAJOR VOTING 身份字段（投票结果权威）与 rich 字段（LLM 综合优先）。
# 2026-09-17 主上裁示：角色 target/reading 不走多數投票（名詞/讀音修正走
# nlp-fix fix + refine 流程），僅 gender + pragmatics.* 參與投票。
# rich 字段（主上自调 sexual/illustrate_reference）由 LLM 高熵綜合，投票結果僅兜底。
_CHARACTER_IDENTITY_FIELDS = ("gender",)
_CHARACTER_RICH_FIELDS = (
    "human",
    "age",
    "note",
    "sexual_excitation_cues",
    "sexual_inhibition_cues",
    "sexual_desire_and_arousal",
    "illustrate_reference",
)
_TERM_IDENTITY_FIELDS = ("target", "reading", "type")

# rich open-text 字段不参与 host MAJOR VOTING 计票（design.md 3.4）：
# 由 LLM 结构化合成，host 只对离散身份字段投票。
_RICH_FIELD_SET = frozenset(_CHARACTER_RICH_FIELDS)

# 語域推導關鍵詞（08-26-glossary-write-gate）：由 tone/genre 推導可執行語域指令。
_REGISTER_COLLOQUIAL = (
    "口語", "輕鬆", "吐槽", "喜劇", "搞笑", "日常", "幽默", "輕小說",
    "俗語", "白話", "口語", "輕鬆", "歡樂", "爆笑",
)
_REGISTER_FORMAL = (
    "嚴肅", "文藝", "史詩", "古典", "書面", "文言", "莊重", "詩意",
)


def _derive_register_command(analysis: dict[str, Any]) -> str:
    """由 tone/genre/register 推導一句可執行語域指令，供下游 prompt 直接消費。

    命中口語類關鍵詞 → 優先台灣日常俗語、禁書面/文言腔；命中書面類 → 保持
    文藝腔；皆未命中 → 空串（不加行，向後相容）。
    """
    text = " ".join(
        str(analysis.get(k, "")) for k in ("tone", "genre", "register")
    )
    if not text.strip():
        return ""
    if any(k in text for k in _REGISTER_COLLOQUIAL):
        return "語域指令：術語譯名與用詞優先台灣日常口語俗語，禁書面/文言腔"
    if any(k in text for k in _REGISTER_FORMAL):
        return "語域指令：術語譯名與用詞保持書面文藝腔，與全書語域一致"
    return ""


def _is_rich_leaf(leaf_key: str) -> bool:
    """rich 字段（含嵌套叶）不参与 host 计票。"""
    top = leaf_key.split(".")[0].split("[")[0]
    return top in _RICH_FIELD_SET


def _is_identity_leaf(leaf_key: str, identity_fields: tuple[str, ...]) -> bool:
    """R7 身份字段判定：leaf key 的頂層欄位（`.` 前）在身份字段集合內。

    身份字段（target/reading/gender 等）平票 + 抽樣無值時**不並存**，
    交 LLM 自由裁決（unresolved）；僅非身份字段（pragmatics.* 等）走並存 union。
    """
    top = leaf_key.split(".")[0].split("[")[0]
    return top in identity_fields


def _is_single_root_object(data: Any) -> bool:
    """R3：單角色/術語 merge 輸出必須是單根物件（含 source/target 等欄位）。

    錯形判定：非 dict、空 dict、或頂層為 ``{"characters": [...]}`` /
    ``{"terms": [...]}``（list）→ 回退抽樣 + 確定性投票，不寫已處理 digest
    （對齊 POC identity-index vs rich-merge split 的 R3 契約）。
    """
    if not isinstance(data, dict) or not data:
        return False
    if isinstance(data.get("characters"), list) or isinstance(data.get("terms"), list):
        return False
    return True


def _unwrap_single_item_shell(data: Any, primary_keys: tuple[str, ...] = ("characters", "terms")) -> Any:
    """解包单元素包裹壳（A2，2026-10-21；2026-10-22 vLLM 实测扩展）。

    实测（research/debug-findings.md 症状 2）：合并 LLM 回
    ``{"characters": [{...}]}``、带空附属键的变体（``terms``/``conflicts`` 为
    空 list）、乃至带**非空**附属键的全圣经壳（``characters``+``terms`` 各 1 条，
    附属键是模型自作主张回写的越权内容）→ 单根校验不过 → 100% fallback、
    每轮重做。

    契约：**主键**（调用方声明，角色归并=characters / 术语归并=terms）值为
    单元素 list[dict] → 取内层 dict 再过 ``_is_single_root_object`` 校验；
    附属键内容由 schema 白名单语义自然忽略（越权字段不采纳，同名 canon 的
    归并会带证据重生成）。主键缺席/空壳/多元素壳/非壳 → 原样返回（保持
    回退语意）。
    """
    if not isinstance(data, dict):
        return data
    for key in primary_keys:
        items = data.get(key)
        if (
            isinstance(items, list)
            and len(items) == 1
            and isinstance(items[0], dict)
        ):
            return items[0]
    return data


def _identity_conflicts(
    source: str,
    resolved: dict[str, str],
    reasons: dict[str, str],
    counts: dict[str, dict[str, int]],
) -> list[dict[str, Any]]:
    """为跨章冲突的身份字段生成 conflict 记录（R2，冲突落点 canonical.json）。

    仅记录投票出现 ≥2 种值的身份字段（含嵌套叶键），含计票/裁决值/理由。
    不写 glossary status、不影响翻译注入。
    """
    conflicts: list[dict[str, Any]] = []
    for leaf_key, value_counts in counts.items():
        if len(value_counts) < 2:
            continue
        conflicts.append(
            {
                "canonical": source,
                "key": leaf_key,
                "values": value_counts,
                "resolved": resolved.get(leaf_key),
                "reason": reasons.get(leaf_key, "自由裁决"),
            }
        )
    return conflicts


# 源語字面值鍵（10-29-llm-zh-glyph-purity）：這些鍵的值是源文逐字/讀音
# （日文字面），不做字形純化——改了會破壞源文命中比對，且源語字面本就不該動。
_SOURCE_LITERAL_KEYS = frozenset({"source", "reading", "quote", "evidence", "literal"})


def purify_target_values(value: Any, *, target: str) -> Any:
    """遞迴純化 dict/list 內的**目標語**字串值（跳過源語字面鍵）。

    只轉字形不改結構、不丟條目（守 llm-output-preservation）；非字串原樣
    返回。冪等性由 :func:`purify_zh_glyphs` 保證。
    """
    if isinstance(value, str):
        return purify_zh_glyphs(value, target=target)
    if isinstance(value, list):
        return [purify_target_values(item, target=target) for item in value]
    if isinstance(value, dict):
        return {
            key: (
                item
                if key in _SOURCE_LITERAL_KEYS
                else purify_target_values(item, target=target)
            )
            for key, item in value.items()
        }
    return value


def _norm_name(name: str) -> str:
    """名稱正規化（NFKC + 簡繁統一 + 空白壓縮），供字形變體比對。"""
    from zhconv import convert as _zh_convert

    name = unicodedata.normalize("NFKC", str(name))
    name = _zh_convert(name, "zh-hant")
    return re.sub(r"\s+", " ", name).strip()


def _source_matches(llm_source: str, requested: str) -> bool:
    """LLM 回傳 source 與 requested canonical 是否相符（含簡繁字形變體）。

    2026-10-22 實證：vLLM Qwen3.5 對 canonical 名 echo 常落簡體字形
    （丁家的司機→丁家的司机、凌詩雅→凌诗雅）——逐字相等誤判 mismatch
    而走 fallback。規則：NFKC + zhconv 統一轉傳統字形 + 空白正規化後
    相等（zhconv 已在依賴中）。
    """
    try:
        return bool(llm_source) and _norm_name(llm_source) == _norm_name(requested)
    except Exception:
        return bool(llm_source) and str(llm_source).strip() == str(requested).strip()


def _known_source_names(
    source: str,
    aliases: list[str],
    base: dict,
    evidence: list[dict],
) -> list[str]:
    """PRD A（2026-10-22 vote-replay-memoize）：构建簇内已知名集合。

    已知名 = {source} ∪ aliases ∪ {base.source} ∪ {evidence 的 e["source"]}。
    供加宽 ``source_mismatch`` 判定：LLM 回传簇内非 canonical 名（alias / 抽样
    base.source / 章证据 source 字面）不判死（根因实证：`老陈` master / `肥宅陈`
    抽样 base，LLM echo `肥宅陈` 被整包判死、digest 永不推进 → 逐章 reconcile
    重放同一请求）。
    """
    names: list[str] = [source]
    for alias in aliases or []:
        if isinstance(alias, str) and alias.strip():
            names.append(alias.strip())
    base_source = base.get("source") if isinstance(base, dict) else None
    if isinstance(base_source, str) and base_source.strip():
        names.append(base_source)
    for e in evidence or []:
        e_source = e.get("source") if isinstance(e, dict) else None
        if isinstance(e_source, str) and e_source.strip():
            names.append(e_source)
    return names


def _source_form_on_accept(requested: str, base: Any, evidence: Any) -> str:
    """接受合併時 source 欄的正名（2026-10-22 主上定案）：源文本字面 form 優先。

    source 欄必須保持**章源文字面 form**：若 requested canonical 與抽樣/證據
    字面僅字形差異（簡繁/NFKC/空白），取證據字面——不得讓 target 字形漂移
    反向固化為 master（本書實證：章 evidence 字面＝簡體「丁家的司机」，而舊
    record source＝繁體「丁家的司機」target=null 是歷史 target-form 漂移）。
    requested 與證據字面完全相等或證據無字形相近字面（LLM 合成 master，如
    「丁市長」「傅若昕的男友」）→ 原樣返回 requested（canon 身份鍵不動，
    digest keying 不受影響）。
    """
    candidates: list[str] = []
    # 章證據字面優先（章源文本 SSOT）；證據全空才用抽樣 base（base 可能是
    # stale seed——源文本字面缺失時的次級權威，不得覆寫證據字面）。
    for e in evidence if isinstance(evidence, list) else []:
        if isinstance(e, dict) and isinstance(e.get("source"), str) and e.get("source"):
            candidates.append(str(e["source"]))
    if not candidates and isinstance(base, dict) and isinstance(base.get("source"), str) and base.get("source"):
        candidates.append(str(base["source"]))
    # 優先取「與 requested 原始字形不同」的變體候選（章源文本 form）；抽樣 base
    # 可能就是 master 本尊（同形於 requested）——先掃完找變體，找不到才回退。
    # 注意以原始字串比對差異：正規化後變體與 requested 必相等，不能用正規化值判。
    for cand in candidates:
        if not _source_matches(requested, cand):
            continue
        if str(cand) != str(requested):
            return cand
    return requested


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


# 角色證據占位詞表（R1）：corpus 實證的未知標記，投票時視為 absence。
# 與既有 `不明`/`未知` 前綴合並為統一 absence 判定。
_PLACEHOLDER_VALUES = frozenset({"未在本章直接描寫", "未詳述"})

# 角色證據占位家族（R8）：corpus 實證的「未…」未知標記家族。
# 值含「未」且含任一占位動詞 → 視為 absence。corpus 錨點（state/..._All/chapters 普查，
# 見 research/merge-dataset-review.md 占位普查）：未詳述 / 未在本章直接描寫 / 未直接呈現 /
# 未在本章描述 / 未在本章詳述 / 未直接描寫 / 未直接展現 / 未在本章直接展現 / 未直接登場 /
# 未直接參與（性行為/情節）/ 未出現 / 未額外描寫 / 未直接對話 / 未直接發言 / 未直接描寫其… /
# 日常中未描寫（ch5.json:7559「電視訪談中正式語域；日常中未描寫」）。
# 僅收錄 corpus 實證動詞，不憑空想擴充（R8）。
_PLACEHOLDER_VERBS = (
    "描寫", "呈現", "展現", "描述", "登場", "對話", "發言", "參與", "出現", "詳述"
)


def _is_placeholder_value(value: Any) -> bool:
    """R8 占位家族判定（corpus 實證）：值含「未」且含任一占位動詞 → absence。

    僅收錄 corpus 實證變體（見 `_PLACEHOLDER_VERBS` 註釋錨點），不憑空想擴充。
    """
    if not isinstance(value, str):
        return False
    s = value.strip()
    if not s or "未" not in s:
        return False
    return any(v in s for v in _PLACEHOLDER_VERBS)


def _is_unknown_value(value: Any) -> bool:
    """判断值是否为「未知」占位（None / 空白 / 不明 / 未知 / 未在本章直接描寫 / 未詳述 / R8 占位家族）。

    用於 unknown-prefix 清理：LLM 常把「不明（本章截斷…）」「未知：…」這類
    占位當真值寫進 state；此判定讓 merge/投票把未知占位視為 absence——
    不覆寫已知值、不作為有意義的 target_voice 文本。
    """
    if value is None:
        return True
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return True
        if s.startswith("不明") or s.startswith("未知"):
            return True
        if s in _PLACEHOLDER_VALUES:
            return True
        if _is_placeholder_value(s):
            return True
    return False


_CLAUSE_SPLIT_RE = re.compile(r"[。；！？!?\n]")


def _split_clauses(text: str) -> list[str]:
    """把 compound 值拆成子句（design.md 2.4）。

    按 `。；！？!?\n` 切分，去空串/占位（含子串匹配），精確去重。
    占位判定：精確匹配 `_PLACEHOLDER_VALUES` 或子串包含任一占位詞。
    """
    parts = [p.strip() for p in _CLAUSE_SPLIT_RE.split(text)]
    seen: set[str] = set()
    out: list[str] = []
    for p in parts:
        if not p or p in seen:
            continue
        # 占位判定（R8 家族）：`_is_unknown_value` 已涵蓋 不明/未知/占位家族
        # （含「第一人稱未詳述」含「未詳述」、「日常中未描寫」等 corpus 實證變體）。
        if _is_unknown_value(p):
            continue
        seen.add(p)
        out.append(p)
    return out


def _specificity(text: str) -> int:
    """specificity 代理：CJK/字母數字字符數（design.md 2.4 R5）。

    長句 = 高熵（更具體）；`E CUP`（5 字）勝過 `巨乳`（2 字）。
    """
    return sum(1 for c in text if c.isalnum() or "\u4e00" <= c <= "\u9fff")


def _union_clauses(
    values: list[str],
    vote_counts: dict[str, int],
    *,
    cap: int = 3,
) -> str:
    """確定性 union + cap（design.md 2.4，零 LLM）。

    1. 每個已知候選值經 `_split_clauses` 拆子句、去占位、去重。
    2. 按 (票數 desc, specificity desc) 排序，取 top-N（N=3），以 `。` 連接。
    3. 僅一個子句 → 直接返回該子句。
    """
    # 收集所有子句及其來源值的票數
    clause_votes: dict[str, int] = {}
    for v in values:
        votes = vote_counts.get(v, 0)
        for clause in _split_clauses(v):
            clause_votes[clause] = max(clause_votes.get(clause, 0), votes)
    if len(clause_votes) <= 1:
        return next(iter(clause_votes), "")
    # 排序：票數 desc → specificity desc → 字串 asc（確定性）
    ranked = sorted(
        clause_votes.items(),
        key=lambda kv: (-kv[1], -_specificity(kv[0]), kv[0]),
    )
    top = [c for c, _ in ranked[:cap]]
    return "。".join(top)


# 字段领地（2026-10-21 geju「kill the wrong concept」）：union 只属于散文（prose）。
_NUMERIC_LEAF_KEYS = frozenset({"first_chapter"})
_CONTROLLED_LEAF_KEYS = frozenset({"type", "type_secondary", "type_primary"})


def _field_territory(leaf_key: str) -> str:
    """字段领地判定（design.md 领地契约，2026-10-21）。

    - ``numeric``（``first_chapter``）：数值域，平票取 min（最早首章），零 LLM、
      禁入 union（根因：``"22。6"`` 式拼接进 seed_glossary 后 ``int()`` 崩溃）。
    - ``controlled``（type/type_secondary/type_primary）：受控词表，平票 + 抽样无值
      → 交 LLM 自由裁决（unresolved），永不 `。` 拼接。
    - ``prose``（默认，含 pragmatics.* 等散文字段）：保留既有确定性 union 路径。
    """
    if leaf_key in _NUMERIC_LEAF_KEYS:
        return "numeric"
    if leaf_key in _CONTROLLED_LEAF_KEYS:
        return "controlled"
    return "prose"


def _parse_first_chapter(value: Any) -> int:
    """把 first_chapter 解析为章号（A3，2026-10-21）。

    - int/float：直接转 int（float 截断）；
    - str：regex 提取全部整数取 min（旧污染值 ``"22。6"`` → 6）；
    - bool/None/其他类型/无整数：0（保底，不丢 LLM 输出——对齐 LLM 输出保护原则）。
    """
    if isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str):
        matches = re.findall(r"\d+", value)
        if matches:
            return min(int(m) for m in matches)
    return 0


def _funnel_unknown_variants(value: Any) -> Any:
    """Ingest 邊界漏斗（design.md 2.2 + R8 占位家族）：殘留變體 → `不明`。

    - 整值為占位家族（`未` + 描寫/呈現/展現/描述/登場/對話/發言/參與/出現/詳述）
      → 拆子句後全為占位 → 歸一為 `不明`
    - compound 值（如「電視訪談中正式語域；日常中未描寫」）→ 拆子句、
      丟棄占位子句、保留真實子句（`_split_clauses`）
    - 非字串 / 已為 `不明` / 已為 `未知` / 單一真實子句 → 原樣返回
    """
    if not isinstance(value, str):
        return value
    s = value.strip()
    if not s:
        return value
    # 拆子句：占位子句（含 R8 家族）被丟棄，保留真實子句
    clauses = _split_clauses(s)
    if not clauses:
        # 全部子句皆占位/空 → 無真實資訊，歸一為 `不明`
        return "不明"
    if clauses == [s]:
        # 單一真實子句且未變 → 原樣返回（無占位可丟）
        return value
    # 有子句被丟棄 → 返回保留的真實段
    return "；".join(clauses)


def _pragmatics_leaf(value: Any) -> str:
    """pragmatics 子值規整為字串（7 欄扁平字串 schema，prompts-conventions §7.4）。

    字串 strip；未知占位（`不明…`/`未知…`/空白）→ 空串；非 bool 標量轉字串；
    巢狀 dict 展開為「k: v」文本（保內容不丟）；list/其他 → 空串。
    不設長度上限（LLM 輸出保護原則）。
    """
    if isinstance(value, str):
        # R1b 漏斗先行：compound 值丟占位子句保真實段；殘留變體 → `不明` → 空串
        s = _funnel_unknown_variants(value.strip())
        if _is_unknown_value(s):
            return ""
        return s
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, dict):
        return _rich_to_text(value)
    return ""


def _clean_pragmatics(value: Any) -> Any:
    """pragmatics 欄清洗：按 7 欄白名單收口（缺欄補空串，白名單外子鍵丟棄）。

    - 非 dict（空/畸形/字串）→ 交回 `_clean_field`（回空串或原字串）；
    - dict → 僅保留 7 欄，子值規整為扁平字串（`_pragmatics_leaf`）；
      不設長度上限（LLM 輸出保護原則）。
    """
    if not isinstance(value, dict):
        return _clean_field(value)
    return {k: _pragmatics_leaf(value.get(k)) for k in _PRAGMATICS_FIELDS}


def _normalize_pragmatics_dict(value: Any) -> dict:
    """把任意 pragmatics 值規整為穩定 7 欄 dict（缺欄補空串，白名單外丟棄，未知占位清空）。

    - dict → 僅保留 7 欄，子值經 `_pragmatics_leaf`（未知占位 → 空串）；
    - 非 dict（None/字串/畸形）→ 全空 7 欄 dict。
    不設長度上限（LLM 輸出保護原則）。
    """
    if isinstance(value, dict):
        return {k: _pragmatics_leaf(value.get(k)) for k in _PRAGMATICS_FIELDS}
    return {k: "" for k in _PRAGMATICS_FIELDS}


# P1：reading 敬稱/後綴（corpus 實證：さん/くん/ちゃん/先生/せんせい/教授/女史）
_READING_HONORIFIC_RE = re.compile(
    r"(さん|くん|ちゃん|先生|せんせい|教授|女史)"
)


def _sanitize_reading(reading: Any) -> str:
    """P1：reading 後處理（2026-09-17）。

    - 去敬稱/後綴（さん/くん/ちゃん/先生/せんせい/教授/女史）；
    - 空/未知 → 空串。
    應用於 ``vote_merge_character`` 的 LLM 回退路徑與確定性投票路徑。

    截斷判定（僅姓無名而全名證據存在 → 留空）**未在此實作**：需全名證據
    （source/aliases）語境，本純函數無此上下文；誤殺風險高（合法單姓讀音
    無法與截斷區分），列 P2 待有證據通道後再補（implement.md P1a 部分落地）。
    """
    if reading is None:
        return ""
    s = str(reading).strip()
    if not s or _is_unknown_value(s):
        return ""
    # 去敬稱後綴
    s = _READING_HONORIFIC_RE.sub("", s).strip()
    return s


def _rich_to_text(value: Any) -> str:
    """把 rich 欄位值（字符串 或 結構化物件）轉為渲染用文本（向下兼容）。

    - 字符串 → 原樣；
    - 結構化物件（含 sub_attrs）→ 展開 sub_attrs 的「鍵: 值」；
    - 舊巢狀 dict（如 illustrate_reference 的 {hair:..,body:..}）→ 同樣展開；
    - 空/畸形 → 空串。
    """
    if value is None:
        return ""
    if isinstance(value, str):
        s = value.strip()
        if _is_unknown_value(s):
            return ""
        return s
    if isinstance(value, dict):
        sub = value.get("sub_attrs")
        items: dict[Any, Any] = sub if isinstance(sub, dict) and sub else (
            value if "sub_attrs" not in value else {}
        )
        parts = [
            f"{k}: {v}"
            for k, v in items.items()
            if v is not None and str(v).strip() and str(v).strip() != "不明"
        ]
        return "；".join(parts)
    return _text(value)


# rich 角色欄渲染順序（8 欄；include_note=False 時跳過 note，供 note 去重契約）。
_RICH_BRIEF_FIELDS: tuple[tuple[str, str], ...] = (
    ("gender", "性别"),
    ("human", "种族"),
    ("age", "年龄"),
    ("note", "性格/语气"),
    ("sexual_excitation_cues", "性唤起线索"),
    ("sexual_inhibition_cues", "性抑制线索"),
    ("sexual_desire_and_arousal", "性欲与唤起"),
    ("illustrate_reference", "插画参考"),
)


def render_character_rich_brief(
    characters: list[dict[str, Any]] | None,
    *,
    include_note: bool = True,
    header: str = "【角色圣经（rich）】",
) -> str:
    """把 rich 角色列表渲染成译者 side-info（純函數，零 LLM）。

    - 每个角色一段，含完整 rich 欄位（「不明」/空值跳過）；
    - ``include_note=False`` 時省略 note 欄（translator 批級說話人 rich 用，
      note 去重契約：只在命中段 lock speaker 行保留一次 ``｜note:``）；
    - ``header`` 可換區塊標題（translator 批級用「說話人角色檔」避免與
      user 模板既有「角色圣经（rich）」標題重複）；空列表回空串。
    """
    if not characters:
        return ""
    lines = [header]
    for c in characters:
        if not isinstance(c, dict):
            continue
        name = c.get("target") or c.get("source") or ""
        lines.append(f"- {name}({c.get('source', '')})")
        for key, tag in _RICH_BRIEF_FIELDS:
            if key == "note" and not include_note:
                continue
            text = _rich_to_text(c.get(key))
            if text:
                lines.append(f"  {tag}: {text}")
    return "\n".join(lines)


def _validate_rich_struct(raw: dict, base: Any) -> Any:
    """校验 LLM 結構化 rich 記錄；畸形部分丟棄，全空回退 base。"""
    sub = raw.get("sub_attrs")
    sub_attrs = (
        {k: _text(v) for k, v in sub.items() if isinstance(sub, dict) and _text(v)}
        if isinstance(sub, dict)
        else {}
    )
    conflicts: list[dict[str, Any]] = []
    for c in raw.get("conflicts") or []:
        if isinstance(c, dict) and c.get("dimension"):
            cr = c.get("evidence_refs")
            conflicts.append(
                {
                    "dimension": str(c.get("dimension")),
                    "values": c.get("values") if isinstance(c.get("values"), dict) else {},
                    "evidence_refs": list(cr) if isinstance(cr, list) else [],
                }
            )
    rref = raw.get("evidence_refs")
    evidence_refs = list(rref) if isinstance(rref, list) else []
    if not sub_attrs and not conflicts and not evidence_refs:
        return base if base is not None else raw
    return {"sub_attrs": sub_attrs, "conflicts": conflicts, "evidence_refs": evidence_refs}


def _parse_rich_field(raw: Any, base: Any) -> Any:
    """規整 LLM 合成的 rich 欄位值（host 驗證/回退，design.md 3.1/3.2）。

    返回：
    - 合法結構化物件 {"sub_attrs":{str:str},"conflicts":[...],"evidence_refs":[...]}；
    - 或原字符串（舊格式/遷移）；
    - 畸形/空 → 回退 base（已知值），base 亦空則回退 raw。
    """
    if isinstance(raw, str):
        s = raw.strip()
        return s if s else (base if isinstance(base, str) else base)
    if not isinstance(raw, dict):
        return base if base is not None else raw
    if "sub_attrs" in raw or "conflicts" in raw or "evidence_refs" in raw:
        return _validate_rich_struct(raw, base)
    # 舊巢狀 dict（如 illustrate_reference 的 {hair:..,body:..}）→ 包成 sub_attrs
    sub = {k: _text(v) for k, v in raw.items() if _text(v)}
    if sub:
        return {"sub_attrs": sub, "conflicts": [], "evidence_refs": []}
    return base if base is not None else raw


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
        if _is_unknown_value(s):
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


# 列表叶键（``_iter_leaf_values`` 平铺产物 ``key[i]``）的还原规则。
# 支持单层下标；更深层（list 套 list）的平铺键当前 schema 不产生，不展开。
_LIST_INDEX_RE = re.compile(r"^(.*)\[(\d+)\]$")


def _iter_leaf_values(key: str, value: Any) -> Iterator[tuple[str, Any]]:
    """把字段展开为 (leaf_key, leaf_value) 对；嵌套 dict 逐叶键，list 逐元素。

    用于 MAJOR VOTING 的嵌套字段逐叶键计票（illustrate_reference 12 键 /
    sexual_desire_and_arousal 5 键）。leaf_key 以 ``parent.child`` 平铺。
    """
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _iter_leaf_values(f"{key}.{k}", v)
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _iter_leaf_values(f"{key}[{i}]", v)
    else:
        yield key, value


# P1：illustrate_reference 子鍵 facet 解析（2026-09-17）。
# 輕量關鍵詞提取，不改持久化 schema，不丟原始字串。
_RICH_FACET_KEYWORDS: dict[str, dict[str, list[str]]] = {
    "hair": {
        "length": ["長", "短", "中長", "齊肩", "過腰"],
        "texture": ["直", "捲", "波浪", "蓬鬆"],
        "color": ["黑", "棕", "金", "銀", "紅"],
        "surface": ["光澤", "柔順", "毛躁"],
    },
    "breast_detail": {
        "size": ["小", "大", "貧乳", "巨乳", "豐滿"],
        "feature": ["堅實", "柔軟", "下垂", "飽滿"],
        "areola": ["深", "淺", "粉"],
        "nipple": ["挺立", "敏感"],
    },
    "body": {
        "shape": ["曲線", "纖細", "豐滿"],
        "size": ["瘦", "胖", "標準"],
        "skinny_or_fat": ["瘦", "胖"],
        "feature": ["肌肉", "軟", "緊實"],
    },
}

# 罩杯字母（B-H）僅在 cup 語境下才算 size facet：裸字母 "C"/"D"/"E" 子串
# 會命中任何含拉丁字母的文本（如 "style"/"Text"），產生假 size 候選誤導 LLM。
_CUP_SIZE_RE = re.compile(r"([B-H])(?=\s*(?:カップ|罩杯|[Cc][Uu][Pp]))")


def _parse_rich_facets(field: str, text: str) -> dict[str, str]:
    """P1：對 illustrate_reference 子鍵做輕量 facet 解析。

    關鍵詞匹配：掃描 text 中的關鍵詞，命中的 facet 記錄對應值。
    原始字串不丟（僅作候選補充），facet 值為關鍵詞本身或上下文片段。
    罩杯字母（Eカップ/E罩杯/E CUP）經 ``_CUP_SIZE_RE`` 需 cup 語境才命中。
    """
    keywords = _RICH_FACET_KEYWORDS.get(field, {})
    result: dict[str, str] = {}
    for facet, kws in keywords.items():
        for kw in kws:
            if kw in text:
                result[facet] = kw
                break
    if field == "breast_detail" and "size" not in result:
        m = _CUP_SIZE_RE.search(text)
        if m:
            result["size"] = m.group(1)
    return result


def _rich_candidates(chapter_evidence: list[dict]) -> dict[str, Any]:
    """Rich 欄位高熵候選提取（純 Python，零 LLM）。

    對每個 rich 欄位收集非未知值，按 (出現次數 desc, specificity desc) 排序，
    產出候選清單供 LLM 綜合裁決。`chapters` 為真實章序（證據條目的
    `first_chapter`；缺省時退回清單位置索引），去重保序。

    返回結構：
    - 平鋪 rich 欄位（human/age/note/sexual_*）→ 候選清單
    - 巢狀 rich 欄位（sexual_desire_and_arousal/illustrate_reference）→ 逐子鍵候選清單
    """
    result: dict[str, Any] = {}
    flat_rich = ("human", "age", "note", "sexual_excitation_cues", "sexual_inhibition_cues")
    for field in flat_rich:
        merged: dict[str, dict[str, Any]] = {}
        for i, evidence in enumerate(chapter_evidence):
            if not isinstance(evidence, dict):
                continue
            raw = evidence.get(field)
            if raw is None:
                continue
            sv = _text(raw)
            if not sv or _is_unknown_value(sv):
                continue
            chapter_no = evidence.get("first_chapter")
            chapter_no = chapter_no if isinstance(chapter_no, int) else i
            if sv in merged:
                merged[sv]["count"] += 1
                if chapter_no not in merged[sv]["chapters"]:
                    merged[sv]["chapters"].append(chapter_no)
            else:
                merged[sv] = {
                    "value": sv, "count": 1, "chapters": [chapter_no],
                    "specificity": _specificity(sv),
                }
        result[field] = sorted(merged.values(), key=lambda c: (-c["count"], -c["specificity"], c["value"]))

    for field in ("sexual_desire_and_arousal", "illustrate_reference"):
        sub_map: dict[str, dict[str, dict[str, Any]]] = {}
        for i, evidence in enumerate(chapter_evidence):
            if not isinstance(evidence, dict):
                continue
            raw = evidence.get(field)
            if not isinstance(raw, dict):
                continue
            for sub_key, sub_val in raw.items():
                sv = _text(sub_val)
                if not sv or _is_unknown_value(sv):
                    continue
                chapter_no = evidence.get("first_chapter")
                chapter_no = chapter_no if isinstance(chapter_no, int) else i
                sub_map.setdefault(sub_key, {})
                if sv in sub_map[sub_key]:
                    sub_map[sub_key][sv]["count"] += 1
                    if chapter_no not in sub_map[sub_key][sv]["chapters"]:
                        sub_map[sub_key][sv]["chapters"].append(chapter_no)
                else:
                    sub_map[sub_key][sv] = {
                        "value": sv, "count": 1, "chapters": [chapter_no],
                        "specificity": _specificity(sv),
                    }
        nested: dict[str, Any] = {}
        for sub_key, vals in sub_map.items():
            nested[sub_key] = sorted(
                vals.values(), key=lambda c: (-c["count"], -c["specificity"], c["value"])
            )
        result[field] = nested
        # P1：illustrate_reference 子鍵 facet 候選（hair/breast_detail/body）
        if field == "illustrate_reference":
            facets: dict[str, dict[str, Any]] = {}
            for sub_key in ("hair", "breast_detail", "body"):
                cands = nested.get(sub_key)
                if not cands:
                    continue
                # 對 top 候選做 facet 解析（輕量關鍵詞匹配，不丟原始字串）
                facet_map: dict[str, dict[str, Any]] = {}
                for cand in cands[:5]:
                    facets_parsed = _parse_rich_facets(sub_key, cand["value"])
                    for facet, val in facets_parsed.items():
                        key = f"{sub_key}.{facet}"
                        if key in facet_map:
                            facet_map[key]["count"] += 1
                        else:
                            facet_map[key] = {"value": val, "count": 1, "chapters": list(cand["chapters"])}
                if facet_map:
                    facets[sub_key] = {
                        k: {"value": v["value"], "count": v["count"], "chapters": v["chapters"]}
                        for k, v in facet_map.items()
                    }
            if facets:
                result[f"{field}__facets"] = facets
    return result


# 自稱模式：自稱「X」/ 用「X」自稱 / 以「X」自稱
_DEIXIS_SELF_RE = re.compile(
    r"(?:自稱|用|以)\s*[「『]([^」』]+)[」』]"
)
# 稱呼模式：稱<name>為「X」/ 稱呼<name>「X」/ 稱對方「X」
# relation 名匹配 CJK/假名/字母（不含括號/標點），避免貪心匹配把「為」吃進 relation。
# 假名（\u3040-\u30ff）必須在列：relation 可為片假名（リリ/ママ）或平假名暱稱，
# 缺假名會讓「稱リリ為「リリちゃん」」整段解析失敗、稱呼證據從 sub-key 票與
# reconstruct 雙双丟失（2026-09-17 check 修）。
_DEIXIS_RELATION_RE = re.compile(
    r"稱(?:呼)?\s*([\u4e00-\u9fff\u3040-\u30ffa-zA-Z]+?)(?:為)?\s*[「『]([^」』]+)[」』]"
)


def _parse_deixis_subkeys(deixis_text: str) -> dict[str, str]:
    """把 ``pragmatics.deixis`` 自由句拆成 sub-key（P0，2026-09-17）。

    解析規則：
    - 自稱模式（自稱「X」/ 用「X」自稱）→ ``self``
    - 稱呼模式（稱<name>為「X」）→ 以被稱呼對象名作 sub-key；
      無法命名時用確定性 ``someone1/someone2``（按出現順序）。
    - 未匹配到任何模式 → 整串作為 ``raw`` sub-key（不丟資料）。

    返回 ``{sub_key: value}``；空值/未知值不產出。
    """
    if not deixis_text or _is_unknown_value(deixis_text):
        return {}
    result: dict[str, str] = {}
    # 自稱
    m = _DEIXIS_SELF_RE.search(deixis_text)
    if m:
        val = m.group(1).strip()
        if val and not _is_unknown_value(val):
            result["self"] = val
    # 稱呼關係
    someone_counter = 0
    for rm in _DEIXIS_RELATION_RE.finditer(deixis_text):
        relation_name = rm.group(1).strip()
        val = rm.group(2).strip()
        if not val or _is_unknown_value(val):
            continue
        # 被稱呼對象名（如 波多江/秀一/主角/對方）
        # 「對方」/「主角」/「她」等泛稱 → someoneN
        if relation_name in ("對方", "主角", "她", "他", "你"):
            someone_counter += 1
            sub_key = f"someone{someone_counter}"
        else:
            sub_key = relation_name
        result[sub_key] = val
    # 未匹配到任何模式 → 整串保留
    if not result:
        result["raw"] = deixis_text
    return result


def _reconstruct_deixis_string(
    resolved: dict[str, str],
    unresolved: list[str] | None = None,
    fallback_deixis: str = "",
) -> str:
    """把 ``pragmatics.deixis.*`` sub-key 裁決值合回可讀短語（P0，2026-09-17）。

    對外 schema 仍是 ``pragmatics.deixis: str``；內部 vote leaf 才分 sub-key。
    合回規則：
    - ``self`` → 「自稱「X」」
    - 具名 relation（波多江/秀一等）→ 「稱<name>為「X」」
    - ``someoneN`` → 「稱對方「X」」（N 為序號）
    - ``raw`` → 原樣保留
    以「，」連接各子句。

    unresolved 補值（check 修，2026-09-17）：平票 unresolved 的 sub-key 由
    ``fallback_deixis``（LLM 自由裁決字串或抽樣字串）解析補入——否則
    reconstruct 只含 resolved sub-key，LLM 對平票 relation 的裁決值被靜默
    丟棄（違反 LLM 輸出保護原則）。``raw`` fallback 僅在無任何 resolved
    sub-key 時採用（避免與 resolved 子句重複）。無任何 sub-key → 空串
    （呼叫端保留 merged 原值）。
    """
    subkeys: dict[str, str] = {}
    for key, val in resolved.items():
        if not key.startswith("pragmatics.deixis."):
            continue
        subkeys[key[len("pragmatics.deixis."):]] = val
    unresolved_deixis = [
        k for k in (unresolved or []) if k.startswith("pragmatics.deixis.")
    ]
    if unresolved_deixis and fallback_deixis:
        for sub, val in _parse_deixis_subkeys(fallback_deixis).items():
            key = f"pragmatics.deixis.{sub}"
            if key not in unresolved_deixis or sub in subkeys:
                continue
            if sub == "raw" and subkeys:
                continue
            subkeys[sub] = val
    parts: list[str] = []
    for sub, val_ in subkeys.items():
        if sub == "self":
            parts.append(f"自稱「{val_}」")
        elif sub == "raw":
            parts.append(val_)
        elif sub.startswith("someone"):
            parts.append(f"稱對方「{val_}」")
        else:
            parts.append(f"稱{sub}為「{val_}」")
    return "，".join(parts)


def _count_votes(entries: list[dict]) -> dict[str, dict[str, int]]:
    """per-key-per-value 计票（纯函数，零 LLM）：{leaf_key: {value: count}}。

    「不明」/空值视为 absence 不计票；嵌套 dict/list 逐叶键（见
    ``_iter_leaf_values``）。供 MAJOR VOTING 裁决链与 prompt 渲染使用。

    P0（2026-09-17）：``pragmatics.*`` 欄位走子句級計票——值先經
    ``_split_clauses`` 拆子句，逐子句計票，避免整串 exact-match 假平票
    （普查 distinct 率 0.86-1.00）。``pragmatics.deixis`` 額外拆 sub-key
    （self + per-relation），逐 relation 投票。
    """
    counts: dict[str, dict[str, int]] = {}
    for e in entries:
        if not isinstance(e, dict):
            continue
        for k, v in e.items():
            if v is None:
                continue
            for leaf_key, leaf_value in _iter_leaf_values(k, v):
                if _is_rich_leaf(leaf_key):
                    continue
                sv = str(leaf_value).strip()
                if _is_unknown_value(sv):
                    continue
                if leaf_key == "pragmatics.deixis":
                    # deixis sub-key 計票（self + per-relation）
                    for sub_key, sub_val in _parse_deixis_subkeys(sv).items():
                        bucket = counts.setdefault(f"pragmatics.deixis.{sub_key}", {})
                        bucket[sub_val] = bucket.get(sub_val, 0) + 1
                elif leaf_key.startswith("pragmatics."):
                    # 子句級計票：拆子句後逐子句計票
                    for clause in _split_clauses(sv):
                        bucket = counts.setdefault(leaf_key, {})
                        bucket[clause] = bucket.get(clause, 0) + 1
                else:
                    bucket = counts.setdefault(leaf_key, {})
                    bucket[sv] = bucket.get(sv, 0) + 1
    return counts


def _resolve_votes(
    base: dict,
    chapter_evidence: list[dict],
    identity_fields: tuple[str, ...] = ("target", "reading", "gender"),
    *,
    exclude_fields: tuple[str, ...] = (),
) -> tuple[dict[str, str], list[str], dict[str, str]]:
    """MAJOR VOTING 裁决链（纯函数，零 LLM）。

    ``exclude_fields``：完全不參與投票的頂層欄位（如角色 target/reading，
    2026-09-17 主上裁示——名詞/讀音修正走 nlp-fix fix + refine 流程，
    不靠章證據多數票），其 leaf key 直接跳過（不 resolved、不 unresolved）。

    逐 leaf key 逐值计票（``_count_votes``），裁决链：
    1. 多数（plurality，唯一最高票）→ 直接赢；
    2. 平票 → 抽样 tie-break（抽样仅作 tie-break 权威，不作普通一票，
       且拒绝 absence 值——R1 含占位變體）；
    3. 平票且抽样无值（字段领地，2026-10-21）：
       - **R7**：身份字段（``identity_fields``，target/reading/gender 等）
         不並存 → 交 LLM 自由裁决（unresolved）；
       - **numeric**（first_chapter 数值域）：平票取 min（最早首章），零 LLM；
       - **controlled**（type/type_secondary/type_primary 受控词表）：不並存 →
         交 LLM 自由裁决（unresolved）；
       - **prose**（pragmatics.* 等散文字段）→ 确定性 union（拆子句、去占位、
         去重，top-3 以 `。` 連接，reason=並存，零 LLM）；
    4. 所有值皆 absence 或 union 空 → unresolved（交 LLM 自由裁决 + 记 conflict）。

    返回 ``(resolved, unresolved, reasons)``：
    - ``resolved``：{leaf_key: 裁决值}（平铺）；
    - ``unresolved``：交 LLM 的 leaf key 清单；
    - ``reasons``：{leaf_key: "多数"|"抽样"|"並存"|"first_chapter_min"}。
    """
    entries = [e for e in chapter_evidence if isinstance(e, dict)]
    counts = _count_votes(entries)
    resolved: dict[str, str] = {}
    unresolved: list[str] = []
    reasons: dict[str, str] = {}
    for leaf_key, value_counts in counts.items():
        if exclude_fields and _is_identity_leaf(leaf_key, exclude_fields):
            continue
        ranked = sorted(value_counts.items(), key=lambda kv: (-kv[1], kv[0]))
        top_count = ranked[0][1]
        winners = [v for v, c in ranked if c == top_count]
        if len(winners) == 1:
            resolved[leaf_key] = winners[0]
            reasons[leaf_key] = "多数"
            continue
        # P0：pragmatics.deixis.* 視作 identity-like（不並存）。必須在通用抽樣
        # tie-break **之前**判定：通用分支不看 `sv in value_counts`，若 base 的
        # deixis 呈結構形狀（dict）會讓抽樣值無護欄覆寫 surface 票證（check 修，
        # 2026-09-17）。抽樣值必須是平票值之一才可用（不覆寫更強 surface 證據）。
        if leaf_key.startswith("pragmatics.deixis."):
            sampling_val = _leaf_value(base, leaf_key)
            if sampling_val is not None:
                sv = str(sampling_val).strip()
                if sv and not _is_unknown_value(sv) and sv in value_counts:
                    resolved[leaf_key] = sv
                    reasons[leaf_key] = "抽樣"
                    continue
            # 無有效抽樣值 → unresolved（不 union；fallback 補值見
            # `_reconstruct_deixis_string`）
            unresolved.append(leaf_key)
            continue
        # 抽样 tie-break：抽样有值（非 absence）即权威。
        # R1：absence 集 = None / 空白 / 不明* / 未知* / R8 占位家族
        sampling_val = _leaf_value(base, leaf_key)
        if sampling_val is not None:
            sv = str(sampling_val).strip()
            if sv and not _is_unknown_value(sv):
                resolved[leaf_key] = sv
                reasons[leaf_key] = "抽样"
                continue
        # R7：身份字段平票 + 抽样无值 → 不並存，交 LLM 自由裁决（unresolved）。
        if _is_identity_leaf(leaf_key, identity_fields):
            unresolved.append(leaf_key)
            continue
        # 字段领地判定（2026-10-21）：union 只属于 prose；领地判定先于 union。
        known_values = [v for v in value_counts if not _is_unknown_value(v)]
        if _field_territory(leaf_key) == "numeric":
            # 数值域（first_chapter）：平票取 min（最早首章），零 LLM、禁入 union。
            if known_values:
                resolved[leaf_key] = str(min(_parse_first_chapter(v) for v in known_values))
                reasons[leaf_key] = "first_chapter_min"
                continue
            # 全部值皆 absence → 交 LLM 自由裁决
            unresolved.append(leaf_key)
            continue
        if _field_territory(leaf_key) == "controlled":
            # 受控词表（type/type_secondary/type_primary）：平票 + 抽样无值 → 不並存，
            # 交 LLM 自由裁决（复用 R7 的 unresolved 通道，conflicts 记录走 _identity_conflicts）。
            unresolved.append(leaf_key)
            continue
        # prose 字段平票 + 抽样无值 → 确定性 union（design.md 2.4，零 LLM）：
        # 拆子句、去占位、去重；单一子句 → 直接赢；多子句 → 按
        # (票數 desc, specificity desc) 取 top-3 以 `。` 連接，reason=並存。
        if known_values:
            union_result = _union_clauses(known_values, value_counts)
            if union_result:
                resolved[leaf_key] = union_result
                reasons[leaf_key] = "並存"
                continue
        # 所有值皆 absence 或 union 空 → 交 LLM 自由裁决（unresolved）
        unresolved.append(leaf_key)
    return resolved, unresolved, reasons


def _leaf_value(entry: dict, leaf_key: str) -> Any:
    """按平铺 leaf key（``parent.child`` / ``parent[i]``）取 entry 内的值。

    ``key[i]`` 段（``_iter_leaf_values`` 对 list 的平铺产物）先取 dict 键
    再下标进 list，保证抽樣 tie-break 对列表叶键同样有效。
    """
    node: Any = entry
    for part in leaf_key.split("."):
        m = _LIST_INDEX_RE.match(part)
        if m is None:
            if isinstance(node, dict):
                node = node.get(part)
            else:
                return None
            continue
        name, idx = m.group(1), int(m.group(2))
        if isinstance(node, dict):
            node = node.get(name)
        if not isinstance(node, list) or idx >= len(node):
            return None
        node = node[idx]
    return node


def _reconstruct_nested(flat: dict[str, str]) -> dict[str, Any]:
    """把平铺 leaf key（``illustrate_reference.hair`` / ``enders[0]``）重建为巢状结构。

    供 vote_merge 把确定性投票结果还原为 schema 字段形状（含嵌套 dict）；
    列表叶键（``key[i]``，``_iter_leaf_values`` 的平铺产物）重建回 list，
    缺 index 以 None 占位（下游 drop_unknown/_prefer_known 会滤除）。
    """
    result: dict[str, Any] = {}
    for key, value in flat.items():
        parts = key.split(".")
        node = result
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        _set_list_or_leaf(node, parts[-1], value)
    return result


def _set_list_or_leaf(container: dict[str, Any], part: str, value: Any) -> None:
    """在容器上落叶子值；``key[i]`` 段重建回 list（缺 index 以 None 占位）。"""
    m = _LIST_INDEX_RE.match(part)
    if m is None:
        container[part] = value
        return
    name, idx = m.group(1), int(m.group(2))
    bucket = container.get(name)
    if not isinstance(bucket, list):
        bucket = []
        container[name] = bucket
    while len(bucket) <= idx:
        bucket.append(None)
    bucket[idx] = value


def normalize_chapter_evidence(
    source_text: str, raw: Any, pair: str = "ja->zh-TW"
) -> dict[str, Any]:
    """逐章证据准入闸（纯函数，零 LLM）：清洗并校验模型输出的章节证据。

    丢弃（不崩溃、不静默截断、绝不写入无效数据）：
    - ``source`` 未出现在章源文的角色/术语（模型捏造实体）；
    - 任一字符串字段含控制字符（Cc，防注入）；
    - 非 schema 字段（防模型注入无关数据）。

    不对栏位长度设限：LLM 产出昂贵，描述性栏位（note/age/sexual_*/style_note）
    允许写长；长度约束仅 glossary store 的 SSOT 键（source/target）负责。

    仅保留 ``characters`` / ``terms`` / ``style_note`` 三个 schema 字段
    （外加 6 个绝对风格键 tone/narration/pacing/register/dialogue_style/rhetoric，
    短值，见 ``_STYLE_KEYS``）。
    """
    if not isinstance(raw, dict):
        return {}
    source_text = source_text or ""
    characters: list[dict[str, str]] = []
    raw_characters = raw.get("characters")
    for item in raw_characters if isinstance(raw_characters, list) else []:
        if not isinstance(item, dict):
            continue
        # R1b 不明-only 漏斗：殘留占位變體歸一為「不明」、compound 值丟占位段
        # 保真實段（design.md 2.2），先 `_clean_field` 再 funnel（順序不可反）。
        cleaned = {
            k: _funnel_unknown_variants(_clean_field(item.get(k)))
            for k in _CHARACTER_FIELDS
        }
        prag_raw = item.get("pragmatics")
        if prag_raw is not None:
            # pragmatics 走 7 欄白名單收口（design.md D1：7 欄固定扁平字串）。
            # 畸形/非 dict → 空 7 欄 dict（穩定形狀），未知占位清空。
            cleaned["pragmatics"] = _normalize_pragmatics_dict(prag_raw)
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
        # target 语言对不变量校验（08-26-term-write-boundary-sanitize v2）：
        # 违规直接拒收该条，绝不启发式改写。空 target 合法（source_only）。
        target = cleaned.get("target", "")
        if target:
            reason = validate_target_for_pair(
                target, get_pair_rules(pair)
            )
            if reason is not None:
                continue
        terms.append(cleaned)
    style_note = _clean_field(raw.get("style_note"))
    if _has_control_char(style_note):
        style_note = ""
    out: dict[str, Any] = {"characters": characters, "terms": terms}
    if style_note:
        out["style_note"] = style_note
    # 6 个绝对风格键（短值）：走 _clean_field + 控制字符清空；**始终落盘**（空串
    # 也保留键），供幂等标记「含 6 键」判定与投票输入对齐。
    for key in _STYLE_KEYS:
        value = _clean_field(raw.get(key))
        if _has_control_char(value):
            value = ""
        out[key] = value
    return out


class Analyzer(Agent):
    def analyze(self, sample_text: str) -> dict[str, Any]:
        """分析样本文本，并返回经过类型清洗的风格、角色和术语信息。"""
        system = prompts.render("analyzer_system", src=self.src, tgt=self.tgt)
        # 前缀缓存：内联标注规则恒在 system（规则内含「无标注则忽略」语义），
        # 使 system 前缀逐 token 稳定，vLLM 自动前缀缓存跨章命中。
        system += "\n" + prompts.INLINE_ANNOTATION_RULE
        user = prompts.render("analyzer_user", src=self.src, tgt=self.tgt, sample=sample_text)
        # 不传 default：分析失败照常抛出，由调用方决定（prepare 阶段失败应显式暴露）
        data = self._ask_json(system, user, tier="cheap")
        if not isinstance(data, dict) or not data:
            data = {}
        for key in _ANALYSIS_TEXT_KEYS:
            data[key] = _text(data.get(key))
        data["characters"] = self.dict_items(data.get("characters"))
        data["terms"] = self.dict_items(data.get("terms"))
        # 顶层键白名单过滤：丢弃 LLM 回传中的垃圾键（如 "," / ""），单一事实来源。
        # 字形純化（10-29-llm-zh-glyph-purity）：書級 analysis 的中文欄位值統一過閘
        # （跳過源語字面鍵 source/reading；只轉字形不丟條目）。
        purified = purify_target_values(data, target=self.tgt)
        return {k: v for k, v in purified.items() if k in _ANALYSIS_TOP_LEVEL_KEYS}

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
            # 代名词/敬语 stoplist（09-04-speech-dialog-attrib）：说话标记不种入
            # glossary 主条目（只可作人名 alias），auto 写入路径在此拦截。
            if is_speech_marker(source):
                continue
            fc = _parse_first_chapter(ch.get("first_chapter", 0)) if final else 0
            _res = store.upsert_term(
                GlossaryTerm(
                    source=source,
                    target=target,
                    reading=_text(ch.get("reading")),
                    type=TYPE_PERSON,
                    gender=_text(ch.get("gender")),
                    note=_text(ch.get("note")),
                    first_chapter=fc,
                    status="ok" if final else "provisional",
                    provenance="auto",
                ),
                chapter=fc,
                replace_provisional=final,
            )
            if _res != "rejected":
                count += 1
        for tm in self.dict_items(analysis.get("terms")):
            source = _text(tm.get("source"))
            target = _text(tm.get("target"))
            if not source or not target:
                continue
            # 代名词/敬语 stoplist（09-04-speech-dialog-attrib）：说话标记不种入
            # glossary 主条目（只可作人名 alias），auto 写入路径在此拦截。
            if is_speech_marker(source):
                continue
            fc = _parse_first_chapter(tm.get("first_chapter", 0)) if final else 0
            # 優先讀 type_primary（相容已跑過的中間版本 prompt），回退 type；
            # type 歸一化由 upsert_term SSOT 統一處理（_normalize_term_type）。type_secondary 直接讀。
            _type_val = _text(tm.get("type_primary")) or _text(tm.get("type")) or "TERM"
            _res = store.upsert_term(
                GlossaryTerm(
                    source=source,
                    target=target,
                    reading=_text(tm.get("reading")),
                    type=_type_val,
                    type_secondary=_text(tm.get("type_secondary")),
                    note=_text(tm.get("note")),
                    first_chapter=fc,
                    status="ok" if final else "provisional",
                    provenance="auto",
                ),
                chapter=fc,
                replace_provisional=final,
            )
            if _res != "rejected":
                count += 1
        return count

    def analyze_chapter(
        self,
        source_text: str,
        book_brief: str,
        known_context: str = "",
        raw_source_text: str | None = None,
    ) -> dict[str, Any]:
        """逐章分析（cheap tier）：该章角色/术语/风格偏差。失败回退 {}。

        雙軌契約：
        - ``source_text``（eff，含 X-NER 標註）→ prompt 輸入
        - ``raw_source_text``（raw source）→ ``normalize_chapter_evidence`` 字面命中校驗
          （防 ``<X-NER>`` 標籤破壞 source 命中）
        - ``raw_source_text`` 為 None 時回退用 ``source_text``（無標註時兩者相同）。

        EmptyContentError（thinking 燒盡預算不吐答案）→ 對半窗口（8000→4000）
        重投一次；二次仍敗回退 {}。其他異常直接回退 {}（遙測留痕）。

        ``known_context`` 为前序章节累积的 merged {character/term} 知识（纯
        Python derive，丢「不明」/空值），供本章分析参考（全回馈，Q1=A）。

        返回结果经 ``normalize_chapter_evidence`` 准入闸清洗（纯函数）：捏造
        source / 控制字符 / 超长 / 非 schema 字段一律丢弃，绝不写入无效数据。

        統掃契約：LLM 單次呼叫同時產出 ``digest``（章節梗概，≤400 字）與
        逐章證據（characters/terms/風格鍵）。回傳 dict 含 ``digest`` 與 ``scope``
        四個 sibling 鍵（digest/state/state_over_cap/scope）；``digest`` 在 ``normalize_chapter_evidence`` 准入閘**之前**
        取出（守 llm-output-preservation：digest 是描述性欄位，不因長度丟棄，
        僅做 ≤400 字截斷語義）。
        """
        if not source_text.strip():
            return {"digest": "", "scope": {}}
        system = prompts.render("analyzer_chapter_system", src=self.src, tgt=self.tgt)
        # 前缀缓存：内联标注规则恒在 system（规则内含「无标注则忽略」语义），
        # 使 system 前缀逐 token 稳定，vLLM 自动前缀缓存跨章命中。
        system += "\n" + prompts.INLINE_ANNOTATION_RULE
        user = prompts.render(
            "analyzer_chapter_user",
            src=self.src,
            tgt=self.tgt,
            book_brief=book_brief or "（无）",
            known_context=known_context or "（无）",
            source=source_text[: prompts.DIGEST_SOURCE_WINDOW],
        )
        try:
            data = self._ask_json(system, user, tier="cheap")
        except EmptyContentError:
            # 燒盡 = thinking 燒盡輸出預算不吐答案（events 實證：temp 0.3 燒 12/15 章、
            # 0.5 仍燒 9/15，reasoning 8k-48k tok）。對半窗口重投一次（polisher 同款
            # 恢復語義：減輸入減思考）；二次仍敗由 default={} 回退（遙測留痕）。
            self._emit_event(
                "analyzer_empty_retry",
                reason="empty_content",
                original_window=prompts.DIGEST_SOURCE_WINDOW,
                retry_window=4000,
            )
            user_half = prompts.render(
                "analyzer_chapter_user",
                src=self.src,
                tgt=self.tgt,
                book_brief=book_brief or "（无）",
                known_context=known_context or "（无）",
                source=source_text[:4000],
            )
            data = self._ask_json(system, user_half, tier="cheap", default={})
        except Exception as error:
            self._log_fallback(error, "cheap")
            return {"digest": "", "scope": {}}
        # 統掃：先取 digest（[:400]，10-29 增衣著道具狀態後放寬）再進准入閘（whitelist 不動）
        _raw_digest = data.get("digest", "") if isinstance(data, dict) else ""
        digest = str(_raw_digest or "")  # 不截斷（llm-output-preservation）
        # 章節狀態（per-chapter state，獨立預算；10-29 主上定案各自 400 字）
        _raw_state = data.get("state", {}) if isinstance(data, dict) else {}
        state, _state_over_cap = normalize_state(_raw_state)
        # 字形純化（10-29-llm-zh-glyph-purity，實測 digest 污染 21%）：截斷後套用
        # （1:1 映射不改長度），冪等。
        digest = purify_zh_glyphs(digest, target=self.tgt)
        # 鍵也要純化（角色名可能帶簡體字形，會進【本章狀態】注入）
        state = {
            purify_zh_glyphs(k, target=self.tgt): purify_zh_glyphs(v, target=self.tgt)
            for k, v in state.items()
        }
        # 雙軌：prompt 用 source_text（eff），校驗用 raw_source_text（raw source）
        validate_text = raw_source_text if raw_source_text is not None else source_text
        scope = normalize_chapter_evidence(validate_text, data, pair=f"{self.src}->{self.tgt}")
        return {"digest": digest, "state": state, "state_over_cap": _state_over_cap, "scope": scope}

    def analyze_chapter_once(
        self,
        source_text: str,
        window: int,
        profile: dict[str, Any] | None = None,
        book_brief: str = "",
        known_context: str = "",
        raw_source_text: str | None = None,
    ) -> dict[str, Any]:
        """單次逐章分析（指定 window + profile），不做內建重投。

        雙軌契約：
        - ``source_text``（eff，含 X-NER 標註）→ prompt 輸入
        - ``raw_source_text``（raw source）→ ``normalize_chapter_evidence`` 字面命中校驗
          （防 ``<X-NER>`` 標籤破壞 source 命中）
        - ``raw_source_text`` 為 None 時回退用 ``source_text``（無標註時兩者相同）。

        返回 **outcome** dict：
        - ``digest``：統掃章節梗概（≤400 字，先取再進准入閘；失敗/空源文為 ""）
        - ``scope``：經 ``normalize_chapter_evidence`` 清洗後的證據 dict
        - ``failure_kind``：None（成功）或失敗原因字串
          （network/timeout/json_parse/empty_content/all_claims_rejected）
        - ``physical_request_count``：本次操作實際 HTTP 請求數（1 或 2）
        - ``submitted_claim_count``：LLM 回傳的原始角色/術語條數（P0-4）
        - ``accepted_claim_count``：經准入閘清洗後保留的條數（P0-4）

        不吞例外——讓 ``failed`` 狀態可產生（對齊 design.md §2.1 P0 修訂）。
        P0-4：submitted>0 且 accepted==0 且無有效風格 → ``failure_kind="all_claims_rejected"``
        → 狀態機映射 ``failed``（區分「模型明確全空」與「全部被准入閘拒收」）。
        """
        if not source_text.strip():
            return {
                "digest": "",
                "scope": {},
                "failure_kind": None,
                "physical_request_count": 0,
                "submitted_claim_count": 0,
                "accepted_claim_count": 0,
            }
        system = prompts.render("analyzer_chapter_system", src=self.src, tgt=self.tgt)
        # 前缀缓存：内联标注规则恒在 system（规则内含「无标注则忽略」语义），
        # 使 system 前缀逐 token 稳定，vLLM 自动前缀缓存跨章命中。
        system += "\n" + prompts.INLINE_ANNOTATION_RULE
        user = prompts.render(
            "analyzer_chapter_user",
            src=self.src,
            tgt=self.tgt,
            book_brief=book_brief or "（無）",
            known_context=known_context or "（無）",
            source=source_text[:window],
        )
        profile = profile or {}
        tier = profile.get("tier", "cheap")
        max_tokens = profile.get("max_tokens")
        try:
            data = self._ask_json(
                system, user, tier=tier, max_tokens=max_tokens
            )
        except EmptyContentError:
            return {
                "digest": "",
                "scope": {},
                "failure_kind": "empty_content",
                "physical_request_count": 1,
                "submitted_claim_count": 0,
                "accepted_claim_count": 0,
            }
        except Exception as error:
            self._log_fallback(error, tier)
            # 判定 failure_kind
            kind = "network"
            err_str = str(error).lower()
            if "timeout" in err_str or "timed out" in err_str:
                kind = "timeout"
            elif "json" in err_str or "parse" in err_str:
                kind = "json_parse"
            return {
                "digest": "",
                "scope": {},
                "failure_kind": kind,
                "physical_request_count": 1,
                "submitted_claim_count": 0,
                "accepted_claim_count": 0,
            }
        # 統掃：先取 digest（[:400]，10-29 增衣著道具狀態後放寬）再進准入閘（whitelist 不動）
        _raw_digest = data.get("digest", "") if isinstance(data, dict) else ""
        digest = str(_raw_digest or "")  # 不截斷（llm-output-preservation）
        # 章節狀態（per-chapter state，獨立預算；10-29 主上定案各自 400 字）
        _raw_state = data.get("state", {}) if isinstance(data, dict) else {}
        state, _state_over_cap = normalize_state(_raw_state)
        # 字形純化（10-29-llm-zh-glyph-purity，實測 digest 污染 21%）：截斷後套用
        # （1:1 映射不改長度），冪等。
        digest = purify_zh_glyphs(digest, target=self.tgt)
        # 鍵也要純化（角色名可能帶簡體字形，會進【本章狀態】注入）
        state = {
            purify_zh_glyphs(k, target=self.tgt): purify_zh_glyphs(v, target=self.tgt)
            for k, v in state.items()
        }
        # 雙軌：prompt 用 source_text（eff），校驗用 raw_source_text（raw source）
        validate_text = raw_source_text if raw_source_text is not None else source_text
        scope = normalize_chapter_evidence(validate_text, data, pair=f"{self.src}->{self.tgt}")
        # 字形純化（10-29-llm-zh-glyph-purity）：准入閘**之後**純化證據的描述性中文值
        # （source/quote/evidence 等源語字面鍵跳過）；reconcile 比對走 _norm_name
        # （zhconv 已容忍簡繁變體），不受影響。冪等。
        scope = purify_target_values(scope, target=self.tgt)
        # P0-4：記錄 submitted/accepted claim 計數，區分「全空」與「全部被准入閘拒收」
        submitted = 0
        if isinstance(data, dict):
            raw_chars = data.get("characters")
            raw_terms = data.get("terms")
            submitted += len(raw_chars) if isinstance(raw_chars, list) else 0
            submitted += len(raw_terms) if isinstance(raw_terms, list) else 0
        accepted = len(scope.get("characters", [])) + len(scope.get("terms", []))
        failure_kind = None
        if submitted > 0 and accepted == 0:
            # 全部 claims 被准入閘拒收（source 未命中章源文）→ failed
            failure_kind = "all_claims_rejected"
        return {
            "digest": digest,
            "state": state,
            "state_over_cap": _state_over_cap,
            "scope": scope,
            "failure_kind": failure_kind,
            "physical_request_count": 1,
            "submitted_claim_count": submitted,
            "accepted_claim_count": accepted,
        }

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
        data = self._ask_json(system, user, tier="cheap", default=None)
        if not isinstance(data, dict) or not data:
            return base
        merged = {
            k: (
                _normalize_pragmatics_dict(data.get(k))
                if k == "pragmatics"
                else _clean_field(data.get(k))
            )
            for k in _CHARACTER_FIELDS
        }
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

    def canonicalize_sources(
        self,
        sampling_chars: dict[str, dict],
        sampling_terms: dict[str, dict],
        char_sources: list[str],
        term_sources: list[str],
        glossary_aliases: dict[str, list[str]],
        existing: dict,
        book_brief: str = "",
        drop_speech_marks: bool = False,
    ) -> dict | None:
        """LLM canonical 归一提案（strong tier，R1）。

        输入三源：抽样 bible（sampling_chars/terms）+ staging raw source 清单
        （char_sources/term_sources）+ glossary 既有 aliases。输出提案
        ``{"characters": {C: {"aliases": [...]}}, "terms": {...}}``（aliases
        不含 canonical 自身）。失败回退 None（调用方标 retryable，不写
        accepted，重跑收敛）。

        ``drop_speech_marks=True``（R6）：口癖/敬語不得独立成 canonical 主条目，
        仅可作人名 alias（prompt 规则注入）。
        """
        speech_marks_rule = (
            "6. 【口癖/敬語限制（drop_speech_marks）】代名詞（俺/僕/私/君/お前 等）"
            "與敬語後綴（さん/くん/ちゃん/君/様/殿/先生，含 人名+敬語 如 波多江くん）"
            "不得作為 canonical 主條目；僅可在與明確人名同章共現且有語境證據時"
            "作為該人名 alias，無法確定歸屬則保持獨立（不建、不併）。\n"
            if drop_speech_marks
            else ""
        )
        system = prompts.render(
            "canonicalize_system",
            src=self.src,
            tgt=self.tgt,
            speech_marks_rule=speech_marks_rule,
        )
        system = self._with_regional_system(system)
        user = prompts.render(
            "canonicalize_user",
            src=self.src,
            tgt=self.tgt,
            book_brief=book_brief or "（无）",
            char_sources="\n".join(f"- {s}" for s in sorted(char_sources)) or "（无）",
            term_sources="\n".join(f"- {s}" for s in sorted(term_sources)) or "（无）",
            existing=json.dumps(existing, ensure_ascii=False, indent=2) if existing else "（无）",
            glossary_aliases=(
                json.dumps(glossary_aliases, ensure_ascii=False, indent=2)
                if glossary_aliases
                else "（无）"
            ),
            sampling=(
                json.dumps(
                    {"characters": sampling_chars, "terms": sampling_terms},
                    ensure_ascii=False,
                    indent=2,
                )
                if sampling_chars or sampling_terms
                else "（无）"
            ),
        )
        data = self._ask_json(system, user, tier="cheap", default=None)
        if not isinstance(data, dict) or not data:
            return None
        proposal: dict[str, Any] = {"characters": {}, "terms": {}}
        for field in ("characters", "terms"):
            raw = data.get(field)
            if not isinstance(raw, dict):
                continue
            for canon, entry in raw.items():
                if not isinstance(entry, dict):
                    continue
                aliases = [
                    str(a).strip()
                    for a in entry.get("aliases", [])
                    if isinstance(a, str) and str(a).strip()
                ]
                proposal[field][str(canon)] = {"aliases": aliases}
        return proposal

    def vote_merge_character(
        self,
        source: str,
        sampling_entry: dict[str, Any],
        chapter_evidence: list[dict[str, Any]],
        aliases: list[str],
        book_brief: str = "",
        fallback_out: list | None = None,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """逐角色 MAJOR VOTING 归并（strong tier，逐角色 1 次，R2）。

        内部用 ``_resolve_votes`` 做确定性计票（多数 → 抽样 tie-break →
        自由裁决），LLM 综合 rich 字段 + 自由裁决 unresolved key。返回
        ``(merged_entry, conflicts)``；merged entry 含 ``aliases`` 字段。
        失败回退抽样 entry + 确定性投票结果（零中断，error-handling.md
        Agent 契约）。
        """
        base = dict(sampling_entry) if isinstance(sampling_entry, dict) else {}
        if not chapter_evidence:
            return base, []
        # 2026-09-17 主上裁示：角色 target/reading 不走多數投票（名詞/讀音修正走
        # nlp-fix fix + refine 流程）；僅 gender + pragmatics.* 參與投票。
        # exclude_fields 使 target/reading leaf 不計裁決（否則平票時落入
        # 非身份 union 分支，產生「与野。波多江」式拼接垃圾）。
        resolved, unresolved, reasons = _resolve_votes(
            base, chapter_evidence, _CHARACTER_IDENTITY_FIELDS,
            exclude_fields=("target", "reading"),
        )
        # prompt 計票區塊同樣排除 target/reading（與「不走多數投票」語意一致）。
        vote_counts = {
            k: v for k, v in _count_votes(chapter_evidence).items()
            if not _is_identity_leaf(k, ("target", "reading"))
        }
        system = prompts.render("vote_merge_character_system", src=self.src, tgt=self.tgt)
        rich_cands = _rich_candidates(chapter_evidence)
        rich_cands_json = (
            json.dumps(rich_cands, ensure_ascii=False, indent=2)
            if any(rich_cands.values())
            else "（无）"
        )
        user = prompts.render(
            "vote_merge_character_user",
            src=self.src,
            tgt=self.tgt,
            source=source,
            aliases="、".join(aliases) if aliases else "（无）",
            sampling=json.dumps(base, ensure_ascii=False, indent=2) if base else "（无）",
            chapter_evidence=json.dumps(chapter_evidence, ensure_ascii=False, indent=2),
            vote_counts=json.dumps(vote_counts, ensure_ascii=False, indent=2) if vote_counts else "（无）",
            resolved=json.dumps(resolved, ensure_ascii=False, indent=2) if resolved else "（无）",
            unresolved="、".join(unresolved) if unresolved else "（无）",
            book_brief=book_brief or "（无）",
            rich_candidates=rich_cands_json,
        )
        data = self._ask_json(system, user, tier="cheap", default=None)
        data = _unwrap_single_item_shell(data, ("characters",))  # A2：主键壳解包（先于单根校验）
        resolved_nested = _reconstruct_nested(resolved)
        raw_conflicts = _identity_conflicts(source, resolved, reasons, vote_counts)
        # 2026-09-17：target/reading 不走多數投票 → 衝突僅保留 gender + pragmatics.* 欄位
        allowed = set(_CHARACTER_IDENTITY_FIELDS)
        conflicts = [
            c for c in raw_conflicts
            if c["key"] in allowed or c["key"].startswith("pragmatics.")
        ]
        # R3 follow-up + PRD A（2026-10-22）：LLM 回傳非空 source 且 ≠ 簇內任何已知名
        # （canonical / aliases / base.source / 章證據 source 字面）→ 錯形/source 不符，
        # 走抽樣 + 確定性投票回退（不覆寫 source 後接納其他欄位），並記入 fallback_out。
        # 簇感知判定消除 `老陈`/`肥宅陈` 類誤判 fallback 重放。
        llm_source = data.get("source") if isinstance(data, dict) else None
        known_names = _known_source_names(source, aliases, base, chapter_evidence)
        source_mismatch = (
            isinstance(llm_source, str)
            and bool(llm_source)
            and not any(_source_matches(llm_source, kn) for kn in known_names)
        )
        if not _is_single_root_object(data) or source_mismatch:
            # 失败回退：抽样 entry + 确定性投票结果（不中断管线）。
            # pragmatics 為巢狀部分投票：未命中的子鍵保留抽樣值，不得整包覆寫。
            merged = dict(base)
            for k, v in resolved_nested.items():
                if v is None:
                    continue
                if k == "pragmatics":
                    merged["pragmatics"] = _normalize_pragmatics_dict(
                        _prefer_known(base.get("pragmatics"), v)
                    )
                else:
                    merged[k] = v
            merged["source"] = source
            merged["aliases"] = list(aliases)
            # P1：reading 後處理（回退路徑）
            merged["reading"] = _sanitize_reading(merged.get("reading"))
            # P0：deixis sub-key 合回可讀短語（回退路徑也適用；unresolved
            # sub-key 由抽樣 deixis 字串補，避免 resolved_nested 的巢狀 dict
            # 被 _pragmatics_leaf 攤平成「self: アタシ」式文本）。
            base_prag_fallback = base.get("pragmatics")
            base_deixis = (
                str(base_prag_fallback.get("deixis") or "")
                if isinstance(base_prag_fallback, dict) else ""
            )
            deixis_str = _reconstruct_deixis_string(
                resolved, unresolved=unresolved, fallback_deixis=base_deixis
            )
            if deixis_str:
                merged_prag = merged.get("pragmatics")
                if not isinstance(merged_prag, dict):
                    merged_prag = _normalize_pragmatics_dict(None)
                    merged["pragmatics"] = merged_prag
                merged_prag["deixis"] = deixis_str
            if fallback_out is not None:
                fallback_out.append(source)
            return merged, conflicts
        # PRD A：LLM 回傳 source 命中簇內非 canonical 已知名（alias / base.source /
        # 章證據 source 字面）時，強制正名回 requested canonical（source 欄仍由
        # `_source_form_on_accept` 字面契約管轄，不影響 digest keying）。
        if isinstance(llm_source, str) and bool(llm_source) and not _source_matches(
            llm_source, source
        ):
            data["source"] = source
        merged = {
            k: (
                _normalize_pragmatics_dict(data.get(k))
                if k == "pragmatics"
                else _clean_field(data.get(k))
            )
            for k in _CHARACTER_FIELDS
            if k not in _RICH_FIELD_SET
        }
        # 源文本字面 form 優先（2026-10-22 主上定案）：requested canon 若與章
        # 證據字面僅字形差異，source 欄回歸證據字面，不固化 target 字形漂移。
        merged["source"] = _source_form_on_accept(source, base, chapter_evidence)
        merged["aliases"] = list(aliases)
        # P1：reading 後處理（去敬稱/後綴、截斷置空）
        merged["reading"] = _sanitize_reading(merged.get("reading"))
        # 身份字段：投票结果权威（LLM 自由裁决的 key 除外，LLM 值即裁决）。
        for k in _CHARACTER_IDENTITY_FIELDS:
            rv = resolved_nested.get(k)
            if rv is not None and k not in unresolved:
                merged[k] = _prefer_known(merged.get(k), rv)
        # rich 字段：LLM 結構化合成（host 驗證/回退，design.md 3.1/3.2）；
        # 畸形/空 → 回退 base（抽樣值），保證已知值不丟失。
        for k in _CHARACTER_RICH_FIELDS:
            merged[k] = _parse_rich_field(data.get(k), base.get(k))
        # 兜底：LLM 漏掉的字段用抽样/证据有值者。
        evidence_base = dict(base)
        for evidence in chapter_evidence:
            if not isinstance(evidence, dict):
                continue
            for key in _CHARACTER_FIELDS:
                evidence_base[key] = _prefer_known(evidence.get(key), evidence_base.get(key))
        evidence_base["source"] = source
        # pragmatics 離散欄位投票結果應用（多數→抽樣 tie-break→並存 union→LLM 裁決）。
        # 巢狀部分投票：基底 = 抽樣/章節證據與 LLM 輸出（未投票子鍵保底，
        # 已知值不丟失），投票結果權威覆寫已裁決子鍵。
        pragmatics_resolved = resolved_nested.get("pragmatics")
        if pragmatics_resolved is not None:
            merged["pragmatics"] = _normalize_pragmatics_dict(
                _prefer_known(
                    _prefer_known(evidence_base.get("pragmatics"), merged.get("pragmatics")),
                    pragmatics_resolved,
                )
            )
        # P0：pragmatics.deixis sub-key 裁決值合回可讀短語（對外 schema 仍是扁平字串）。
        # unresolved sub-key 由 LLM 自由裁決的 deixis 字串補入（不丟 LLM 對
        # 平票 relation 的裁決值；LLM 未回/回空則保持 merged 原值）。
        llm_deixis = ""
        llm_prag_raw = data.get("pragmatics")
        if isinstance(llm_prag_raw, dict) and isinstance(llm_prag_raw.get("deixis"), str):
            llm_deixis = llm_prag_raw["deixis"].strip()
        deixis_str = _reconstruct_deixis_string(
            resolved, unresolved=unresolved, fallback_deixis=llm_deixis
        )
        if deixis_str:
            merged_prag = merged.get("pragmatics")
            if not isinstance(merged_prag, dict):
                merged_prag = _normalize_pragmatics_dict(None)
                merged["pragmatics"] = merged_prag
            merged_prag["deixis"] = deixis_str
        # R3 逐子鍵 rescue：LLM 對某子鍵回空/未知，但章節證據有已知值 → 用證據補救。
        # 修 大海渡幸代 7 欄全空（LLM 回 truthy-but-empty dict 繞過 fallback）。
        merged_prag = merged.get("pragmatics")
        if isinstance(merged_prag, dict):
            evidence_prag = evidence_base.get("pragmatics")
            if not isinstance(evidence_prag, dict):
                evidence_prag = {}
            for sub_key in _PRAGMATICS_FIELDS:
                cur = merged_prag.get(sub_key, "")
                if _is_unknown_value(cur):
                    rescue_val = _prefer_known(evidence_prag.get(sub_key, ""), cur)
                    if not _is_unknown_value(rescue_val):
                        merged_prag[sub_key] = str(rescue_val).strip()
        for k in _CHARACTER_FIELDS:
            if k in ("source", "aliases"):
                continue
            if merged.get(k) in (None, "", "不明"):
                merged[k] = _prefer_known(evidence_base.get(k), merged.get(k))
        return merged, conflicts

    def vote_merge_term(
        self,
        source: str,
        sampling_entry: dict[str, Any],
        term_evidence: list[dict[str, Any]],
        aliases: list[str],
        book_brief: str = "",
        fallback_out: list | None = None,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """多章术语 MAJOR VOTING 归并（strong tier，R4）。

        同 ``vote_merge_character`` 机制（source/target/reading/type/note）。
        返回 ``(merged, conflicts)``；merged 含 ``aliases`` 字段。失败回退
        抽样 entry（零中断）。
        """
        base = dict(sampling_entry) if isinstance(sampling_entry, dict) else {}
        if not term_evidence:
            return base, []
        # R7：術語身份字段（target/reading/type）平票 + 抽样无值时不並存，交 LLM 自由裁决
        resolved, unresolved, reasons = _resolve_votes(
            base, term_evidence, _TERM_IDENTITY_FIELDS
        )
        system = prompts.render("vote_merge_term_system", src=self.src, tgt=self.tgt)
        system = self._with_regional_system(system)
        user = prompts.render(
            "vote_merge_term_user",
            src=self.src,
            tgt=self.tgt,
            source=source,
            aliases="、".join(aliases) if aliases else "（无）",
            sampling=json.dumps(base, ensure_ascii=False, indent=2) if base else "（无）",
            chapter_evidence=json.dumps(term_evidence, ensure_ascii=False, indent=2),
            vote_counts=json.dumps(_count_votes(term_evidence), ensure_ascii=False, indent=2),
            resolved=json.dumps(resolved, ensure_ascii=False, indent=2) if resolved else "（无）",
            unresolved="、".join(unresolved) if unresolved else "（无）",
            book_brief=book_brief or "（无）",
        )
        data = self._ask_json(system, user, tier="cheap", default=None)
        data = _unwrap_single_item_shell(data, ("terms",))  # A2：单元素包裹壳解包（先于单根校验）
        resolved_nested = _reconstruct_nested(resolved)
        conflicts = _identity_conflicts(source, resolved, reasons, _count_votes(term_evidence))
        # R3 follow-up + PRD A（2026-10-22）：LLM 回傳非空 source 且 ≠ 簇內任何已知名
        # （canonical / aliases / base.source / 術語證據 source 字面）→ 錯形/source 不符，
        # 走抽樣 + 確定性投票回退（不覆寫 source 後接納其他欄位），並記入 fallback_out。
        # 簇感知判定（同角色路徑，消除術語側同款誤判 fallback 重放）。
        llm_source = data.get("source") if isinstance(data, dict) else None
        known_names = _known_source_names(source, aliases, base, term_evidence)
        source_mismatch = (
            isinstance(llm_source, str)
            and bool(llm_source)
            and not any(_source_matches(llm_source, kn) for kn in known_names)
        )
        if not _is_single_root_object(data) or source_mismatch:
            merged = dict(base)
            merged.update({k: v for k, v in resolved_nested.items() if v is not None})
            merged["source"] = source
            merged["aliases"] = list(aliases)
            if fallback_out is not None:
                fallback_out.append(source)
            return merged, conflicts
        # PRD A：LLM 回傳 source 命中簇內非 canonical 已知名時強制正名回 requested。
        if isinstance(llm_source, str) and bool(llm_source) and not _source_matches(
            llm_source, source
        ):
            data["source"] = source
        merged = {k: _clean_field(data.get(k)) for k in _TERM_FIELDS}
        # 源文本字面 form 優先（2026-10-22 主上定案）：term.source 必須是章源文
        # 字面 form；requested canon 僅字形差異時回歸證據字面。
        merged["source"] = _source_form_on_accept(source, base, term_evidence)
        merged["aliases"] = list(aliases)
        for k in _TERM_IDENTITY_FIELDS:
            rv = resolved_nested.get(k)
            if rv is not None and k not in unresolved:
                merged[k] = _prefer_known(merged.get(k), rv)
        note_rv = resolved_nested.get("note")
        if note_rv is not None:
            merged["note"] = _prefer_known(note_rv, merged.get("note"))
        return merged, conflicts

    # 術語批合併單詞輸出預估（token 計數，M3）：單詞 rich 條目（source/target/
    # reading/type/type_secondary/note + conflicts）輸出下限量；N 詞 → N × 下限量
    # + 安全餘量，llm.max_tokens 帳面為上限——位元組級放大防截斷（LLM 輸出保護）。
    _TERM_BATCH_TOKENS_PER_ITEM = 512
    _TERM_BATCH_TOKENS_MARGIN = 1024

    def vote_merge_term_batch(
        self,
        items: list[dict[str, Any]],
        book_brief: str = "",
        fallback_out: list | None = None,
    ) -> list[tuple[dict[str, Any] | None, list[dict[str, Any]]]]:
        """M3：多章术语批合并（2026-10-22 LLM 重复请求修复）。

        输入 ``items``：每项含 ``source`` / ``sampling_entry`` / ``term_evidence`` /
        ``aliases``。单次 LLM 请求合并 10-20 词；输出 ``{"terms": [...]}`` 数组序 =
        输入序。返回依输入序的 ``(merged | None, conflicts)``：

        - ``merged=None`` 表示该词缺项/坏 JSON/source 不符 → 调用方走既有
          ``vote_merge_term`` 单词路径回退（不连坐，重试语义）。
        - 整批 JSON 错形（非 ``{"terms":[...]}`` 形状）→ 全项 ``merged=None``。
        - max_tokens 依批放大：``N × _TERM_BATCH_TOKENS_PER_ITEM + 余量``，
          ``llm.max_tokens``（帐面，默认 100k）为上限；永不落到长度型丢弃。
        """
        n = len(items)
        if n == 0:
            return []

        # ── 逐词确定性计票/裁决（纯 Python，零 LLM）─────────────────────
        pre: list[dict[str, Any]] = []
        blocks: list[str] = []
        for i, item in enumerate(items):
            source = str(item.get("source", ""))
            raw_base = item.get("sampling_entry")
            base = dict(raw_base) if isinstance(raw_base, dict) else {}
            evidence = item.get("term_evidence") or []
            aliases = item.get("aliases") or []
            counts = _count_votes(evidence)
            resolved, unresolved, reasons = _resolve_votes(base, evidence, _TERM_IDENTITY_FIELDS)
            conflicts = _identity_conflicts(source, resolved, reasons, counts)
            pre.append(
                {
                    "source": source,
                    "base": base,
                    "evidence": evidence,
                    "aliases": aliases,
                    "counts": counts,
                    "resolved": resolved,
                    "unresolved": unresolved,
                    "reasons": reasons,
                    "conflicts": conflicts,
                    "resolved_nested": _reconstruct_nested(resolved),
                }
            )
            blocks.append(
                f"【术语 canonical {i + 1}】{source}\n"
                f"【canonical aliases】{'、'.join(aliases) if aliases else '（无）'}\n"
                f"【抽样术语条目】{json.dumps(base, ensure_ascii=False, indent=2) if base else '（无）'}\n"
                f"【该术语各章证据】{json.dumps(evidence, ensure_ascii=False, indent=2)}\n"
                f"【各字段计票（per-key-per-value）】{json.dumps(counts, ensure_ascii=False, indent=2) if counts else '（无）'}\n"
                f"【确定性裁决结果】{json.dumps(resolved, ensure_ascii=False, indent=2) if resolved else '（无）'}\n"
                f"【待自由裁决字段】{'、'.join(unresolved) if unresolved else '（无）'}\n"
            )

        index_map = ", ".join(
            f"{i}={str(item.get('source', ''))}" for i, item in enumerate(items)
        )
        system = prompts.render("vote_merge_term_batch_system", src=self.src, tgt=self.tgt)
        system = self._with_regional_system(system)
        user = prompts.render(
            "vote_merge_term_batch_user",
            src=self.src,
            tgt=self.tgt,
            book_brief=book_brief or "（无）",
            term_blocks="\n".join(blocks),
            index_map=f"【术语 index 对照（输出顺序 = 输入顺序，缺项走回退）】\n{index_map}",
        )

        # max_tokens 依批放大（LLM 输出保护：N 词 × 单词输出下限 + 余量；
        # llm.max_tokens 帐面为上限——防未来调参把批输出截断）。
        ledger = self.config.llm.max_tokens
        calculated = n * self._TERM_BATCH_TOKENS_PER_ITEM + self._TERM_BATCH_TOKENS_MARGIN
        max_tokens = min(calculated, ledger) if ledger else calculated
        data = self._ask_json(
            system, user, tier="cheap", default=None, max_tokens=max_tokens
        )

        # ── 解析：count assert + 逐项 salvage（不连坐）──────────────────
        terms: list[Any] = []
        if isinstance(data, dict) and isinstance(data.get("terms"), list):
            terms = data["terms"]
        elif isinstance(data, list):
            terms = data
        elif n == 1 and _is_single_root_object(data):
            # N=1 时单根对象（无 "terms" 壳）= 单词路徑的正常形狀，接受為單項。
            terms = [data]
        # 整批 JSON 錯形（data 為 None / 未知形狀）→ terms 保持空 → 全項回退。
        # count assert：len(terms) > n 時多餘項忽略（僅取前 n 項）。

        results: list[tuple[dict[str, Any] | None, list[dict[str, Any]]]] = []
        for i, p in enumerate(pre):
            conflicts = p["conflicts"]
            raw_item = terms[i] if i < len(terms) else None
            if not isinstance(raw_item, dict) or not raw_item:
                # 缺項 / 空物件（資料感不足）→ 該詞局部 salvage，不連坐其他詞。
                if fallback_out is not None and p["source"]:
                    fallback_out.append(p["source"])
                results.append((None, conflicts))
                continue

            # 逐詞 source 驗證門：LLM 回傳的 source（若非空）必須命中該詞簇內已知名
            # （canonical / aliases / base.source / 證據字面，複用既有白名單閘語意，
            # 不新增長度閘）；命中非 canonical 已知名 → 強制正名回 requested。
            llm_source = raw_item.get("source")
            if isinstance(llm_source, str) and bool(llm_source):
                known_names = _known_source_names(
                    p["source"], p["aliases"], p["base"], p["evidence"]
                )
                if not any(_source_matches(llm_source, kn) for kn in known_names):
                    if fallback_out is not None:
                        fallback_out.append(p["source"])
                    results.append((None, conflicts))
                    continue
                if not _source_matches(llm_source, p["source"]):
                    raw_item = {**raw_item, "source": p["source"]}

            merged = {k: _clean_field(raw_item.get(k)) for k in _TERM_FIELDS}
            # 源文本字面 form 優先（同單詞路徑 _source_form_on_accept）。
            merged["source"] = _source_form_on_accept(p["source"], p["base"], p["evidence"])
            merged["aliases"] = list(p["aliases"])
            for k in _TERM_IDENTITY_FIELDS:
                rv = p["resolved_nested"].get(k)
                if rv is not None and k not in p["unresolved"]:
                    merged[k] = _prefer_known(merged.get(k), rv)
            note_rv = p["resolved_nested"].get("note")
            if note_rv is not None:
                merged["note"] = _prefer_known(note_rv, merged.get("note"))
            results.append((merged, conflicts))
        return results

    def vote_merge_style(
        self,
        chapter_values: dict[str, list[str]],
        sampling: dict[str, Any],
        book_brief: str = "",
    ) -> dict[str, Any]:
        """书级风格 MAJOR VOTING 归并（strong tier，终局 1 次）。

        以逐章 6 绝对风格键（每章每键值）为证据、抽样 6 键为 tie-break 权威，
        产出书级 6 风格键 + style_guide（string 3-6 条）+ style_conflicts
        （固定 schema 列表）。失败/无证据回退抽样（零中断）。
        """
        # 无逐章证据 → 直接回退抽样（零 LLM 调用）。
        if not chapter_values:
            return {
                **{k: _clean_field(sampling.get(k, "")) for k in _STYLE_KEYS},
                "style_guide": "",
                "style_conflicts": [],
            }
        system = prompts.render("vote_style_system", src=self.src, tgt=self.tgt)
        user = prompts.render(
            "vote_style_user",
            src=self.src,
            tgt=self.tgt,
            sampling=json.dumps(sampling, ensure_ascii=False, indent=2) if sampling else "（无）",
            book_brief=book_brief or "（无）",
            chapter_values=json.dumps(chapter_values, ensure_ascii=False, indent=2),
        )
        data = self._ask_json(system, user, tier="cheap", default=None)
        # 失败（异常/非 dict）→ 回退抽样 6 键 + 空 style_guide / conflicts（零中断）。
        if not isinstance(data, dict) or not data:
            return {
                **{k: _clean_field(sampling.get(k, "")) for k in _STYLE_KEYS},
                "style_guide": "",
                "style_conflicts": [],
            }
        result = {k: _clean_field(data.get(k, "")) for k in _STYLE_KEYS}
        result["style_guide"] = _clean_field(data.get("style_guide", ""))
        conflicts = data.get("conflicts")
        result["style_conflicts"] = conflicts if isinstance(conflicts, list) else []
        return result

    def rich_bible_brief(self, analysis: dict[str, Any], *, include_note: bool = True) -> str:
        """把 merged rich 角色圣经渲染成给译者的 side-info（age/sexual cues/illustrate_reference/note）。

        仅当 analysis 含 rich 角色时返回非空串；每个角色一段，含完整 rich 字段
        （「不明」/空值跳过）。供翻译 prompt 注入，作为角色一致性 side-info。
        ``include_note=False`` 時省略 note 欄（translator 批級說話人 rich 用，
        note 去重契約：只在命中段 lock speaker 行保留一次）。
        """
        chars = self.dict_items(analysis.get("characters"))
        return render_character_rich_brief(chars, include_note=include_note)

    def world_brief(self, analysis: dict[str, Any]) -> str:
        """世界設定簡報（book scope，一至三句）：分級／類型／全書概覽。

        與 `style_brief` 分開的理由：style_brief 是**譯者語氣契約**（六個既有呼叫點
        byte-identical 不可動）；world_brief 只服務需要「世界規範」的階段——
        章節摘要的規範落差子欄位、編者註記的規範推導。缺資料回空字串。
        """
        if not isinstance(analysis, dict):
            return ""
        parts: list[str] = []
        if analysis.get("content_rating"):
            parts.append(f"分級：{analysis['content_rating']}")
        if analysis.get("genre"):
            parts.append(f"類型：{analysis['genre']}")
        setting = analysis.get("world_setting")
        if isinstance(setting, str) and setting.strip():
            # 首選：book-level 顯式抽取的世界規範與男凝賣點（10-31）。
            parts.append(f"世界規範與賣點：{setting.strip()}")
        for key, label in (
            ("r18_acts", "R-18 行為清單"),
            ("r18_scenes", "R-18 場景清單"),
            ("r18_dirty_talk", "淫語與稱呼語域"),
        ):
            value = analysis.get(key)
            if isinstance(value, str) and value.strip():
                parts.append(f"{label}：{value.strip()}")
        synopsis = analysis.get("book_synopsis")
        if isinstance(synopsis, str) and synopsis.strip():
            parts.append(f"全書概覽：{synopsis.strip()}")
        return "；".join(parts)

    def style_brief(self, analysis: dict[str, Any], *, include_note: bool = True) -> str:
        """把分析结果浓缩成给译者注入的风格/角色简报。

        ``include_note=False`` 時角色行走身份短行模式：只留 ``target(source)``，
        省略 gender 與 note（translator 章級 style 渲染用，R3 去重契約；
        gender 由當批說話人的 rich 區注入）。預設 True 保持既有 6 處調用點
        byte-identical。
        """
        lines = []
        if analysis.get("genre"):
            lines.append(f"体裁：{analysis['genre']}")
        # 内容分级（旧 analysis.json 缺字段时自动跳过，向后兼容）
        if analysis.get("content_rating"):
            lines.append(f"內容分級：{analysis['content_rating']}")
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
        # 派生語域指令（08-26-glossary-write-gate）：由 tone/genre 推導一句可執行
        # 指令，供下游 translator/extractor prompt 直接消費；無法推導則不加行
        # （向後相容）。
        register_cmd = _derive_register_command(analysis)
        if register_cmd:
            lines.append(register_cmd)
        chars = self.dict_items(analysis.get("characters"))
        if chars:
            lines.append("角色：")
            for c in chars:
                # include_note=False 時走身份短行模式：target(source)，無 gender 無 note（R3）。
                g = f"，{c.get('gender')}" if (include_note and c.get("gender")) else ""
                note = f"，{c.get('note')}" if (include_note and c.get("note")) else ""
                lines.append(
                    f"  - {c.get('target', c.get('source', ''))}({c.get('source', '')}{g}{note})"
                )
        return "\n".join(lines)
