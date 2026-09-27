# Usage guide

[简体中文](zh/usage.md)

## Installation and first run

Running from source requires Python 3.10+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
export DEEPSEEK_API_KEY=sk-...
uv run trans-novel --version
uv run trans-novel translate book.epub
```

The displayed version is generated from the repository's Git tags. Tagged builds show the
release version; development builds include their commit distance and hash.

Whenever the program starts, it checks for `config.yaml` in the current directory and creates a documented default file when it is missing. Review the model settings before starting a real translation.

## Windows

Windows releases provide `wenyi-windows-x64.zip`. Verify the archive against
`SHA256SUMS.txt` before running it.

When using a packaged `wenyi.exe`, set the API key in PowerShell:

```powershell
# Current PowerShell session only
$env:DEEPSEEK_API_KEY = "sk-..."
.\wenyi.exe translate .\book.epub
```

To save the environment variable permanently, run the following command and then open a new PowerShell window:

```powershell
setx DEEPSEEK_API_KEY "sk-..."
```

You may also set `language.source` to a known ISO language code to avoid an additional model call for language detection.

## Linux

Releases provide `wenyi-linux-x64.tar.gz` and `wenyi-linux-arm64.tar.gz`. Download
the archive matching your processor, verify it against `SHA256SUMS.txt`, and run:

```bash
tar -xzf wenyi-linux-arm64.tar.gz  # use wenyi-linux-x64.tar.gz on x64 systems
chmod +x wenyi
export DEEPSEEK_API_KEY=sk-...
./wenyi translate book.epub
```

## macOS

Releases provide separate terminal executables for Apple Silicon (`wenyi-macos-arm64.tar.gz`)
and Intel (`wenyi-macos-x64.tar.gz`) Macs. Download the archive matching your processor,
verify it against `SHA256SUMS.txt`, and run:

```bash
tar -xzf wenyi-macos-arm64.tar.gz  # use wenyi-macos-x64.tar.gz on Intel Macs
chmod +x wenyi
export DEEPSEEK_API_KEY=sk-...
./wenyi translate book.epub
```

These command-line executables are ad-hoc signed by PyInstaller but are not notarized with an
Apple Developer certificate. macOS may quarantine a downloaded build; after verifying the
checksum, approve it in **System Settings → Privacy & Security** if prompted.

## Input and output

- Input formats: EPUB, FB2, TXT, Markdown, HTML, and PDF.
- Default output: a monolingual `<book-name>.zh.epub` under the source file's `output/` directory. The bilingual `<book-name>.zh-bi.epub` is optional.
- `--format txt|html|markdown|pdf`: export the selected format. Every input format still produces EPUB by default.
- For EPUB input, Wenyi attempts to write translated text back into the original XHTML templates while preserving styles, images, the table of contents, and anchors.
- The bilingual edition displays the translation and source text together. The source is visually subdued by default; set `output.bilingual_preserve_source_style: true` to inherit the book's normal text style. Their order is controlled by `output.bilingual_order`.
- EPUB output includes an “About this translation” page by default. Set `output.about_page: false` to disable it.
- Runtime data is stored under `state/`, including chapter intermediates, the SQLite glossary, usage data, and reports.

### Experimental PDF support

PDF input and PDF output are both experimental.

#### PDF input

The first PDF import requires `MINERU_API_KEY`:

```bash
export MINERU_API_KEY=...
uv run trans-novel translate book.pdf
```

MinerU's converted HTML is saved at `state/<book>/source/converted.html`.
Later runs reuse this file, and you may correct it manually before resuming.

#### PDF output

WeasyPrint is the default PDF engine. Install its optional dependency and omit
`--pdf-engine`:

```bash
uv sync --extra pdf-output
uv run trans-novel assemble book.html --format pdf
```

For a lightweight cross-platform engine without system rendering libraries,
use `fpdf2`:

```bash
uv sync --extra pdf-output-lite
uv run trans-novel assemble book.html --format pdf --pdf-engine fpdf2
```

`fpdf2` supports basic layout and images, but only a limited HTML/CSS subset.
Images mixed with text are placed as separate blocks. It uses a discoverable
CJK system font; if none is found, set `TRANS_NOVEL_PDF_FONT` to a TTF, OTF, or
TTC font file. This option also works on Windows.

## Common commands

```bash
# Run the complete workflow, translate one chapter, or prepare without translating
uv run trans-novel translate book.epub
uv run trans-novel translate book.epub --chapter 3
uv run trans-novel translate book.epub --format txt
uv run trans-novel prepare book.epub
uv run trans-novel translate book.pdf

