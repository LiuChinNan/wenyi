# Sync feat-v0.4.1 style work onto upstream v0.5.1

## Goal
把 `feat-v0.4.1` 的 209-commit 翻譯智能/風格層（agents/prompts/glossary/nlp）疊到最新 upstream `v0.5.1` 基線上，且不遺失、不被 upstream 改動覆蓋。產出單一乾淨分支 `my-v0.5.1`。

## Requirements
- 在 `github.work.wenyi` 倉庫操作；upstream 來源為本地 clone `/Users/cnliu/project_cn/github.ai.translate.wenyi`（origin = BigDawnGhost/wenyi）。
- 新建分支 `my-v0.5.1`，基點為 `upstream/v0.5.1`（tag v0.5.1，HEAD 43445f3 之後）。
- 將 `feat-v0.4.1` **merge** 進 `my-v0.5.1`（用 3-way merge，保留 209c 側邊歷史）。禁止 `git diff | apply`（丟歷史、易碎）、禁止 rebase 209c（不可逆、高衝突成本）。
- 只建 `my-v0.5.1` 一條分支；**不**留存永久 `v0.4.3` 分支（若需驗證 checkpoint，用完即刪）。
- 原始 `feat-v0.4.1` 分支保持不動（可隨時 `git checkout feat-v0.4.1` 回退）。
- 40 個重疊文件解衝突時，優先保護使用者邏輯；7 個 style 文件（見 implement.md）不得被 upstream 格式化/重排靜默覆蓋。

## Acceptance Criteria
- [ ] `my-v0.5.1` 存在，且 `git merge-base my-v0.5.1 upstream/v0.5.1` == v0.5.1；`feat-v0.4.1` 已合入（無未解衝突，`git status` 乾淨）。
- [ ] 7 個 style 文件經人工/語意檢查，使用者邏輯保留，無 upstream 覆蓋導致的行為回退。
- [ ] `uv run pytest` 通過（或失敗僅為 upstream 0.5 既有/已知問題，並已記錄；不得有因解衝突引入的靜默破壞）。
- [ ] `feat-v0.4.1` 分支、工作樹其他未相關檔案不受影響。

## Notes
- 量測證據（已完成）：你 209c 改 724 文件；upstream 8ec8a58→v0.5.1 改 89 文件；重疊 40（≈5.5%）。重疊中 24 個 upstream 在 0.4 尾巴與 0.5 bump 都改；7 個為 style 層核心。
- 真正風險是語意 breaking（upstream 0.5 改了 style 層依賴的 API 簽章），非文字衝突。解完必須跑測試。
