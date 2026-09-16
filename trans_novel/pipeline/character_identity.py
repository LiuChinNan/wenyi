"""analysis.json 角色身份 SSOT 純函數層。

角色身份（master 名 / aliases / manual / retryable / conflicts / 完整記錄）
以 ``analysis.json["characters"]`` 為唯一權威來源；``canonical.json`` 僅作
遷移輸入與相容投影，不再作為角色身份權威（task 09-16-analysis-json-ssot）。

本模組提供純函數：
- ``normalize_character_aliases``：去 self-alias / 空串 / 重複 / 控制字元（R4）。
- ``load_character_index`` / ``find_character_master``：由 analysis 建索引與查 master。
- ``upsert_character_master`` / ``attach_character_alias``：nlp-fix 寫入 analysis。
- ``merge_character_identity``：逐章證據欄位級合併（R9 不因長度丟棄）。
- ``migrate_canonical_characters``：舊 canonical.json 遷移進 analysis（R7）。

純函數不直接持久化；持久化邊界仍是 ``RunStore.save_analysis``。
"""

from __future__ import annotations

import unicodedata
from typing import Any

__all__ = [
    "load_character_index",
    "find_character_master",
    "upsert_character_master",
    "attach_character_alias",
    "merge_character_identity",
    "normalize_character_aliases",
    "migrate_canonical_characters",
]