# Override final review, in-line polish, and whole-book QA settings
uv run trans-novel translate book.epub --review --polish --qa
uv run trans-novel translate book.epub --no-review --no-polish --no-qa

# Produce both editions, or only the bilingual edition
uv run trans-novel translate book.epub --bilingual
uv run trans-novel translate book.epub --no-mono --bilingual
```

`prepare` parses the book, detects its language, generates the style guide and initial glossary, and completes the configured whole-book prescan without translating any body text. Run `translate` with the same source file to continue from the saved state.

## Interrupting and resuming

Every completed batch is written to the state directory. To resume after an interruption, run the same source file again:

```bash
uv run trans-novel translate book.epub
uv run trans-novel status book.epub
```

Completed translation batches are not automatically rerun. Review is different:
every `review` invocation rechecks the complete translated book (or only the
selected chapter with `--chapter N`) and creates a new timestamped read-only
review run. If the chapter text changed after the last review (for example after
a `polish` run), the old review is detected as stale by its content digest and a
hint is printed. Use a new state directory or remove the corresponding state
only when you intentionally want a fresh translation.

## Independent stages and glossary management

```bash
uv run trans-novel review book.epub
uv run trans-novel review book.epub --chapter 3
uv run trans-novel polish book.epub --chapter 3
uv run trans-novel polish book.epub --chapter 3 --mode expand
uv run trans-novel polish book.epub --chapter 3 --mode drill
uv run trans-novel glossary list book.epub
uv run trans-novel glossary conflicts book.epub
uv run trans-novel glossary resolve book.epub "source term" "chosen translation"
uv run trans-novel qa book.epub
uv run trans-novel report book.epub
uv run trans-novel assemble book.epub
uv run trans-novel understand book.epub
uv run trans-novel understand book.epub --chapters 2,3
uv run trans-novel understand book.epub --no-dialog --no-reduce
```

`review` checks the complete translated book using the final glossary. Its
unchanged initial Reviewer runs over contiguous chunks concurrently; candidates
can then enter a bounded evidence loop, and contradictory cross-chunk consistency
suggestions can receive a final recommendation. Confirmed issues may generate
provisional full-segment replacements in a run-local shadow translation. Every
Fixer in a round reads the same immutable snapshot; the next whole-book pass
blindly reviews the resulting shadow text without receiving prior issue
explanations. Review never writes these replacements to the manifest, chapter
JSON, or glossary. Each run writes one user-facing `result.json`, its model-usage
delta, an event stream, and internal round traces to
`state/<book>/reviews/review-<timestamp>/`. The same usage delta is also added once
to the book's cumulative `usage.json`; `report.json` contains only a compact
read-only review summary.

`review --chapter N` limits the work items to chapter N while the evidence index
still covers the whole book, so cross-chapter terminology and context stay
available. Each run records `scope: {"chapter": N}` and
`content_digests.subject` for the reviewed chapter plus `content_digests.context`
for the whole book. If the chapter text changed since the last review (for
example after a `polish` run), the subject digest no longer matches and the CLI
prints a stale hint.

Standalone `polish` writes translated text back into one chapter with a
before/after snapshot. It targets exactly one chapter (`--chapter N`) and keeps the segment
topology unchanged — segment count, index, anchor, and source are never
modified, only each segment's `target` text. Three modes share one equal-length
contract: `polish` (default) improves literary fluency while preserving meaning,
`expand` adds concepts and detail inside a segment using newline-separated
paragraphs (rendered as `<br>` in assembled EPUB output), and `drill` trims
redundancy and over-conceptualization without deleting segments. Before every
run the whole chapter is snapshotted to
`state/<book>/polishes/polish-<timestamp>/before/` (the rollback source), and
the after snapshot plus content digests are recorded next to it. When the model
output fails validation, the error is raised, the run is marked failed, and the
chapter text is not written.

`qa` and `report` collect problems without modifying translated text. `assemble`
rebuilds output from existing state without calling the model again.

`understand` runs the whole-book understanding pipeline in three steps: `extract`
(per-chapter evidence: digest + chapter analysis), `dialog` (speaker attribution
prefill), and `reduce` (canonical + bible + glossary + book synopsis merge).
All three run by default; use `--no-extract` / `--no-dialog` / `--no-reduce` to
run a subset (turning all three off is a usage error). `--chapters 2,3` limits
recovery to those chapters. When X-NER annotations exist (`apply-nlp` rendered
`source_annotated`), the LLM inputs consume the annotated text; re-running after
`apply-nlp` updates automatically re-throws the affected chapters (no `--force`).

## Review workbench web UI (`web`)

```bash
corepack pnpm@9.15.4 --dir frontend install
corepack pnpm@9.15.4 --dir frontend build
uv run trans-novel web book.epub
uv run trans-novel web book.epub --no-browser
```

- First build the frontend once; `web` only serves the built assets under
  `trans_novel/web_static/` and never runs Node implicitly. Missing `index.html`
  fails fast with the build hint above.
- The service binds `127.0.0.1` only, opens the browser after a successful bind,
  and serves the single book derived from the source file. Stop with Ctrl+C.
- The dialog list scrolls in its own panel with a sticky review marker bar;
  prev/next review scrolls the target segment to the top and focuses its speaker
  control. The speaker dropdown lists the chapter X-NER roster by full master
  name (`target`, disambiguated as `target (source)` only on collision) and saves
  the canonical `source`.
- Only segments with existing attribution state (`meta` has `speaker`/`conf`/`status`)
  are editable; state-free narration is read-only. Changes are local drafts until
  "Save all" writes them through the existing `RunStore` contract (`save_chapter`
  + `speech_fix` events with `provenance="human"`, `channel="web"`).

## NLP annotation commands

These commands manage the HanLP token/POS/NER sidecars and the manual NLP dictionary.
They write to `corrections.json`, `nlp_dict.manual.json`, and `ner_candidates.csv`,
and never modify the translated body text.

```bash
uv run trans-novel prepare-nlp book.epub
uv run trans-novel prepare-nlp book.epub --apply
uv run trans-novel review-nlp book.epub --chapter 3
uv run trans-novel nlp-fix fix book.epub "羽根田" --idx 4/199/12 --type PERSON
uv run trans-novel lexicon book.epub --side new --kind entities
uv run trans-novel apply-nlp book.epub
uv run trans-novel nlp-util book.epub --grep "羽根田"
```

- `prepare-nlp` — HanLP-annotates the source, then uses the LLM to correct POS/NER and
  write `corrections.json` (the sidecar stays read-only). Options: `--confidence`
  (override `config.nlp.confidence_upper`), `--force` (force re-run refine), `--apply`
  (A2 incremental re-annotate: re-annotate only chapters where a manual-dict surface hits
  and apply `dict_tags`; no LLM refine).
- `review-nlp` — within a scope, use the LLM to audit POS/NER annotations (writes only
  `corrections.json`, does not touch sidecar or chapters). Options: `--chapter N`,
  `--sentence ch{N}:text{M}:seg{K}`, `--paragraph` (chapter paragraph blocks),
  `--confidence`, `--show-low` (list low-confidence fixes without calling the LLM), `--force`.
- `nlp-fix fix` — human-in-the-loop term/occurrence closing loop (grep selection or `--idx`
  single anchor; NER label derived from glossary `--type`/`--subtype`). Writes the glossary
  DB, manual dict + `ner_candidates.csv` (reviewed=true), then re-renders `source_annotated`.
  `nlp-fix` 整組免 LLM API key 檢查（export/import/fix 皆無 LLM 呼叫）。
  Full option table: see the glossary manual review loop section below.
- `lexicon` — list the whole-book `lexical_evidence` groups (entities/nouns × new/reviewed),
  read-only. Options: `--side new|reviewed` (required), `--kind nouns|entities|all`
  (default all); `--side new` also writes the `ner_candidates.csv` todo list (reviewed=false rows).
- `apply-nlp` — render reviewed NER into `chapter.json` `source_annotated` (source string
  replace; source is never overwritten). Option: `--chapter N` (default whole book).
  Full-rewrite semantics: segments with hits render `<X-NER type=... extra=... alias-to=...>surface</X-NER>`;
  all other segments have `source_annotated` cleared.
- `nlp-util` — full-text search / POS filter over NLP annotations (read-only, writes nothing).
  Options: `--grep <substring>` (may cross token boundaries; mutually exclusive with `--pos`),
  `--before N` / `--after M` (context around hits, default 2), `--chapter N`, `--pos <tag>`
  (repeatable = OR, case-insensitive), `--skip-reviewed` (grep-only, skip already-reviewed segments).

## Glossary curation commands

```bash
uv run trans-novel glossary set book.epub "term" --field target --value "译名"
uv run trans-novel glossary-set book.epub "term" "译名"
uv run trans-novel glossary-refine book.epub "term" --apply
uv run trans-novel glossary-review book.epub
uv run trans-novel glossary-review book.epub --apply
uv run trans-novel glossary-keep book.epub "termA" "termB"
uv run trans-novel glossary-merge book.epub --apply
uv run trans-novel glossary pick-names book.epub
uv run trans-novel glossary pick-names book.epub --apply
```

- `glossary set` — manually override a glossary field (target/reading/type/gender/note).
  Options: `--field` + `--value`, or the gender shortcuts `--female`/`--male`/`--unknown`
  (mutually exclusive, and not combinable with `--field`/`--value`).
- `glossary refine` (subcommand) — use the LLM to research a term and write the suggestion
  back into the glossary (conflict mechanism). Options: `--source` (default lists open
  conflicts for selection), `--target` (pre-fill a translation), `--yes` (skip confirmation).
- `glossary-set` (top-level) — directly set a term's target (validated against language-pair
  rules; a failed validation errors out without writing); an empty target creates a
  `source_only` entry.
- `glossary-refine` (top-level) — use the LLM to re-translate a single term's target
  (`--dry-run` default shows the old→new proposal; `--apply` writes it).
- `glossary-review` — audit glossary noise: a zero-LLM rule engine judges keep/noise
  (dry-run writes a report without changing the DB; `--apply` retires noise terms, splits
  parenthetical-polluted sources, and filters dead terms). Options: `--apply`, `--batch-size`
  (default 100).
- `glossary-keep` — mark the manual whitelist (pure DB operation):
  `glossary-keep INPUT <source>... [--remove]`; once marked, `glossary-review` judges them
  keep unconditionally.
- `glossary-merge` — merge duplicate-mention terms: zero-LLM pre-grouping + LLM adjudication
  of the canonical; dry-run writes a report, `--apply` absorbs members and retires them.
  Options: `--apply`, `--batch-size`.
- `glossary pick-names` — re-resolve PERSON name targets from web name research
  (meaning over pronunciation, zh-TW conventions), no re-translation, zero LLM.
  Dry-run (default) prints a report and writes no glossary rows; the ONLY option is
  `--apply`, which converges through `validate_term_claim` (divergent `ok` entries
  become conflicts, manual entries are skipped).

## Canonical mapping commands

```bash
uv run trans-novel canonical list book.epub
uv run trans-novel canonical edit book.epub "羽根田" --canonical "羽根田ゼミ" --type term
```

- `canonical list` — list canonical mappings (entity → aliases, marked manual) and conflicts
  (character/term groups + conflicts).
- `canonical edit` — re-attach a source to a canonical name (manual:true, triggers re-merge).
  Options: `--canonical` (target name, required), `--alias` (repeatable),
  `--type character|term|auto` (default auto).

## Character identity commands（角色身份 SSOT）

角色身份（master / aliases / manual / pragmatics）以 `analysis.json` 為唯一權威來源
（角色 SSOT）；術語 SSOT 為 `glossary.db`；`canonical.json` 僅為 merge 日誌
（非 SSOT，不作為角色身份權威）。角色身份修正走 `nlp-fix fix`（`--canonical` /
`--alias-to`），無獨立 `character edit` 入口。

```bash
uv run trans-novel character merge book.epub
```

- `character merge` — 重跑角色/術語終局歸併（reduce），刷新 `analysis.json` 角色聖經。
  僅跑 reduce（`extract`/`dialog` 關），不重跑逐章提取與對話預填。

`character` 整組免 LLM API key 檢查（`merge` 跑 LLM reduce 時才需 key）。

## Glossary manual review loop（人治術語閉環）

Pipe_p1 後逐 term 人審的 5 步閉環。域鐵律：glossary=term 級、nlp=occurrence 級。

```bash
# 1. 全量置未審（keep=0）
uv run trans-novel glossary mark-nonreviewed book.epub

