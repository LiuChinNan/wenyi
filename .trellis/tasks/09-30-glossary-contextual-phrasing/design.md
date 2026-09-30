# 技術設計：glossary target 是語義與所指錨點，不是正文逐字模板

## 為何與邊界

`trans_novel/agents/prompts.py` 對同一份多類型 glossary 設下跨翻譯／潤色／審校的「固定譯法」要求（`research/glossary-prompt-audit.md:26-38`），與已有「忠實≠逐字」及名字 identity／敬稱 surface 分層相衝突。只修改 prompt 指令與同檔說明；不變更 glossary.db、注入格式、provider、資料模型、段落／JSON 契約，也不回寫已譯正文。

## 契約

1. Glossary `source → target` 是 canonical 語義／所指參考。PERSON 等專名維持同一所指與可識別譯名，避免人物／地名漂移；其他描寫性詞條（姿態、動作、狀態、擬聲擬態等）依物體、場景和中文語用選詞，不須逐字照搬 `target`。無源文證據不增加姿態、肉體動態或人物態度；有源文證據不因固定譯名遮蔽關鍵畫面。
2. 敬語／title／稱謂的關係與語用功能保留，表面說法可隨說話者、對象、場景、目標語習慣及全書類型文風變化；surface-PK 的合法 target 是候選呈現，不是所有場景的必用字串。保留 `HONORIFIC_PROSODY_POLICY` 中 PERSON identity 與 source-driven surface 差異（`prompts.py:64-90`）。
3. Reviewer 只報可由原文、所指或語用證成的真正錯誤，不因字串不同報 terminology；review-agent／arbiter 不將合理變體升格為跨段固定值；fixer 修復已確認問題時延續相同判準。保留既有 evidence、consistency 結構及 review 的保守報錯規則。
4. `TITLE_TRANSLATOR_SYSTEM` 處理章節／目錄標題，不處理書名（`prompts.py:545-575`）。含敬稱或描寫詞條時套用同一語境原則；保留篇章命名慣例、字數與 JSON 等長約束。

## 改動位置與取捨

- `prompts.py:195-197,227-228,248-252,449,476,490,517,520,545-558`：解除一律「固定譯法」與字面不一致即報錯的規則；保持格式與原有不增漏譯條款。
- `prompts.py:98-115,349-357,400-402,419-420`：對齊 glossary producer 的消費端描述及下游 review/fixer；不把合法 surface-PK 誤說成污染，亦不把合法 target 當作必逐字照讀。只改與本次決策直接衝突的句子。
- 不變 `render_glossary()`（`prompts.py:1393-1420`）或 deterministic `classify_glossary_target_for_review()`（`review_loop.py:662-739`）：目前沒有實測案例證明它們會把合理變體誤判；以 prompt 貫通指令為最小解。若測試重現真實阻斷，再另議程式閘門。

## 驗收與回退

檢查渲染後提示詞：翻譯、三種潤色、審校、審校後 agent／arbiter／fixer、標題翻譯的指令一致，JSON 格式未改。運行相關既有測試與全量 `uv run ruff check .`、`uv run pytest`；若驗收失敗只回退本次 prompt 字句，不碰 SSOT 或已譯正文。提示詞不建立專用新測試檔。
