# R3 標點規則覆蓋審查

- **Query**: 審查 `trans_novel/agents/prompts.py` `_DEFAULTS` 全部模板的 `$punct_rule` 覆蓋與標點敏感性。
- **Scope**: internal
- **Date**: 2026-10-27

## 結論

母集共 **53** 個模板（原稿寫 54，2026-10-27 orchestrator 以 `len(_DEFAULTS)` 實測更正為 53；下表 53 列與程式碼逐名 diff 一致）。`$punct_rule` 現有 **6** 個，與已知行號 276、479、535、579、612、649 全部核對相符；未發現其它模板含佔位。依模板自身文字與輸出契約，6 個均為產文且標點敏感，沒有需補佔位的敏感模板；其餘模板為非產文/結構化輸出，或其標點規則由同一次 LLM 呼叫的 system prompt 統一承擔，裁決為豁免。

## 覆蓋表

| 模板名 | 有 `$punct_rule` | 產文模板 | 標點敏感 | 裁決 |
|---|---|---|---|---|
| translator_system | 有 | 是 | 是 | 有佔位（line 276） |
| translator_user | 無 | 是 | 否 | 豁免：批次資料與等長輸出，不含標點契約 |
| reviewer_system | 無 | 否 | 否 | 豁免：審查 system，未要求輸出正文 |
| reviewer_user | 無 | 是 | 否 | 豁免：問題清單結構，不產 target 正文 |
| review_agent_system | 無 | 否 | 否 | 豁免：審查 system |
| review_agent_user | 無 | 是 | 否 | 豁免：JSON 問題/證據資料 |
| review_arbiter_system | 無 | 否 | 否 | 豁免：仲裁 system |
| review_arbiter_user | 無 | 是 | 否 | 豁免：JSON 裁決資料 |
| review_fixer_system | 有 | 是 | 是 | 有佔位（line 479） |
| review_fixer_user | 無 | 是 | 否 | 豁免：輸入資料與 JSON 欄位，不含標點契約 |
| polisher_system | 有 | 是 | 是 | 有佔位（line 535） |
| polisher_user | 無 | 是 | 否 | 豁免：輸入資料/批次格式 |
| polisher_expand_system | 有 | 是 | 是 | 有佔位（line 579） |
| polisher_expand_user | 無 | 是 | 否 | 豁免：輸入資料/批次格式 |
| polisher_drill_system | 有 | 是 | 是 | 有佔位（line 612） |
| polisher_drill_user | 無 | 是 | 否 | 豁免：輸入資料/批次格式 |
| title_translator_system | 有 | 是 | 是 | 有佔位（line 649） |
| title_translator_user | 無 | 是 | 否 | 豁免：輸入標題陣列，規則在 system |
| analyzer_system | 無 | 否 | 是 | 豁免：結構化分析；line 1326 有「標點是否統一」審查欄位，但不產正文 |
| analyzer_user | 無 | 是 | 否 | 豁免：JSON 分析資料 |
| analyzer_chapter_system | 無 | 否 | 是 | 豁免：結構化分析；非 target 正文 |
| analyzer_chapter_user | 無 | 是 | 否 | 豁免：JSON 分析資料 |
| merge_character_system | 無 | 否 | 否 | 豁免：結構化合併 |
| merge_character_user | 無 | 是 | 否 | 豁免：JSON 輸入/輸出 |
| canonicalize_system | 無 | 否 | 否 | 豁免：結構化正規化 |
| canonicalize_user | 無 | 是 | 否 | 豁免：結構化資料 |
| vote_merge_character_system | 無 | 否 | 否 | 豁免：投票 system |
| vote_merge_character_user | 無 | 是 | 否 | 豁免：JSON 投票資料 |
| vote_merge_term_system | 無 | 否 | 是 | 豁免：line 1326 類型/一致性審查，不產正文 |
| vote_merge_term_user | 無 | 是 | 否 | 豁免：JSON 投票資料 |
| vote_merge_term_batch_system | 無 | 否 | 是 | 豁免：術語批次審查，不產正文 |
| vote_merge_term_batch_user | 無 | 是 | 否 | 豁免：JSON 投票資料 |
| vote_style_system | 無 | 否 | 否 | 豁免：風格投票 system |
| vote_style_user | 無 | 是 | 否 | 豁免：JSON 投票資料 |
| glossary_extractor_system | 無 | 否 | 是 | 豁免：抽取 schema；不產 target 正文 |
| glossary_extractor_user | 無 | 是 | 否 | 豁免：JSON 詞條資料 |
| glossary_history_system | 無 | 否 | 否 | 豁免：歷史一致性 system |
| glossary_history_user | 無 | 是 | 否 | 豁免：JSON 詞條資料 |
| glossary_refine_system | 無 | 否 | 否 | 豁免：詞條修訂 system |
| glossary_refine_user | 無 | 是 | 否 | 豁免：JSON 詞條資料 |
| ner_pos_refine_system | 無 | 否 | 否 | 豁免：NER/POS schema |
| ner_pos_refine_user | 無 | 是 | 否 | 豁免：NER/POS JSON |
| backtranslate_system | 無 | 否 | 否 | 豁免：回譯 system |
| backtranslate_user | 無 | 是 | 否 | 豁免：回譯批次資料，未要求 target 正文 |
| consistency_system | 無 | 否 | 是 | 豁免：line 1326 只要求檢查標點一致性，輸出 issues JSON |
| chapter_digest_system | 無 | 是 | 否 | 豁免：梗概產文，但無標點結構契約 |
| chapter_digest_user | 無 | 是 | 否 | 豁免：梗概輸入，規則不在 user |
| book_synopsis_system | 無 | 是 | 否 | 豁免：全書概覽產文，但無標點結構契約 |
| book_synopsis_user | 無 | 是 | 否 | 豁免：概覽輸入，規則不在 user |
| glossary_merge_system | 無 | 否 | 否 | 豁免：詞條合併 system |
| glossary_merge_user | 無 | 是 | 否 | 豁免：JSON 詞條資料 |
| dialog_attribution_system | 無 | 否 | 是 | 豁免：line 1390-1391 引號是解析規則，不產正文 |
| dialog_attribution_user | 無 | 是 | 否 | 豁免：說話人 JSON 輸入 |

