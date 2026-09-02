"""人治術語閉環：fix_all 7 參數 + retire_unreviewed。

`fix_all` 是 keyword-only 入口：對單一 term 執行 7 參數（term/type/subtype/
note/gender/extra/alias_to）→ `validate_term_claim(writer="manual")` →
`upsert_term` + `set_keep(1)`（alias_to 時 canonical 條目同時 keep=1）+
`upsert_canonical_alias`（三閘：控字元 / self-alias / canonical 已存在）+
選集 occurrences → `nlp_dict.manual.json` ner 段（複用 fix-nlp 的
`collect_surface_variants` 型態機制）+ `ner_candidates.csv` reviewed=true 行
→ apply-nlp 全量重寫 `source_annotated`（共用 `nlp.apply.apply_manual_ner`
SSOT，2026-09-02 check：禁止複製渲染迴圈）。

`retire_unreviewed` 把 `keep=0` 剩餘全 `retire_term` 軟刪。

**target 語意（design「target 查 DB 直讀，無快照」）**：term 已存在 → 沿用
DB 既有 target（不覆寫、不製造 conflict）；新 term → 空 target 走 manual
`source_only` 路徑（§1.8.4.7：空 target 僅 manual 允許），譯法由
`glossary-set` / `glossary-refine` 後補。**禁止** `target=term`（日文
surface 寫進 target = 假名閘拒收 / 污染 SSOT）。
"""

from __future__ import annotations

import os
import unicodedata
from dataclasses import dataclass

from .store import GlossaryStore, GlossaryTerm

__all__ = ["FixResult", "fix_all", "retire_unreviewed"]

#: gender 值域（與 store.set_term_field 同一契約，glossary-guidelines §1.9.2）。
_VALID_GENDERS = ("男", "女", "未知")


@dataclass
class FixResult:
    """fix_all 回傳結果。"""

    source: str
    upsert_result: str
    keep_set: bool
    canonical_updated: bool
    occurrences_written: int


def fix_all(
    store: GlossaryStore,
    *,
    term: str,
    type: str = "",
    subtype: str = "",
    note: str = "",
    gender: str = "",
    extra: str = "",
    alias_to: str = "",
    label: str = "",
    selected: list[dict] | None = None,
    run_dir: str | None = None,
) -> FixResult:
    """7 參數對 `GlossaryTerm` 欄，`alias_to` 指 canonical 名。

    - `validate_term_claim(writer="manual")` 收斂入庫（type 白名單歸一 +
      target pair 規則 + alias 清洗）
    - `upsert_term` 寫入/更新（target 查 DB 直讀：既有沿用、新 term 走
      `source_only`）
    - `set_keep(term, 1)` 標 reviewed；`alias_to` 時 canonical 條目同時
      `set_keep(1)`（prd「both keep=1 not retired」）
    - `alias_to` 非空時 `upsert_canonical_alias`（三閘）
    - `selected` + `run_dir` 非空時：寫 `nlp_dict.manual.json` ner 段 +
      `ner_candidates.csv` reviewed=true 行（僅選集，per-occurrence）
    - `run_dir` 非空時觸發 apply-nlp 全量重寫 `source_annotated`（冪等）

    違約（超長/控制字元/假名 target/gender 非法/label 非法）拋 `ValueError`
    （CLI 層轉 Exit 2，與 glossary-set 契約一致）。
    """
    if gender and gender not in _VALID_GENDERS:
        raise ValueError(f"invalid_gender:{gender}")

    # target 查 DB 直讀（design 契約）：既有沿用、新 term 空 target →
    # validate_term_input(manual) 轉 status=source_only。
    existing = store.get_term(term)
    gt = GlossaryTerm(
        source=term,
        target=existing.target if existing is not None else "",
        reading=existing.reading if existing is not None else "",
        type=type or "TERM",
        type_secondary=subtype,
        gender=gender,
        note=note,
        status=existing.status if existing is not None else "ok",
        provenance="human",
    )

    # validate_term_claim（manual 路徑，無 source_evidence）
    validated = store.validate_term_claim(gt, writer="manual")

    # upsert_term + set_keep(1)
    result = store.upsert_term(validated)
    keep_set = store.set_keep(term, True)

    # alias_to → canonical 簇（三閘）+ canonical 條目 both keep=1
    canonical_updated = False
    if alias_to:
        canonical_updated = upsert_canonical_alias(run_dir, term, alias_to)
        if canonical_updated and store.get_term(alias_to) is not None:
            store.set_keep(alias_to, True)

    # 選集 occurrences → manual dict ner 段 + ner_candidates.csv reviewed 行
    occurrences_written = 0
    if selected and run_dir:
        occurrences_written = _write_selected_occurrences(
            run_dir,
            term,
            selected,
            label=label or validated.type,
            extra=extra,
        )

    # apply-nlp 全量重寫 source_annotated（冪等；畸形 manual dict 靜默退化
    # ——library 層不印 console，不讓渲染失敗回滾已寫入的 glossary 狀態）
    if run_dir:
        _apply_nlp_rerun(run_dir)

    return FixResult(
        source=term,
        upsert_result=result,
        keep_set=keep_set,
        canonical_updated=canonical_updated,
        occurrences_written=occurrences_written,
    )


