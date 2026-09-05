# Design — 單檔 LLM request log

## 邊界

- 改：`trans_novel/llm/base.py`（pair 原子寫）、`trans_novel/pipeline/runstore.py`、`trans_novel/srt/store.py`（同檔雙寫+鎖）、`trans_novel/config.py` + `config.yaml` 註解、`tests/test_llm_io_log.py`、`tests/test_srt.py`、spec logging 章節。
- 不改：provider `_complete` 實作、agents 呼叫點、`scrips/merge_llm_pairs.py`、既有 state 檔、`events.jsonl`、`usage.json`。

## 契約

- 檔：`state/<slug>/llm_request_logs.jsonl`（新跑唯一 I/O 審計檔）。
- 行形狀（`sort_keys=True`，與現行一致）：
  - request：`{ts, tier, stage, json_mode, max_tokens, messages}`，ts=進入 `complete` 時刻。
  - response：`{ts, tier, stage, content}`，ts=`_complete` 返回時刻。
  - error：`{ts, tier, stage, content: "", error}`，ts=拋錯時刻。
- 不變式：行數恆偶；行 `2k`/`2k+1` 同屬一次 `complete`（成功 content 有值 / 失敗 error 有值）。

## 資料流

```
complete() 抓 request_ts → _complete() → 成功：_emit_pair(req, resp)
                                        → 失敗：_emit_pair(req, err) 後原樣 raise
_emit_pair 持 _io_pair_lock 調 sink("request", req) → sink("response", resp)
store.log_llm_io：direction 皆寫 llm_request_logs_path，持 store 級 threading.Lock 單行 append
```

- ts 由 base 打戳進 record；store 沿用 `{ts: now, **record}` → record 自帶 ts 勝出（request=開始、response=完成）。舊行為（store 打戳）對 response 繼續成立。
- 為何 pair-lock 放 base 而非 store：store 只見單行，不知配對；base 才知一次呼叫的兩行。store 另加寫鎖防大行 `O_APPEND` 跨執行緒撕裂（SRT `ThreadPoolExecutor` 實證存在並發寫）。

## 取捨

- 失敗呼叫寫 error 行（vs 靜默丟棄）：保留「兩行一對」可 grep 性，代價 response schema 多一可選 `error` 鍵。主線無失敗即無此行。
- request 行延遲到完成才落盤（vs 呼叫前即寫）：長時間卡死的呼叫在檔中不可見；換來並發下配對永不錯位。審計用途（事後看）優先於即時監控（`events.jsonl` 另有重試事件）。
- sink 簽名 `(direction, record)` 不變：零改動呼叫方；pair 語意由呼叫順序 + base 鎖保證，不引入新協議。
- 舊屬性 `llm_prompts_path` / `llm_responses_path` 刪除（vs 保留轉址）：防新碼誤寫舊檔；舊 state 檔留置，讀側（merge 腳本）不受影響。
- SRT 與主 store 各自加鎖（vs 共用全域鎖）：兩 run_dir 獨立，無需跨 store 互斥。

## 相容 / 回滾

- 舊 state 雙檔：不讀不寫不刪；`merge_llm_pairs.py` 照跑。
- 回滾：revert 本 commit 即回雙檔（新跑單檔留置，不影響舊碼讀舊檔）。
