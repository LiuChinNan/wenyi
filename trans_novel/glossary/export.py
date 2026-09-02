"""術語候選匯出：從 analysis 三檔 + glossary.db 生成去重工作清單 CSV。

pipe_p1 後的人治術語閉環入口：把 `analysis/{character,term,canonical}.json`
挖出的人物/術語與 `glossary.db` 匯出為 uniqued 工作清單（`glossary_candidates.csv`），
供逐 term 人審（grep --skip-reviewed + svn resolve 式選號）。
"""

from __future__ import annotations

import csv
import json
import os
import unicodedata

from .store import GlossaryStore

__all__ = ["export_candidates"]


def _normalize_key(surface: str) -> str:
    """NFKC + casefold 歸一化（同 merge.py pre_group_terms 去重基準）。"""
    return unicodedata.normalize("NFKC", surface or "").casefold()


def _collect_from_character(data: dict | None) -> list[dict]:
    """從 character.json（逐章角色證據）提取候選。"""
    out: list[dict] = []
    for _ch, entries in (data or {}).items():
        for e in entries or []:
            if not isinstance(e, dict):
                continue
            source = e.get("source")
            if not source:
                continue
            out.append(
                {
                    "term": source,
                    "type": "PERSON",
                    "subtype": "",
                    "gender": e.get("gender") or "",
                    "note": e.get("note") or "",
                    "extra": e.get("extra") or "",
                    "alias_to": e.get("alias_to") or "",
                }
            )
    return out


def _collect_from_term(data: dict | None) -> list[dict]:
    """從 term.json（逐章術語證據）提取候選。"""
    out: list[dict] = []
    for _ch, entries in (data or {}).items():
        for e in entries or []:
            if not isinstance(e, dict):
                continue
            source = e.get("source")
            if not source:
                continue
            out.append(
                {
                    "term": source,
                    "type": e.get("type") or "TERM",
                    "subtype": e.get("type_secondary") or "",
                    "gender": e.get("gender") or "",
                    "note": e.get("note") or "",
                    "extra": e.get("extra") or "",
                    "alias_to": e.get("alias_to") or "",
                }
            )
    return out


def _collect_from_canonical(data: dict | None) -> list[dict]:
    """從 canonical.json 提取候選（canonical 名 + aliases）。"""
    out: list[dict] = []
    if not data:
        return out
    for field_name in ("characters", "terms"):
        bucket = data.get(field_name) or {}
        for canon, entry in bucket.items():
            if not isinstance(entry, dict):
                continue
            aliases = entry.get("aliases") or []
            # canonical 本身
            out.append(
                {
                    "term": canon,
                    "type": "PERSON" if field_name == "characters" else "TERM",
                    "subtype": "",
                    "gender": "",
                    "note": "",
                    "extra": "",
                    "alias_to": "",
                }
            )
            # aliases → alias_to 指向 canonical
            for alias in aliases:
                if isinstance(alias, str) and alias:
                    out.append(
                        {
                            "term": alias,
                            "type": "PERSON" if field_name == "characters" else "TERM",
                            "subtype": "",
                            "gender": "",
                            "note": "",
                            "extra": "",
                            "alias_to": canon,
                        }
                    )
    return out


def _collect_from_glossary(store: "GlossaryStore") -> list[dict]:
    """從 glossary.db 提取既有條目（keep 標記 + 別名）。"""
    out: list[dict] = []
    all_terms = store.all_terms()
    for t in all_terms:
        out.append(
            {
                "term": t.source,
                "type": t.type,
                "subtype": t.type_secondary,
                "gender": t.gender,
                "note": t.note,
                "extra": "",
                "alias_to": "",
                "keep": 1 if t.keep else 0,
            }
        )
        # 別名也進候選（alias_to 指向 source）
        for alias in t.aliases:
            out.append(
                {
                    "term": alias,
                    "type": t.type,
                    "subtype": t.type_secondary,
                    "gender": t.gender,
                    "note": t.note,
                    "extra": "",
                    "alias_to": t.source,
                    "keep": 1 if t.keep else 0,
                }
            )
    return out


def export_candidates(
    run_dir: str,
    glossary_db_path: str,
    *,
    pair: str = "ja->zh-TW",
) -> str:
    """匯出術語候選 CSV（uniqued，7 欄 + keep）。

    讀取 `character.json` / `term.json` / `canonical.json` + `glossary.db`，
    NFKC+casefold 去重，寫 `glossary_candidates.csv`。

    回傳 CSV 路徑。
    """
    # 讀取 analysis 三檔
    char_path = os.path.join(run_dir, "character.json")
    term_path = os.path.join(run_dir, "term.json")
    canon_path = os.path.join(run_dir, "canonical.json")

    char_data = _read_json_safe(char_path)
    term_data = _read_json_safe(term_path)
    canon_data = _read_json_safe(canon_path)

    # 收集候選
    candidates: list[dict] = []
    candidates.extend(_collect_from_character(char_data))
    candidates.extend(_collect_from_term(term_data))
    candidates.extend(_collect_from_canonical(canon_data))

    # 從 glossary.db 讀取既有條目
    store = GlossaryStore(glossary_db_path, pair=pair)
    try:
        candidates.extend(_collect_from_glossary(store))
    finally:
        store.close()

    # NFKC + casefold 去重（同 merge.py pre_group_terms 基準）
    seen: dict[str, dict] = {}
    for c in candidates:
        key = _normalize_key(c["term"])
        if key not in seen:
            seen[key] = c

    # 寫 CSV
    csv_path = os.path.join(run_dir, "glossary_candidates.csv")
    fieldnames = ["term", "type", "subtype", "gender", "note", "extra", "alias_to", "keep"]
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for c in seen.values():
            writer.writerow(
                {
                    "term": c.get("term", ""),
                    "type": c.get("type", ""),
                    "subtype": c.get("subtype", ""),
                    "gender": c.get("gender", ""),
                    "note": c.get("note", ""),
                    "extra": c.get("extra", ""),
                    "alias_to": c.get("alias_to", ""),
                    "keep": c.get("keep", 0),
                }
            )
    return csv_path


def _read_json_safe(path: str) -> dict | None:
    """安全讀取 JSON；缺檔/畸形 → None（退化不炸）。"""
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError, TypeError):
        return None
