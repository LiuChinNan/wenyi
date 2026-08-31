# Unify Runtime vs Orchestrator dual-path (Direction B structural debt)

## Goal
刪除 `Orchestrator` 內 ~3,860 行 legacy domain implementation，讓 `PipelineRuntime` 成為唯一 Agent 持有者與唯一執行路徑（services only）。這是 Direction B（把 user style 層移植到 v0.5.1 架構）的結構性後果清理。

## Requirements
- 完整上下文（根因證據 file:line、構造案例重現、重構方向、硬約束、現狀基線）見：
  **`research/handoff-context.md`**（本 task 的 SSOT，動工前必讀全文）。
- 重構方向：service 為唯一執行路徑；測試 seam 用 constructor 注入，禁 service→façade 反向 callback；保留 `trans_novel/review/*`，`pipeline/review_*` 先 DEPRECATED 後刪；`apply_language()` 同步 `backtrans`。
- 硬約束：LLM auto merge 為目標（不加 LLM QA 步驟）；空想 error 不參與決策（AGENTS.md）；最小化修改；禁 <5 行 thin wrapper 與新小類。

## Acceptance Criteria
- [ ] `Orchestrator` 不再自建 Agent、不再注入 legacy callback；`_review_chapter`/`_process_batch`/`_translate_chapter`/`_resume_batches`/`_apply_language` 等 legacy 方法移除（`orchestrator.py:332/657/3515/138/2583`）。
- [ ] `PipelineRuntime.apply_language()` 同步 `backtrans`（構造案例重現兩態皆一致）。
- [ ] 雙 Store 收斂：僅 `trans_novel/review/*` 存活；`pipeline/review_evidence.py`、`pipeline/review_run.py` 刪除。
- [ ] `test_architecture_boundaries.py` 5 個故意失敗反轉為綠（架構衝突消除的觀測證據）。
- [ ] `uv run pytest -q` 相較基線（1301 passed / 77 failed）不退化；`uv run ruff check .` 綠。
- [ ] `feat-v0.4.1`、`main`、`my-v0.5.1` 既有 checkpoint 不受影響；不 push。

## Notes
- 複雜任務：`task.py start` 前需 `design.md` + `implement.md`（拆除順序建議用 `hai-architecture` / `hai-razor` 裁決）。
- 未決策項（handoff §未決策項）：Review 是否退出預設 `run_all` / auto-merge 寫回——影響標 [INFERRED]，需主上裁示。
- 起點分支：`my-v0.5.1`（HEAD `42d253f`）。
