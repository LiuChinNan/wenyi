# pipe_p1（那些年 epub）LLM 請求冗餘審查 — 2026-10-22

快照：`llm_request_logs.jsonl` 8274 行 = 4137 對 request/response（request/response 成對相鄰，key 區分：`messages` vs `content`）。
審查過程：第一性原則（回到「為何這個請求存在」）+ 對抗性審查（每一條冗餘宣稱都先找反例/已在修的證據）。

## 結論（先答）

1. **歷史最大冗餘已由 code 側修復**：10/20 之 48% 冗餘（fallback 重投風暴）→ 10/21 24% → 10/22 **2%**。修法 = B2 封頂（`analysis.json` 記 `merge_fail_streak`，同 digest ≥2 次失敗即停投 LLM，見 `understanding.py:1591-1610`）。今天 `bible_remerge_capped` 事件 299 次生效中。
2. **計量是瞎的，快取是活的**：`usage.json` cache_hit_rate 全 0.0。實測 vLLM `/metrics`：`prefix_cache_queries_total` 34.8M tokens、`prefix_cache_hits_total` 23.35M → **實際命中率 67%**。vLLM `/v1/chat/completions` 實測回傳 `prompt_tokens_details: null` → `_openai_compatible.py:140-146` 讀不到 → 計量恆 0。**bug 在計量不在快取**。
3. **結構性最大負荷**：Translator 每批 prompt 由全量術語對照表主導 —— 10/22 351 個請求、user 共 32.2M 字元，其中**對照表 31.0M（96%）**，平均每請求 88k 字元對照表、待譯段落僅 ~2k 字元。因 67% 前綴命中，算力已被伺服端回收大半，但 KV 佔用、尾部 33% 重算與 prompt 體積仍可由「按批過濾」壓低。

## 證據明細

### A. 逐日請求冗餘率（同一 stage 相同全部 messages hash）
| 日期 | requests | distinct | 冗餘 | 備註 |
|---|---|---|---|---|
| 10/20（舊碼） | 1590（全 Analyzer） | 823 | 48% | 同「老陈」vote_merge prompt 18 次重發（07:39–17:00），每次 response 均不同 |
| 10/21（B2 上線日） | 176 | 134 | 24% | |
| 10/22（今天，跑 translate） | 1105 | 1081 | 2% | 剩餘為 tenacity 級 408/5xx 重試（×2–4） |

10/20 每次重發間隔 25–40 分鐘且漸增 —— 是「R3 fallback→retryable→下輪重投（digest 不寫）」的輪替節奏，不是秒級 retry。

### B. 全量請求行級重複（static/partial 重複，line-hash 逾 60 字）
- Translator：重複 35.4M 字元，均 71.4k/req（對照表 + 角色 roster「x2711 行」+ 梗概 + 樣板 NER 規則）。
- GlossaryExtractor：重複 13.9M，均 17.6k/req。
- Analyzer：重複 22.0M，均 7.8k/req（聖經 roster + 雙語政策樣板）。
- 註：他們並非都白費 —— 伺服端 67% 前綴快取回收了大半；真正的浪費在「尾部 33% 重算」與尖峰 KV。

### C. 運行環境翻案
- 實際 runtime config = repo 根 `./config.yaml`（非 `trans_novel/config.yaml`）：provider=openai-compatible → `http://localhost:18001/v1`（ssh tunnel → 192.168.50.127:18000 vLLM），模型 **Huihui-Qwen3.5-27B-abliterated-NVFP4**（max_model_len 180k）。
- `trans_novel/config.yaml`（deepseek 設定）不是本跑所著用的檔。

### D. GlossaryExtractor 結構
792 請求 / 18.1M 字元，user 內含全量【已有對照表】＋批源文＋規則；與 Translator 同批同章節語境 → 天然可合併（見建議 R3）。

## 建議合併/刪減清單（按 ROI）

