# Design：tier 語義重定義 + sampling 分工

## 邊界

- **只動 tier 歸屬與 sampling 配置**；不改任何 prompt、不改管線邏輯、不改 Agent 契約。
- 三檔語義重定義（本任務後的 SSOT）：

| tier | 語義 | thinking | sampling | 承載階段 |
|---|---|---|---|---|
| strong | G1 生成（文學產出） | true/medium | temp 1.0（模型卡） | translate、polish |
| cheap | G2 判斷/取證 | true/medium | temp 0.5（首跑 0.3 → 12/15 章 EmptyContentError，二次裁決上調） | 書級+逐章 analyzer、merge ×5、review 比對、glossary-review、extractor、consistency QA、annotation_aligner |
| fast | G3/G4 機械 | false | temp 0.3 | review-fix、glossary-refine、digest |

## 機制筆記

1. **review-fix 免改 code**：`review_fixer.py:261` 用 `next_tier_below(pipeline.review_agent_tier)`；config 設 `review_agent_tier: cheap` → 自動落 fast。這是既有降檔機制的設計意圖（`llm/tiers.py:12`）。
2. **reviewer.py:86 擇一規則**：先查證語義比對的實際消費路徑（knob `review_agent_tier` 經 orchestrator:3817 注入，或寫死 strong）。**若走 knob → 只改 config；若寫死 → 只改 code**。兩處都改 = 未來改 knob 失效，禁止。
3. **refine_tier 歸屬查證**：config.py:347 的 `refine_tier` 須確認屬於哪個 config class（nlp.refine_tier 在 nlp/refine.py:276 消費；glossary Refiner 的 tier 來源另查）。glossary-refine 改 fast 只動 glossary 側，**不碰 nlp.refine_tier**。
4. **translator 查證**：translator.py 無 tier/_ask_json 呼叫——LLM 呼叫在別處（疑 orchestrator 直呼或 translator 內部他法）。定位後：確認其 tier 落 strong；若未帶 sampling 參數，評估顯式傳模型卡基準（翻譯是核心 G1，不應落 server 預設）。發現寫 `research/translator-llm-path.md`。

## 資料流

config.yaml `llm.tiers.<tier>.options.sampling` → `SamplingConfig`（config.py `_extract_sampling`）→ provider 請求（標準欄位頂層 / vLLM 擴展 extra_body，家族門禁 fail-fast）。tier 歸屬在各 agent `_ask_json(tier=...)` 寫死或 knob。詳見 `.trellis/spec/backend/sampling-config.md`。

## 風險與緩解

| 風險 | 緩解 |
|---|---|
| cheap 成為取證工作馬（8 階段）——日後 cheap 換小模型則取證品質全面下滑 | 今天同模型零損失；真換模型時再議第四檔/每階段 sampling（PRD 已註記） |
| 低溫 0.3 偏離 Qwen thinking 模型卡（1.0）→ 重複/退化 | V5 實書試跑人工複查；模型卡基準行保留在註解可快速回調 |
| thinking 燒盡輸出預算（EmptyContentError） | 全案 effort=medium（實證安全值）；既有 EmptyContentError 恢復契約兜底 |
| 既有測試斷言 tier（如 extractor fast）| V3 全量 pytest，斷言同步更新；新增 stage→tier 對照測試防漂移 |

## 回滾

單一 commit；`git revert` 即回原狀。config.yaml 變更與 code 變更同 commit（語義耦合，分開回滾會產生半套狀態）。
