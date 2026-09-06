# Research: real-state-evidence

- **Query**: Measure glossary fields and logged prompt glossary blocks in the specified real run; render concrete current vs proposed-A examples.
- **Scope**: internal
- **Date**: 2026-09-06

## Findings

### Files Found

| File Path | Description |
|---|---|
| `state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All/glossary.db` | Target SQLite glossary; read only through `mode=ro`. |
| `state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All/llm_request_logs.jsonl` | 28,111,424-byte LLM request/response audit log. |
| `state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All/chapters/ch*.json` | Used read-only to map translator request `[0]` source text to a chapter. |
| `trans_novel/agents/prompts.py:1255-1273` | Current `render_glossary`: only PERSON/FOREIGN_LANG reading and aliases are rendered; gender, note, and `type_secondary` are excluded. |
| `config.yaml:65` | Current configured `pipeline.glossary_scope: chapter`. |

### Glossary Database

All counts use `status != 'retired'`; this includes active rows whose status is `conflict`.

- Active terms: **1,035**.
- PERSON: **37** total; nonempty `gender`: **34/37**; nonempty `reading`: **37/37**.
- FOREIGN_LANG: **126** total; nonempty `reading`: **124/126**; `note` containing `原語:`: **124/126**.
- PERSON + FOREIGN_LANG reading: **161/163** nonempty.
- IDIOM: **58** total; nonempty `type_secondary`: **45/58**. Observed idiom-kind values: `cultural_ref` 12, `idiom` 7, `metaphor` 14, `onomatopoeia` 1, `proverb` 2, `saying` 7, `slang` 2.

#### Five longest notes

| Source | Type | Characters | First 100 chars |
|---|---:|---:|---|
| `ちんぷんかん` | IDIOM | 89 | `新造語／文字遊戲：「ちん」（小弟弟）＋「ぷんかん」（困惑）的拼接，表達「完全搞不懂」的語感。譯入語宜用台灣口語「一頭霧水」或「屁事不懂」保留其戲謔語氣，不可直譯為「小弟弟困惑」。` |
| `ボッキマン` | TERM | 84 | `本書虛構綽號，与野給波多江的綽號，源自「ボキ」（勃起）＋「マン」（man），帶自嘲與調侃語感；本章中與野以此綽號貶低主角，主角內心獨白亦自稱「哀れな戦士、ボッキマン」。` |
| `先走り液` | TERM | 84 | `射精前由尿道球腺（Cowper腺）分泌的液體，俗稱「先走液」或「前液」，亦稱「我慢汁」。書中出現於主角長時間勃起後從龜頭滲出，塗抹於對方下腹部，為性行為前奏的生理現象。` |
| `外国人トリオ` | PERSON | 83 | `金髪白人男性三人組，在回憶場景中出現；性格親切、高テンション，盛んに話しかけてくる；因主角英語聽力不足而被形容為「機関銃のように馴染みのない言葉をぶつけられている」。` |
| `イングリッシュトーキング` | FOREIGN_LANG | 81 | `原語: 英語 English talking。主角以片假名轉寫「English」+「talking」的刻意變形，表達「英文口語能力」，被拆成「英語＋人名」會誤譯。` |

Maximum note length is 89 characters. Current renderer excludes all note text, so these notes contribute **zero** characters to a current rendered glossary block.

### Logged Glossary Blocks

Method: request records only (`messages` list present). A glossary block is contents after an actual `【专有名词对照表】` / `【相关专有名词对照表】` heading, ending at next blank-line heading. Heading text is excluded from block-character and share calculations. Prompt share is `block_chars / sum(len(message.content))` for that request.

| Consumer / logged stage | Calls with nonempty glossary block | Median block chars | Max block chars | Median glossary share | Entry IDs (JSONL line numbers) |
|---|---:|---:|---:|---:|---|
| Translator | 155 | 4,943 | 10,148 | 26.7675% | 735–1839 (155 non-contiguous request rows) |
| title / `title_translate` | 1 | 44,407 | 44,407 | 93.9314% | 1847 |
| reviewer | 0 | — | — | — | no `Reviewer` request rows |
| extractor / `GlossaryExtractor` | 0 | — | — | 282 extractor requests had no glossary heading |
| polisher | 0 | — | — | — | no polisher request rows |

