"""逐章 roster 的 voice-classifier 唯讀對帳。

跑法：uv run python .trellis/tasks/09-26-punct-boundary-classifier/research/probe_per_chapter_roster.py
只讀 state；只寫同目錄 recheck-per-chapter.md。無 LLM、無網路。
"""
from __future__ import annotations

import hashlib
from collections import Counter
from pathlib import Path
from typing import Any

from trans_novel.agents.voice_classifier import (
    build_ordered_pair_rules,
    build_voice_rules,
    suggest_speakers,
)
from trans_novel.pipeline.runstore import RunStore
from trans_novel.speech_web import _roster_for_chapter

BOOK = "全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All"
ROOT = Path("state") / BOOK
OUT = Path(__file__).with_name("recheck-per-chapter.md")
STATUSES = ("suggested", "ambiguous", "weak", "none")


def state_bytes(root: Path) -> dict[str, tuple[int, str]]:
    """回傳 state 全部一般檔案的 bytes/sha256 快照。"""
    return {
        str(path.relative_to(root)): (len(data := path.read_bytes()), hashlib.sha256(data).hexdigest())
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def counts(suggestions: list[Any]) -> Counter[str]:
    """補齊四態的 suggestion 計數。"""
    return Counter({status: sum(s.status == status for s in suggestions) for status in STATUSES})


def markdown_table(headers: list[str], rows: list[list[str]]) -> list[str]:
    """產生簡單 Markdown 表。"""
    return [
        "| " + " | ".join(headers) + " |",
        "|" + "|".join("---" for _ in headers) + "|",
        *("| " + " | ".join(row) + " |" for row in rows),
    ]


def main() -> None:
    """以產品章級 roster 口徑對帳 pair overlay。"""
    assert ROOT.is_dir(), f"state not found: {ROOT}"
    before = state_bytes(ROOT)
    store = RunStore(str(ROOT), create=False)
    chapters = store.load_chapters()
    pair_rules = build_ordered_pair_rules(chapters)

    baseline: dict[tuple[int, int], Any] = {}
    overlay: dict[tuple[int, int], Any] = {}
    chapter_rows: list[list[str]] = []
    for chapter in chapters:
        roster = _roster_for_chapter(store, chapter.index)
        rules = build_voice_rules(chapters, roster)
        base = [
            suggestion
            for suggestion in suggest_speakers(chapters, roster, rules, pair_rules=None)
            if suggestion.chapter_index == chapter.index
        ]
        post = [
            suggestion
            for suggestion in suggest_speakers(chapters, roster, rules, pair_rules=pair_rules)
            if suggestion.chapter_index == chapter.index
        ]
        base_by_key = {(s.chapter_index, s.segment_index): s for s in base}
        post_by_key = {(s.chapter_index, s.segment_index): s for s in post}
        assert base_by_key.keys() == post_by_key.keys(), f"candidate drift in ch{chapter.index}"
        baseline.update(base_by_key)
        overlay.update(post_by_key)
        base_counts = counts(base)
        post_counts = counts(post)
        chapter_rows.append([
            str(chapter.index),
            str(len(roster)),
            *(str(base_counts[status]) for status in STATUSES),
            *(str(post_counts[status]) for status in STATUSES),
        ])

    after = state_bytes(ROOT)
    assert before == after, "STATE_UNTOUCHED failed: state bytes changed"
    assert baseline.keys() == overlay.keys(), "all-chapter candidate drift"

    transitions: Counter[tuple[str, str]] = Counter(
        (baseline[key].status, overlay[key].status) for key in baseline
    )
    gains: Counter[str] = Counter(
        overlay[key].speaker
        for key in baseline
        if baseline[key].status != "suggested"
        and overlay[key].status == "suggested"
        and isinstance(overlay[key].speaker, str)
    )
    losses = sum(
        baseline[key].status == "suggested" and overlay[key].status != "suggested" for key in baseline
    )
    base_total = counts(list(baseline.values()))
    post_total = counts(list(overlay.values()))
    total_gain = sum(gains.values())
    stop = "pair 家族執行 stop（逐章 roster 口徑增益≈0）。" if total_gain == 0 else "pair 家族不執行 stop（逐章 roster 口徑有 suggested 增益）。"

    lines = [
        "# Recheck — per-chapter roster（09-26 R8）",
        "",
        f"- **State**: `{ROOT}`",
        "- **Method**: `RunStore(create=False)` 一次 `load_chapters()`；每章以產品 `_roster_for_chapter(store, ch.index)` 建 voice rules；全書 pair rules；只收該章 suggestions。",
        f"- **STATE_UNTOUCHED**: PASS（{len(before)} files bytes/sha256 前後相同）。",
        "- **Comparison boundary**: 本報表僅逐章 roster 口徑；不與 `recheck-09-26.md` 的固定 roster 數字混比。",
        "",
        "## Per-chapter four-state counts",
        "",
        *markdown_table(
            ["Chapter", "Roster", "Base suggested", "Base ambiguous", "Base weak", "Base none", "Pair suggested", "Pair ambiguous", "Pair weak", "Pair none"],
            chapter_rows,
        ),
        "",
        "## Whole-book four-state transitions",
        "",
        *markdown_table(
            ["State", "Base", "Pair", "Δ"],
            [[status, str(base_total[status]), str(post_total[status]), f"{post_total[status] - base_total[status]:+d}"] for status in STATUSES],
        ),
        "",
        *markdown_table(
            ["Transition", "Count"],
            [
                [f"{before_status} → {after_status}", str(transitions[(before_status, after_status)])]
                for before_status in STATUSES
                for after_status in STATUSES
                if transitions[(before_status, after_status)]
            ],
        ),
        "",
        "## Per-speaker gains",
        "",
        *markdown_table(
            ["Speaker", "New suggested"],
            [[speaker, f"+{gain}"] for speaker, gain in sorted(gains.items())] or [["None", "+0"]],
        ),
        "",
        f"- Total suggested gains: **+{total_gain}**; existing suggested losses: **{losses}**.",
        "",
        "## Stop-rule decision",
        "",
        f"- {stop}",
        "",
        "## Command",
        "",
        "```bash",
        "uv run python .trellis/tasks/09-26-punct-boundary-classifier/research/probe_per_chapter_roster.py",
        "```",
    ]
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
