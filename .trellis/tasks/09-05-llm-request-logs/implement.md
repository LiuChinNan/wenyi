# Implement — 單檔 LLM request log

## 順序

1. `trans_novel/llm/base.py`
   - `__init__` 加 `_io_pair_lock = threading.Lock()`。
   - `complete` 重寫：進門記 `request_ts`、組 request record（含 `ts`）；`try: text = _complete(...)`；成功組 response record（含完成 `ts`）→ `_emit_pair`；except 組 error record → `_emit_pair` 後 `raise`（原異常不包裝）。
   - 新增 `_emit_pair(req, resp)`：持 `_io_pair_lock` 依序 `sink("request", req)`、`sink("response", resp)`；沿用 `_emit_io` 的丟棄/吞錯語意（未綁 sink 直接返；sink 拋錯記 `_LOGGER`）。
   - `set_io_sink` docstring 雙檔→單檔。
2. `trans_novel/pipeline/runstore.py`
   - 加 `llm_request_logs_path`；刪 `llm_prompts_path` / `llm_responses_path`。
   - `log_llm_io` 雙 direction 寫同一檔；加實例級 `threading.Lock`（`__init__` 或 lazily，注意 `__init__` 簽名，先讀再定）；docstring 更新。
3. `trans_novel/srt/store.py`：同 2（`os.makedirs` 保留）。
4. 註解：`trans_novel/config.py:158`、`config.yaml:8` 雙檔→單檔字樣。
5. 測試：
   - `tests/test_llm_io_log.py`：單檔存在、舊檔不存在、偶數行、2k/2k+1 配對（stage 一致、request 有 `messages`、response 有 `content`）、失敗對 error 行、`complete_json` 照樣記。
   - `tests/test_srt.py`：單檔斷言替換雙檔斷言。
   - 新增並發配對測試（SRT 或直測 `log_llm_io` 多線程 + fake client 並發 `complete`，驗逐對相鄰）。
6. spec：`logging-guidelines.md` §全量 I/O 章節改單檔（`check` 階段由 trellis-check 複核，`update-spec` 落定）。

## 驗證

```bash
uv run pytest tests/test_llm_io_log.py tests/test_srt.py -q
uv run ruff check trans_novel/llm/base.py trans_novel/pipeline/runstore.py trans_novel/srt/store.py
uv run pytest tests/ -q   # 收尾全量
```

## 回滾點

- 每步後跑對應測試；失敗先修單步，不擴散。
- 全量紅且 2 輪內未收斂 → revert 本 task 改動回雙檔，prd 記教訓。
