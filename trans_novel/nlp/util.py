"""NLP 命令顯示/掃描共用輔助（自 ``cli.py`` 搬遷，2026-09-12 nlp-refactor R1）。

收攏 8 個原 ``_nlp_*`` 輔助，去下劃線前綴變包內公開名。
行為與 cli.py 原實作逐字一致（渲染 byte-identical）。

- ``pad_display``：EAW 感知 padding（寬字元占 2 格、窄字元 1 格，經 rich ``cell_len``）。
- ``segment_search_text``：段級檢索空間（sentences join；缺 sentences 回退 tok join；皆無回 None）。
- ``tok_offsets``：tok 串接偏移表（空 tok 佔 [k, k)）。
- ``find_ranges``：pattern 重疊命中範圍。
- ``ranges_to_tok_indices``：命中字元範圍 → 覆蓋的 tok index 集合。
- ``get_cached_translation``：章檔 index→target 快取（缺章檔回 None）。
- ``print_hit_segment`` / ``render_occurrence``：EAW 對齊 + 命中反白渲染。
"""

from __future__ import annotations

from rich.cells import cell_len
from rich.console import Console
from rich.text import Text

from ..pipeline.runstore import RunStore

__all__ = [
    "anchor_exists",
    "find_ranges",
    "load_sidecar_seg",
    "print_occurrences",
    "get_cached_translation",
    "nlp_util_scan",
    "pad_display",
    "print_hit_segment",
    "ranges_to_tok_indices",
    "render_occurrence",
    "segment_search_text",
    "tok_offsets",
]

#: 模組級 Console（與 cli.py 用法一致；測試可替換為寫入 StringIO 的 Console）。
console = Console()


def pad_display(text: str, width: int) -> str:
    """以顯示寬度補齊空白（EAW 感知；``str.ljust`` 對日文寬字元會錯位）。

    tok 日文寬字元占 2 格、pos 英文窄字元占 1 格（unicodedata
    east_asian_width，經 rich ``cell_len``）。
    """
    return text + " " * max(width - cell_len(text), 0)


def segment_search_text(seg: dict) -> str | None:
    """回傳段級檢索空間：``"".join(seg["sentences"])``（sentence == source 保真）。

    缺 sentences 的舊 sidecar（EOS 從未啟用 / 舊切句版）→ 回退 tok 串接
    （真書實錘 join(tok) == join(sentences) == source）；兩者皆無 → None（跳過）。
    """
    sentences = seg.get("sentences")
    if isinstance(sentences, list):
        return "".join(str(s) for s in sentences)
    tok = seg.get("tok")
    if isinstance(tok, list):
        return "".join(str(t) for t in tok)
    return None


def tok_offsets(tok: list[str]) -> list[tuple[int, int]]:
    """tok 串接偏移表：tok[i] 佔 ``[start, end)``；空字串 tok 佔 0 偏移 ``[k, k)``。"""
    offsets: list[tuple[int, int]] = []
    pos = 0
    for t in tok:
        offsets.append((pos, pos + len(t)))
        pos += len(t)
    return offsets


def find_ranges(text: str, pattern: str) -> list[tuple[int, int]]:
    """找 pattern 在 text 中的所有（重疊）出現範圍 ``[start, end)``。"""
    ranges: list[tuple[int, int]] = []
    start = 0
    while True:
        idx = text.find(pattern, start)
        if idx < 0:
            break
        ranges.append((idx, idx + len(pattern)))
        start = idx + 1  # 重疊偵測（空 pattern 已於命令層拒絕）
    return ranges


def ranges_to_tok_indices(
    ranges: list[tuple[int, int]], offsets: list[tuple[int, int]]
) -> set[int]:
    """命中字元範圍 → 覆蓋的 tok index 集合（跨 tok 邊界命中 → 每個命中 tok 都算）。

    空字串 tok（``[k, k)``）不與非空命中範圍交疊 → 永不命中（佔 0 偏移，
    真書 ch5 seg 6 實錘有 16 個空 tok）。
    """
    hits: set[int] = set()
    walk = 0
    for rstart, rend in ranges:
        while walk < len(offsets) and offsets[walk][1] <= rstart:
            walk += 1
        j = walk
        while j < len(offsets) and offsets[j][0] < rend:
            hits.add(j)
            j += 1
    return hits


