# Implement: detect 判準派生

1. `EditorNotePreset` 加 `evidence_clause`；5 個 preset 逐字填入（錨點原樣搬）。
   驗證：`uv run python -c "from trans_novel.agents.editor_notes import EDITOR_NOTE_PRESETS as R; print(all(p.evidence_clause for p in R.values()))"` → True。
2. `prompts.py`：detect 模板判準 1–5 換成 `$editor_note_evidence_criteria`；規則 1–4 不動。
   驗證：`uv run python -c "from trans_novel.agents import prompts as P; print('\$editor_note_evidence_criteria' in P.EDITOR_NOTE_DETECT_SYSTEM.template)"`。
3. `editor_notes.detect()`：組 evidence 文字（只含 allowed kinds）並注入。
   驗證：`uv run pytest tests/test_editor_notes_agent.py -q`。
4. 錨點鎖測試改掛 registry（detect 錨點在 preset.evidence_clause）。
   驗證：`uv run pytest tests/test_editor_notes_validate.py -q`。
5. 量測腳本（一次性）：讀 state 全書註記 → 同段雙發率、4-gram Jaccard → 寫
   `overlap-report.md`。零 LLM。
6. 全量＋ruff。
7. spec：§28 記「判準由 registry 派生」；index 掛行。
8. commit 草稿入 `./git_commit_msg`，等批准。
