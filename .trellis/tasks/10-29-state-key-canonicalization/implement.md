# Implement: state key 正規化

1. 新增 `trans_novel/agents/character_norm.py`（4 個純函式，見 design）。
   驗證：`uv run python -c "from trans_novel.agents import character_norm"`。
2. `pipeline/understanding.py`：wave 末端寫 `meta["source_state"]` 前呼叫
   `normalize_state_keys`（canonical index 由 `store.load_analysis()` 建；presence 由
   `loaded` 的 `meta["chapter_analysis"]` 統計）；發 `source_state_keys_normalized` 事件。
   驗證：`uv run pytest tests/ -q -k "understanding or scope_skip" | tail -1`。
3. `pipeline/preparation.py`：digest-only 路徑同樣呼叫（analysis 可能尚未齊 → 安全回退）。
   驗證：`uv run pytest tests/ -q -k "preparation or scope_skip" | tail -1`。
4. 新增 `tests/test_character_norm.py`（確定性）：別名收斂、≥2 章、描述型丟、
   analysis 空→原樣、同名衝突合併、統計計數。
   驗證：`uv run pytest tests/test_character_norm.py -q`。
5. 全量＋lint：`uv run pytest -q | tail -2`、`uv run ruff check trans_novel tests | tail -1`。
6. spec 同步：`prompts-conventions.md` §28 digest 條補「state key 正規化（canonical 對齊＋
   ≥2 章門檻＋描述型丟＋事件）」；`index.md` 掛行。
7. commit 草稿寫入 `./git_commit_msg`，等主上批准。

## 驗收對照

| PRD | 步驟 |
|---|---|
| 1 確定性單測 | 4 |
| 2 全量綠 | 5 |
| 3 實書驗證 | 2/3 後抽一章重跑（低成本：`uv run trans-novel prepare` 或單章 understanding 路徑） |
| 4 spec 同步 | 6 |
