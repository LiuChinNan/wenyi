# Recheck — per-chapter roster（09-26 R8）

- **State**: `state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All`
- **Method**: `RunStore(create=False)` 一次 `load_chapters()`；每章以產品 `_roster_for_chapter(store, ch.index)` 建 voice rules；全書 pair rules；只收該章 suggestions。
- **STATE_UNTOUCHED**: PASS（70 files bytes/sha256 前後相同）。
- **Comparison boundary**: 本報表僅逐章 roster 口徑；不與 `recheck-09-26.md` 的固定 roster 數字混比。

## Per-chapter four-state counts

| Chapter | Roster | Base suggested | Base ambiguous | Base weak | Base none | Pair suggested | Pair ambiguous | Pair weak | Pair none |
|---|---|---|---|---|---|---|---|---|---|
| 0 | 17 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 1 | 17 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 2 | 8 | 3 | 0 | 0 | 4 | 3 | 0 | 0 | 4 |
| 3 | 4 | 4 | 1 | 0 | 8 | 4 | 1 | 0 | 8 |
| 4 | 6 | 10 | 15 | 0 | 84 | 10 | 15 | 0 | 84 |
| 5 | 5 | 31 | 11 | 0 | 105 | 31 | 11 | 0 | 105 |
| 6 | 4 | 9 | 11 | 0 | 70 | 9 | 11 | 0 | 70 |
| 7 | 17 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 8 | 17 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 9 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 10 | 5 | 15 | 4 | 0 | 48 | 15 | 4 | 0 | 48 |
| 11 | 5 | 22 | 68 | 0 | 157 | 22 | 68 | 0 | 157 |
| 12 | 8 | 30 | 111 | 11 | 69 | 30 | 111 | 11 | 69 |
| 13 | 8 | 54 | 59 | 8 | 170 | 54 | 59 | 8 | 170 |
| 14 | 7 | 50 | 47 | 2 | 187 | 50 | 47 | 2 | 187 |
| 15 | 6 | 19 | 16 | 2 | 77 | 19 | 16 | 2 | 77 |
| 16 | 6 | 20 | 0 | 0 | 23 | 20 | 0 | 0 | 23 |
| 17 | 6 | 13 | 15 | 0 | 38 | 13 | 15 | 0 | 38 |
| 18 | 5 | 31 | 24 | 3 | 68 | 31 | 24 | 3 | 68 |
| 19 | 4 | 31 | 6 | 0 | 77 | 31 | 6 | 0 | 77 |
| 20 | 17 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

## Whole-book four-state transitions

| State | Base | Pair | Δ |
|---|---|---|---|
| suggested | 342 | 342 | +0 |
| ambiguous | 388 | 388 | +0 |
| weak | 26 | 26 | +0 |
| none | 1185 | 1185 | +0 |

| Transition | Count |
|---|---|
| suggested → suggested | 342 |
| ambiguous → ambiguous | 388 |
| weak → weak | 26 |
| none → none | 1185 |

## Per-speaker gains

| Speaker | New suggested |
|---|---|
| None | +0 |

- Total suggested gains: **+0**; existing suggested losses: **0**.

## Stop-rule decision

- pair 家族執行 stop（逐章 roster 口徑增益≈0）。

## Command

```bash
uv run python .trellis/tasks/09-26-punct-boundary-classifier/research/probe_per_chapter_roster.py
```
