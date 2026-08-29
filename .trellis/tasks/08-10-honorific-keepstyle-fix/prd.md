# 修復 honorific keep_style 敬稱壓平問題

> **契約前產物標記（2026-08-16 補）**：本檔建立於 2026-08-10，早於高熵寫作契約
> （master-quotes.md §15，2026-08-13 立）——**不含主上 verbatim 原話**。原話未收錄
> master-quotes（grep 0 matches）與 HANDOFF 系列；trellis mem 尚無法索引 OpenCode
> session log（provider adapter pending）——**不得偽造 verbatim**。內容以現有實錘
> （research/honorific-chain.md、HANDOFF_0810_1928.md、HANDOFF_0811_0133.md）為準；
> 待本 task 進入實作時依契約補齊決策軌跡。

## Goal

讓 `honorific.strategy: keep_style` 在整條管線真實生效：源文有敬稱（さん/くん/ちゃん/先生/先輩/様/女史 等）時，譯文必須保留對應敬稱，不再被壓平成平稱。修復範圍為 prompt 策略文字 + 敬稱指引注入覆蓋率，不動 glossary schema、不遷移既有 state。

## Background（證據摘要）

- `langprofile.honorific_rule("keep_style")` 目前文字過弱（langprofile.py:33-36）：僅舉「先輩→前辈、ちゃん→小X」，其中「ちゃん→小X」本身就是壓平範例；無「不得省略さん/ちゃん」的明確禁令。
- 敬稱指引 `$lang_guidance` 只注入 2 個環節：翻譯（translator.py:38）與修訂（review_fixer.py:215）。REVIEWER_SYSTEM / REVIEW_ARBITER_SYSTEM / POLISHER 系列 prompt（prompts.py）完全沒有敬稱條目 → 審校/仲裁/潤色以「已壓平的現況」為基準，無法糾正壓平。
- 全書測量（state/全人類…_下/）：908 段源文含敬稱後綴，僅 53% 譯文保留敬稱痕跡；純敬稱稱呼（柊木さん、静音さん 等）大量壓成平稱。
- glossary.db 已存在壓平凍結條目（如 `柊木さん→柊木`、`莉々子ちゃん→莉々子`），extractor 會快照「本批實際譯文」並凍結。本任務**不清理**既有凍結條目；若驗證證明壓平主因是 glossary 強制而非 prompt，列為 follow-up。

## Requirements

1. 強化 `keep_style` 規則文字：明確各類敬稱的保留原則與禁止壓平規則。
2. 將敬稱指引（`$lang_guidance` / 對應文字）注入審校（REVIEWER_SYSTEM）、仲裁（REVIEW_ARBITER_SYSTEM）、潤色（POLISHER）系列 prompt，使敬稱策略貫穿全管線。
3. 保持 `normalize` / `drop` 策略行為不變（若有區分，勿誤傷）。
4. 最小修改原則：不改 glossary schema、不遷移既有 state、不重寫 extractor、不做無關重構。

## Acceptance Criteria

- [ ] `langprofile.honorific_rule("keep_style")` 文字包含對さん/くん/ちゃん/先生/先輩/様/女史 的明確保留原則，並禁止「源文有敬稱卻譯為平稱」。
- [ ] REVIEWER_SYSTEM / REVIEW_ARBITER_SYSTEM / POLISHER 系列 prompt 均含敬稱指引（可觀察的 prompt 內容變更）。
- [ ] 驗證：對樣本章（ch2 或 ch3）重跑 review 後，源文含さん/くん/ちゃん 的 segment 譯文敬稱保留率 ≥ 90%（現況 53%）。
- [ ] 驗證：純敬稱稱呼（源文僅為「名字+敬稱」的稱呼短語）不得被壓平。
- [ ] `normalize` / `drop` 策略的提示文字未變差（回歸檢查）。

## Constraints

- 不動 glossary.db schema 與既有資料。
- 不遷移/不重寫既有 state 目錄。
- 不重寫 extractor 的「快照實際譯文」行為。
- 全域最小化修改原則：只改與本任務驗收相關的檔案。

## Notes / Out of Scope

- glossary 既有壓平凍結條目（`柊木さん→柊木` 等）的清理 → follow-up（視驗證結果）。
- extractor 快照機制的改造 → follow-up。
- config.yaml `source` 值與該書 `source_lang` 不一致的問題 → 由 design.md 判定是否本任務處理。