All request stages in this log: Analyzer 266, AnnotationAligner 15, DialogAttributor 187, GlossaryExtractor 282, Synopsizer 18, Translator 155, `title_translate` 1. No reviewer or polisher calls exist in this log.

`title_translate` line **1847** is a full snapshot: 1,035 rendered term lines; source set matches all 1,035 current active DB sources (no missing and no extra). Thus this is observed `full`-scope behavior. Translator maximum was line **1685**, with 239 rendered term lines / 10,148 characters; it is not a full 1,035-term snapshot.

#### Translator snapshot equality within mapped chapters

Mapping used the request's first numbered source paragraph against `chapters/ch*.json`. 133/155 Translator requests map uniquely; 22 are unmapped or ambiguous. Every uniquely mapped multi-call chapter has more than one distinct glossary block, so the proposition that all translator batches within one chapter carry an identical chapter snapshot is **refuted** for this data.

| Chapter | Calls | Distinct snapshots |
|---:|---:|---:|
| 2 | 8 | 8 |
| 3 | 22 | 22 |
| 4 | 12 | 11 |
| 5 | 10 | 10 |
| 6 | 8 | 5 |
| 10 | 4 | 3 |
| 11 | 12 | 11 |
| 12 | 11 | 10 |
| 13 | 13 | 13 |
| 14 | 13 | 12 |
| 15 | 5 | 5 |
| 16 | 3 | 2 |
| 17 | 4 | 3 |
| 18 | 3 | 3 |
| 19 | 5 | 5 |

Reviewer-chunk snapshot behavior is unmeasurable: this log contains no reviewer requests. `config.yaml` declares `glossary_scope: chapter`; JSONL request records do not contain a separate `glossary_scope` property. That configuration plus the non-full Translator blocks supports chapter scope for those logged translation requests. Full scope is concretely present for title request line 1847.

### Concrete Current vs Proposed-A Renders

“Current” below is exactly current `prompts.render_glossary` behavior (`trans_novel/agents/prompts.py:1264-1273`), not historical log formatting. “Proposed A” follows requested optional-field shape: `；读` only for PERSON/FOREIGN_LANG, `；性` for PERSON, `；原语` parsed from `原語:`, `；惯用` for IDIOM `type_secondary`, then aliases.

#### Fields with observed values to keep

**PERSON gender — `波多江`**

```text
CURRENT  - 波多江 → 波多江(PERSON) 读音:はたえ [别名: 俺, 波多江くん, 波多江秀一, 秀一, 秀一くん]
PROPOSED - 波多江 → 波多江(PERSON；读:はたえ；性:男) [别名: 俺, 波多江くん, 波多江秀一, 秀一, 秀一くん]
```

**FOREIGN_LANG original spelling — `プロパガンダ`**

```text
CURRENT  - プロパガンダ → 宣傳(FOREIGN_LANG) 读音:プロパガンダ
PROPOSED - プロパガンダ → 宣傳(FOREIGN_LANG；读:プロパガンダ；原语:英語 propaganda)
```

**IDIOM kind — `ハーレム乱交三昧`**

```text
CURRENT  - ハーレム乱交三昧 → 群交三昧(IDIOM)
PROPOSED - ハーレム乱交三昧 → 群交三昧(IDIOM；惯用:cultural_ref)
```

#### Note-other-only examples

These are longest notes outside PERSON/FOREIGN_LANG/IDIOM. Their note text does not supply A's keep fields, so CURRENT and PROPOSED lines are byte-for-byte the same; 84 characters of note are absent from both lines.

**`ボッキマン` — note 84 chars**

```text
CURRENT  - ボッキマン → 勃起男(TERM) [别名: ボッキマンズ]
PROPOSED - ボッキマン → 勃起男(TERM) [别名: ボッキマンズ]
```

**`先走り液` — note 84 chars**

```text
CURRENT  - 先走り液 → 前液（先走液）(TERM) [别名: カウパー腺液, 尿道球腺液, 我慢汁]
PROPOSED - 先走り液 → 前液（先走液）(TERM) [别名: カウパー腺液, 尿道球腺液, 我慢汁]
```

### Code Patterns

