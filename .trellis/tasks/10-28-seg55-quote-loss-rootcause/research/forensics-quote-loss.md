# 法證報告：引號漏失的真實根因（2026-10-28，免 LLM 實測）

## 結論（一句）

**引號不是被下游洗掉的：漏失段的 94.5%（295/312）在 Translator 的原始回應裡就沒有引號。**
另有一層独立缺陷：舊 `postprocess` 把全書 「」 一律轉成 “”，使「保留到落的引號」也全部非台灣正典。

## 實測數據（可重現）

對象：`state/…_All.good_v13`（含 `merged/llm_pairs_*.jsonl` 193 檔）與正式語料 `state/…_All`。

| 測量 | 結果 |
|---|---|
| 正式語料全書：源文含「 的段 | 3015 |
| 譯文含「 的段 | **0** |
| 譯文含 “ 的段 | 2761 |
| 譯文完全無引號的段 | **254** |
| 章內「 與 “ 混用 | 0（無混用） |
| `polished=True` 的段 | **0**（全書從未经潤色遍） |
| good_v13 同口徑漏失段 | 312 |
| 可对位的 Translator 原始回應 | 6335 條 source→translation |
| merged log 裡 Polisher 呼叫 | **0** |
| good_v13 書 `reviews/`、`applies/`、`rounds/`、`qa/` | 不存在（無 review-fix／apply 寫入者） |

### 漏失段根因分類（按原始回應對位）

| 分類 | 段數 | 說明 |
|---|---|---|
| B：Translator 原始回應即無引號 | **295（94.5%）** | 翻譯端不合規，非下游問題 |
| A：原始回應有引號、落盤沒有 | 17（5.5%） | 見下方拆細 |

A 桶拆細（逐段 `file:line` 級樣本）：
- **字形轉換誤判 13 段**：`『』→‘’`、`」→”`（舊 postprocess 規則所致，實則仍有引號）。
  例：`ch11.json` seg144 raw `『一個女主角都捨不得』` → tgt `‘一個女主角都捨不得’`；`ch11.json` seg119 raw 结尾 `」` → tgt `”`。
- **真下游消失 4 段**：`ch17.json` seg43/seg45、`ch19.json` seg66、`ch3.json` seg1135。
  這 4 段 tgt 措辭與 raw **不同句**（例 raw `「啊、啊……是啊，確實在做呢」` vs tgt `啊，是啊……確實是那樣。`），
  屬後續**重譯**覆蓋，非同一次輸出被洗；日誌比該次落盤更舊。標 `[INFERRED]`（缺當時重譯日誌）。

## 對先前假設的推翻

| 原假設 | 實測結果 |
|---|---|
| 「seg55 起一大片對話段掉引號，seg1-54 還有」 | **不成立**：當前的正式語料全書 0 段含「，沒有 seg55 邊界；seg50/54/55 的 `「` 只存在於 `v6_bad` 舊快照 |
| 「seg55 是對話段」 | seg55 源文 `スーツもネクタイも…` 為敘述，本就不該有引號 |
| 「polisher / review-fix / postprocess 把 「」 洗掉」 | 全書 `polished=False` 且 `Polisher` 呼叫 0 次、無 reviews/applies 目錄 → 該路徑未參與；postprocess 只做字形轉換，不刪引號 |
| 「語料不足以定位階段」（昨日 research 結論） | **已被推翻**：`merged/llm_pairs_*.jsonl` 可按 `[i] 源文` 與 `translations[i]` 逐批對位，足以定位 |

## 可重複法證方法（建議入 spec）

1. `merged/llm_pairs_*.jsonl` 每行是 `{"request": {...}, "response": ...}`；`request.stage` 直接標示階段
   （實測本書 stage 分布：`GlossaryExtractor` 314、`Translator` 155、`Analyzer` 94、`AnnotationAligner` 15、`Synopsizer` 16、`title_translate` 1）。
2. 對位法：從 user prompt 以 `re.findall(r"\[(\d+)\] ([^\n]+)")` 取批次源文序列，
   與 `json.loads(response)["translations"]` **等長對位**（本書 155 批全部等長成功）。
3. 判讀順序：先比 raw 回應引號集合，再比落盤 target；两者皆無 → 翻譯端；raw 有 target 無 → 下游。
4. 陷阱：判「有無引號」必須測全集合 `「」『』“”‘’"'`，只測左引號會把 `」`-only／`‘’` 誤分類
   （本次第一輪就跑錯，修好後 A 桶從 7 變 17）。
5. 注意日誌可能比 target 舊（段被重譯過）：raw 與 target 句子不同即屬另一輪輸出，不可當同鏈證據。

## 待決（修補策略，未定案）

- 確定性補引號（postprocess 級）：源文為整段對話（`^「…』$`）且譯文完全無引號時補 「」；行內詞語級「恋バナ」型不動。
- 重譯該 254 段（花 LLM）。
- 加強翻譯端合規／審校標點閘（防未來新增漏失）。