def upsert_canonical_alias(run_dir: str | None, alias: str, canonical: str) -> bool:
    """三閘：控字元 / self-alias / canonical 必須已存在 canonical.json 簇。

    寫入語意 = `canonical edit`（cli.py）同源：`canon_map[alias]=canonical`
    + `aliases+=[alias]` + 目標條目 `manual=True` + 從其他簇移除該 alias
    （一 alias 只屬一簇）。原子寫（`RunStore.save_canonical`）。

    回傳是否寫入；三閘任一失敗 → False（不寫、不拋）。
    """
    # 閘 1：控字元
    if any(unicodedata.category(ch) == "Cc" for ch in alias):
        return False
    # 閘 2：self-alias
    if alias == canonical:
        return False
    # 閘 3：canonical 必須已存在 canonical.json 簇（同批 candidate 已歸一）
    if not run_dir:
        return False
    runstore = _get_runstore(run_dir)
    if runstore is None:
        return False
    canon = runstore.load_canonical()
    if not canon:
        return False
    # canonical 落點以 canonical.json 實際簇為準（非 glossary type 推測——
    # 2026-09-02 check 修：glossary type=PERSON 但簇在 terms 時舊邏輯誤判不存在）
    field_name = next(
        (
            grp
            for grp in ("characters", "terms")
            if canonical in (canon.get(grp) or {})
            and isinstance((canon.get(grp) or {}).get(canonical), dict)
        ),
        None,
    )
    if field_name is None:
        return False

    # 從其他簇移除該 alias（一 alias 只屬一簇；canonical edit 同語意）
    for grp in ("characters", "terms"):
        for name, entry in (canon.get(grp) or {}).items():
            if not isinstance(entry, dict):
                continue
            if name != canonical and alias in (entry.get("aliases") or []):
                entry["aliases"] = [a for a in entry["aliases"] if a != alias]

    # 寫入：aliases += [alias] + manual=True
    entry = canon[field_name][canonical]
    if alias not in (entry.get("aliases") or []):
        entry["aliases"] = (entry.get("aliases") or []) + [alias]
    entry["manual"] = True
    runstore.save_canonical(canon)
    return True


