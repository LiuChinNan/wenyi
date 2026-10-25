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

__all__ = ["Occurrence", "grep_term", "parse_selection", "build_occurrence_context"]


@dataclass
class Occurrence:
    """单一出现位点。"""

    chapter: int
    segment: int
    occurrence: int
    surface: str
    snippet: str
    target: str | None = None


def grep_term(
    term: str,
    run_dir: str,
    *,
    skip_reviewed: bool = True,
) -> list[Occurrence]:
    """掃全書 `chapters/*.json` 段，列 term 出現位點。

    - `skip_reviewed=True` 時，過濾 `ner_candidates.csv` 中 `reviewed=true`
      的 **occurrence 位點**，但跳過判定基於**字元區間重疊**而非 occurrence 序號：
      occurrence 序號是「該 surface 在段內第 k 次出現」，`(chapter, segment, occurrence)`
      三元組會跨 surface 碰撞（梅屋敷 / 龍田川虎太郎 同段同 occurrence=1 互相遮蔽），
      且 `surface==term` 精確比對會讓「審全名 龍田川虎太郎 不遮蔽子串 grep 龍田川」。
      故對每段把 reviewed NER 的 surface 在 clean_source 上 `find` 第 k 次出現取字元
      區間，grep 命中區間與其重疊才跳過（偏移不重疊則互不遮蔽）。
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

    # 已審 NER occurrences（skip_reviewed 時用）。鍵為 (chapter, segment)，值為該段內
    # 已審 (surface, occurrence) 清單。跳過判定改用「字元區間重疊」（見下方 grep 迴圈），
    # 因 occurrence 序號是 per-surface、三元組會跨 surface 碰撞；字元區間不碰撞，且能讓
    # 「審 龍田川虎太郎 後 grep 龍田川（子串）仍跳過」成立。
    reviewed_occ: dict[tuple[int, int], list[tuple[str, int]]] = {}
    if skip_reviewed:
        csv_path = os.path.join(run_dir, "ner_candidates.csv")
        for row in read_ner_candidates_csv(csv_path):
            if not row.get("reviewed"):
                continue
            try:
                rch = int(row["chapter"])
                rseg = int(row["segment"])
                rocc = int(row["occurrence"])
            except (TypeError, ValueError):
                continue
            reviewed_occ.setdefault((rch, rseg), []).append(
                (row.get("surface") or "", rocc)
            )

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
            # 本段已審 NER 字元區間（clean_source 偏移）。occurrence 序號是 per-surface，
            # 故用 find 在 clean_source 上定位第 k 次出現取字元區間，而非序號。
            reviewed_spans: list[tuple[int, int]] = []
            if skip_reviewed:
                for surf, occ_k in reviewed_occ.get((ci, seg.index), []):
                    s = -1
                    for _ in range(occ_k):
                        s = clean_source.find(surf, s + 1)
                        if s == -1:
                            break
                    if s != -1:
                        reviewed_spans.append((s, s + len(surf)))
            # 找 term 在 clean_source 中的所有出現（1 起）
            occ = 0
            start = -1
            while True:
                start = clean_source.find(term, start + 1)
                if start == -1:
                    break
                occ += 1
                # 跳過與已審 NER 字元區間重疊的命中（字元級：避免跨 surface 序號碰撞，
                # 且審 龍田川虎太郎 後其子串 龍田川 同區間 → 跳過）
                if skip_reviewed and any(
                    not (start + len(term) <= rs or start >= re)
                    for (rs, re) in reviewed_spans
                ):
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
                        target=seg.target,
                    )
                )
    return occurrences


def build_occurrence_context(
    run_dir: str,
    term: str,
    *,
    max_hits: int = 5,
    before: int = 6,
) -> str:
    """構造術語出現文脈塊：`grep_term` 子串全書命中 → 前 `max_hits` 個 hit →
    每 hit 同章往前 `before` 段原文（`ch:seg` 標號）。

    純函數（`run_dir`, `term`）；零 hit 或無前文段 → 回傳 ""。
    供 CLI `glossary refine` 與 web refine/research 共用（SSOT，禁兩份實現）。
    證據蒐集語義：固定 `skip_reviewed=False`（已審 occurrence 仍是有效前文；
    review 隊列的 skip 語義禁帶入，否則全審術語永遠零文脈）。
    """
    from ..ingest.models import Chapter
    from ..pipeline.runstore import RunStore

    occurrences = grep_term(term, run_dir, skip_reviewed=False)
    if not occurrences:
        return ""
    hits = occurrences[:max_hits]
    store = RunStore(run_dir, create=False)
    chapter_cache: dict[int, Chapter | None] = {}
    lines: list[str] = []
    for occ in hits:
        ch = occ.chapter
        if ch not in chapter_cache:
            try:
                chapter_cache[ch] = store.load_chapter(ch)
            except (OSError, KeyError, TypeError, ValueError):
                chapter_cache[ch] = None
        chapter = chapter_cache[ch]
        if chapter is None:
            continue
        # 取該 hit 段前 `before` 個非空段原文（index 更小）
        preceding = [
            s for s in chapter.segments
            if s.index < occ.segment and (s.source or "").strip()
        ]
        for s in preceding[-before:]:
            lines.append(f"{ch}:{s.index}: {s.source}")
    if not lines:
        return ""
    return "【出現文脈（命中位點前文）\n" + "\n".join(lines)


def build_ruby_context(
    run_dir: str,
    term: str,
    *,
    max_hits: int = 1,
) -> str:
    """構造術語的 ruby 讀音文脈塊：掃全書章節，找首個含 ``term`` 且帶 ruby 標記

    ``〘kana〙`` 的段（作者讀音形式），回傳該段原文（含 ruby）。

    純函數（``run_dir``, ``term``）；零 hit 或無 ruby 段 → 回傳 ""。
    與 ``build_occurrence_context`` 同源但目的不同：此處要的是「帶作者讀音標記」
    的段落，供 refine 取得術語在原文中的振假名標注形式（glossary.reading 欄不準，
    故直接取自章節 source）。
    """
    from ..ingest.models import Chapter
    from ..pipeline.runstore import RunStore

    occurrences = grep_term(term, run_dir, skip_reviewed=False)
    if not occurrences:
        return ""
    candidate_chapters = sorted({occ.chapter for occ in occurrences})
    store = RunStore(run_dir, create=False)
    chapter_cache: dict[int, Chapter | None] = {}
    hits: list[str] = []
    for ch in candidate_chapters:
        if ch not in chapter_cache:
            try:
                chapter_cache[ch] = store.load_chapter(ch)
            except (OSError, KeyError, TypeError, ValueError):
                chapter_cache[ch] = None
        chapter = chapter_cache[ch]
        if chapter is None:
            continue
        for seg in chapter.segments:
            src = seg.source or ""
            if not src.strip():
                continue
            if term in strip_ruby_markers(src) and "〘" in src:
                hits.append(f"{ch}:{seg.index}: {src}")
                if len(hits) >= max_hits:
                    break
        if len(hits) >= max_hits:
            break
    if not hits:
        return ""
    return "【ruby 讀音文脈（含作者振假名標注的段）\n" + "\n".join(hits)


def parse_selection(raw: str) -> tuple[set[int], bool, bool, set[int]]:
    """解析 stdin 選號字串（svn resolve 式）。

    語法：`1,2 3-5 -11 -20-25 a/r`
    - `1,2` → 選 {1, 2}
    - `3-5` → 選 {3, 4, 5}
    - `-11` / `-20-25` → 從選集中**剔除** 11（或 20..25），剔除先收集，
      結尾統一從 `selected` 減除（`1-31 -11` → {1..31} - {11}）
    - `a` → accept all（全選；可與剔除併用：`a -5`）
    - `r` → reject all（全拒；與 `a` 同時出現時 `r` 優先）
    - 空輸入 → 全拒

    回傳 `(selected_set, accept_all, reject_all, excluded)`。`excluded` 為
    **原始剔除集**（已從 `selected` 減除，但仍原樣回傳）：`a -5` 的 selected
    為空集合，呼叫端須以「總數 N 折算」`set(range(1, N + 1)) - excluded`。
    非數字 token 維持既有「容忍忽略」語義。
    """
    raw = raw.strip()
    if not raw:
        return set(), False, True, set()  # 空輸入 = 全拒

    tokens = [token for token in re.split(r"[\s,]+", raw) if token]
    if any(token.lower() == "r" for token in tokens):
        return set(), False, True, set()
    accept_all = any(token.lower() == "a" for token in tokens)

    selected: set[int] = set()
    excluded: set[int] = set()
    # 解析 `1,2 3-5 -11` 混合格式；`-N` / `-N-M` 為剔除（前綴負號）
    for token in tokens:
        drop = token.startswith("-")
        body = token[1:] if drop else token
        bucket = excluded if drop else selected
        if re.fullmatch(r"\d+-\d+", body):
            lo, hi = body.split("-")
            lo_i, hi_i = int(lo), int(hi)
            if lo_i <= hi_i:
                bucket.update(range(lo_i, hi_i + 1))
        elif re.fullmatch(r"\d+", body):
            bucket.add(int(body))
        else:
            # 非數字 token（如 `a`/`r` 已處理，其餘忽略）
            pass
    if accept_all:
        return set(), True, False, excluded
    return selected - excluded, False, False, excluded
