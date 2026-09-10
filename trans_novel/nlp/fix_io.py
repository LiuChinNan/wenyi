"""nlp-fix 匯出/匯入核心邏輯（從 cli.py 搬遷）。

同書 nlp-fix 記錄可匯出、可回放（跨 session / prompt 更新後）；
跨書只帶 term 斷言進對方候選池，不帶 occurrence。

搬遷自 cli.py 的 `_CANDIDATE_FIELDNAMES`、`_parse_idx_list`、
`_import_candidates`（→ `import_pack`）、`_merge_candidates_to_target`
（→ `merge_pack_to_candidates`）。

library 層例外：保留 `console.print` 警告輸出（原 cli 層行為），
cli.py 薄 wrapper 不再重複邏輯。
"""

from __future__ import annotations

import csv
import os
import re

from rich.console import Console

from ..glossary.export import _normalize_key
from ..glossary.review_loop import _apply_nlp_rerun, _write_selected_occurrences
from ..glossary.store import GlossaryTerm

__all__ = [
    "CANDIDATE_FIELDNAMES",
    "import_pack",
    "merge_pack_to_candidates",
    "parse_idx_list",
    "validate_pack_row",
]

console = Console()

#: 候選 CSV 14 欄位（與 ``export.export_candidates`` 同序，供 import 寫回一致）。
CANDIDATE_FIELDNAMES = [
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
    "no_db",
]


def parse_idx_list(idx: str) -> list[dict]:
    """解析候選 CSV 的 ``idx`` 欄位（``ch:seg:oc;ch:seg:oc``）→ occurrence 位點清單。

    每個位點 = ``{"chapter": ch, "segment": seg, "occurrence": oc}``；
    畸形片段（非 3 段 / 非整數）跳過，不炸。
    """
    out: list[dict] = []
    for part in idx.split(";"):
        part = part.strip()
        if not part:
            continue
        fields = part.split(":")
        if len(fields) != 3:
            continue
        try:
            ch, seg, oc = int(fields[0]), int(fields[1]), int(fields[2])
        except ValueError:
            continue
        out.append({"chapter": ch, "segment": seg, "occurrence": oc})
    return out


def validate_pack_row(row: dict) -> str | None:
    """免 store 的 pack 行校驗（no-DB 路徑專用）。

    校驗子集（design §2）：
    - 必填 source（term 非空）
    - 控制字元（source/target）
    - key-length（source/target ≤ 64）
    - pair target 規則（假名/々/括註）
    - type/gender 正規化
    - alias 切分去重
    - ``alias_to`` 非 self

    回傳 ``None`` = 合法；非 None = 機器可讀 rejection reason。
    """
    from ..glossary.store import (
        _MAX_TERM_LEN,
        _has_control_char,
        _normalize_term_type,
        get_pair_rules,
        validate_target_for_pair,
    )

    term = (row.get("term") or "").strip()
    if not term:
        return "missing_term"
    if _has_control_char(term):
        return "invalid_term_control_char"
    if len(term) > _MAX_TERM_LEN:
        return f"invalid_term_source_length:{len(term)}"

    target = row.get("target") or ""
    if _has_control_char(target):
        return "invalid_term_target_control_char"
    if len(target) > _MAX_TERM_LEN:
        return f"invalid_term_target_length:{len(target)}"

    # pair target 規則（假名/々/括註）
    pair = "ja->zh-TW"
    rules = get_pair_rules(pair)
    if rules is not None:
        reason = validate_target_for_pair(target, rules)
        if reason:
            return reason

    # type 正規化（白名單外 → TERM）
    _normalize_term_type(row.get("type") or "TERM")

    # alias 切分去重
    aliases_str = row.get("aliases") or ""
    seen: set[str] = set()
    for a in re.split(r"[,、|]", aliases_str):
        a = a.strip()
        if not a:
            continue
        if len(a) > _MAX_TERM_LEN:
            continue
        if _has_control_char(a):
            continue
        if a in seen:
            continue
        seen.add(a)

    # alias_to 非 self
    alias_to = (row.get("alias_to") or "").strip()
    if alias_to and alias_to == term:
        return "alias_to_self"

    return None


