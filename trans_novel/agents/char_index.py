"""章級角色索引：四信號併集過濾書級 characters。

純函數模組，不依賴 LLM。用於 translator 路徑：
- 四信號：meta.speaker / X-NER 標注 / 章文本 grep 角色名 / 章文本 grep 別名
- 任一信號命中即入索引（子集過濾，不創造新角色）
- 空索引 → 調用方回退書級 characters 全量 + 事件
- 過濾後 count ≤ 3 → 直通書級全量 + 事件

設計決策（design.md）：
- 章級索引而非批級：旁白/敘事段無 speaker，但 X-NER/名 grep 能留住本章角色身份行
- 批級再做 speaker 強過濾，兩層各管一件事
- 子集不過擴張：X-NER 未知名不建新角色
- 匹配口徑：NFKC + casefold 正規化（design.md「大小寫/全半形經正規化」）；
  speaker 值由 dialog_attribution 對同一白名單字面命中產生，正規化匹配只會
  是字面匹配的超集，不會引入實際誤配
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

# X-NER 標注解析（與 nlp/refine.py 同一形狀；此處多捕獲屬性區以取 alias-to）
_XNER_RE = re.compile(r"<X-NER([^>]*)>([^<]*)</X-NER>")
# 提取 alias-to 屬性值
_ALIAS_TO_RE = re.compile(r'alias-to="([^"]*)"')

__all__ = ["chapter_character_index", "normalize_text", "char_keys"]


def normalize_text(text: str) -> str:
    """NFKC + casefold 正規化（與 glossary.store._match_text 同口徑）。

    char_index 四信號與 translator 批級 speaker 過濾共用同一匹配口徑（SSOT）。
    """
    return unicodedata.normalize("NFKC", text or "").casefold()


def _alias_list(value: Any) -> list[str]:
    """角色 aliases 欄安全取列表：非 list（舊 state 畸形）→ 空列表。

    防字串 aliases 被逐字元迭代造成單字鍵大量誤配。
    """
    if not isinstance(value, list):
        return []
    return [a for a in value if isinstance(a, str) and a]


def char_keys(c: dict[str, Any], *, include_target: bool) -> set[str]:
    """角色的正規化匹配鍵集：source + aliases（include_target 時再加 target）。

    四信號與 translator 批級 speaker 過濾共用同一匹配口徑（SSOT）。
    """
    keys: set[str] = set()
    src = c.get("source", "")
    if isinstance(src, str) and src:
        keys.add(normalize_text(src))
    if include_target:
        tgt = c.get("target", "")
        if isinstance(tgt, str) and tgt:
            keys.add(normalize_text(tgt))
    for a in _alias_list(c.get("aliases")):
        keys.add(normalize_text(a))
    return keys


def _parse_xner(annotated_texts: list[str]) -> set[str]:
    """從 source_annotated 列表解析 X-NER 標注中的角色名。

    提取 alias-to 屬性值 + 標籤內層 surface 文本，對 source/target/aliases 歸一匹配。
    回傳命中的角色名集合（正規化後）。
    """
    found: set[str] = set()
    for text in annotated_texts:
        if not text:
            continue
        for m in _XNER_RE.finditer(text):
            attrs = m.group(1)
            surface = m.group(2)
            # alias-to 屬性值
            alias_to_m = _ALIAS_TO_RE.search(attrs)
            if alias_to_m:
                found.add(normalize_text(alias_to_m.group(1)))
            # 內層 surface（如 柊木さん）
            if surface.strip():
                found.add(normalize_text(surface))
    return found


def _speaker_whitelist(characters: list[dict[str, Any]]) -> set[str]:
    """從 characters 構建合法說話人白名單（source + aliases），與 dialog_attribution 同口徑。"""
    whitelist: set[str] = set()
    for c in characters or []:
        if not isinstance(c, dict):
            continue
        whitelist |= char_keys(c, include_target=False)
    return whitelist


def _chapter_text_grep(characters: list[dict[str, Any]], chapter_text: str) -> set[int]:
    """章文本 grep 角色名（source + target）和別名（aliases）。

    回傳命中角色的索引集合。
    """
    if not chapter_text:
        return set()
    normalized_text = normalize_text(chapter_text)
    hit_indices: set[int] = set()
    for i, c in enumerate(characters or []):
        if not isinstance(c, dict):
            continue
        for key in char_keys(c, include_target=True):
            if key and key in normalized_text:
                hit_indices.add(i)
                break
    return hit_indices


def chapter_character_index(
    characters: list[dict[str, Any]],
    *,
    speakers: list[str | None] | None = None,
    annotated_texts: list[str] | None = None,
    chapter_text: str = "",
) -> list[dict[str, Any]]:
    """章級角色索引：四信號併集，回傳書級 characters 的子集。

    四信號（任一命中即入索引）：
    1. ``meta.speaker``：白名單口徑 source + aliases（與 dialog_attribution 一致）
    2. ``<X-NER>``：解析 alias-to 屬性值 + 標籤內層 surface 文本
    3. 章文本 grep 角色名：source/target 正規化子串命中
    4. 章文本 grep 別名：aliases 正規化子串命中

    回傳 ``characters`` 的子集（保持原 dict 引用，不深拷貝）。
    空列表表示本章無任何角色痕跡（調用方回退書級 + 事件）。
    """
    if not characters:
        return []
    # 非 dict 項（舊 state 畸形）永不入索引；索引位置映射回原列表。
    dict_indices = [i for i, c in enumerate(characters) if isinstance(c, dict)]
    chars = [characters[i] for i in dict_indices]

    # 信號 1：speaker 白名單（source + aliases，與 dialog_attribution 同口徑）
    whitelist = _speaker_whitelist(chars)
    speaker_hits: set[int] = set()
    for sp in speakers or []:
        if sp is None:
            continue
        nsp = normalize_text(sp)
        if nsp not in whitelist:
            continue
        # 找到對應角色索引
        for i, c in enumerate(chars):
            if nsp in char_keys(c, include_target=False):
                speaker_hits.add(i)

    # 信號 2：X-NER 標注
    xner_hits: set[int] = set()
    if annotated_texts:
        xner_names = _parse_xner(annotated_texts)
        if xner_names:
            for i, c in enumerate(chars):
                if char_keys(c, include_target=True) & xner_names:
                    xner_hits.add(i)

    # 信號 3 + 4：章文本 grep（角色名 + 別名）
    grep_hits = _chapter_text_grep(chars, chapter_text)

    # 併集（映射回原 characters 列表位置）
    union = speaker_hits | xner_hits | grep_hits
    return [characters[dict_indices[i]] for i in sorted(union)]
