# NER 記錄指南：fix-all → fix 重命名 + 删 fix_nlp + X-NER 改渲 glossary type

## Goal

清理 NER/術語命令面：刪除舊 `nlp fix`（fix_nlp，TOK/POS/NER 重對齊覆写），把 `nlp fix-all` 重命名為 `nlp fix`；NER 標注語意改由 glossary `--type` 承載（移除 NER/TOK/POS 覆写參數，保留 `--extra`/`--idx`）；`<X-NER>` 渲染改為 glossary type 屬性。NLP 模型輸出不可微調，人只做 accept/review。

## Confirmed facts（代碼核證）

- `nlp grep`（cli.py:2681）純唯讀預覽 occurrence；`nlp-util --grep --skip-reviewed`（cli.py:2266）亦純唯讀，過濾讀 `manual_dict.ner`（cli.py:2346）。
- `nlp fix-all`（cli.py:2711）→ `review_loop.fix_all`：grep 選號 → `_write_selected_occurrences` 寫 `manual_dict.ner` + `ner_candidates.csv` reviewed=true → apply-nlp。
- `<X-NER>` 渲染 SSOT = `apply_manual_ner` 讀 `manual_dict.ner`（`apply.py:20-31,66`）；sidecar `ner[]` 僅供偏移定位，不提供 label/extra。
- 舊 `nlp fix`（fix_nlp，cli.py:1861）+ `_fix_nlp_impl`(1042)/`_fix_nlp_tok_pos`(1144)/`_fix_nlp_ner`(1194) 僅互調，無外部 caller → 可整刪。

## Requirements

### 1. 重命名 `nlp fix-all` → `nlp fix`

- 命令名 `fix-all` → `fix`；`nlp grep` docstring「選號人審在 `nlp fix-all` 內完成」改 `nlp fix`（cli.py:2692）。

### 2. 刪除舊 `nlp fix`（fix_nlp）

- 刪 `fix_nlp`(1861) + `_fix_nlp_impl`(1042) + `_fix_nlp_tok_pos`(1144) + `_fix_nlp_ner`(1194) 及內部引用。
- `lexicon` docstring 提及 fix-nlp 處改述（cli.py:1905,1945）。

### 3. `nlp fix` 簽名清理

- 移除 NER 覆寫：`--to`/`--label`/`--tag`；移除 TOK/POS 覆寫：`--tok`/`--pos`。
- 保留：`--type/--subtype/--note/--gender/--extra/--alias-to/--target/--reading/--aliases/--status/--provenance/--female/--male/--unknown/--all/--no-grep/--idx`（--idx 自 fix-all 沿用，單錨點 `<ch>/<seg>/<occ>`）。

### 4. NER label 由 glossary type 派生

- `review_loop._write_selected_occurrences` 去 `label` 參數；`label = f"{type}/{subtype}" if subtype else type`（取自 `term_obj.type`/`type_secondary`）。
- 仍寫 `manual_dict.ner`（type/subtype/gender/extra/alias_to 自 glossary db 补全）+ `ner_candidates.csv` reviewed=true。

### 5. `<X-NER>` 渲染改 glossary type 屬性

- `apply.py` 渲染串改：`<X-NER type="{TYPE}[/{SUBTYPE}]" gender="{GENDER}" extra="{EXTRA}" alias-to="{ALIAS_TO}">surface</X-NER>`。
- 屬性取自 `manual_dict.ner` 條目快照（fix 時自 db 补全）；`gender/extra/alias-to` 空則省略；`note`/`target` 不進 X-NER。

### 6. `nlp-util --grep --skip-reviewed` 保持唯讀

- 不寫任何檔案；reviewed 過濾仍讀 `manual_dict.ner`（cli.py:2346）。

### 7. spec §15 + usage docs（英/中）同步

- §15 刪誤述（"grep 標記 reviewed" / "移除 --extra/--idx"），補新 X-NER schema、命令重命名、fix_nlp 刪除。
- `docs/usage.md` / `docs/zh/usage.md` 命令名 + 參數 + X-NER 格式更新。

## Constraints

- `manual_dict.ner` 仍為 `<X-NER>` 渲染 SSOT；`nlp-util` 永遠唯讀。
- `apply.py` 渲染時不重讀 glossary.db（取 manual_dict.ner 快照）。
- 不破壞 apply-nlp 渲染路徑（僅標籤格式變）。

## Acceptance Criteria

- [ ] `uv run trans-novel nlp fix <epub> <term> --type PERSON` 寫 manual_dict.ner + csv reviewed，渲染 `<X-NER type="PERSON" ...>`
- [ ] `nlp fix-all` 命令不存在；舊 `nlp fix`（fix_nlp）不存在
- [ ] `nlp fix --idx <ch>/<seg>/<occ>` 單錨點可用
- [ ] `<X-NER>` 新 schema（type/subtype/gender/extra/alias-to，空省略，無 note/target）
- [ ] `nlp-util --grep --skip-reviewed` 不寫檔案（唯讀）
- [ ] `ruff` / `pytest` 綠
- [ ] spec §15 + usage docs 同步

## Out of scope

- apply-nlp 渲染邏輯重寫（僅標籤格式）
- glossary db 欄位變更
- TOK/POS 覆寫功能（移除，不替代）
- NER sidecar 產生（prepare-nlp/review-nlp）不變
