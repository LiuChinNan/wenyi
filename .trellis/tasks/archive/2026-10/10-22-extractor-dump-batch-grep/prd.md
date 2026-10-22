# PRD：extractor glossary dump 子集化——驗證 + note 截斷（淘汰「舊 binary」前提）

## Goal 與前提演化（兩次採證反轉，見 research/dump-era-evidence.md）

1. 建案假設「須新寫 grep 過濾」——否：`extractor.py:353` `terms_in` 已上線（`3ecd9c2`，08-25）。
2. 二假設「132k 是舊 binary」——否：era 分層證明 10-22 live run 本身 med 32k / max 150k；
   過濾在跑但命中集佔全表 44%（1,291/2,903），大頭是 note 內嵌『本批出現於』引用（行均 ~117 字）。

**本任務定案交付**＝R1 note 截斷（槓桿 A，INPUT 側，LLM 輸出保護原則許可例外）＋三項回放驗收。

## 回放清單（一次重啟 `./pipe_p1.sh` 跑一章，全收）

1. **dump 縮量**（本任務）：新 run 的 GlossaryExtractor 請求（非待校准），切
   【已有对照表】塊量字數 vs 基線（中位 14.5k / max 132k，378 筆，19:00 前樣本）。預期中位降到 ≤2k 字級。
2. **aliases 硬規污染率**（`10-22-extractor-alias-surface-gate` 驗收）：新 extractor 回應逐條計
   aliases 是否為同批源文子串；目標污染率 <20%（基線 13 條 10 條污染）。>50% 觸發該案 stop rule。
3. **R1 前綴降載**（`10-22-batch-grep-prefix` 驗收 7）：translator請求 prompt 字數對照舊 run。

## Requirements

### R1（代碼變更，最小）：dump 行 note 截斷

`trans_novel/agents/prompts.py` `render_glossary`（:1420）note 參與渲染處：note 超過
24 字截斷補『…』。**僅影響 dump 消費端 prompt**；term 本體 note 在 db / 匯出保持全文
（LLM 輸出保護原則：輸出不受截斷，INPUT 截斷屬例外）。
先核 `render_glossary` 消費者名單（translator 若共用此 render 需分別對待——translator
prefix 供對照錨定，note 同樣可截，若同源改名或加參數由實作子代理依消費者清單定，回報）。

### R2（回放驗收，零代碼）

一次 pipe 重啟跑一章，收：
1. dump 塊字數 vs 基線（10-22 med 32k / max 150k；09-28 med 7.2k）——目標中位 ≤12k。
2. aliases 污染率（alias-surface-gate 驗收：<20% 過，>50% 觸發 stop rule）。
3. R1 前綴降載（batch-grep-prefix 驗收 7——translator 請求 prompt 字數）。

## Stop rule（goudi）

- 回放後 dump 塊仍 >10k 字級 → 查 binary 新舊與 `terms_in` 命中面，不先動碼。
- 提案重複既有條目率明顯上升 → 說明子集漏 anchor，回退方向＝**章級快照**（非全表），另案。
- aliases 污染率 >50% → alias-surface-gate stop rule 啟動（守閘升級提案）。

## Acceptance

- `research/replay-sizes.md` 落檔：三項數據 + 對照基線 + 判定（各項過門檻/觸發 stop rule）。
- 判定「dump 子集化已生效」後 archive 本任務；schema 例盤點另案排隊不變。
