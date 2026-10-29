# Implement: r18 P1

1. `postprocess/glyph.py`：加 `_JP_AMBIGUOUS` 字集；保護區改逐字判斷（歧義字跳過、其餘轉）。
   驗證：`uv run pytest tests/test_postprocess_glyph.py -q`（既有 9 條含保護案例須全綠）。
2. 新增測試：`tests/test_postprocess_glyph.py` 擴組——`グリグリ的拟态语双义层`→
   `グリグリ的擬態語雙義層`（假名保留）、`会うために会った`/`売却`/`台風` 不變。
3. `agents/prompts.py` female 目標語言段補硬句（呻吟/語尾/稱呼禁假名、引號抄譯文）。
4. `agents/editor_notes.py`：`generate_batch` 三閘後加 kana/旁白偵測事件（不改 text）。
   驗證：`uv run pytest tests/test_editor_notes_agent.py -q` 綠＋新斷言。
5. `tests/test_editor_notes_agent.py` 加兩條：含假名 → `editor_note_kana_residue`；
   director 含「此處是」→ `editor_note_narration_residue`；text 逐字不變。
6. 全量 `uv run pytest -q`＋`ruff check`。
7. 實測：用 ch6 seg62 的實際 text 過 `purify_zh_glyphs`，確認假名保留、中文轉繁。
8. spec：§28 補硬句＋事件、§29 補保護區逐字；index 掛行。
9. commit 草稿入 `./git_commit_msg`，等主上批准。
