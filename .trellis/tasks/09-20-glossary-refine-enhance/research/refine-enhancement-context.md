# Research: glossary refine 增強 — 現有實作還原

> 2026-09-20，任務 `09-20-glossary-refine-enhance`。證據皆來自現有程式碼（file:line）。

## 1. refine 主鏈
- `glossary refine` CLI：`trans_novel/cli.py:2067`（`glossary_refine`）。
  - 取 `existing_term = glossary.get_term(source)`（`cli.py:2113`）。
  - 組 `existing_text`（source/target/reading/type/aliases/note，`cli.py:2116-2125`）。
  - `refiner = Refiner(client, config, run_dir=store.run_dir)`（`cli.py:2132`）。
  - `suggestion = refiner.research(source, existing_text)`（`cli.py:2133`）。
  - `refiner.apply(glossary, suggestion)`（`cli.py:2155`）。
- `Refiner.research`：`trans_novel/glossary/refiner.py:49`。組 `glossary_refine_user`，出現文脈 `build_occurrence_context(run_dir, source)`。回 `RefineSuggestion(source, target, reading, aliases, note, rationale)`。
- `Refiner.apply`：`refiner.py:89` → `store.validate_term_claim` → `store.upsert_term`。**只寫單 target**。

## 2. web 路徑（共用 research）
- `cli.py:3190` `glossary_refine_target`（web 單條重譯），`refiner.research(source, existing_text)`（`cli.py:3254`）。
- `speech_web.py` `refine/research` handler 注入 `refiner`（`cli.py:1453`），共用 `Refiner.research`。
- 結論：`Refiner.research` 為 CLI+web SSOT，變更加性即可兩端受益。

## 3. alias group 現狀
- `GlossaryTerm.aliases: list[str]`（`store.py:270`），`from_row` 還原 JSON（`store.py:289`）。
- glossary.db **無 `alias_to` 欄位**（grep store.py 僅 `get_term`/`resolve_term`）；canonical 映射在 analysis/char_index（`export.py`/`review_loop.py` 的 `alias_to` 是 manual_dict/character identity，非 glossary 行）。
- 結論：alias group = `{source} ∪ term.aliases`；refine 的 `--source` 即 canonical PK。不需反向解析。

## 4. reading 現狀
- `GlossaryTerm.reading: str`（`store.py:266`）。
- `state/` 內無 `READING` 字面標記（grep 全倉 `READING` 僅 `reading_mismatch` flag 與 `lookup_names_ja` 的 kana 查詢）。
- 結論：「READING notation」= 術語 `reading` kana 欄位；request #2 = 用 reading grep 全章節取首段補 prompt。

## 5. 出現文脈 SSOT
- `build_occurrence_context(run_dir, term, *, max_hits=5, before=6)`（`grep.py:135`）：`grep_term(term, run_dir, skip_reviewed=False)` → 前 `before` 段原文。
- `grep_term`（`grep.py:32`）掃 `chapters/*.json` 段 source。
- 結論：reading grep 復用 `grep_term(reading, run_dir, skip_reviewed=False)` 即可。

## 6. 提示詞渲染
- `prompts.render(name, *, src="ja", tgt="zh", **kwargs)`（`prompts.py:1331`）→ `tmpl.safe_substitute(**kwargs)`（`prompts.py:1374`）。
- 缺 placeholder 不報錯，但會殘留 `$xxx` 字面 → 新 placeholder 呼叫端須顯式傳空串。

## 7. 對抗性審查要點（初版，已作廢見 §8）
- 初判：不破 glossary.db 單 target SSOT；per-alias 獨立譯名落庫 = schema + 下游變更，成本高。
- 初判：reading homograph 風險僅污染 prompt，不寫庫，可回滾。

## 8. 更正（查實 `test.sh` + `glossary.db` 後，2026-09-20）
> 初版假設「aliases 共享 canonical target 的清單」錯誤。實際資料模型如下：

- `nlp-fix fix ... --alias-to <canonical>`（`test.sh`）為**每個 alias surface 建獨立 glossary row**；canonical row 的 `aliases` 清單含全組成員。
  - 例：`波多江秀一`(canonical, target=波多江秀一) 與 `波多江くん`(alias row, target=波多江) 皆為獨立 PK row。
  - 多數 alias row 仍 `source_only`（target 空），待 refine 填。
