# Research: pragmatic facet merge corpus review

- **Query**: Survey current main-book merge corpus for pragmatics placeholders, empty merged fields, ties, context facets, and union-length signal.
- **Scope**: internal
- **Date**: 2026-09-17

## Findings

### Corpus and method

| Input | Coverage |
|---|---|
| Main corpus | `state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All/` |
| Chapter evidence | 21 current `chapters/ch0.json`–`ch20.json`; used `meta.chapter_analysis.characters` only |
| Canonicalization | `canonical.json` aliases mapped chapter `source` to canonical character |
| Mapped evidence | 78 character observations across 15 canonical characters |
| Final output | `analysis.json:11+` `characters` list |
| Sampling tie-break input | `analysis.json:1835+` `sampling_characters` object |

Snapshots matching `*.v*_bad` and `*.before_speech_cleanup` were not used.

### Current merge behavior relevant to census

- `_is_unknown_value` excludes `None`, blank strings, and strings beginning `不明` or `未知`: `trans_novel/agents/analyzer.py:187-202`.
- `_count_votes` excludes only values recognized by that predicate: `analyzer.py:473-494`.
- On tied counts, `_resolve_votes` accepts any nonblank sampling value except exact `不明`; therefore `未詳述` is a sampling tie-break value: `analyzer.py:519-536`.
- Vote-merge’s final field fallback checks a top-level `pragmatics` object against `None`, `""`, and `"不明"`; a truthy dict containing seven empty leaves bypasses that condition: `analyzer.py:1167-1182`.

### Placeholder census

Counts below are current chapter-evidence pragmatics leaves. `COUNT` means current `_is_unknown_value` does **not** classify it unknown, so `_count_votes` counts it.

| Placeholder string | tenor | deixis | stance | act | modality | register | target_voice | Current vote status |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| `""` | 2 | 4 | 2 | 3 | 5 | 3 | 2 | excluded |
| `未在本章直接描寫` | 3 | 3 | 3 | 3 | 3 | 3 | 3 | COUNT |
| `未詳述` | 0 | 3 | 0 | 1 | 2 | 2 | 0 | COUNT |
| `第一人稱未詳述；稱呼主角用「波多江」` | 0 | 1 | 0 | 0 | 0 | 0 | 0 | COUNT |

No current pragmatics leaf begins `不明` or `未知`; normalized evidence has already removed those values. No literal `空值` was found.

Representative current evidence anchors:

- `ch17.json` supplies `未在本章直接描寫` for all seven 大海渡幸代 leaves; see `chapters/ch17.json` chapter index 17.
- `ch11.json`/`ch12.json` values produce `未詳述` cases for 梅屋敷櫻子 and 龍田川虎太郎.
- 羽根田あやめ’s deixis compound occurs in `chapters/ch3.json` chapter index 3.

### Empty-after-merge census

Two final characters have empty pragmatics leaves while their chapter evidence contains non-unknown strings. Their final empty output is directly observable in `analysis.json`; the per-leaf vote splits are all 1:1:... ties.

| Character | Empty final leaves | Vote split and chapter refs | Tie path visible from persisted inputs |
|---|---|---|---|
| 大海渡幸代 | all 7 (`analysis.json:108-116`) | tenor 4-way: ch5 television-formal / ch15 peer with 羽根田 / ch16 academic authority / ch17 `未在本章直接描寫`; deixis 3-way: ch5 TV context / ch15 `幸代` / ch17 placeholder; stance 4-way; act 3-way; modality 3-way; register 4-way; target_voice 4-way. Full ch15 values: `chapters/ch15.json:4878-4917`. | No matching nonblank sampling pragmatics entry was found; all seven are unresolved from persisted inputs. Final merged leaves are empty. |
| 司会者 | all 7 | For each leaf, ch16 and ch17 provide two distinct nonblank values: tenor (news authority vs TV host), deixis (`僕` wording variants), stance, act, modality, register, target voice. | No matching nonblank sampling pragmatics value found; all seven are unresolved from persisted inputs. Final output is empty. |

For 大海渡幸代, `analysis.json` supplies no LLM response body, only event metadata (`events.jsonl`, `llm_response` at `2026-09-17T01:35:03+08:00` has `content_len`, tier, and stage). Therefore final emptiness is observable, while a particular LLM response’s empty field cannot be independently reconstructed from `events.jsonl`.

### Tie census

Definition: at least two counted values, with every counted value occurring once. Current count rules retained `未在本章直接描寫` and `未詳述` as candidates.

