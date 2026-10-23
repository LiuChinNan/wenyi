# Implement Plan — LLM 重複請求修復

對應：`prd.md`（需求/驗收）、`design.md`（技術設計）、research 三輪報告。
執行規約：**串行 dispatch（一次一個 agent）**、prompt 改動不新增專門單元測試（既有回歸測試守衛）、
LLM 輸出不得因長度丟棄、停任何 translate 輪跑動中即不重啟管線。

## 順序（風險序：先零語意風險小改 → 批合併試金石 → 折衷批）

### Lane 1 — M1a race 閘（小改，穩賺，最優先）
- [x] **證據閘（先於編碼）**：核對 `set_replay_cache` 三呼叫點是否同 process 同 instance；grep canonicalize→agent→client 全鏈確認無旁路 client；判定樹 → 異構統一走 runtime.client / 跨進程則 ROI 預期重設並記 research。
- [x] `trans_novel/llm/base.py`：in-flight coalescing（Event 訊號 + only-success 可回放；waiter 逾時逸出後 loop 重入，禁遞迴；put 先於 ev.set()；事件 `llm_inflight_coalesced`）。
- [x] `understanding.py` `_reconcile_bible`：同輪 canonicalize 單飛閘（in-flight → 復用提案）。
- [x] 測試：`uv run pytest tests/test_llm_inflight_coalescing.py`（新測試檔，確定性邏輯）+ 既有 replay/echo-guard 測試全綠。
- [x] 驗收對照 prd AC#1。
- [x] trellis-check（**inline 執行**——sub-agent 三次 model unavailable，deviation 紀錄見 research/lane1-check-report.md；找到並修 2 處併發缺陷：base.py pop identity guard、understanding.py 註冊 TOCTOU 雙檢鎖）

### Lane 2 — M1b prompt 穩定區前置重排（canonicalize + 單叢 voteMerge 模板）
- [x] `trans_novel/agents/prompts.py`：`CANONICALIZE_USER` Section 序調為 穩定區(existing → aliases → sampling)在前、delta(char_sources → term_sources)最後；**同步重排 `VOTE_MERGE_CHARACTER` / `VOTE_MERGE_TERM` 單叢模板**（穩定區在前、canonical+evidence 最後）——2015+601 請求類的最大紅利。語意零變化。
- [x] 跑 canonicalize 相關既有測試（byte-identical/子串）；無 pin 順序的測試需更新（`test_style_vote.py` 兩處 `assertIn` pin 的是 VOTE_MERGE_TERM_USER 的「称呼习惯/同学/学长」內容子串，非順序，原樣通過）。
- [x] 驗收對照 prd AC#2：三模板重排後輸出含全部原有 Section（穩定區先、動區最後）；`test_canonical_vote` + `test_evidence_merge` + `test_chapter_bible_reconcile` 128 例、`test_style_vote` 22 例全綠；ruff 全綠；渲染冒烟斷言通過（無裸占位符）。

### Lane 3 — R4 glossary render dedup
- [x] 定位渲染函式：`trans_novel/agents/prompts.py:render_glossary`（translation/understanding/consistency/polisher/reviewer/translator/extractor 七呼叫點共用，渲染層一次涵蓋）；依 source dedup 保留首現（首現行 conflict 標記保留）。
- [x] 測試：`tests/test_glossary_agents.py` 新增 `TestRenderGlossarySourceDedup` 3 例（同 source 保留首現 / conflict 語意保留 / 空表與相異 source 不變）+ glossary 既有測試全綠（159 passed）。
- [x] 驗收對照 prd AC#3 ✓（主 session inline 實作+檢查；小於 20 行單檔改動，依角色分工不走 sub-agent）。

### Lane 4 — M3 vote_merge_term 批合併
- [x] `analyzer.py` 新批路徑 + config `bible.term_merge_batch_size`（0=關閉回退單詞路徑）；穩定區前置。
- [x] max_tokens 隨批放大（N × 單詞下限量 512 + 餘量 1024；`llm.max_tokens` 帳面為上限）。
- [x] parse：count assert / 缺詞壞 JSON → 單詞 fallback（不連坐）；B2/R3 語意修正——批階段加入 fallback 清單的詞在單詞重試成功（未再 append）時移除，避免誤寫 fail 字段 / 誤 pop digest。
- [x] 測試：`tests/test_term_merge_batch.py` 11 例（批 parse + 逐詞 salvage + 整批壞 JSON 回退 + batch_size=0 等價 + max_tokens 隨批放大/帳面上限）；既有 terms/canonical_vote/evidence_merge/glossary/chapter_bible_reconcile 全綠（199 例）。
- [x] 驗收對照 prd AC#4（批合併消滅 601 次術語重複請求；601 → 31 次（601/20≈31 批，+回退單詞重試）；`term_merge_batch_size=0` 回退開關可即時關閉）。