- **R1（成品，僅掛帳）**：B2 封頂已修 10/20 風暴；若再拆，考慮在 fallback 時把 `known_names` 差異提示注入 prompt（降低 229:180 的 fallback 率），但屬品質調優非冗餘。
- **R2 計量修復（小改）**：`usage` 取 `prompt_tokens_details.cached_tokens`（vLLM 目前回 null）→ 改讀 `/metrics` 的 `vllm:prefix_cache_*_total`（ssh tunnel 同端口）寫入 `usage.json cache_hit_*`。否則成本/續跑判斷全部低估快取貢獻 67%。
- **R3 對照表按批過濾**：`已有對照表` 只 render 批內 source 字面命中的 terms + 上限 cap（如 50 條），其余走既有 glossary 表外鍵。預估 Translator prompt 體積 −80%以上；前綴快取可能略降（命中序列變短）→ 建議 A/B 實測吞吐再定。
- **R4 render 去重**：同一請求內對照表含叢重複行（小傑/林穎兒/丁依彤 aliases 各出現 2×）→ `_render_accumulated` / glossary render 端叢集去重。
- **R5 同批兩請求合併**：Translator + GlossaryExtractor（同批同源文同語境）併成單請求輸出 `{translations, terms}` 雙鍵。省 ~1 請求/批與源文重送。風險：輸出截斷（今天 `llm_truncated` 2 次）； Translator 潤色契約（等長回填）也使雙鍵輸出風險加大 —— 若 R3 已做，R5 價值降級，先不動。

## 對抗性檢查（反例清單）

- 「18 次重複 = 同批 18 投」的假說被 B2 封頂 + 時間標記反駁；證據確立為 fallback 重投鏈。
- 「DeepSeek 前綴快取沒開」假說因 `./config.yaml` 翻案 —— 讀錯設定檔；正解：vLLM 在跑、快取 67%。
- 每批 88k 對照表不能光看字元就砍：前綴快取使重算只佔 33%，砍表要先實測吞吐再定（金線：pipelines 仍卡消進度優先）。

## 待確認/未驗證
- vLLM 版本是否支援在 OpenAI response 內嵌 `cached_tokens`（新版有可能，server 目前為 null → 需確認 vLLM 版本 disarm R2 方案選型）。
- 現跑 translate 管線（PID 73310）仍未跑完 —— 任何 code 改動建議等跑完再出。

---

# 二輪深查（2026-10-22 深夜）：多請求合併為 batch op 的可行性

追問原文：「can multiple requests be merged into one to do batch ops?」

以全量 4137 請求按「system prompt 頭 70 字 + user 結構」重新分類（覆蓋 9/27–10/22），各大類的請求數/字元量如下（user 字元 ÷2.3 ≈ tokens）：

| 分類 | 請求數 | user 總字元 | 說明 |
|---|---|---|---|
| vote_merge_character（角色投票合併） | **2015** | 43.2M | 每叢一請求，71 叢 × 多輪 fallback 重投 |
| vote_merge_term（術語投票合併） | 601 | 3.6M | 每多章術語一請求 |
| 統掃/樣章（chapter digest+scope） | 192 | 12.1M（均有 ~63k，其中最大 192k） | |
| GlossaryExtractor | 792 | 14.9M | 每翻譯批一請求 |
| Translator | 496 | 37.0M | 每批一請求（1800 字/批） |
| **canonicalize_sources**（canonical 歸一提案） | **79** | **10.3M（均 ~130k）** | 每次帶**全量** canonical manual map 124k + 全量 glossary aliases 38k + sampling 24k |

## M1 canonicalize 全 corpus 每次重送（最高熱）[強實證]

`understanding.py:1303` 呼叫 `canonicalize_sources`；`analyzer.py:1697-1718` 把 `existing`（全 canonical.json，**124k chars**）、全 glossary aliases（38k）、sampling（24k）整包塞進 prompt；`char_sources`/`term_sources` 雖已只送未映射+retryable 名單，但 corpus 固定 185k chars ≈ 80k tokens 級的重複重訓。
- 79 次呼叫共 10.3M chars ≈ 4.5M tokens；時間戳顯示與 fallback 輪綁定（今天 01:48→02:39→05:36×3→14:04→14:10→14:11）。
- **疑似 race bug**：`2026-10-22T05:36:25/39/54` 三連同文（24 秒內 3 次）；`14:10:54`/`14:11:12` 相隔 18 秒同文。同輪 reconcile 無鎖 → 多 thread/wave 重複觸發 canonicalize（雙倍冷卻的 LLM 消耗）。
- 合併/瘦身方案：
  1. delta-only prompt：`existing` 內只送「與 delta raw 名單相關」的簇＋manual 全集（manual 是少量待保護名，可單獨分層）；人力校確認為 manual 條目不會被 LLM 改，本就可用**本地映射**打頭陣（LLM 前先 Python/Pinyin/字形正規化匹配），LLM 只收剩下的硬骨頭。預估單請求 185k→15-30k chars（−85%）。
  2. per-reconcile 單飛閘（1.0 秒級 key lock 或 in-flight key 查表）消除同輪重複請求。
  3. 結果落 canonical cache：`(chunk of manual map 的 hash)` 變更才重觸發。

