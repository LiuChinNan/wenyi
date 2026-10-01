# 術語狀態與 UI 審查：事實、反論、方向（2026-10-01）

## 第一性原則

核心問題不是「把衝突按鈕搬去哪」，而是：人是否能準確區分 **保存編輯**、**保留詞條供下游使用**、**裁決候選譯法**。三件事不同；UI 不得以 `status` 或 `keep` 假稱已完成另一件事。

## [KNOWN · HIGH] 現況／可重現路徑

| 動作 | 寫入效果 | 證據 |
|---|---|---|
| 從原狀 `(ok, keep=1)` 收到不同自動譯法 | `status=conflict`、未決衝突新增、`keep` 不變 | `trans_novel/glossary/store.py:917-924` |
| 編輯 + 全部保存 | `fix_all` 保留原 `status`、`set_keep(True)`，不裁決衝突；**先前「保存會把 conflict 改 ok」說法錯誤** | `trans_novel/glossary/review_loop.py:107-125,180-182`; `frontend/src/hooks/useGlossaryReview.ts:147-185` |
| 研議提案確認，即使回傳 `upsert_result=conflict` | 衝突表留下提案且原譯不變，同時 `keep=True` | `trans_novel/speech_web.py:1221-1223`; `tests/test_speech_web.py:1664-1710` |
| Web「采納此詞」 | 最終譯法、`status=ok`、該 source 衝突全 `resolved=1`、`keep=True` | `trans_novel/speech_web.py:839-852`; `trans_novel/glossary/resolver.py:12-17` |
| merge_absorb 記錄不同譯法 | 可能留 `status=ok,keep=1` 且存在未決衝突 | `trans_novel/glossary/store.py:1136-1150`; oracle 記憶體 SQLite 實測 `('ok',1,1)`；須於實作前將復現寫進測試 |
| mark_all_nonreviewed / retire_unreviewed | 前者 `keep=0`，後者停用餘下未保留詞；不按未決衝突決策 | `trans_novel/glossary/store.py:1052-1068`; `trans_novel/glossary/review_loop.py:689-701` |

`keep` 的資料契約是人工白名單，不是「目前譯法已確認」：`trans_novel/glossary/store.py:274-278`。工具條卻寫「確認／待審／已確認」：`frontend/src/components/TermToolPanel.tsx:86-97`。預設 `ok + unconfirmed`：`frontend/src/hooks/useGlossaryReview.ts:18-23`；而 `TermReviewWorkbench.tsx:53-55` 只按 keep 篩「確認」。採納按鈕僅按 `status!==ok` 換成「采納此詞／已采納」：`frontend/src/components/TermActionPanel.tsx:44-66`；所以既不能以 `ok` 表示無未決，也不能以 `keep` 表示譯法已確認。

原設計確定「fix 與 resolve 解耦」，Web resolve 一次性裁決 source 及 set_keep：`.trellis/tasks/09-20-glossary-resolve-btn/design.md:5-18`。不能未經產品決策將它偷改為獨立「設 keep」端點。

