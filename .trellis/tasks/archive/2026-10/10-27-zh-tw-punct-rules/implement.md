# Implement: zh_TW 標點規則落地

調度硬約束：一次只派一個 agent，串行。每 lane 完成、reconcile 後才派下一 lane。

## Lane 1（唯讀研究，trellis-research）
產出 `research/` 兩份文件，不改程式碼：

1. `research/punct-rule-coverage.md`（PRD R3）
   - 母集：`agents/prompts.py` `_DEFAULTS` 全部模板名。
   - 對每個模板判定：是否含 `$punct_rule`、是否為「產文」模板（輸出 target 正文/描述/詞條）、是否標點敏感（要求引號/省略號/破折號/不得遺漏類）。
   - 現有含佔位模板（已知 6 處：276、479、535、579、612、649）與漏的模板清單，各附裁決：有佔位 / 補佔位 / 豁免（附理由）。
   - 檢查 `render()` 是否真為唯一注入點（有無模板繞過 render 直用 Template）。
2. `research/seg55-quote-loss.md`（PRD R4）
   - 資料源：`state/<book>/` translation_history、llm_prompts jsonl、polish 記錄、review-fix 記錄。
   - 手法：對 55-58 等已知漏引號段，逐階段比對引號存在性，定位第一個消失階段。
   - 每個指控附 file:line 或實測命令輸出；無證據標 `[INFERRED]`，不得以空想錯誤下結論。

驗收：兩份文件存在，覆蓋表枚舉數 == `_DEFAULTS` 模板數；根因報告有分段證據表。

## Lane 2（實作，trellis-implement）
> 執行記錄（2026-10-27）：`trellis-implement` 子代理因免費額度用盡中斷（無殘留改動，`git status` 驗證），Lane 2 改由 orchestrator 直接實作。Lane 3 檢查亦因額度不可用，改為 orchestrator 自我驗證並貼實測輸出。

依 design.md：

1. `postprocess/punct.py`：`_convert_quotes` TW 化 —— 「」『』保留；彎引號 “”‘’→「」『』；直引號按序配對→「」『』、撇號 ’ 保留；docstring 改台灣繁體慣例說明；`normalize_zh*` 名稱保留、docstring 註明 zh_TW。
2. `agents/prompts.py`：
   - 新增 `PUNCT_RULE_TW`（全繁體、正典 「」『』、句讀 ，。！？：；、、省略號 ……、破折號 ——、禁半角/英式直引號、保留標點結構）。
   - `PUNCT_RULE` 還原為純簡體版（修混體與句讀重複逗號）。
   - `render()` punct_rule 依 `langprofile.is_tw_target(tgt)` 分流。
   - 依 Lane 1 覆蓋表補 `$punct_rule` 佔位（僅限判定「補佔位」者）。
3. 測試：更新既有「「」→“”」斷言；新增 TW 案例（「」恆等、“”→「」、直引號配對、半角轉全形、cont 狀態傳遞）。禁為 prompt 文案新增單元測試檔（ORCHESTRATION 約束）。

驗收指令：
- `uv run pytest tests/ -k "punct or normalize" -q`
- `uv run python -c` 實測 render 分流指紋（tgt=zh_TW 含 「」 契約、tgt=zh 含大陸版）。
- `uv run ruff check trans_novel tests`

## Lane 3（品質檢查，trellis-check）
- 逐條對 A1-A5 取證。
- 全量 `uv run pytest tests/ -q`（reconcile 後一次）。
- diff 範圍檢查：無關檔案不得出現改動；混體字殘留 grep（如 `引号|语序|句读|转换` on prompts.py）。
- 產出檢查報告；不合格回 Lane 2 同 session 修。

## Rollback 點
- Lane 2 前：無副作用（Lane 1 唯讀）。
- Lane 2 後如需回退：`git checkout -- trans_novel/postprocess/punct.py trans_novel/agents/prompts.py` + 測試檔同批。
- 不重跑歷史語料；規則上線後語料重跑需另案批准。

## 未納入
- 補回 seg55-… ~40 段引號：依 Lane 1 根因另案（本 task 不改歷史 state）。
- review-apply 只落單段的行為：屬另一缺陷，另案。
