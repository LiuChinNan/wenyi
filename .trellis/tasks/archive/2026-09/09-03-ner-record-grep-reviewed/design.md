# Design — NER 記錄指南：fix-all→fix + 删 fix_nlp + X-NER glossary type

## 1. Why

命令面混亂：舊 `nlp fix`（fix_nlp）做 TOK/POS/NER 重對齊覆写，`nlp fix-all` 做 glossary+NER 閉環，兩者功能重疊且 NER 標注參數（`--to/--label/--tag`）與 glossary type 語意重複。NLP 模型輸出不可微調，人只需 accept/review，故 NER 標注語意應由 glossary type 承載，移除覆写參數，命令面收斂為 `nlp fix`（term+occurrence 混合，沿用域铁律下的既有 fix-all 閉環）。

## 2. Boundaries / 不改

- `apply.py` 渲染核心邏輯不變，僅標籤格式串（apply.py:93-96）。
- `manual_dict.ner` 仍為渲染 SSOT（不改用 sidecar 渲染）。
- `ner_candidates.csv` / `skip_reviewed` 過濾語意不變。
- `nlp-util` 永遠唯讀。
- prepare-nlp / review-nlp / glossary store 不變。

## 3. Contracts

### 3.1 `nlp fix`（原 fix-all）簽名

```
nlp fix <epub> <term> [--type/--subtype/--note/--gender/--alias-to
        /--target/--reading/--aliases/--status/--provenance
        /--extra/--female/--male/--unknown] [--all | --no-grep | --idx <ch>/<seg>/<occ>]
```

- 移除：`--to/--label/--tag/--tok/--pos`。
- `--idx`：自 fix-all 沿用（單錨點，跳過 grep）。

### 3.2 NER label 派生

`review_loop._write_selected_occurrences(store, term, selected, *, extra="", term_obj=None, alias_to="")`（去 `label` 參數）：

- 內部 `label = f"{term_obj.type}/{term_obj.type_secondary}" if term_obj.type_secondary else term_obj.type`。
- `is_valid_ner_tag(f"S-{label}")` 閘門保留（type 白名單等價校驗）。
- 寫 `manual_dict.ner` 條目：`tokens/tags/surface/label/occurrences/extra/type/subtype/gender/note/reading/target/alias_to/source`（extra 來自 `--extra`，保留）。
- 寫 `ner_candidates.csv` reviewed=true 行（含 type/subtype/gender/extra/alias_to）。

### 3.3 `<X-NER>` 渲染（apply.py:93-96）

```
tagged = (
    f"<X-NER type={escape(TYPE + ('/' + SUBTYPE if SUBTYPE else ''))}"
    + (f" gender={escape(GENDER)}" if GENDER else "")
    + (f" extra={escape(EXTRA)}" if EXTRA else "")
    + (f" alias-to={escape(ALIAS_TO)}" if ALIAS_TO else "")
    + f">{escape(surface)}</X-NER>"
)
```

- TYPE/SUBTYPE/GENDER/EXTRA/ALIAS_TO 取自 `entry`（manual_dict.ner 快照）。
- `note`/`target` 不渲染。
- 空屬性省略。

### 3.4 删除 fix_nlp

- 刪 `fix_nlp`(cli.py:1861-1920) + `_fix_nlp_impl`(1042-~1367) + `_fix_nlp_tok_pos`(1144) + `_fix_nlp_ner`(1194)。
- `lexicon` docstring 提及 fix-nlp 處改述（cli.py:1905,1945）。

## 4. Data flow

`nlp fix <term> --type PERSON` → `fix_all`（grep 選號 / `--idx` 單錨點）→ `_write_selected_occurrences`（label=PERSON，寫 manual_dict.ner + csv reviewed）→ `_apply_nlp_rerun` → `apply_manual_ner` 讀 manual_dict.ner → `<X-NER type="PERSON" ...>`。

## 5. Tradeoffs

- label 收窄至 glossary type 白名單（不再任意 NER 標籤）；模型 NER 標籤若不在 glossary type 空間，需先建 glossary term（type 對應）才能標注。可接受：人只 review，不微調。
- manual_dict.ner 為 fix 時快照；glossary db 後續改 type 不會自動反映到已渲染 X-NER，需重跑 `nlp fix`（現有行為）。

## 6. Rollback

- 純加減參數 + 重命名 + 渲染串格式；無資料遷移。回滾 = git revert。

## 7. Validation

- `uv run trans-novel nlp fix <book> <term> --type PERSON --extra "full name" --alias-to <canon>` → 查 manual_dict.ner 含 label=PERSON、extra、alias_to；`nlp-util --grep` 查 source_annotated 含 `<X-NER type="PERSON" extra="full name" alias-to="<canon>">`。
- `nlp fix --idx 0/0/1 <term> --type PERSON` 單錨點。
- `python -c "import trans_novel.cli"` 確認無 fix_nlp / fix-all 符號。
- `ruff check trans_novel` + `pytest tests/test_glossary_review_loop.py tests/test_cli.py`。
