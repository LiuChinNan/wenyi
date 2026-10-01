# 術語審查狀態機與 UI 設計（終稿，已批准）

## 為什麼

使用者要「保存」「裁決衝突」「確認」三步各管各的，不准衝突一步跳確認。現行 Web fix 設 `keep=1`（`review_loop.py:180-182`）；resolve 清衝突又設 keep（`speech_web.py:839-852`）；研議提案即使 `upsert_result=conflict` 仍設 keep（`speech_web.py:1221-1223`、`tests/test_speech_web.py:1664-1710`）。`keep` 已批准收緊為確認標記。

## 狀態模型

不新增 `resolved` 持久化狀態：衝突以 `term_conflicts.resolved=0` 按 source 計數投影；詞條啟用／退役仍用原 `status`；確認以 `keep` 承載。

| 投影 | 條件 | 合法主動作 | 寫入後 |
|---|---|---|---|
| 待裁決 | 未退役且未決數 > 0 | 處理衝突 | 選定最終 target，關閉同 source 未決紀錄，`status=ok`，`keep` 保持 0 |
| 待確認 | 未決數 = 0 且 `keep=0` | 確認 | 只置 `keep=1` |
| 已確認 | 未決數 = 0 且 `keep=1` | 取消確認 | 只置 `keep=0` |
| 已退役 | `status=retired` | 無 | 只讀歷史 |

隱藏是呈現，守衛在服務端：確認端點檢查詞存在、未退役、未決 = 0、revision 一致，非法零寫入。`source_only` 空 target 沿現行可 `keep=1` 契約（`tests/test_glossary_review_loop.py:345-364`），UI 稱「詞條已確認」不稱「譯法已確認」。

研議新衝突：僅 `refine/apply` 結果為 conflict 才清原 `keep`；研究／備註／同譯不清。`retire_unreviewed` 跳過未決 > 0 的詞。存量 `keep=1 + open>0` 進實作前先唯讀盤點並正規化為待裁決（`keep=0`）。

## 介面

```text
頂部工具條
  搜尋 | 記錄狀態 | 審校進度 | 判定 | 排序
  定位草稿 | 重新整理 | 未保存 N | 撤銷全部 | 全部保存
  ── 選中：〈源詞〉 待裁決 2 筆／待確認／已確認 ──
     [處理衝突]／[確認]／[取消確認]     [退役…]

詳情：NLP Fix | 研議（研究、提交提案、衝突證據；不重複詞條狀態按鈕）
```

研議「確認應用」按實際回應標示「已記錄待裁決」或「已應用」，不與詞條確認混淆。動作成功刷新後才移動選中／焦點（現行 `TermReviewWorkbench.tsx:141-159` 在 API 前切選中，須改）。先更新 `.trellis/spec/frontend/term-review.a2ui.json` 再改 JSX，守 30dvh 與 iPad 768×1024。

## 對抗性檢查

單改按鈕位置不修寫入語義；單靠 `status` 會漏 `ok + 未決`；單刪 resolve 的 `set_keep` 會讓舊確認在裁決後復活。三者須同批交付，缺一即停。
