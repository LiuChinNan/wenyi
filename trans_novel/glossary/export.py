"""術語候選匯出：從 analysis 三檔 + glossary.db 生成去重工作清單 CSV。

pipe_p1 後的人治術語閉環入口：把 `analysis/{character,term,canonical}.json`
與 `analysis.json`（角色身份 SSOT）+ `glossary.db` 匯出為 uniqued 工作清單
（`glossary_candidates.csv`），供逐 term 人審（grep --skip-reviewed + svn resolve 式選號）。
角色候選（master + aliases）改由 `analysis.json["characters"]` 提供；
`canonical.json` 僅保留術語候選（task 09-16-analysis-json-ssot）。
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
                    "target": e.get("target") or "",
                    "reading": e.get("reading") or "",
                    "type": "PERSON",
                    "subtype": "",
                    "gender": e.get("gender") or "",
                    "aliases": e.get("aliases") or "",
                    "note": e.get("note") or "",
                    "status": "",
                    "extra": e.get("extra") or "",
                    "alias_to": e.get("alias_to") or "",
                    "keep": 0,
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
                    "target": e.get("target") or "",
                    "reading": e.get("reading") or "",
                    "type": e.get("type") or "TERM",
                    "subtype": e.get("type_secondary") or "",
                    "gender": e.get("gender") or "",
                    "aliases": e.get("aliases") or "",
                    "note": e.get("note") or "",
                    "status": "",
                    "extra": e.get("extra") or "",
                    "alias_to": e.get("alias_to") or "",
                    "keep": 0,
                }
            )
    return out


def _collect_from_analysis_characters(data: dict | None) -> list[dict]:
    """從 analysis.json["characters"] 提取角色候選（master + aliases）。

    角色身份 SSOT 已遷移進 analysis.json（task 09-16-analysis-json-ssot）；
    canonical.json 僅保留術語候選。
    """
    out: list[dict] = []
    for rec in (data or {}).get("characters") or []:
        if not isinstance(rec, dict):
            continue
        master = rec.get("source")
        if not master:
            continue
        master = str(master)
        target = rec.get("target") or ""
        reading = rec.get("reading") or ""
        gender = rec.get("gender") or ""
        note = rec.get("note") or ""
        aliases = [a for a in (rec.get("aliases") or []) if isinstance(a, str) and a]
        # master 本身
        out.append(
            {
                "term": master,
                "target": target,
                "reading": reading,
                "type": "PERSON",
                "subtype": "",
                "gender": gender,
                "aliases": "|".join(aliases),
                "note": note,
                "status": "",
                "extra": rec.get("extra") or "",
                "alias_to": "",
                "keep": 0,
            }
        )
        # aliases → alias_to 指向 master
        for alias in aliases:
            out.append(
                {
                    "term": alias,
                    "target": target,
                    "reading": reading,
                    "type": "PERSON",
                    "subtype": "",
                    "gender": gender,
                    "aliases": "",
                    "note": note,
                    "status": "",
                    "extra": "",
                    "alias_to": master,
                    "keep": 0,
                }
            )
    return out


def _collect_from_canonical(data: dict | None) -> list[dict]:
    """從 canonical.json 提取術語候選（term canonical 行為不變；角色候選改由 analysis.json 提供）。"""
    out: list[dict] = []
    if not data:
        return out
    bucket = data.get("terms") or {}
    for canon, entry in bucket.items():
        if not isinstance(entry, dict):
            continue
        aliases = [a for a in (entry.get("aliases") or []) if isinstance(a, str) and a]
        # canonical 本身
        out.append(
            {
                "term": str(canon),
                "target": "",
                "reading": "",
                "type": "TERM",
                "subtype": "",
                "gender": "",
                "aliases": "",
                "note": "",
                "status": "",
                "extra": "",
                "alias_to": "",
                "keep": 0,
            }
        )
        # aliases → alias_to 指向 canonical
        for alias in aliases:
            out.append(
                {
                    "term": alias,
                    "target": "",
                    "reading": "",
                    "type": "TERM",
                    "subtype": "",
                    "gender": "",
                    "aliases": "",
                    "note": "",
                    "status": "",
                    "extra": "",
                    "alias_to": str(canon),
                    "keep": 0,
                }
            )
    return out


def _collect_from_glossary(store: "GlossaryStore") -> list[dict]:
    """從 glossary.db 提取既有條目（SSOT 全欄位 + 別名）。"""
    out: list[dict] = []
    all_terms = store.all_terms()
    for t in all_terms:
        aliases_str = "|".join(t.aliases)
        out.append(
            {
                "term": t.source,
                "target": t.target,
                "reading": t.reading,
                "type": t.type,
                "subtype": t.type_secondary,
                "gender": t.gender,
                "aliases": aliases_str,
                "note": t.note,
                "status": t.status,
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
                    "target": t.target,
                    "reading": t.reading,
                    "type": t.type,
                    "subtype": t.type_secondary,
                    "gender": t.gender,
                    "aliases": aliases_str,
                    "note": t.note,
                    "status": t.status,
                    "extra": "",
                    "alias_to": t.source,
                    "keep": 1 if t.keep else 0,
                }
            )
    return out


def _load_manual_idx(run_dir: str) -> dict[str, list[tuple[int, int, int]]]:
    """從 `nlp_dict.manual.json` ner 段讀取 occurrence 錨點。

    回傳 dict: normalized surface → [(chapter, segment, occurrence), ...]。
    缺檔或無 ner 段 → 空 dict。
    """
    manual_path = os.path.join(run_dir, "nlp_dict.manual.json")
    data = _read_json_safe(manual_path)
    if not data:
        return {}
    idx_map: dict[str, list[tuple[int, int, int]]] = {}
    for entry in data.get("ner") or []:
        if not isinstance(entry, dict):
            continue
        surface = entry.get("surface") or ""
        if not surface:
            continue
        key = _normalize_key(surface)
        occs = entry.get("occurrences") or []
        for occ in occs:
            if not isinstance(occ, dict):
                continue
            ch = occ.get("chapter")
            seg = occ.get("segment")
            oc = occ.get("occurrence")
            if ch is None or seg is None or oc is None:
                continue
            idx_map.setdefault(key, []).append((int(ch), int(seg), int(oc)))
    return idx_map


def _count_term_occurrences(term: str, run_dir: str) -> int:
    """統計 term 在全書段 source 中的總出現次數（grep count）。

    掃 `chapters/*.json` 所有段，`source.count(term)` 累加。
    缺 manifest / 章檔 → 0（退化不炸）。
    """
    from ..pipeline.runstore import RunStore

    try:
        store = RunStore(run_dir, create=False)
    except (OSError, TypeError, ValueError):
        return 0
    try:
        manifest = store.load_manifest()
        indices = [item["index"] for item in manifest.get("chapters", [])]
    except (OSError, KeyError, TypeError, ValueError):
        return 0
    count = 0
    for ci in indices:
        try:
            chapter_obj = store.load_chapter(ci)
        except (OSError, KeyError, TypeError, ValueError):
            continue
        for seg in chapter_obj.segments:
            source = seg.source or ""
            if source:
                count += source.count(term)
    return count


def export_candidates(
    run_dir: str,
    glossary_db_path: str,
    *,
    pair: str = "ja->zh-TW",
    filename: str = "glossary_candidates.csv",
    reviewed_only: bool = False,
) -> str:
    """匯出術語候選 CSV（uniqued，13 欄 + idx）。

    讀取 `character.json` / `term.json` / `analysis.json`（角色身份 SSOT）/
    `canonical.json`（僅術語）+ `glossary.db`，NFKC+casefold 去重，
    寫 `filename`（默認 `glossary_candidates.csv`）。
    glossary.db 為 SSOT，其欄位（target/reading/aliases/status/keep）優先；
    analysis 僅補全 db 缺少的欄位。

    `reviewed_only=True` 時：
    - db 條目排除 `status == "retired"`
    - analysis 條目僅保留帶審查信號（target 非空 / status 非空 / keep==1）者
    - no_db 聲明不受影響（手動已審）

    回傳 CSV 路徑。
    """
    # 讀取 analysis 三檔 + analysis.json（角色身份 SSOT）
    char_path = os.path.join(run_dir, "character.json")
    term_path = os.path.join(run_dir, "term.json")
    canon_path = os.path.join(run_dir, "canonical.json")
    analysis_path = os.path.join(run_dir, "analysis.json")

    char_data = _read_json_safe(char_path)
    term_data = _read_json_safe(term_path)
    canon_data = _read_json_safe(canon_path)
    analysis_data = _read_json_safe(analysis_path)

    # 從 glossary.db 讀取既有條目（SSOT，先處理）
    store = GlossaryStore(glossary_db_path, pair=pair)
    try:
        db_candidates = _collect_from_glossary(store)
    finally:
        store.close()

    # 收集 analysis 候選（角色候選改由 analysis.json 提供；canonical.json 僅術語）
    analysis_candidates: list[dict] = []
    analysis_candidates.extend(_collect_from_character(char_data))
    analysis_candidates.extend(_collect_from_term(term_data))
    analysis_candidates.extend(_collect_from_analysis_characters(analysis_data))
    analysis_candidates.extend(_collect_from_canonical(canon_data))

    # 合併：db 先入（SSOT 優先），analysis 僅補全空欄位
    seen: dict[str, dict] = {}
    # 1) db 條目先入（authoritative）
    for c in db_candidates:
        if reviewed_only and (c.get("status") or "") == "retired":
            continue
        key = _normalize_key(c["term"])
        if key not in seen:
            seen[key] = c

    # 2) analysis 條目：key 已存在 → 僅補全空欄位；不存在 → 新增
    for c in analysis_candidates:
        key = _normalize_key(c["term"])
        if key in seen:
            base = seen[key]
            for field in (
                "target",
                "reading",
                "aliases",
                "status",
                "type",
                "subtype",
                "gender",
                "note",
                "extra",
                "alias_to",
            ):
                if not base.get(field) and c.get(field):
                    base[field] = c[field]
            # db keep 優先（db 已設 keep=1 則保留）
            if base.get("keep", 0) == 0 and c.get("keep", 0) == 1:
                base["keep"] = 1
        else:
            if reviewed_only and not (
                c.get("target") or c.get("status") or c.get("keep", 0) == 1
            ):
                continue
            seen[key] = c

    # idx 來源：nlp_dict.manual.json ner 段
    idx_map = _load_manual_idx(run_dir)

    # 寫 CSV（15 欄 + idx + grep_count + no_db）
    csv_path = os.path.join(run_dir, filename)
    fieldnames = [
        "term",
        "target",
        "reading",
        "type",
        "subtype",
        "gender",
        "aliases",
        "note",
        "status",
        "extra",
        "alias_to",
        "keep",
        "idx",
        "grep_count",
        "no_db",
    ]
    # 預設按 grep_count 降序排列（高頻 term 優先）
    rows = []
    for key, c in seen.items():
        occs = idx_map.get(key, [])
        idx_str = ";".join(f"{ch}:{seg}:{oc}" for ch, seg, oc in occs)
        grep_count = _count_term_occurrences(c.get("term", ""), run_dir)
        rows.append(
            {
                "term": c.get("term", ""),
                "target": c.get("target", ""),
                "reading": c.get("reading", ""),
                "type": c.get("type", ""),
                "subtype": c.get("subtype", ""),
                "gender": c.get("gender", ""),
                "aliases": c.get("aliases", ""),
                "note": c.get("note", ""),
                "status": c.get("status", ""),
                "extra": c.get("extra", ""),
                "alias_to": c.get("alias_to", ""),
                "keep": c.get("keep", 0),
                "idx": idx_str,
                "grep_count": grep_count,
                "no_db": "",
            }
        )

    # 匯出 no-DB 兩類：未綁 anchor 的 no_db_terms（idx 空）+ 已綁 anchor 的
    # NER entry（idx 有值，no_db=true）
    manual_data = _read_json_safe(os.path.join(run_dir, "nlp_dict.manual.json"))
    if manual_data:
        # 未綁 anchor 的 no_db_terms → no_db=1, idx=""
        for claim in manual_data.get("no_db_terms") or []:
            if not isinstance(claim, dict):
                continue
            term = (claim.get("term") or "").strip()
            if not term:
                continue
            rows.append(
                {
                    "term": term,
                    "target": claim.get("target") or "",
                    "reading": claim.get("reading") or "",
                    "type": claim.get("type") or "TERM",
                    "subtype": claim.get("subtype") or "",
                    "gender": claim.get("gender") or "",
                    "aliases": claim.get("aliases") or "",
                    "note": claim.get("note") or "",
                    "status": claim.get("status") or "ok",
                    "extra": claim.get("extra") or "",
                    "alias_to": claim.get("alias_to") or "",
                    "keep": 0,
                    "idx": "",
                    "grep_count": 0,
                    "no_db": "1",
                }
            )
        # 已綁 anchor 的 NER entry（no_db=true）→ no_db=1, idx 有值
        for entry in manual_data.get("ner") or []:
            if not isinstance(entry, dict):
                continue
            if not entry.get("no_db"):
                continue
            surface = (entry.get("surface") or "").strip()
            if not surface:
                continue
            occs = entry.get("occurrences") or []
            idx_parts = []
            for occ in occs:
                if not isinstance(occ, dict):
                    continue
                ch = occ.get("chapter")
                seg = occ.get("segment")
                oc = occ.get("occurrence")
                if ch is None or seg is None or oc is None:
                    continue
                idx_parts.append(f"{ch}:{seg}:{oc}")
            idx_str = ";".join(idx_parts)
            if not idx_str:
                continue
            rows.append(
                {
                    "term": surface,
                    "target": entry.get("target") or "",
                    "reading": entry.get("reading") or "",
                    "type": entry.get("type") or "TERM",
                    "subtype": entry.get("subtype") or "",
                    "gender": entry.get("gender") or "",
                    "aliases": "",
                    "note": entry.get("note") or "",
                    "status": "ok",
                    "extra": entry.get("extra") or "",
                    "alias_to": entry.get("alias_to") or "",
                    "keep": 0,
                    "idx": idx_str,
                    "grep_count": 0,
                    "no_db": "1",
                }
            )

    rows.sort(key=lambda r: r["grep_count"], reverse=True)
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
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
