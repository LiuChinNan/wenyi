# Unify LLM prompt response logs into single request log

## Goal

新跑不再寫 `llm_prompts.jsonl` + `llm_responses.jsonl` 雙檔；改寫單一 `state/<slug>/llm_request_logs.jsonl`，request 一行、response 緊接下一行，全文 RAW 不截斷，呼叫序即檔案序，無需事後 merge 腳本配對。

## Requirements

- [ ] `LLMClient.complete` 成功一次呼叫 → 檔案尾連續兩行：request 行（`{ts, tier, stage, json_mode, max_tokens, messages}`，ts=呼叫開始）+ response 行（`{ts, tier, stage, content}`，ts=呼叫完成）。兩行原子相鄰（SRT 多線程下不被別的呼叫插隊拆散）。
- [ ] 呼叫拋錯 → 仍寫兩行：request 行 + error 行（`{ts, tier, stage, content: "", error: "<msg>"}`），保持「兩行一對」不變式不斷。
- [ ] `RunStore` + `SrtRunStore`：新增 `llm_request_logs_path`，`log_llm_io` 雙方向寫同一檔；舊 `llm_prompts_path` / `llm_responses_path` 屬性刪除（舊 state 檔留置不動，不遷移、不回填）。
- [ ] 開關語意不變：`llm.log_llm_io` 預設 `False`；未綁 sink 丟棄；寫失敗吞掉不中斷主流程。
- [ ] 全文 RAW：不截斷 messages / content（沿用 EVERY prompt/response 定案）。
- [ ] `scrips/merge_llm_pairs.py` 不動；既有 state 雙檔不動；本任務只改 production 新跑行為。
- [ ] 測試同步：`tests/test_llm_io_log.py`、`tests/test_srt.py` 改斷言單檔兩行一對（含配對相鄰性、錯错行形狀）。
- [ ] 註解同步：`trans_novel/config.py`、`config.yaml`、`trans_novel/llm/base.py` docstring 提及雙檔處改單檔。

## Acceptance Criteria

- [ ] `log_llm_io=True` 跑 fake provider：`llm_request_logs.jsonl` 存在，`llm_prompts.jsonl` / `llm_responses.jsonl` 不存在。
- [ ] 行數偶數；第 `2k` 行是 request、第 `2k+1` 行是 response；同對 `stage` 一致（失敗對除外：error 行有 `error` 鍵）。
- [ ] SRT `ThreadPoolExecutor` 並發跑：仍逐對相鄰（以並發測試或至少 20 次重跑驗）。
- [ ] 全測試 `pytest` 綠；`ruff` 乾淨。
- [ ] spec `.trellis/spec/backend/logging-guidelines.md` 雙檔章節更新為單檔（含本次推翻舊定案註記）。

## Notes

- 檔名取正確拼字 `llm_request_logs.jsonl`（會話中 `llm_requst_logs` 為筆誤）。
- 排序沿用「檔案序=呼叫完成序」（Q5=A）；主線管線本就串行，SRT 並發下完成序即寫入序。
- request ts 取呼叫開始時刻（base 層打戳透傳，store 不覆蓋 record 自帶 `ts`）。
