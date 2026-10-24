# Recon: localization-tw ↔ trans_novel（2026-10-24，explorer 調查）

## A) localization-tw

- 建檔輸出：`~/<cache>/runs/<run_id>/`（`build-vocabulary.py:124-147`），指針 `<cache>/current.json`；本機 `~/.cache/localization-tw` **不存在**（未建檔）。
- normalized record schema（`scripts/terminology/common.py:84-90`）：
  `{"id","source","source_id","source_version","url","en":[],"tw":[],"cn":[],"domain","kind","relation","definitions":[],"pronunciations":[],"original":{}}`；kind = term/dictionary/technical/style。
- `search.py`：單命令 CLI，`--mode exact|substring|fuzzy|regex --domain --source --json`；讀 `current.json` → `records.jsonl` + `conflict-evidence.jsonl`。
- 語言覆蓋：linguipedia = 臺↔中兩岸差異（`tw_word`/`cn_word`）；microsoft = en-US↔zh-TW（10,770 筆）；moe = 繁中單語辭典。**無 ja 來源術語資料**（`references/japanese.md` 只是一般指南）。
- 測試：stdlib `unittest`；唯一外部依賴 openpyxl（MOE XLSX import）。

## B) trans_novel glossary

- `GlossaryTerm`（`glossary/store.py:262-297`）：`source(PK)/target/reading/type/type_secondary/gender/aliases/first_chapter/note/extra/status/provenance/keep`；DB = `<run_dir>/glossary.db`（`pipeline/runstore.py:146-150`），sqlite3 WAL。
- 寫入：extractor（LLM 抽取，source 須命中源文）→ `upsert_term`（同 source 異 target → `term_conflicts`，不覆寫）；merge = union-find 預分組 + LLM 裁決。
- CLI：`glossary list/conflicts/resolve/set/refine/export/retire/mark-nonreviewed/import(棄用)/pick-names`（cli.py:1912…2948）。
- prompt 注入：`agents/translator.py:74-143` 批級 `terms_in` → `prompts.render_glossary`（prompts.py:1476-1516）→ 7 個模板 `$glossary`。
- 台灣用語約束現況：**只在** GLOSSARY_EXTRACTOR 語體段（prompts.py:1154：禁簡體/大陸用語/簡繁混用）；TRANSLATOR_SYSTEM 與 REVIEWER_SYSTEM 無此禁令。
- 檢查 hook 候選：① `postprocess/punct.py` 新增平行檢查函數；② 接 `pipeline/translation.py:679-691` 章末定稿點（`normalize_zh_segments` 呼叫處）；③ REVIEWER_SYSTEM 加錯誤類別（走既有 review_fix_loop）；④ `review_term_verdict`（store.py:201-244）target 側 zh-CN 偵測。
- config：`TranslationConfig.glossary_scope="chapter"`（config.py:225）、`config.yaml:93` 同鍵、bible `term_merge_batch_size`。

## C) skills 慣例

- 本 repo skills 放 `.opencode/skills/<name>/`（78 個，皆含 SKILL.md；無 `.claude/`、無 `.agents/`）。
- localization-tw 本身即 skill（根 SKILL.md frontmatter `name: localization-tw`），可整夾複製。
