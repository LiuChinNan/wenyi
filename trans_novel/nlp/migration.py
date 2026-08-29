"""Legacy NER migration（T06 職責，契約 5.1，2026-08-13 主上裁示）。

舊 v12 corrections.json（帶 ``entries`` 欄位）load 時由 T05 fail-fast 並落
遷移清單 ``state/<book>/nlp/legacy_ner_migration.json``（shape
``{"entries": [<raw v12 entries>]}``）。舊 NER entry 只存
target/from/to/occurrences（chapter/text_index/segment_index/token），**缺
N-gram context**——本模組以 **sidecar raw token 序為唯一可信出處**重建
``2 prefix + target``（或 ``target + 2 suffix``）N-gram，產出候選
``ner_dict_tags``（BMESO）供人工 review 後寫入 corrections。

**禁止自動猜 N-gram**（主上 2026-08-13 13:36「空想的 error 沒資格參與
決策」）：任何無 sidecar 出處的轉換都是空想——sidecar 缺 / segment 缺 /
target 對不上 / entry 無 occurrences → fail-fast
``ValueError("invalid_corrections:legacy_entries_requires_manual_migration")``。

**流程**（契約 5.1）：
1. ``read_migration_list`` 讀 T05 落盤的清單；
2. ``build_candidates`` 逐條重建（sidecar token 序為出處），產候選清單；
3. ``write_candidates`` 落檔（``ner_dict_tags.candidates.json``）供人工 review；
4. 人工 review 後 ``merge_candidates`` 寫入 corrections ``ner_dict_tags``
   （經 ``ledger.upsert_ner_dict_tag``：identity = tuple(tokens)；
   written → revision+1；conflict 保留既有）。

**寫入安全**：本模組**不自行取 ``RunStore.lock()``**——caller owns lock
（P2-2，沿 ledger 契約）；merge 只 mutate 傳入的 corrections dict，caller
review 完成後以 ``write_corrections`` 原子落盤。**不自動覆寫 corrections**
（人工 review 是流程硬性步驟）。
"""

from __future__ import annotations

import json
import os
from typing import Any

from ..pipeline.runstore import write_json_atomic
from .ledger import LEGACY_NER_MIGRATION_FILE, upsert_ner_dict_tag

#: 候選檔名（人工 review 入口；merge 通過前不碰 corrections）。
CANDIDATES_FILE = "ner_dict_tags.candidates.json"

#: 缺出處 fail-fast 錯誤碼（沿 T05 load 同一錯誤碼，prd 契約 5.1）。
_FAILFAST_CODE = "invalid_corrections:legacy_entries_requires_manual_migration"


def _failfast(detail: str) -> ValueError:
    """缺出處錯誤（sidecar/segment/target/occurrences 任一無法重建）。"""
    return ValueError(f"{_FAILFAST_CODE}：{detail}")


