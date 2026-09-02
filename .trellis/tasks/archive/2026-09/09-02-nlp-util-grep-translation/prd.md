# nlp-util grep 顯示對應譯文

## Goal
`nlp-util --grep/--pos` 命中段除 tok/pos 外，若該段已翻譯則加顯示譯文，便於肉眼核對日文詞與繁中譯法一致性。未翻譯段不顯示（跳過），不增加額外 flag，不改原對齊顯示。

## Requirements
- R1: `--grep` / `--pos` 命中段，若對應 `state/<book>/chapters/ch{N}.json` 內 `segments[seg_index].target` 非空，則在 tok 行 + pos 行下方加一行 `→ 譯文：{target}`（全文段輸出，非窗口截斷）。
- R2: 未翻譯（章檔缺失 / segment 缺失 / target 為空/空白）→ 跳過不印譯文行，不報錯。
- R3: 僅針對命中段觸發；`--grep` 與 `--pos` 共用同一邏輯；未命中不印。
- R4: 不改變現有 EAW 對齊、命中高亮、--before/--after、--skip-reviewed 行為。
- R5: 只讀操作，不寫檔；章讀取失敗不影響其他命中段。
- R6: 效能：同章命中多段時快取章檔，避免逐段重讀。

## Acceptance Criteria
- [ ] `uv run trans-novel nlp-util <book> --grep "大海渡"` 命中已翻譯段時，輸出含 `→ 譯文：` 行且內容等於該段 `target`
- [ ] 未翻譯段命中時無 `→ 譯文：` 行，整體仍正常顯示 tok/pos
- [ ] `--pos NPR` 同樣加譯文行
- [ ] 現有 `tests/test_cli.py::TestNlpUtilCommand` 全綠；新增/改 helper 覆蓋譯文分支
- [ ] `uv run ruff check trans_novel/cli.py` 全綠

## Notes
- 資料契約：`RunStore.load_chapter(ci)` → `Chapter.segments[index].target`；NLP sidecar `seg.index` == Chapter `seg.index`
- 章檔缺失為常態（未翻譯），屬靜默跳過，不視為錯誤
