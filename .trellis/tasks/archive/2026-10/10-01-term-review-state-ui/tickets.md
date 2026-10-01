# 實作工單（tracer-bullet vertical slices）

## T1：後端狀態分離＋回歸測試（可立即開始）

**Blocked by:** 無。

**交付：** `fix` 只寫欄位（不設 keep、不動未決）；`resolve` 只關衝突＋置 `status=ok`（不設 keep）；`refine/apply` 結果為 conflict 才清原 `keep`，其餘不清；`retire_unreviewed` 跳過未決 > 0。

**驗收：** AC1–AC4；`tests/test_speech_web.py`＋`tests/test_glossary_review_loop.py` 全綠；TDD 先 RED 後 GREEN。

## T2：未決數投影＋確認端點守衛

**Blocked by:** T1（語義須先凍結）。

**交付：** 術語列表帶每詞 `open_conflict_count`；新增確認／取消確認寫入（僅置／清 `keep`），守衛：詞存在、未退役、未決 = 0、revision 一致，非法零寫入。

**驗收：** AC5；`ok+open>0` 不可確認（含 API 直接調用）。

## T3：Top toolbar 選中詞動作＋A2UI＋前端測試

**Blocked by:** T2（需未決數資料）。

**交付：** 先更新 `.trellis/spec/frontend/term-review.a2ui.json` 再改 JSX；`TermToolPanel` 選中詞分組（處理衝突／確認／取消確認／退役），NLP／研議留詳情區；研議衝突提示文案；成功後選中／焦點移動。

**驗收：** AC6–AC7；`GlossaryGrid.test.tsx` 擴充；`typecheck`／`vitest`／`build` 全綠。