## 統計

- 母集：54
- 有佔位：6
- 補佔位：0
- 豁免：48
- 已知行號核對：276、479、535、579、612、649，均仍有效。

## 注入路徑與散落契約

`render()` 是目前內建模板的唯一渲染入口：`trans_novel/agents/prompts.py:1504-1510` 取得 `_DEFAULTS[name]`，line 1510 以 `kwargs.setdefault("punct_rule", PUNCT_RULE)` 注入；line 1561 回傳 `tmpl.safe_substitute(**kwargs)`。對 `trans_novel/` 的 `Template(`、`.substitute(`、`safe_substitute(` 搜尋，除 `prompts.py` 模板宣告與 render 外，未找到繞過 render 的呼叫點。

已確認的其它標點契約：

- `trans_novel/agents/prompts.py:31-37`：`PUNCT_RULE` 文字硬寫引號、句讀、破折號、省略號、不得遺漏及禁止半角標點。
- `trans_novel/agents/prompts.py:472-473`：review fixer 另要求標點盡量保持，且 replacement 必須是完整單段。
- `trans_novel/agents/prompts.py:646`：標題明訂不加引號/書名號。
- `trans_novel/agents/prompts.py:1326`：consistency 輸出類型含 punctuation，並要求標點統一。
- `trans_novel/agents/prompts.py:1390-1391`：dialog attribution 將「」/『』/英文引號作為解析標記，並排除非對話引號。
- `trans_novel/postprocess/punct.py:1-10,29-70`：落盤後處理硬寫引號及省略號/破折號轉換。

## 未驗證/邊界

表中「產文」依模板角色分類；`analyzer_*`、詞條、投票、歸屬模板可能生成自然語言欄位值，但其輸出契約是 JSON 資料，不是 target 正文/描述性正文，因此列為非產文標點契約。未見任何直接呼叫 `Template(...).substitute` 的模板繞過 render。
