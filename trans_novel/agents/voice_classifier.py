"""確定性逐書日語語氣說話人建議器（非 LLM、非統計、零寫入）。

從人工確認（``meta.status == "confirmed"`` 且 ``meta.speaker`` 非空）的
日語對話，抽取「角色語／性別編碼語氣」線索（一人稱、句末語尾、禮貌體、
稱呼、特徵開頭、口頭禪），建出**逐書**的 ``cue → set[speaker]`` 映射；
 再用標準庫 ``re`` 對未標註的對話候選段做確定性匹配，產出**臨時**建議
（``suggested`` / ``ambiguous`` / ``weak`` / ``none``）。

 弱提示（``weak``，2026-09-25 主上定案 option A）：當零 decisive cue 命中、
 僅 supporting cue 命中且其 unique-max 指向唯一 roster 說話人時回傳 ``weak``；
 它僅作顯示層弱提示（explicitly marked unreliable），走同一人工 apply 路徑，
 從不寫 state。decisive 命中時維持 ``suggested`` 語義不變（decisive 主導）。

契約（design.md）：
- 唯一實作 SSOT 是人工確認對話；``analysis.json`` 僅 brainstorming 參考，
  運行時分類器**不讀** ``analysis.json`` / ``target`` / ``source_annotated`` /
  HanLP sidecar。
- 只從**整段直引**（``「...」``）授權 cue→speaker 規則；混合/敘述段命中
  只作非授權觀察。
- 一人稱保留原字形（``あたし`` 與 ``アタシ`` 不可 kana-fold）。
- 句末助詞須在**話語末位**（引號閉合前）才作候選；``わ`` 須排除 ``だわ``。
- 多說話人共用的 cue 只作 supporting；建議需一個 anchor（decisive）cue 加
  一個獨立 cue，或多個確認錨點。
- 建議是臨時投影，永不寫 ``meta.speaker/conf/status`` 或事件；人工選擇仍走
  既有 ``speaker-batch`` 寫入路徑。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from ..ingest.models import Chapter
from .apriori import (
    SequenceTransaction,
    Transaction,
    mine_frequent_sequences,
    mine_frequent_singletons,
    prune_subsumed_strings,
)

__all__ = [
    "MISC_SPEAKER",
    "Cue",
    "Suggestion",
    "normalize_text",
    "build_voice_rules",
    "suggest_speakers",
    "is_direct_quote",
    "is_dialogue_candidate",
    "quote_spans",
    "span_hits",
    "ordered_pairs",
    "build_ordered_pair_rules",
    "rules_to_regex_dump",
    "_expand_punct",
]

# 雜角虛擬說話人（09-26-misc-speaker-dropdown）：前端常駐下拉選項，後端 assign/confirm 放行特例。
# 分類器（本層）永不產出 MISC 建議（prd：MISC 僅手動指派）。
MISC_SPEAKER = "MISC"

# ── PUCT 標點字面單一來源（R6）────────────────────────────────────────────
# 唯一裸字面：所有標點常數由此組合，禁手寫重複。
_PUCT_TERM_CORE = "。．！？!?"

# 句末容忍尾巴（標點/省略/波線 + 引號閉合）：已確認直引實有「だぞ〜」「ねえ……」
# 被 immediate「cue」」看不見（research/quote-span-ordered-inline.md 追補前 §句末可見性；
# 例 ch3:263「だぞ〜」/ ch2:146「ねえ……」）。TAIL 允許空，既有命中不變。
_SPAN_TAIL = f"(?:(?:[{_PUCT_TERM_CORE}]|\\.{{3}}|[~〜～])*)」"

# 強終止符（R1）：句內分句邊界。``INLINE_CONT``（、，,﹑·）與
# ``WEAK_TERM``（…‥〜～～ー―─）不分句（R2：首版只禁不斷言權重）。
_STRONG_TERM = f"[{_PUCT_TERM_CORE}♪♡☆]"

# dump 收斂類（view-only，matcher 不讀回）：``$`` 佔位模板為單一字面，
# dump 輸出用佔位形（R7），``_DUMP_COLLAPSE`` 是其展開形（roundtrip 等價錨點）。
_DUMP_COLLAPSE_PH = "[^$PUCT_TERM」』]"


def _expand_punct(pattern: str) -> str:
    """展開標點佔位（``$SPAN_TAIL`` / ``$PUCT_TERM`` / ``$STRONG_TERM``）為實際常數。

    按佔位長度降序 replace，單一 choke point；用於 ``Cue.__post_init__`` 與
    ``_CUE_PATTERNS`` 構建。``rules_to_regex_dump`` 輸出 ``$`` 形不展開（R7）。
    """
    # 長度降序：$STRONG_TERM(13) > $PUCT_TERM(11) > $SPAN_TAIL(10)
    for token, value in [
        ("$STRONG_TERM", _STRONG_TERM),
        ("$PUCT_TERM", _PUCT_TERM_CORE),
        ("$SPAN_TAIL", _SPAN_TAIL),
    ]:
        pattern = pattern.replace(token, value)
    return pattern


# 展開形（由佔位模板單一來源導出，非第二裸字面）
_DUMP_COLLAPSE = _expand_punct(_DUMP_COLLAPSE_PH)


# ── 線索文法（generic 抽取文法；speaker 綁定逐書）──────────────────────
# (cue 字串, 正則, 家族, 預設角色)
# 一人稱 / 開頭 = decisive（單人稱字形是主要鑑別符）；
# 句末語尾 / 禮貌 / 稱呼 = supporting（跨人碰撞，單獨不授權）。
_CUE_FAMILIES: list[tuple[str, str, str, str]] = [
    # 一人稱（保留原字形，decisive anchor）
    ("俺", r"俺", "self", "decisive"),
    ("僕", r"僕", "self", "decisive"),
    ("私", r"私", "self", "decisive"),
    ("わたし", r"わたし", "self", "decisive"),
    ("あたし", r"あたし", "self", "decisive"),
    ("アタシ", r"アタシ", "self", "decisive"),
    # 特徵開頭（decisive anchor）。
    # pattern 以 NFKC 正規化空間書寫：……（U+2026）經 NFKC 變 ASCII「...」，
    # 故 ん…… 的 pattern 須寫 ん\.\.\.，否則 cue 永不命中（見
    # test_cue_patterns_match_normalized 自一致守衛）。
    ("ん……", r"(?:^|「)ん\.\.\.", "opening", "decisive"),
    ("えへへ", r"(?:^|「)えへへ", "opening", "decisive"),
    # 句末語尾（話語末位 = 引號閉合前，容忍標點/省略/波線尾巴；supporting）
    ("だぞ", r"だぞ$SPAN_TAIL", "final", "supporting"),
    ("だぜ", r"だぜ$SPAN_TAIL", "final", "supporting"),
    ("だろ", r"だろ$SPAN_TAIL", "final", "supporting"),
    ("ぞ", r"(?<!だ)ぞ$SPAN_TAIL", "final", "supporting"),
    ("ぜ", r"(?<!だ)ぜ$SPAN_TAIL", "final", "supporting"),
    ("じゃねえ", r"じゃねえ$SPAN_TAIL", "final", "supporting"),
    # ねえ 排除 じゃ 前綴：じゃねえ 已涵蓋同一語末位置，同一位置只投一票
    #（だぜ/だぞ/だわ 對 ぜ/ぞ/わ 的重疊同理由個別 lookbehind 排除）。
    ("ねえ", r"(?<!じゃ)ねえ$SPAN_TAIL", "final", "supporting"),
    ("かしら", r"かしら$SPAN_TAIL", "final", "supporting"),
    ("のよ", r"のよ$SPAN_TAIL", "final", "supporting"),
    ("わよ", r"わよ$SPAN_TAIL", "final", "supporting"),
    ("だわ", r"だわ$SPAN_TAIL", "final", "supporting"),
    ("わ", r"(?<!だ)わ$SPAN_TAIL", "final", "supporting"),
    # 禮貌體（supporting）
    ("です", r"です", "politeness", "supporting"),
    ("ます", r"ます", "politeness", "supporting"),
    ("でございます", r"でございます", "politeness", "supporting"),
    # 稱呼（指向聽者，非說話人姓名；supporting）
    ("お前", r"お前", "address", "supporting"),
    ("きみ", r"きみ", "address", "supporting"),
    ("くん", r"くん", "address", "supporting"),
]

# 口頭禪（habitual phrase）抽取的確定性常數（design.md：小確定性常數 + 邊界測試）
_HABITUAL_MIN_LEN = 5
_HABITUAL_MAX_LEN = 8
_HABITUAL_MIN_RECUR = 2
_HABITUAL_MAX_PER_SPEAKER = 12

# 有序 2-item conjunction 候選（09-25-apriori-coverage 首 proof）。
# (顯示字串, 本體正則, 位置角色)：opening 錨 span 起始、ending 錨 span 結尾
#（含 _SPAN_TAIL）、inner 為 span 內字面。顯示字串即 matched_cues 可讀形式；
# 與通用文法 cue 同名時（如 あたし）語義一致，可直接並入 pair key。
# ordinary yōon（きゃ/キャ）為 deliberate control，只出現在探針，不進此表。
_ORDERED_CANDIDATES: list[tuple[str, str, str]] = [
    ("ん……", r"ん\.\.\.", "opening"),
    ("えへへ", r"えへへ", "opening"),
    ("はあ", r"はあ", "opening"),
    ("あたし", r"あたし", "inner"),
    ("アタシ", r"アタシ", "inner"),
    ("俺", r"俺", "inner"),
    ("だろう", r"だろう", "ending"),
    ("だよ", r"だよ", "ending"),
    ("よね", r"よね", "ending"),
    ("だな", r"だな", "ending"),
    ("かな", r"かな", "ending"),
    ("だろ", r"だろ", "ending"),
    ("ねえ", r"(?<!じゃ)ねえ", "ending"),
    ("っ", r"っ", "ending"),
    ("ッ", r"ッ", "ending"),
]

# 有序 pair 授權門檻（experimental constant，非批准契約）：同一 speaker 的
# distinct confirmed span anchors 至少此數（09-25-apriori-coverage Q1 待產品拍板）。
_PAIR_MIN_DISTINCT_QUOTES = 2


@dataclass
class Cue:
    """單條線索：正則 + 家族 + 角色。"""

    text: str
    pattern: str
    family: str
    role: str
    regex: re.Pattern = field(init=False)

    def __post_init__(self) -> None:
        self.regex = re.compile(_expand_punct(self.pattern))


@dataclass
class Suggestion:
    """一個未標註對話段的臨時說話人建議（不寫入 state）。"""

    chapter_index: int
    segment_index: int
    speaker: str | None
    status: str  # "suggested" | "ambiguous" | "weak" | "none"
    matched_cues: list[str]
    anchors: list[str]
    # suggested 時 = 落選的其他候選說話人（excluded alternatives）；
    # ambiguous 時 = 平手說話人（colliding）；none 時 = 空。
    colliding: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "chapter": self.chapter_index,
            "segment": self.segment_index,
            "speaker": self.speaker,
            "status": self.status,
            "matched_cues": self.matched_cues,
            "anchors": self.anchors,
            "colliding": self.colliding,
        }


def normalize_text(text: str) -> str:
    """NFKC 正規化（保留一人稱字形，不做 kana-fold）。"""
    return unicodedata.normalize("NFKC", text or "")


def is_direct_quote(source: str) -> bool:
    """判定段是否為整段直引（``「...」``）。

    只有整段直引授權 cue→speaker 規則；混合/敘述段命中僅作非授權觀察。
    巢狀引號（內層 『』）**不**授權：內層是被轉述的他人語氣，不屬於段標籤
    說話人（design「mixed/nested 不授權」）；多組引號（``「…」「…」``）整段
    共用同一確認標籤，仍授權。
    """
    s = (source or "").strip()
    if not re.fullmatch(r"「.*」", s, re.DOTALL):
        return False
    inner = s[1:-1]
    return "『" not in inner and "』" not in inner


def is_dialogue_candidate(source: str) -> bool:
    """判定段是否為對話候選（含引號或行首破折號）。"""
    s = source or ""
    if "「" in s or "」" in s or "『" in s or "』" in s:
        return True
    return bool(re.match(r"^\s*(?:\u2500{2,}|\u2015{2,})", s))


# 通用文法正則索引（口頭禪用 re.escape 兜底）；佔位經 _expand_punct 展開
_CUE_PATTERNS: dict[str, str] = {
    text: _expand_punct(pat) for text, pat, _fam, _role in _CUE_FAMILIES
}


def _cue_set() -> list[Cue]:
    return [Cue(text, pat, fam, role) for text, pat, fam, role in _CUE_FAMILIES]


def _confirmed_direct_quotes(chapters: list[Chapter]) -> list[tuple[int, int, str, str]]:
    """收集 (chapter_index, segment_index, speaker, source) 的人工確認整段直引。

    只取 ``meta.status == "confirmed"`` 且 ``meta.speaker`` 非空且為整段直引的段。
    """
    out: list[tuple[int, int, str, str]] = []
    for ch in chapters:
        for seg in ch.segments:
            meta = seg.meta or {}
            if meta.get("status") != "confirmed":
                continue
            speaker = meta.get("speaker")
            if not isinstance(speaker, str) or not speaker.strip():
                continue
            if not is_direct_quote(seg.source):
                continue
            out.append((ch.index, seg.index, speaker.strip(), seg.source))
    return out


def _habitual_ngrams(norm: str) -> set[str]:
    """日語適配器：NFKC 文本的候選 n-gram 集合（段內去重，occurrence 不計數）。

    長度 ``[_HABITUAL_MIN_LEN, _HABITUAL_MAX_LEN]`` 滑窗；回傳集合——同一段
    重複 68 次只貢獻一個元素（support 在 core 按 distinct anchor 計）。
    """
    out: set[str] = set()
    for n in range(_HABITUAL_MIN_LEN, _HABITUAL_MAX_LEN + 1):
        for i in range(len(norm) - n + 1):
            out.add(norm[i : i + n])
    return out


def _extract_habitual_phrases(
    quotes_by_speaker: dict[str, list[str]],
) -> list[tuple[str, str, list[str]]]:
    """從各說話人的確認直引中抽取口頭禪（distinct 段支持度＋閉項集去冗）。

    回傳 ``(phrase, speaker, anchors)`` 清單：同一段內重複只計一段
    （distinct ``ch:seg`` 比例，禁 occurrence 計數）；在同一說話人
    ≥ ``_HABITUAL_MIN_RECUR`` 個 distinct 段出現、且未出現在其他說話人直引中
    （逐書隔離）；被同支持度超集包含的子串不輸出（閉項集去冗，core 通用邏輯）；
    每說話人至多 ``_HABITUAL_MAX_PER_SPEAKER`` 條（按 distinct 支持度降序，
    再按字串排序，確定性）。
    """

    def _quote_anchors(quotes: list[str]) -> list[set[str]]:
        return [_habitual_ngrams(normalize_text(q)) for q in quotes]

    ngram_sets = {sp: _quote_anchors(quotes) for sp, quotes in quotes_by_speaker.items()}
    # 他說話人 n-gram 聯集（逐書隔離：專屬才保留）
    others_union: dict[str, set[str]] = {}
    for speaker, sets in ngram_sets.items():
        union: set[str] = set()
        for other, osets in ngram_sets.items():
            if other != speaker:
                for s in osets:
                    union.update(s)
        others_union[speaker] = union

    results: list[tuple[str, str, list[str]]] = []
    for speaker, sets in ngram_sets.items():
        # 每段一個 transaction（items 已段內去重）；anchor 用段序號占位，
        # 同一 speaker 內 distinct 計數等價於 distinct ch:seg。
        transactions = [
            Transaction(items=frozenset(s), anchor=f"{speaker}#{idx}")
            for idx, s in enumerate(sets)
        ]
        frequent = mine_frequent_singletons(transactions, _HABITUAL_MIN_RECUR)
        exclusive = {
            g: anchors
            for g, anchors in frequent.items()
            if g not in others_union[speaker]
        }
        closed = prune_subsumed_strings(exclusive)
        ranked = sorted(closed.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        for g, _anchors in ranked[:_HABITUAL_MAX_PER_SPEAKER]:
            results.append((g, speaker, []))
    return results


def build_voice_rules(
    chapters: list[Chapter], roster: list[dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    """從人工確認直引建出逐書 ``cue → {speakers, role, anchors}`` 映射。

    - 通用文法（一人稱/語尾/禮貌/稱呼/開頭/口頭禪）掃描各章確認直引。
    - 一個 cue 只被一個說話人使用 → ``role="decisive"``；被多個使用 → ``"supporting"``。
    - 口頭禪（專屬且重複）以 ``role="decisive"`` 加入（單人稱字形/口頭禪是主要鑑別符）。
    - 回傳字典：``cue_text → {"speakers": set[str], "role": str, "anchors": [str]}``。
    """
    quotes = _confirmed_direct_quotes(chapters)
    # 只保留 roster 內說話人的確認直引（canonical 綁定；roster 為空時全量）
    # MISC 永遠排除（09-26-misc-speaker-dropdown：MISC 僅手動指派，分類器不產出）
    quotes = [q for q in quotes if q[2] != MISC_SPEAKER]
    roster_sources = _roster_sources(roster)
    if roster_sources:
        quotes = [q for q in quotes if q[2] in roster_sources]
    # 各說話人的確認直引（供口頭禪抽取）
    quotes_by_speaker: dict[str, list[str]] = {}
    for _ci, _si, speaker, source in quotes:
        quotes_by_speaker.setdefault(speaker, []).append(source)

    rules: dict[str, dict[str, Any]] = {}
    for cue in _cue_set():
        speakers: set[str] = set()
        anchors: list[str] = []
        for ci, si, speaker, source in quotes:
            if cue.regex.search(normalize_text(source)):
                speakers.add(speaker)
                anchors.append(f"ch{ci}:{si}")
        if not speakers:
            continue
        role = "decisive" if len(speakers) == 1 else "supporting"
        rules[cue.text] = {
            "speakers": speakers,
            "role": role,
            "anchors": anchors,
        }

    # 口頭禪（專屬 + 重複，distinct 段支持＋閉項集去冗）→ decisive cue
    for phrase, speaker, _ in _extract_habitual_phrases(quotes_by_speaker):
        if phrase in rules:
            # 撞通用文法 cue 名（如 でございます）：通用文法錨點較全（全部確認
            # 命中），保留既有規則，不覆寫。
            continue
        # 錨點 = 全部實際包含該短語的確認直引（完整 provenance，distinct 段；
        # R2：閉項集輸出附完整支持段錨點，不只首段）。
        anchors = [
            f"ch{ci}:{si}"
            for ci, si, sp, src in quotes
            if sp == speaker and phrase in normalize_text(src)
        ]
        rules[phrase] = {
            "speakers": {speaker},
            "role": "decisive",
            "anchors": sorted(set(anchors)),
        }
    return rules


def _collect_cue_hits(source: str, rules: dict[str, dict[str, Any]]) -> list[str]:
    """對單段 source 跑全部 cue 正則，回傳命中的 cue 文字清單。"""
    norm = normalize_text(source)
    hits: list[str] = []
    for cue_text, rule in rules.items():
        # 重編譯正則（規則字典只存文字，不存編譯結果，保持可序列化）
        pattern = _CUE_PATTERNS.get(cue_text)
        if pattern is not None:
            if re.search(pattern, norm):
                hits.append(cue_text)
        elif re.search(re.escape(cue_text), norm):
            hits.append(cue_text)
    return hits


def quote_spans(norm: str) -> list[tuple[str, int, int, str]]:
    """抽取 NFKC 文本中的引號 spans，回傳 ``(括號類, 起, 訖, 文本)`` 清單。

    外層「」與內層『』分別非貪婪抽取；敘述文字不進 span。调用端須自行處理
    嵌套轉述歸屬（本模組授權集沿用 ``is_direct_quote`` 整段判定）。
    """
    out: list[tuple[str, int, int, str]] = []
    for m in re.finditer(r"「.*?」", norm, re.DOTALL):
        out.append(("「」", m.start(), m.end(), m.group(0)))
    for m in re.finditer(r"『.*?』", norm, re.DOTALL):
        out.append(("『』", m.start(), m.end(), m.group(0)))
    return out


def span_hits(norm: str) -> list[tuple[str, int, int, int]]:
    """各有序候選在各 quote-span 內的命中，回傳 ``(顯示字串, span 序, 句序, 偏移)``。

    opening 只看 span 去括號後前綴（句序 0、偏移 0）；ending 要求 span 結尾
    （含 ``_SPAN_TAIL``，句序 = 最後句、偏移 = span 長）；inner 為 span 內字面。
    按 ``_STRONG_TERM`` 切句，命中附句序。``『』`` span 跳過（R5 零授權）。
    """
    hits: list[tuple[str, int, int, int]] = []
    for si, (br, _s, _e, span) in enumerate(quote_spans(norm)):
        if br == "『』":
            continue
        inner = span.lstrip("「『").rstrip("」』")
        # 按 STRONG_TERM 切句，記錄每句在 span 內的起始偏移
        sentences: list[tuple[str, int]] = []
        start = 0
        for m in re.finditer(_STRONG_TERM, inner):
            sentences.append((inner[start:m.start()], 1 + start))
            start = m.end()
        sentences.append((inner[start:], 1 + start))
        for display, body, kind in _ORDERED_CANDIDATES:
            if kind == "opening":
                if re.match(body, inner):
                    hits.append((display, si, 0, 0))
            elif kind == "ending":
                for sent_idx, (sent, _off) in enumerate(sentences):
                    if re.search(body + _SPAN_TAIL, sent + "」"):
                        hits.append((display, si, sent_idx, len(span)))
            else:
                for sent_idx, (sent, sent_off) in enumerate(sentences):
                    for m in re.finditer(body, sent):
                        hits.append((display, si, sent_idx, sent_off + m.start()))
    seen: set[tuple[str, int, int, int]] = set()
    uniq: list[tuple[str, int, int, int]] = []
    for h in sorted(hits):
        if h not in seen:
            seen.add(h)
            uniq.append(h)
    return uniq


def ordered_pairs(hits: list[tuple[str, int, int, int]]) -> list[tuple[str, str]]:
    """同 span 且同句內按 ``(span 序, 句序, 偏移)`` 排序後的有序 2-item ``(a before b)``。

    跨 span 或跨句（``STRONG_TERM`` 分句）的候選對一律不配對（R2：同 span 同句
    允許，跨 span / 跨 STRONG_TERM 禁止）。``(a, b)`` 與 ``(b, a)`` 為不同 key
    （日語開頭/句末位置本身攜信息）；同名連續重複去重。空 hit 集的任何非空 AND 仍為空。
    """
    by_span_sent: dict[tuple[int, int], list[tuple[str, int, int, int]]] = {}
    for h in hits:
        key = (h[1], h[2])
        by_span_sent.setdefault(key, []).append(h)
    pairs: list[tuple[str, str]] = []
    for _key, group in by_span_sent.items():
        seq = [n for n, _s, _sent, _o in sorted(group, key=lambda h: h[3])]
        for i in range(len(seq)):
            for j in range(i + 1, len(seq)):
                if seq[i] == seq[j]:
                    continue
                pairs.append((seq[i], seq[j]))
    seen: set[tuple[str, str]] = set()
    out: list[tuple[str, str]] = []
    for p in pairs:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def _sequence_transactions(
    chapters: list[Chapter],
) -> list[SequenceTransaction]:
    """日語適配器→core：每組同 span 同句的有序 cue 序列為一條 transaction。

    邊界保留（跨 span／跨 STRONG_TERM 不配對）；anchor 回壓為 ``ch:seg``，
    support 在 core 按 distinct anchor 計；``speaker`` 隨行供唯一性判定。
    """
    transactions: list[SequenceTransaction] = []
    for ci, si, speaker, source in (
        q for q in _confirmed_direct_quotes(chapters) if q[2] != MISC_SPEAKER
    ):
        hits = span_hits(normalize_text(source))
        by_group: dict[tuple[int, int], list[tuple[str, int, int, int]]] = {}
        for h in hits:
            by_group.setdefault((h[1], h[2]), []).append(h)
        anchor = f"ch{ci}:{si}"
        for group in by_group.values():
            seq = tuple(n for n, _s, _sent, _o in sorted(group, key=lambda h: h[3]))
            # 同名連續重複去重（沿用 ordered_pairs 語義）
            dedup: list[str] = []
            for token in seq:
                if not dedup or dedup[-1] != token:
                    dedup.append(token)
            if len(dedup) >= 2:
                transactions.append(
                    SequenceTransaction(
                        sequence=tuple(dedup),
                        anchor=anchor,
                        speaker=speaker,
                    )
                )
    return transactions


def build_ordered_pair_rules(
    chapters: list[Chapter],
) -> dict[tuple[str, str], dict[str, Any]]:
    """從人工確認直引建出全書有序 pair ``(a, b) → {speaker, anchors}``。

    內部已改序列規則挖掘（core ``mine_frequent_sequences``，同 span 同句
    transaction 邊界保留）：僅同一 boundary 序列內有序共現建 anchor（不用
    speaker-level 交集偽造）；先要求全部 observed speaker 唯一，再要求該
    speaker ``≥ _PAIR_MIN_DISTINCT_QUOTES`` 個 distinct anchors（experimental）。
    不套 roster 過濾（roster 只在 overlay 輸出層過濾，全域碰撞永不靜默刪除）。
    回傳形狀 freeze（2-item key；更長序列由 core 保留，不在此輸出）。
    """
    transactions = _sequence_transactions(chapters)
    # 全域 observed speaker（跨 anchor；碰撞即拒判，不靜默刪除）
    observed: dict[tuple[str, str], dict[str, set[str]]] = {}
    for tx in transactions:
        seq = tx.sequence
        for i in range(len(seq)):
            for j in range(i + 1, len(seq)):
                if seq[i] == seq[j]:
                    continue
                observed.setdefault((seq[i], seq[j]), {}).setdefault(
                    tx.speaker, set()
                ).add(tx.anchor)
    # core 序列頻繁項（distinct anchor 支持＋包含剪枝；此處取 len==2 投影）
    frequent = mine_frequent_sequences(transactions, _PAIR_MIN_DISTINCT_QUOTES)
    rules: dict[tuple[str, str], dict[str, Any]] = {}
    for pair, anchors in frequent.items():
        if len(pair) != 2:
            continue
        key = (pair[0], pair[1])
        per_sp = observed.get(key, {})
        if len(per_sp) != 1:
            continue
        speaker = next(iter(per_sp))
        if set(per_sp[speaker]) != set(anchors):
            # core 支持錨點與 observed 一致才授權（防子序列剪枝漂移）
            continue
        rules[key] = {"speaker": speaker, "anchors": sorted(anchors)}
    return rules


def _roster_sources(roster: list[dict[str, Any]]) -> set[str]:
    """從 roster 取合法說話人 source 集合（canonical 校驗用）。"""
    sources: set[str] = set()
    for c in roster or []:
        src = c.get("source")
        if isinstance(src, str) and src:
            sources.add(src)
    return sources


def _top_speakers(
    cue_texts: list[str],
    rules: dict[str, dict[str, Any]],
    roster_sources: set[str],
) -> tuple[list[str], dict[str, int]]:
    """對給定 cue 集合累計各說話人支持數（只算 roster 內說話人）。

    回傳 ``(top, scores)``：``top`` 是取得最高支持數的說話人清單（可能多個＝平手），
    ``scores`` 是完整計票。無命中（全被 roster 過濾）→ ``top`` 為空。
    """
    scores: dict[str, int] = {}
    for cue_text in cue_texts:
        for sp in rules[cue_text]["speakers"]:
            if sp == MISC_SPEAKER:
                continue
            if roster_sources and sp not in roster_sources:
                continue
            scores[sp] = scores.get(sp, 0) + 1
    if not scores:
        return [], scores
    max_score = max(scores.values())
    top = [sp for sp, s in scores.items() if s == max_score]
    return top, scores


def rules_to_regex_dump(
    rules: dict[str, dict[str, Any]],
    pair_rules: dict[tuple[str, str], dict[str, Any]],
) -> dict[str, Any]:
    """把已建規則投影為巢狀 inspection 視圖（view-only，R7）。

    回傳 ``{"speakers": {speaker: [regex…]}, "__punct__": {…}}``：
    - ``speakers``：decisive 單 cue（``_CUE_PATTERNS`` 已展開）＋有序 pair
      （``A[$PUCT_TERM」』]*?B`` 句內順序近似，``$`` 佔位不展開）。
    - ``__punct__``：``PUCT_TERM`` / ``SPAN_TAIL`` / ``STRONG_TERM`` 定義，
      供 dump 自含義；matcher 不讀回。
    鍵與 pattern 皆排序，同一輸入 bytes 級確定。
    """
    bodies = {display: body for display, body, _kind in _ORDERED_CANDIDATES}
    out: dict[str, set[str]] = {}
    for cue_text, rule in rules.items():
        if rule.get("role") != "decisive":
            continue
        pattern = _CUE_PATTERNS.get(cue_text)
        regex = pattern if pattern is not None else re.escape(cue_text)
        for speaker in rule.get("speakers", set()):
            out.setdefault(speaker, set()).add(regex)
    for (left, right), info in pair_rules.items():
        body_l = bodies.get(left, re.escape(left))
        body_r = bodies.get(right, re.escape(right))
        out.setdefault(info["speaker"], set()).add(f"{body_l}{_DUMP_COLLAPSE_PH}*?{body_r}")
    return {
        "speakers": {speaker: sorted(patterns) for speaker, patterns in sorted(out.items())},
        "__punct__": {
            "PUCT_TERM": _PUCT_TERM_CORE,
            "SPAN_TAIL": _SPAN_TAIL,
            "STRONG_TERM": _STRONG_TERM,
        },
    }


def _apply_pair_overlay(
    chapters: list[Chapter],
    roster: list[dict[str, Any]],
    rules: dict[str, dict[str, Any]],
    pair_rules: dict[tuple[str, str], dict[str, Any]],
    suggestions: list[Suggestion],
) -> list[Suggestion]:
    """Strict overlay：有序 pair 只晉升、永不覆寫既有 decisive（不合即 abstain）。

    對每個非 ``suggested`` 建議：取同段 quote-span 有序對，在 ``pair_rules``
    中找唯一 roster 內 speaker；若既有 decisive 證據為空或與之 concord →
    ``suggested``（附 pair components + pair anchors）；若 pair speaker 與既有
    decisive 衝突 → ``ambiguous``（abstain，不覆寫）；pair 無唯一解則維持原狀。
    """
    roster_sources = _roster_sources(roster)
    segmap = {(ch.index, seg.index): seg for ch in chapters for seg in ch.segments}
    for s in suggestions:
        if s.status == "suggested":
            continue
        seg = segmap.get((s.chapter_index, s.segment_index))
        if seg is None:
            continue
        seq_pairs = set(ordered_pairs(span_hits(normalize_text(seg.source))))
        cand = {
            info["speaker"]
            for pair, info in pair_rules.items()
            if pair in seq_pairs
            and info["speaker"] != MISC_SPEAKER
            and info["speaker"] in roster_sources
        }
        if len(cand) != 1:
            continue
        speaker = next(iter(cand))
        decisive = {
            sp
            for cue in _collect_cue_hits(seg.source, rules)
            if rules[cue].get("role") == "decisive"
            for sp in rules[cue]["speakers"]
        }
        if decisive and speaker not in decisive:
            s.status = "ambiguous"
            s.speaker = None
            s.colliding = sorted(cand)
            continue
        voted = sorted({c for pair in seq_pairs if pair in pair_rules for c in pair})
        anchors: list[str] = []
        for pair in seq_pairs:
            if pair in pair_rules:
                anchors.extend(pair_rules[pair].get("anchors", []))
        seen: set[str] = set()
        uniq: list[str] = []
        for a in anchors:
            if a not in seen:
                seen.add(a)
                uniq.append(a)
        s.matched_cues = voted
        s.anchors = uniq
        s.colliding = []
        s.status = "suggested"
        s.speaker = speaker
    return suggestions


def suggest_speakers(
    chapters: list[Chapter],
    roster: list[dict[str, Any]],
    rules: dict[str, dict[str, Any]],
    pair_rules: dict[tuple[str, str], dict[str, Any]] | None = None,
) -> list[Suggestion]:
    """對每章未標註的對話候選段產出臨時建議（不寫入 state）。

    對每個候選段：收集 cue 命中，按 **decisive / supporting** 分組：
    - 有任一 **decisive** cue 命中 → 對**全部**命中計票 → 唯一最高 → ``suggested``
      （附命中 cue + 確認錨點 + 落選候選）；頂部平手 → ``ambiguous``。
    - 零 decisive、僅 **supporting** cue 命中 → 對 supporting 命中計票 → 唯一最高
      → ``weak``（弱提示，explicitly unreliable）；平手 → ``ambiguous``。
    - 無命中 → ``none``。
    decisive 命中時主導（維持既有 ``suggested`` 語義不變）。

    ``pair_rules``（``build_ordered_pair_rules`` 產出，全書共用）給定時，
    对非 ``suggested`` 者跑 strict overlay（只晉升、衝突 abstain）；``None``
    時行為與舊版完全一致。
    """
    roster_sources = _roster_sources(roster)
    suggestions: list[Suggestion] = []
    for ch in chapters:
        for seg in ch.segments:
            if not is_dialogue_candidate(seg.source):
                continue
            if (seg.meta or {}).get("status") == "confirmed":
                continue
            hits = _collect_cue_hits(seg.source, rules)
            if not hits:
                suggestions.append(
                    Suggestion(
                        chapter_index=ch.index,
                        segment_index=seg.index,
                        speaker=None,
                        status="none",
                        matched_cues=[],
                        anchors=[],
                        colliding=[],
                    )
                )
                continue
            decisive_hits = [c for c in hits if rules[c].get("role") == "decisive"]
            supporting_hits = [c for c in hits if rules[c].get("role") == "supporting"]
            if decisive_hits:
                # decisive 主導：對全部命中計票
                top, scores = _top_speakers(hits, rules, roster_sources)
                if not top:
                    suggestions.append(
                        Suggestion(
                            chapter_index=ch.index,
                            segment_index=seg.index,
                            speaker=None,
                            status="none",
                            matched_cues=sorted(hits),
                            anchors=[],
                            colliding=[],
                        )
                    )
                    continue
                if len(top) == 1:
                    speaker = top[0]
                    status = "suggested"
                    colliding = sorted(sp for sp in scores if sp != speaker)
                else:
                    speaker = None
                    status = "ambiguous"
                    colliding = sorted(top)
            else:
                # 零 decisive：僅 supporting 命中 → weak / ambiguous
                top, scores = _top_speakers(supporting_hits, rules, roster_sources)
                if not top:
                    suggestions.append(
                        Suggestion(
                            chapter_index=ch.index,
                            segment_index=seg.index,
                            speaker=None,
                            status="none",
                            matched_cues=sorted(hits),
                            anchors=[],
                            colliding=[],
                        )
                    )
                    continue
                if len(top) == 1:
                    speaker = top[0]
                    status = "weak"
                    colliding = sorted(sp for sp in scores if sp != speaker)
                else:
                    speaker = None
                    status = "ambiguous"
                    colliding = sorted(top)
            anchors: list[str] = []
            for cue_text in hits:
                anchors.extend(rules[cue_text].get("anchors", []))
            # 去重保序
            seen: set[str] = set()
            uniq_anchors: list[str] = []
            for a in anchors:
                if a not in seen:
                    seen.add(a)
                    uniq_anchors.append(a)
            suggestions.append(
                Suggestion(
                    chapter_index=ch.index,
                    segment_index=seg.index,
                    speaker=speaker,
                    status=status,
                    matched_cues=sorted(hits),
                    anchors=uniq_anchors,
                    colliding=colliding,
                )
            )
    if pair_rules:
        suggestions = _apply_pair_overlay(chapters, roster, rules, pair_rules, suggestions)
    return suggestions
