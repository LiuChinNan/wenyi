"""Apriori 重構對帳：逐章 roster 四態＋新舊有序規則＋口頭禪收斂。

跑法：uv run python .trellis/tasks/09-27-apriori-refactor/research/probe_apriori.py
只讀 state；只寫同目錄 recheck-apriori.md。無 LLM、無網路。
"""

from __future__ import annotations

import hashlib
from collections import Counter
from pathlib import Path
from typing import Any

from trans_novel.agents.voice_classifier import (
    MISC_SPEAKER,
    _confirmed_direct_quotes,
    build_ordered_pair_rules,
    build_voice_rules,
    normalize_text,
    ordered_pairs,
    span_hits,
    suggest_speakers,
)
from trans_novel.pipeline.runstore import RunStore
from trans_novel.speech_web import _roster_for_chapter

BOOK = "全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All"
ROOT = Path("state") / BOOK
OUT = Path(__file__).with_name("recheck-apriori.md")
STATUSES = ("suggested", "ambiguous", "weak", "none")
_PAIR_MIN = 2


def state_bytes(root: Path) -> dict[str, tuple[int, str]]:
    return {
        str(p.relative_to(root)): (len(d := p.read_bytes()), hashlib.sha256(d).hexdigest())
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def counts(suggestions: list[Any]) -> Counter[str]:
    return Counter({s: sum(x.status == s for x in suggestions) for s in STATUSES})


def old_pair_rules(chapters: list[Any]) -> dict[tuple[str, str], dict[str, Any]]:
    """重構前邏輯（舊滑窗＋手寫方向 key 口徑，供逐條對帳用，不進產品）。"""
    quotes = [q for q in _confirmed_direct_quotes(chapters) if q[2] != MISC_SPEAKER]
    per_pair: dict[tuple[str, str], dict[str, set[str]]] = {}
    for ci, si, speaker, source in quotes:
        for pair in ordered_pairs(span_hits(normalize_text(source))):
            per_pair.setdefault(pair, {}).setdefault(speaker, set()).add(f"ch{ci}:{si}")
    rules: dict[tuple[str, str], dict[str, Any]] = {}
    for pair, per_sp in per_pair.items():
        if len(per_sp) != 1:
            continue
        speaker, anchors = next(iter(per_sp.items()))
        if len(anchors) < _PAIR_MIN:
            continue
        rules[pair] = {"speaker": speaker, "anchors": sorted(anchors)}
    return rules


def main() -> None:
    assert ROOT.is_dir(), f"state not found: {ROOT}"
    before = state_bytes(ROOT)
    store = RunStore(str(ROOT), create=False)
    chapters = store.load_chapters()
    new_pairs = build_ordered_pair_rules(chapters)
    legacy_pairs = old_pair_rules(chapters)

    baseline: dict[tuple[int, int], Any] = {}
    overlay: dict[tuple[int, int], Any] = {}
    rows: list[list[str]] = []
    for ch in chapters:
        roster = _roster_for_chapter(store, ch.index)
        rules = build_voice_rules(chapters, roster)
        base = [
            s
            for s in suggest_speakers(chapters, roster, rules, pair_rules=None)
            if s.chapter_index == ch.index
        ]
        post = [
            s
            for s in suggest_speakers(chapters, roster, rules, pair_rules=new_pairs)
            if s.chapter_index == ch.index
        ]
        bk = {(s.chapter_index, s.segment_index): s for s in base}
        pk = {(s.chapter_index, s.segment_index): s for s in post}
        assert bk.keys() == pk.keys(), f"candidate drift ch{ch.index}"
        baseline.update(bk)
        overlay.update(pk)
        bc, pc = counts(base), counts(post)
        rows.append(
            [str(ch.index), str(len(roster))]
            + [str(bc[s]) for s in STATUSES]
            + [str(pc[s]) for s in STATUSES]
        )
    after = state_bytes(ROOT)
    assert before == after, "STATE_UNTOUCHED failed"
    assert baseline.keys() == overlay.keys()

    trans = Counter((baseline[k].status, overlay[k].status) for k in baseline)
    gains = Counter(
        overlay[k].speaker
        for k in baseline
        if baseline[k].status != "suggested"
        and overlay[k].status == "suggested"
        and isinstance(overlay[k].speaker, str)
    )
    losses = sum(
        baseline[k].status == "suggested" and overlay[k].status != "suggested"
        for k in baseline
    )
    bt, pt = counts(list(baseline.values())), counts(list(overlay.values()))
    total_gain = sum(gains.values())

    # 新舊有序規則對帳
    old_keys, new_keys = set(legacy_pairs), set(new_pairs)
    kept = old_keys & new_keys
    dropped = old_keys - new_keys
    added = new_keys - old_keys
    anchor_drift = [
        (pair, legacy_pairs[pair]["anchors"], new_pairs[pair]["anchors"])
        for pair in sorted(kept)
        if legacy_pairs[pair]["anchors"] != new_pairs[pair]["anchors"]
        or legacy_pairs[pair]["speaker"] != new_pairs[pair]["speaker"]
    ]

    # 口頭禪收斂抽查（全書 rules，空 roster 全量口徑）
    full = build_voice_rules(chapters, [])
    habitual = {
        k: v for k, v in full.items() if v.get("role") == "decisive" and len(v.get("anchors", [])) >= 2
    }
    bela = sorted(k for k in habitual if "ベラベラ" in k)
    japa = sorted(k for k in habitual if "ジャパニーズ" in k)

    def table(headers: list[str], data: list[list[str]]) -> list[str]:
        return [
            "| " + " | ".join(headers) + " |",
            "|" + "|".join("---" for _ in headers) + "|",
            *("| " + " | ".join(r) + " |" for r in data),
        ]

    lines = [
        "# Recheck — apriori refactor（09-27 全改）",
        "",
        f"- **State**: `{ROOT}`",
        "- **Method**: 逐章產品 roster 建 voice rules；全書序列規則；STATE_UNTOUCHED bytes/sha256 前後比對。",
        f"- **STATE_UNTOUCHED**: PASS（{len(before)} files）。",
        "- **Boundary**: 本報表僅逐章 roster 口徑；舊數字基線見 `09-26-punct-boundary-classifier/research/recheck-per-chapter.md`（342/388/26/1185，pair 增益 0）。",
        "",
        "## Per-chapter four-state counts",
        "",
        *table(
            ["Chapter", "Roster", "Base sug", "Base amb", "Base weak", "Base none",
             "Pair sug", "Pair amb", "Pair weak", "Pair none"],
            rows,
        ),
        "",
        "## Whole-book transitions",
        "",
        *table(
            ["State", "Base", "Pair", "Δ"],
            [[s, str(bt[s]), str(pt[s]), f"{pt[s] - bt[s]:+d}"] for s in STATUSES],
        ),
        "",
        *table(
            ["Transition", "Count"],
            [
                [f"{a} → {b}", str(trans[(a, b)])]
                for a in STATUSES
                for b in STATUSES
                if trans[(a, b)]
            ],
        ),
        "",
        "## Per-speaker gains",
        "",
        *table(
            ["Speaker", "New suggested"],
            [[sp, f"+{g}"] for sp, g in sorted(gains.items())] or [["None", "+0"]],
        ),
        "",
        f"- Total suggested gains: **+{total_gain}**; losses: **{losses}**.",
        f"- Stop: {'pair 家族維持 stop（增益≈0）。' if total_gain == 0 else 'pair 家族不 stop（有增益）。'}",
        "",
        "## Ordered rules old-vs-new",
        "",
        f"- legacy keys: {len(old_keys)}; new keys: {len(new_keys)}; kept: {len(kept)}; "
        f"dropped: {len(dropped)}; added: {len(added)}; anchor/speaker drift: {len(anchor_drift)}.",
        *(
            [f"- dropped: {sorted(dropped)[:20]}", f"- added: {sorted(added)[:20]}"]
            if (dropped or added)
            else ["- 新舊 key 完全一致。"]
        ),
        *(
            [f"- drift: {anchor_drift[:10]}"] if anchor_drift else ["- kept anchors 全一致。"]
        ),
        "",
        "## Habitual convergence",
        "",
        f"- decisive multi-anchor rules: {len(habitual)}",
        f"- ベラベラ族 keys ({len(bela)}): {bela[:10]}",
        *(
            [f"  - {[ (k, full[k]['anchors']) for k in bela[:3] ]}"]
            if bela
            else ["- ベラベラ族無輸出（本書快照無此族則屬正常）。"]
        ),
        f"- ジャパニーズ keys ({len(japa)}): {japa[:10]}",
        *(
            [f"  - {[ (k, full[k]['anchors']) for k in japa[:3] ]}"]
            if japa
            else ["- ジャパニーズ無輸出（本書快照無此短語則屬正常）。"]
        ),
        "",
        "## Command",
        "",
        "```bash",
        "uv run python .trellis/tasks/09-27-apriori-refactor/research/probe_apriori.py",
        "```",
    ]
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
