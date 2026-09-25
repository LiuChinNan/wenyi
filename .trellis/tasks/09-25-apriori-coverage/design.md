# Design: quote-span 有序 2-item conjunction（09-25-apriori-coverage）

> CURRENT：規劃草稿；未授權實作；`task.py start` 前需使用者審閱。

## Decision

沿用父任務確定性、可解釋、唯讀、人審寫入契約，收斂首個 proof 為**本段同一 quote-span 內有序 2-item conjunction**：抽取只取每段 `「」` / `『』` 內字符（NFKC 匹配空間，保留平/片/大小假名原字形）；候選附位置角色（opening/inner/ending）；conjunction 為有序對 `(a before b)`，全域先驗唯一再實驗性 `min-2 distinct confirmed span anchors`，chapter roster 只作輸出過濾；與既有 decisive 衝突一律 abstain，不覆寫。next-segment 開頭 hint 列第二擴張，不進首 proof。

## Why

- 使用者五點（prd verbatim §四點細化 + §第五點）：per-segment 引號內字符、per-book Apriori-like、有序 list（a-b-c 方向可能不同）、輕小說 hint 傳統、next-segment 開頭亦可能有 hint；並授權由我方設計日語細節。
- 第一性：A（none 無命中）需新抽取/可見性，B（ambiguous 碰撞）需同 span 聯合證據；舊 cue 的 AND 組合不能讓空集變非空（fixture `「今日は天気がいいね」` PASS）。
- Inline 實證（`research/quote-span-ordered-inline.md` + `probe_quote_span_ordered_inline.py`）：whole 791 / direct 771 / span 771；baseline 402/384/29/1429；有序 mined 18、valid min-2 10、colliding 0（窄候選集內）；strict overlay promoted 15 / abstained 0，但前 8 例全為波多江秀一，屬偏態警訊，不作覆蓋已解決結論。
- 前輪 broad 小假名 CUT 與 `75/36` pair 數字維持 LEGACY；本輪只主張精確字形 + 有序位置組合的受限證據。

## 抽取與挖掘契約

1. **Quote-span**：每段在 NFKC 空間抽 `「.*?」` / `『.*?』` spans（`quote_spans`）；`is_direct_quote` 的整段 + nested『』不授權規則保留，外層「」內含『』轉述不歸屬外層標籤。多組 spans 以 `(span_index, offset)` 保序，同一標籤下視連續發話 habit，不拆多票。
2. **候選位置語義**：opening 錨 span 起始（如 `ん…/えへへ/はあ`），ending 錨 span 結尾容忍 `。！？!?/.../~/〜/～` 後 `」`（如 `だろう/だよ/よね/だな/かな/だろ/ねえ/っ/ッ`），inner 為 span 內字面（如 `あたし/アタシ/俺`）。control（きゃ/キャ）永不晉升。
3. **有序 2-item**：同段 spans 內按位置排序取 `(a before b)`；`(a,b)` 與 `(b,a)` 不同 key；同名連續重複去重；重疊 span 不計第二票。僅同一 quote-span 共現才建 anchor，不做 speaker-level 交集偽造。
4. **授權門檻（experimental，未批准為契約）**：pair 的全部 observed authorized speaker 唯一，再要求該 speaker `≥2 distinct chN:segment anchors`；global collision 另計，chapter roster 只在輸出層過濾，不靜默刪除全域碰撞。
5. **Strict overlay**：只晉升 baseline 非 suggested；pair speaker 須與既有 decisive 證據一致，否則 abstain；多 pair 衝突 abstain；永不寫 `meta.speaker/conf/status`/events；human apply 走既有 `speaker-batch`。
6. **Per-book 隔離**：builder 每書從本書 confirmed spans 學出；不跨書遷移 speaker；不讀 `analysis.json` profile/target/source_annotated/gender/LLM/HanLP 作 cue/binding（`analysis.json` 僅作現行 API roster validation universe，設計沿用，邊界揭露）。

## 非目標（首 proof 不做）

- 無序全集 Apriori、高階 itemset、頻繁 n-gram 堆疊、統計 confidence/機率排序、LLM/HanLP、持久模型檔、自動寫入、跨書遷移、長 benchmark、大標註運動。
- next-segment 非對話開頭 hint（裸名有界量測完成：825 非對話後段中僅 4 含 roster 名且全指旁觀者；人名+發話動詞框架待第二探針；見 implement 後續擴張節）。
- 小 `っ/ッ`、小母音、ordinary yoon、延長/波線作獨立 identity（CUT，僅 control/conditional）。

## 架構位置

```
RunStore chapters + chapter roster + confirmed span labels
  └─ NFKC quote-span 抽取（opening/inner/ending 位置）
       ↓ per-book 有序 pair miner（純函數；min-2 experimental）
同一 segment spans → 有序 hits → 全域唯一 pair 表
       ↓ strict overlay（concord 才晉升，衝突 abstain）
現行 suggestion 四態 → 唯讀投影 → 既有 Web 審校 → 人工 speaker-batch
```

`voice_classifier.py` 的 miner/matcher 純函數擴張點；`speech_web.py` 只加唯讀投影；UI 沿用既有建議卡（`weak` 顯示契約不動）。

## 對抗與殘留風險

- 規則表隨有序 key 膨脹（本輪 18 mined）；以 min-2 + 全域唯一 + strict overlay 壓制，不承諾一般無碰撞。
- 增益偏態（本輪 promoted 全波多江）→ design 要求 per-speaker 增益/丟失對帳，禁止總數掩蓋；若增益集中單一多數 speaker 而他者全無，停該家族。
- Next-segment 引入敘述者/旁觀者混淆與標籤洩漏 → 隔離為第二擴張，先定義窗口（僅同章 `+1` 非對話段開頭）與 abstain；有界量測顯示裸名匹配增益≈0且 4 例全指旁觀者，後續只考慮「人名 + 發話動詞」框架。
- 舊 smoke（585/260/19/1448）與本輪 baseline（402/384/29/1429）快照不同，不混用；同一指紋內比較。

## 首個 proof / 停止規則

- Proof：凍結快照 + fixtures PASS + 同一指紋四態基準 + 有序 valid pairs（各附 2 anchors/file:line）+ strict overlay 遷移矩陣 + per-speaker 增益/丟失表 + `STATE_UNTOUCHED`。
- Stop：只剩 single-anchor、全域碰撞、新增 ambiguous 遠大於新增 suggested、或增益全集中單 speaker → 停該家族，不擴為 n-gram/統計模型。
- 驗證 owner：orchestrator（inline 實證已由 orchestrator 執行：ruff + probe + hash）；`implement`/`code-review` 留待授權後。

## Skill routing

- 規劃用 `trellis-brainstorm`、`geju`（開格局：殺 69 規則兼容崇拜）、`goudi`（落地：窄切面 + stop）、`verification-planning`（證據路徑）。實作授權後用 `implement` 技能；審查用 `code-review` + Trellis `trellis-check`；UI 互動經 `@designer`。本輪 orchestrator inline，不派子代理（使用者指令）。
