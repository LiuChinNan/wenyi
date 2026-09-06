# translator-rich-dedup implement

## Checklist（順序執行，一次一 lane）

- [ ] 1. `trans_novel/agents/char_index.py`：`chapter_character_index` 純函數 +
      `tests/test_char_index.py` 確定性單測（四信號各一例 + 併集 + 空回退 + `count≤3` 直通；
      prompt 模板禁新單測，確定性邏輯可測）。
- [ ] 2. `analyzer.style_brief(..., include_note=True)`：預設舊行為；既有測試全綠
      （byte-identical 守衛）。
- [ ] 3. `pipeline/translation.py::translate_chapter`：章級建索引 → 空回退書級 +
      `chapter_char_index_empty_fallback` 事件 → `count≤3` 直通書級 +
      `chapter_char_index_small_passthrough` 事件 → 章 style 重渲染（`include_note=False`）→
      `characters=idx` 傳批。
- [ ] 4. `agents/translator.py::_call_batch`：lock/rich 用 `idx ∩ translated_speakers`
      預過濾 list；新增批級 rich renderer（去 note，僅說話人）；style 參數直傳章字串。
- [ ] 5. 全量驗證：`uv run ruff check .` + `uv run pytest` 全綠。
- [ ] 6. Log 實證：同書重跑 `llm_request_logs.jsonl`，Translator avg_ctx（現 18108）下降；
      抽一 Translator req 斷言：索引外零注入、說話人 rich 完整、`｜note:` 僅一次、
      null/mixed 段無強規則。

## Validation commands

```bash
uv run ruff check .
uv run pytest tests/test_char_index.py tests/test_cli.py -q
uv run pytest -q
```

## Risky files / rollback points

- `trans_novel/pipeline/translation.py`（章調用）：回滾即還原 `characters`/`style` 直傳。
- `trans_novel/agents/translator.py`（批過濾）：回滾即刪除預過濾，照舊傳全量。
- `trans_novel/agents/analyzer.py`（可選參數）：回滾即刪參數。
- 無落盤/schema 變更；舊 state 可續跑。

## Review gates（before task.py start → implement lane）

- design.md 已定：translator-only、子集不過擴張、永不空回退。
- 本 implement.md 即執行契約；`implement.jsonl`/`check.jsonl` 已策展。
- 主上審完本三件後方可 `task.py start`，單 @fixer 一次落地（禁並行）。
