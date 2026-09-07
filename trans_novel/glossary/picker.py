"""術語 target 選名與校驗純函數（零 LLM、零聯網）。

裁決序：查詢結果 > 組合規則 > LLM 候選。
選名鐵則：意義永遠優先於讀音，並遵循目標語言（zh-TW）命名慣例。

`pick` 回傳 `(target, reason_code)`；`check` 回傳 FLAG 封閉集合。
FLAG 封閉集合：
- `reading_mismatch`：讀音錯配（如 文惠↔あやめ）
- `rare_invented`：珍稀生造字（如 綾目——とても珍しい）
- `script_mixed`：簡繁混雜/假名殘留
- `honorific_mismatch`：敬稱誤配（如 さん→老師）
- `unverifiable_meaning`：無語義證據時唯一可判的意義類 FLAG
"""

from __future__ import annotations

import re
from typing import Any

from .store import _contains_kana

__all__ = [
    "FLAG_HONORIFIC_MISMATCH",
    "FLAG_RARE_INVENTED",
    "FLAG_READING_MISMATCH",
    "FLAG_SCRIPT_MIXED",
    "FLAG_UNVERIFIABLE_MEANING",
    "check",
    "pick",
]

# FLAG 封閉集合常數
FLAG_READING_MISMATCH = "reading_mismatch"
FLAG_RARE_INVENTED = "rare_invented"
FLAG_SCRIPT_MIXED = "script_mixed"
FLAG_HONORIFIC_MISMATCH = "honorific_mismatch"
FLAG_UNVERIFIABLE_MEANING = "unverifiable_meaning"

# 假名檢測復用 store SSOT（`_contains_kana`，含 ヴ、刻意不含長音符「ー」），
# 禁止在此模組重寫第二份字元類（防雙源漂移）。
# 簡體字粗檢樣本（picker 自有；store 的 pair 規則只禁假名/々，無簡體 SSOT 可復用）。
_SIMP_CHARS = set("门东车马长云爱说请话谁对时复")

# 敬稱誤配檢測：target 含中文敬稱但 source 無敬稱語素。
_HONORIFIC_RE = re.compile(r"(老師|小姐|先生|女士)")


def _contains_simplified(text: str) -> bool:
    """target 是否含常見簡體字（粗檢樣本，非完備簡繁表）。"""
    return any(ch in _SIMP_CHARS for ch in text)


def _compose_full_name(source: str, reading: str, given_kanji: str) -> str:
    """全名保留：source 為「姓＋讀音」形（如 `羽根田あやめ`）時，姓（日中同形
    漢字）原樣保留為前綴，只把讀音段換成查詢漢字。

    prd 樣本：`羽根田あやめ` + reading `あやめ` → `羽根田菖蒲`（姓不丟）。
    source 無姓（`あやめ`）或 source 不以 reading 結尾（如 `あやめさん`）時
    原樣回傳查詢漢字，敬稱由 prompt 規則處理。
    """
    if reading and source != reading and source.endswith(reading):
        return source[: -len(reading)] + given_kanji
    return given_kanji


def pick(
    source: str,
    reading: str,
    type_: str,
    lookup_hits: list[dict[str, Any]],
    lang: str = "ja",
) -> tuple[str, str]:
    """純函數選名：裁決序 = 查詢結果 > 組合規則 > LLM 候選。

    Parameters
    ----------
    source: 源文 token（如 `羽根田あやめ`）。
    reading: 讀音（如 `あやめ`）。
    type_: 術語類型（如 `PERSON`）。
    lookup_hits: 聯網查詢候選列表（來自 `lookup_names_ja.py` 的 candidates）。
    lang: 源語言代碼（`ja`/`en`），影響組合規則。

    Returns
    -------
    (target, reason_code)：
    - 有 lookup_hits → 取件數最高（最常用）的漢字，姓前綴保留（全名 source），
      reason=`lookup_hit`
    - 無 lookup_hits → 組合生成（語素拆分+字根語義拼裝），reason=`compositional`
    - 皆無 → 回傳空串 + `llm_candidate`（上層 LLM 候選兜底）

    選名鐵則：意義永遠優先於讀音。
    """
    # 1) 查詢結果優先
    if lookup_hits:
        # 取件數最高的候選（最常用 = 最自然的譯法）
        best = max(lookup_hits, key=lambda c: c.get("count", 0))
        kanji = best.get("kanji", "")
        if kanji:
            return _compose_full_name(source, reading, kanji), "lookup_hit"

    # 2) 組合生成（虛構名/無字典可查時）
    # 拆讀音語素，按語義/字根選字拼裝；骨架回空串讓 LLM 候選兜底。
    if reading:
        return "", "compositional"

    # 3) LLM 候選兜底
    return "", "llm_candidate"


def check(
    decision: dict[str, Any],
    target: str,
) -> list[str]:
    """校驗 target 是否符合選名鐵則；回傳 FLAG 代碼列表（空 = 全過）。

    Parameters
    ----------
    decision: 帶 per-book cache 證據的裁決記錄，含：
        - `candidates`: 候選列表（漢字+語義標籤+讀音+出處+裁決理由）
        - `reading`: 讀音
        - `target`: 裁決出的 target
    target: 當前 DB 中該 source 的既有 target（待校驗值）。

    Returns
    -------
    list[str]：命中的 FLAG 代碼（封閉集合）。
    無語義證據時只回傳 `[unverifiable_meaning]`，不可裸判語義錯配。
    """
    flags: list[str] = []
    candidates = decision.get("candidates") or []
    reading = decision.get("reading", "")

    # 無語義證據（candidates 為空）→ 只 FLAG unverifiable_meaning
    if not candidates:
        flags.append(FLAG_UNVERIFIABLE_MEANING)
        return flags

    # 有證據時逐項檢查
    # 1) 讀音錯配（F3a）：target 含假名且該假名與 reading 一致 → 表示 target
    #    只是讀音的假名形式（非中文譯法），屬可驗證信號（不需音韻表）。
    #    僅在 reading 非空且 target 含假名時檢查；不發明 kana→漢字音韻映射。
    if reading and target and _contains_kana(target):
        # 可驗證信號：target 中的假名與 reading 相同（target 就是讀音本身）
        if reading in target:
            flags.append(FLAG_READING_MISMATCH)

    # 2) 珍稀生造：target 不含任何候選漢字（子串匹配，兼容全名 target 如
    #    `羽根田菖蒲` ⊃ 候選 `菖蒲`）；完全不在候選中 = 生造字（如 綾目）。
    if target and not any(c.get("kanji") and c.get("kanji") in target for c in candidates):
        flags.append(FLAG_RARE_INVENTED)

    # 3) 簡繁混雜/假名殘留
    if target:
        if _contains_kana(target):
            flags.append(FLAG_SCRIPT_MIXED)
        elif _contains_simplified(target):
            flags.append(FLAG_SCRIPT_MIXED)

    # 4) 敬稱誤配：target 含中文敬稱但 source 無敬稱語素
    source = decision.get("source", "")
    if target and _HONORIFIC_RE.search(target) and not _HONORIFIC_RE.search(source):
        flags.append(FLAG_HONORIFIC_MISMATCH)

    return flags