def get_cached_translation(
    store: RunStore, ch_num: int, seg_idx: int, cache: dict[int, dict[int, str] | None]
) -> str | None:
    """取某段譯文（讀章檔建 index→target 映射並快取；缺章檔/JSON 畸形/段缺失/空 target 回 None）。

    同章多命中段共用一次章檔讀取（O(chapters) 次 I/O，非 O(hits)）；
    章檔缺失為常態（未翻譯），靜默跳過不報錯。
    """
    if ch_num not in cache:
        try:
            chapter = store.load_chapter(ch_num)
            cache[ch_num] = {
                seg.index: seg.target
                for seg in chapter.segments
                if isinstance(seg.target, str) and seg.target.strip()
            }
        except (OSError, ValueError):
            cache[ch_num] = None
    mapping = cache[ch_num]
    if mapping is None:
        return None
    target = mapping.get(seg_idx)
    if isinstance(target, str) and target.strip():
        return target
    return None


def print_hit_segment(
    ch: str, seg: dict, hit_toks: set[int], before: int, after: int, translation: str | None = None
) -> bool:
    """對齊顯示一個命中段（段標頭 + tok 行 + pos 行 + 譯文行）；回傳是否印出。

    窗口 = 首命中前 ``before`` + 末命中後 ``after``（token 單位、限同段、
    clamp 到段邊界）；多命中同段顯示一次（窗口 = 並集）。命中 tok Rich
    反白（bold + yellow，P2-9 ``Text()`` 關閉 markup 解讀）；對齊 = EAW
    感知 padding（pos 行右對齊欄寬）。tok 空 → 不印（回 False）。
    """
    tok = [str(t) for t in (seg.get("tok") or [])]
    if not tok or not hit_toks:
        return False
    pos = seg.get("pos") or []
    first = min(hit_toks)
    last = max(hit_toks)
    lo = max(0, first - before)
    hi = min(len(tok) - 1, last + after)
    console.print(Text(f"[{ch}.nlp.json:{seg.get('index', '?')}]", style="bold"))
    tok_line = Text()
    pos_line = Text()
    for i in range(lo, hi + 1):
        col_width = cell_len(f"({i}) {tok[i]}")
        label = f"({i}) "
        tok_line.append(label)
        tok_line.append(tok[i], style="bold yellow" if i in hit_toks else None)
        tok_line.append(pad_display("", col_width - cell_len(label) - cell_len(tok[i])))
        tok_line.append("  ")
        pos_value = str(pos[i]) if i < len(pos) else ""
        pos_line.append(pad_display("", col_width - cell_len(pos_value)))
        pos_line.append(pos_value)
        pos_line.append("  ")
    console.print(tok_line)
    if pos:
        console.print(pos_line)
    if translation:
        console.print(Text(f"  → 譯文：{translation}"))
    console.print()
    return True


def render_occurrence(
    n: int,
    ch: int,
    seg_index: int,
    occurrence: int,
    surface: str,
    tok: list[str],
    pos: list[str],
    hit_toks: set[int],
    before: int,
    after: int,
    translation: str | None = None,
) -> bool:
    """渲染單一 occurrence 塊（`[n] ch:seg:occ surface` + tok 行 + pos 行 + 譯文行）。

    與 ``print_hit_segment`` 共用對齊/反白邏輯（EAW 感知 padding、命中
    bold yellow 反白）。窗口 = 命中前後 ``before``/``after``（token 單位、
    clamp 到段邊界）。``translation`` 為 None 時省略譯文行。
    無 tok / 無命中 → 回 False（呼叫端退化為 snippet 行）。
    """
    if not tok or not hit_toks:
        return False
    first = min(hit_toks)
    last = max(hit_toks)
    lo = max(0, first - before)
    hi = min(len(tok) - 1, last + after)
    console.print(Text(f"  [{n}] {ch}:{seg_index}:{occurrence} {surface}", style="bold"))
    tok_line = Text()
    pos_line = Text()
    for i in range(lo, hi + 1):
        col_width = cell_len(f"({i}) {tok[i]}")
        label = f"({i}) "
        tok_line.append(label)
        tok_line.append(tok[i], style="bold yellow" if i in hit_toks else None)
        tok_line.append(pad_display("", col_width - cell_len(label) - cell_len(tok[i])))
        tok_line.append("  ")
        pos_value = str(pos[i]) if i < len(pos) else ""
        pos_line.append(pad_display("", col_width - cell_len(pos_value)))
        pos_line.append(pos_value)
        pos_line.append("  ")
    console.print(tok_line)
    if pos:
        console.print(pos_line)
    if translation:
        console.print(Text(f"    → 譯文：{translation}"))
    console.print()
    return True


