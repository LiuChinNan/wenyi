# design.md — nlp-fix --no-db 全功能減DB + import backup

## Boundaries

- In: `nlp fix` 全 option surface（`cli.py:2312-2459`）、`nlp-fix import` pack pipeline（`fix_io.py:75-149`）、manual sidecar（`review_loop.py:215-240,380-414`）、renderer（`nlp/apply.py:20-130`）。
- Out: glossary DB schema（不動，`source TEXT PRIMARY KEY` 維持）、`--candidate` 語義（不動）、跨書 no-DB replay（不做）、第二 backup file（不做）、`俺` 雙 row（禁止，見 prd A）。
- (A) `俺 → 波多江` retire 是資料治理操作（All 書 CSV + DB），與 (B) 程式變更同 task、不同驗收，互不阻塞。

## Contracts

### no_db marker（schema 加法）

- pack 新增欄 `no_db`（`fix_io.py:35-50` `_CANDIDATE_FIELDNAMES` 尾部追加，保持欄序相容）；`no_db=1` = 未經 glossary validation／upsert 的 manual NER 資料。
- `nlp_dict.manual.json`：未綁 anchor 的 claim 進 `no_db_terms[]`，已綁 anchor 的進 `ner[]`，均帶 `no_db=true`。
- 舊 pack 無 `no_db` 欄 → 全視 normal rows（向後相容）。

### `nlp fix --no-db`（全功能減DB）

- 接受全部既有 options；跳過 `GlossaryStore` 建構、`validate_term_claim`、`upsert_term(manual)`、`set_keep`、DB alias merge（`review_loop.py:114-130`）。
- 落點表（round-4 定案）：TERM／metadata flags → `no_db_terms` 或 NER entry；`--idx`／selection／`--all` → manual NER + reviewed CSV + rerender；`--no-grep` → claim only（仍 canonical + rerender）；`--alias-to` → `canonical.json` 半保留（`review_loop.py:160-212` file-based）。
- 既有互斥（`--idx`／`--all`、`--all`／`--no-grep`）保留；不新增 combo 禁令；`TERM` 在 `--no-db` 下 optional。
- 校驗：免 store pack-style validator（必填 source、control-char、key-length、pair target、type／gender 正規化、alias 切分去重、`alias_to` 非 self）；partial 只讀同名 no-DB claim。
- `--all --no-db` 先印 count，MVP cap 200，超 cap 停並提示分批 `--idx`。

### default `nlp-fix import` backup（無 flag）

- 逐 row 判 `no_db=1`：normal 照舊；no-DB 不建 store，只存 claim／materialize idx／批末 rerender；無 idx 只 backup claim。
- Collision：DB-backed wins，與順序無關（覆蓋並清 `no_db=true`，或跳過計 collision）。
- 回報 `requested/applied/skipped/collision` counts；double-import 冪等（surface + anchor 合併）。

## Data flow

```
fix --no-db:  CLI opts --pack-validator--> no_db_terms / manual ner(no_db=true)
                                                --> ner_candidates.csv(reviewed)
                                                --> apply_manual_ner --> chapters
fix normal:   CLI opts --validate/upsert/set_keep--> db --> manual/candidates --> chapters
export:       manual.json(no_db_terms + ner) --> pack(+no_db col)
import:       pack row --marker--> normal(DB path) | no_db=1(sidecar path) --> rerender
```

## Tradeoffs

- Validator 重寫 vs 複用 store：選前者小子集（no-DB 不可讀 DB 做覆蓋），重複邏輯以 helper 內聚收斂，不跨層共用 store。
- cap 200：heuristic，disposable-copy 實測後可調（GUESS／LOW）。
- `TERM` optional：Typer 簽名相容需 proof（help + 舊調用不破）。

## Compatibility / rollout / rollback

- 全加法：新 flag、新欄、新 sidecar key；舊 pack／舊調用行為不變。
- Rollout：先 disposable state copy 跑 first proof（normal + no-DB + collision + double-import），再進書。
- Rollback：revert commit 即回；no-DB sidecar 資料以 pack 匯出留存，不丟失。