#: 可合併的角色欄位（與 ``agents.analyzer._CHARACTER_FIELDS`` 對齊；
#: 不含 source/aliases，二者由本模組獨立管理）。
_MERGEABLE_FIELDS = (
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


def _has_value(v: Any) -> bool:
    """欄位「有值」判定：非 None、非空串、非「不明」（與 analyzer 語意一致）。"""
    if v is None:
        return False
    if isinstance(v, str):
        s = v.strip()
        return bool(s) and s != "不明"
    if isinstance(v, (list, tuple, dict)):
        return len(v) > 0
    return True


def _prefer_known(base: Any, override: Any) -> Any:
    """override 有值取 override，否則取 base（若有值）。巢狀欄位遞迴。"""
    if isinstance(base, dict) or isinstance(override, dict):
        b = base if isinstance(base, dict) else {}
        o = override if isinstance(override, dict) else {}
        merged: dict[str, Any] = {}
        for k in set(b) | set(o):
            r = _prefer_known(b.get(k), o.get(k))
            if r is not None:
                merged[k] = r
        return merged or None
    if _has_value(override):
        return override
    if _has_value(base):
        return base
    return None


def normalize_character_aliases(record: dict) -> dict:
    """純函數：正規化 ``record["aliases"]``。

    不變量（R4）：aliases 排除 self（``record["source"]``）、空串、重複值、
    含控制字元者；保序去重。in-place 修改 record 並回傳。
    """
    source = str(record.get("source") or "")
    raw = record.get("aliases") or []
    seen: set[str] = set()
    out: list[str] = []
    for a in raw:
        if not isinstance(a, str):
            continue
        a = a.strip()
        if not a or a == source:
            continue
        if any(unicodedata.category(ch) == "Cc" for ch in a):
            continue
        if a in seen:
            continue
        seen.add(a)
        out.append(a)
    record["aliases"] = out
    return record


def load_character_index(analysis: dict | None) -> dict[str, dict]:
    """由 ``analysis["characters"]`` 建 source→record 索引（純函數，不修改入參）。"""
    chars = (analysis or {}).get("characters") or []
    index: dict[str, dict] = {}
    for c in chars:
        if isinstance(c, dict) and c.get("source"):
            index[str(c["source"])] = c
    return index


def find_character_master(analysis: dict | None, source_or_alias: str) -> str | None:
    """source_or_alias 是 master 或某 master 的 alias → 回該 master 名，否則 None。"""
    index = load_character_index(analysis)
    if source_or_alias in index:
        return source_or_alias
    for master, record in index.items():
        if source_or_alias in (record.get("aliases") or []):
            return master
    return None


def upsert_character_master(
    analysis: dict,
    source: str,
    fields: dict[str, Any] | None = None,
    *,
    manual: bool = True,
) -> dict:
    """寫入/更新 master 角色記錄到 ``analysis["characters"]``（in-place，回傳 analysis）。

    已存在 → 合併 fields（提供鍵覆蓋、未提供保留）；不存在 → 新建。
    一律 ``normalize_character_aliases`` 去 self-alias（R4）。
    """
    fields = fields or {}
    chars = analysis.setdefault("characters", [])
    index = load_character_index(analysis)
    if source in index:
        record = index[source]
        for k, v in fields.items():
            if v is not None:
                record[k] = v
    else:
        record = {"source": source, **{k: v for k, v in fields.items() if v is not None}}
        chars.append(record)
    if manual or "manual" not in record:
        record["manual"] = bool(manual)
    normalize_character_aliases(record)
    return analysis


def attach_character_alias(
    analysis: dict,
    alias: str,
    master: str,
    fields: dict[str, Any] | None = None,
    *,
    manual: bool = True,
) -> dict:
    """把 alias 掛到 master 的 aliases（in-place，回傳 analysis）。

    - master 不存在 → 先建 master 記錄（``upsert_character_master``）。
    - alias 已是別 master 的 alias → 從舊 master 移除（一 alias 只屬一 master）。
    - alias == master（self-alias）→ 不加入（R4）。
    - **H1 MOVE**：alias 本身是另一 master key（且 != master）→ 搬移：其 aliases
      併入 master、master 空缺欄位由該記錄補值、該 master 記錄刪除（對齊
      canonical 語意「MOVE 不 DELETE 資料」——aliases 與欄位全保留）。
    """
    if alias == master:
        # 脫離變獨立 master：先把 alias 從任何舊 master 的 aliases 移除
        # （否則舊 master 仍掛該名，char_canon_map 會因迭代順序產生歧義映射）。
        index0 = load_character_index(analysis)
        for _src, record in index0.items():
            al = record.get("aliases") or []
            if alias in al:
                record["aliases"] = [a for a in al if a != alias]
        upsert_character_master(analysis, master, fields, manual=manual)
        return analysis
    index = load_character_index(analysis)
    moved_record: dict | None = None
    if alias in index:
        # H1：alias 是 master key → 記下其記錄供搬移，稍後刪除。
        moved_record = index[alias]
    for _src, record in index.items():
        al = record.get("aliases") or []
        if alias in al:
            record["aliases"] = [a for a in al if a != alias]
    upsert_character_master(analysis, master, fields, manual=manual)
    index2 = load_character_index(analysis)
    master_rec = index2.get(master)
    if master_rec is not None:
        if moved_record is not None:
            # 搬移 aliases + 補 master 空缺欄位（master 既有值優先，不覆寫）。
            for k, v in moved_record.items():
                if k in ("source", "aliases", "manual", "retryable"):
                    continue
                if k not in master_rec or not _has_value(master_rec.get(k)):
                    if _has_value(v):
                        master_rec[k] = v
        al = list(master_rec.get("aliases") or [])
        if moved_record is not None:
            for a in moved_record.get("aliases") or []:
                if isinstance(a, str) and a and a != master:
                    al.append(a)
        if alias not in al:
            al.append(alias)
        master_rec["aliases"] = al
        normalize_character_aliases(master_rec)
    if moved_record is not None:
        # 刪除被搬移的 master 記錄（其身份已併入 master）。
        chars = analysis.get("characters") or []
        analysis["characters"] = [
            c for c in chars if not (isinstance(c, dict) and c.get("source") == alias)
        ]
    return analysis


def merge_character_identity(
    analysis: dict,
    evidence: list[dict],
    aliases: list[str] | None = None,
    *,
    manual: bool = False,
) -> dict:
    """把逐章角色證據合併進 master 記錄（in-place，回傳 analysis）。

    evidence 每條含 source；以 evidence 的 source 定位 master（``find_character_master``），
    對 master 記錄做欄位級合併（``_prefer_known`` 語意：evidence 有值者優先，
    不丟失已知值、不因長度丟棄，R9）。aliases 覆寫為傳入值並正規化（R4）。
    """
    if not evidence:
        return analysis
    first = next((e for e in evidence if isinstance(e, dict) and e.get("source")), None)
    if first is None:
        return analysis
    source = str(first["source"])
    master = find_character_master(analysis, source)
    if master is None:
        master = source
        upsert_character_master(analysis, master, manual=manual)
    index = load_character_index(analysis)
    record = index.get(master)
    if record is None:
        return analysis
    for k in _MERGEABLE_FIELDS:
        merged_val = None
        for e in evidence:
            if not isinstance(e, dict):
                continue
            merged_val = _prefer_known(merged_val, e.get(k))
        if merged_val is not None:
            record[k] = merged_val
    if aliases is not None:
        record["aliases"] = list(aliases)
    # manual wins：manual=True 恆覆寫；manual=False 只在無旗標時補預設，
    # 不得把既有 manual=True 降級（R11 manual 永遠贊）。
    if manual or "manual" not in record:
        record["manual"] = bool(manual)
    normalize_character_aliases(record)
    return analysis


def migrate_canonical_characters(analysis: dict, canonical: dict | None) -> dict:
    """把舊 ``canonical.json["characters"]`` 遷移進 ``analysis["characters"]``（R7）。

    對每個 canonical master：analysis 已有同 source 記錄 → 合併 aliases（∪）；
    無 → 新建記錄。manual/retryable 複製到記錄。aliases 正規化去 self-alias。
    in-place 修改 analysis 並回傳。
    """
    if not canonical:
        return analysis
    chars_bucket = canonical.get("characters") or {}
    index = load_character_index(analysis)
    chars = analysis.setdefault("characters", [])
    for canon, entry in chars_bucket.items():
        if not isinstance(entry, dict):
            continue
        canon = str(canon)
        aliases = [a for a in (entry.get("aliases") or []) if isinstance(a, str) and a.strip()]
        manual = bool(entry.get("manual", False))
        retryable = bool(entry.get("retryable", False))
        if canon in index:
            record = index[canon]
            existing = record.get("aliases") or []
            record["aliases"] = list(dict.fromkeys(existing + aliases))
        else:
            record = {"source": canon, "aliases": list(aliases)}
            chars.append(record)
            index = load_character_index(analysis)
        if manual:
            record["manual"] = True
        if retryable:
            record["retryable"] = True
        normalize_character_aliases(record)
    return analysis
