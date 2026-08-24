# 研究：書級風格欄位 → 下游 prompt 資料流（2026-08-24 @explorer 實測）

## 生產與儲存

- 生產：`Analyzer.analyze()` analyzer.py:443-468 產 9 欄位；schema 在 prompts.py:489-497（ANALYZER_SYSTEM）
- 書級歸並：`vote_merge_style` analyzer.py:823-863
- 儲存：`state/<book>/analysis.json`（runstore.py:166/378 load_analysis）；章級證據在 `chapters/chN.json`
- 章摘要 digest：**不在 analysis.json**，在 `chapters/chN.json meta.source_digest`（synopsis.py:22-34 `digest_chapter`，fast tier ≤200 字，輸入 source_text[:8000]）

## 消費 hop 現況

| Hop | 現況 | 證據 |
|---|---|---|
| 段落翻譯 | YES（$style） | translator.py:36-62、orchestrator.py:4592-4599 |
| Polisher | YES | polisher.py:313-328、orchestrator.py:4688 |
| ReviewFixer | YES | review_fixer.py:226-244、orchestrator.py:3606-3619 |
| 取證 Review Agent | 部分（book_context 工具可取 style_guide/book_synopsis/chapter_digest） | review_evidence.py:318-336 |
| 基礎 Reviewer | NO | reviewer.py:68-76 |
| **標題翻譯** | **NO** | orchestrator.py:2738-2751、title_translator_user prompts.py:437-445 |
| **glossary 抽取** | **NO** | extractor.py:142-151 |
| content_rating | **死欄位**（零消費） | style_brief 不含它 |

## style_brief 全文（analyzer.py:894-922）

genre/tone/style_guide → narration/pacing/register/dialogue_style/rhetoric（缺則跳過）→ 角色表。content_rating 加插點：genre 塊後。

6 個消費方：orchestrator.py :1115 / :1252 / :1289 / :1340 / :3553 / :4688。

## 標題翻譯時序（digest 注入可行性）

- digest 生產：`_build_understanding` orchestrator.py:1228-1293，翻譯開始前全量跑 `_map_chapter_evidence`（:1330-1359），冪等
- 標題翻譯：唯一呼叫點 :1153-1154，條件 `if not store.pending_chapters()`——全書譯完後執行
- 結論：標題翻譯時 N±1 digest 必然可用；`book_understanding` 關閉時全空串 fallback（:1236-1238, :1282, :3016）
- 實測該書（全裸日常）15/21 章有 digest（6 章為空章/舊資料）

## title_translator prompt 簽名

- SYSTEM prompts.py:422-435：佔位 `$src_label $tgt_label $n $punct_rule $pragmatic $ja_pragmatic`
- USER prompts.py:437-445：佔位 `$glossary $n $numbered_titles`——需新增 `$style` `$digests`
- 批次：≤40 條/批、≤4000 字符（orchestrator.py:2725）

## glossary 抽取注入路徑（三層穿透）

orchestrator.py:3276-3312 `_extract_batch_glossary` → `extract_and_store`（extractor.py:263-274）→ `extract`（:142-151）→ `glossary_extractor_user`

另一入口 `Analyzer.seed_glossary`（analyzer.py:470-531）書級種術語——本任務不動。

## glossary 匹配機制（本任務不動，僅背景）

- 純字面匹配：source_matches_text store.py:130-142、terms_in :570-590
- `_SOURCE_ONLY_TYPES`（store.py:30）：稱謂/敬稱/口癖/固定表達僅完整 source 匹配
- `_MAX_TERM_LEN=64`（store.py:32）SSOT 鍵約束（LLM 輸出保護原則許可例外）
- 術語生產時已有語域指令：prompts.py:486「校園小說稱呼用『同學/學長』」——概念已半實現

## LSP 既有錯誤（非本任務引入）

- tests/test_run_polish.py:20 Import "typer.testing" unresolved
- trans_novel/pipeline/orchestrator.py:2120 sampling_terms 參數型別
