# Implement：執行清單

> 順序執行；每步驗證後再下一步。回滾點：全部變更單一 commit。

## 1. config.yaml（三 block + 兩 knob）

- [ ] strong：解開 `sampling` 註解 = temperature 1.0, top_p 0.95, top_k 20, min_p 0.0, presence_penalty 0.0, repetition_penalty 1.0
- [ ] cheap：新增 block（model Qwen3.5-27B、thinking true、reasoning_effort medium、sampling temperature 0.3, top_p 0.95, top_k 20, min_p 0.0）
- [ ] fast：補 sampling（temperature 0.3, top_p 0.8, top_k 20, repetition_penalty 1.0）
- [ ] `pipeline.review_agent_tier: strong` → `cheap`
- [ ] glossary-refine tier knob → fast（先定位：config.py:347 歸屬 + Refiner 消費路徑）

驗證：`uv run python -c "from trans_novel.config import Config; ..."` 載入無錯、三 tier sampling 值正確（V1）。

## 2. code tier 重歸屬（對照 PRD 表）

- [ ] analyzer.py:497 書級 analyze：strong → cheap
- [ ] analyzer.py:645/727/780/853/902 merge ×5：strong → cheap
- [ ] glossary_reviewer.py:55：fast → cheap
- [ ] extractor.py:158/261：fast → cheap（主上裁決 A）
- [ ] reviewer.py:86：先查證消費路徑（knob or 寫死），擇一改（design.md 機制筆記 2）

## 3. translator 查證（R4）

- [ ] 定位 translator LLM 呼叫路徑與 sampling 現狀
- [ ] 確保落 strong（G1）；未帶 sampling 則評估顯式傳模型卡基準
- [ ] 發現寫 `research/translator-llm-path.md`

## 4. 測試

- [ ] 新增 stage→tier 對照測試（V2 斷言清單見 PRD）防未來漂移
- [ ] 更新既有 tier 斷言（全量 pytest 會暴露）

## 5. 全量驗證

- [ ] `uv run ruff check .`
- [ ] `uv run pytest tests/`（V3）
- [ ] V1/V2 斷言輸出貼進完成回報

## 6. 不做

- nlp.refine_tier、fast no-thinking、逐章 cheap 契約、reasoning_effort=high、批量重跑 state
