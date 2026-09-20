# PRD: glossary refine 增強 — alias group 上下文 + ruby 上下文 + 書級 scope

## 目標
強化 `glossary refine`（`Refiner.research` 為 CLI `glossary refine`、web `glossary-refine`、`refine/research` 共用 SSOT）：
1. **R1 alias group 上下文（單 leaf 定向）**：refine 一個 leaf 術語時，從 `analysis.json` 的 `characters` 取其所屬 alias group（canonical `source` + `aliases`）含現 target 一併進 prompt；要求 LLM 在 `$book_scope` 語境下為【本術語】產出 **high-entropy、能與組內其他成員區分**的專屬譯名。輸出仍為單一 `target`（寫本 leaf row）。per-alias 譯名由「逐 leaf refine」達成。
2. **R2 ruby 讀音上下文**：term 在章節 source 以 ruby 標記 `〘kana〙` 出現時，grep 全章節取**首個含 term 且帶 `〘〙` 的段**（作者讀音形式）補 prompt。不用 glossary.reading（該欄不準）。
3. **R3 書級 scope + 語體**：refine 系統提示注入 `analysis.json` 的 `content_rating`/`genre`/`tone` 作獨立「書級設定」塊（`$book_scope`），並顯式「僅台灣繁體中文、禁簡體」。persona 保持原 `$tgt_label 語用學/$tgt_label 文學語感` 不動。

## 背景（已查實）
- `glossary.db` schema **無 `alias_to` 欄**（PRAGMA 證實）；alias group 權威來源 = `analysis.json` `characters`（`source`=canonical + `aliases`）。`nlp-fix fix --alias-to` 寫入 analysis.json。
- alias = glossary.db 獨立 PK row；譯 LLM 經 `render_glossary`（`prompts.py:1378`）逐 row 取 target。refine 為單 leaf 定向 → 每次寫一個 row；**無 schema / resolver / assemble 改動**。
- ruby 標記 `〘kana〙`（`epub_reader.py:53-55`）；章節 source 含 ruby。
- **R3 根因**：`config.target_lang="zh"` → `tgt_label="中文"`；refine 系統提示寫死「中文語用學」→ LLM 產 zh_CN。`analysis.json` 頂層有 `content_rating`/`genre`/`tone`（已讀）。前次 AI session 曾洗掉 prompts.py 的 book-type 注入。

## 需求
### R1 alias group 上下文（來源：analysis.json characters；單 leaf 定向）
- `research` 載 `analysis.json`，找 character 使 `source==term` 或 `term in aliases` → `group = [source] + aliases`。
- 無命中 → 單條 refine（不掃 db 反查）。
- 組 block 列出**全組成員 surface + 各自現 target + reading**（成員 row 經 `store.get_term` 讀，僅作上下文）。
- 提示詞要求：在 `$book_scope` 語境下，為【本術語】產出 high-entropy、能與組內其他成員區分的專屬譯名；LLM 回單一 `target`（寫本 leaf row）+ 可選 `note` 說明區分依據。
- **不**回傳 `alias_targets`、不寫全組；per-alias 譯名由逐 leaf refine 達成。

### R2 ruby 讀音上下文
- `build_ruby_context(term, run_dir)`：候選章節段中找 `term in strip_ruby_markers(seg.source)` 且 `〘` in `seg.source` 的首段 → 回傳含 ruby 的段；無 → `""`。

### R3 書級 scope + 語體
- `research` 載 `analysis.json` 取 `content_rating`/`genre`/`tone` 組 `$book_scope` 字串，傳 `render(book_scope=...)`。
- `GLOSSARY_REFINE_SYSTEM`：persona 保持原 `$tgt_label 語用學/$tgt_label 文學語感`；**新增獨立「書級設定」塊**注入 `$book_scope`；增硬規「僅台灣繁體中文、禁簡體」。

## 約束
- C1 `Refiner.research` 為 CLI+web 共用 SSOT，變更加性。
- C2 `build_occurrence_context` 為出現文脈 SSOT；R2 新增 `build_ruby_context` 復用 `grep_term` + `strip_ruby_markers`。
- C3 **無 glossary.db schema 變更**（不新增 alias_to 欄；不寫全組）。
- C4 新 prompt placeholder 顯式傳空串（含 `book_scope`）。
- C5 `upsert_term` / `apply` 契約不變（仍寫單一 source row）。
- C6 alias group 只從 `analysis.json` 取，**不**掃 glossary.db 反查。

## 驗收標準（可觀測）
- A1 `build_ruby_context("梅屋敷櫻子", run_dir)` 回含 `〘〙` 的段；無 ruby → `""`。
- A2 `research` prompt 含 alias group block 當 analysis.json 有該 term 的 character；含 ruby block 僅當有 ruby 段；含「書級設定」塊（R-18+…）；persona 仍含「$tgt_label 語用學」。
- A3 整合：fake LLM 回 `target="小秀一"`（leaf 柊木さん）→ `get_term("柊木さん").target=="小秀一"`；其他成員 row 不變。
- A4 語體：refine 輸出 target 全繁體中文、台灣用語、無簡體。
- A5 回歸：無 character 命中 / 無 ruby 的術語 prompt 與改前一致；`upsert_term` 舊呼叫不變；`research(store=None)` 等同改前。

## 不在範圍
- glossary.db schema 變更 / alias_to 欄 / 寫全組 alias_targets。
- resolver / assemble 改動。
- 掃 glossary.db 反查 canonical。
- 改全局 `target_lang` 預設（僅 refine 提示詞顯式禁簡體）。
- persona 改寫（保留 `$tgt_label 語用學/$tgt_label 文學語感`）。

## 待確認決策
- D1（已決）：per-alias 譯名由「逐 leaf refine」達成；單次呼叫寫本 leaf row。
- D2（已決）：alias group 來源 = `analysis.json` characters；不掃 db。
- D3（已決）：書級 scope 來源 = `analysis.json`（content_rating/genre/tone）；不新增 config.book_scope；persona 不動。
