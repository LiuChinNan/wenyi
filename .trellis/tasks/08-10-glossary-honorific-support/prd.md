# glossary.db 敬稱支援：schema 增強與操作強化

> **契約前產物標記（2026-08-16 補）**：本檔建立於 2026-08-10，早於高熵寫作契約
> （master-quotes.md §15，2026-08-13 立）——**不含主上 verbatim 原話**。原話未收錄
> master-quotes（grep 0 matches）與 HANDOFF 系列；trellis mem 尚無法索引 OpenCode
> session log（provider adapter pending）——**不得偽造 verbatim**。內容以現有實錘
> （research/honorific-chain.md、HANDOFF_0810_1928.md、HANDOFF_0811_0133.md）為準；
> 待本 task 進入實作時依契約補齊決策軌跡。

## Goal

讓 glossary.db 正確支援敬稱/稱呼語域，不再凍結壓平（如 `柊木さん→柊木`、`静音さん→静音`、`莉々子ちゃん→莉々子`），使 `keep_style` 策略在翻譯管線下游真實生效。範圍：glossary 層（schema + extractor + ops），不含 prompt 策略文字（屬 08-10-honorific-keepstyle-fix）。

## Scope（用戶已定案：選項 C 合一最小版）

1. **schema 增強**：glossary 表加敬稱策略欄位；`敬称` 型別正式啟用（extractor 型別清單補上）；既有 db 遷移。
2. **凍結機制修正**：extractor 對 称谓/敬称 型別產出保留敬稱的 target（依 honorific 策略），不再無腦快照壓平譯文。
3. **既有髒資料清理**：批量 ops 工具（掃描壓平條目 → dry-run → 批量修復/清理）。

## Background（已確認事實）

- glossary 表 schema（store.py:61-74）：`source, target, reading, type, gender, aliases, first_chapter, note, status, updated_at` — **無敬稱/語域策略欄位**。
- `TYPE_HONORIFIC="敬称"`（store.py:26）已定義且列入 `_SOURCE_ONLY_TYPES`（:30），但 extractor 型別清單（prompts.py:401：人物/地名/组织/术语/招式/称谓/口癖/固定表达）**不含敬称** → 模型永不產出該型別。
- extractor prompt（prompts.py:401）：`target` = 「本批译文中**实际采用**的译文」→ 快照 translator 當下產出（含壓平），upsert 凍結 → `term_guidance` 逼全書沿用。
- 實際資料（全人類…_下/glossary.db）：`柊木さん→柊木`、`静音さん→静音`、`莉々子ちゃん→莉々子` 等壓平凍結條目；但同表又有 `秀一くん→秀一君`、`璃憂さん→璃忧小姐`（保留）→ 壓平不一致，隨 translator 當下心情。
- CLI ops 現況（cli.py）：`glossary list`（:707）、`glossary conflicts`（:734）、`glossary resolve`（:762，單條人工裁定）。**無批量清理、無 schema 版本/遷移機制**。
- 依賴：本任務為 08-10-honorific-keepstyle-fix 的 follow-up；prompt 修復先驗證，glossary 層修復在此任務完成。

## Requirements

1. glossary 表新增敬稱策略欄位（設計待定案），預設繼承 config.honorific.strategy。
2. `敬称` 型別加入 extractor 型別清單；称谓/敬称 型別產出時依策略保留敬稱於 target。
3. 既有 db 自動遷移（ALTER TABLE 補欄位，不丟資料）。
4. 批量清理 ops：掃描「source 含敬稱後綴但 target 已壓平」條目 → dry-run 預覽 → 批量修復（依策略生成保留敬稱的 target）或標記待人工。
5. 最小修改：不動翻譯/審校管線本體、不動 config.yaml。

## Acceptance Criteria

- [ ] glossary 表含新策略欄位，既有 db 遷移後資料完整（條目數不變）
- [ ] extractor 型別清單含「敬称」；prompt 依策略要求称谓/敬称 target 保留敬稱
- [ ] 批量清理工具可列出一本書的壓平條目（dry-run 正確）
- [ ] 修復後該書 glossary 中 `柊木さん`、`静音さん`、`莉々子ちゃん` 等 target 含對應敬稱（如 小姐/女士/君）
- [ ] lint / 既有測試通過

## Out of Scope

- prompt 策略文字（08-10-honorific-keepstyle-fix）
- config.yaml（屬另一本書）
- 翻譯/審校管線本體邏輯
- 敬稱拆獨立表（過重，若 schema 欄位方案不足再議）

## Open Questions

1. ~~範圍~~ → 已定：C 合一最小版
2. 敬稱目標模型：稱謂條目保留敬稱 target + 策略欄位（設計方向，implement 前定案）
3. 既有壓平條目：自動修復 vs 標記待人工？（本輪問）
