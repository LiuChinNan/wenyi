"""人治術語閉環：fix_all 7 參數 + retire_unreviewed。

`fix_all` 是 keyword-only 入口：對單一 term 執行 7 參數（term/type/subtype/
note/gender/extra/alias_to）→ `validate_term_claim(writer="manual")` →
`upsert_term` + `set_keep(1)`（alias_to 時 canonical 條目同時 keep=1）+
`set_canonical_mapping`（canonical.json 衝突/未註冊拋 `ValueError(tip)`）+
選集 occurrences → `nlp_dict.manual.json` ner 段（複用
`refine.collect_surface_variants` 型態機制）+ `ner_candidates.csv` reviewed=true 行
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
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass

from ..pipeline import character_identity
from .store import GlossaryStore, GlossaryTerm

__all__ = [
    "FixResult",
    "build_canonical_update",
    "fix_all",
    "retire_unreviewed",
    "set_canonical_mapping",
]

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
    selected: list[dict] | None = None,
    run_dir: str | None = None,
    target: str = "",
    reading: str = "",
    aliases: str = "",
    status: str = "",
    provenance: str = "human",
    canonical: bool = False,
) -> FixResult:
    """超集 fix_all：7 參數 + `target`/`reading`/`aliases`/`status`/`provenance`。

    - `validate_term_claim(writer="manual")` 收斂入庫（type 白名單歸一 +
      target pair 規則 + alias 清洗）
    - `upsert_term` 寫入/更新（**partial override**：提供欄位覆蓋 DB 原值、
      未提供保留原值；新 term 空 target 走 `source_only`）
    - `set_keep(term, 1)` 標 reviewed；`alias_to` 時 canonical 條目同時
      `set_keep(1)`（prd「both keep=1 not retired」）
    - `canonical` 自為 master / `alias_to` 指向 master：經 `set_canonical_mapping`
      寫 canonical.json（衝突/未註冊拋 `ValueError(tip)`）+ glossary.db
      `aliases` 雙寫（受信源，`merge_absorb` 去重）
    - `selected` + `run_dir` 非空時：寫 `nlp_dict.manual.json` ner 段 +
      `ner_candidates.csv` reviewed=true 行（僅選集，per-occurrence）
    - `run_dir` 非空時觸發 apply-nlp 全量重寫 `source_annotated`（冪等）

    超集欄位語意：
    - `target`/`reading`/`status`：提供則覆蓋 DB 原值，未提供保留原值
      （partial override）；新 term 未提供時用預設（target=""、reading=""、
      status="ok"）。
    - `aliases`：以 `，、|` 分隔成清單（提供則覆蓋、未提供保留 DB 原 aliases）。
    - `provenance`：預設 "human"。
    - NER label 由 glossary `type`/`subtype` 派生（`type/subtype` 或 `type`），
      不再接受 `label`/`to`/`tag` 覆寫參數（design §3.2）。

    違約（超長/控制字元/假名 target/gender 非法/label 非法）拋 `ValueError`
    （CLI 層轉 Exit 2，與 glossary-set 契約一致）。
    """
    if gender and gender not in _VALID_GENDERS:
        raise ValueError(f"invalid_gender:{gender}")
    # 互斥檢查前置：任何 DB 寫入（upsert/set_keep）前先擋，避免半寫狀態。
    if canonical and alias_to:
        raise ValueError("--canonical 与 --alias-to 互斥")

    # partial override：提供欄位覆蓋 DB 原值、未提供保留原值；新 term 用預設。
    existing = store.get_term(term)
    parsed_aliases = (
        [a.strip() for a in re.split(r"[,、|]", aliases) if a.strip()] if aliases else []
    )
    gt = GlossaryTerm(
        source=term,
        target=target if target else (existing.target if existing is not None else ""),
        reading=reading if reading else (existing.reading if existing is not None else ""),
        type=type if type else (existing.type if existing is not None else "TERM"),
        type_secondary=subtype
        if subtype
        else (existing.type_secondary if existing is not None else ""),
        gender=gender if gender else (existing.gender if existing is not None else ""),
        note=note if note else (existing.note if existing is not None else ""),
        aliases=parsed_aliases if aliases else (existing.aliases if existing is not None else []),
        # B（2026-09-20）：manual fix 是最高優先 SSOT，未給 --status 即強制 ok 覆寫 db
        # 原值（含 conflict→ok），與 --no-db 路徑（`status or "ok"`）行為對齊。
        status=status if status else "ok",
        provenance=provenance if provenance else "human",
    )

    # validate_term_claim（manual 路徑，無 source_evidence）
    validated = store.validate_term_claim(gt, writer="manual")

    # plain-fix 守門：無 --canonical 也無 --alias-to 但 term 已是某 master 的 alias
    # → 報錯提示加 --canonical（旋轉提升）
    if not (canonical or alias_to) and run_dir:
        _rs = _get_runstore(run_dir)
        if _rs is not None:
            if _derive_canonical_type(type) == "character":
                # R3：character 的 alias 關係在 analysis.json（非 canonical.json）
                _analysis = _rs.load_analysis()
                _owner = character_identity.find_character_master(_analysis, term)
                if _owner is not None and _owner != term:
                    raise ValueError(
                        f"『{term}』已是 character master『{_owner}』的 alias。"
                        f"若要将它提升为 master，运行：nlp-fix fix {term} --type {type or 'PERSON'} --canonical"
                    )
            else:
                _canon = _rs.load_canonical()
                if _canon:
                    _owner = _find_master_of_alias(_canon, term)
                    if _owner is not None:
                        raise ValueError(
                            f"『{term}』已是 canonical master『{_owner}』的 alias。"
                            f"若要将它提升为 master，运行：nlp-fix fix {term} --type {type or 'TERM'} --canonical"
                        )

    # P1-b：canonical 驗證先於 DB 寫入——build_canonical_update 純函數
    # 先跑（衝突/未註冊即拋），通過後才做 DB 寫入 + save_canonical。
    # 避免「term 已 keep=1 但 canonical.json 未寫」的半寫狀態。
    built_canon = None
    runstore = None
    derived_type = _derive_canonical_type(type)
    is_character = derived_type == "character"
    if (canonical or alias_to) and run_dir:
        runstore = _get_runstore(run_dir)
        if runstore is not None:
            if is_character:
                # R3：PERSON/CHARACTER 走 analysis.json（character_identity helper），
                # 不寫 canonical.json。
                analysis = runstore.load_analysis() or {"characters": []}
                # R9：僅提供有值欄位——空串不得清空既有 master 記錄欄位
                char_fields = {
                    k: v
                    for k, v in {
                        "gender": gt.gender,
                        "target": gt.target,
                        "note": gt.note,
                    }.items()
                    if isinstance(v, str) and v.strip()
                }
                if canonical:
                    character_identity.upsert_character_master(
                        analysis, term, char_fields, fill_missing_only=True
                    )
                else:
                    # strict gate：alias-to 的 master 必須已在 analysis.json 註冊（R3）
                    char_index = character_identity.load_character_index(analysis)
                    if alias_to not in char_index:
                        raise ValueError(
                            f"character master『{alias_to}』尚未注册进 analysis.json。"
                            f"先运行：nlp-fix fix {alias_to} --type {type or 'PERSON'} --canonical"
                        )
                    character_identity.attach_character_alias(analysis, term, alias_to, char_fields)
                runstore.save_analysis(analysis)
            else:
                canon = runstore.load_canonical() or {
                    "version": 1,
                    "characters": {},
                    "terms": {},
                    "conflicts": [],
                }
                if canonical:
                    built_canon = build_canonical_update(canon, term, term, derived_type)
                else:
                    built_canon = build_canonical_update(canon, term, alias_to, derived_type)

    # upsert_term（manual 路徑：顯式覆寫，不走 extractor 衝突保護）+ set_keep(1)
    result = store.upsert_term(validated, manual=True)
    keep_set = store.set_keep(term, True)

    # B（2026-09-20）：manual（provenance=human，含 web channel）fix 即權威裁定，
    # 一併關閉該詞未決衝突日誌（冪等；無衝突則 no-op），一條命令徹底解 conflict。
    if provenance == "human":
        store.mark_conflicts_resolved(term)

    # glossary.db aliases 雙寫（受信源）
    canonical_updated = False
    if is_character and (canonical or alias_to) and runstore is not None:
        # character 路徑：analysis.json 已在上方寫入（R3）
        canonical_updated = True
    if canonical:
        if built_canon is not None and runstore is not None:
            runstore.save_canonical(built_canon)
            canonical_updated = True
    elif alias_to:
        if built_canon is not None and runstore is not None:
            runstore.save_canonical(built_canon)
            canonical_updated = True
        canonical_entry = store.get_term(alias_to)
        if canonical_entry is not None:
            store.merge_absorb(alias_to, aliases=[term])
            store.set_keep(alias_to, True)

    # 選集 occurrences → manual dict ner 段 + ner_candidates.csv reviewed 行
    occurrences_written = 0
    if selected and run_dir:
        # 讀回 partial override 後合併的完整 GlossaryTerm，套用到 NER 標註。
        full_term = store.get_term(term)
        occurrences_written = _write_selected_occurrences(
            run_dir,
            term,
            selected,
            extra=extra,
            term_obj=full_term,
            alias_to=alias_to,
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


def _cluster_of_source(canon: dict, source: str) -> str | None:
    """掃描 characters 再 terms，source 是 key 或任一 entry.aliases 成員 → 回該簇名，否則 None。"""
    for grp in ("characters", "terms"):
        cluster = canon.get(grp) or {}
        if source in cluster:
            return grp
        for name, entry in cluster.items():
            if isinstance(entry, dict) and source in (entry.get("aliases") or []):
                return grp
    return None


def _find_master_of_alias(canon: dict, source: str) -> str | None:
    """回 source 所屬的 master 名（僅 alias 情形，不含 source 本身是 key）。"""
    for grp in ("characters", "terms"):
        for name, entry in (canon.get(grp) or {}).items():
            if isinstance(entry, dict) and source in (entry.get("aliases") or []):
                return name
    return None


def build_canonical_update(
    canon: dict,
    source: str,
    canonical_name: str,
    type_: str = "auto",
    *,
    error_on_conflict: bool = True,
    require_registered: bool = True,
    extra_aliases: Iterable[str] = (),
) -> dict:
    """記憶體原地變換（in-place）；canonical 操作語意為 move/re-parent，不 delete。

    - self-master 且 source 已是別 master 的 alias → 旋轉提升（promotion/rotation）：
      新 master = source；其 aliases =（舊 master 的其餘 alias 們）+ 舊 master 本身。
    - alias-to 且 source 本身是 master key（H1）→ MOVE 不 DELETE：
      把 source 從原簇移除 key，其 aliases 搬到目標 master。
    - `type_="auto"` 且 `require_registered=False`（H2）→ 按 source 當前所在簇推斷 field。
    - alias-to 允許搬移：source 已是別 master 的 alias → 從舊 master 移除、掛到 target（不再報衝突）；self-master 走旋轉提升（不經衝突閘）。

    回傳更新後的 canon dict（同物件，已原地修改）。
    """
    # 閘 1：控字元
    if any(unicodedata.category(ch) == "Cc" for ch in source):
        if error_on_conflict:
            raise ValueError(f"source 含控制字元: {source!r}")
        return canon

    is_alias_to = source != canonical_name

    # 決定 field_name
    if is_alias_to and require_registered:
        # alias-to 嚴格模式：master 必須已註冊在 canonical.json 某簇
        field_name = next(
            (
                grp
                for grp in ("characters", "terms")
                if canonical_name in (canon.get(grp) or {})
                and isinstance((canon.get(grp) or {}).get(canonical_name), dict)
            ),
            None,
        )
        if field_name is None:
            raise ValueError(
                f"canonical master『{canonical_name}』尚未注册进 canonical.json。"
                f"先运行：nlp-fix fix {canonical_name} --canonical"
            )
    elif is_alias_to and not require_registered:
        # canonical edit 路徑：type_=auto → 按 source 當前所在簇推斷（H2）
        if type_ == "auto":
            field_name = _cluster_of_source(canon, source) or "terms"
        else:
            derived = _derive_canonical_type(type_)
            field_name = "characters" if derived == "character" else "terms"
    else:
        # self-master（source == canonical_name）
        if type_ == "auto":
            field_name = _cluster_of_source(canon, source) or "terms"
        else:
            derived = _derive_canonical_type(type_)
            field_name = "characters" if derived == "character" else "terms"

    # 提升偵測（僅 self-master）：source 已是某 master 的 alias → 旋轉
    # 注意：promote_from == canonical_name 時是 self-alias（冪等），不需旋轉
    promote_from: str | None = None
    promote_grp: str | None = None
    promote_entry: dict | None = None
    if not is_alias_to:
        for grp in ("characters", "terms"):
            for name, entry in (canon.get(grp) or {}).items():
                if name == canonical_name:
                    continue  # self-alias（冪等），不觸發旋轉
                if isinstance(entry, dict) and source in (entry.get("aliases") or []):
                    promote_from = name
                    promote_grp = grp
                    promote_entry = entry
                    break
            if promote_from is not None:
                break

    # 從其他簇 + 同簇其他 master 移除該 source（一 alias 只屬一 master）
    other_field = "terms" if field_name == "characters" else "characters"
    for grp in (field_name, other_field):
        for name, entry in (canon.get(grp) or {}).items():
            if not isinstance(entry, dict):
                continue
            if name != canonical_name and source in (entry.get("aliases") or []):
                entry["aliases"] = [a for a in entry["aliases"] if a != source]

    # H1 move：source 本身是 master key（同簇）→ 收集其 aliases 到 moved_children，再移除 key
    moved_children: list[str] = []
    target_cluster = canon.get(field_name) or {}
    if source in target_cluster and source != canonical_name:
        entry_src = target_cluster[source]
        if isinstance(entry_src, dict):
            moved_children = list(entry_src.get("aliases") or [])
        del target_cluster[source]

    # 取/建目標 entry
    if is_alias_to and require_registered:
        entry = canon[field_name][canonical_name]
    else:
        entry = canon.setdefault(field_name, {}).setdefault(
            canonical_name,
            {"aliases": [], "manual": False},
        )

    # 組 new_aliases
    new_aliases: list[str] = list(entry.get("aliases") or [])
    # R4：self-alias 排除——source 即 master 名時不進自己的 alias 清單
    if source != canonical_name and source not in new_aliases:
        new_aliases.append(source)

    # 提升（rotation）：舊 master 降為純 alias，其其餘 aliases + 舊 master 名 加入
    # 僅當 promote_from != canonical_name 時執行（self-alias 冪等不旋轉）
    if (
        promote_from is not None
        and promote_grp is not None
        and promote_entry is not None
        and promote_from != canonical_name
    ):
        # 此時 promote_entry["aliases"] 已不含 source（上方迴圈已移除）
        canon[promote_grp].pop(promote_from, None)
        for a in (promote_entry.get("aliases") or []):
            if a not in new_aliases:
                new_aliases.append(a)
        if promote_from not in new_aliases:
            new_aliases.append(promote_from)

    # H1：加 moved_children（去重）
    for a in moved_children:
        if a not in new_aliases:
            new_aliases.append(a)

    # extra_aliases（canonical edit --alias 路徑）
    for alias in extra_aliases:
        if any(unicodedata.category(ch) == "Cc" for ch in alias):
            if error_on_conflict:
                raise ValueError(f"alias 含控制字元: {alias!r}")
            continue
        if alias == canonical_name:
            continue
        if alias not in new_aliases:
            new_aliases.append(alias)
        # 從其他簇移除該 alias
        for name, e2 in (canon.get(other_field) or {}).items():
            if not isinstance(e2, dict):
                continue
            if name != canonical_name and alias in (e2.get("aliases") or []):
                e2["aliases"] = [a for a in e2["aliases"] if a != alias]

    entry["aliases"] = new_aliases
    entry["manual"] = True

    return canon


def _write_selected_occurrences(
    run_dir: str,
    term: str,
    selected: list[dict],
    *,
    extra: str = "",
    term_obj: GlossaryTerm | None = None,
    alias_to: str = "",
) -> int:
    """把選集 occurrence 寫入 `nlp_dict.manual.json` ner 段 + `ner_candidates.csv`。

    manual dict 條目複用 `refine.collect_surface_variants` 同一型態機制：
    tokens = minimal covering 錯切窗口、tags = BMESO、partial 帶
    `surface_offset`），僅保留**人選**的 occurrences（prd：選 1,2,3,5 →
    manual_dict 3 條）；同 tokens+offset 既有條目合併 occurrence 清單，
    重跑時依 glossary term 刷新 metadata（label/tags/type/gender/note/
    reading/target/source；extra/alias_to 僅明確提供時覆蓋，P1 修復）。

    超集：`term_obj` 為 partial override 後讀回的完整 `GlossaryTerm`，其
    **所有欄位**（type/gender/note/reading/target/alias_to/source）寫入
    manual dict ner 條目 + `ner_candidates.csv`（非僅 label+extra）；
    `term_obj` 未提供時各術語欄位寫空字串（後向相容）。

    csv 行（reviewed SSOT）僅寫選集行（reviewed=true，per-occurrence，
    design P2-1），經 `ledger.merge_ner_candidates_rows` 防覆寫其他 surface。
    回傳寫入選集行數。
    """
    from ..nlp import ledger, refine

    # NER label 由 glossary type 派生（design §3.2）。BMESO tags 只吃 primary
    # type（_BMESO_TAG_RE 不允許 `/`，且 tags 進 HanLP dict_tags 注入）；
    # subtype 僅進 entry["subtype"] + X-NER render（`type="TYPE/SUBTYPE"`，
    # 2026-09-03 新 schema）——兩者分流，subtype 不污染 dict_tags 通道。
    if term_obj is not None:
        primary = term_obj.type or term
        label = f"{primary}/{term_obj.type_secondary}" if term_obj.type_secondary else primary
    else:
        primary = term
        label = term

    # label 閘門前移（早退）：BMESO 標籤合法才掃全書（驗 primary——tags 場）
    if not refine.is_valid_ner_tag(f"S-{primary}"):
        raise ValueError(f"invalid_ner_label:{primary}")

    runstore = _get_runstore(run_dir)
    if runstore is None:
        return 0

    # 全書掃描型態（同一 tokens/tags 源；缺 sidecar 章跳過）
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
            # 同型態既有條目：合併選集 occurrences（重跑不重複）；重跑時
            # metadata 依 glossary 刷新（下方 P1 修復）。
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
            # surface_offset（partial 才正確 render-only，
            # 2026-08-16 復審契約）。
            if variant.get("is_partial") and "surface_offset" not in prior:
                prior["surface_offset"] = variant["surface_offset"]
            # 重跑時刷新既有 entry 的 metadata（P1 修復）：
            # 用 term_obj（partial override 後讀回的完整 GlossaryTerm）
            # 刷新 label/tags/type/subtype/gender/note/reading/target/source；
            # tags 隨 primary type 重算（design §3.2：tags 派生自 glossary
            # type——否則 type 變更後 dict_tags 通道與 X-NER render 分歧）。
            # extra/alias_to 僅在當前呼叫明確提供（非空字串）時覆蓋。
            if term_obj is not None:
                prior["label"] = label
                prior["tags"] = refine.bmeso_tags_for_surface(primary, len(tokens))
                prior["type"] = term_obj.type or ""
                prior["subtype"] = term_obj.type_secondary or ""
                prior["gender"] = term_obj.gender or ""
                prior["note"] = term_obj.note or ""
                prior["reading"] = term_obj.reading or ""
                prior["target"] = term_obj.target or ""
                prior["source"] = term_obj.source or term
            if extra:
                prior["extra"] = extra
            if alias_to:
                prior["alias_to"] = alias_to
            row_extra = prior.get("extra") or ""
        else:
            entry = {
                "tokens": tokens,
                "tags": refine.bmeso_tags_for_surface(primary, len(tokens)),
                "surface": term,
                "label": label,
                "occurrences": occs,
                "extra": extra,
                "type": term_obj.type if term_obj else "",
                "subtype": term_obj.type_secondary if term_obj else "",
                "gender": term_obj.gender if term_obj else "",
                "note": term_obj.note if term_obj else "",
                "reading": term_obj.reading if term_obj else "",
                "target": term_obj.target if term_obj else "",
                "alias_to": alias_to,
                "source": term_obj.source if term_obj else term,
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
                    "target": term_obj.target if term_obj else "",
                    "reading": term_obj.reading if term_obj else "",
                    "type": term_obj.type if term_obj else "",
                    "subtype": term_obj.type_secondary if term_obj else "",
                    "gender": term_obj.gender if term_obj else "",
                    "note": term_obj.note if term_obj else "",
                    "alias_to": alias_to,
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


def _derive_canonical_type(type_: str) -> str:
    """PERSON/CHARACTER/character → "character"，否则 "auto"（复用 canonical edit auto 逻辑）。"""
    if type_ in ("PERSON", "CHARACTER", "character"):
        return "character"
    return "auto"


def set_canonical_mapping(
    run_dir: str | None,
    source: str,
    canonical_name: str,
    type_: str = "auto",
    *,
    error_on_conflict: bool = True,
    require_registered: bool = True,
) -> bool:
    """把 source 挂到 canonical_name（source==canonical_name 即 self-master）。

    薄包装：load_canonical → build_canonical_update → save_canonical。
    冲突/未注册时抛 ValueError(tip)；成功原子写 canonical.json。
    返回 True 表示 canonical.json 已写入，False 表示 no-op（run_dir 缺失且 self-master）。

    `require_registered=False` 供 `canonical edit` 沿用舊語義：master 不在簇時
    直接 `setdefault` 新建（canonical edit 是顯式改掛工具，可建立新 master）；
    `error_on_conflict=False` 同理——canonical edit 是衝突的**解鈴**入口，
    不應被同一衝突閘擋死（tip 提示的改挂命令即 canonical edit）。
    """
    self_master = (source == canonical_name)
    if not run_dir:
        if self_master:
            return False  # 无 run_dir，无可写文件
        raise ValueError(
            f"canonical master『{canonical_name}』尚未注册进 canonical.json。"
            f"先运行：nlp-fix fix {canonical_name} --canonical"
        )

    runstore = _get_runstore(run_dir)
    if runstore is None:
        if self_master:
            return False
        raise ValueError(
            f"canonical master『{canonical_name}』尚未注册进 canonical.json。"
            f"先运行：nlp-fix fix {canonical_name} --canonical"
        )

    # 归一 type_（PERSON/CHARACTER → character）
    if type_ in ("PERSON", "CHARACTER"):
        type_ = "character"

    if type_ == "character":
        # R3：角色身份寫入 analysis.json（character_identity helper），不寫 canonical.json
        analysis = runstore.load_analysis() or {"characters": []}
        if self_master:
            character_identity.upsert_character_master(analysis, canonical_name, {})
        else:
            character_identity.attach_character_alias(analysis, source, canonical_name, {})
        runstore.save_analysis(analysis)
        return True

    canon = runstore.load_canonical() or {
        "version": 1,
        "characters": {},
        "terms": {},
        "conflicts": [],
    }
    built = build_canonical_update(
        canon,
        source,
        canonical_name,
        type_,
        error_on_conflict=error_on_conflict,
        require_registered=require_registered,
    )
    runstore.save_canonical(built)
    return True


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
