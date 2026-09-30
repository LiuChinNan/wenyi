# 執行計畫（已獲使用者同意並執行）

## 為何／改什麼／不做什麼

目標是避免固定 target 字串壓過小說場景語義，並防止審校重新鎖死合理改寫。只改 `trans_novel/agents/prompts.py` 的相關指令、必要的既有測試斷言；不改 glossary SSOT、輸入輸出資料格式或已譯文本。現有 dirty `config.yaml` 等其他路徑不納入此任務。

## 順序與檢查點

1. 讀 `implement.jsonl`、PRD、設計與本任務研究，核對 `prompts.py` 全部 glossary 硬約束及既有 regression。先保留 `git diff`／dirty 清單，避免覆蓋他人變更。
2. 一個 `trellis-implement` 寫入 lane：最小修改 prompt 語句，統一 canonical identity 與語境化用詞／敬稱的判準；保留 style guide、title、review/fixer 的格式與保守約束，不新增模板變數或輸出 schema。必要時在既有測試檔更新字面斷言（不建立 prompt 專用新檔）。
3. 完成 lane 後一個 `trellis-check` 獨立審查並修正實際發現的問題；先確認各階段沒有互相矛盾的「逐字照讀」句與無來源的增補允許。
4. 驗證：`uv run ruff check .` → 無 lint 錯誤；`uv run pytest tests/test_glossary.py tests/test_style_vote.py tests/test_review_polish.py tests/test_review_agent.py` → 全綠；`uv run pytest` → 全綠。若既有環境或無關 dirty 引致失敗，記錄原始輸出與受影響範圍，不誇稱全綠。
5. Phase 3.3 檢查是否需將新契約記入 `.trellis/spec/backend/prompts-conventions.md`；先查重，不重複維護 SSOT。

## 回退點

只可回退本次在 `prompts.py` 與既有測試所做之編輯；不得以 `git restore/reset/checkout --` 清理整個工作樹。需要破壞性回復時按 AGENTS.md 先備份並徵得同意。