已由 @oracle 跑過 5 項定向 pytest，5 passed，未跑全套。命令：

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m pytest -q -p no:cacheprovider tests/test_glossary.py::TestGlossary::test_conflict_keeps_current_until_resolved tests/test_glossary_review_loop.py::TestMarkAllNonreviewed::test_mark_all_nonreviewed tests/test_glossary_review_loop.py::TestFixAll::test_fix_all_existing_keeps_target tests/test_speech_web.py::TestGlossaryWriteEndpoints::test_resolve_marks_term_ok_and_conflicts_resolved tests/test_speech_web.py::TestGlossaryRefineEndpoints::test_apply_with_confirm_lands_and_keep
```

## [INFERRED] Geju：打開框架

**假設**：不要把 `status` 當所有工作流 SSOT，也不要把 `keep` 更名就宣稱「譯法已確認」。模型展示三個正交事實：詞條生命周期／現有譯法、人工保留 `keep`、待決提案數。前端「待處理」是派生視圖，不另添持久化 `review_state`。殺掉「保存即確認」的耦合和「已采納」含混文案。對抗：如果產品真要「某版譯法已確認」，就需另定明確確認對象／失效規則，不能偷用 keep；既有人工白名單與退役流程不應未經授權變義。

## [INFERRED] Goudi：可驗證首刀

先決定 keep 的產品語意；若保持現有白名單：保存只儲存欄位、不改 keep／衝突；裁決仍沿用 source 級 resolve；研議提案被記為衝突時不可宣稱已落定。先用現有真實路徑建最小定向回歸，再更名 UI 標籤；不做逐筆裁決、新 status 欄位或大改資料遷移。失敗訊號：更名後使用者仍分不清已保留和已裁決，或行動後仍可見 `status=ok` 卻有未決提案被誤標「已解決」；則先停 UI 搬動，補明確待決計數與資料投影。

## UI / A2UI 審查

Top 工具條現有搜尋、狀態／保留／判定篩選、排序、定位、撤銷、保存：`frontend/src/components/TermToolPanel.tsx:56-168`；目前採納在 sticky 行動區，退役在網格行：`TermActionPanel.tsx:54-66`, `EditableTermGrid.tsx:151-156`。@designer 建議：頂欄保留全局搜尋／篩選與草稿保存，新增「當前選中詞」獨立分組，僅將詞條級狀態動作移入該組；NLP Fix、研議與衝突細節留原處。顯示「人工保留」和「待裁決 N 筆」分開；動作名稱依最終 API 語義：**原 Web resolve 應稱「裁決並保留」，絕不可直接改稱「標記保留」而繼續調用 resolve**。狀態選項對人顯示「正常／衝突／已退役」，儲存英文值不變。頂欄可換行／捲動，維持 `.trellis/spec/frontend/term-review.a2ui.json:1` 所定 `TermToolPanel maxBlockSize=30dvh`；動佈局先更新 A2UI SSOT。未選／stale／saving 時禁止當前詞動作；操作後選中詞若已離開篩選集，明示移動或清空並維持焦點。

對抗點：[INFERRED · MED] `frontend/src/hooks/useGlossaryReview.ts:102-113` 的 adopt 只提交草稿 target 卻清掉同詞所有 dirty 字段；須以「同詞改譯法+類型後採納」最小 UI 測試確認，**未實測，不作既成故障**。@designer 提議 role=toolbar 的 a11y 改動須與實際鍵盤模型驗證，不能只加 role。

## 產品待決（唯一阻塞）

**2026-10-01 新決策**：用戶指定各狀態按鈕只改相關狀態；僅顯示合法動作；`conflict → resolved → confirmed` 不得一步跳過。下方舊「落地首刀」為此決策以前的假說，不能直接執行：當前 Web resolve + `set_keep(True)` 與 fix/refine + `set_keep(True)` 必須分離，且若原有 keep=1 的詞再產生衝突，僅移除 resolve 中的 set_keep 仍會於裁決後自動恢復確認。@oracle 記憶體 SQLite 已重現 `conflict,keep=1,open=1 → resolve → ok,keep=1,open=0`。既有 CLI `glossary-keep`、`fix_all` 與 `retire_unreviewed` 也需核對；不只改 Web。此為**實測路徑**，非空想。

**新版格局假說**：現有 `keep` 是白名單，若產品需要字面上的「目前譯法已確認」，可將它與確認分開成兩個獨立事實；代價是新欄位與遷移。**落地替代**：重用 keep 當確認，當新衝突出現自動撤銷 keep；代價是改既有白名單語義、必須修退役流程避免待裁決詞被停用。二者不能同時保持既有 keep 永久白名單且要求裁決後無人按確認仍保持未確認。

@designer 設計檢查：現有列表 `GlossaryTermRow` 缺 `open_conflict_count`（`frontend/src/types.ts:121-146`），不能以 `status=ok` 顯示「無待決」，需 API 提供可靠未決數。頂欄分為全局篩選／保存與「當前選中詞」單列：未決→「處理衝突」，清未決→「確認」，確認後→「取消確認」（是否需要及命名待產品決策）；退役是次要危險操作，NLP Fix／研議仍在詳情區。狀態不合法時藏按鈕；暫時不可操作（stale、saving、有草稿）時禁用並說明原因。先更新 `.trellis/spec/frontend/term-review.a2ui.json:1` 才搬控制項，並守 30dvh 高度。

**唯一阻塞問題**：發生新衝突／修改已確認的譯法時，能否把現有 `keep` 自動撤銷、改為確認 SSOT（A），還是 `keep` 必須維持獨立白名單，新增明確譯法確認狀態（B）？須由用戶定義產品語義；實作前不得自行取捨。

## 2026-10-01：P1 結束後 UI 時序複核（修正假設）

- [KNOWN · HIGH] `pipe_p1.sh:11-13` 依序 prepare → understand → translate，沒有 Web 或常駐 extractor；`pipe_p2.sh` 需另行執行。腳本沒有 `set -e`，故「腳本結束」不等於每步成功（需輸出／manifest 驗證）。Web 啟動沒有自動 glossary extractor：`trans_novel/cli.py:1415-1453,1472-1478`、`trans_novel/speech_web.py:1292-1323`。
- [KNOWN · HIGH] Web 說話人改動只寫章節 `meta`，不產生術語衝突（`speech_web.py:385-468`）；術語編輯保存走 `manual=True` 不產生新衝突（`speech_web.py:775-789`、`review_loop.py:180-182`、`store.py:834-857`）。NLP 選集亦走 fix；單靠正常審校，先前「新衝突可能反覆出現」**不是實證**。
- [KNOWN · HIGH] 唯一實證的 **UI 可達新衝突路徑**：研議「確認應用」→ `Refiner.apply` → 非 manual `upsert_term`；若既有 source 的提案 target 與現有 target 不同，新增 `term_conflicts`、保留原譯，現時同時 `keep=True`（`frontend/src/components/RefineChat.tsx:120-132,213-237`、`trans_novel/glossary/refiner.py:188-220`、`speech_web.py:1221-1223`、`tests/test_speech_web.py:1664-1710`）。研究提案本身零寫；「只寫備註／別名」對齊既有 target（`speech_web.py:1205-1211`）。
- [COMPUTED · HIGH] @oracle 定向重跑 refine-research、refine-apply、fix、resolve 共 `4 passed in 2.23s`；此為 API 路徑實測，不是僅推想的並發管線。指令：`PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m pytest -q -p no:cacheprovider tests/test_speech_web.py::TestGlossaryRefineEndpoints::test_apply_with_confirm_lands_and_keep tests/test_speech_web.py::TestGlossaryRefineEndpoints::test_research_zero_write tests/test_speech_web.py::TestGlossaryWriteEndpoints::test_fix_lands_in_db_and_keep tests/test_speech_web.py::TestGlossaryWriteEndpoints::test_resolve_marks_term_ok_and_conflicts_resolved`。
- [INFERRED · HIGH] **撤回**前段「全面修改自動抽取／merge／retire 以防 P1 後審校發生新衝突」作首刀；此時序無依據。先針對已實證的 refine/apply 衝突路徑裁定舊確認如何失效，並拆 fix／resolve／refine 的確認副作用。若先前 `keep=1` 的詞經 refine 生成新提案，裁決後 `keep` 自動重現才是當前 UI 需決定的具體問題。
