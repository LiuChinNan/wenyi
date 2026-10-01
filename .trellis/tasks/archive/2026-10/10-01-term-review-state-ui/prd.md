# 術語審查狀態機與操作 UI（實作）

## Goal

術語工作台拆出三個獨立動作：保存只存編輯、裁決只結束衝突、確認只改確認標記。`conflict → resolved → confirmed` 必須分步完成，不可一步跳過；UI 只顯示當前狀態合法的動作，狀態動作收斂到 top toolbar 選中詞分組。

## Background（已核驗事實）

- 現行列表以 `status=ok/conflict/retired`（服務端）與 `keep`（客戶端確認篩選）兩軸過濾，預設 ok + unconfirmed（`frontend/src/hooks/useGlossaryReview.ts:11-23`，`frontend/src/components/TermReviewWorkbench.tsx:53-55`）。
- 現行寫入耦合：fix 經 `fix_all` 保留既有 status 但設 `keep=1`（`trans_novel/glossary/review_loop.py:107-125,180-182`）；Web resolve 清衝突、置 `status=ok` 並設 `keep=1`（`trans_novel/speech_web.py:839-852`，`trans_novel/glossary/resolver.py:12-17`）；研議 `refine/apply` 即使 `upsert_result=conflict` 仍設 `keep=1`（`trans_novel/speech_web.py:1221-1223`，`tests/test_speech_web.py:1664-1710`）。
- `keep` 資料契約原為人工白名單（`trans_novel/glossary/store.py:274-278`）；本次經用戶批准收緊為確認標記（`keep=1` 即已確認），研議寫入新衝突時清零。
- P1 成功完成且無其他命令運行時，Web 說話人審校與術語普通保存不新增衝突；此階段唯一實證的 UI 新衝突路徑是研議「確認應用」異譯（`pipe_p1.sh:11-13`，`trans_novel/glossary/refiner.py:188-220`，`tests/test_speech_web.py:1664-1710`）。
- `status=ok` 不等於無未決衝突（`trans_novel/glossary/store.py:1136-1150`）；前端 term list 現無未決數（`frontend/src/types.ts:121-146`），須由後端提供。
- `retire_unreviewed` 目前停用全部 `keep=0` 條目（`trans_novel/glossary/review_loop.py:689-701`）；新語義下待裁決詞（`keep=0`）不可被誤退。

## Requirements

- R1（狀態機）：同一時刻只顯示合法動作。未退役且未決數 > 0 → 僅「處理衝突」；未決數 = 0 且 `keep=0` → 僅「確認」；未決數 = 0 且 `keep=1` → 僅「取消確認」；`status=retired` → 無裁決／確認。服務端同樣拒絕非法轉移（含從衝突直接確認）。
- R2（按鈕只改自己狀態）：保存只寫欄位（不清衝突、不改 keep）；裁決只選定最終 target、關閉同 source 未決紀錄、置 `status=ok`（不設 keep）；確認只置 `keep=1`；取消確認只置 `keep=0`。
- R3（研議新衝突清確認）：僅當 `refine/apply` 實際回寫結果為 conflict 才把原 `keep` 清 0；研究、備註、`note_only` 對齊、相同譯法不清。裁決後保持 `keep=0`，須另按確認。
- R4（退役安全）：`retire_unreviewed` 跳過仍有未決衝突的詞；待裁決詞不得被當成「不保留」停用。
- R5（未決數投影）：術語列表提供每詞未決衝突數；「可否確認」以後端未決數為準，不以 `status==ok` 推導。
- R6（top toolbar）：`TermToolPanel` 新增「選中詞」分組承載處理衝突／確認／取消確認／退役；NLP Fix、研議留在詳情區；狀態不合法藏按鈕，暫時不可操作（saving／stale／有草稿）禁用並說明原因；先更新 `.trellis/spec/frontend/term-review.a2ui.json` 再改 JSX，守 30dvh 與 iPad 佈局；成功刷新後才移動選中與焦點。
- R7（裁決粒度）：首版維持 source 級裁決（選定一個最終譯法並關閉該 source 全部未決提案），不做逐筆接受／拒絕。

## Acceptance Criteria

- [ ] AC1：有未決衝突的詞不可見「確認」，直接調確認 API 被拒絕且零寫入；裁決成功後 `keep` 仍為 0，未決歸零。
- [ ] AC2：保存已確認詞的欄位編輯不改 `keep` 與未決數；保存衝突詞不改未決數、不設確認。
- [ ] AC3：已有 `keep=1` 的詞經研議寫入新衝突後 `keep=0`；僅研究／備註／同譯不動 `keep`。
- [ ] AC4：`retire_unreviewed` 不停用待裁決詞；退役仍經二次確認並說明丟棄草稿。
- [ ] AC5：列表含未決數；`status=ok` 但未決 > 0 的詞仍只顯示「處理衝突」。
- [ ] AC6：top toolbar 選中詞分組具名可測，窄屏／iPad 下篩選、選中動作、保存均可見；成功後選中移到下一個可見項（僅一項則清空並播報），失敗不跳選。
- [ ] AC7：`uv run ruff check .`、`uv run pytest`、前端 `typecheck`／`vitest`／`build` 全綠。

## Out of Scope

- 逐筆衝突接受／拒絕 API 與 UI；新增獨立 confirmation 欄位與遷移；P1 提取管線改寫；背景衝突自動生成。

## Open Questions

- 無。`keep` 收緊為確認標記、研議新衝突清零、source 級裁決均已由用戶批准。
