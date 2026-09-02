# Implement — nlp-util grep 顯示對應譯文

## Checklist
- [x] 1. 在 `cli.py` 新增 `_nlp_get_cached_translation(store, chapter, seg_idx, cache)` 幫手：讀 `store.load_chapter(ci)` 建 `index→target` 映射，快取於 `dict[int, dict[int,str]|None]`，缺檔/異常回 `None`
- [x] 2. 改 `_nlp_print_hit_segment` 簽名加 `translation: str | None = None`，在 `console.print(pos_line)` 後若 `translation` 非空加印 `Text(f"  → 譯文：{translation}")`，末尾 `console.print()` 保留
- [x] 3. 改 `nlp_util` 主循環：建 `translation_cache = {}`，每命中段 `ch_num = data.get("chapter")` + `seg_index = seg.get("index")` 查譯文，傳入 `_nlp_print_hit_segment`
- [x] 4. 單元測試：新測例 `test_grep_shows_translation_line`（寫 `chapters/ch0.json` 段 target 非空 → 顯示譯文行）+ `test_grep_untranslated_no_translation_line`（無章檔 → 跳過）
- [x] 5. 驗證：`uv run ruff check trans_novel/cli.py` + `uv run pytest tests/test_cli.py::TestNlpUtilCommand -q`

## Validation Commands
```bash
uv run ruff check trans_novel/cli.py
uv run pytest tests/test_cli.py::TestNlpUtilCommand -q
# 手動 smoke:
uv run trans-novel nlp-util <book>.epub --grep "大海渡"
uv run trans-novel nlp-util <book>.epub --pos NPR
```

## Review Gates
- 第一性原則：譯文行必須是 `Chapter.target` 全文，不截斷、不因長度丟棄 (見 llm-output-preservation)
- 對抗性：章檔缺失/segment 缺失/空字串 → 靜默跳過，不拋
- 空想錯誤不參與：不為「章在掃描中被改寫」等無實證併發案加鎖

## Rollback
- 回退單 commit：移除譯文分支與 cache 即回舊行為
