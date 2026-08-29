# 03 — Orchestrator.run_polish（快照/digest/錯誤）

**What to build:** `Orchestrator.run_polish(input_path, *, chapter, mode)`：`store.lock()` 內 load_chapter → `status==done` gate → before 快照 → mode 選 agent（polish/expand/drill）→ 等長校驗 → `save_chapter` 覆寫 → after 快照 + `_chapter_content_digest`（章）+ `_review_content_digest`（全書）落盤。任何錯誤 → run failed + `result.json` error + **正文未寫**。`PolishOutcome` dataclass（run_dir/result/usage，鏡像 `ReviewOutcome`）。

**Blocked by:** 01, 02

**Status:** ready-for-agent

- [ ] 單測：成功覆寫 target、before/after 快照、digest 正確、status gate 拒絕未翻譯章
- [ ] 單測：LLM 失敗 → run failed、正文未寫