## M2 vote_merge_character 批合併（最大請求數類）[強實證]

每叢一請求：system 5.1k +【全書風格基準】+ 政策尾 ~12k chars 固定板 × 2015 calls；completion 均值 3.4k tokens/呼叫（usage.json Analyzer 2.85M tokens ÷ 834），其中 thinking floor 每呼叫重付。
- 批化設計：8-12 叢/請求、輸出 `{"characters":[{...},"conflicts":[...]]}` keyed-by-canonical、逐叢 `canonical`＋evidence 區塊嚴格隔離；落對請求數 2015→~180，固定板/thinking floor 節省一道數量級（16.5M chars prompt + 大部分 2.85M completion）。
- 契約衝撞：`scripts` 端大量 downstream 測試以單叢 JSON 驗證（`_unwrap_single_item_shell` 等）→ 批化需要新的 parse + 逐叢 assert 條數；風險「叢間互抄 aliases」→ prompt 明令 + 驗證 gate（source 必須命中請求叢之 canonical 名之一，不然 per 叢 fallback 不影響其它叢）。
- 折衷（小改）：只把**同輪 fallback 的叢**打包成一個修補請求（fallback 頻率今天 180 叢），主 merge 維持單叢。

## M3 vote_merge_term 批合併 [強實證]

601 requests · user_avg 5.9k；同 M2 機制批 10-20 詞/請求 → 請求 −90%，固定板省 ~2.2M chars。術語 merge 收斂語意簡單（source/target/reading/type/note），批化風險低於角色。

## M4 Translator 批距 ×(GlossaryExtractor 去側支) [INFERRED + 程式碼已證]

- `segment.max_chars_per_batch: 1800`（config.yaml:71-73）→ 474 次呼叫分攤每次 ~38k tokens 對照表前綴。批距 3600-5400 → Translator 請求 −50~66%；R4 半批補救 blast radius 需實測品質（`translator.py:254-361` 的 align/半批機制已存在）。
- GlossaryExtractor 792 請求/18.8k user：批次提取與 Translator 同源文 — 正宗合併為雙鍵輸出（R5）或章級提取（understand 統掃已讀同章源文，證據抽取可零源文成本吸收）。**新增發現**：canonicalize 的 M1 修好後，術語叢 source 主要來自 extractor；若併入統掃，extractor 側支可整段退役（792→0，省 6.5M tokens 級）。

## M5 併請求 ≠ 併成本的全局校正 [COMPUTED]

伺服端 prefix cache 已回收 67% 查詢 token —— 合併請求的真實節省主要來自：
1. **thinking floor × 每呼叫重付**（cheap tier reasoning_effort=low 但 Qwen3.5 thinking:true，Analyzer 均 3.4k completion tokens/呼叫）；
2. 每請求固定板（系統/風格/政策）在 cache 失效窗內的重算尾巴；
3. HTTP/排程/限流摩擦（今天 llm_retry_wait 29 次）。
→ 批合併最大的實質回報 = M1+M2+M3（thinking floor 折半到折十分之一），Translator 批距（M4）次之，看快取是否可維持。

## 建議落地次序
1. M1-2 race 閘（當天就撞見 5 次重複送）—— 小改，穩賺。
2. M1-1 delta-only canonicalize（含 manual 本地映射預適配）。
3. M3 術語批合併（低風險試金石，先於 M2 驗收批化 parse 契約）。
4. M2 角色批合併（fallback-only 折衷先行）。
5. R2 計量修復 + M4/批距（等本輪 translate 跑完後 A/B）。

---

