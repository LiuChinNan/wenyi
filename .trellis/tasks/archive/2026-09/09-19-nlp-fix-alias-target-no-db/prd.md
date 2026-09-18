# nlp-fix alias 蓋 master target 與 --no-db 身份合併

## Goal

修掉 `nlp-fix fix --alias-to` 兩處非預期全域寫入，讓「只連其中幾段」成為可能：選集 NER 照寫 per-occurrence `alias-to`，但 DB／身份層不再被強制全域合併；alias 自身 `target` 不得覆寫 master 已有 `target`。

## Background（實證）

- `uv run trans_novel nlp-fix fix All.epub お姉さん --type PERSON --female --alias-to ＯＬさん`（選 2/8 處）後，`analysis.json` 的 `ＯＬさん.target` 從 `上班族女性（OL）` 被洗成 `姐姐`（alias 自身 target），前端下拉（`label = target || source`）跟著顯示 `姐姐`。
- 同時 `glossary.db ＯＬさん.aliases` 被寫入 `お姉さん`（全域），外加自別名 `ＯＬさん`；`canonical.json.characters` 留有舊雙寫殘留。
- `--no-db` 只跳過 `glossary.db`，PERSON 照樣經 `set_canonical_mapping(review_loop.py:680-688)` 寫 `analysis.json` 全域 `attach`——目前沒有 flag 能做到「零身份合併、只寫選集 X-NER」。

## Requirements

1. `attach_character_alias` 不得用 alias 的 `target` 覆寫 master 已有 `target`（只補空；`gender/note` 同理只補空，不覆寫已有值）。
2. `--no-db` 模式下：跳過一切身份合併——不寫 `glossary.db`（既有），也不寫 `analysis.json`（`attach/upsert`）與 `canonical.json`；只寫選集 NER（`manual_dict` + `ner_candidates.csv` reviewed 行）+ 重渲染 `source_annotated`。
3. `merge_absorb` 排除 self-alias（`alias == canonical_source` 不進 `aliases`）。
4. R3 後角色不再寫 `canonical.json.characters`：清掉殘留寫入路徑（若還有），既有髒資料不自動遷移（只修寫入）。

## Non-goals

- 前端 409 死胡同（另案，用戶自理）。
- 已污染 state 的自動修復（已手動還原 `target` 與 DB aliases；`canonical.json` 殘留不動）。
- `glossary.status=conflict` 成因追查（觀察中，非本次）。

## Acceptance Criteria

- [ ] `nlp-fix fix BOOK お姉さん --type PERSON --alias-to ＯＬさん` 後，`analysis.json ＯＬさん.target` 保持原值（`上班族女性（OL）`），`aliases` 正常附加 `お姉さん`。
- [ ] `nlp-fix fix BOOK お姉さん --type PERSON --alias-to ＯＬさん --no-db`（選集）後：`glossary.db`、`analysis.json`、`canonical.json` 三處零 diff；`manual_dict` NER 條目帶 `alias_to` + `ner_candidates.csv` reviewed 行正常寫入；重渲染後選集段有 `<X-NER alias-to="ＯＬさん">`。
- [ ] `merge_absorb(X, aliases=[X])` 後 `aliases` 不含 `X`。
- [ ] `tests/test_character_identity.py`、`tests/test_nlp_fix_canonical.py`、`tests/test_cli.py` 全綠；`ruff` 乾淨。