- **glossary.db schema 無 `alias_to` 欄**（`PRAGMA table_info` 證實）；canonical 映射在 `analysis.json` 的 character identity，不在 glossary.db。
- **翻譯消費**：glossary 由 `render_glossary`（`prompts.py:1378`）逐 row 渲染 `source → target`，清單含 alias row（`all_terms` 回所有 row）→ 譯 LLM 直接取每 alias 自己的 target。**故 per-alias 譯名寫回 alias row 即被翻譯自動消費，無需 schema / resolver / assemble 改動。**
- **結論（設計定案）**：refine 把每成員譯名寫回各自 row；無 schema 變更、無 resolver 改動。初版「新增 alias_targets 欄 / R2 resolver 優先邏輯」作廢。
- 風險修正：alias_targets key 必須 ⊆ canonical.aliases（防孤兒映射誤寫非組成員）；alias row 不存在時跳過+warning。

## 9. R2/R3 更正（用戶反饋，2026-09-20）
- **R2 重定向**：用戶澄清「READING notation」= 章節 source 的 ruby 標記 `〘kana〙`（`epub_reader.py:53-55`；`strip_ruby_markers` 去標），即作者寫的讀音形式；**非** glossary.reading 欄（該欄不準，用戶明示）。
  - 初版 R2 用 `canonical.reading` grep 錯誤 → 作廢。
  - 正確：`build_ruby_context(term, run_dir)` 掃候選章節段，找 `term in strip_ruby_markers(seg.source)` 且 `〘` in seg.source` 的首段，回傳含 ruby 的段。
- **R3 語體/scope 根因**：
  - `config.target_lang="zh"`（`config.py:304`）→ `tgt_label=langprofile.label("zh")="中文"`（`langprofile.py:13`）→ refine 系統提示寫死「中文語用學/中文文學語感」→ LLM 產 zh_CN（用戶反饋：用 zh_CN 非 zh_TW、用「中文語用」非 R-18 輕小說 scope）。
  - 修法：refine 系統提示增硬規「僅台灣繁體中文、禁簡體」；新增 `$book_scope`（config.book_scope，預設 `""`）替掉泛型「中文語用」，本書設 `book_scope="R-18 輕小說"` 方生效。
  - config 現僅 `glossary_scope`/`ner_scope`（`config.py:217-218`），無 book_scope。
- **D2/D3 更正（用戶反饋，2026-09-20）**：
  - **D2**：alias group 來源改為 `analysis.json` 的 `characters`（`source`=canonical + `aliases`），**不**掃 glossary.db 反查。`glossary.db` 經 PRAGMA 證實**無 alias_to 欄**；canonical 映射在 analysis.json（已讀 `ＯＬさん` 項：`source`+`aliases`）。refine 時找 `c["source"]==term or term in c["aliases"]` → 組 = `[source]+aliases`。無命中 → 單條 refine。
  - **D3**：書級 scope 來源改為 `analysis.json` 頂層 `content_rating`/`genre`/`tone`（已讀：R-18+／青春校園性喜劇／輕鬆調侃…），**不**新增 `config.book_scope` 欄。前次 AI session 曾把 prompts.py 的 book-type 注入洗掉，故本任務從 analysis.json 正確接回 `$book_scope`。
  - 成員現 target/reading 仍自 glossary.db row 讀（僅作 prompt 上下文，非找組）。
- **最終重框（用戶 STOP 修正，2026-09-20）**：
  - persona 保持原 `$tgt_label 語用學/$tgt_label 文學語感`；`$book_scope` 只作獨立「書級設定」塊，不進 persona、不 fallback「輕小說」。
  - `refine` 為**單 leaf 定向**：不翻全組、不回 `alias_targets`、不寫全組。組僅作上下文；LLM 為【本術語】這個 leaf 產出 high-entropy、能與組內其他成員區分的專屬譯名；輸出單一 `target`（寫本 leaf row）。per-alias 譯名由「逐 leaf refine」達成。
