# 術語寫入邊界：語言對規則引擎 + 人機分工（取代 salvage 淨化）

> **v2（2026-08-27 修訂）**：本 task 原設計為「salvage 淨化髒 target」。主上以第一性原則推翻：
> salvage 拆段是把「猜測」寫進 SSOT；根因是 LLM 輸出契約太鬆。經 geju/goudi brainstorm +
> oracle 對抗性審查，定案改為**語言對規則引擎 + 結構化 LLM 契約 + 人機分工**。
> 主上裁決：Q1=A（通用規則 schema，本輪只填 JAP→zh_TW）、Q2=A（source-only 空 target），
> Q3=C+A（`glossary-set` + `glossary-refine`，refine 重用 glossary prompt）、Q4=A（reviewer agent 移除，審查全規則化）。

## Goal

1. **不變式 per-pair 化**：target 規則由 `LanguagePairRules`（資料）定義，非硬編碼。本輪只實作 JAP→zh_TW：target 禁假名/々/括註含日文 → **reject**（不猜、不改寫）。
2. **結構化 LLM 契約**：4 個 target 生產者 prompt 改 guide-word + rule + example + `$variable` 注入，禁 free-style 長文；zero-Japanese 硬規補齊 analyzer/vote-merge/history/refiner（extractor 已有）。
3. **審查全規則化**：移除 reviewer LLM agent 的內容品質判斷；keep/reject 由確定性規則引擎判定（100% 可判定項），內容品質由主上人工判斷。
4. **人機分工**：主上手動建條目時 target 可留空（split/merged source-only，status=`source_only`）；提供 `glossary-set`（手動直接填 target）與 `glossary-refine`（LLM 重譯單條目，重用 glossary prompt，規則驗證後 dry-run 預覽→apply）。

## 哲學

**不期待一次 LLM run 99% 正確。系統只保證：100% 規則上錯誤的 → 攔截/標記/可 refine；其餘由人工把關。**

## Background（實證）

- state `glossary.db` 268 行中 7 行 target 含假名/々（2 行還是 status=ok）：LLM 確實產出日文污染，因契約允許。
- `_sanitize_term_target` salvage 實測會把 `媒體（マスコミ）→媒體`、`ハーレム／後宮→後宮` 等「拆段猜測」寫進 SSOT——把猜測當譯法，違反 SSOT 精神。
- `々` 漏網：`_contains_kana` 只匹配假名，`莉々子` 直通入庫（3 條污染來源）。
- oracle 對抗性審查確認：殺 salvage 正確；但「只修 LLM 不修邊界」錯——正確模型是
  `LLM claim → prompt/schema 降違規 → store 驗證不變式 → 寫原始合法值或拒收`，**絕不啟發式改寫**。
- extractor 另要求 target 命中既有譯文（extractor.py:195-197）——自動 regenerate 受限且昂貴，故 refine 採人工觸發。

## Requirements

### R1 語言對規則引擎（取代 _sanitize_term_target）
- `LanguagePairRules` schema（資料驅動：per-pair 定義 script 禁令/格式檢查/長度）。本輪僅填 JAP→zh_TW；ENG→zh_TW / zh_CN→zh_TW / zh_TW→JAP 日後加資料即可（結構已支援）。
- `validate_target_for_pair(target, rules) -> valid | rejected(reason)`：純 predicate，**不回傳替代 target**。
- JAP→zh_TW 規則：禁假名 `[ぁ-んァ-ヶ]`、禁 `々`、禁括註含日文、（保留長音符「ー」豁免——單獨「ー」是中文破折號寫法）。
- 空 target：合法（source-only 條目），跳過 target 規則。
- 接線：`upsert_term`（所有寫路徑共同落點）+ `validate_term_input` + analyzer term.json 路徑。

### R2 結構化 prompt 契約（4 生產者）
- 模板風格：guide-word 條列 + rule 條列 + example（dirty→clean 少樣本）+ `$variable` 注入（`$term_types`、`$target_rules`）。
- zero-Japanese 硬規覆蓋：`GLOSSARY_EXTRACTOR_SYSTEM`（已有）、analyzer entity fields（`prompts.py:478` 現只「建議台灣繁體」）、`VOTE_MERGE_TERM_SYSTEM`、`GLOSSARY_HISTORY_SYSTEM`/`GLOSSARY_REFINE_SYSTEM`。

### R3 審查規則化（reviewer agent 移除）
- 移除 reviewer LLM 內容判斷路徑；keep/noise verdict 由規則引擎輸出（確定性：格式/script/type 白名單/長度）。
- 內容品質問題 → 主上人工標記 → `glossary-refine`。

### R4 source-only 條目 + CLI
- 手動建條目允許 target 留空：status=`source_only`；規則引擎跳過空 target。
- `glossary-set <source> <target>`：手動直接填/改 target（不經 LLM；仍過規則驗證）。
- `glossary-refine <source>`：取條目+章節上下文 → 重用 glossary 相關 prompt 重譯 target → 規則驗證 → dry-run 預覽 → apply。

## Acceptance Criteria（可觀測）

- [ ] `uv run pytest` 全綠；`uv run ruff check .` 綠（改動檔）。
- [ ] 7 條 state 汙染 fixture（negative fixtures，純函式零 LLM）全部 reject：
      `媒體（マスコミ）`、`サラリーマン（上班族）`、`ハーレム／後宮`、`食衣病毒（通稱「服食ウイルス」）`、`莉々子`、`与野莉々子`、`研討課／ゼミ`
- [ ] 純中文 target 正常寫入；空 target（source_only）正常寫入且 status=`source_only`。
- [ ] `glossary-refine` 對一條 status=ok 條目 dry-run 出新 target 提案（fake client 測試）；apply 後 target 更新且過規則驗證。
- [ ] 4 個 producer prompt 斷言含 zero-Japanese 硬規句與 `$target_rules` 變數注入。
- [ ] reviewer LLM 判斷路徑移除後，glossary-review 流程由規則引擎給 verdict（cli 測試）。

## Out of Scope

- ENG→zh_TW / zh_CN→zh_TW / zh_TW→JAP 規則資料（結構支援，資料日後加）。
- 自動 regenerate / retry loop（refine 是人工觸發）。
- `_SOURCE_ONLY_TYPES` alias-matching 重構（oracle：無實證案例，標 legacy 本輪不動）。
- 歷史 state 回填（7 條存量污染人工處理或下次抽取自然覆蓋）。
- type 拆分 / note 契約（屬 `08-26-term-type-primary-note-split`）。

## Open Questions

- 無（Q1-Q4 已裁決）。
