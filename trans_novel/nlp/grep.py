"""術語 grep：掃全書段，列 surface 出現位點，供人審選號（svn resolve 式）。

`grep_term(term, run_dir, skip_reviewed)` 掃 `chapters/*.json` 段 source
列出位點；`skip_reviewed` 過濾 `ner_candidates.csv` reviewed=true 的
**occurrence 位點**（occurrence 級，非 surface 級）。
`parse_selection` 解析 stdin 選號（`1,2 3-5 a/r`），`a`=accept all、
`r`=reject all。
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

from ..ingest.epub_reader import ruby_clean_to_bearing, strip_ruby_markers

__all__ = ["Occurrence", "grep_term", "parse_selection"]


@dataclass
class Occurrence:
    """單一出現位點。"""

    chapter: int
    segment: int
    occurrence: int
    surface: str
    snippet: str


def grep_term(
    term: str,
    run_dir: str,
    *,
    skip_reviewed: bool = True,
) -> list[Occurrence]:
    """掃全書 `chapters/*.json` 段，列 term 出現位點。

    - `skip_reviewed=True` 時，過濾 `ner_candidates.csv` 中 `reviewed=true`
      的 **occurrence 位點**（`(chapter, segment, occurrence)` 三元 key，
      occurrence 級——prd「過濾已在 manual_dict 命中且 keep=1 的
      occurrence」；非 surface 級：同 surface 其餘未審 occurrence 仍列出，
      人審選號 1,2,3,5 後重跑 grep 只剩第 4 處）。
    - 回傳 `Occurrence` 清單（chapter/segment/occurrence/surface/snippet）。
    """
    from ..pipeline.runstore import RunStore
    from .ledger import read_ner_candidates_csv

    store = RunStore(run_dir, create=False)
    try:
        manifest = store.load_manifest()
        indices = [item["index"] for item in manifest.get("chapters", [])]
    except (OSError, KeyError, TypeError, ValueError):
        return []

    # 已審 occurrence 位點集合（skip_reviewed 時過濾；occurrence 級）
    reviewed_keys: set[tuple[int, int, int]] = set()
    if skip_reviewed:
        csv_path = os.path.join(run_dir, "ner_candidates.csv")
        reviewed_keys = {
            (row["chapter"], row["segment"], row["occurrence"])
            for row in read_ner_candidates_csv(csv_path)
            if row.get("reviewed")
        }

    occurrences: list[Occurrence] = []
    for ci in indices:
        try:
            chapter_obj = store.load_chapter(ci)
        except (OSError, KeyError, TypeError, ValueError):
            continue
        for seg in chapter_obj.segments:
            source = seg.source or ""
            if not source:
                continue
            # ruby-aware：source 可能帶 ``〘…〙`` 注音，匹配在剥离後的乾淨文本
            # 上做，snippet 還原回帶 ruby 原文（occurrence 序號以乾淨文本計序，
            # 與 apply 的 locate 一致）。
            clean_source = strip_ruby_markers(source)
            # 找 term 在 clean_source 中的所有出現（1 起）
            occ = 0
            start = -1
            while True:
                start = clean_source.find(term, start + 1)
                if start == -1:
                    break
                occ += 1
                # 跳過已審位點（occurrence 級）
                if skip_reviewed and (ci, seg.index, occ) in reviewed_keys:
                    continue
                bear_start = ruby_clean_to_bearing(source, start)
                bear_end = ruby_clean_to_bearing(source, start + len(term))
                snippet = source[max(0, bear_start - 20) : bear_end + 20]
                occurrences.append(
                    Occurrence(
                        chapter=ci,
                        segment=seg.index,
                        occurrence=occ,
                        surface=term,
                        snippet=snippet,
                    )
                )
    return occurrences


def parse_selection(raw: str) -> tuple[set[int], bool, bool]:
    """解析 stdin 選號字串（svn resolve 式）。

    語法：`1,2 3-5 a/r`
    - `1,2` → 選 {1, 2}
    - `3-5` → 選 {3, 4, 5}
    - `a` → accept all（全選）
    - `r` → reject all（全拒）

    回傳 `(selected_set, accept_all, reject_all)`。
    """
    raw = raw.strip()
    if not raw:
        return set(), False, True  # 空輸入 = 全拒

    accept_all = raw.lower() == "a"
    reject_all = raw.lower() == "r"
    if accept_all:
        return set(), True, False
    if reject_all:
        return set(), False, True

    selected: set[int] = set()
    # 解析 `1,2 3-5` 混合格式
    for token in re.split(r"[\s,]+", raw):
        token = token.strip()
        if not token:
            continue
        if re.fullmatch(r"\d+-\d+", token):
            lo, hi = token.split("-")
            lo_i, hi_i = int(lo), int(hi)
            if lo_i <= hi_i:
                selected.update(range(lo_i, hi_i + 1))
        elif re.fullmatch(r"\d+", token):
            selected.add(int(token))
        else:
            # 非數字 token（如 `a`/`r` 已處理，其餘忽略）
            pass
    return selected, False, False
