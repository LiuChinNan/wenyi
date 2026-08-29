# Glossary type 欄位全仓觸點盤點（@explorer 實測）

來源：explorer session ses_fc79d33a7ffemtw41rHZ6FCTjk，2026-08-25。

## 關鍵發現

1. **LLM 輸出已在新格式但被丟棄**：`prompts.py:477` 已指示 LLM 輸出
   `type_primary`（OntoNotes NER + 非 NER 固定集）與 `type_note`，
   但 `analyzer.py:38` `_TERM_FIELDS=("source","target","reading","type","note")`
   白名單不含它們 → 靜默丟棄。
2. **SQLite schema 只有 store.py 一處**（CREATE TABLE :71,:90；ALTER :242）。
3. resolver.py（17 行）與 nlp/ 目錄完全不碰 glossary type（nlp 用 NER label）。

## 完整觸點表

| 觸點 | 角色 | 用法 | 加 type_primary/secondary 影響 |
|---|---|---|---|
| store.py:23-30 | 常數 | TYPE_PERSON="人物" 等 6 個中文常數 + `_SOURCE_ONLY_TYPES={称谓,敬称,口癖,固定表达}`(:151 成員判斷) | **需映射到新枚舉** |
| store.py:45,60 | 讀取 | from_row fallback TYPE_TERM | 加兩欄讀取 |
| store.py:75,232-242 | schema | CREATE + _add_col_if_missing | 加兩欄 |
| store.py:290 | 快照 | snapshot ORDER BY type | 排序鍵改 |
| store.py:429-436 | 寫入 | INSERT 欄位清單 | 加兩欄 |
| store.py:538 | CLI set | set_term_field 白名單 | 加 type_primary/secondary |
| extractor.py:110-126,177 | dedup+解析 | 簽名含 type | 簽名改 type_primary |
| refiner.py:19-28,apply() | 插入 | 不帶 type → 預設「术语」 | 需接新欄位 |
| prompts.py:477 | prompt | 已輸出 type_primary/type_note | 對齊鍵名（type_note→type_secondary）|
| prompts.py:697,781 | prompt | 舊自由格式 | 改新格式 |
| prompts.py:1024-1038 render_glossary | prompt 顯示 | `（{t.type}…）` 餵 reviewer:73/polisher.py:375/consistency.py:49/review_fixer.py:118/assemble/translator.py:55/orchestrator.py:2771 | 改顯示 type_primary |
| analyzer.py:38 | schema 白名單 | 丟棄 type_primary（現狀 bug）| 白名單加新欄 |
| analyzer.py:58 | 投票 identity | ("target","reading","type") | 換 type_primary |
| analyzer.py:499,521 | seed | type=TYPE_PERSON / 預設术语 | 對應新枚舉 |
| orchestrator.py:1477,2140,2253 | collect/合併 | type 欄位串接 | 同步新欄 |
| orchestrator.py:2310,2342 | merge | existing.type 傳承 | 同步 |
| review_evidence.py:272 | 截斷 | `_clip(term.type,64)` INPUT 截斷，不動 | none |
| runstore.py:174-176,408-420 | term.json | 無 schema dict 直通 | 自動隨行，none |
| cli.py:2373 | 顯示 | glossary list | 改顯示 |
| cli.py:2574-2575 | refine | 顯示 existing type | 改顯示 |
| cli.py:2441 | set --field | help 白名單 | 加新欄 |
| assemble/report.py | 統計 | stats()/open_conflicts() 無 type | none |

## 受影響測試

tests/test_glossary.py、test_glossary_agents.py、test_review_agent.py、
test_evidence_merge.py、test_style_vote.py（:392 assertEqual type=="术语"）、
test_canonical_vote.py、test_orchestrator.py、test_chapter_bible_reconcile.py、
fake_llm.py（:107,155 假 LLM JSON 含 type）。

## 硬編碼字面量清單

store.py:23-30 常數、:60 預設、:151 成員判斷；extractor.py:177 預設；
analyzer.py:499 TYPE_PERSON；prompts.py:781 枚舉字串。

## LEGACY 決策軌跡

secondary 受控詞表方案已於 2026-08-25 被主上否決，改自由文字（見 design.md）。
