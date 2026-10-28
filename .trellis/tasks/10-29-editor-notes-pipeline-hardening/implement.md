# 實作計畫：editor notes 硬化

> 順序固定 A→B→C→D（P0 先止血）。每階段結束跑對應測試；最後一次全量。

## A. 生成失敗不清存量（P0）

1. `agents/editor_notes.py`
   - 新增 `GenerationBatch` frozen dataclass（`notes_by_position: dict[int, list[EditorNote]]`、`ok: bool`），加入 `__all__`。
   - `generate_batch` 改回 `GenerationBatch`：
     - `_ask_json(..., default=None)`；`None` → `GenerationBatch({}, ok=False)`＋既有 `editor_notes_generate_invalid` 事件（多帶 `reason="llm_fallback"`）。
     - `notes_raw` 非 list → `ok=False`。
     - 空 list → `ok=True`。
2. `pipeline/editor_notes_run.py`
   - `_apply_notes(chapter, generated, enabled_kinds, succeeded: dict[int, set[str]])`：刪舊條件改 `kind in succeeded.get(seg.index, ())`；docstring 同步契約。
   - 迴圈：`result = agent.generate_batch(...)`；`if result.ok:` 才把 `picked` 各段 index 加進 `succeeded[seg]`，並 extend `result.notes_by_position`。
3. `tests/test_editor_notes_agent.py`：`generate_batch` 回傳型別斷言改 `.notes_by_position` / `.ok`。
4. `tests/test_editor_notes_run.py` 新增：
   - `test_generate_failure_keeps_existing_notes`（detect 成功 + generate 拋錯 → 舊註記在、`notes_replaced == 0`）。
   - `test_generate_empty_result_still_replaces`（成功回 `{"notes": []}` → 舊註記移除，語意不回歸）。

驗證：`uv run pytest tests/test_editor_notes_agent.py tests/test_editor_notes_run.py -q`

## B. 結果回報（P1）

1. `pipeline/orchestrator.py`
   - `_finish_steps_locked`：`notes_summary = ...`；`result["editor_notes"] = notes_summary`。
   - `run_review`：hook 回傳值存起來，回傳 dict 加 `"editor_notes"`。
   - `run_steps` 的 `steps == {"review"}` 快路徑：轉發 `reviewed["editor_notes"]`。
2. `cli.py` `_translate_impl_or_raise`：`result.get("editor_notes")` 有 `enabled` 且 `notes_written/notes_replaced` → 印一行摘要（Text 物件，避免 markup 注入）。
3. `tests/test_orchestrator_contract.py`：斷言 `result["editor_notes"]` 鍵存在（關閉時 None）。

驗證：`uv run pytest tests/test_orchestrator_contract.py -q`

## C. 章級併發（P2）

1. `config.py`：`PipelineConfig.editor_notes_concurrency: int = Field(default=1, ge=1, le=8)`＋
   `_DEFAULT_CONFIG_YAML` 註解行（`editor_notes_concurrency: 1`，說明 1=串行、wave 契約）。
2. `pipeline/editor_notes_run.py`
   - 抽 `_collect_chapter(agent, chapter, presets, enabled_kinds, budget) -> (candidates, generated, succeeded)`。
   - `run_editor_notes`：`concurrency = config.pipeline.editor_notes_concurrency`；
     `==1` → 現行序列；`>1` → wave（`ThreadPoolExecutor`）收集，主線程依章序 apply+save+事件。
   - worker 內只 `store.load_chapter` 唯讀；`save_chapter`／事件留主線程。
3. `tests/test_editor_notes_run.py` 新增：
   - `test_concurrency_matches_serial_state`（concurrency=1 vs 2，state 章 JSON 相等）。
   - `test_concurrency_invalid_rejected`（0／9 → ValueError，放 config 測試）。

驗證：`uv run pytest tests/test_editor_notes_run.py tests/test_editor_notes_config.py -q`

## D. 一級 step（P3，notes 與 review 解耦）

1. `pipeline/orchestrator.py`
   - `ALL_STEPS = ("translate", "notes", "review", "report", "assemble")`。
   - `_finish_steps_locked`：`notes_summary` 在 `glossary_scope` **之前**執行
     `if "notes" in steps:`（移除 `{"review","assemble"} & steps` 隱式條件與 review 後位置）。
   - `run_review`：刪除 `self._editor_notes.run_if_enabled(...)` hook 與其註解。
   - `run_all`：`if self.config.language.editor_notes: steps.add("notes")`。
2. `cli.py`
   - `translate` 新增 `--notes/--no-notes`；`_translate_impl`／`_translate_impl_or_raise` 透傳
     （`config.language.editor_notes = notes`）；`--chapter` 併用列入 `ignored`。
3. 測試（`tests/test_orchestrator_contract.py`）
   - `steps={"translate","notes"}` → 註記跑（fake 計數）。
   - `steps` 無 `notes` → 不跑；`steps={"review"}` → 不跑（解耦驗證）。
   - 事件序：`editor_notes_started` 早於 `review_*`（步驟序契約）。

驗證：`uv run pytest tests/test_orchestrator_contract.py -q`

## E. 收尾

1. 全量：`uv run pytest -q --ignore=tests/test_docx.py --ignore=tests/test_cli.py --ignore=tests/test_glimmer_zhtw_smoke.py`
2. `uv run ruff check` 變更檔。
3. spec：`prompts-conventions.md §28`（替換語義＝(段,kind) 成功集合、回報鍵、`editor_notes_concurrency`、
   notes step）＋ `orchestrator-architecture.md`（service 擁有併發）＋ `index.md` 掛行。
4. `git_commit_msg` 草稿（A/B/C/D 可分兩 commit：A+B 止血、C+D 併發與一級公民）。
5. 等主上批准 commit（Phase 3.4 一次性批准）；commit 後 finish＋archive＋journal。

## 回退點

- A 後若 `notes_replaced` 語義與 ch6 實測（替換 7）不同 → 回退 A。
- C 後若 `concurrency=1` 與現行 state 不一致 → 回退 C（預設 1 也必須 byte-identical）。
