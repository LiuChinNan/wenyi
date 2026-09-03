# glossary manual review loop — PRD

## Goal
pipe_p1 後的人治術語閉環（manual review loop）：把 `analysis/*.json` + `glossary.db` 匯出為 uniqued term 工作清單，逐 term 經 grep + svn-resolve 式選號人審，復用 fix-nlp 重入渲染 `source_annotated`，同步 glossary `keep` + alias（glossary.db 受信源 + canonical.json side-effect），最後 retire 未審 term。CLI 分兩域：**glossary = term 級、nlp = occurrence 級**。

## Confirmed facts（codebase 核證, c275d38）
- 7-field `fix_all`(review_loop.py:46)、integrated command(cli.py:2716)、canonical alias(`upsert_canonical_alias`:133)、reviewed 檔(`ner_candidates.csv`) **已實作**
- 唯一真缺陷：occurrence 命令 `glossary grep`(cli.py:2664) + `glossary fix`(cli.py:2694) 錯掛 glossary 域；缺 `mark_all_nonreviewed` CLI 綁定(store.py:936)
- glossary.db schema 含 `aliases` 列(store.py:291)，無 `alias_to` 列
- canonical.json 由 AI 自動合併（garbage in garbage out），對用戶參考價值低

## Requirements

### 0. 前置
輸入 `pipe_p1.sh ${FN}`（如 `pipe_p1.sh *All.epub`）已完成；`state/<book>/analysis/*.json`、`glossary.db`、`chapters/*.json` 存在。

### 1. 5-step flow（用戶重述）
1. `glossary mark-nonreviewed` — DB 全量 keep=0
2. `glossary export` — 匯出 candidate tables（uniqued CSV，全欄+idx）
3. `nlp fix-all <term> [superset] [--alias-to]` — grep/`--idx` 選號 + 寫全鏈路
4. `glossary retire` — keep=0 → status=retired
5. `glossary import/export` — reviewed 檔往返（同書重套 / 異書 merge）

### 2. Export candidates（uniqued, position-independent）
源：僅 `analysis/{character,term,canonical}.json` 三檔併集 + `glossary.db` 現條目；`nlp/*lexical_evidence` 不進本流。去重 NFKC+casefold，每 surface 一行無位點欄。預填 7 欄（從 analysis 來，僅 candidate 默認，非 SSOT）。
輸出欄（**全欄 + idx**）：`term,target,reading,type,subtype,gender,aliases,note,status,extra,alias_to,keep,idx`。`idx` = 該 term 的 occurrence 錨點列表（如 `0:12:3;0:15:1`），供 import 重套。

### 3. Mark all nonreviewed
`glossary mark-nonreviewed` → `UPDATE glossary SET keep=0`（綁 `store.mark_all_nonreviewed`:936）。

### 4. One command to rule them all — `nlp fix-all`（超集, reuse functions, no new binary）
a. 超集簽名 keyword-only：
   - **glossary db 欄位**：`term*` · `target` · `reading` · `type` · `subtype` · `gender`(+`--female/--male/--unknown`) · `aliases` · `note` · `status`/`--keep` · `provenance`(默認 human) · `extra` · `alias_to`
   - **NER `<X-NER>` 通道**：`--to <surface>`(默認=term) · `--tag/--label <label>` · `--extra`(共用) · `--idx <ch>/<seg>/<token>`(單錨點)
   - **選擇**：`--all`(全選未審) / `--no-grep`(僅寫 term 不標源文) / stdin 選號 `1,2 3-5 / a / r`
b. **Override 語義**：提供的欄位覆蓋 glossary db；未提供的保留 DB 原值（partial override）。合併後**讀回完整 GlossaryTerm**，把其**所有欄位**（type/gender/note/extra/reading/alias_to…非僅 label+extra）套用到 nlp occurrence annotation。
c. 流程：grep `--skip-reviewed`（或 `--idx` 單點）→ 選號 → 寫 `manual_dict` ner + `ner_candidates.csv` reviewed=true（僅選集）→ `apply-nlp` 全量重寫 `source_annotated`（冪等）→ `upsert glossary`（override+讀全）+ alias 雙寫。
d. **alias 雙寫**：`--alias_to X` → 寫 canonical.json 簇（both keep=1，三閘，side-effect / reference-only）+ **同時**把 alias surface 加進 glossary.db `X` 條目的 `aliases` 列（受信源，用戶可直接檢視/編輯）。

### 5. Retire sweep
`glossary retire` → keep=0 剩餘全 `retire_term`:954 `status=retired` 軟刪；全拒 term 亦退。

### 6. Import / Export reviewed（B+C）
- `glossary export`（candidate CSV）即 export 介質；亦出 reviewed 檔。
- import 語義：
  - **同書**：import reviewed CSV → 經 nlp-fix + glossary db update 重套 per-occurrence（idx 感知，reentrant）
  - **異書/候選**：`import --to-candidate` → 合併進目標書 `glossary_candidates.csv`（seed worklist），不碰 db/annotation
- CSV **全欄 + idx**（Q4-2）：export/import 皆含 idx。

## Constraints
- **域鐵律**：glossary=term 級、nlp=occurrence 級。occurrence 命令（grep / fix-all / `<X-NER>` 渲染）必須歸 nlp 域；term 命令歸 glossary 域。
- canonical.json = AI 垃圾、reference-only；手動 alias 受信源 = glossary.db。
- `keep` 單欄單名，不新增 `reviewed` 列；別名不退休雙 keep。
- `llm-output-preservation.md`：除 glossary SSOT 鍵 `_MAX_TERM_LEN=64` 外不丟 LLM 輸出。
- `glossary-guidelines.md`：`validate_term_claim → validate_term_input` 收斂，type 白名單；fix-all 必須經 `validate_term_claim(writer=manual)` 不繞過。

## Acceptance Criteria
- [ ] export 後 CSV 每 surface 一行，全欄+idx，無位點欄；`All.v7_bad` 大海渡三形態皆在一表
- [ ] mark-nonreviewed 後 `SELECT keep` 全 0
- [ ] `nlp fix-all 大海渡女史 --alias-to 大海渡幸代` → grep 列 5 處選 1,2,3,5 accept → `manual_dict` 3 條 occurrences、`source_annotated` 三段含 `<X-NER>`、glossary 兩行 keep=1、glossary.db `大海渡幸代.aliases` 含 `大海渡女史`、canonical 簇含 女史
- [ ] `--idx` 單錨點模式可標單處
- [ ] 重跑 `apply-nlp` 結果一致（冪等）
- [ ] retire sweep 後 keep=0 行 `status=retired`
- [ ] import 同書重套一致；`import --to-candidate` 異書 merge 不碰 db
- [ ] `ruff`/`pytest` 綠，無 `validate_term_*` 繞過
- [ ] occurrence 命令無一留在 glossary 域

## Out of scope
- lexical NER 候選流、LLM 翻譯/潤色、epub 回填、tok/pos 通道
- bible 合併（`_reconcile_bible`）仍把 canonical AI alias 併入 hint 的垃圾問題（建議另開 task）
- canonical.json 作為 hint 主源的重做

## Notes
- 前端零 UI，主 CLI/函式流，`svn resolve` 式 stdin 選號。
- parent/child 不拆，單任務閉環；lexical 舊流不改。
