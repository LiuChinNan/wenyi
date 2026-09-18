# Design：alias target 保護 + --no-db 零身份合併

## 改動邊界（只改三處，不碰渲染/翻譯消費端）

1. `trans_novel/pipeline/character_identity.py`
   - `attach_character_alias`：經 `upsert_character_master` 補 master 空缺欄位時，改「只補空」語意——master 已有值（`_has_value`）的欄位不覆寫。重點是 `target`；`gender/note/reading` 一併只補空，與 `merge_character_identity` 的 `_prefer_known` 對齊。
   - 注意 `attach` 內兩次 `upsert_character_master(master, fields)`（self-alias 脫離路徑 + 正常路徑）都受惠，不需分叉。
   - H1 MOVE 搬移（`moved_record` 欄位併入）已是「master 空缺才補」語意（`character_identity.py:195-201`），保持不動。

2. `trans_novel/glossary/review_loop.py`
   - `fix_all`：character 路徑的 `attach/upsert`  теори上不再需要傳 `target`（身份層不該吃 alias 的譯法），但最小改法是依賴改動 1 的只補空語意；二選一，推薦改動 1 即可，`fix_all` 不動（`char_fields` 過濾空串的 R9 保留）。
   - `merge_absorb`：`aliases` 迴圈加 `a != canonical_source` 條件，排 self-alias。
   - `set_canonical_mapping`：character 分支（`type_ == "character"`）是 `--no-db` 仍合併身份的根因。改法：在 `cli.py --no-db` 路徑（`cli.py:2421-2425`）**不呼叫** `set_canonical_mapping`（選集 NER 照寫），而非改 `set_canonical_mapping` 本體（`canonical edit` 仍需它）。同時 `fix_all` 的 DB 路徑不受影響。

3. `trans_novel/cli.py`（`nlp-fix fix --no-db`，約 2408-2460 行）
   - `elif alias_to:` 分支：`--no-db` 時跳過 `set_canonical_mapping`，`canonical_updated=False`；NER entry（`alias_to` 帶入 `_write_selected_occurrences`）與 `no_db=true` 標記、rerender 照常。
   - `canonical.json.characters` 殘留：character 經 R3 只走 `analysis.json`；檢查 `cli.py --no-db` + `fix_all` 是否還有寫 `canonical.json.characters` 的路徑（`fix_all` 已無，`built_canon=None`），若無則 design 層面已乾淨，只需測試釘住「character 操作不碰 `canonical.json`」。

## 資料流（修後 `--no-db` 選集 alias）

```
grep 選號 → _write_selected_occurrences(term, selected, alias_to)
  → manual_dict.ner entry{alias_to, no_db:true} + csv reviewed
  → _apply_nlp_rerun → source_annotated 選集段 <X-NER alias-to>
DB/身份零寫入：glossary.db ×，analysis.json ×，canonical.json ×
```

章索引仍能透過 X-NER 信號（`char_index._parse_xner` 解析 `alias-to` + surface）把選集段歸到 master，不依賴全域 `aliases`。

## 風險

- 只補空語意：若 master `target` 是錯的、alias `target` 是對的，人工需用 `glossary set --target` 顯式改（符合 manual 顯式覆寫語意，可接受）。
- `--no-db` 跳過 `set_canonical_mapping` 後，`--canonical + --no-db` 的 self-master 註冊也跳過——按「零身份合併」定義正確；需在 `--help` 補一句。
