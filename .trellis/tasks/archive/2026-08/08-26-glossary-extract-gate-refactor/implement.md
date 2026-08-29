# 執行計畫

## 有序檢查清單

### Step 1：store.py 閘門
- [ ] 新增 `KEEP_JAPANESE_TYPES = frozenset({"口癖", "擬音", "術語"})`（`_MAX_TERM_LEN` 附近）
- [ ] 新增 `_contains_kana(text)` helper（正則 `[ぁ-んァ-ンヴ]`）
- [ ] `validate_term_input` 加分支：target 含假名且 type ∉ 白名單 → 回傳驗證錯誤訊息（說明原因＋指向白名單），沿用既有錯誤形態
- 驗證：`uv run pytest tests/test_glossary.py -x`

### Step 2：prompts.py 三處約束
- [ ] GLOSSARY_EXTRACTOR_SYSTEM source 欄位（~:781）：加「字面原形 token、禁展開簡稱（例：リモコン≠テレビリモコン）、禁前綴修飾、禁括號斜杠拼接」
- [ ] GLOSSARY_EXTRACTOR_SYSTEM 抽取原則（~:772-775）：加 target 台灣繁體中文規則＋白名單保留日文說明
- [ ] analyzer terms source 欄位（~:477、~:536）：補同款禁令（對齊 characters 欄位既有句式）
- 驗證：`uv run python -c "from trans_novel.agents import prompts; print(prompts.GLOSSARY_EXTRACTOR_SYSTEM)"` 目視確認

### Step 3：測試
- [ ] tests/test_glossary.py 新增：
  - 拒收：`{"source":"リモコン","target":"テレビリモコン","type":"物品"}` → 驗證錯誤
  - 放行：`{"source":"セックス","target":"セックス","type":"術語"}` → 通過
  - 放行：純中文 target 一般詞 → 通過
  - `_contains_kana` 邊界：不含「ー」誤判
- [ ] tests/test_glossary_agents.py（或既有 prompt 測試處）新增：prompt 文本含關鍵約束句斷言
- 驗證：`uv run pytest tests/test_glossary.py tests/test_glossary_agents.py -x`

### Step 4：存量抽樣驗證（唯讀）
- [ ] 臨時腳本或 pytest fixture：讀真實 glossary.db，對全量 terms 跑新閘門邏輯，統計會被拒收條數（預期涵蓋 112 條 conflict 中含假名 target 者）；只列印不入庫
- 驗證：輸出統計數字合理（>0 且遠小於 1806）

### Step 5：全量檢查
- [ ] `uv run ruff check trans_novel tests`
- [ ] `uv run pytest`（全綠）

## Review gates

- Step 2 完成後：人工目視 prompt 措辭（LLM 行為敏感，措辭需主上確認點）
- Step 4 完成後：看拒收統計是否符合預期再進全量測試

## 回滾點

- 每步獨立可回退；無 DB/schema 變更
- 最壞情況 revert 整個 branch，無資料損失風險