# 2. 匯出術語候選 CSV（uniqued，14 欄 + idx + grep_count）
uv run trans-novel glossary export book.epub

# 3. 單 term 人審：grep 列 occurrence → 選號 → 寫全鏈路
uv run trans-novel nlp grep book.epub "大海渡" --skip-reviewed
uv run trans-novel nlp-fix fix book.epub "大海渡" --alias-to "大海渡幸代" --female
#    互動選號：stdin 輸入選集（1,2,3,5 / a=全選 / r=全拒）
#    單錨點：uv run trans-novel nlp-fix fix book.epub "大海渡" --idx 0/12/3
#    只寫 term 不標源文：--no-grep；批量全選：--all

# 4. 未審 term 退休（keep=0 → status=retired 軟刪）
uv run trans-novel glossary retire book.epub

# 5. reviewed 檔往返（同書重套 / 異書 merge）
uv run trans-novel nlp-fix export book.epub
uv run trans-novel nlp-fix import book.epub
uv run trans-novel nlp-fix import other.epub --candidate --from pack.csv
# 舊 glossary import 為棄用 shim（行為不變），新流程用 nlp-fix
```

- `glossary mark-nonreviewed` — 將 glossary.db 全量 `keep=0`（閉環第一步，重置所有條目為未審）。
- `glossary export` — 匯出 `glossary_candidates.csv`：每 surface 一行（NFKC+casefold 去重），
  14 欄 `term,target,reading,type,subtype,gender,aliases,note,status,extra,alias_to,keep`
   + `idx`（occurrence 錨點清單 `ch:seg:occ` 以 `;` 連接，供 import 重套）
   + `grep_count`（term 在全書 source 中的總出現次數，預設降序排列）。
   glossary.db 為優先源，analysis 僅補空缺欄。
- `nlp grep` — 唯讀預覽 term 在全書的 occurrence 位點（occurrence 級，`--skip-reviewed`
  跳已審、`--all` 列全部）。純只讀，不寫任何檔案。
- `nlp-fix fix <input> <term>` — 人治閉環核心（one command to rule them all）。
  - **位置參數**：`<input>`（已建翻譯狀態的源檔，如 `book.epub`）、`<term>`（術語原文 source PK）。
  - **完整選項**（皆選填，partial override：提供才覆蓋 DB 原值，未提供保留原值）：

    | 選項 | 說明 |
    |---|---|
    | `--type <26類白名單>` | 術語類型 |
    | `--subtype <str>` | 受控子類型（自由字串） |
    | `--note <text>` | 術語說明 |
    | `--gender 男\|女\|未知` | 性別 |
    | `--female` / `--male` / `--unknown` | 性別快捷（與 `--gender` 互斥，`--gender` 優先） |
    | `--extra <text>` | 補充註解（寫入 `<X-NER extra>`，自由文本） |
     | `--alias-to <canonical>` | 指向的 master 名（觸發 alias 雙寫：glossary.db 受信源 + 角色寫 `analysis.json`／術語寫 `canonical.json`） |
      | `--canonical` | 把本 term 自為 master（角色寫 `analysis.json`／術語寫 `canonical.json`，manual=true；與 `--alias-to` 互斥）。
         若 term 已是別的 master 的 alias，`--canonical` 會將其**提升為 master**（旋轉）：
         舊 master 降為 alias，其其餘 aliases 搬過來。 |
    | `--target <譯法>` | 提供則覆蓋 DB 原 target |
    | `--reading <讀音>` | 提供則覆蓋 DB 原 reading |
    | `--aliases <a,b\|>` | 別名（逗號/、\| 分隔，提供則覆蓋 DB 原 aliases） |
    | `--status <str>` | 提供則覆蓋 DB 原 status |
    | `--provenance <str>` | 來源標記（預設 human） |
    | `--idx <ch>/<seg>/<occ>` | 單錨點模式（跳過 grep 直接標單處；錨點須存在於 NLP sidecar，否則 `Exit 2`） |
    | `--all` | 非交互批量：全選所有未審 occurrence（等價選號 `a`） |
    | `--no-grep` | 跳過 occurrence 選號（只寫術語欄位，不標注源文） |
    | `--no-db` | 跳過 glossary DB 寫入（不建 Store／不 upsert／不 set_keep／不 DB alias merge），但仍經 `validate_pack_row` 校驗欄位；
       `TERM` 必填（空 term 經 validator 回 `missing_term` → Exit 2）；未綁 anchor 的 term claim 存 `nlp_dict.manual.json.no_db_terms`；已綁 anchor 的存 NER entry（`no_db=true`）+
       reviewed CSV + 批末 rerender；`--all` 超 cap 200 停止並提示分批 `--idx`。`nlp-fix` 整組免 LLM API key。 |

  - **互動選號**（非 `--all`/`--no-grep` 時）：stdin 輸入 `1,2 3-5` / `a`=全選 / `r`=全拒。
  - **流程**：grep 選號 → `validate_term_claim(writer="manual")` → `upsert_term(manual=True)`
    （顯式覆寫，不走 extractor 衝突保護）+ `set_keep(1)` + alias 雙寫 → 僅選集寫 manual dict
    + `ner_candidates.csv` → apply-nlp 全量重寫 `source_annotated`（冪等）。
     > **Gotcha**：`--alias-to` **空值**（`--alias-to ''`）是 **no-op**——空串在 `fix_all` 被 `if alias_to:`
     > 跳過，不寫 glossary.db 也不寫 canonical.json／analysis.json（輸出 `canonical=False`）。`--alias-to` 語意是
     > 「本 term 是某 master 的別名」，不是「本 term 升為 master」。
     > **非空** `--alias-to <master>` 觸發**雙寫**：同時寫 glossary.db `aliases` 列（`merge_absorb` 受信源）
     > + 角色寫 `analysis.json`（`character_identity` 嚴格閘：master 須已註冊）／術語寫 `canonical.json`
     > （`build_canonical_update` 驗證先於 DB 寫入，避免半寫）。
       > 要讓某 term 成為 master：用 `nlp-fix fix <book> <term> --canonical` 註冊
       > （角色進 `analysis.json`、術語進 `canonical.json`，manual:true）；
       > 之後其他 term 用 `--alias-to <master>` 才會 `canonical=True`。
      > `--canonical` 與 `--alias-to` 互斥（同時提供 → Exit 2）。
       > 重置別名的 master：角色用 `nlp-fix fix <book> <alias> --alias-to <新master>`（寫 `analysis.json`）；
       > 術語用 `canonical edit <book> <alias> --canonical <新master>`（寫 `canonical.json`）；
       > 脫離變獨立 master：`nlp-fix fix <book> <alias> --canonical`／`canonical edit <book> <alias> --canonical <alias>`。
     > **plain-fix**：`nlp-fix fix <book> <term>`（無 `--canonical` 也無 `--alias-to`）
     > 允許直接編輯 alias 行字段（target/type/note/gender 等）；身份關係（master/alias）
     > 不變。身份變更仍用 `--canonical`（旋轉提升）或 `--alias-to`（掛靠）。
     > **旋轉（promotion）**：`--canonical` 且 term 已是別 master 的 alias → 旋轉：
     > term 成為新 master，舊 master 降為 alias，舊 master 的其餘 aliases 搬過來。
- `glossary retire` — 把 `keep=0` 剩餘全 `retire_term` 軟刪（`status=retired`）；全拒 term 亦退。
- `glossary import` — reviewed CSV 往返（**已棄用 shim**，建議改用 `nlp-fix import`）：
  - 同書（無 `--to-candidate`）：逐行 `validate_term_claim(manual)` → `upsert_term` +
    `set_keep`；`idx` 非空 → 重套 NER + apply-nlp（reentrant）。
  - `--to-candidate`：合併進目標書 `glossary_candidates.csv`（seed worklist），不碰 db/annotation。
- `nlp-fix export <book>` — 匯出同書 nlp-fix 包 `nlp_fix_pack.csv`（含 `idx` occurrence），
  與 `glossary_candidates.csv` 同 15 欄 schema（含 `no_db` 欄）；供跨 session / prompt 更新後回放。
  `no_db=1` rows：未綁 anchor 者 `idx=""`（claim only），已綁 anchor 者 `idx` 有值（NER entry）。
  **預設只匯出已審 term**：排除 `status=retired` 的 db 條目，以及 analysis 中無審查信號（target 空 且
  status 空 且 keep≠1）的純未審原始抽取；`no_db` 手動聲明視為已審、始終保留。加 `--all` 才含全量
  （含 retired + 未審 analysis）。依賴舊全量 pack 的腳本需顯式加 `--all`。
- `nlp-fix import <book> [--from <csv>]` — 同書回放：逐 row 判 `no_db` 欄位：
  - `no_db` 空/0 → normal row：upsert glossary.db + 按 `idx` 重套 NER（reentrant，冪等 double-import 不變）。
    **冪等細節**：row 的 term 已存在 db → 跳過 `validate_term_claim` 直接 `upsert_term`（即便
    FOREIGN_LANG 缺 `原語:` 也照常回放，不漲 `skipped`）；不存在才走完整 `validate_term_claim(writer="manual")`。
  - `no_db=1` → no-DB row：不建 Store，只保存 claim（`no_db_terms` 或 NER entry `no_db=true`）；
    有效 `idx` 則 materialize manual NER + reviewed CSV 並於批末 rerender；無 `idx` 僅 backup claim。
  - Collision：同 occurrence 同時有 normal 與 no-DB row 時，DB-backed wins（與 import 順序無關）。
  - 回報處理計數：upserted / ner_applied / no_db_claims / collisions / skipped。
   `--from` 默認 `<run_dir>/nlp_fix_pack.csv`。
   - **canonical.json 是書級 sidecar（book-local）**：`nlp-fix export/import` 只回放其「效果」
     （glossary.db `aliases` + NER `alias-to`），import **不重建** canonical.json sidecar——
     同書 export→import 往返後 canonical.json 內容不變（回歸測試
     `tests/test_nlp_fix_canonical.py::test_canonical_status_roundtrip_same_book` 釘住）。
- `nlp-fix import <book> --candidate [--from <csv>]` — 跨書模式：丟棄 occurrence（忽略
  `idx`/`grep_count`），只把 term 斷言合併進目標書 `glossary_candidates.csv`（14 欄寫回含 `no_db`，
  不開 Store、不碰 db/annotation/manual_dict）。
