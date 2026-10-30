# Implement: female preset v2

1. 重寫 `preset_R18_female_master`（persona 改「悶騷隱性 S/M 的絕世痴女本人第一人稱」；
   action_clause 依 design 8 段結構，錨點逐字保留）。
   驗證：`uv run python -c "from trans_novel.agents.editor_notes import EDITOR_NOTE_PRESETS as R; c=R['preset_R18_female_master'].action_clause; print(len(c)); print(all(a in c for a in ('イく→「要去了」','摳乳頭','掰穴','挺腰送穴','社死','海報上的精靈','春夢','溫柔愛撫','被壓著強迫','表恥裡無恥','S 向','M 向','小穴','交感神經')))"` → True。
2. 更新 `tests/test_editor_notes_validate.py`：
   - `TestPromptAnchorLock.test_female_anchors_survive` 加入新錨點；
   - `test_preset_clauses_and_markers` 加契約斷言（S/M 兩向、表恥裡無恥、淫語表、禁詞表、
     春夢 vs 現實、五感 hint、只加調味料不加劇情）。
   驗證：`uv run pytest tests/test_editor_notes_validate.py -q`。
3. 全量＋ruff：`uv run pytest -q --ignore=tests/test_glimmer_zhtw_smoke.py`、`ruff check`。
4. 實書 spot-check（1 章）：`uv run trans-novel editor-notes '<epub>' --chapter 12 --clear --yes`
   （背景），掃：禁詞（除 ≤1 自我吐槽）、假名、第一人稱、淫語/本體感覺、長度。
5. spec：§28 記 female v2 契約（世界觀/S-M 兩向/表恥裡無恥/兩詞表）；index 掛行。
6. commit 草稿入 `./git_commit_msg`，等批准。
