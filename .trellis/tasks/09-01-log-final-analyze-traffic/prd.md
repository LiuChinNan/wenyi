# log final analyze traffic — PRD (v2 pivot 2026-09-01)

## Goal (v2)
主上不信任 merge 後的 v0.4→v0.5 程式碼，要求**全域**審計：每一次發給 LLM 的 prompt
與每一次收回的 response 全量落盤，**兩個獨立日誌檔**，config.yaml 可開關。

（v1 的「终局 4 类调用定向日志 + 复现器」方案已被否決回滚；根因已另行修復：
prompts.py `$target_rules` 注進 JSON 示例花括號內，見 spec prompts-conventions.md §8。）

## Requirements (v2)
1. **開關**：`llm.log_llm_io`（`LLMConfig` 新欄位，預設 `False`）+ config.yaml 加註解範例。
   與既有 `log_raw_llm_io`（events.jsonl 詳細度閘，config.py:157）語意分離，不複用。
2. **兩個日誌檔**（`state/<slug>/` 下，追加式 JSONL，全文不截斷，寫失敗吞掉不中斷）：
   - `llm_prompts.jsonl`：`{ts, stage, tier, json_mode, max_tokens, messages}`
   - `llm_responses.jsonl`：`{ts, stage, tier, content}`
3. **單一攔截點（模板方法）**：base `LLMClient.complete`（llm/base.py:52）改為具體方法——
   記 request → 委派新抽象 `_complete()` → 記 response。
   provider 與測試 fake 機械改名 `def complete(` → `def _complete(`：
   `_openai_compatible.py:243`（deepseek/openai/openrouter/qwen/vllm 等子類共用）、
   `fake.py:27`、`gemini.py:203`、tests 內 LLMClient 子類（test_llm.py 等，grep 為準）。
   未來新增呼叫點自動涵蓋，禁止在 12 個呼叫點散落加日誌。
4. **綁定**：`Runtime.bind_llm_events`（runtime.py:146）內 flag 開時
   `client.set_io_sink(store.log_llm_io)`；RunStore 加
   `llm_prompts_path`/`llm_responses_path` + `log_llm_io(direction, record)`
   （direction=request→prompts 檔，response→responses 檔；鏡像 `log_event` 追加模式）。
   線程安全：`_emit_io` 用鎖（同 `_emit_event` 模式，llm/base.py:33-42）。
5. **測試**：flag 開 → 一次 Agent 呼叫後兩檔各 ≥1 行（messages/content 全文）；
   flag 關 → 兩檔不存在，行為與現狀一致。

## Non-Goals
- 不改重試語意；不記 retry 中間態（既有 `llm_retry_wait` 事件已涵蓋）。
- 不做輪轉/清理；不記 provider 差異遙測（finish_reason 等仍走 events.jsonl）。
- 不加 `Analyzer.analyze()` 頂層鍵白名單（已知債，spec §8 已記錄，另任務收口）。

## Acceptance Criteria
- [ ] config.yaml `llm:` 段加 `log_llm_io: false`（含註解），`LLMConfig` 有欄位。
- [ ] flag 開：Agent 呼叫後 `state/<slug>/llm_prompts.jsonl` 與 `llm_responses.jsonl`
      各 ≥1 行，messages/content 全文可 `python -m json.tool` 校驗。
- [ ] flag 關：兩檔不存在，既有測試全綠（byte-identical 行為）。
- [ ] `uv run ruff check` 綠；`uv run pytest -q --ignore=tests/test_docx.py` 全綠
      （test_docx.py ImportError 為分支既有債）。
- [ ] 文件：`logging-guidelines.md` 補兩檔格式與開關段。

## Constraints
- 禁止新依賴、禁止新抽象層（不引入 proxy/wrapper 類；模板方法即止）。
- 追加式寫入鏡像 `log_event`（runstore.py log_event 模式），不經原子替換。
- 未綁 sink（store 未建立前）時丟棄記錄不報錯。
