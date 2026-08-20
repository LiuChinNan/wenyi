# FINAL 同步處理 orphan PROVISIONAL 術語

## Goal

書級 reduce（Phase 3）對 glossary 做 FINAL 重 seed 時，只覆寫 book_scope 內的
source。抽樣熱身（Phase 1）寫入、但逐章 cheap 分析未確認的 PROVISIONAL 條目
（orphan provisional）會永遠留在 `status='provisional'`。而翻譯期消費端
（`terms_in_text` → `terms_in` → `all_terms`）不過濾 status，導致這些未被書級
確認的抽樣草稿仍被當成有效譯名注入翻譯 prompt。

目標：**未經書級 reduce 確認的 PROVISIONAL 草稿不得進入翻譯消費**，但仍保留
在術語庫供 `glossary list` 檢視與人工 `resolve` 收斂。不新增 status、不刪除
資料、不影響 extractor/refiner 已確認（ok）術語。

## Requirements

- R1: 翻譯消費端（`terms_in` / `terms_in_text`）不注入 `status='provisional'`
  的術語；`ok` / `conflict` 維持現行為（conflict 保留現譯注入待裁決）。
- R2: `all_terms()` / `glossary list` 仍回傳全部術語（含 provisional），供人工
  review（不因過濾而隱藏 orphan）。
- R3: extractor / refiner 寫回的 `ok` 術語不受影響（它們走 `GlossaryTerm`
  預設 status=`ok`，非 provisional）。
- R4: 不改變 `book_understanding=False` 以外的既有語意；不新增 status 值域、
  不刪除任何 glossary 列、不改 sqlite schema。
- R5: 語意與 spec §7.1「抽樣輸出不再是最終書級 scope」一致（草稿非權威）。

## Acceptance Criteria

- [ ] `terms_in` 過濾 `provisional`：provisional 條目不命中注入；`ok` / `conflict`
      仍命中。
- [ ] `terms_in_text` 同語意（經 `terms_in`）。
- [ ] `all_terms()` 仍回傳 provisional（`glossary list` 可見）。
- [ ] extractor 抽取寫回的術語（status=ok）仍被注入。
- [ ] 既有測試全綠（`uv run pytest`）、`uv run ruff check .` 全綠。
- [ ] 新增測試：orphan provisional 不注入；ok/conflict 注入；all_terms 保留
      provisional。
