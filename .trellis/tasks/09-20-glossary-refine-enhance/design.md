# Design: glossary refine 增強（analysis.json alias group + ruby 上下文 + 書級 scope）

## 邊界（SSOT）
- `Refiner.research`（`refiner.py:49`）：refine 提示詞組裝 SSOT（CLI `cli.py:2067` / web `cli.py:3190` / `speech_web.py`）。
- `build_occurrence_context`（`grep.py:135`）：出現文脈 SSOT。
- `GlossaryStore`（`store.py`）：glossary.db SSOT；`upsert_term` / `render_glossary` 消費。
- `GLOSSARY_REFINE_USER` / `_SYSTEM`（`prompts.py:1056/1073`）：模板。
- `analysis.json`（run_dir 內）：alias group（`characters`）與書級 scope（`content_rating`/`genre`/`tone`）來源。

## 資料模型（無變更）
- alias = glossary.db 獨立 PK row；alias group 權威來源 = `analysis.json` `characters`（`source`=canonical + `aliases`）。glossary.db **無 alias_to 欄**。
- refine 為**單 leaf 定向**：每次呼叫寫一個 row；per-alias 譯名由逐 leaf refine 達成。
- **無 schema / resolver / assemble 改動。**

## 資料流（改後）
```
CLI glossary refine --source <TERM>        # TERM 即本 leaf
  └─ refiner.research(source, existing_text, store=glossary)
  │    ├─ occurrences = build_occurrence_context(run_dir, source)            # 既有
  │    ├─ ruby_block = build_ruby_context(source, run_dir)                  # R2
  │    ├─ group = _character_group(run_dir, source)  # analysis.json characters
  │    ├─ group_block = 各成員 surface+現 target+reading（store.get_term 讀，僅上下文）
  │    ├─ book_scope = _book_scope(run_dir)        # analysis.json content_rating/genre/tone
  │    └─ prompts.render(..., reading_occurrences=ruby_block, alias_group=group_block,
  │                       book_scope=book_scope)
  └─ suggestion = RefineSuggestion(target=<本 leaf 的區分譯名>, note=區分依據)
  └─ refiner.apply(glossary, suggestion)   # 寫本 leaf row（既有單 row 行為）
```

## 變更清單
### 1. `nlp/grep.py` — `build_ruby_context`（R2）
- `def build_ruby_context(term, run_dir, *, max_hits=1) -> str`：
  - `cands = {occ.chapter for occ in grep_term(term, run_dir, skip_reviewed=False)}`。
  - 候選章節逐段：若 `term in strip_ruby_markers(seg.source)` 且 `〘` in `seg.source` → 回 `seg.source`；取首 hit；無 → `""`。
  - import `strip_ruby_markers`（`epub_reader.py:670`）。

### 2. `glossary/refiner.py`
- 輔助（純函數，run_dir 驅動）：
  - `_character_group(run_dir, term) -> list[str] | None`：載 analysis.json `characters`；找 `c["source"]==term or term in c.get("aliases",[])` → 回 `[c["source"]] + [a for a in c["aliases"] if a != c["source"]]`；無 → None。
  - `_book_scope(run_dir) -> str`：載 analysis.json 取 `content_rating`/`genre`/`tone` → `"內容分級：…\n類型：…\n語調：…"`；缺 → `""`。
- `research(self, source, existing_entry_context="", store=None)`：
  - `ruby_block = build_ruby_context(source, self.run_dir)`。
  - `group = _character_group(self.run_dir, source) or [source]`。
  - group_block：對每 surface `store.get_term(surface)` 取現 target/reading（僅上下文）。
  - render 傳 `reading_occurrences=ruby_block, alias_group=group_block, book_scope=_book_scope(self.run_dir)`（空串降級）。
  - LLM 回單一 `target`（本 leaf 的區分譯名）+ 可選 `note`。
- `apply`：**不變**（寫 source row 的 target/reading/aliases/note，既有單 row 行為）。

### 3. `agents/prompts.py` — 模板 + render
- `render`：`kwargs.setdefault("book_scope", "")`。
- `GLOSSARY_REFINE_SYSTEM`：
  - **persona 保持原樣**（含 `$tgt_label 語用學` / `$tgt_label 文學語感`），**不**注入 `$book_scope`、不 fallback「輕小說」。
  - 新增獨立區塊（置 system 末尾或 user 前）：
    - `【書級設定】\n$book_scope`（空→整塊省略）。
    - `【輸出語體】本專案目標語為台灣繁體中文：譯法僅可用繁體字與台灣用語，嚴禁簡體中文、中國大陸用語、簡繁混用；即使 source 含日文漢字，target 也須為繁體中文。`
- `GLOSSARY_REFINE_USER`：增 `$reading_occurrences` / `$alias_group` + 區分指令：
  - `alias_group` 塊列出全組成員 surface + 現 target + reading（含 canonical target）。
  - 指令（user 末尾）：`【alias group 區分翻譯】上方為本術語所屬 alias group（canonical 及其各 alias surface，含現 target）。請在 $book_scope 語境下，為【本術語】產出 high-entropy 的專屬 $tgt_label 譯名，且必須能與組內其他成員的譯名清楚區分（不要與其他成員譯名相撞）；僅輸出本術語的 target（及必要 note 說明區分依據）。`

## 相容性
- `Refiner.research` 舊呼叫（`store=None`）→ 無 group/ruby block，等同改前（單條 refine）。
- `upsert_term` / `apply` 舊呼叫不變；仍寫單一 source row。
- 舊 db 無遷移；analysis.json 為既有檔（只讀）。

## 風險
- R-risk：ruby grep 段含同字異音 ruby → 僅上下文，不寫庫，可回滾。
- R-risk：analysis.json 缺 `characters`/`content_rating` → group 退單條、book_scope 退空，prompt 不崩。

## 回滾
- 全加性：移除 group/ruby block、`book_scope` 塊即還原；無 schema 遷移。

## 停止線（goudi）
- ruby grep 抽樣噪聲 > 訊號 → 砍 R2 留 R1/R3。
- 語體規則致合法繁體被誤拒 → 放寬規則措辭。
- 區分指令致 leaf 譯名過度特異影響全書一致 → 調指令強調「仍須與 canonical 風格連貫」。
