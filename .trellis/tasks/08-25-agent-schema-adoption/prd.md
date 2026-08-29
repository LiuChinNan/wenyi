# 各 Agent 接入 JSON Schema 結構化輸出

## Goal

為高價值 `_ask_json`/`complete_json` 呼叫點接入具體 schema，把「結構錯誤」從本地事後驗證提前到 provider 端文法攔截。本期只做**固定長度批次類**（等長對齊失敗類，含主上點名的 polish 32-vs-30 mismatch），其餘呼叫點留後續任務。

## 背景證據

- xgrammar 支援並強制 `minItems`/`maxItems`（含 pinned `min==max==N`）：`cpp/json_schema_converter.cc` 的 `GenerateArray` 用 `Repeat(min,max)` 綁定重複次數。[CONFIRMED，@librarian 讀原始碼]
- vLLM：不支援關鍵字在顯式 xgrammar 後端 → 400；auto → 回退 guidance。`minItems/maxItems` 不在拒絕清單。
- repo schema 管線已通（前一任務 bdd33a0），20 個呼叫點零使用。
- 固定長度呼叫點與現有本地驗證：
  - `agents/polisher.py:387`：`{"polished":[{"i","text"}]}`，i 恰為 {0..n-1}，mismatch → 整批糾偏重投 ≤2 輪
  - `assemble/translator.py:66`：`{"translations":[str]}` len==n，不符 → AlignmentError 重試 → 逐段兜底
  - `pipeline/orchestrator.py:2803`：`{"titles":[str]}` len==batch
  - `agents/reviewer.py:184`：`{"backtranslations":[str]}` len==n

## Requirements

- R1：四個固定長度呼叫點傳入動態構建的 schema，`minItems==maxItems==n`（n=當次批次段數）。
- R2：schema 極簡白名單——只用 type/properties/required/items/minItems/maxItems；禁用 uniqueItems/multipleOf/pattern/patternProperties 等 xgrammar 雷區關鍵字。
- R3：**本地驗證全部保留不動**（polisher 索引校驗、translator AlignmentError 鏈、fallback 兜底）——schema 是前置防線，不是替代品；降級 provider（deepseek 等）仍靠本地驗證兜底。
- R4（單一來源）：**schema dict 為唯一形狀來源**。prompt 的「輸出 JSON」指令由 schema 自動渲染注入，**移除**四個呼叫點 prompt 中手寫的 JSON 範例（避免與注入重複、避免加欄位要改兩處）。
- R5：`complete(schema=...)` **恆**將 schema 派生文字附到 JSON 指令後（不只在降級路徑注入）——支援 provider 同樣在 prompt 看到結構約束。
- R6：fake provider 測試斷言各呼叫點發出的請求體含正確 response_format 與 pinned 陣列長度；並斷言 prompt 含 schema 派生文字。
- R7：不新增任何輸出長度丟棄邏輯（llm-output-preservation）。

## 不做什麼

- 不接入 analyzer/glossary/refiner/consistency/review_loop/reviewer footer/fixer/annotation_aligner/nlp refine（自由形狀或協議複雜，後續任務逐個評估）。
- 不改 reviewer「complete 必須末位」之類鍵序語義（JSON Schema 鍵序非語義，風險大收益不明）。
- 不開 OpenAI strict mode。
- 不改重試策略與糾偏重投邏輯。
- 不改其餘 16 個呼叫點的 prompt 文字（只移除本期 4 個點的手寫 JSON 範例）。

## Acceptance Criteria

- [ ] 四個呼叫點的請求體含 `json_schema` response_format 且陣列欄位 `minItems==maxItems==n`（單元測試斷言，fake client 捕獲請求體）
- [ ] 四個呼叫點的 prompt 不再含手寫 JSON 範例；schema 派生文字恆出現在請求訊息中（R4/R5）
- [ ] 既有本地驗證測試全數保留且通過（polisher 分級恢復、translator AlignmentError 重試鏈）
- [ ] `uv run ruff check .`（變更檔案）乾淨
- [ ] `uv run pytest tests/ -x -q` 全綠