- **56** all-distinct pragmatics ties.
- By sub-key: tenor **9**, deixis **9**, stance **6**, act **9**, modality **7**, register **7**, target_voice **9**.
- Applying exact `_resolve_votes` sampling condition to persisted `sampling_characters`, using pipeline source-selection order (`understanding.py:1464-1471`): **33** ties get a nonblank sampling value; **12/56 (21.4%)** resolve to `未詳述`; **28/56 (50.0%)** have empty sampling and remain unresolved.
- The 12 `未詳述` sampling resolutions are all six leaves each for 梅屋敷櫻子 (3-way ties) and 龍田川虎太郎 (2-way ties).
- 与野莉々子 has four all-distinct 15-way ties in this current corpus: tenor, deixis, act, target_voice. Pipeline fallback reaches its `莉々子` sampling entry (`analysis.json:1921+`), whose values are substantive rather than `未詳述`; chapter evidence includes `chapters/ch3.json`, `ch4.json`, `ch5.json:7484-7523`, `ch6.json`, `ch10.json`, `ch11.json`, `ch12.json`, `ch13.json`, `ch14.json`, `ch15.json`, `ch16.json`, `ch17.json`, `ch18.json`, and `ch19.json`.

### Different-context examples

These are values for same character and same pragmatics leaf whose text expressly identifies separate interlocutors, settings, or time-local acts.

1. **大海渡幸代 / register** — ch5: television-news formal `〜でございます`; ch15: `口語、快口`; ch16: `正式學術語域`; ch17: no direct portrayal. Ch15 evidence is at `chapters/ch15.json:4909-4917`; ch5 evidence is under `chapters/ch5.json` chapter-analysis entry for `大海渡幸代`.
2. **大海渡幸代 / tenor** — ch5 calls out television-interview formal context; ch15 is peer relation with 羽根田; ch16 is academic authority toward protagonist. Same references as above.
3. **ＯＬさん / stance and act** — ch2 departure evidence: shame, composure, apology; ch10 transit evidence: protest and confusion; ch18 evidence: progression from resistance to active cooperation/invitation. Anchors: `chapters/ch2.json`, `chapters/ch10.json`, `chapters/ch18.json` chapter-analysis entries for `ＯＬさん`.
4. **柊木静音 / act** — ch2 consolation/observation; ch5 gentle teasing in intimate scene; ch13 invitation/request and apology; ch15 soothing plus active intervention. Anchors: `chapters/ch2.json`, `ch5.json`, `ch13.json`, `ch15.json` chapter-analysis entries for `柊木` / aliases mapped to 柊木静音.
5. **与野莉々子 / act** — ch3 scolding and mockery; ch5 complaint about the pair plus reluctant acceptance; ch13 competitive commands; ch15 urging/active intervention; ch19 commands and insults. Concrete ch5 entry: `chapters/ch5.json:7484-7523`.

### Union-length signal

For character/sub-key pairs with more than one distinct counted value, distribution is `distinct-value-count: number-of-pairs`.

| Sub-key | Distribution | Maximum |
|---|---|---:|
| tenor | 2:3, 3:1, 4:2, 6:1, 15:1, 16:2 | 16 |
| deixis | 2:2, 3:2, 5:1, 6:1, 15:1, 16:2 | 16 |
| stance | 2:3, 3:1, 4:2, 5:1, 12:1, 14:2 | 14 |
| act | 2:3, 3:2, 5:1, 6:1, 15:2, 16:1 | 16 |
| modality | 2:3, 3:2, 5:1, 6:1, 12:1, 14:2 | 14 |
| register | 2:3, 3:1, 4:1, 5:1, 6:1, 13:1, 14:2 | 14 |
| target_voice | 2:3, 3:1, 4:1, 5:1, 6:1, 15:2, 16:1 | 16 |

Largest groups are recurring protagonists: 波多江秀一 reaches 16 distinct values in tenor/deixis; 柊木静音 reaches 16 in tenor/deixis/act/target_voice; 与野莉々子 reaches 15 in tenor/deixis/act/target_voice. These counts are values, not token or character lengths.

## Files Found

| File Path | Description |
|---|---|
| `trans_novel/agents/analyzer.py:187-202,473-536,1167-1182` | Current unknown, voting, tie-break, and fallback semantics |
| `state/..._All/analysis.json:11+` | Final merged characters; contains empty 大海渡幸代 pragmatics |
| `state/..._All/analysis.json:1835+` | `sampling_characters`; includes `与野` all-`未詳述` pragmatics at `:2130+` |
| `state/..._All/canonical.json` | Canonical character aliases used for evidence grouping |
| `state/..._All/chapters/ch0.json`–`ch20.json` | Current chapter-level source evidence |
| `state/..._All/events.jsonl` | Merge and LLM metadata; not LLM response bodies |

## Caveats / Not Found

- `events.jsonl` records LLM response lengths/stages, not prompt or response JSON. It cannot prove which final empty field was emitted by LLM versus retained through subsequent host logic.
- Evidence values were compared as exact trimmed strings, matching `_count_votes`; near-duplicate phrasings remain distinct in this census.