- Current prompt rendering excludes the three measured KEEP fields: `gender`, `note`, and `type_secondary` are not used by `render_glossary` (`trans_novel/agents/prompts.py:1255-1273`). [KNOWN, HIGH]
- Translator sends its passed glossary list through `prompts.render_glossary` (`trans_novel/agents/translator.py:99-120`); Reviewer uses same renderer (`trans_novel/agents/reviewer.py:83-96`); Polisher uses same renderer (`trans_novel/agents/polisher.py:449-465`). [KNOWN, HIGH]
- Translation config branch declares chapter vs full behavior (`trans_novel/pipeline/translation.py:306`, `:562`); polish has equivalent branch (`trans_novel/pipeline/polish.py:88-94`). [KNOWN, HIGH]

### Command Record

All state access was read-only. No repair, apply, or mutation command was run.

1. `python3 ./.trellis/scripts/task.py current --source`
   - Output: `Current task: (none)`; `Source: none`.
2. Read target-state directory and globbed `**/glossary.db` / `**/llm_request_logs.jsonl`.
   - Output: target `..._All/` exists; target `glossary.db` and `llm_request_logs.jsonl` exist. Task directory `09-06-glossary-dump-trim` exists.
3. Read-only SQLite schema command: `sqlite3.connect(f'file:{path}?mode=ro', uri=True)` followed by `SELECT name, sql FROM sqlite_master WHERE type IN ('table','view') ORDER BY name`.
   - Output: glossary columns include `source,target,reading,type,gender,aliases,first_chapter,note,status,provenance,updated_at,keep,type_secondary`; no mutation was issued.
4. JSONL sample command: Python decoded first three lines and printed key/type shapes.
   - Output: request rows contain `json_mode,max_tokens,messages,stage,tier,ts`; response rows contain `content,stage,tier,ts`; file size `28111424` bytes.
5. Read-only metric command: Python `mode=ro` query of `glossary WHERE status != 'retired'`; streamed JSONL, extracted glossary headings, and mapped Translator source paragraph 0 to chapter JSON.
   - Output: DB and consumer metrics, top-five notes, render examples, chapter snapshot table, and stage totals reported above. Key raw output: `DB_ACTIVE_TERMS 1035`; `LOG_GLOSSARY_BLOCK_RECORDS 156`; Translator median/max `4943/10148`; title line 1847 `44407` chars and `93.9314%` share.
6. Full-snapshot verification command: compared extracted `- source →` lines with `SELECT source FROM glossary WHERE status != 'retired'`.
   - Output: line 1847 had `TERM_LINES 1035 MATCH_ACTIVE 1035 ACTIVE_MISSING 0 EXTRA 0`; sampled Translator lines 735/761/1839 had 2/47/14 lines; max Translator count was `(1685, 239, 10148)`.

## Caveats / Not Found

- Session active-task lookup returned none, despite injected task path; output was written to the explicitly supplied `.trellis/tasks/09-06-glossary-dump-trim/research/` location.
- Historical Translator log lines visibly include fields not emitted by current renderer (for example, gender and `子類型`), so logged prompt measurements describe historical request payloads while CURRENT examples describe current checked source.
- “Pure bloat” is a semantic judgment not established by length. Data establishes that current renderer excludes notes, and two 84-character TERM notes produce no render-line difference.

## Five-Line Verdict

1. [COMPUTED, HIGH] **CONFIRMED** — KEEP candidates exist at high prevalence: PERSON gender 34/37, FOREIGN_LANG `原語:` 124/126, IDIOM kind 45/58; current renderer drops all three.
2. [COMPUTED, HIGH] **REFUTED as current-prompt bloat** — note-other contributes zero current render characters; semantic “pure bloat” remains unmeasurable from this data.
3. [COMPUTED, HIGH] **UNMEASURABLE** — reviewer-chunk waste: no Reviewer request exists in this JSONL.
4. [COMPUTED, HIGH] **CONFIRMED** — scope-full occurs at title entry ID/line 1847: all 1,035 active terms, 44,407 chars, 93.9314% prompt share.
5. [COMPUTED, HIGH] **REFUTED** — identical chapter-level Translator snapshots: each of 15 uniquely mapped multi-call chapters has 2–22 distinct snapshots; configured scope is `chapter` but JSONL has no explicit scope field.
