# PRD：潤色輸出契約改帶索引對象 + 恢復路徑修正

## 為什麼做（Why）

實測案例（`state/全人類が…_All/polish_errors.jsonl`，2026-08-24）：25 段潤色批中，模型把輸入段
[1]+[2] 合併成一項輸出、後續全部前移，為滿足「恰好 25 項」在尾部補空串 `""`，
觸發 `empty_polished_item` 使整章中止。純數組契約下，合併/位移在結構上不可檢測——
只有「數量」可驗，「對齊」無法驗。

同時審查發現（ora-1 對抗性審查）：
- `MAX_RECOVERY_ROUNDS=2` 名實不符：`depth` 從未遞增，實際每節點只重投 1 次。
- 現行恢復路徑含「拆半拆半遞歸」，屬縮小上下文方向；主上明確拒絕縮批——
  潤色需要長上下文理解全文。

## 要改什麼（What）

1. **輸出契約**：三種模式（polish/expand/drill）統一改為帶索引對象數組：
   `{"polished":[{"i":0,"text":"…"},{"i":1,"text":"…"},…]}`。
2. **本地校驗強化**（`polisher.py:_rewrite_once`）：每項須為對象且 `i` 為整數、`text`
   為非空白字符串；索引集合必須恰為 `{0..n-1}`（缺/重皆拒）；通過後按 `i` 排序取
   `text` 返回。亂序自動重排，不需重投。
3. **恢復路徑簡化**：刪除拆半遞歸；`malformed_json / polished_mismatch /
   empty_polished_item` 走「整批糾偏重投」（保持完整上下文），最多真實 2 輪；
   仍失敗才上拋 abort。`invalid_polished_item` 維持硬拋。
4. **修 `MAX_RECOVERY_ROUNDS` 名實不符**：讓 depth 正確遞增，2 輪真正生效。
5. **prompts.py 六處模板**同步新 JSON 形狀說明。
6. 測試全面更新 + 新增：亂序重排、缺/重索引拒絕、非整數 i 拒絕、重投 2 轮上限、
   不再有拆半呼叫。

## 不做什麼（Not）

- 不縮小批次預算、不做任何形式的「小批化」（主上定案）。
- 不保留舊純字符串數組兼容分支（雙協議削弱契約）。
- 不加語義對齊審核（來源回顯/相似度比對）——合併偵造非空文本屬語義問題，
  無實證案例，空想錯誤不參與決策。
- 不動 translator/reviewer 等其他 agent 的契約。

## 驗收標準（Verify）

- `uv run pytest tests/test_polisher_modes.py -q` 全綠；全套 `uv run pytest -q` 無回歸。
- `uv run ruff check trans_novel/ tests/` 通過。
- 行為驗收（FakeClient 測試斷言）：
  - 模型亂序返回 `{i:1},{i:0}` → 自動重排為正確順序，0 次額外呼叫。
  - 缺一個索引或重複索引 → `PolisherError(reason="polished_mismatch")`。
  - `i` 非整數或 `text` 非字符串 → `invalid_polished_item`（硬拋，不重投）。
  - `text` 空白 → `empty_polished_item`，糾偏重投最多 2 次（呼叫數可斷言），仍失敗上拋。
  - 全流程中不存在任何「拆半」事件（`polish_chunk_split` 事件不再產生）。