def read_migration_list(path: str) -> list[dict]:
    """讀遷移清單（T05 產物 ``{"entries": [...]}``）並校驗形狀。

    缺檔 → 空清單（無待遷移 NER）；清單非 dict / ``entries`` 非 list →
    ``ValueError("invalid_legacy_ner_migration:<reason>")``。
    """
    if not os.path.isfile(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("invalid_legacy_ner_migration:not_object")
    entries = data.get("entries")
    if not isinstance(entries, list):
        raise ValueError("invalid_legacy_ner_migration:entries")
    return entries


def _occurrence_int(occurrence: Any, field: str) -> int:
    """occurrence 單一欄位須為非負整數，否則 fail-fast（出處不可信）。"""
    if not isinstance(occurrence, dict):
        raise _failfast("occurrence 須為 dict")
    value = occurrence.get(field)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise _failfast(f"occurrence.{field} 須為非負整數")
    return value


def find_segment(sidecar: dict, segment_index: int) -> dict | None:
    """依 ``segments[].index`` **值**找 sidecar 段（T05 同構：禁用數組位置）。

    sidecar 含空段時數組位置 ≠ index 值，配對一律以 index 值。
    """
    for seg in sidecar.get("segments") or []:
        if isinstance(seg, dict) and seg.get("index") == segment_index:
            return seg
    return None


def target_span_len(tokens: list[str], token: int, target: str) -> int:
    """回傳 target 在 ``tokens[token:]`` 的連續 token 跨度（未命中回 0）。

    以 ``"".join(tokens[token:token+n]) == target`` 判定——實錘：ja/zh MTL
    token 直接拼接還原源文（test_nlp_real.py flat_tok 同款）。**不猜**：
    只比連續相鄰 token，非連續拼接即使字元等價也不命中。
    """
    if token < 0 or token >= len(tokens):
        return 0
    for span in range(1, len(tokens) - token + 1):
        if "".join(tokens[token : token + span]) == target:
            return span
    return 0


def _bmeso_tags(span: int, label: str) -> list[str]:
    """BMESO 標注集：單 token ``S-<label>``；多 token 用 ``B/I/E`` 拆分。"""
    if span == 1:
        return [f"S-{label}"]
    if span == 2:
        return [f"B-{label}", f"E-{label}"]
    return [f"B-{label}"] + [f"I-{label}"] * (span - 2) + [f"E-{label}"]


def build_ngram(tokens: list[str], token: int, span: int, label: str) -> dict:
    """重建 N-gram：優先 ``2 prefix + target``；prefix 不足 2 → ``target +
    2 suffix``。

    段頭且 suffix 不足兩個時不可產生 target-only key：現行 dict_tags 契約只
    接受上述兩種含兩個局部 context 的 N-gram，target-only 會把同詞異義重新
    擴散為全域覆寫。雖然 sidecar 可證明 target 出現，仍不構成可安全遷移的
    dict_tags 證據，故 fail-fast 交人工處理。

    回傳 on-disk ``{"tokens": [...], "tags": [...]}``（與 corrections
    ``ner_dict_tags`` 同構；context token 標 ``O``）。
    """
    tags = _bmeso_tags(span, label)
    if token >= 2:
        return {
            "tokens": tokens[token - 2 : token + span],
            "tags": ["O", "O"] + tags,
        }
    if token + span + 2 <= len(tokens):
        return {
            "tokens": tokens[token : token + span + 2],
            "tags": tags + ["O", "O"],
        }
    raise _failfast("target 前後皆無足夠兩個 context token")


def occurrence_to_candidate(entry: dict, occurrence: Any, sidecar: dict) -> dict:
    """單一 occurrence → 候選 ner_dict_tags（含 review provenance）。

    fail-fast（缺出處一律同一錯誤碼 ``_FAILFAST_CODE``）：
    - segment 缺（sidecar 無該 ``segment_index`` 值）；
    - target 對不上（token 起點拼接不還原 target）；
    - entry 缺 target / to 標籤；occurrence 欄位非非負整數。

    回傳 ``{"tokens", "tags", "target", "to", "occurrence"}``——tokens/tags
    為可寫入 corrections 的形狀（merge 時取用），其餘供人工 review 對照。
    """
    chapter = _occurrence_int(occurrence, "chapter")
    text_index = _occurrence_int(occurrence, "text_index")
    segment_index = _occurrence_int(occurrence, "segment_index")
    token = _occurrence_int(occurrence, "token")
    seg = find_segment(sidecar, segment_index)
    if seg is None:
        raise _failfast(f"chapter {chapter} 找不到 segment index {segment_index}")
    tokens = seg.get("tok")
    if not isinstance(tokens, list):
        raise _failfast(f"chapter {chapter} segment {segment_index} tok 非清單")
    target = entry.get("target")
    label = entry.get("to")
    if not isinstance(target, str) or not target:
        raise _failfast(f"entry 缺 target（chapter {chapter}）")
    if not isinstance(label, str) or not label:
        raise _failfast(f"target「{target}」缺 to 標籤")
    span = target_span_len(tokens, token, target)
    if span == 0:
        raise _failfast(
            f"chapter {chapter} segment {segment_index} token {token} 找不到 target「{target}」"
        )
    ngram = build_ngram(tokens, token, span, label)
    return {
        "tokens": ngram["tokens"],
        "tags": ngram["tags"],
        "target": target,
        "to": label,
        "occurrence": {
            "chapter": chapter,
            "text_index": text_index,
            "segment_index": segment_index,
            "token": token,
        },
    }


def entry_to_candidates(entry: dict, sidecar: dict) -> list[dict]:
    """單一 NER entry → 候選清單（逐 occurrence；相同 (tokens, tags) 去重）。

    **同章 sidecar**：跨章 occurrences 由 ``build_candidates`` 依
    ``occurrence.chapter`` 分組載入後逐章呼叫本函式。entry 無 occurrences
    → fail-fast（無位置無從重建；資料不丟、需人工處理）。
    """
    occurrences = entry.get("occurrences")
    if not isinstance(occurrences, list) or not occurrences:
        raise _failfast(f"target「{entry.get('target')}」無 occurrences 出處")
    seen: set[tuple[tuple[str, ...], tuple[str, ...]]] = set()
    out: list[dict] = []
    for occurrence in occurrences:
        candidate = occurrence_to_candidate(entry, occurrence, sidecar)
        key = (tuple(candidate["tokens"]), tuple(candidate["tags"]))
        if key in seen:
            continue
        seen.add(key)
        out.append(candidate)
    return out


def build_candidates(store, migration_path: str | None = None) -> list[dict]:
    """driver：讀遷移清單 → 逐 NER entry 重建候選（sidecar token 序為出處）。

    - **只處理 ``kind == "ner"`` 的 entry**——pos 條目屬人工結構 B 搬遷
      （搬進 corrections ``pos``），不在 NER dict_tags 通道；
    - 逐 occurrence 依 ``occurrence.chapter`` 載入 sidecar（缺 → fail-fast）；
    - 全清單去重（相同 tokens+tags 保留首見，確定性）；
    - 回傳候選清單（**未寫檔**；caller 依流程以 ``write_candidates`` 落檔）。

    ``store`` 需提供 ``load_nlp_chapter(ci) -> dict | None``（RunStore）。
    """
    path = migration_path or os.path.join(store.nlp_dir, LEGACY_NER_MIGRATION_FILE)
    entries = read_migration_list(path)
    sidecar_cache: dict[int, dict] = {}
    seen: set[tuple[tuple[str, ...], tuple[str, ...]]] = set()
    out: list[dict] = []
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("kind") != "ner":
            continue
        occurrences = entry.get("occurrences")
        if not isinstance(occurrences, list) or not occurrences:
            raise _failfast(f"target「{entry.get('target')}」無 occurrences 出處")
        for occurrence in occurrences:
            chapter = _occurrence_int(occurrence, "chapter")
            if chapter not in sidecar_cache:
                sidecar = store.load_nlp_chapter(chapter)
                if not isinstance(sidecar, dict):
                    raise _failfast(f"chapter {chapter} 無 sidecar（無法重建 N-gram）")
                sidecar_cache[chapter] = sidecar
            candidate = occurrence_to_candidate(entry, occurrence, sidecar_cache[chapter])
            key = (tuple(candidate["tokens"]), tuple(candidate["tags"]))
            if key in seen:
                continue
            seen.add(key)
            out.append(candidate)
    return out


def write_candidates(path: str, candidates: list[dict]) -> None:
    """候選落檔（``{"entries": [...]}``，原子寫）供人工 review。

    候選帶 provenance（occurrence/target/to）方便對照；merge 只取
    tokens/tags，provenance 不進 corrections。
    """
    write_json_atomic(path, {"entries": candidates})


def merge_candidates(corrections: dict, candidates: list[dict]) -> list[str]:
    """人工 review 通過後，把候選 merge 進 corrections ``ner_dict_tags``。

    經 ``ledger.upsert_ner_dict_tag``（identity = tuple(tokens)）：
    - ``"written"`` → revision+1；``"unchanged"`` → 不 mutation；
      ``"conflict"`` → 保留既有（人工續修入口決定）；
    - 逐條回傳 status（與 candidates 同序）；候選缺 tokens/tags → 由
      upsert 校驗拋 ``invalid_ner_dict_tags:*``（沿嚴格校驗契約）。

    **不自動覆寫 corrections**：merge 只 mutate 傳入的 dict；caller 需已持
    ``RunStore.lock()``，review 完成後以 ``ledger.write_corrections`` 原子落盤。
    """
    statuses: list[str] = []
    for candidate in candidates:
        if not isinstance(candidate, dict):
            raise ValueError("invalid_legacy_ner_migration:candidate")
        tokens = candidate.get("tokens")
        tags = candidate.get("tags")
        if not isinstance(tokens, list) or not isinstance(tags, list):
            raise ValueError("invalid_legacy_ner_migration:candidate_fields")
        statuses.append(upsert_ner_dict_tag(corrections, tokens, tags))
    return statuses


__all__ = [
    "CANDIDATES_FILE",
    "build_candidates",
    "build_ngram",
    "entry_to_candidates",
    "find_segment",
    "merge_candidates",
    "occurrence_to_candidate",
    "read_migration_list",
    "target_span_len",
    "write_candidates",
]
