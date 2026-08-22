# 逐章角色/術語證據分層歸併與穩定重跑

## Goal

修復逐章 cheap 證據覆寫 `analysis.json` rich 角色聖經的缺陷，改為「逐章暫存 + 終局 LLM 高熵歸併」的分層架構，並保證重跑穩定。

## 問題（實證）

- `_reduce_chapter_evidence`（orchestrator.py:1356）對逐章證據做 **first-wins 整包保留**（`characters[source]=dict(item)`，只智慧合併 note/gender），rich 欄位（age / sexual_excitation_cues / sexual_inhibition_cues / sexual_desire_and_arousal / illustrate_reference）完全不處理。
- `_build_understanding`（:1249-1251）**無條件覆寫** `analysis["characters"]`/`["terms"]`。
- 逐章 prompt（prompts.py:408）「每一欄都要填，但無法分析可以寫『不明』」→ cheap 模型把 rich 欄位填「不明」。
- 結果：strong 抽樣 rich 聖經被 cheap 逐章 first-wins 消滅。範例書 `那些年_属于我的校园女神_改写` 已中招：6 角色中 4 個 `sexual_excitation_cues` =「不明」。
- `design.md` 08-20-prepare-chapter-analysis 寫死此行為（「純 Python 合併 → 覆寫 analysis.json」）。

## 目標架構（決策已鎖定）

1. **修復覆寫**：rich 聖經不被逐章 cheap 證據消滅。
2. **逐章暫存**：逐章證據收進 `character.json` / `term.json`（與 `analysis.json` 同目錄，只當暫存）。
3. **終局 LLM 歸併**：以**逐角色** strong LLM merge 合成最終 rich 聖經進 `analysis.json`（岔路1B）。
4. **循序 map + 全回饋**：逐章 map 改**循序**（無並行）；每章分析吃「累積 merged {character/term} 知識 + 章正文」（Q1=A）。
5. **分層累積（Y）**：每章完只做 **cheap 累積**（raw 證據併入 json，丟「不明」/空值，零 LLM）；rich 逐角色 LLM merge **只跑一次在終局**（或 digest 觸發）。回饋靠 cheap 累積達成。
6. **穩定重跑**：**digest 驅動**；證據不變 → 輸出逐位元不變、不重跑 LLM merge（Q4）。
7. **「不明」預濾波（岔路3 A+B）**：merge 輸入前純 Python 丟「不明」/空值，LLM prompt 亦要求「不明」視為 absence 優先保留抽樣有值者。
8. **翻譯注入 rich 聖經**：翻譯（循序、既有）注入 merged rich 角色聖經 + 術語（Q3=rich）。
9. **不拆 schema version**；加 digest 欄位（Q5）。
10. `style_notes`/`style_delta` 維持現行純 Python 聚合，不動 style 主欄位 SSOT。

## Requirements

- 逐章 `analyze_chapter` 仍輸出**全 rich 欄位**（cheap tier），不縮減 schema。
- 新增 `RunStore` 讀寫 `character.json` / `term.json`（原子寫）。
- 逐章 map 循序執行（移除 `ThreadPoolExecutor` concurrency）。
- 每章分析輸入 = book_brief（抽樣風格）+ 累積 merged {character/term}（純 Python derive，丟「不明」/空值）。
- 終局逐角色 LLM merge：輸入 = 抽樣聖經 entry + 該角色全部章節暫存證據，輸出 merged rich entry。
- digest：`analysis["characters_digest"]`（逐 source hash）/ `analysis["terms_digest"]`；證據不變 → 不重 merge；變 → 只重 merge 受影響角色。
- 翻譯 prompt 注入 rich 角色聖經作為 side-info。
- 全程 `write_json_atomic` 原子寫，`.run.lock` 跨進程鎖不變。

## Acceptance Criteria

- [ ] 範例書重跑後：`analysis.json` 角色 rich 欄位不再為「不明」（抽樣/任一章有值者保留）。
- [ ] `character.json`、`term.json` 存在，按章累積 raw 證據（含「不明」被過濾後）。
- [ ] 逐章 map 循序（無並行）。
- [ ] 每章分析 prompt 收到累積 merged {character/term} 情境。
- [ ] digest 穩定：證據不變重跑 → 不重跑 LLM merge、`analysis.json` 逐位元不變。
- [ ] 證據變更 → digest 異 → 只重 merge 受影響角色。
- [ ] 翻譯 prompt 收到 rich 角色聖經（age/sexual cues/illustrate_reference）。
- [ ] 全測試 + ruff + pre-commit 通過。

## Notes

- 既有 `08-20-prepare-chapter-analysis` 為本缺陷來源；本任務為其修正/重構。
- `glossary.db` 仍為翻譯 identity SSOT；rich 欄位只存在 `analysis.json`。
