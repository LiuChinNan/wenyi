"""修正載體（corrections.json，NLP 標注修正 SSOT）。

v12 設計（見 ``.trellis/tasks/08-10-T03-glossary-llm-loop/``，主上定案 A）：
LLM 對 HanLP 標注（POS/NER）的修正以 **corrections.json** 為唯一 SSOT
（``state/<book>/nlp/corrections.json``，POS+NER 合一、entries 帶
``kind``），取代 v10 的 pos.json/ner.json 雙檔。sidecar
（``nlp/ch{N}.nlp.json``）是 **只讀 raw baseline**（HanLP runner 唯一
寫入者），任何修正路徑不得寫 sidecar；overlay 是消費端（translate）
即時純函數（``refine.apply_pos_ner_overlay``），不落盤。

與 glossary.db 完全解耦：corrections 不 import glossary store、不寫入；
glossary 仍只由 extractor/refiner/manual 寫入。

corrections 結構：

.. code-block:: json

   {"schema_version": 1, "revision": 7,
    "refined": {"3": {"kinds": ["pos"], "revision": 7, "updated_at": "..."}},
    "entries": [
      {"kind": "pos", "target": "ペニス", "to": "NR", "from": "NN",
       "occurrences": [{"chapter": 3, "text_index": 15,
                        "segment_index": 17, "token": 5}],
       "scope": "global", "confidence": 0.97,
       "comment": "專名（器官），pos 應為 NR",
       "source": "prepare-nlp", "updated_at": "..."}]}

- ``occurrences`` 為 v10 雙 key：``text_index``（text_segments 過濾後序）
  與 ``segment_index``（chapter JSON 內原始 ``segment.index``），與
  ``SegmentRef.ref = ch{N}:text{M}:seg{K}`` 同構。
- **無 ``applied`` 欄位（v12 移除 v10 偏差）**：套用與否由消費端依
  ``confidence`` 與門檻即時判斷（overlay 只套用 ``confidence >= threshold``；
  ``--show-low`` 列 ``confidence < threshold``）。主上手改 corrections.json
  提升 confidence 即生效——這是「主上續修（100 分）」的核心通道。
- ``from``：現標注（from-match 防錯位）；POS 與 NER **皆必填**（P1-1：
  NER 修正只能改既有 span 型別，不能新增/刪除 span，故無「不限現型別」
  語意）。``to``：修正後標注。``kind`` ∈ {pos, ner}。
- ``refined``：per-chapter refine provenance（該章已跑到哪個 revision、
  已涵蓋哪些 kinds、**對應哪個 sidecar source_digest**——P1-2：digest
  不符（源文變更 → sidecar 重建）視為未 refined，LLM refine 自然重跑；
  缺 digest 的舊 record 亦視為未 refined）。
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any

from ..pipeline.runstore import write_json_atomic

#: corrections.json 的 schema 版本。
LEDGER_SCHEMA_VERSION = 1


def _now() -> str:
    """返回可讀的本地 ISO 時間戳（與 events.jsonl 同格式）。"""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def empty_corrections() -> dict:
    """返回空 corrections（檔案缺失時的起點）。"""
    return {
        "schema_version": LEDGER_SCHEMA_VERSION,
        "revision": 0,
        "refined": {},
        "entries": [],
    }


def load_corrections(path: str) -> dict:
    """讀取 corrections；檔案缺失時返回空 corrections。

    檔案存在但內容損壞時拋出錯誤，避免靜默丟失修正 SSOT——缺檔才代表
    「還沒有修正」。**P1-5：對已存在檔一次嚴格校驗**——schema_version /
    revision / refined / entries 型別任一不符立即
    ``ValueError("invalid_corrections:<reason>")``，**不做 setdefault 寬容
    補值**（此檔是主上人工續修入口，隱性型別漂移會延遲到 overlay 才炸）。
    """
    if not os.path.isfile(path):
        return empty_corrections()
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("invalid_corrections:not_object")
    if data.get("schema_version") != LEDGER_SCHEMA_VERSION:
        raise ValueError("invalid_corrections:schema_version")
    revision = data.get("revision")
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
        raise ValueError("invalid_corrections:revision")
    refined = data.get("refined")
    if not isinstance(refined, dict):
        raise ValueError("invalid_corrections:refined")
    entries = data.get("entries")
    if not isinstance(entries, list) or any(not isinstance(item, dict) for item in entries):
        raise ValueError("invalid_corrections:entries")
    return data


def write_corrections(path: str, corrections: dict) -> None:
    """原子寫入 corrections（``write_json_atomic`` 慣例）。"""
    write_json_atomic(path, corrections)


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


def _append_comment(comment: str, note: str) -> str:
    """把衝突裁定注記附加到既有 comment 之後。"""
    if not comment:
        return note
    return f"{comment}；{note}"


def _entry_identity(entry: dict) -> tuple[str | None, str | None]:
    """返回條目的衝突 identity ``(target, kind)``（同 target+kind 才互斥）。"""
    target = entry.get("target")
    kind = entry.get("kind")
    if not isinstance(target, str) or not isinstance(kind, str):
        return None, None
    return target, kind


def upsert_entry(corrections: dict, entry: dict) -> str:
    """把一條修正寫入 corrections（revision+1、同 target+kind+occurrence 衝突裁定）。

    衝突規則（同 store.py upsert_term 模式）：同 ``target`` 且同 ``kind``
    且 occurrence 重疊的既有條目，confidence 高者勝——勝者保留重疊
    occurrence，敗者移除重疊 occurrence（若清空則整條移除），並在敗者
    comment 記注記。

    Parameters
    ----------
    corrections: 被就地更新的 corrections dict（單檔、POS+NER 合一）。
    entry: 新修正條目（含 kind/target/to/from/occurrences/scope/
        confidence/comment/source/updated_at）。``from`` 為現標注
        （**P1-1：pos 與 ner 皆必填**——NER 只能改既有 span 型別）。

    Returns
    -------
    str
        ``"written"``（已寫入）／``"dropped"``（occurrence 全數被更高
        confidence 條目壓制，未寫入）。
    """
    entries = corrections.setdefault("entries", [])
    occurrences = normalize_occurrences(entry.get("occurrences") or [])
    if not occurrences:
        return "dropped"
    entry = dict(entry, occurrences=occurrences)

    target, kind = _entry_identity(entry)
    new_keys = {_occurrence_key(occ) for occ in occurrences}
    candidates = [
        candidate
        for candidate in entries
        if candidate.get("target") == target and candidate.get("kind") == kind
    ]
    remaining: list[dict] = list(occurrences)
    mutated = False
    for candidate in candidates:
        cand_occurrences = normalize_occurrences(candidate.get("occurrences") or [])
        cand_keys = {_occurrence_key(occ) for occ in cand_occurrences}
        overlap = new_keys & cand_keys
        if not overlap:
            continue
        if entry.get("confidence", 0.0) >= candidate.get("confidence", 0.0):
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
                entries.remove(candidate)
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
    entries.append(dict(entry, occurrences=remaining))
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

    ``refined[chapter]`` 是「該章已跑到哪個 revision、涵蓋哪些 kinds、
    對應哪個 sidecar digest」的 SSOT，refine 層冪等判斷（prepare-nlp
    全書 pass）使用。**P1-2**：``source_digest`` 為本次 refine 所依的
    sidecar raw digest——源文變更（HanLP 重跑 sidecar、digest 變）後，
    舊 record 不匹配 → 視為未 refined → LLM refine 重跑。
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

    v12：無 ``applied`` 欄位，以 ``confidence < threshold`` 判定——門檻
    調整後漏列/多列都自然跟著 threshold 走。
    """
    return [
        entry
        for entry in corrections.get("entries", [])
        if entry.get("confidence", 0.0) < threshold
    ]