# 三輪深查（2026-10-22 深夜）：為何不「在 project init 一次合併」？

## 假設 A 驗證：粗糙初掃 → 二次限制邊界 = 因果依賴，不是品味 [強實證]

- `preparation.py:220-223`：init 只分析 3×2800 字樣章 → 產風格基準 + `seed_glossary`（粗種子）。
- 逐章統掃吃 `book_brief` + **wave 起點的 known_context 快照**（`understanding.py:364-365`）——後章分析受限於前章結果。
- GlossaryExtractor docstring：`每翻完一章，从"原文+译文"抽取…依据实际译法入库`（`extractor.py:1-7`），且**確定性驗證：target 必須命中譯文**（`extractor.py:211`）、`用首次译文校准候选译名`（:268）——二次 pass 的邊界=翻譯產物本身。
- canonicalize 需要完整 raw 名集合（含全部未映射+retryable），init 時根本不存在。

結論：**跨階段合併被因果序擋死**（統掃→canonicalize→bible→translate 的序）；可合併的只有「同依賴階段內的相鄰請求」。這是過去已做過 fórm：統掃把 digest+analyze 併成一請求，就是同階段內的先例。

## 假設 B 驗證：各 M 線的 stop-merge 理由逐條清點

| 別 cod | stop-merge 理由 | 可否忽略 |
|---|---|---|
| **M1 canonicalize** | (a) corpus 為邊界上下文，delta-only 語意上不能全砍；(b) manual 條目不可改的守門契約（雙軌 master 防護，2026-10-22 guard）；(c) race 未修前先合併會放大 blast radius；(d) **prompt 動變區在前（char_sources/term_sources 先渲染、124k corpus 在後）→ prefix cache 被連鎖 hash 廢掉**（`CANONICALIZE_USER` 模板序實證） | (a)(b) 不可忽略——corpus 保留，重排即可；(c) 先修 race（純賺）；(d) 這不是「阻止合併的理由」，是「阻止快取的理由」，佈局重排 = 純賺 |
| **M2 角色批合併** | (a) 叢間互抄 aliases 的品質風險（歷史實證：「与野。波多江」拼垃圾；identity 欄位本就禁投票因 union 垃圾）；(b) 批失敗 blast radius 大（Agent 契約：單 fail 回退預設值不斷線，批化後 K 叢齊摔）；(c) byte-identical 測試/prompts 契約面改動面大 | (a) 不可完全忽略 → 折衷：fallback-only 批+逐叢 salvage+count assert；(b) 需局部 salvage；(c) 成本高但一次付清 |
| **M3 術語批合併** | (a) 測試契約改動（小）；(b) 失敗 blast radius（中低，術語語意單純） | 基本可忽略 → 先行試金石 |
| **M4 批距/extractor 併合** | (a) 對照表隨批演進是因果（後批受益前批譯名校準）——批距加大只變粗不破壞；(b) 批失敗半批/重試機制 blast radius；(c) chunk/恢复 granularity 變粗；(d) KV 佔用上升（單 GPU vLLM 180k window、併發 2） | (a)(b) 部分可忽略（需 A/B）；(c)(d) [INFERRED] 需實測吞吐，不是硬理由 |
| **R5/雙鍵（translator+extractor 同請求）** | extractor 的 target 校準依賴**該批譯文** → 同請求雙鍵在因果上成立；但等長/計數契約+截斷風險+failure coupling | 部分可忽略（技術上可行），品質契約需逐刊 |

## 不變定律（跨所有 lane 的硬理由）

1. **因果序**：書 > 180k window、merge 需全量證據、extractor 需譯文、canonicalize 需全 raw 集 —— init 一次大合併物理上不可行。
2. **byte-identical/idempotent 契約**：digest 驅動、動態上下文刻意排除於指紋外防 cascade —— 批化不得破壞落盤不變性。
3. **LLM 產出不得因長度丟棄**：批化加大輸出 → max_tokens=100k 已證足夠，但要防截斷型丟失。
4. **thinking floor 是真紅利**：cache 吃掉 67% 查詢算力，併請求的實質收益主要在 thinking/固定板尾/摩擦 —— 因此 M1 佈局重排 + M1 閘最香，M2/M3 的批化是第二波。
