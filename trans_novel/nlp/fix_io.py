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
]

console = Console()

#: 候選 CSV 13 欄位（與 ``export.export_candidates`` 同序，供 import 寫回一致）。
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


def import_pack(rows: list[dict], run_dir: str, gstore) -> tuple[int, int]:
    """同書回放：逐行 upsert glossary.db（``validate_term_claim`` 不繞過）+ 按 idx 重套 NER。

    - 每行建 ``GlossaryTerm``（13 欄 → 字段映射，aliases 按 ``，、|`` 拆清單）
    - ``idx`` 非空 → 解析位點清單，經 ``_write_selected_occurrences`` 重套 NER
      （reentrant：重跑結果一致）
    回傳 ``(upserted, ner_applied)``。
    """
    upserted = 0
    ner_applied = 0
    for row in rows:
        term = (row.get("term") or "").strip()
        if not term:
            continue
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
            validated = gstore.validate_term_claim(gt, writer="manual")
            result = gstore.upsert_term(validated)
            if result == "rejected":
                console.print(f"[yellow]跳過被 pair 規則拒收的術語行 {term!r}[/]")
                continue
            gstore.set_keep(term, bool(int(row.get("keep") or 0)))
        except ValueError as error:
            console.print(f"[yellow]跳過無效術語行 {term!r}：{error}[/]")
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
    if run_dir and ner_applied:
        _apply_nlp_rerun(run_dir)
    return upserted, ner_applied


def merge_pack_to_candidates(import_rows: list[dict], target_csv_path: str) -> int:
    """跨書模式：合併進目標書候選清單（不寫 db / 不標源文）。

    按 NFKC+casefold 歸一 ``term`` 為 key：導入行覆蓋既有行、新 term 追加；
    寫回與 ``export.export_candidates`` 同序的 13 欄 CSV。回傳導入行數。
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