def to_dict_tags_projection(
    corrections: dict,
    *,
    threshold: float = 0.9,
) -> dict[str, str]:
    """從 corrections 生成 HanLP ``dict_tags`` 投影（T06 注入通道的基底映射）。

    只取 ``scope=global`` 且 ``confidence >= threshold`` 的條目（低
    confidence 不套用的語意與 overlay 一致）；同 target 多條時保留首見
    （corrections 順序穩定、確定性）。local 條目不入投影。

    **投影形狀（主上 2026-08-12 定案，見 flow-diagrams.md 圖 2「T06
    dict_tags 投影契約」）**：本函式回傳的 ``word→tag`` 純映射是 POS 通道
    的直接形狀（value = pos tag）；**NER 通道須在此基底上再轉 BMESO +
    N-gram key**——key 為 ``tuple``（2 prefix + target 或 target + 2
    suffix）、value 為等長 BMESO tag tuple（如 ``{('前1','前2','實體詞'):
    ('O','O','S-TYPE')}``），由 T06 依 scope=global 的 ner 條目組裝。
    """
    projection: dict[str, str] = {}
    for entry in corrections.get("entries", []):
        if entry.get("scope") != "global":
            continue
        if entry.get("confidence", 0.0) < threshold:
            continue
        target = entry.get("target")
        tag = entry.get("to")
        if isinstance(target, str) and target and isinstance(tag, str) and tag:
            projection.setdefault(target, tag)
    return projection


__all__ = [
    "LEDGER_SCHEMA_VERSION",
    "empty_corrections",
    "is_refined",
    "list_low_confidence",
    "load_corrections",
    "mark_refined",
    "normalize_occurrences",
    "to_dict_tags_projection",
    "upsert_entry",
    "write_corrections",
]
