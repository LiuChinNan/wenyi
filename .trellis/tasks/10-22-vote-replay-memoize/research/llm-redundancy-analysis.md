# LLM 請求冗餘分析（2026-10-22，實證）

資料：`state/那些年_属于我的校园女神_改写/llm_request_logs.jsonl`（6,534 行 = 3,268 請求 + 3,267 回應）、`events.jsonl`。

## 總量

- 總請求字符 80,580,255；11 個 run session（gap>10min）。
- **位元組級完全相同重複請求：909 / 3,268（27.8%），浪費 16,771,537 chars（20.8%）**。
  （完整 payload md5 含 stage/tier/json_mode/max_tokens/messages，非弱 hash。）
- 其中 **868 條發生在同一 run 內**；跨 run 僅 41 群 → resume/manifest 續跑機制正常，燒錄是 run 內行為。
- Stage 分佈：Analyzer 2,805、Translator 278、style/其他 147、AnnotationAligner 36、lang_detect 4。

## 最大重複群（實測）

- 同一 payload 重發 **18 次**（`老陈` vote merge 請求，user 長 7,165 chars，系統提示 5,099 chars）。
- `bible_character_vote_fallback` 事件 1,505 次 / 3,267 回應（≈73% 重複率遠高於任何合理失敗率）。
- `bible_remerge_capped` 137 次（B2 封頂偶爾剎住）。

## 根因鏈（file:line）

1. `老陈` 簇：master=`老陈`，sampling base.source=`肥宅陈`。LLM 回 `"source": "肥宅陈"`
   （回應 ts 2026-10-20T07:39:41，實測）。
2. `trans_novel/agents/analyzer.py` `vote_merge_character` 內
   `source_mismatch = ... not _source_matches(llm_source, source)` ——
   `_source_matches`（analyzer.py:221）只做 NFKC+zhconv 字形正規化，
   **不認 cluster aliases、不認 base.source** → 整個回應判死 → `fallback_out`。
3. `trans_novel/pipeline/understanding.py:1761-1764`：fallback canon 的 digest 被
   刻意 pop（R3 follow-up：失敗不推進指紋，下輪重試）。
4. 輸入未變 → digest 相同（merged 事件 digest 恆為 `2ea9acb8…`）→ 逐章增量 reconcile
   重發同一請求 → 同一門檻再死 → 環。
5. 實證：`analysis.json` `characters_digest` 57 鍵中**無 `老陈`**（指紋永沒落盤），
   而 events.jsonl 同一 digest `merged` 記錄 30+ 次（10-20 07:39 → 10-22 05:37）。

## 附帶冗餘（memoize 直接吞掉）

- AnnotationAligner ×27 群重放、lang_detect ×3、Translator ×2（strong）。
- per-chapter analyze 已走「統掃」合併（digest+analyze 1 請求），無明顯批次空間。

## 成本語意

- 每 1 條重放 ≈ 12–15k chars input（cheap tier）。
- 修根因 A 後估計 vote 請求 → 接近 unique 簇數 + 真增量；
  memoize B 對任何未來 gating bug 額外免疫。
