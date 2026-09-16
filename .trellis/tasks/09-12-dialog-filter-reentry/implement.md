# Implement：understand dialog 接線 chapter_character_index 與指紋 re-entry

## 執行順序
1. **閱讀上下文**：`pipeline/understanding.py` `_prefill_dialog`（`:530-554`）、`action_fingerprint`（`:88-108`）、`_fingerprint_messages`（`:135`）、`_analyzer_profile`（`:111`）；`pipeline/translation.py` `_chapter_char_index`（`:274-318`）；`agents/char_index.py` `chapter_character_index`（`:120`）；`agents/dialog_attribution.py` `attribute_chapter`（`:180-267`）。
2. **W1 過濾接線**：在 `_prefill_dialog` 每章迴圈內，於 `attribute_chapter` 呼叫前，照搬 `translation.py:293-307` 構造 `ch_annotated / ch_text / ch_speakers` 並呼叫 `chapter_character_index`，套用空/≤3 回退 + 同名事件。把 `filtered` 傳給 `attribute_chapter(ch, filtered)`（取代 `characters`）。
3. **W2 指紋 re-entry**：
   - 引入 `import hashlib, json`（若未 import）。
   - 計算 `canon_hash = hashlib.md5(json.dumps(store.load_canonical() or {}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()`。
   - `dialog_input = "\n".join(s.eff for s in ch.text_segments) + f"\n#canonical:{canon_hash}"`。
   - `dialog_fp = action_fingerprint(dialog_input, _dialog_fingerprint_messages(ch, filtered), _analyzer_profile(self._runtime))`（新增 `_dialog_fingerprint_messages` 渲染 dialog system+user prompt，或複用既有 dialog prompt 渲染；若複用成本高，可暫以 `dialog_input` + 空 messages 計算，但須與 extract 同口徑——優先用 `_fingerprint_messages` 模式）。
   - 改章級閘：原 `if any(status in (auto,confirmed)): continue` 改為「指紋未變且全 confirmed → continue」；否則跑 `attribute_chapter` 並寫 `ch.meta["dialog_fingerprint"]=dialog_fp`。
4. **W3 事件**：新增 `log_event("dialog_char_filter", chapter=ci, total=len(characters), filtered=len(filtered))` 供 AC1 觀測；空/≤3 回退沿用 `chapter_char_index_empty_fallback` / `chapter_char_index_small_passthrough` 事件名。
5. **lint**：`uv run ruff check trans_novel/pipeline/understanding.py`。
6. **測試**：跑相關現有 test（`uv run pytest tests/ -k dialog` 或 understanding 相關）；確認無回歸。

## 驗證指令（對應 AC）
- AC1/AC2：`uv run python -m trans_novel.cli understand <book> --dialog --chapters <N>` 後查 `state/<book>/` 事件日誌含 `dialog_char_filter` 與 fallback 事件；X-NER 章 `filtered<total`，空 X-NER 章 `filtered==total`。
- AC3：構造案例——先 `--dialog` 使段 `status=auto`；`nlp-fix fix` 改某章 NER/alias；再 `--dialog`；比對 `chapters/ch{N}.json` 的 `segment.meta.speaker` 前後 + `dialog_prefill` 事件。
- AC4：`git stash` 改前後各跑一次 `--extract`，比對 `chapter_analysis` 產出一致（或依現有 extract 測試）。
- AC5：`uv run ruff check` + `uv run pytest tests/`。

## Review 閘
- 實作完交 `trellis-check` 子代理審：spec 符合性、是否误改 extract/reduce、confirmed 段是否被覆寫、fallback 事件名是否與 translation 一致、舊 state 向後相容（`dialog_fingerprint` 缺失視為需跑）。

## 回滾點
- 單一函式改動；若回歸，還原 `_prefill_dialog` 即可。新增 `dialog_fingerprint` 欄位舊章無 → 不影響續跑。
