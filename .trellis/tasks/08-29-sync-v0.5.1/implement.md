# Implement — sync feat-v0.4.1 onto upstream v0.5.1

## 量測證據（前置，已於規劃階段完成）
- 你的 209c 文件集 = 724；upstream 8ec8a58→v0.5.1 = 89；重疊 = 40（comm -12 結果）。
- 重疊清單（解衝突對象）：
  - style 層（優先保護使用者邏輯）：`trans_novel/agents/langprofile.py`, `trans_novel/agents/prompts.py`, `trans_novel/agents/review_fixer.py`, `trans_novel/agents/review_loop.py`, `trans_novel/agents/reviewer.py`, `trans_novel/agents/synopsis.py`, `trans_novel/glossary/store.py`
  - plumbing（機械解，保你的修改）：`trans_novel/cli.py`, `trans_novel/config.py`, `trans_novel/pipeline/orchestrator.py`, `trans_novel/pipeline/review_run.py`, `trans_novel/assemble/translator.py`, `trans_novel/llm/providers/deepseek.py`
  - tests/docs/lock：其餘 27 個（tests/*, docs/*, README, pyproject.toml, uv.lock, .gitignore, config.yaml）
- 你的 `nlp/`（refine/ledger）與 `agents/analyzer.py` **不在重疊** → 直接帶入，不需解。

## 執行步驟
1. **加本地 upstream remote + fetch tags**（可逆）：
   `git -C /Users/cnliu/project_cn/github.work.wenyi remote add upstream /Users/cnliu/project_cn/github.ai.translate.wenyi`
   `git -C /Users/cnliu/project_cn/github.work.wenyi fetch upstream --tags`
   驗證 `git rev-parse upstream/v0.5.1` 存在。
2. **建目標分支**：`git checkout -b my-v0.5.1 upstream/v0.5.1`
3. **merge**：`git merge feat-v0.4.1`（3-way，共同祖先 8ec8a58）。預期 40 文件衝突。
4. **解衝突**（優先序）：
   a. 先解 7 個 style 文件：以「保留使用者邏輯」為準；若 upstream 改了 API 簽章，調整你的 call site 以适配，不要刪你的功能。
   b. 解 plumbing 6 文件：保留你的功能修改，吸收 upstream 的結構/bugfix。
   c. 解 tests/docs/lock：通常取雙方（你的測試 + upstream 更新）；uv.lock 以 upstream 為基再補你的新增依賴。
5. **跑測試**：`uv run pytest -q`。紀錄失敗。
6. **修語意 breaking**：若 7 style 文件因 upstream 0.5 API 變更而執行/匯入失敗，讀 `git diff v0.4.3 v0.5.1 -- <file>` 定影響面後修。
7. **收尾**：`git add -A && git commit`（merge 已自帶 commit，僅確認 status 乾淨）。不 push。

## 驗收（對照 prd）
- `git status` 無未解衝突；`git merge-base my-v0.5.1 upstream/v0.5.1` == v0.5.1。
- `uv run pytest` 綠（或失敗已紀錄且非解衝突引入）。
- `feat-v0.4.1` 仍在、`git checkout feat-v0.4.1` 可回。

## 回滾
- 任何階段失敗：`git checkout feat-v0.4.1 && git branch -D my-v0.5.1`（原分支不受損）。
- 若已 commit 但想重來：`git checkout feat-v0.4.1 && git branch -D my-v0.5.1` 重建。

## 不做
- 不 rebase 209c、不用 `git diff | apply`、不動 `main`、不建永久 v0.4.3 分支、不 push。
