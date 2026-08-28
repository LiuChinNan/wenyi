# Analyzer 低溫取證、translate/polish 高溫生成——tier 與 sampling 分工

## Goal

落實主上裁示的三組採樣策略（2026-08-28 brainstorm 定案）：**G1 生成 = strong（thinking medium + temp 1.0）**、**G2 判斷/取證 = cheap（thinking medium + temp 0.3）**、**G3/G4 機械 = fast（no thinking + temp 0.3）**。零新 tier，復用現有三檔；`llm/tiers.py:12` 既有哲學（判断类用上一档、机械类降一档）補完整。

## 階段→tier 對照表（定案，含 extractor=A 裁決）

| 階段 | 現況 | 目標 tier | 改法 |
|---|---|---|---|
| translate | 另路直呼 client（路徑待查證） | strong | R4 查證後對齊 |
| polish（polisher.py:392） | strong | strong | 不動 |
| 書級 analyzer（analyzer.py:497） | strong 寫死 | **cheap** | 改寫死 |
| 逐章 analyzer（analyzer.py:612） | cheap | cheap | 不動（08-20 成本契約） |
| merge ×5（analyzer.py:645/727/780/853/902：bible/canonical/vote char/vote term/vote style） | strong 寫死 | **cheap** | 改寫死 |
| review 語義比對（reviewer.py:86） | strong 寫死 | **cheap** | 查消費路徑：走 review_agent_tier knob 或寫死，**擇一改，不可雙改** |
| glossary-review（glossary_reviewer.py:55） | fast 寫死 | **cheap** | 改寫死 |
| **extractor（extractor.py:158/261）** | fast 寫死 | **cheap** | **主上裁決 A**：判斷類任務歸 G2，glossary 源頭品質優先 |
| review-fix（review_fixer.py:261） | next_tier_below(review_agent_tier)=cheap | **fast** | **免改 code**：config `review_agent_tier` strong→cheap，自動降檔即 fast |
| glossary-refine（Refiner） | refine_tier=strong | **fast** | config 改 fast（knob 位置實作時定位：config.py:347 歸屬待確認） |
| digest（synopsis.py:34/80） | fast | fast | 不動；temp 0.3 隨 fast block 生效 |
| consistency QA（consistency.py:54）/ annotation_aligner（:367） | cheap | cheap | 不動 |

## 背景證據（2026-08-28 實查）

- strong 與 cheap 現同一模型（Qwen3.5-27B，config.yaml:15/26；v6 events 實證）→ G2 大遷移零品質損失。
- config.yaml strong `sampling` 被註解（溫度落 server 預設）；模型卡基準行已寫好。
- `reasoning_effort: medium` 為長輸入實證安全值（high 燒盡預算 → EmptyContentError，config.yaml 註明）；**全案維持 medium，不調 high**。
- cheap block 不存在於 config.yaml（runtime fallback 解析 27B）→ 本任務新建。
- translator.py 無 tier/_ask_json 呼叫（直呼 client）→ R4 查證。

## Requirements

- R1（config.yaml 三 block）：
  - strong：解開 sampling 註解 = 模型卡基準（temperature 1.0, top_p 0.95, top_k 20, min_p 0.0, presence_penalty 0.0, repetition_penalty 1.0）
  - cheap：新增 block（model Qwen3.5-27B、thinking true、reasoning_effort medium、sampling temperature **0.5**, top_p 0.95, top_k 20, min_p 0.0）——首跑 0.3 實測 12/15 章 EmptyContentError（thinking 燒盡預算不吐答案），主上二次裁決上調 0.5
  - fast：補 sampling（temperature 0.3, top_p 0.8, top_k 20, repetition_penalty 1.0；instruct 模式無 thinking）
- R2（config knobs）：`pipeline.review_agent_tier` strong→cheap（review-fix 經 `next_tier_below` 自動落 fast）；glossary-refine 的 tier knob strong→fast（定位後改）。
- R3（code tier 重歸屬）：對照表「改寫死」各行——analyzer.py:497、645/727/780/853/902、glossary_reviewer.py:55、extractor.py:158/261；reviewer.py:86 依查證擇一。
- R4（translator 查證）：定位 translator 的 LLM 呼叫與 sampling 現狀；確保落 strong（G1）；若未帶 sampling，評估顯式傳模型卡基準。查證結果寫 research/。
- R5（低溫風險）：低溫偏離 Qwen thinking 模型卡（1.0），有重複/退化風險——V5 實書試跑人工複查。
- R6（回退遙測，首跑事故驅動）：`Agent._ask_json/_ask_text` 吞例外回退 default 前，
  一律發 `llm_ask_fallback` 事件（agent/tier/error_type/reason/reasoning_len/
  completion_tokens，`agents/base.py _log_fallback`）——首跑 12/15 章被
  EmptyContentError 靜默歸零且零日誌，無從排查。

## 不做什麼

- 不新增第四 tier；不動 fast 的 no-thinking 屬性；不動 08-20 逐章 cheap 成本契約。
- 不調 reasoning_effort high（燒預算事故）。
- 不動 nlp/refine.py 的 nlp.refine_tier（NLP 標註子系統，另案）。
- 不批量重跑 state（與 fix-pair-key-bilingual-policy 的重跑合併執行）。

## 驗收標準（可觀測）

- V1：config 載入無錯；三 tier sampling 生效（單元測試斷言或請求觀測）。
- V2：tier 歸屬斷言——書級 Analyzer=cheap、extractor=cheap、glossary-review=cheap、review-fix=fast、glossary-refine=fast、polish=strong、translate=strong（新增一個 stage→tier 對照測試防漂移）。
- V3：迴歸——`uv run pytest tests/` 全綠（既有 tier 斷言測試同步更新）。
- V4：`uv run ruff check .` 通過。
- V5：實書試跑 prepare 抽樣層，人工複查 analysis.json 語言與文句品質（低溫重複檢查）。

## 落地後操作（與 fix 任務合併）

v6 停掉或等跑完 → 清 ch2-15 `meta.chapter_analysis` → 重跑 prepare。本任務 config 變更同一次重跑生效。
