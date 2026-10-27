# seg55 引號漏失根因：translate 端不合規（實證定案）與修補策略

## Goal

把「seg55 起引號系統性漏失」從猜測變成實證定案，並定案修補策略。
實測已證明：漏失段的 **94.5%（295/312）在 Translator 原始回應裡就沒有引號**，不是下游洗掉；
另有舊 postprocess 把全書 「」 轉 “” 的独立缺陷（已於 `10-27-zh-tw-punct-rules` 修規則、語料未重跑）。

## Requirements

- **R1 根因定案（已完成）**：逐階段法證報告，每個聲稱附實測輸出或 `file:line`；無證據處標 `[INFERRED]`。
  → `research/forensics-quote-loss.md`。
- **R2 修補策略定案**：三條路（確定性補引號 / 重譯該批段 / 加翻譯端+審校合規閘）做出裁決，
  寫入本任務並落地；被否決選項與代價必須保留軌跡。
- **R3 防新增漏失**：翻譯端不合規（源文有「」、譯文零引號）必須有可觀測的偵測機制
  ——攔截、告警或確定性修復三選一，依 R2 裁決。
- **R4 法證方法沉澱**：把「`merged/llm_pairs_*.jsonl` 按 `[i]` 與 `translations[i]` 等長對位」
  的可重複方法寫入 backend spec，含兩個陷阱（引號判測必須用全集合；日誌可能比 target 舊）。

## Constraints

- 未獲批准不得改寫歷史語料（`state/`）。規則改動與語料重跑分開驗收。
- 遵守 LLM 輸出保護原則：修補不得因長度丟棄/截斷 LLM 產出。
- 不得為 prompt 文案新增專門單元測試檔（ORCHESTRATION 約束）；確定性邏輯照常寫測試。
- 調度硬約束：一次只派一個 agent。

## Acceptance Criteria

- [x] A1 `research/forensics-quote-loss.md` 存在，含資料表（3015 / 0 / 2761 / 254）、根因分類（295 vs 17）、
      對原假設的推翻清單、可重現方法。
- [x] A2 修補策略裁決落入本任務工件（選了什麼/否決什麼/代價），並可追溯到實測證據。
      → `design.md`「決策（R2 裁決 ＝ A+C）」＋ 本 PRD Notes；覆蓋率實測 242/243。
- [x] A3 若採確定性補引號：`postprocess` 新行為具備可執行契約與測試——
      ①整段對話且譯文零引號 → 補 「」；②譯文已有任何引號字形 → 不動；
      ③行內詞語級引號（源文 「恋バナ」 型）→ 不自動插入；④幂等（複跑不變）。
      → `postprocess/punct.py`（`_QUOTE_GLYPHS`/`_needs_dialogue_wrap`/
      `restore_missing_dialogue_quotes`/`count_missing_dialogue_quotes`/
      `normalize_zh_segments(..., sources=)`）＋ `tests/test_newfeatures.py::TestPunct` 11 條新測。
      語料回放（唯讀）：`candidates=242`、`repaired=242`、零引號邏輯段 `3549→3307`、全 21 章冪等。
- [x] A4 spec 新增分階段法證對位法段落，`backend/index.md` 掛索引。
      → `.trellis/spec/backend/llm-io-forensics.md`（新檔）＋ index 索引行；
      `prompts-conventions.md` §25 補「確定性補引號」契約與錯誤矩陣/測試清單。
- [x] A5 若動語料：附執行前後統計命令與預期輸出（目標：譯文完全無引號段數從 254 降至 0 或逐條豁免）。
      → 本輪**未改寫 `state/`**（`git status --porcelain state/` 無改動），條件未觸發；
      已備唯讀回放統計（上條 A3）。語料落地為另案，需主上批准。

## Notes

- 已推翻的原假設（詳見 research）：不存在 seg55 邊界；正式語料全書 0 段含「；seg55 源文本為敘述；
  本書 `Polisher` 呼叫 0 次、無 `reviews/`/`applies/` 目錄，故 polisher 與 review-fix 未參與。
- 昨日 `10-27-zh-tw-punct-rules/research/seg55-quote-loss.md` 的「語料不足以定位」結論已被本任務推翻。
