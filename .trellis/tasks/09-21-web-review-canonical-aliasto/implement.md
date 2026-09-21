# Implement: Web term review 支援 --canonical/--alias-to 變體

## 執行順序

1. 前端型別（`frontend/src/types.ts`）：`GlossaryFixRequest` / `GlossaryDirtyOp` / `NlpFixRow` 各加 `canonical?: boolean`。
2. Hook（`frontend/src/hooks/useGlossaryReview.ts`）：`addDirty` merge 鍵加 `"canonical"`；`saveAll` 送出加 `canonical: op.canonical`。
3. UI（`frontend/src/components/TermCard.tsx`）：alias_to 文字輸入 + canonical checkbox（`glossary-alias-to-*` / `glossary-canonical-*` testid），互斥（勾選清對方）；`App.tsx` 的 `selectedGlossaryFields` 與 `TermActionPanel`/`GrepScroller` 的 `editedFields` 型別同步加 `canonical?`。
4. Batch 行（`frontend/src/components/GrepScroller.tsx`）：`NlpFixRow` 組裝加 `canonical: editedFields.canonical`。
5. 後端（`trans_novel/speech_web.py`）：`_handle_glossary_fix` 加 `canonical=bool(payload.get("canonical"))`；batch 行加 `canonical=bool(row.get("canonical"))`。
6. 測試：後端 canonical 提升成功 + 並存 400；前端互斥 + payload 斷言。

## 驗證指令

- 後端：`uv run pytest tests/test_speech_web.py -k "glossary_fix or fix" -q`（按實際用例名調整），另跑 `tests/test_glossary_review_loop.py -q`。
- 前端：`npm test`（或 repo 既有 vitest 指令）跑 GlossaryGrid/TermCard 相關套件。
- lint：前端 `tsc`/eslint 既有檢查；後端 `uv run ruff check trans_novel/speech_web.py`。
- 手動抽樣：alias term（`ゼミ`）Web 勾提升 → 保存成功；並存 → 400 顯示。

## 審查閘

- `canonical` 缺省路徑行為不變（A5：列表 API、translator/assemble、adopt 皆不動）。
- 互斥在前後端各擋一次（前端 UX，後端契約）。
- 無 schema 變更、無 CSV 變更。

## 回滾點

- 每步可獨立 revert；step 5 前端未合併時後端透傳無影響（缺省 false）。
