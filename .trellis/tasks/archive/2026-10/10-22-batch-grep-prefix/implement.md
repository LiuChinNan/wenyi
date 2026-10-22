# Implement：執行清單

驗證命令（每步收尾跑）：

```bash
uv run ruff check trans_novel tests
uv run pytest tests/test_translator.py tests/test_translate_pragmatic.py tests/test_glossary.py -q
```

Order（串行，單 commit 收束）：

## 1. 純函數：過濾 helpers（R1/R2 基座）

- [ ] `agents/translator.py` 新增 `Translator._filter_batch_terms(glossary_terms, sources)`：`GlossaryStore.terms_in(terms, "\n".join(sources))` 轉調（薄封裝留測試點）。
- [ ] `pipeline/translation.py` 章首組裝處新增 `chapter_characters` 計算：`char_keys(c, include_target=False)` 任一鍵 NFKC 命中章文本即入選（cost 一次性/章）；`_call_batch` 內既有批級 speaker 篩除 rich 的区段移除，lock 逐段 speaker/status 邏輯不動。
- [ ] 測試（確定性邏輯）：`tests/test_translator_prefix_filter.py`——
  - 術語：source 命中 / alias 命中 / 未命中三態；provisional 跳過；同批兩次 byte 相同。
  - 角色：章級提及入 rich（source/alias 兩態 + 未命中不出現；**不含 target**）；本章零提及 → rich/lock 空串；同章不同批 → rich byte 相同；speakers/statuses 逐段鎖不變（既有 case 照跑）。

## 2. 接線 `_call_batch`（R1/R2/R3）

- [ ] `_call_batch` 開頭：`glossary_terms = self._filter_batch_terms(glossary_terms, sources)`；`characters` 直收上游章級集合（移除批級 speaker 篩除 rich 的分支；characters 為 None 時短路不變）。
- [ ] `_translate_one` 不另改碼——n=1 自動繼承（R3）；測試斷言其 user prompt 含該段命中術語且不含未命中條（fake provider 收 messages 檢查，屬行為斷言非 prompt 模板測試）。
- [ ] 既有 prompt byte 斷言若有失守：逐條列失守原因＋修正途徑（只縮未命中行），嚴禁刪斷言。

## 3. 重試拆半（R4）

- [ ] `translate_batch` attempt 迴圈：attempt==3（`align_retry_limit>=2` 情境）時，把 `translated_sources` 按中點拆兩半，各呼 `_call_batch` 一次；成功半 zip 回填 `targets` 原下標。
- [ ] `align_retry_limit<=1` 完全走現狀路徑（測試覆蓋此分支不進拆半）。
- [ ] 測試：fake provider 前兩回全批錯、第三回半批成 —— 斷言回填正確下標＋未成功半進逐段兜底。

## 4. 對齊失敗事件（R5）

- [ ] `translate_batch` 增參 `on_align_fallback: Callable[[dict], None] | None = None`；進逐段兜底前呼一次，payload `{chapter?, start_index, count, attempts, reason}`（chapter 由呼叫端閉包塞，translate_batch 不自知 chapter）。
- [ ] `pipeline/translation.py:1135、:1180` 呼叫端注入閉包 → `store.log_event("batch_align_fallback", chapter=ci, **payload)`。
- [ ] 測試：回調恰一筆、欄位齊、None 時不炸。

## 5. 收束

- [ ] 全套回歸：`uv run pytest -q`（主 session 重收斂跑一次）＋ `uv run ruff check trans_novel tests`。
- [ ] 實測回放（驗收 7）：`./pipe_p1.sh` 接跑 1 章，落 log 比對數據，貼回任務報告；n=1 兜底筆數 + user prompt 量級前後對照。
- [ ] Phase 3 spec 更新候選：`logging-guidelines.md`（batch_align_fallback 事件樣式）、`prompts-conventions.md`（批級 grep 口徑與 T09 相容性備註）。

回滾點：每步可獨立 revert（step 1-2 一體、step 3、step 4 各自可退）；最終單 commit，全案 revert 無殘留。
