"""corrections.json 資料層（REDESIGN 契約，T05 2026-08-13）。

on-disk JSON SSOT（``state/<book>/nlp/corrections.json``）：

.. code-block:: json

   {"revision": 7,
    "refined": {"3": {"kinds": ["pos", "ner"], "revision": 7,
                      "source_digest": "...", "updated_at": "..."}},
    "pos": [{"target": "ペニス", "to": "NR", "from": "NN",
             "occurrences": [{"chapter": 3, "text_index": 15,
                              "segment_index": 17, "token": 5}],
             "scope": "global", "confidence": 0.97, "comment": "..."}],
    "ner_dict_tags": [{"tokens": ["前詞1", "前詞2", "秀一くん"],
                       "tags": ["O", "O", "S-PERSON"]}]}

- **頂層 key 取代 kind（主上裁示 B，2026-08-13）**：無 ``kind`` 欄位、
  無 ``schema_version``——``pos``（POS 修正條目，overlay 消費）與
  ``ner_dict_tags``（NER dict_tags 映射，T06 注入端消費）各自語意自明，
  kind 是 v12 單檔合一的殘留，已移除。
- **兩層 API（P1-1）**：``load_corrections`` 只回 on-disk JSON shape；
  ``ner_dict_tags_for_hanlp`` 是純函數，把 list-of-objects 轉為 HanLP
  API 層的 tuple dict；``write_corrections`` 只接受 on-disk shape。
- **revision 語意（P1-2/P1-5）**：每個有效 domain mutation 恰 +1；
  ``write_corrections`` 僅原子序列化、不 +1；``mark_refined`` 為 metadata
  記錄、不遞增（alignment 判定靠 ``refined[chapter].revision`` 自帶值）。
- **身份正規化（P2-3）**：``pos`` 條目 ``target`` 保留 raw token；conflict
  lookup 用私有 normalized identity（NFKC + casefold）；from-match 仍比
  raw token。
- **``.run.lock`` 所有權（P2-2）**：**caller owns ``RunStore.lock()``**；
  ledger 不自行猜 lock path——寫入前由 caller 取得 lock，ledger 只做原子
  序列化（``write_json_atomic`` 的原子 replace 不保證 read-modify-write
  不遺失更新，lock 是 caller 的職責）。
- **Legacy migration（P0-2，主上 2026-08-13 裁示）**：舊 v12 檔（帶
  ``entries`` 欄位）load 時 **fail-fast**——``ValueError
  ("invalid_corrections:legacy_entries_requires_manual_migration")``，
  不自動猜 N-gram；同時把舊 entries 落成可遷移清單
  ``state/<book>/nlp/legacy_ner_migration.json``（每條含
  chapter/text_index/segment_index/token 出處 + target/to），由 T06 讀
  清單 + sidecar 重建 N-gram。

與 glossary.db 完全解耦：本模組不 import glossary store、不寫入。
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import unicodedata
from datetime import datetime
from typing import Any

from ..pipeline.runstore import write_json_atomic

#: legacy NER 遷移清單檔名（load_corrections 遇舊 ``entries`` 時落盤）。
LEGACY_NER_MIGRATION_FILE = "legacy_ner_migration.json"
_CORRECTIONS_KEYS = frozenset({"revision", "refined", "pos", "ner_dict_tags"})

#: NER 黑名單 CSV 檔名（``state/<book>/ner_blacklist.csv``，run_dir 根，
#: 與 ner_candidates.csv 同層；主上裁示選項 B，2026-08-16）。
NER_BLACKLIST_FILE = "ner_blacklist.csv"


def _now() -> str:
    """返回可讀的本地 ISO 時間戳（與 events.jsonl 同格式）。"""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def empty_corrections() -> dict:
    """返回空 corrections（檔案缺失時的起點；revision 0，無 kind/schema_version）。"""
    return {"revision": 0, "refined": {}, "pos": [], "ner_dict_tags": []}


def _occurrence_key(occ: dict) -> tuple[int, int, int, int]:
    """把 occurrence 轉為可比對的四元 key；欄位非整數時拋錯。"""
    if not isinstance(occ, dict):
        raise TypeError("occurrence 須為 dict")
    values: list[int] = []
    for field in ("chapter", "text_index", "segment_index", "token"):
        value = occ.get(field)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise TypeError(f"occurrence.{field} 須為非負整數")
        values.append(value)
    return (values[0], values[1], values[2], values[3])


def normalize_occurrences(occurrences: list[Any]) -> list[dict]:
    """校驗並正規化 occurrence 清單：int 強制、去重、依四元排序。

    非法元素直接丟棄（不拋錯），供 apply_fixes 的防禦性清洗使用。
    """
    seen: set[tuple[int, int, int, int]] = set()
    out: list[dict] = []
    for occ in occurrences or []:
        try:
            key = _occurrence_key(occ)
        except (TypeError, ValueError):
            continue
        if key in seen:
            continue
        seen.add(key)
        out.append(
            {
                "chapter": key[0],
                "text_index": key[1],
                "segment_index": key[2],
                "token": key[3],
            }
        )
    return out


def _normalize_identity(token: str) -> str:
    """私有 normalized identity（NFKC + casefold，與 glossary matcher 同源）。

    P2-3：conflict lookup 用正規化後的 target；raw token 仍保留於條目，
    from-match 比 raw token。
    """
    return unicodedata.normalize("NFKC", token).casefold()


def _append_comment(comment: str, note: str) -> str:
    """把衝突裁定注記附加到既有 comment 之後。"""
    if not comment:
        return note
    return f"{comment}；{note}"


def _validate_ner_tag_item(item: Any) -> tuple[list[str], list[str]]:
    """校驗單條 ner_dict_tags 條目（tokens/tags 等長、非空 token）。

    任一不符拋 ``ValueError("invalid_ner_dict_tags:<reason>")``——這是
    主上人工續修入口，隱性型別漂移延遲到 HanLP 注入才炸最糟。
    """
    if not isinstance(item, dict):
        raise ValueError("invalid_ner_dict_tags:not_object")
    tokens = item.get("tokens")
    tags = item.get("tags")
    if not isinstance(tokens, list) or any(not isinstance(t, str) or not t for t in tokens):
        raise ValueError("invalid_ner_dict_tags:tokens")
    if not isinstance(tags, list) or any(not isinstance(t, str) or not t for t in tags):
        raise ValueError("invalid_ner_dict_tags:tags")
    if not tokens:
        raise ValueError("invalid_ner_dict_tags:empty_tokens")
    if len(tokens) != len(tags):
        raise ValueError("invalid_ner_dict_tags:length_mismatch")
    return tokens, tags


def _validate_corrections(data: Any) -> dict:
    """嚴格校驗 on-disk corrections shape，回傳已驗證物件。"""
    if not isinstance(data, dict):
        raise ValueError("invalid_corrections:not_object")
    if set(data) != _CORRECTIONS_KEYS:
        raise ValueError("invalid_corrections:keys")
    revision = data.get("revision")
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
        raise ValueError("invalid_corrections:revision")
    refined = data.get("refined")
    if not isinstance(refined, dict):
        raise ValueError("invalid_corrections:refined")
    for record in refined.values():
        if not isinstance(record, dict):
            raise ValueError("invalid_corrections:refined_record")
        kinds = record.get("kinds")
        if not isinstance(kinds, list) or any(not isinstance(kind, str) for kind in kinds):
            raise ValueError("invalid_corrections:refined_kinds")
        record_revision = record.get("revision")
        if isinstance(record_revision, bool) or not isinstance(record_revision, int):
            raise ValueError("invalid_corrections:refined_revision")
        if not isinstance(record.get("source_digest"), str):
            raise ValueError("invalid_corrections:refined_source_digest")
        if not isinstance(record.get("updated_at"), str):
            raise ValueError("invalid_corrections:refined_updated_at")
    pos = data.get("pos")
    if not isinstance(pos, list):
        raise ValueError("invalid_corrections:pos")
    for entry in pos:
        _validate_pos_entry(entry)
    ner_dict_tags = data.get("ner_dict_tags")
    if not isinstance(ner_dict_tags, list):
        raise ValueError("invalid_corrections:ner_dict_tags")
    for item in ner_dict_tags:
        _validate_ner_tag_item(item)
    return data


def _validate_pos_entry(entry: Any) -> None:
    """校驗持久化 POS 條目，避免 overlay 讀取時才因型別錯誤失敗。"""
    if not isinstance(entry, dict):
        raise ValueError("invalid_corrections:pos_entry")
    for field in ("target", "to", "from"):
        if not isinstance(entry.get(field), str) or not entry[field]:
            raise ValueError(f"invalid_corrections:pos_{field}")
    if entry.get("scope") not in ("global", "local"):
        raise ValueError("invalid_corrections:pos_scope")
    confidence = entry.get("confidence")
    if (
        isinstance(confidence, bool)
        or not isinstance(confidence, (int, float))
        or not 0 <= confidence <= 1
    ):
        raise ValueError("invalid_corrections:pos_confidence")
    occurrences = entry.get("occurrences")
    if not isinstance(occurrences, list):
        raise ValueError("invalid_corrections:pos_occurrences")
    try:
        for occurrence in occurrences:
            _occurrence_key(occurrence)
    except TypeError as error:
        raise ValueError("invalid_corrections:pos_occurrence") from error


def load_corrections(path: str) -> dict:
    """讀取 corrections；檔案缺失時返回空 corrections。

    檔案存在但內容損壞時拋出錯誤，避免靜默丟失修正 SSOT——缺檔才代表
    「還沒有修正」。**P1-5：對已存在檔一次嚴格校驗**——``revision /
    refined / pos / ner_dict_tags`` 型別任一不符立即
    ``ValueError("invalid_corrections:<reason>")``，**不做 setdefault 寬容
    補值**（此檔是主上人工續修入口，隱性型別漂移會延遲到 overlay 才炸）。

    **Legacy migration（P0-2）**：偵測到舊 v12 ``entries`` 欄位 →
    fail-fast 報 ``invalid_corrections:legacy_entries_requires_manual_migration``
    + 落 ``legacy_ner_migration.json`` 遷移清單（**不自動猜 N-gram**，
    T06 負責 sidecar 重建）。舊 NER entry 只存 target/from/to/occurrence，
    缺 N-gram context 無法安全轉換。此路徑會寫入遷移清單，呼叫方**必須**持有
    ``RunStore.lock()``；ledger 不自行猜測 lock path。
    """
    if not os.path.isfile(path):
        return empty_corrections()
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("invalid_corrections:not_object")
    if "entries" in data:
        _write_legacy_migration(path, data)
        raise ValueError("invalid_corrections:legacy_entries_requires_manual_migration")
    return _validate_corrections(data)


def _write_legacy_migration(path: str, data: dict) -> None:
    """把舊 v12 ``entries`` 落成遷移清單（fail-fast 的伴隨產物）。

    清單檔與 corrections 同目錄（``state/<book>/nlp/legacy_ner_migration.json``），
    每條保留完整舊條目（含 chapter/text_index/segment_index/token 出處 +
    target/from/to），供 T06 讀清單 + sidecar 重建 N-gram。原子寫、可重跑。
    """
    migration_path = os.path.join(os.path.dirname(path), LEGACY_NER_MIGRATION_FILE)
    write_json_atomic(
        migration_path,
        {"entries": list(data.get("entries") or [])},
    )


def write_corrections(path: str, corrections: dict) -> None:
    """原子寫入 corrections（``write_json_atomic`` 慣例）。

    **不遞增 revision**（revision 語意：mutation 才 +1，write 僅原子序列化）。
    """
    write_json_atomic(path, _validate_corrections(corrections))


def ner_dict_tags_for_hanlp(corrections: dict) -> dict[tuple[str, ...], tuple[str, ...]]:
    """純函數：把 on-disk list-of-objects 轉為 HanLP API 層 tuple dict。

    ``[{"tokens": [...], "tags": [...]}]`` →
    ``{(前詞1, 前詞2, 秀一くん): (O, O, S-PERSON)}``——key/value 皆等長
    tuple，供 T06 注入 ``pipe.tasks["ner/..."].dict_tags``。

    **render-only 過濾（2026-08-16 partial 錨定）**：帶 ``surface_offset``
    的條目（partial entry，apply-nlp 渲染專用）**不進入 HanLP dict_tags**
    ——dict_tags key 是完整 token 序列，注入後 HanLP 標的是整段錯切 token
    （如 ``　与野莉々子ルー``），非精確 surface ``与野莉々子``，語意損失
    （oracle P0）。corrections ``ner_dict_tags`` 恆無 surface_offset，
    過濾只影響 manual dict ner 段（``resolve_dict_state`` 合流）。

    **逐條驗證 tokens/tags（共用 ``_validate_ner_tag_item``：非空、等長、字串，
    違規拋 ``invalid_ner_dict_tags:*``）、不落盤**（兩層 API：load 已嚴格校驗
    on-disk shape；此函式只做形狀轉換 + 逐條驗證）。
    """
    out: dict[tuple[str, ...], tuple[str, ...]] = {}
    for item in corrections.get("ner_dict_tags", []) or []:
        if isinstance(item, dict) and item.get("surface_offset") is not None:
            continue  # render-only（partial）：不進 HanLP dict_tags
        tokens, tags = _validate_ner_tag_item(item)
        out[tuple(tokens)] = tuple(tags)
    return out


def resolve_ner_dict_state(
    corrections: dict,
    manual_path: str | None = None,
) -> tuple[dict[tuple[str, ...], tuple[str, ...]], str]:
    """純函數（無 store 依賴）：合流 corrections ``ner_dict_tags`` + 手動白名單。

    T06 唯一注入 API 的 merge/identity 邏輯（orchestrator 委託此函）：
    corrections ``ner_dict_tags`` 先經 ``ner_dict_tags_for_hanlp`` 轉 HanLP
    API 層 tuple dict，再視 ``manual_path``（呼叫端明確提供的 legacy
    list-of-objects 白名單）是否存在而合併——**manual-over-generated**
    （人工白名單為最高權威）。現行 consumer 一律使用 run_dir 根目錄的
    ``nlp_dict.manual.json``，不呼叫此 legacy helper。

    回傳 ``(dict_tags, dict_identity)``：

    - 空 dict → ``({}, "")``——不附 dict 段，與現況 byte 相同、向後相容，
      既有 sidecar 不失效。
    - identity = canonical sort（``sorted(merged.items())``）後 sha256——
      涵蓋 canonical bytes，純確定性（同輸入同 identity）。

    手動檔載入失敗（OSError/ValueError）→
    ``ValueError("invalid_ner_dict_tags_manual:malformed_json")``；載入後
    非 list → ``ValueError("invalid_ner_dict_tags_manual:not_list")``。
    """
    merged = dict(ner_dict_tags_for_hanlp(corrections))
    if manual_path is not None and os.path.exists(manual_path):
        try:
            with open(manual_path, encoding="utf-8") as f:
                manual = json.load(f)
        except (OSError, ValueError) as error:
            raise ValueError("invalid_ner_dict_tags_manual:malformed_json") from error
        if not isinstance(manual, list):
            raise ValueError("invalid_ner_dict_tags_manual:not_list")
        # manual-over-generated：後者覆寫前者
        merged.update(ner_dict_tags_for_hanlp({"ner_dict_tags": manual}))
    if not merged:
        return {}, ""
    canonical = sorted(merged.items())
    payload = json.dumps(canonical, ensure_ascii=False, sort_keys=True).encode("utf-8")
    identity = hashlib.sha256(payload).hexdigest()
    return merged, identity


def load_manual_ner_dict_tags(path: str) -> list[dict]:
    """讀取手動 NER 白名單並逐條驗證（nlp fix 寫入路徑的即時防護）。

    此 legacy helper 僅處理呼叫端明確提供的 list-of-objects 白名單；現行
    consumer 一律使用 run_dir 根目錄的 ``nlp_dict.manual.json``。逐條用
    ``_validate_ner_tag_item`` 驗證（tokens/tags 非空字串陣列、等長），畸形
    （如 ``[{}]``）立即明確錯誤（中文訊息），不延遲到 T06 注入
    （``resolve_ner_dict_state``）才炸（ora-1 二輪 P1-b）。缺檔 → ``[]``；
    回傳正規化 ``{"tokens", "tags"}`` 條目（不帶其他欄位）。
    """
    if not os.path.isfile(path):
        return []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as error:
        raise ValueError(f"手動白名單無法解析（需為合法 JSON）：{error}") from error
    if not isinstance(data, list):
        raise ValueError("手動白名單需為 list（同 dict_tags 形狀）")
    validated: list[dict] = []
    for item in data:
        try:
            tokens, tags = _validate_ner_tag_item(item)
        except ValueError as error:
            raise ValueError(f"手動白名單條目無效（{error}）") from error
        validated.append({"tokens": tokens, "tags": tags})
    return validated


def write_manual_ner_dict_tags(path: str, entries: list[dict]) -> None:
    """原子寫入手動 NER 白名單（``write_json_atomic`` 慣例）。

    寫入前逐條驗證（同 ``load_manual_ner_dict_tags``），確保 nlp fix 不會
    把畸形條目落盤（ora-1 二輪 P1-b）。
    """
    for item in entries:
        _validate_ner_tag_item(item)
    write_json_atomic(path, entries)


#: 三通道手動白名單檔名（架構 C，Q7-B 2026-08-15 主上裁示單檔）。
MANUAL_DICT_FILE = "nlp_dict.manual.json"


def _validate_tok_dict_item(item: Any) -> tuple[list[str], list[str]]:
    """校驗單條 tok 白名單條目（tokens/split 非空、字串、split 非空）。

    語意沿 UD dict_force（實錘）：``tokens`` = 錯切 N-gram token 序列
    （拼接 = 原文子串，如 ``["羽根","田","ゼミ"]``）、``split`` = 期望切分
    （如 ``["羽根田","ゼミ"]``）。任一不符拋
    ``ValueError("invalid_tok_dict:<reason>")``（主上人工續修入口，
    隱性型別漂移延遲到 runner 注入才炸最糟）。
    """
    if not isinstance(item, dict):
        raise ValueError("invalid_tok_dict:not_object")
    tokens = item.get("tokens")
    split = item.get("split")
    if not isinstance(tokens, list) or any(not isinstance(t, str) or not t for t in tokens):
        raise ValueError("invalid_tok_dict:tokens")
    if not isinstance(split, list) or any(not isinstance(s, str) or not s for s in split):
        raise ValueError("invalid_tok_dict:split")
    if not tokens or not split:
        raise ValueError("invalid_tok_dict:empty")
    return tokens, split


def _validate_manual_ner_item(
    item: Any,
) -> tuple[list[str], list[str], str | None, str | None, list[dict] | None]:
    """校驗單條 manual ner 條目（A2 擴充：surface/label/occurrences 可選）。

    ``tokens/tags`` 沿用 ``_validate_ner_tag_item``（非空、等長、字串）；
    A2（2026-08-16 主上裁示 A/B）新增可選欄位：
    - ``surface``：期望實體字串（``--to`` 值）——存在時須為非空字串；
    - ``label``：完整自由 label（``--tag`` 值，如 ``PERSON:FEMALE`` /
      ``BODY``）——存在時須為非空字串；
    - ``occurrences``：全書錯切出現清單（主上裁示 B）——存在時須為
      ``[{chapter, segment, occurrence}]``；``occurrence`` 1 起（段內第 k
      次 surface 出現）、去重；
    - ``surface_offset``（2026-08-16 partial 錨定）：surface 在
      ``"".join(tokens)`` 內的起始字元偏移——存在時須為非 bool 非負整數，
      且 ``"".join(tokens)[off:off+len(surface)] == surface``（**唯一規則**，
      取代 v1 begin/end 數學條件——v1 反例 ``tokens=["abcd"], surface="bc",
      {begin:3,end:1}`` 可通過錯誤條件但切片倒置）；**有 surface_offset =
      render-only entry**（不進 HanLP dict_tags，apply-nlp 直接對 source
      找 occurrence 渲染）。

    A2 fields（surface/label/occurrences）全有或全無；surface_offset 可選
    （存在時須連同 surface/label/occurrences 齊全）。任一不符拋
    ``ValueError("invalid_manual_dicts:ner_<reason>")``。
    """
    if not isinstance(item, dict):
        raise ValueError("invalid_manual_dicts:ner_not_object")
    tokens, tags = _validate_ner_tag_item(item)
    surface = item.get("surface")
    label = item.get("label")
    occurrences = item.get("occurrences")
    surface_offset = item.get("surface_offset")
    if surface is not None and (not isinstance(surface, str) or not surface):
        raise ValueError("invalid_manual_dicts:ner_surface")
    if label is not None and (not isinstance(label, str) or not label):
        raise ValueError("invalid_manual_dicts:ner_label")
    if surface_offset is not None:
        if (
            isinstance(surface_offset, bool)
            or not isinstance(surface_offset, int)
            or surface_offset < 0
        ):
            raise ValueError("invalid_manual_dicts:ner_surface_offset")
        if surface is None:
            raise ValueError("invalid_manual_dicts:ner_a2_fields_incomplete")
        joined = "".join(tokens)
        if joined[surface_offset : surface_offset + len(surface)] != surface:
            raise ValueError("invalid_manual_dicts:ner_surface_offset_mismatch")
    if occurrences is not None:
        if not isinstance(occurrences, list) or not occurrences:
            raise ValueError("invalid_manual_dicts:ner_occurrences")
        seen: set[tuple[int, int, int]] = set()
        for occ in occurrences:
            if not isinstance(occ, dict):
                raise ValueError("invalid_manual_dicts:ner_occurrence")
            chapter = occ.get("chapter")
            segment = occ.get("segment")
            occurrence = occ.get("occurrence")
            if (
                isinstance(chapter, bool)
                or not isinstance(chapter, int)
                or chapter < 0
                or isinstance(segment, bool)
                or not isinstance(segment, int)
                or segment < 0
                or isinstance(occurrence, bool)
                or not isinstance(occurrence, int)
                or occurrence < 1
            ):
                raise ValueError("invalid_manual_dicts:ner_occurrence")
            key = (chapter, segment, occurrence)
            if key in seen:
                raise ValueError("invalid_manual_dicts:ner_occurrence_dup")
            seen.add(key)
    a2_fields = (surface, label, occurrences)
    if any(value is not None for value in a2_fields) and any(value is None for value in a2_fields):
        raise ValueError("invalid_manual_dicts:ner_a2_fields_incomplete")
    return tokens, tags, surface, label, occurrences


def _validate_manual_dicts_shape(data: Any) -> None:
    """校驗 ``nlp_dict.manual.json`` 頂層 key（ner/tok/pos/no_db_terms）形狀。

    任一 key 缺失視為空；多餘 key → 明確錯誤（extra=forbid 精神）。
    逐條驗證：ner 用 ``_validate_manual_ner_item``（tokens/tags 等長 +
    A2 surface/label/occurrences），tok 用 ``_validate_tok_dict_item``
    （tokens/split）。``no_db_terms`` 為 no-DB claim 清單（dict 列表，
    不做逐條結構校驗——claim 是自由 metadata，不強加 schema）。
    """
    if not isinstance(data, dict):
        raise ValueError("invalid_manual_dicts:not_object")
    unknown = set(data) - {"ner", "tok", "pos", "no_db_terms"}
    if unknown:
        raise ValueError(f"invalid_manual_dicts:unknown_keys:{','.join(sorted(unknown))}")
    for item in data.get("ner") or []:
        _validate_manual_ner_item(item)
    for item in data.get("tok") or []:
        _validate_tok_dict_item(item)
    for item in data.get("pos") or []:
        _validate_ner_tag_item(item)
    for item in data.get("no_db_terms") or []:
        if not isinstance(item, dict):
            raise ValueError("invalid_manual_dicts:no_db_terms_entry")


def load_manual_dicts(path: str) -> dict:
    """讀取手動白名單（``nlp_dict.manual.json``）並逐條驗證。

    缺檔 → ``{"ner": [], "tok": [], "pos": [], "no_db_terms": []}``；
    畸形 → 明確 ``ValueError("invalid_manual_dicts:<reason>")``
    （主上人工續修入口，不延遲到 T06 注入才炸）。
    """
    if not os.path.isfile(path):
        return {"ner": [], "tok": [], "pos": [], "no_db_terms": []}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as error:
        raise ValueError(f"手動白名單無法解析（需為合法 JSON）：{error}") from error
    _validate_manual_dicts_shape(data)
    return {
        "ner": data.get("ner") or [],
        "tok": data.get("tok") or [],
        "pos": data.get("pos") or [],
        "no_db_terms": data.get("no_db_terms") or [],
    }


def write_manual_dicts(path: str, data: dict) -> None:
    """原子寫入手動白名單（``write_json_atomic`` 慣例，Q7-B 單檔）。

    寫入前整檔驗證（``_validate_manual_dicts_shape``），確保 nlp fix 不會
    把畸形條目落盤。缺 key 視為空補齊。
    """
    _validate_manual_dicts_shape(data)
    normalized = {
        "ner": data.get("ner") or [],
        "tok": data.get("tok") or [],
        "pos": data.get("pos") or [],
        "no_db_terms": data.get("no_db_terms") or [],
    }
    write_json_atomic(path, normalized)


def reviewed_surfaces(manual_ner_entries: list[dict]) -> set[str]:
    """manual dict ner 條目的 reviewed surface 集合（A2，主上裁示 A）。

    **DEPRECATED by csv SSOT（08-18-csv-glossary-ner）**：glossary 管線的
    reviewed 實體源已改由 ``ner_candidates.csv`` 驅動（``reviewed_surfaces_from_csv``
    / ``ner_entities_from_csv``）。本函式僅供 apply-nlp / HanLP dict_tags 路徑
    （manual dict 仍保留作為該路徑 SSOT）使用，不得用於 glossary 管線拆分。

    **reviewed SSOT = manual dict occurrences**：nlp fix 寫入 ner 條目
    （含 ``surface``）即 reviewed；consumer（lexicon 拆分）讀取時比對本
    集合，**不寫回 nlp.json**（nlp.json 維持 raw MTL list 形狀，真書實錘
    1533 條）。
    """
    surfaces: set[str] = set()
    for entry in manual_ner_entries:
        surface = entry.get("surface")
        occurrences = entry.get("occurrences")
        if isinstance(surface, str) and surface and isinstance(occurrences, list) and occurrences:
            surfaces.add(surface)
    return surfaces


def read_ner_candidates_csv(path: str) -> list[dict]:
    """讀 ``ner_candidates.csv``（D7：chapter,segment,occurrence,surface,label,reviewed,extra）。

    **机制 B（08-18-csv-glossary-ner）**：csv 直接当 glossary 管線的 reviewed
    實體源（不经 lexical_evidence 候选池）。本 reader 是 repo 内第一個 csv code
    reader（cli 只寫不讀）。

    - 缺文件 → ``[]``（退化不殺名詞，orchestrator 仍從 lexical_evidence 流 nouns）。
    - 畸形行（缺 surface / chapter 非 int / 欄位缺失）→ 跳過（沿用 deterministic
      gate 哲學：不靜默吞合法資料，但也不讓一行壞檔炸掉整個管線）。
    - ``reviewed`` 解析為 bool（``true/false/1/0/yes``，case-insensitive）。
    """
    if not os.path.isfile(path):
        return []
    rows: list[dict] = []
    with open(path, encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for raw in reader:
            if raw is None:
                continue
            surface = (raw.get("surface") or "").strip()
            if not surface:
                continue
            chapter = _safe_int(raw.get("chapter"))
            segment = _safe_int(raw.get("segment"))
            occurrence = _safe_int(raw.get("occurrence"))
            if chapter is None or segment is None or occurrence is None:
                continue
            reviewed_raw = (raw.get("reviewed") or "").strip().lower()
            reviewed = reviewed_raw in ("true", "1", "yes")
            rows.append(
                {
                    "chapter": chapter,
                    "segment": segment,
                    "occurrence": occurrence,
                    "surface": surface,
                    "label": (raw.get("label") or "").strip(),
                    "reviewed": reviewed,
                    "extra": raw.get("extra") or "",
                    "target": (raw.get("target") or "").strip(),
                    "reading": (raw.get("reading") or "").strip(),
                    "type": (raw.get("type") or "").strip(),
                    "subtype": (raw.get("subtype") or "").strip(),
                    "gender": (raw.get("gender") or "").strip(),
                    "note": (raw.get("note") or "").strip(),
                    "alias_to": (raw.get("alias_to") or "").strip(),
                }
            )
    return rows


def _safe_int(value: Any) -> int | None:
    """解析 int 欄位；非 int / 空 → None（呼叫方據此跳過該行）。"""
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    try:
        return int(s)
    except (ValueError, TypeError):
        return None


def write_ner_candidates_csv(path: str, rows: list[dict]) -> None:
    """寫 ``ner_candidates.csv``（D7：欄位 chapter,segment,occurrence,surface,label,reviewed,extra）。

    每行 = 一個錯切出現（主上裁示 B）。nlp fix（reviewed=true）、
    ``lexicon --side new``（reviewed=false）與 glossary review loop
    （選集 reviewed=true）共用同一檔——寫入者一律經本函式 +
    ``merge_ner_candidates_rows``，禁止各寫各的（2026-09-02 check：
    helper 自 cli.py 上移至 ledger，消除跨層複製）。
    """
    os.makedirs(os.path.dirname(path), exist_ok=True)
    # D7 共用檔（nlp fix / lexicon --side new / glossary review loop）：
    # 前 7 欄為既有契約，後 7 欄（target/reading/type/subtype/gender/note/
    # alias_to）為超集 additive 欄位——其他寫入者未提供時預設空字串，不影響
    # 既有 nlp fix / lexicon 行為。
    fieldnames = [
        "chapter",
        "segment",
        "occurrence",
        "surface",
        "label",
        "reviewed",
        "extra",
        "target",
        "reading",
        "type",
        "subtype",
        "gender",
        "note",
        "alias_to",
    ]
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            normalized = {key: row.get(key, "") for key in fieldnames}
            # reviewed 欄正規化為小寫 true/false（D7 契約：reader 接受
            # true/false/1/0/yes；bool 直接寫會落 Python 的 "True"，對外部
            # 工具不友善——2026-09-02 check 修，helper 上移 ledger 順帶收口）。
            normalized["reviewed"] = "true" if row.get("reviewed") else "false"
            writer.writerow(normalized)


def merge_ner_candidates_rows(
    existing: list[dict],
    incoming: list[dict],
    *,
    keep_existing_reviewed: bool = False,
    drop_surfaces: set[str] | None = None,
) -> list[dict]:
    """合併 csv 行：既有行按條件保留 + 新行追加（D7 共用檔防覆寫）。

    08-18-csv-glossary-ner：csv 升為 glossary 管線 reviewed SSOT 後，任一
    寫入者整檔覆寫會把另一寫入者的行清掉——多面修正（fix A 後 fix B）或
    待辦檢視（fix 後 ``lexicon --side new``）都會丟失既有 reviewed 行。
    此 helper 保證「csv reviewed=true 行 == manual dict surfaces」不變式
    跨寫入者成立（nlp fix 同時寫 csv 與 manual dict）。

    - ``keep_existing_reviewed=True``（lexicon --side new）：保留既有
      reviewed 行，只更新/追加 noreview 行（reviewed 不因跑待辦檢視消失）。
    - ``drop_surfaces={surface}``（nlp fix）：只取代當前 surface 的行（既有
      reviewed + noreview 全丟、以本次全書掃描結果重建），其他 surface 的
      行原樣保留（多面修正不互相覆寫）。
    - key = (chapter, segment, occurrence, surface) 去重；incoming 後寫勝。
    """
    merged: list[dict] = []
    for row in existing:
        if keep_existing_reviewed and not row.get("reviewed"):
            continue
        if drop_surfaces and row.get("surface") in drop_surfaces:
            continue
        merged.append(row)
    seen: set[tuple] = set()
    for row in merged:
        seen.add(
            (
                row.get("chapter"),
                row.get("segment"),
                row.get("occurrence"),
                row.get("surface"),
            )
        )
    for row in incoming:
        key = (
            row.get("chapter"),
            row.get("segment"),
            row.get("occurrence"),
            row.get("surface"),
        )
        if key in seen:
            continue
        seen.add(key)
        merged.append(row)
    return merged


def reviewed_surfaces_from_csv(
    rows: list[dict],
    *,
    scope: str,
    chapter: int | None = None,
) -> set[str]:
    """csv 驅動的 reviewed surface 集合（机制 B）。

    reviewed=true 行的 surface 集合；``scope="chapter"`` 時先按 ``chapter``
    過濾（僅保留該章行）。``chapter`` 為 None 時 chapter scope 退化为全量
    （呼叫方保證傳入當前章）。
    """
    surfaces: set[str] = set()
    for row in rows:
        if not row.get("reviewed"):
            continue
        if scope == "chapter" and chapter is not None and row.get("chapter") != chapter:
            continue
        surface = row.get("surface")
        if surface:
            surfaces.add(surface)
    return surfaces


def ner_entities_from_csv(
    rows: list[dict],
    *,
    scope: str,
    chapter: int | None = None,
) -> dict:
    """csv 直接當實體源（机制 B）：回 ``{entities_reviewed, entities_noreview}``。

    - ``scope="chapter"`` 時先按 ``chapter`` 過濾行。
    - 按 surface 聚合：``occurrence_count`` = 該 surface 行數（scope 內）；
      ``label`` = 首見行（row 順序確定，多 label 衝突取首見，文檔化不報錯）。
    - 回傳形狀 = ``render_nlp_annotations`` 消費形狀（``surface`` / ``label``
      / ``occurrence_count``，extractor.py:62-69）。
    """
    filtered = [
        row
        for row in rows
        if not (scope == "chapter" and chapter is not None and row.get("chapter") != chapter)
    ]
    reviewed_map: dict[str, dict] = {}
    noreview_map: dict[str, dict] = {}
    for row in filtered:
        surface = row.get("surface")
        if not surface:
            continue
        target = reviewed_map if row.get("reviewed") else noreview_map
        if surface not in target:
            target[surface] = {
                "surface": surface,
                "label": row.get("label") or "",
                "occurrence_count": 0,
            }
        target[surface]["occurrence_count"] += 1
    return {
        "entities_reviewed": list(reviewed_map.values()),
        "entities_noreview": list(noreview_map.values()),
    }


def split_lexical_evidence(
    lexical_evidence: dict,
    reviewed_surfaces: set[str],
) -> dict:
    """lexical_evidence 拆四組（A2：entities/nouns × reviewed/noreview）。

    回傳 ``{"entities_reviewed", "entities_noreview", "nouns_reviewed",
    "nouns_noreview"}``——reviewed 判定 = surface ∈ ``reviewed_surfaces``
    集合（08-18-csv-glossary-ner 起：集合由 ``reviewed_surfaces_from_csv``
    提供，csv 為 reviewed SSOT；consumer 讀取時執行，不寫回 nlp.json）。
    extractor 只吃 ``*_reviewed``；``*_noreview`` 退待辦（``lexicon --side new`` 顯示）。
    """
    reviewed = reviewed_surfaces
    out = {
        "entities_reviewed": [],
        "entities_noreview": [],
        "nouns_reviewed": [],
        "nouns_noreview": [],
    }
    for key, reviewed_key, noreview_key in (
        ("entities", "entities_reviewed", "entities_noreview"),
        ("nouns", "nouns_reviewed", "nouns_noreview"),
    ):
        for item in lexical_evidence.get(key) or []:
            if not isinstance(item, dict):
                continue
            surface = item.get("surface")
            if surface in reviewed:
                out[reviewed_key].append(item)
            else:
                out[noreview_key].append(item)
    return out


def aggregate_lexical_evidence(
    lexical_evidence_list: list[dict],
    reviewed_surfaces: set[str],
) -> dict:
    """聚合全書 lexical_evidence 拆四組（A2：entities/nouns × reviewed/noreview）。

    輸入 = 各章 sidecar ``lexical_evidence`` dict 清單（缺省空 dict）；
    reviewed 判定 = surface ∈ ``reviewed_surfaces`` 集合（08-18-csv-glossary-ner
    起：集合由 ``reviewed_surfaces_from_csv`` 提供）。同 surface 跨章去重（保留
    首見），回傳 ``{"entities_reviewed", "entities_noreview",
    "nouns_reviewed", "nouns_noreview"}`` 四組 list（與
    ``split_lexical_evidence`` 同形）。lexicon 命令共用核心。
    """
    merged: dict[str, list[dict]] = {"entities": [], "nouns": []}
    seen: dict[str, set[str]] = {"entities": set(), "nouns": set()}
    for lexical in lexical_evidence_list:
        if not isinstance(lexical, dict):
            continue
        for key in ("entities", "nouns"):
            for item in lexical.get(key) or []:
                if not isinstance(item, dict):
                    continue
                surface = item.get("surface")
                if not isinstance(surface, str) or not surface:
                    continue
                if surface in seen[key]:
                    continue
                seen[key].add(surface)
                merged[key].append(item)
    return split_lexical_evidence(merged, reviewed_surfaces)


def resolve_dict_state(
    corrections_path: str,
    run_dir: str,
) -> tuple[
    dict[tuple[str, ...], tuple[str, ...]],
    dict[tuple[str, ...], list[str]],
    dict[tuple[str, ...], tuple[str, ...]],
    str,
]:
    """架構 C（2026-08-15）唯一注入 API：三通道白名單合流 + 複合 identity。

    讀取：
    - ``corrections_path``（``corrections.json``）：``ner_dict_tags`` +
      ``pos``（POS 走 corrections overlay——T05 契約；不在此注入 dict_tags，
      避免雙通道重複修正）。
    - ``run_dir/nlp_dict.manual.json``（Q7-B 單檔，2026-08-17 遷移到
      ``state/<book>/`` 根目錄——與 ner_blacklist.csv 同層；``nlp/`` 是產物
      目錄會被主上刪除，白名單是人工資產放根）：``ner`` / ``tok`` /
      ``pos`` 三通道人工白名單。

    回傳 ``(ner_dict_tags, tok_dict, pos_dict_tags, dict_identity)``：

    - ner：corrections ``ner_dict_tags`` + manual ``ner``（manual 最高權威）
    - tok：manual ``tok``（``{tuple(錯切Ngram): split}``）
    - pos：manual ``pos``（``{tuple(tokens): tags}``）
    - identity：三通道 canonical sort 後 sha256（任一通道變 → identity 變 →
      analyzer_id 變 → sidecar 重標註；**全空 → ``""``** 與現況 byte 相同）。
    """
    corrections = load_corrections(corrections_path)
    manual = load_manual_dicts(os.path.join(run_dir, MANUAL_DICT_FILE))

    # ner：corrections + manual 合流
    ner_merged = dict(ner_dict_tags_for_hanlp(corrections))
    ner_manual = ner_dict_tags_for_hanlp({"ner_dict_tags": manual["ner"]})
    ner_merged.update(ner_manual)  # manual 最高權威

    # tok：manual tok（錯切 N-gram tuple → 期望切分 list）
    tok_dict: dict[tuple[str, ...], list[str]] = {}
    for item in manual["tok"]:
        tokens, split = _validate_tok_dict_item(item)
        tok_dict[tuple(tokens)] = split

    # pos：manual pos（tokens tuple → tags tuple）
    pos_dict_tags: dict[tuple[str, ...], tuple[str, ...]] = {}
    for item in manual["pos"]:
        tokens, tags = _validate_ner_tag_item(item)
        pos_dict_tags[tuple(tokens)] = tuple(tags)

    if not ner_merged and not tok_dict and not pos_dict_tags:
        return {}, {}, {}, ""
    canonical = sorted(
        [
            ("ner", _tupledict_to_jsonable(ner_merged)),
            ("tok", _tupledict_to_jsonable(tok_dict, value_as_list=True)),
            ("pos", _tupledict_to_jsonable(pos_dict_tags)),
        ],
        key=lambda entry: entry[0],
    )
    payload = json.dumps(canonical, ensure_ascii=False, sort_keys=True).encode("utf-8")
    identity = hashlib.sha256(payload).hexdigest()
    return ner_merged, tok_dict, pos_dict_tags, identity


def _tupledict_to_jsonable(
    mapping: dict[tuple[str, ...], Any],
    value_as_list: bool = False,
) -> list[list]:
    """tuple key dict → jsonable list（identity 計算用，canonical sort）。

    ``{(a, b): (x, y)}`` → ``[[["a", "b"], ["x", "y"]]]``；tok 通道 value
    為 list（期望切分），``value_as_list=True`` 時 value 原樣保留。
    """
    out = []
    for key, value in sorted(mapping.items()):
        if value_as_list:
            out.append([list(key), list(value)])  # type: ignore[arg-type]
        else:
            out.append([list(key), list(value)])
    return out


def load_ner_blacklist(csv_path: str) -> set[str]:
    """讀取 NER 黑名單 CSV（``surface,note``）→ set[str]（去重、canonical sort）。

    **黑名單語意（HanLP 2.1.3 原生，實測 2026-08-16）**：``dict_blacklist``
    命中 surface 的實體在 decode 後被 prune 移除（transformer_ner.py:93-100）
    ——黑名單中的詞**絕對不會**被當做命名實體。

    載入契約（主上裁示選項 A/B，2026-08-16）：
    - 檔案不存在 / 空 → 空 set（行為退化為現況，不報錯）。
    - DictReader 讀 ``surface,note``；``surface`` strip 後非空必填。
    - **header 校驗（Spec P1）**：首列欄位需恰為 ``surface`` 與 ``note``
      （缺任一或多餘欄位 → ``ValueError("invalid_ner_blacklist:bad_header")``
      中文訊息——主上人工續修入口，缺 note 欄 / 多餘欄位都是檔形漂移，
      延遲到 HanLP 注入才炸最糟）。
    - 空行（整列無內容）與重複 surface 忽略；載入後去重 + sort（canonical
      穩定，identity 計算確定性）。
    - 有內容但缺 ``surface`` / ``surface`` 空白 → ``ValueError
      ("invalid_ner_blacklist:missing_surface")``（fail-fast——主上人工
      續修入口，隱性型別漂移延遲到 HanLP 注入才炸最糟）。
    """
    if not os.path.isfile(csv_path):
        return set()
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames
        if fieldnames is None:
            return set()  # 空檔（無 header 列）→ 空 set，不報錯
        if (
            "surface" not in fieldnames
            or "note" not in fieldnames
            or set(fieldnames) - {"surface", "note"}
        ):
            raise ValueError(
                f"invalid_ner_blacklist:bad_header：CSV 首列需含 surface 與 note 欄"
                f"（實際欄位：{', '.join(fieldnames) or '（空）'}）"
            )
        surfaces: set[str] = set()
        for row in reader:
            if row is None:
                continue
            surface = (row.get("surface") or "").strip()
            if not surface:
                # 空行（整列無內容）→ 忽略；有內容但缺 surface → 錯誤
                if all(not (value or "").strip() for value in row.values()):
                    continue
                raise ValueError("invalid_ner_blacklist:missing_surface")
            surfaces.add(surface)
    return set(sorted(surfaces))


def ner_blacklist_identity(surfaces: set[str] | None) -> str:
    """sorted surfaces 的 sha256（canonical 穩定）；空 → ``""``。

    併入 ``_resolve_ner_dict_state`` 回傳的 dict_identity（``|blk:{sha256}``
    段）——blacklist 變 → identity 變 → analyzer_id 變 → sidecar 判無效
    重標註（冪等）。空 blacklist → ``""``（不附段，與現況 byte 相同）。
    """
    if not surfaces:
        return ""
    payload = json.dumps(sorted(surfaces), ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def ner_blacklist_identity_suffix(surfaces: set[str] | None) -> str:
    """blacklist 身分段（``|blk:{sha256}``）；空 → ``""``。

    **blk: 段組裝的單一 owner（F2，Standards）**：orchestrator
    （``_resolve_ner_dict_state``）與 runner（直接建構時自動併入
    dict_identity）都呼叫本 helper，不各自組裝——段格式只有 ledger 一個
    地方定義。呼叫方在 dict_identity 為空時去掉前導 ``|``（與現況
    ``blk:{sha256}`` byte 相同）。
    """
    identity = ner_blacklist_identity(surfaces)
    if not identity:
        return ""
    return f"|blk:{identity}"


def upsert_pos(
    corrections: dict,
    entry: dict,
) -> str:
    """把一條 POS 修正寫入 ``corrections["pos"]``（revision+1、衝突裁定）。

    ``entry`` 為 on-disk pos 條目形狀（**無 kind**）：``{target, to, from,
    occurrences, scope, confidence, comment, source?, updated_at?}``。

    衝突規則（同 store.py upsert_term 模式）：identity = ``(target, scope,
    occurrence)``（kind 已移除，頂層 ``pos`` 陣列即 POS 通道）——同
    normalized target（NFKC + casefold，P2-3）且同 scope 且 occurrence
    重疊的既有條目，confidence 高者勝——勝者保留重疊 occurrence，敗者
    移除重疊 occurrence（若清空則整條移除），並在敗者 comment 記注記。
    不同 occurrence 各自保留；global 與 local 同 target 各自保留（overlay
    消費端以 local 優先的語意屬 T03/T09）。

    Returns
    -------
    str
        ``"written"``（已寫入）／``"dropped"``（occurrence 全數被更高
        confidence 條目壓制，未寫入）。
    """
    if not isinstance(entry, dict):
        raise ValueError("invalid_pos_entry:not_object")
    target = entry.get("target")
    to_tag = entry.get("to")
    from_tag = entry.get("from")
    scope = entry.get("scope")
    if not isinstance(target, str) or not target:
        raise ValueError("invalid_pos_entry:target")
    if not isinstance(to_tag, str) or not to_tag:
        raise ValueError("invalid_pos_entry:to")
    if not isinstance(from_tag, str) or not from_tag:
        raise ValueError("invalid_pos_entry:from")  # P1-1：pos from 必填
    if scope not in ("global", "local"):
        raise ValueError("invalid_pos_entry:scope")
    occurrences = normalize_occurrences(entry.get("occurrences") or [])
    if not occurrences:
        return "dropped"

    confidence = float(entry.get("confidence", 0.0))
    if not 0 <= confidence <= 1:
        raise ValueError("invalid_pos_entry:confidence")
    entry = dict(
        entry,
        occurrences=occurrences,
        confidence=confidence,
        comment=str(entry.get("comment") or ""),
        source=str(entry.get("source") or ""),
        updated_at=str(entry.get("updated_at") or _now()),
    )

    target_identity = _normalize_identity(target)
    pos = corrections.setdefault("pos", [])
    new_keys = {_occurrence_key(occ) for occ in occurrences}
    candidates = [
        candidate
        for candidate in pos
        if isinstance(candidate, dict)
        and _normalize_identity(str(candidate.get("target") or "")) == target_identity
        and candidate.get("scope") == scope
    ]
    remaining: list[dict] = list(occurrences)
    mutated = False
    for candidate in candidates:
        cand_occurrences = normalize_occurrences(candidate.get("occurrences") or [])
        cand_keys = {_occurrence_key(occ) for occ in cand_occurrences}
        overlap = new_keys & cand_keys
        if not overlap:
            continue
        if confidence >= float(candidate.get("confidence", 0.0)):
            # 新條目勝：從候選移除重疊 occurrence
            survived = [occ for occ in cand_occurrences if _occurrence_key(occ) not in overlap]
            if survived:
                candidate["occurrences"] = survived
                candidate["comment"] = _append_comment(
                    candidate.get("comment", ""),
                    f"重疊 occurrence 由更高 confidence 修正取代（{_now()}）",
                )
            else:
                # 候選整條被取代 → 在勝者 comment 記審計注記（低者已移除）
                pos.remove(candidate)
                entry["comment"] = _append_comment(
                    entry.get("comment", ""),
                    f"取代 confidence {candidate.get('confidence')} 的舊修正（{_now()}）",
                )
            mutated = True
        else:
            # 候選勝：從新條目移除重疊 occurrence
            remaining = [occ for occ in remaining if _occurrence_key(occ) not in overlap]

    if not remaining:
        if mutated:
            corrections["revision"] = int(corrections.get("revision", 0)) + 1
        return "dropped"
    pos.append(dict(entry, occurrences=remaining))
    corrections["revision"] = int(corrections.get("revision", 0)) + 1
    return "written"


def upsert_ner_dict_tag(
    corrections: dict,
    tokens: list[str],
    tags: list[str],
) -> str:
    """把一條 NER dict_tags 寫入 ``corrections["ner_dict_tags"]``。

    identity = ``tuple(tokens)``（N-gram key，與 HanLP ``dict_tags`` 同形狀）：

    - 同 tokens + 同 tags → ``"unchanged"``（不 mutation、revision 不 +1）；
    - 同 tokens + 不同 tags → **保留既有**、回傳 ``"conflict"``（revision
      不 +1——dict_tags 純覆寫，衝突由人工續修入口決定）；
    - 成功寫入（新增）→ ``"written"``、revision +1。

    on-disk 固定 ``{"tokens": [...], "tags": [...]}``，不帶
    confidence/provenance/kind。空 token / 長度不符 → 明確錯誤。
    """
    tokens, tags = _validate_ner_tag_item({"tokens": tokens, "tags": tags})
    key = tuple(tokens)
    value = tuple(tags)
    ner_dict_tags = corrections.setdefault("ner_dict_tags", [])
    for item in ner_dict_tags:
        if not isinstance(item, dict):
            continue
        if tuple(item.get("tokens") or []) == key:
            if tuple(item.get("tags") or []) == value:
                return "unchanged"
            return "conflict"
    ner_dict_tags.append({"tokens": list(tokens), "tags": list(tags)})
    corrections["revision"] = int(corrections.get("revision", 0)) + 1
    return "written"


def mark_refined(
    corrections: dict,
    chapter: int,
    kinds: list[str],
    *,
    source_digest: str,
    now: str | None = None,
) -> None:
    """記錄一章的 refine provenance（kinds 合併；revision 為當前 corrections revision）。

    ``refined[chapter]`` 固定 shape ``{"kinds": [...], "revision": N,
    "source_digest": "...", "updated_at": "..."}``（**KEEP kinds**，既有
    consumer 依賴；P2-1 定案）。**P1-2**：``source_digest`` 為本次 refine
    所依的 sidecar raw digest——源文變更（HanLP 重跑 sidecar、digest 變）
    後，舊 record 不匹配 → 視為未 refined → LLM refine 重跑。

    **不遞增 revision**（metadata 記錄；alignment 判定靠
    ``refined[chapter].revision`` 自帶值）。
    """
    kinds = sorted(set(kinds))
    if not kinds:
        return
    refined = corrections.setdefault("refined", {})
    key = str(chapter)
    record = refined.get(key)
    if not isinstance(record, dict):
        record = {}
        refined[key] = record
    record["kinds"] = sorted(set(record.get("kinds") or []) | set(kinds))
    record["revision"] = int(corrections.get("revision", 0))
    record["source_digest"] = source_digest
    record["updated_at"] = now or _now()


def is_refined(
    corrections: dict,
    chapter: int,
    kinds: list[str],
    *,
    source_digest: str,
) -> bool:
    """該章是否已完成指定 kinds 的 refine pass（**kinds + source_digest 全匹配**）。

    P1-2：record 缺 ``source_digest``（舊格式）或與傳入 digest 不符 →
    視為未 refined（自然重跑 LLM pass，不靜默跳過新段落）。
    """
    kinds_set = set(kinds)
    if not kinds_set:
        return False
    record = (corrections.get("refined") or {}).get(str(chapter))
    if not isinstance(record, dict):
        return False
    if not isinstance(record.get("source_digest"), str) or not record["source_digest"]:
        return False
    if record["source_digest"] != source_digest:
        return False
    return kinds_set.issubset(set(record.get("kinds") or []))


def list_low_confidence(corrections: dict, threshold: float) -> list[dict]:
    """返回待人工檢視的低 confidence 條目（``review-nlp --show-low`` 用）。

    **只掃 ``pos``**（REDESIGN：NER 走 dict_tags 無 confidence 語意——
    ``ner_dict_tags`` 是等長 tuple 映射，全注入、無門檻過濾）。以
    ``confidence < threshold`` 判定——門檻調整後漏列/多列自然跟著走。
    """
    return [
        entry for entry in corrections.get("pos", []) if entry.get("confidence", 0.0) < threshold
    ]


__all__ = [
    "LEGACY_NER_MIGRATION_FILE",
    "MANUAL_DICT_FILE",
    "NER_BLACKLIST_FILE",
    "aggregate_lexical_evidence",
    "empty_corrections",
    "is_refined",
    "list_low_confidence",
    "load_corrections",
    "load_manual_dicts",
    "load_manual_ner_dict_tags",
    "load_ner_blacklist",
    "mark_refined",
    "ner_blacklist_identity",
    "ner_blacklist_identity_suffix",
    "ner_dict_tags_for_hanlp",
    "normalize_occurrences",
    "resolve_dict_state",
    "resolve_ner_dict_state",
    "reviewed_surfaces",
    "split_lexical_evidence",
    "upsert_ner_dict_tag",
    "upsert_pos",
    "write_corrections",
    "write_manual_dicts",
    "write_manual_ner_dict_tags",
]