def import_pack(rows: list[dict], run_dir: str, gstore) -> tuple[int, int, int, int, int]:
    """同書回放：逐行處理 normal + no-DB 行。

    - normal 行：upsert glossary.db（``validate_term_claim`` 不繞過）+ 按 idx 重套 NER
    - no_db=1 行：不建 store，存 claim 到 ``no_db_terms``（無 idx）或 NER entry
      （有 idx），批末 rerender
    - DB-backed-wins collision：同 term 同時有 normal 與 no-DB 行 → normal 勝
    回傳 ``(upserted, ner_applied, no_db_claims, collisions, skipped)``；
    ``skipped`` = 校驗拒收（normal ValueError / pair rejected / no-DB validator
    失敗）的行數（prd：requested/applied/skipped/collision 可觀測）。
    """
    upserted = 0
    ner_applied = 0
    no_db_claims = 0
    collisions = 0
    skipped = 0

    # 預掃描：找出哪些 term 同時有 normal 與 no-DB 行（collision 判定）
    normal_terms: set[str] = set()
    nodb_terms: set[str] = set()
    for row in rows:
        term = (row.get("term") or "").strip()
        if not term:
            continue
        is_no_db = (row.get("no_db") or "").strip() == "1"
        if is_no_db:
            nodb_terms.add(term)
        else:
            normal_terms.add(term)
    collision_terms = normal_terms & nodb_terms

    # 讀取既有 no_db_terms（partial override 只讀同名 no-DB claim）
    from ..nlp.ledger import MANUAL_DICT_FILE, load_manual_dicts, write_manual_dicts
    manual_path = os.path.join(run_dir, MANUAL_DICT_FILE)
    manual = load_manual_dicts(manual_path)

    for row in rows:
        term = (row.get("term") or "").strip()
        if not term:
            skipped += 1  # 空 term 行無法定位，計 skipped（prd 可觀測）
            continue
        is_no_db = (row.get("no_db") or "").strip() == "1"

        if is_no_db:
            # no-DB 行：不建 store，存 claim
            if term in collision_terms:
                collisions += 1
                continue  # DB-backed wins：no-DB 行跳過
            # 校驗
            reason = validate_pack_row(row)
            if reason:
                console.print(f"[yellow]跳過無效 no-DB 術語行 {term!r}：{reason}[/]")
                skipped += 1
                continue
            idx_str = (row.get("idx") or "").strip()
            if idx_str:
                selected = parse_idx_list(idx_str)
                if selected:
                    # 有 anchor → 寫 NER entry（no_db=true）+ reviewed CSV
                    ner_applied += _write_nodb_occurrences(
                        run_dir,
                        term,
                        selected,
                        extra=row.get("extra") or "",
                        alias_to=row.get("alias_to") or "",
                        row=row,
                    )
                else:
                    _save_nodb_claim(manual_path, manual, row)
                    no_db_claims += 1
            else:
                # 無 anchor → 只存 claim
                _save_nodb_claim(manual_path, manual, row)
                no_db_claims += 1
            continue

        # normal 行：既有 DB 路徑
        aliases_str = row.get("aliases") or ""
        aliases = [a.strip() for a in re.split(r"[,、|]", aliases_str) if a.strip()]
        try:
            gt = GlossaryTerm(
                source=term,
                target=row.get("target") or "",
                reading=row.get("reading") or "",
                type=row.get("type") or "TERM",
                type_secondary=row.get("subtype") or "",
                gender=row.get("gender") or "",
                aliases=aliases,
                note=row.get("note") or "",
                status=row.get("status") or "ok",
                provenance="human",
            )
            existing = gstore.get_term(term)
            if existing is not None:
                # 冪等回放：已存在 SSOT 條目 → 跳過 validate 硬閘，直接 upsert
                validated = gt
            else:
                validated = gstore.validate_term_claim(gt, writer="manual")
            result = gstore.upsert_term(validated)
            if result == "rejected":
                console.print(f"[yellow]跳過被 pair 規則拒收的術語行 {term!r}[/]")
                skipped += 1
                continue
            gstore.set_keep(term, bool(int(row.get("keep") or 0)))
        except ValueError as error:
            console.print(f"[yellow]跳過無效術語行 {term!r}：{error}[/]")
            skipped += 1
            continue
        upserted += 1
        idx_str = (row.get("idx") or "").strip()
        if idx_str:
            selected = parse_idx_list(idx_str)
            if selected:
                ner_applied += _write_selected_occurrences(
                    run_dir,
                    term,
                    selected,
                    extra=row.get("extra") or "",
                    term_obj=validated,
                    alias_to=row.get("alias_to") or "",
                )

    # 寫回 no_db_terms（若有新 claim）
    if no_db_claims:
        write_manual_dicts(manual_path, manual)

    # 批末 rerender
    if run_dir and (ner_applied or no_db_claims):
        _apply_nlp_rerun(run_dir)

    return upserted, ner_applied, no_db_claims, collisions, skipped


