# Implement: glossary refine 增強（analysis.json alias group + ruby 上下文 + 書級 scope）

## 執行順序
1. `nlp/grep.py`：新增 `build_ruby_context(term, run_dir, *, max_hits=1)`：
   - `cands = {occ.chapter for occ in grep_term(term, run_dir, skip_reviewed=False)}`。
   - 候選章節逐段：若 `term in strip_ruby_markers(seg.source)` 且 `〘` in `seg.source` → 回 `seg.source`；取首 hit；無 → `""`。
   - import `strip_ruby_markers`（`epub_reader.py:670`）。
2. `glossary/refiner.py`：
   - 輔助純函數（run_dir 驅動）：
     - `_character_group(run_dir, term)`：載 analysis.json `characters`；`c["source"]==term or term in c.get("aliases",[])` → `[c["source"]] + [a for a in c["aliases"] if a != c["source"]]`；無 → None。
     - `_book_scope(run_dir)`：載 analysis.json 取 `content_rating`/`genre`/`tone` → 三段字串；缺 → `""`。
   - `research(self, source, existing_entry_context="", store=None)`：
     - `ruby_block = build_ruby_context(source, self.run_dir)`。
     - `group = _character_group(self.run_dir, source) or [source]`。
     - group_block：每 surface `store.get_term(surface)` 取現 target/reading（僅上下文）。
     - render 傳 `reading_occurrences=ruby_block, alias_group=group_block, book_scope=_book_scope(self.run_dir)`（空串降級）。
     - LLM 回單一 `target`（本 leaf 區分譯名）+ 可選 `note`。
   - `apply`：**不變**（寫 source row 既有單 row 行為）。
3. `agents/prompts.py`：
   - `render`：`kwargs.setdefault("book_scope", "")`。
   - `GLOSSARY_REFINE_SYSTEM`：persona 保持原樣（含 `$tgt_label 語用學`/`$tgt_label 文學語感`）；新增獨立「書級設定」塊（`$book_scope`，空→省略）+「僅台灣繁體中文、禁簡體」硬規。
   - `GLOSSARY_REFINE_USER`：增 `$reading_occurrences` / `$alias_group` + 區分指令（為【本術語】產出 high-entropy、能與組內其他成員區分的專屬譯名）。
4. `cli.py:2133`：`refiner.research(source, existing_text, store=glossary)`。
5. `speech_web.py` `refine/research`：同步傳 `store`（取 `glossary`）；不傳則等同改前。

## 驗證指令
- 單元（新增 `tests/test_glossary.py`）：
  ```
  uv run pytest tests/test_glossary.py -k "refine or ruby_context or alias_group or book_scope"
  ```
  - `build_ruby_context("梅屋敷櫻子", run_dir)` 回含 `〘〙` 的段；無 ruby → `""`。
  - `_character_group(run_dir, "柊木さん")` 回 `[柊木静音, 柊木, 柊木さん, 静音, ...]`（analysis.json）；`_character_group(run_dir, "波多江秀一")` 回其組。
  - `research` prompt 含 alias group block 當 analysis.json 有該 term 的 character；含 ruby block 僅當有 ruby 段；含「書級設定」塊（R-18+…）；persona 仍含「$tgt_label 語用學」。
  - fake LLM 回 `target="小秀一"`（leaf 柊木さん）→ `get_term("柊木さん").target=="小秀一"`；其他成員 row 不變。
  - 語體：prompt 含「僅台灣繁體中文、嚴禁簡體中文」字樣。
- 回歸：`uv run pytest tests/test_glossary.py tests/test_speech_web.py tests/test_glossary_review_loop.py`。
- R5 io sink 抽樣：`glossary refine All.epub --source 柊木さん` 開 `log_llm_io`，截 `llm_request_logs.jsonl` 確認 prompt 含 alias group + ruby block + 書級設定(R-18+) + 繁體規則 + 原 persona。

## 審查閘
- `uv run ruff check trans_novel/glossary/refiner.py trans_novel/nlp/grep.py trans_novel/agents/prompts.py`。
- 確認 `prompts.render` 新 placeholder 顯式傳值（C4，含 `book_scope`）。
- 確認 persona 未被改寫（仍含 `$tgt_label 語用學`）；`$book_scope` 僅在獨立「書級設定」塊。
- 確認 group 來源僅 analysis.json（C6）；`apply`/`upsert_term` 舊呼叫不變；`research(store=None)` 等同改前。

## 回滾點
- step 1–5 純加性；任一閘失敗即 revert 該步，不進 commit。