### Lane 5 — M2 vote_merge_character fallback-only 批（**條件制**）
- [x] **Go/No-Go 閘裁定（主上視隨後確認）**：兩條件今日皆無法成立——(a) 批路徑真 LLM 品質未驗（舊輪 PID 73310 仍在跑舊碼）；(b) Lane 1-2 修復後的殘餘浪費分布需新輪 log 才可測。**依 design §6.1 停損規則：本 lane 留待下輪**（`batch_size` config 開關先驗 M3、下輪以新 log 重評）。
- [x] （閘未通 → 變更項全部不開工；fallback 叢批 prompt/parse/gate/salvage 設計保留於 design §5 供下輪直接動工）
- [ ] ~~**Go/No-Go 閘**：M3 實測無品質回歸（aliases 命中/回退率不劣化）+ Lane 1-2 後 fallback 重投仍是主要殘餘浪費。不滿足即跳過本 lane、留待下輪（記入 research）。~~（本輪裁定不通 → 以下變更項全數留待下輪）
- [ ] fallback 叢入批（6-12 叢/批）；主 merge 路徑不動。
- [ ] 驗證 gate：aliases/source 必須命中叢 canonical 名（復用既有白名單閘、無長度閘新約束）；count assert；批內局部 salvage。
- [ ] 測試：gate/salvage 單元測試；既有 character merge 測試全綠。
- [ ] 開工前 `ps -p 73310` 核驗舊輪是否仍在跑；跑完前不重啟管線。
- [ ] 驗收對照 prd AC#5。

### Lane 6 — R2 usage 計量註記（stretch，可跳過）
- [x] usage_summary docstring 增註（base.py）：cache_hit_rate=0.0 為本地計量缺口、真實值以 vLLM `/metrics`（vllm:prefix_cache_queries_total/hits_total）對拍；`prompt_tokens_details` 回填時本地計量自動生效。不改 schema、無假數。
- [x] 驗收對照 prd AC#6 ✓（主 session inline；ruff 將隨收尾全套 pass 覆核）。

## 附加修復（主上指令「fix all found testing error」，inline 執行）

- [x] **根因定錘**：`tests/test_docx.py` ×2 + `tests/test_term_type_guide.py` ×1 為 **commit `f34af38`（09-03）意外回退**的 docx CLI 接線——968059a 已落地 `--format docx` 接受 + `${'$'}.docx` 輸入默認出 docx + test_cli 拒收錨點改 `xml`，f34af38 重構時連 cli.py 的 allowed 集合、`_resolve_output_format`、help 文字與 test_cli 錨點一起刷回舊態（assemble 層 docx_writer 完好存活，僅 CLI 閘失守）；`_TERM_TYPE_GUIDE` 亦缺白名單 8 類型（LOC/DATE/TIME/CARDINAL/ORDINAL/PERCENT/MONEY/QUANTITY，白名單擴充時漏改——08-28 已記過同型教訓）。
- [x] 修復：cli.py 恢復（allowed+docx、`_resolve_output_format` docx 預設、兩命令 `--format` None 預設+help）、tests/test_cli.py:921 錨點 docx→xml、`_TERM_TYPE_GUIDE` 補 8 行。
- [x] 驗證：定向 143 passed（test_docx/test_term_type_guide/test_cli）；**全套 2009 passed / 0 failed / 12 skipped**；ruff `trans_novel tests` 全綠。

### 收尾（全任務）
- [ ] trellis-check 全域 pass（所有 lane 完成後，最後一輪 full-scope）：`get_context.py --mode packages` → 加載對應 spec Quality Check → `uv run ruff check` + `uv run pytest` 全綠 → 對照 prd AC#7。
- [ ] Phase 3.4 前以 `code-review` skill 兩軸形式跨 review（Standards=.trellis/spec 契約、Spec=prd AC 對照），兩軸分離不混評。
- [ ] Phase 3.3 spec update（若有新教訓：in-flight coalescing 事件、批合併契約 → `llm-replay-and-echo-guard.md`/`canonical-dealias.md` 增補）。
- [ ] Phase 3.4 commit 提案（每 lane 一 commit 候選；**等主上確認才 commit**）。

## Validation 命令

```bash
uv run ruff check
uv run pytest -x -q
ps -p 73310   # 舊輪跑動中則不重啟該書管線
```

## Rollback

每 lane 獨立 commit 粒度 → revert 單 lane 即為回滾；config `bible.term_merge_batch_size: 0` 即時關閉批合併語意（不改碼）。
