# Fix glossary surface target prompts

## Goal

讓 glossary prompt 與翻譯鏈路把 source surface 的聲音表演當成可保存的譯法訊號，而不是把它壓平成「canonical identity＋固定敬稱映射」。

觸發案例：`uv run trans-novel glossary refine All.epub --source ＯＬさあん` 目前建議 `ＯＬさあん → OL小姐`，並把 `さあん` 說成 `さん` 的拖音，但 target 仍只保存 `OL小姐`；使用者希望 target 保存 surface 效果，如 `OL小姐～` 或 `OL小姐……`，canonical/alias 歸併另由人工 `nlp-fix alias-to` 處理。

## Confirmed Facts

- `trans_novel/agents/prompts.py:62-90` 已有 `HONORIFIC_PROSODY_POLICY`，明確要求不要把聲音表演洗成 plain canonical text，且例子包含 `ＯＬさあん`。
- `japanese_fiction_honorific_prosody_parser_prompt.md:18-25` 定義 PERSON/HONORIFIC/PROSODY/PRAGMATICS 分層；`572-603` 明確要求翻譯時 preserve identity semantically、honorific relations pragmatically、prosody functionally、emotion contextually。
- `trans_novel/agents/prompts.py:92-108` 的 `GLOSSARY_TARGET_BOUNDARY_POLICY` 仍要求 target 表示 canonical identity 或固定 lexical mapping，且明示 `ＯＬさあん → OL小姐`。
- `trans_novel/agents/prompts.py:1047-1061` 的 `GLOSSARY_REFINE_SYSTEM` 同時注入 `GLOSSARY_TARGET_BOUNDARY_POLICY` 與 `HONORIFIC_PROSODY_POLICY`，兩者在此案例上互相拉扯；實際輸出證明 boundary policy 壓過 prosody preservation。
- `trans_novel/glossary/refiner.py:73-87` 只要求模型返回原 source 與非空 target；不會把 `OL小姐～` 這類 surface target 在 refiner 層丟棄。
- `.trellis/spec/backend/prompts-conventions.md:632-658` 記錄了舊裁決：合法敬稱可入 target，但語氣/韻律仍禁，Good case 寫為 `ＯＬさあん→OL小姐`。本任務若實作，需同步更新該規格，明確 supersede 此舊裁決。
- 調度硬約束：prompt-only wording 不新增專門單測；靠既有 prompt/render、CLI/refine、translation/review/polish 測試守護。

## Requirements

- R1. glossary producer prompts（至少 extractor/history/refine/vote/merge 共用 boundary policy）不得要求 surface-PK 壓平成 canonical identity＋固定敬稱映射。
- R2. 對 source surface 中可觀測的日文稱呼拖音/急停/波浪/省略等 prosody（如 `さあん` = `さん` 的拖音讀法），prompt 要求 target 保存可執行的目標語表層效果；例：`ＯＬさあん` target 應可為 `OL小姐～` 或 `OL小姐……`。
- R3. 只有 `understanding` / character merge 流程可建立或裁決 canonical identity；glossary refine / translation / polish / review / fixer 不得自行 canonicalize，也不得把 surface-PK 合併成 canonical identity。
- R4. translator / polisher / reviewer / review-agent / arbiter / fixer 對 glossary target 與 note 的使用規則要同步：必須讀 glossary note，並遵循 `japanese_fiction_honorific_prosody_parser_prompt.md` 的分層規則（PERSON / HONORIFIC / VOCATIVE / PROSODY / PRAGMATICS / EMOTION）；note 中的 prosody 說明必須作為上下文生成依據，用來在當句自然輸出 `OL小姐～` 或 `OL小姐……` 這類 surface rendering；但不得把它升級成全書 canonical identity 或一致性硬錯。
- R5. note/rationale 應說明 source surface 中可觀測的稱呼 prosody（拖音/急停/波浪/省略等），例如 `さあん` 是 `さん` 的拖音讀法，以及 target 選擇 `～`/`……` 的理由；下游翻譯/潤色/審校必須讀 note 判斷語境中的表層效果。
- R6. 保持既有硬閘：target 不得含源文假名、控制字元、括號註釋、角色說明；英文/拉丁縮寫如 `OL` 仍可作通用借詞。
- R7. 不改 `glossary.db` schema、不新增 DB 表、不新增自動 alias-to 行為、不引入外部研究依賴。

## Out of Scope

- 不自動判斷 `OL小姐～` 與 `OL小姐……` 哪個在所有上下文永遠正確；prompt 應讓 refine 依 occurrence context 選一個自然 surface target。
- 不讓 glossary refine 或 review fixer 做 canonical identity；canonical identity 僅屬 `understanding` / character merge。
- 不新增 prompt 專用單測檔。
- 不修改既有 glossary store 長度/控制字元規則，除非實作時找到實證違約。
- 不執行真實 API_KEY refine 回寫；可用 fake LLM / prompt render / existing tests 驗證。

## Acceptance Criteria

- [ ] Rendering `glossary_refine_system` no longer contains the old instruction that `ＯＬさあん` should become plain `OL小姐` or that prosody must stay out of target.
- [ ] Rendering `glossary_refine_system` contains an explicit positive example that `さあん` is a `さん` drag/prosody surface and target may preserve it as `OL小姐～` / `OL小姐……`.
- [ ] Shared boundary wording is reused consistently by glossary producer prompts and does not reintroduce canonical identity＋fixed honorific target semantics.
- [ ] Translation/polish/review prompts keep treating glossary as reference, but do not report terminology errors solely because a surface target with prosody is not flattened to canonical text.
- [ ] Translation/polish/review/review-agent/arbiter/fixer prompts explicitly use glossary note prosody evidence as context for surface rendering while forbidding canonical identity creation outside `understanding` character merge.
- [ ] Existing prompt policy incorporates or references `japanese_fiction_honorific_prosody_parser_prompt.md` rules for all relevant agents instead of inventing a conflicting local parser model.
- [ ] Relevant existing tests pass, at minimum: `uv run pytest tests/test_glossary.py tests/test_cli.py::TestGlossaryRefine tests/test_review_agent.py tests/test_review_polish.py tests/test_translator.py` (adjust exact node names after inspection if needed).
- [ ] `uv run ruff check .` passes.
- [ ] `.trellis/spec/backend/prompts-conventions.md` and/or glossary/review spec is updated to mark old B-for-all `ＯＬさあん→OL小姐` rule as superseded by surface-target preservation.

## Planning Notes

- Geju thesis: clean target is not “more canonical glossary”; clean target is “source surface lexical claim may own target surface when source itself is a surface-PK.” Kill the inherited assumption that glossary target must always be canonicalizable.
- Goudi landing: first proof is prompt-level and fake-LLM/prompt-render verification only; no schema migration, no automatic DB rewrite.