def print_occurrences(
    occurrences: list,
    store: RunStore,
    term: str,
    before: int,
    after: int,
) -> None:
    """列出 occurrence 位點（完整 morph 塊：`[n] ch:seg:occ surface` + tok 行 + pos 行 + 譯文行）。

    複用共享渲染器 ``render_occurrence``；sidecar 缺失 / 無 tok / 無命中
    → 退化為原 snippet 行（不崩）。索引統一為冒號 ``ch:seg:occ``，可直接貼進 ``--idx``。
    """
    sidecar_cache: dict[int, dict[int, dict]] = {}
    translation_cache: dict[int, dict[int, str] | None] = {}
    for n, occ in enumerate(occurrences, 1):
        segs = load_sidecar_seg(store, occ.chapter, sidecar_cache)
        seg = segs.get(occ.segment)
        if seg is None:
            console.print(
                f"  [{n}] {occ.chapter}:{occ.segment}:{occ.occurrence} {occ.surface} "
                f"...{occ.snippet}..."
            )
            continue
        tok = [str(t) for t in (seg.get("tok") or [])]
        pos_list = seg.get("pos") or []
        hit_toks: set[int] = set()
        search_text = segment_search_text(seg)
        if search_text is not None:
            start = -1
            found = 0
            while True:
                start = search_text.find(term, start + 1)
                if start == -1:
                    break
                found += 1
                if found == occ.occurrence:
                    hit_toks = ranges_to_tok_indices(
                        [(start, start + len(term))], tok_offsets(tok)
                    )
                    break
        translation = get_cached_translation(store, occ.chapter, occ.segment, translation_cache)
        if not render_occurrence(
            n,
            occ.chapter,
            occ.segment,
            occ.occurrence,
            occ.surface,
            tok,
            pos_list,
            hit_toks,
            before,
            after,
            translation,
        ):
            console.print(
                f"  [{n}] {occ.chapter}:{occ.segment}:{occ.occurrence} {occ.surface} "
                f"...{occ.snippet}..."
            )


def load_sidecar_seg(store: RunStore, ch: int, cache: dict[int, dict[int, dict]]) -> dict[int, dict]:
    """載入指定章 NLP sidecar 的 segments，建 ``{seg_index: seg}`` 映射（按章快取）。

    sidecar 缺失 → 回傳空 dict（呼叫端退化為 snippet 行，不崩）。
    """
    if ch not in cache:
        sidecar = store.load_nlp_chapter(ch)
        cache[ch] = (
            {s.get("index"): s for s in (sidecar.get("segments") or [])}
            if sidecar is not None
            else {}
        )
    return cache[ch]


def anchor_exists(store: RunStore, ch: int, seg: int, occ: int, term: str) -> bool:
    """校验 --idx 锚点在 NLP sidecar 实际存在（segment 索引 + occurrence 索引有效）。

    载入 ``store.load_nlp_chapter(ch)``：sidecar 缺失 / segment 索引不存在 /
    段内 term 出现次数 < occ → 锚点不存在（早退，不写 term、不 keep=1）。
    """
    sidecar = store.load_nlp_chapter(ch)
    if sidecar is None:
        return False
    segs = {s.get("index"): s for s in (sidecar.get("segments") or [])}
    seg_data = segs.get(seg)
    if seg_data is None:
        return False
    source = segment_search_text(seg_data)
    if source is None:
        return False
    count = 0
    start = -1
    while True:
        start = source.find(term, start + 1)
        if start == -1:
            break
        count += 1
    return occ >= 1 and occ <= count


