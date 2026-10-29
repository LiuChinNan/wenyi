# Implement: prompt 契約 P0

1. 新增 `trans_novel/agents/digest_state.py`（`normalize_state`，三形狀、不截斷、回報 over_cap）。
2. `analyzer.py`：改用 `normalize_state`，移除 `[:DIGEST_STATE_MAX_CHARS]`；docstring 同步。
3. `synopsis.py`：改用同一函式；`max_tokens = DIGEST_MAX_CHARS + DIGEST_STATE_MAX_CHARS*4`；
   docstring 繁體化。
4. `understanding.py`：state over_cap 發 `digest_state_over_cap`；8000 硬寫改
   `DIGEST_SOURCE_WINDOW`。
5. `editor_notes_run.py`：`[:12000]` → `NOTE_CONTEXT_WINDOW`。
6. `prompts.py` 措辭：director「操作建議」、規則 7 指令例外、female 反差弧限心理、意淫④ 移出、
   優先序句、未述/無消歧、章末錨點、canonical 名要求、`分辦`→`分辨`。
7. `editor_notes.py`：female 硬編碼「繁體中文」→`$tgt_label`；state 鍵純化（analyzer 側）。
8. 測試：`tests/test_digest_state.py`（三形狀、不截斷、over_cap）；`test_scope_skip_consistency.py`
   補 max_tokens/常數接線斷言；`test_editor_notes_validate.py` 補措辭斷言。
9. 全量＋ruff；ch12 備援 digest 實測一次。
10. spec：§28 補 P0 條；index 掛行；commit 草稿等批准。