def _save_nodb_claim(
    manual_path: str, manual: dict, row: dict
) -> None:
    """把 no-DB claim 寫入 ``no_db_terms``（partial override：同名 claim 覆蓋）。"""
    term = (row.get("term") or "").strip()
    claim = {
        "term": term,
        "target": row.get("target") or "",
        "reading": row.get("reading") or "",
        "type": row.get("type") or "TERM",
        "subtype": row.get("subtype") or "",
        "gender": row.get("gender") or "",
        "aliases": row.get("aliases") or "",
        "note": row.get("note") or "",
        "status": row.get("status") or "ok",
        "extra": row.get("extra") or "",
        "alias_to": row.get("alias_to") or "",
        "no_db": True,
    }
    # partial override：同名 claim 覆蓋
    terms = manual.setdefault("no_db_terms", [])
    for i, existing in enumerate(terms):
        if (existing.get("term") or "").strip() == term:
            terms[i] = claim
            return
    terms.append(claim)


def _write_nodb_occurrences(
    run_dir: str,
    term: str,
    selected: list[dict],
    *,
    extra: str = "",
    alias_to: str = "",
    row: dict,
) -> int:
    """no-DB 有 anchor 路徑：寫 NER entry（no_db=true）+ reviewed CSV。

    複用 ``_write_selected_occurrences`` 的 NER 寫入邏輯，但 term_obj 為
    從 row 構建的 ``GlossaryTerm``（非 DB 讀回）。
    """
    gt = GlossaryTerm(
        source=term,
        target=row.get("target") or "",
        reading=row.get("reading") or "",
        type=row.get("type") or "TERM",
        type_secondary=row.get("subtype") or "",
        gender=row.get("gender") or "",
        note=row.get("note") or "",
        status=row.get("status") or "ok",
        provenance="human",
    )
    written = _write_selected_occurrences(
        run_dir,
        term,
        selected,
        extra=extra,
        term_obj=gt,
        alias_to=alias_to,
    )
    # 標記 no_db=true 到 manual dict ner 條目
    from ..nlp.ledger import MANUAL_DICT_FILE, load_manual_dicts, write_manual_dicts
    manual_path = os.path.join(run_dir, MANUAL_DICT_FILE)
    manual = load_manual_dicts(manual_path)
    for entry in manual.get("ner") or []:
        if entry.get("surface") == term:
            entry["no_db"] = True
    write_manual_dicts(manual_path, manual)
    return written


def merge_pack_to_candidates(import_rows: list[dict], target_csv_path: str) -> int:
    """跨書模式：合併進目標書候選清單（不寫 db / 不標源文）。

    按 NFKC+casefold 歸一 ``term`` 為 key：導入行覆蓋既有行、新 term 追加；
    寫回與 ``export.export_candidates`` 同序的 14 欄 CSV（含 ``no_db``）。回傳導入行數。
    """
    merged: dict[str, dict] = {}
    if os.path.isfile(target_csv_path):
        with open(target_csv_path, encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                merged[_normalize_key(row.get("term") or "")] = row
    for row in import_rows:
        merged[_normalize_key(row.get("term") or "")] = row
    with open(target_csv_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CANDIDATE_FIELDNAMES)
        writer.writeheader()
        for row in merged.values():
            writer.writerow({col: (row.get(col) or "") for col in CANDIDATE_FIELDNAMES})
    return len(import_rows)
