# 術語表譯名在翻譯、潤色與審校提示詞中的語境化運用

## Goal

讓翻譯、潤色、審校參照 glossary 的 canonical 譯名與詞義，但不強迫小說正文逐字照抄譯名；依場景保留原文的動作、姿態、語氣與修辭效果。

## Background

- 使用者指出：`全裸で仁王立ちしていた` 的裸體、岔腿姿勢與毫不遮掩的態度都可能是場景資訊；不能為了照抄固定譯名而淡化姿勢。可依上下文譯為「一絲不掛地岔腿站著」，或「他一絲不掛，雙腿岔開，就這麼大剌剌地站在那裡」。
- 使用者指出：`ぶるんぶるん` 的 canonical 譯名可記錄「有重量感地大幅反覆擺蕩」；正文需依物體與場景選「晃蕩」「甩動」「彈晃」等表達，而非機械複製 canonical 字串。
- [KNOWN] `trans_novel/agents/prompts.py:195-197,227-228` 要求翻譯全書統一使用表內譯法；`:449,490,520` 要求三種潤色模式「嚴格沿用固定譯法」；`:244-252` 將未遵守固定譯法列為審校 terminology 問題。表格同時注入各類詞條，見 `research/glossary-prompt-audit.md:26-38`。
- [KNOWN] 既有翻譯提示詞要求「忠實≠逐字」並保留語義、語用與文學效果（`prompts.py:206-213`）；審校已排除自然意譯與風格潤色（`:251-257`）。目前未找到對譯文進行 glossary target 字串比對的確定性校驗（`research/glossary-prompt-audit.md:54-60`）。
- [KNOWN] 名字／敬稱已有特例：canonical 保留人物身分，但依原文表層與場景重建稱謂和語氣（`prompts.py:64-90`）。使用者進一步決定：敬語、title／稱謂也需依場景、目標語語用和全書類型文風變化，並非固定表面字串。

## Requirements

- R1. 對已定位的翻譯、潤色（polish/expand/drill）、審校及其下游審校裁決／修復提示詞，調整與語境化運用衝突的指令；同一份提示詞檔內的 glossary 消費邊界說明亦須一致。保留表格資料形狀與 JSON 輸出契約。
- R2. 三階段參照 glossary 的 canonical 譯名作語義錨點，允許依原文和語境改寫語氣、動作描寫與修辭；不得增添原文未支持的場景細節，亦不得抹除原文重要的身體姿態或動態。
- R3. 人名／地名等專名保持 canonical 身分及所指對象一致，不得誤指其他角色／地點；敬語、title／稱謂的實際措辭可依原文場景、目標語語用和全書類型文風調整，不因字面偏離 glossary target 就判錯。章節／目錄標題若包含這些表達，也遵守相同原則；既有標題等長契約與「不翻書名」範圍不變（`prompts.py:545-575`）。

## Acceptance Criteria

- [x] 標出三階段現行提示詞與 glossary 注入位置，指出要求逐字照抄的具體字句及現有相關測試（`research/glossary-prompt-audit.md:26-60`）。
- [x] 改動後翻譯、潤色、審校提示詞不會一律要求正文與 glossary target 字面完全相同；同時明示需保留詞義與原文場景訊息（`trans_novel/agents/prompts.py` 的 prompt diff）。
- [x] 審校／取證／仲裁／修復不把合理的語境化措辭當成術語錯誤或要求全書字面統一；專名所指仍保持一致，含敬稱與稱謂的表面措辭可變。章節／目錄標題相同（`prompts.py` reviewer／review-agent／arbiter／fixer／title-translator）。
- [x] 既有相關回歸測試及受影響 Python 模組 lint 通過；全量檢查的既有失敗另列驗證結果；提示詞本身不新增專用單元測試檔（`uv run pytest tests/test_glossary.py tests/test_style_vote.py tests/test_review_polish.py tests/test_review_agent.py`：148 passed；`uv run ruff check trans_novel/agents/prompts.py`：通過）。

## Out of Scope

- 不批量改寫 glossary.db 現有譯名或已譯正文；不改 glossary SSOT 寫入規則。
- 不為 prompt 新增專門單元測試檔。
