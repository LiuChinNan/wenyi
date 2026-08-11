# PRD — 用 HanLP 句/段分割替代字數分段

## Goal
將翻譯粒度（翻譯網格）下探到「句子（stance）」層級，以 HanLP 句子分割（EOS 模型）做源文切分，取代/補強現有的「字數閾值 + 標點 regex」分段。

## Background（證據）
- 現有切分三層（explorer 報告）：
  1. reader 按標題/空行分章分段（`text_reader.py:40-84`）
  2. 超長段按句末標點 regex `_SENT_SPLIT = re.compile(r"(?<=[。．.!！？?…\n])")` 拆（`segmenter.py:25,47-66`）
  3. 批內按 `max_chars_per_batch` 字數貪心打包（`segmenter.py:147-166`）
- 切分依據是**字數 + 標點啟發式**，非語言學句邊界。
- HanLP runner（`runner.py:19-22`）只載 MTL 模型、只出 tok/pos/ner，**無 SENT/EOS 組件**，故目前無法直接拿句界切分。
- HanLP EOS 模型（`eos.html`）：zh 有 `UD_CTB_EOS_MUL`（UD2.3+CTB9）；ja EOS 模型待確認（eos 頁截斷未見，設計階段需補抓）。

## Requirements（待設計確認）
1. 提供 config 開關啟用 HanLP 句子分割（見 `nlp-config-params` 任務的 `token_eos`）。
2. 加載 EOS 模型（zh: `UD_CTB_EOS_MUL`；ja: TBD），從 HanLP 輸出取得句子邊界。
3. 源文切分優先使用語言學句界；模型不可用/失敗時 fallback 到現有 regex。
4. 翻譯網格以句子為最小單位（「stance」），而非字數塊。

## Open Questions（設計階段回答）
- ja 用哪個 EOS 模型？是否可從 NPCMJ MTL / 其他取得句界？
- 句分割與現有 `max_chars_per_segment` 如何共存（硬上限仍保留？）
- 是否影響 glossary 抽取 / review 對齊（句級 vs 段級）？

## Acceptance Criteria（草案）
- [ ] config 啟用後，源文按 HanLP 句子邊界切分（非字數）。
- [ ] 模型不可用時自動 fallback 現有 regex，行為不退化。
- [ ] 翻譯輸出網格粒度為句子級；對齊保證（等長/批內）不破壞。
- [ ] 新增離線/單元測試覆蓋句分割路徑 + fallback。

## 依賴
- 需 `nlp-config-params` 任務先提供 EOS 模型選擇與載入基礎。

## Deferred from r18-register-keep oracle review（2026-08-10, session `ora-1`）
- **D6 — sentence boundary 作為 source analysis 的第二投影**：句界是同一源文分析的第二個投影，不是新狀態。本 task 擴展 sidecar record 的 sentence-boundary capability；由 ingest 在 source digest 對應時消費，邊界變化觸發 analysis 重建；保持 `Document→Chapter→Segment` 對齊。
- 依賴：`r18-resume-nlp`（sidecar 契約 owner）先定型 record + digest。
- 來源：`ora-1 / ses_0141ffbceffea8NLYkaHmZNSDI`。

## Note
- 複雜任務：start 前需 `design.md` + `implement.md`。
