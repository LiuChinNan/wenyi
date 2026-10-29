"""LLM 中文產出的字形純化（s2t）——確定性、冪等、零 LLM。

背景（10-29-llm-zh-glyph-purity 實測）：非譯文類中文產出污染率
註記 51%（92/177）、章梗概 21%（7/32）、書級 analysis 1/1，而定稿譯文僅 0.4%。
本模組把簡體字形決定性轉為繁體字形，作為寫回 state 前的最後一道純化。

契約：
- **語言閘**：`is_tw_target(target)` 為假時原字串逐字直回（zh_CN / 非中文目標不受影響）。
- **日文保護區**：含假名的 CJK 連續段**逐字不動**。實測依據：zhconv 對日文 shinjitai
  （発/経/実/範囲/機能）安全，但 `会`→`會`、`売却`→`売卻`、`台風`→`臺風` 會改壞
  日文引文；只保護假名本體不夠（`会うために会った` 的兩個 `会` 會漏網），
  故以「假名＋相鄰漢字」的連續段為保護單元。
- **冪等**：保護判定只看假名（假名不會被轉），非保護段轉繁後再過一次不變。
- **不丟資料**：1:1 字形映射，長度不變、不截斷（守 llm-output-preservation）。
- **保守失敗**：zhconv 異常時該段原樣保留，絕不吞字。

已知殘留（如實回報，不假装 0）：保護區外、無假名相鄰的日文漢詞（例：引文「会社」）
仍會被轉為繁體——實測污染案例全部落在保護區內，殘留以全書掃描為準。
"""

from __future__ import annotations

import re

from ..agents.langprofile import is_tw_target

__all__ = ["purify_zh_glyphs"]

# CJK 漢字＋假名＋日文補助記號構成一個「文字連續段」；段內含假名 → 整段保護。
_RUN = re.compile(
    "["
    "\u4e00-\u9fff"  # CJK 基本漢字
    "\u3400-\u4dbf"  # CJK 擴展 A
    "\u3041-\u309f"  # 平假名
    "\u30a1-\u30ff"  # 片假名（含長音符 ー）
    "\u31f0-\u31ff"  # 片假名擴展
    "\u3005\u3006"  # 疊字符号 々〆
    "\u30fc"  # 長音符
    "]+"
)
_KANA = re.compile("[\u3041-\u309f\u30a1-\u30ff\u31f0-\u31ff]")


def _to_traditional(chunk: str) -> str:
    """單段 s2t 轉換；zhconv 異常時原樣保留（保守：寧可漏轉不可吞字）。"""
    try:
        from zhconv import convert as _convert  # 延遲 import（比照 analyzer 先例）

        return _convert(chunk, "zh-tw")
    except Exception:  # pragma: no cover - 依賴缺失时的降级路径
        return chunk


def purify_zh_glyphs(text: str, *, target: str) -> str:
    """把 `text` 中的簡體字形決定性轉為繁體字形（僅繁體目標語生效）。

    `target` 為目標語言碼（`zh_TW` / `zh-Hant` / `zh_CN` / `en` …）。
    含假名的 CJK 連續段（日文引文與混排片段）逐字不動；其餘片段走 zhconv。
    冪等：`purify(purify(x)) == purify(x)`。
    """
    if not text or not is_tw_target(target):
        return text
    pieces: list[str] = []
    pos = 0
    for match in _RUN.finditer(text):
        pieces.append(text[pos : match.start()])
        chunk = match.group()
        pieces.append(chunk if _KANA.search(chunk) else _to_traditional(chunk))
        pos = match.end()
    pieces.append(text[pos:])
    return "".join(pieces)
