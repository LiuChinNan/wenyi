"""章節 state key 正規化（角色別名 → canonical；路人級排除）。

背景（2026-10-29 `10-29-state-key-canonicalization` 實測）：`meta["source_state"]`
的鍵來自 LLM，同一個角色會出現多種寫法（`菜実`/`菜實`/`豐葦菜實`/`菜実ちゃん`、
`駿馬`/`秋津駿馬`/`駿馬くん`），另有描述型鍵（`主角`/`金髮女子`/`黒縁眼鏡`）與
一次性路人（`大嬸`/`清掃員大叔`）。下游以角色為鍵的消費端因此拿到分裂的名字。

本模組只做**確定性**轉換：純函式、零 LLM、零 IO。canonical SSOT 取
`analysis["characters"]` 的 `target`（不取逐章 evidence——那份本身有 `我` 等污染，
見 `10-29-character-ssot-audit`）。安全原則：索引為空時**原樣保留**，不因缺資料清空。
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any

from zhconv import convert

__all__ = [
    "build_canonical_index",
    "canonicalize",
    "chapter_presence",
    "normalize_state_keys",
]

# 描述型鍵（未識別角色）不得當成 canonical：出現這些字樣代表模型沒認出人。
_DESCRIPTOR_HINTS = ("主角", "路人", "女性", "男子", "女子", "客人", "店員", "群")

# 日本新字（shinjitai）→ 繁體：zhconv 表內沒有（實測 菜実→菜実 不轉），名稱比對必須自己收。
_SHINJITAI = {
    "実": "實", "豊": "豐", "髪": "髮", "黒": "黑", "広": "廣", "沢": "澤",
    "浜": "濱", "県": "縣", "竜": "龍", "桜": "櫻", "塩": "鹽", "縁": "緣",
    "変": "變", "弁": "辯", "図": "圖", "総": "總", "戦": "戰", "徳": "德",
    "歩": "步", "毎": "每", "海": "海", "絵": "繪", "芸": "藝", "鉄": "鐵",
}
_KANA = re.compile(r"[\u3040-\u30ff]+")


def _norm(text: str) -> str:
    """正規化比對用：NFKC＋繁簡統一＋去空白與裝飾符。"""
    if not isinstance(text, str):
        return ""
    s = unicodedata.normalize("NFKC", text).strip().lower()
    s = "".join(_SHINJITAI.get(ch, ch) for ch in s)
    s = convert(s, "zh-tw")
    for ch in (" ", "\u3000", "・", "·", "．", ".", "「", "」", "『", "』", "（", "）", "(", ")"):
        s = s.replace(ch, "")
    return s


def build_canonical_index(analysis: Mapping[str, Any] | None) -> dict[str, str]:
    """由 `analysis["characters"]` 建 alias → canonical target 索引。

    `source` 與 `target` 都收（模型可能拿原文形當鍵）；`不明`/空值跳過。
    """
    index: dict[str, str] = {}
    if not isinstance(analysis, Mapping):
        return index
    rows = analysis.get("characters")
    if not isinstance(rows, list):
        return index
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        target = str(row.get("target") or "").strip()
        source = str(row.get("source") or "").strip()
        if not target or target == "不明":
            continue
        index[_norm(target)] = target
        if source and source != "不明":
            index.setdefault(_norm(source), target)
    return index


def canonicalize(name: str, index: Mapping[str, str]) -> str | None:
    """把別名收斂到 canonical target；對不上回 ``None``。

    比對順序：完全相等 → 包含關係（取最長命中，避免 `菜実` 吃掉 `菜実ちゃん` 之外
    的長名）。描述型鍵（`主角`/`金髮女子`…）即使含 canonical 子串也不得命中。
    """
    key = _norm(name)
    if not key or not index:
        return None
    if key in index:
        return index[key]
    # 描述型鍵：模型沒認出人，不得靠子串硬併到某角色
    if any(hint in name for hint in _DESCRIPTOR_HINTS) and len(key) <= 6:
        return None
    # 去假名取 CJK 本體（`駿馬くん`→`駿馬`、`菜実ちゃん`→`菜実`），再比對包含關係
    cjk = _KANA.sub("", key)
    best: tuple[int, str] | None = None
    for alias, canonical in index.items():
        if not alias:
            continue
        for candidate in (key, cjk):
            if not candidate:
                continue
            if candidate in alias or alias in candidate:
                if best is None or len(alias) > best[0]:
                    best = (len(alias), canonical)
                break
    return best[1] if best else None


def chapter_presence(
    chapters: Iterable[Mapping[str, Any]], index: Mapping[str, str]
) -> Counter[str]:
    """統計每個 canonical 角色出現的章數（讀 `meta["chapter_analysis"]["characters"]`）。"""
    presence: Counter[str] = Counter()
    if not index:
        return presence
    for chapter in chapters:
        if not isinstance(chapter, Mapping):
            continue
        meta = chapter.get("meta") if isinstance(chapter.get("meta"), Mapping) else {}
        analysis = meta.get("chapter_analysis") if isinstance(meta, Mapping) else {}
        rows = (analysis or {}).get("characters") if isinstance(analysis, Mapping) else None
        if not isinstance(rows, list):
            continue
        seen: set[str] = set()
        for row in rows:
            if not isinstance(row, Mapping):
                continue
            canonical = canonicalize(str(row.get("target") or ""), index)
            if canonical:
                seen.add(canonical)
        for canonical in seen:
            presence[canonical] += 1
    return presence


def normalize_state_keys(
    state: Mapping[str, Any] | None,
    index: Mapping[str, str],
    presence: Mapping[str, int],
    *,
    min_chapters: int = 3,
) -> tuple[dict[str, str], dict[str, Any]]:
    """回傳 (正規化後 state, 統計)。

    統計鍵：``kept`` / ``renamed`` / ``dropped_bystander`` / ``dropped_unknown``，
    另帶 ``dropped_names``（被丟的原鍵，供事件追查，上限 20 筆）。

    ``min_chapters`` 預設 3：實測本書主角 31/20 章、其餘角色全部 ≤2 章——門檻 3 可乾淨
    切開「主要角色」與「一次性/路人級」（主上定案「路人不用」）。
    """
    stats: dict[str, Any] = {
        "kept": 0,
        "renamed": 0,
        "dropped_bystander": 0,
        "dropped_unknown": 0,
        "dropped_names": [],
    }
    if not isinstance(state, Mapping) or not state:
        return {}, stats
    # 安全回退：索引為空（analysis 缺失/未收角色）→ 原樣保留，不因缺資料清空
    if not index:
        out = {
            str(k): str(v)
            for k, v in state.items()
            if isinstance(k, str) and isinstance(v, str) and v.strip()
        }
        stats["kept"] = len(out)
        return out, stats

    out: dict[str, str] = {}
    for raw_name, raw_value in state.items():
        if not isinstance(raw_name, str) or not isinstance(raw_value, str):
            continue
        value = raw_value.strip()
        if not value:
            continue
        canonical = canonicalize(raw_name, index)
        if canonical is None:
            stats["dropped_unknown"] += 1
            stats["dropped_names"].append(raw_name)
            continue
        if presence.get(canonical, 0) < min_chapters:
            stats["dropped_bystander"] += 1
            stats["dropped_names"].append(raw_name)
            continue
        if canonical in out:
            # 同名衝突：留資訊量大者（較長），統計記 renamed
            stats["renamed"] += 1
            if len(value) > len(out[canonical]):
                out[canonical] = value
            continue
        out[canonical] = value
        if canonical != raw_name:
            stats["renamed"] += 1
    stats["kept"] = len(out)
    stats["dropped_names"] = stats["dropped_names"][:20]
    return out, stats
