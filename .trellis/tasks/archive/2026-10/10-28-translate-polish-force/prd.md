# PRD：translate --polish-force 全書重潤

## Why

潤色是段級解耦模型：`translate` 譯完後 `repolish_unpolished_chapters`（`translation.py:317/868`）只補跑 `polished=False` 段，全潤色書重跑 0 次 LLM。缺「全書重潤」出口：改動 glossary 注入（10-28-glossary-binding-tier 兩段渲染）或潤色 prompt 後，已潤色段無法整批重潤。既有 `polish --chapter N --full` 只覆蓋單章。主上已裁定語義：**落盤清零＋全書重潤**（非僅記憶體忽略旗標）。

## What

- **R1**：`translate` 新增 `--polish-force`（預設 False）。生效條件＝有效 polish 為真（`--polish` 或 `pipeline.polish`）；polish 關閉時給 `--polish-force` → fail fast 用法錯誤。
- **R2**：生效時在潤色前把所有在范围内的 `chapters/ch*.json` **段級 `polished` 設為 False 並原子落盤**（僅改旗標；`target`/`source`/拓撲/manifest 完成態一律不動；零 LLM）。落盤後既有 repolish/chapter polish pass 自然全書重潤。
- **R3**：範圍跟隨 run scope：全書 run 清全書；`--chapter N` 只清該章。
- **R4**：生效且**有變更**時記事件日誌（`polish_force_reset`，含章數/段數/only_chapter）；
  全書已 `False` 的重跑＝冪等 no-op，不寫盤不記事件（2026-10-28 主觀測定案：0 變更不污染 log）。
- **R5**：冪等与安全：重潤成功後旗標回流 True（既有行為）；中斷後續跑（不帶旗標）只補跑殘留 False 段；`polishes/` before 快照仍是回滚源（清零不動 target，快照語義不變）。

## 不做

- 不動 manifest 章完成態、不重翻、不重跑術語抽取以外的階段。
- 不加 config 持久欄位（一次性 run 行為，非 pipeline 設定）。
- 不動 `polish --full` 既有語義。

## Acceptance

- **A1**：單測（確定性）：reset 函數把含 target 段 `polished→False`、target/source/index 逐字不動、經 `save_chapter` 原子寫；空 target 段不受影響。
- **A2**：CLI 測試：`--polish-force` 未開 polish → 非零退出＋明確訊息；`--polish --polish-force` → 事件日誌含 `polish_force_reset`。
- **A3**：既有 repolish/chapter polish pass 測試全綠（不改其選擇邏輯）。
- **A4**：端到端手測（一本書、可 fake/cheap）：全潤色書 `--polish --polish-force` 重潤全章（log 顯示 segment_count=全段數）；二次不带旗標重跑 0 次潤色 LLM。
- **A5**：全套 `uv run pytest -q` 綠＋ruff clean。

## Constraints

- ORCHESTRATION：串行派單 agent；prompt 不動（無 prompt 測試議題）。
- 最小修改：旗標傳導走既有 override 模式，不重構 translate 簽名。
- Git：完成後 commit msg 寫 `./git_commit_msg`，待批准才 commit。