def nlp_util_scan(
    store: RunStore,
    grep: str | None = None,
    pos: list[str] | None = None,
    chapter: int | None = None,
    before: int = 2,
    after: int = 2,
    skip_reviewed: bool = False,
) -> None:
    """nlp-util 命令編排（自 cli.py 搬遷，R2）。

    掃描 NLP sidecar（``ch*.nlp.json``），依 ``grep`` 子字串或 ``pos``
    POS tag 篩選命中段並渲染。``skip_reviewed`` 跳過已審核段
    （(chapter, segment) ∈ manual dict ner occurrences）。

    行為與 cli.py 原實作逐字一致（渲染 byte-identical）。
    """
    import glob as _glob
    import json as _json
    import os

    from . import ledger

    sidecars = sorted(_glob.glob(os.path.join(store.nlp_dir, "ch*.nlp.json")))
    if not sidecars:
        console.print("[yellow]無 NLP sidecar。先運行 prepare --nlp。[/]")
        return
    # reviewed NER occurrences（skip_reviewed 時用）。鍵為 (chapter, segment)，
    # 值為該段內已審 surface 與其 occurrence 序號清單。跳過判定改用「字元區間重疊」
    # （見下方 grep 分支），因 occurrence 序號是「該 surface 在段內第 k 次出現」，
    # 三元組會跨 surface 碰撞（梅屋敷 / 龍田川虎太郎 同段同 occurrence=1 互遮蔽）；
    # 而字元區間不碰撞——且能讓「審 龍田川虎太郎 後 grep 龍田川（其子串）仍跳過」成立。
    # ``reviewed_segments`` 僅供 grep=None（pos 模式）退回舊整段跳過行為。
    reviewed_occ: dict[tuple[int, int], list[tuple[str, int]]] = {}
    reviewed_segments: set[tuple[int, int]] = set()
    if skip_reviewed:
        manual = ledger.load_manual_dicts(os.path.join(store.run_dir, ledger.MANUAL_DICT_FILE))
        for entry in manual["ner"]:
            surf = entry.get("surface")
            if not surf:
                continue
            for occurrence in entry.get("occurrences") or []:
                if (
                    isinstance(occurrence, dict)
                    and isinstance(occurrence.get("chapter"), int)
                    and isinstance(occurrence.get("segment"), int)
                ):
                    key = (occurrence["chapter"], occurrence["segment"])
                    reviewed_segments.add(key)
                    reviewed_occ.setdefault(key, []).append(
                        (surf, int(occurrence.get("occurrence", 1)))
                    )
    pos_tags = {tag.lower() for tag in (pos or [])}
    hit_segments = 0
    translation_cache: dict[int, dict[int, str] | None] = {}
    n = 0
    for path in sidecars:
        with open(path, encoding="utf-8") as f:
            data = _json.load(f)
        ch = os.path.basename(path).partition(".nlp.json")[0]
        ch_num = data.get("chapter")
        if chapter is not None and ch_num != chapter:
            continue
        for seg in data.get("segments", []):
            if not isinstance(seg, dict):
                continue
            seg_index = seg.get("index")
            # pos 模式（grep=None）退回舊行為：整段跳過已審段
            if skip_reviewed and grep is None and (ch_num, seg_index) in reviewed_segments:
                continue
            translation = (
                get_cached_translation(store, ch_num, seg_index, translation_cache)
                if isinstance(ch_num, int) and isinstance(seg_index, int)
                else None
            )
            if grep is not None:
                search_text = segment_search_text(seg)
                if search_text is None:
                    continue
                ranges = find_ranges(search_text, grep)
                if not ranges:
                    continue
                tok = [str(t) for t in (seg.get("tok") or [])]
                offsets = tok_offsets(tok)
                pos_list = seg.get("pos") or []
                if not isinstance(ch_num, int) or not isinstance(seg_index, int):
                    continue
                # 本段已審 NER 字元區間（search_text 偏移）。occurrence 序號是 per-surface，
                # 故用 find 在 search_text 上定位第 k 次出現，取字元區間而非序號。
                reviewed_spans: list[tuple[int, int]] = []
                if skip_reviewed:
                    for surf, occ_k in reviewed_occ.get((ch_num, seg_index), []):
                        start = -1
                        for _ in range(occ_k):
                            start = search_text.find(surf, start + 1)
                            if start == -1:
                                break
                        if start != -1:
                            reviewed_spans.append((start, start + len(surf)))
                for occ_i, (rstart, rend) in enumerate(ranges, 1):
                    # 跳過與已審 NER 區間重疊的 grep 命中（字元級：避免跨 surface 序號
                    # 碰撞，且審 龍田川虎太郎 後其子串 龍田川 同區間 → 跳過）
                    if skip_reviewed and any(
                        not (rend <= rs or rstart >= re) for (rs, re) in reviewed_spans
                    ):
                        continue
                    hit_toks = ranges_to_tok_indices([(rstart, rend)], offsets)
                    if not hit_toks:
                        continue
                    n += 1
                    if render_occurrence(
                        n, ch_num, seg_index, occ_i, grep, tok, pos_list, hit_toks, before, after, translation
                    ):
                        hit_segments += 1
            else:
                pos_list = seg.get("pos") or []
                hit_toks = {i for i, tag in enumerate(pos_list) if str(tag).lower() in pos_tags}
                if not hit_toks:
                    continue
                if print_hit_segment(ch, seg, hit_toks, before, after, translation):
                    hit_segments += 1
    if hit_segments == 0:
        console.print("[yellow]無命中。[/]")