def _write_selected_occurrences(
    run_dir: str,
    term: str,
    selected: list[dict],
    *,
    label: str,
    extra: str = "",
) -> int:
    """把選集 occurrence 寫入 `nlp_dict.manual.json` ner 段 + `ner_candidates.csv`。

    manual dict 條目複用 fix-nlp 同一型態機制（`refine.collect_surface_variants`：
    tokens = minimal covering 錯切窗口、tags = BMESO、partial 帶
    `surface_offset`），僅保留**人選**的 occurrences（prd：選 1,2,3,5 →
    manual_dict 3 條）；同 tokens+offset 既有條目合併 occurrence 清單、
    tags 衝突 manual-over-generated 保留既有。

    csv 行（reviewed SSOT）僅寫選集行（reviewed=true，per-occurrence，
    design P2-1），經 `ledger.merge_ner_candidates_rows` 防覆寫其他 surface。
    回傳寫入選集行數。
    """
    from ..nlp import ledger, refine

    # label 閘門前移（早退）：BMESO 標籤合法才掃全書
    if not refine.is_valid_ner_tag(f"S-{label}"):
        raise ValueError(f"invalid_ner_label:{label}")

    runstore = _get_runstore(run_dir)
    if runstore is None:
        return 0

    # 全書掃描型態（與 fix-nlp 同一 tokens/tags 源；缺 sidecar 章跳過）
    chapters: list = []
    sidecars: list[dict] = []
    for item in runstore.load_manifest().get("chapters", []):
        ci = int(item["index"])
        try:
            chapters.append(runstore.load_chapter(ci))
        except (OSError, ValueError, KeyError, TypeError):
            continue
        sidecar = runstore.load_nlp_chapter(ci)
        if sidecar is not None:
            sidecars.append(sidecar)
    variants = refine.collect_surface_variants(chapters, sidecars, term)

    selected_keys = {
        (int(sel["chapter"]), int(sel["segment"]), int(sel["occurrence"])) for sel in selected
    }
    manual_path = os.path.join(run_dir, ledger.MANUAL_DICT_FILE)
    manual = ledger.load_manual_dicts(manual_path)
    by_key = {
        (tuple(item["tokens"]), item.get("surface_offset", 0)): item
        for item in (manual["ner"] or [])
    }
    csv_rows: list[dict] = []
    matched_keys: set[tuple[int, int, int]] = set()
    for variant in variants:
        occs = [
            occ
            for occ in variant["occurrences"]
            if (occ["chapter"], occ["segment"], occ["occurrence"]) in selected_keys
        ]
        if not occs:
            continue
        tokens = variant["tokens"]
        key = (tuple(tokens), variant.get("surface_offset", 0))
        prior = by_key.get(key)
        if prior is not None:
            # 同型態既有條目：合併選集 occurrences；tags 衝突保留既有（manual
            # 白名單為最高權威，fix-nlp 同語意）。
            existing_occ = {
                (o["chapter"], o["segment"], o["occurrence"])
                for o in (prior.get("occurrences") or [])
            }
            merged = list(prior.get("occurrences") or [])
            for occ in occs:
                k3 = (occ["chapter"], occ["segment"], occ["occurrence"])
                if k3 not in existing_occ:
                    merged.append(occ)
            prior["occurrences"] = merged
            # 既有無 offset 完整項遇 offset=0 partial 同鍵碰撞 → 升級補
            # surface_offset（partial 才正確 render-only；fix-nlp 同語意，
            # 2026-08-16 復審契約）。
            if variant.get("is_partial") and "surface_offset" not in prior:
                prior["surface_offset"] = variant["surface_offset"]
            row_extra = prior.get("extra") or ""
        else:
            entry = {
                "tokens": tokens,
                "tags": refine.bmeso_tags_for_surface(label, len(tokens)),
                "surface": term,
                "label": label,
                "occurrences": occs,
                "extra": extra,
            }
            if variant.get("is_partial"):
                entry["surface_offset"] = variant["surface_offset"]
            manual["ner"] = list(manual["ner"] or []) + [entry]
            by_key[key] = entry
            row_extra = extra
        for occ in occs:
            matched_keys.add((occ["chapter"], occ["segment"], occ["occurrence"]))
            csv_rows.append(
                {
                    "chapter": occ["chapter"],
                    "segment": occ["segment"],
                    "occurrence": occ["occurrence"],
                    "surface": term,
                    "label": label,
                    "reviewed": True,
                    "extra": row_extra,
                }
            )
    ledger.write_manual_dicts(manual_path, manual)

    # csv reviewed SSOT：先移除本 surface 同位點旧行（以選集行取代），再合併
    # 追加（其他 surface 的行原樣保留——多面修正不互相覆寫）。
    csv_path = os.path.join(run_dir, "ner_candidates.csv")
    kept = [
        row
        for row in ledger.read_ner_candidates_csv(csv_path)
        if not (
            row.get("surface") == term
            and (row["chapter"], row["segment"], row["occurrence"]) in selected_keys
        )
    ]
    ledger.write_ner_candidates_csv(csv_path, ledger.merge_ner_candidates_rows(kept, csv_rows))
    return len(matched_keys)


def _apply_nlp_rerun(run_dir: str) -> None:
    """觸發 apply-nlp 全量重寫 source_annotated（共用 `nlp.apply` SSOT，冪等）。

    library 層失敗靜默退化（OSError/ValueError）——fix 的 glossary 寫入不回滾。
    """
    from ..nlp.apply import apply_manual_ner, load_manual_ner_entries

    runstore = _get_runstore(run_dir)
    if runstore is None:
        return
    try:
        entries = load_manual_ner_entries(run_dir)
    except ValueError:
        return
    try:
        apply_manual_ner(runstore, entries)
    except (OSError, ValueError, KeyError, TypeError):
        return


def retire_unreviewed(store: GlossaryStore) -> int:
    """把 `keep=0` 剩餘全 `retire_term` 軟刪（status='retired'）。

    全拒 term 亦退。回傳被退行數。
    """
    count = 0
    for term in store.all_terms():
        if term.status == "retired":
            continue
        if not term.keep:
            if store.retire_term(term.source, note_append="retired_unreviewed"):
                count += 1
    return count


def _get_runstore(run_dir: str):
    """從 run_dir 載入 RunStore（create=False）；目錄缺失回 None。"""
    from ..pipeline.runstore import RunStore

    if not os.path.isdir(run_dir):
        return None
    return RunStore(run_dir, create=False)
