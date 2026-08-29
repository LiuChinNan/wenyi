# Implement — 逐章角色/術語證據分層歸併與穩定重跑

## 執行前檢查

- 確認 spec：`.trellis/spec/backend/index.md`、`glossary-guidelines.md`、`error-handling.md`（Agent 契約：失敗回退預設值，不中斷管線；僅 408/409/429/5xx 重試）。
- 驗證指令：`uv run pytest`、`uv run ruff check .`、`uv run ruff format --check .`。

## 檢查清單（依序，每步單獨驗證）

### 步驟 1 — RunStore：character.json / term.json 存取
- `trans_novel/pipeline/runstore.py`：`character_path`/`term_path`、`save_character_evidence`/`load_character_evidence`、terms 同理；全 `write_json_atomic`。
- 驗證：單元測試寫讀 round-trip、原子性。

### 步驟 2 — 「不明」預濾波純函數
- `analyzer.py`：新增 `drop_unknown(value)`（遞迴丟「不明」/空值），供累積與 merge 輸入共用。
- 驗證：純函數單元測試（「不明」/空/巢狀）。

### 步驟 3 — 循序 map + 累積 + 回饋
- `orchestrator.py` `_map_chapter_evidence`：移除 ThreadPoolExecutor → 循序迴圈。
- 每章輸入 = book_brief + `_accumulate_evidence(character.json, term.json)`。
- 每章完 → 併入暫存檔，原子寫。
- 新增 `_accumulate_evidence`（純 Python：first-wins identity、rich 欄位收集非「不明」值）。
- 驗證：循序、逐章暫存、回饋情境注入 prompt；`prescan_concurrency` 影響移除。

### 步驟 4 — 終局逐角色 LLM merge + digest
- `analyzer.py` 新增 `merge_character_bible(sampling_entry, chapter_evidence)`（strong）。
- `orchestrator.py` `_finalize_bible()`：digest 比對 → 逐角色 merge → 寫回 analysis.json + per-source digest；terms 純 Python reduce。
- 驗證：digest 命中 → 零 LLM、逐位元不變；證據變 → 只重 merge 受影響角色。

### 步驟 5 — 翻譯 rich 注入
- 翻譯 prompt 組裝處注入 `analysis.characters`（rich）+ terms。
- 驗證：翻譯 prompt 含 rich 聖經 side-info。

### 步驟 6 — prompts
- `analyzer_chapter_user` 加累積 merged 槽位；新增 `merge_character_system/user`。

### 步驟 7 — 事件日誌 + 相容性
- 新增事件；老 analysis.json / 老章節遷移路徑。

## 驗收閘

- 範例書重跑：rich 欄位不再「不明」。
- digest 穩定重跑逐位元不變。
- `uv run pytest` + `uv run ruff check .` + pre-commit 全綠。

## 回滾點

- 保留 `08-20` 純 Python merge 路徑可切回；`git_commit_msg` 草稿備妥，commit 前經主上確認。
