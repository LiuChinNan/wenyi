# PRD：glossary 術語噪音審查命令

## 為什麼

glossary.db 已達 1806 條，其中「固定表達」667、「動作」159——短語級條目對
翻譯對照價值低、卻主導術語表體積。需要一個可重複執行的審查入口，用 LLM
按審校 prompt 的嚴格協議辨識噪音術語並產出裁剪建議。

## 做什麼（參照 reviewer 的協議風格）

1. 新增 agent（如 `agents/glossary_reviewer.py`）：分批送術語表給 LLM，
   system/user prompt 參照 `reviewer_system/reviewer_user` 的結構
   （明確 JSON 協議 + complete 回尾），輸出逐條判定：
   `{"term_source": ..., "verdict": "keep|noise", "type": 建議類型, "reason": ...}`。
   判定維度：短語級/通用詞/與既有條目重複/類型標錯。
2. 新增 CLI 命令（如 `glossary-review`）：
   - 預設 dry-run：輸出報告（JSON 落到 state/<book>/ 下），不改庫。
   - `--apply`：把 noise 條目 `status` 標記為停用值（沿用 glossary 表
     既有 status 欄位語義；若無停用值則新增 `retired`），不物理刪除。
3. 分批大小復用 segment 批次配置；tier=fast。

## 不做什麼

- 不自動合併/改寫條目內容（只做 keep/noise 判定與類型建議）。
- 不做物理 DELETE。
- 不動注入側過濾邏輯（A/B 任務已覆蓋）；`all_terms` 是否排除 retired
  屬後續任務。

## 驗收

1. 單元測試：fake provider 下命令跑通，dry-run 產生報告檔且 glossary.db
   未變；`--apply` 後 noise 條目 status 變更。
2. 對真實 state 目錄手跑一次 dry-run，人工抽查判定合理性。
3. `uv run pytest tests/ -q -k "glossary"` 全綠；ruff 通過。
