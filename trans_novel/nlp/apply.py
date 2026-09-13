"""apply-nlp 渲染核心（SSOT）：manual dict NER → ``source_annotated``。

``cli._apply_nlp_impl``（apply-nlp 命令）與 ``glossary.review_loop.fix_all``
（人治術語閉環）共用同一渲染核心——禁止任何呼叫端自行複製渲染迴圈
（2026-09-02 check 修復：review_loop 初版複製了無轉義/無鎖/無 partial
offset 的舊邏輯，屬 SSOT 漂移）。
"""

from __future__ import annotations

import os

from ..pipeline.runstore import RunStore
from . import refine
from .ledger import MANUAL_DICT_FILE, load_manual_dicts

__all__ = ["apply_manual_ner", "load_manual_ner_entries"]


def load_manual_ner_entries(run_dir: str) -> list[dict]:
    """載入 manual dict ner 條目並過濾可渲染項（surface/label/occurrences 齊全）。

    畸形 manual dict 拋 ``ValueError``（caller 決定 exit code / 靜默退化）。
    """
    manual_path = os.path.join(run_dir, MANUAL_DICT_FILE)
    manual = load_manual_dicts(manual_path)
    return [
        entry
        for entry in (manual.get("ner") or [])
        if entry.get("surface") and entry.get("label") and entry.get("occurrences")
    ]


def apply_manual_ner(
    store: RunStore,
    entries: list[dict],
    *,
    targets: list[int] | None = None,
) -> int:
    """全量重寫 chapters ``source_annotated``（manual dict NER 的精確投影）。

    - ``targets=None`` → manifest 全章；否則只渲染指定章。
    - 有命中的段渲染 ``<X-NER type="..." ...>surface</X-NER>``；其餘所有段
      清空 ``source_annotated``（主上刪除 NER 後舊標籤必須消失）。
    - 渲染結果等於 source（無實際標註）→ 視為無標註，清空。
    - 保真守則：join/offset 驗證失敗 → 跳過該 occurrence（不靜默錯標）。
    - 交叉/等長 NER 重疊 → ``ValueError``（交人工 nlp fix 消歧，不靜默丟失）。

    回傳渲染段數。caller owns ``store.lock()`` 語意——本函式內部取鎖。
    """
    if targets is None:
        manifest = store.load_manifest()
        targets = [item["index"] for item in manifest.get("chapters", [])]
    total_segments = 0
    with store.lock():
        for ci in targets:
            try:
                chapter_obj = store.load_chapter(ci)
            except (OSError, ValueError, KeyError, TypeError):
                continue
            sidecar = store.load_nlp_chapter(ci)
            segs_by_index = (
                {s.get("index"): s for s in (sidecar.get("segments") or [])} if sidecar else {}
            )
            per_seg: dict[int, list[tuple[int, int, str]]] = {}
            for entry in entries:
                for occ in entry.get("occurrences", []):
                    if occ.get("chapter") != ci:
                        continue
                    seg_index = occ.get("segment")
                    occurrence = occ.get("occurrence")
                    seg_obj = next(
                        (s for s in chapter_obj.segments if s.index == seg_index), None
                    )
                    if seg_obj is None:
                        continue
                    sidecar_seg = segs_by_index.get(seg_index)
                    if sidecar_seg is None:
                        continue
                    span = refine.locate_surface_span(
                        list(sidecar_seg.get("tok") or []),
                        seg_obj.source,
                        entry.get("tokens") or [],
                        entry.get("surface") or "",
                        occurrence,
                        surface_offset=entry.get("surface_offset"),
                    )
                    if span is None:
                        continue  # 保真守則：join/offset 驗證任一失敗 → 跳過該 occurrence
                    abs_off, end_off = span
                    surface = entry["surface"]
                    # X-NER 新 schema：type 自 entry.type/subtype 派生，
                    # gender/extra/alias-to 空則省略（design §3.2）。
                    type_val = entry.get("type") or entry.get("label") or ""
                    if entry.get("subtype"):
                        type_val = f"{type_val}/{entry['subtype']}"
                    attrs: list[str] = []
                    if type_val:
                        attrs.append(f"type={refine.escape_ner_attr(type_val)}")
                    if entry.get("gender"):
                        attrs.append(f"gender={refine.escape_ner_attr(entry['gender'])}")
                    if entry.get("extra"):
                        attrs.append(f"extra={refine.escape_ner_attr(entry['extra'])}")
                    if entry.get("alias_to"):
                        attrs.append(f"alias-to={refine.escape_ner_attr(entry['alias_to'])}")
                    attr_str = " ".join(attrs)
                    tagged = (
                        f"<X-NER {attr_str}>{refine.escape_ner_text(surface)}</X-NER>"
                    )
                    per_seg.setdefault(seg_index, []).append(
                        (abs_off, end_off, tagged)
                    )
            # 全面重写：有命中的段渲染新格式；其餘所有段清空 source_annotated
            # （主上刪除 NER 後舊標籤必須消失，translator 回退原始 source）。
            for seg_obj in chapter_obj.segments:
                if not seg_obj.source:
                    seg_obj.source_annotated = None
                    continue
                replacements = per_seg.get(seg_obj.index)
                if not replacements:
                    seg_obj.source_annotated = None
                    continue
                rendered = refine.render_source_annotated(seg_obj.source, replacements)
                # 渲染結果等於 source（無實際標註）→ 視為無標註，清空。
                if rendered != seg_obj.source:
                    seg_obj.source_annotated = rendered
                    total_segments += 1
                else:
                    seg_obj.source_annotated = None
            store.save_chapter(chapter_obj)
    return total_segments
