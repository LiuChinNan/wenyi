# PRD — zh-TW 全文重排版（可選）：排版線索保留與渲染（zh-tw-full-reflow）

> 獨立治理 task。**2026-08-13 主上裁示開啟**；原名 `08-13-typography-u3000`
> （排版字符治理），主上重定向為「final result 的 zh_TW 要全文重排版（可選）」——
> 本 task 是**重排願景的排版線索契約**，非只修字符。
>
> 來源：T04（nlp-sentence-split）EOS 句界實證（`research/eos-real-corpus-evidence.md`）
> 曾把「含 `\u3000` 段 324 段 join-fail」與「`…` 獨立句」列為句界缺失/雜訊案例——
> **主上裁示此為無效舉證**（兩者皆排版，無關翻譯），並確立**排版線索要保留**（重排資產）。

## REDESIGN 影響（2026-08-13）

> SSOT：`08-10-T04-nlp-sentence-split/prd.md`「REDESIGN 定稿」段。T04 由「EOS
> 句界投影」收斂為「**per-stance 標注進 translator + nlp_digest 失效重譯機制**」；
> **EOS 降級為長段細分可選優化（契約 7）**。本段標記 REDESIGN 對本重排任務的
> 影響，避免未來 AI 把 EOS 誤當重排前置。

### 影響一：EOS 降級 → 重排排版線索改由現有 segment 層級承擔

- REDESIGN 契約 7：段已≈句（ch10 實測 218 段、source 中位 31 字元、max 97 =
  日文輕小說句長）→ EOS 降為「長段細分」可選優化（非核心，不綁首版）；語義擴散
  不可得（HanLP 2.1.3 無 ja 語義模型）→ **N 窗口 config
  （`pipeline.rolling_context_segments`）取代**（主上接受）。
- 對本任務：本檔若有「**EOS 句界是重排前置**」語意 → 標 **[DEPRECATED by
  REDESIGN（2026-08-13）]**——EOS 降級後，重排排版線索（`\u3000` 小段分隔、
  `…` 語氣單位、空行/段界）**仍可由現有 segment 層級承擔**，不需 EOS 語言學句界
  才可重排。
- `\u3000` = 小段分隔（L2，`<br/>` + 縮排）仍是有效重排資產——但載體由「EOS
  sentences 投影」回歸到**現有 segment 層**（段≈句，一段即一句；`\u3000` 在段內
  仍保留於 source）。「T04 C' 保護策略」（Requirement 2）+ `…` 句界測試
  （Requirement 3）綁定 EOS sentences 投影 → EOS 降級後屬**可選優化的技術資產**
  （v1 DEPRECATED 保留），非首版核心。

### 影響二：per-stance 標注（tok/pos/ner）仍是 L5 重排資產

- REDESIGN 契約 2：sidecar `segments[].{tok,pos,ner}`（runner 已產）=
  per-stance 標注。本任務 L5 層（重排時語義輔助）**不變**：tok/pos/ner 仍是重排
  資產，由 HanLP runner 產、sidecar 持有。
- **NER 修正走 dict_tags（契約 3）、POS 修正走 overlay（契約 4）**——與重排消費
  讀 sidecar 標注不衝突；sidecar 寫入者仍僅 HanLP runner（T05 同構契約，R8/R11
  仍成立）。

### 影響三：nlp_digest 不影響重排

- REDESIGN 契約 6：`nlp_digest` 寫在 chapters `segments[].meta.nlp_digest`
  （**譯文側戳記**），不在 nlp sidecar、不參與重排排版線索。重排讀 source +
  sidecar 標注，不讀譯文側 nlp_digest → 重排邏輯不受影響。
- **R9（source_digest 級聯守則：重排不得改 source）不受 REDESIGN 影響、仍成立**
  ——重排是「讀線索 → 投射產出」，改 source = 全書重譯的硬約束與 nlp_digest
  無關，原樣有效。

### REDESIGN 相關契約全文（照抄 SSOT「REDESIGN 定稿」段，high-entropy 保留）

**契約 2（per-stance 標注）**：
> - sidecar `segments[].{tok,pos,ner}`（runner 已產）= per-stance 標注。
> - T09：overlay 後標注 render 進 translator prompt（`$nlp_annotations`）。

**契約 6（失效機制 = nlp_digest per stance，N = 前文譯文窗口）[2026-08-13 主上裁示更新]**：
> - `nlp_digest[i] = sha256(analyzer_id + overlay後標注[i-N..i])`，N = config
>   `pipeline.rolling_context_segments`（既有 config，預設 6；**不新增
>   retranslate_context_sentences**，主上裁示 2026-08-13）。
> - 改 NER dict → analyzer_id dict 段變 → sidecar 重標註 → NER 變 → digest 變；
>   改 POS corrections → overlay 變 → digest 變 → **失效範圍 = k..k+N**。
> - skip 判定：`target 非空 AND nlp_digest == 重算值` → 保留；不符 → 重譯窗口
>   （orchestrator:1452 現行判定擴展）。
> - **避免全書重翻**（主上核心約束）。

**契約 7（EOS 降級 + 語義擴散不可得）**：
> - 段已≈句 → EOS 降為「長段細分」可選優化（非核心，不綁首版）。
> - 語義擴散工具：HanLP 2.1.3 **無 ja 語義模型**（實測 introspect：SDP zh/en
>   only、coref 模組不存在、SRL zh only、AMR en/zho、STS zh only）→ 自動擴散
>   不可行，**N 窗口 config（`pipeline.rolling_context_segments`）取代**
>   （主上接受）。

> **出處索引（high-entropy 引用，勿精減）**：契約 6 的 N 窗口三階段演進
> （初議 -N..+N → 只 +N → `rolling_context_segments`）與「nlp_digest = 翻譯輸入
> 戳記」裁示，見 master-quotes.md §7/§8（HANDOFF_0813_1708 §1.5 + 0813_1808
> §1 裁示 2/3）；`\u3000` 排版線索裁示原話（無效舉證 + 保留為重排資產）見
> master-quotes.md §9 + 上方「主上原話」段原文。

### 本任務職責變化

- **排版線索分層（L0-L5）契約不變**——`\u3000`=`<br/>`、`…`=語氣單位、空段載體
  仍成立；**載體回歸現有 segment 層 + sidecar 標注**，不綁 EOS。
- **Requirement 2（C' 保護）、Requirement 3（`…` 測試）**標記為「EOS 可選優化
  關聯」——首版重排不依賴 EOS；若 EOS 長段細分實作，再沿用 C' 保護。
- **影響面盤點（Requirement 4）**需納入 REDESIGN：per-stance 標注（tok/pos/ner）
  是重排 L5 資產；nlp_digest 是譯文側戳記，重排消費端不讀。

---

## 主上原話（2026-08-13，一字不改，high-entropy 意圖）

> 「很好，但是 `\u3000` 是排版，無關翻譯。`\u3000` 是翻譯錯誤是無效舉證。它應該被斷句。開一個排版相關的 task，加入 `\u3000` 是排版的相關 todo test」

> 「`「……って言われて…」 → ['「…', '…', 'って言われて…」']` 我也覺得拆的是對的。他是標點符號，也是排版，無關翻譯。排版相關的 task，加入 「…', '…', 排版的相關 todo test」

> 「我要引入 nlp + tok + ner 就是要以後要做全書重新排版。很明顯，\u3000 是小段落的分隔，可以視為以後重新排版的 `<br/>`。幫我以『以後要做 zh-tw 全書重新排版』來思考，盡量保留排版線索呢?」

> 「OK, rename typography task as final result 的 zh_TW 要全文重排版(可選)，所以修正 T04（\u3000 保護策略 C'）並把『重排願景 + 排版線索分層』寫入 typography task / spec」

> 「空想的 error 沒資格參與決策。找出實際 ja -> zh_TW 會錯的例子出來，無論是你掰出來的，或是現在我拆的書中有的。這不是 coding，我不該相信你們的空想。找出來，我才決定。」
> （2026-08-13 13:36，msg_ff99ee038；本 task 所有「會壞」聲稱的實證基準——324 段
> join-fail、C' 5/5 實測皆由此裁示而生）

> 「Forget it, only i need is maybe mtl eos tok pos ner」
> （NLP 標注範圍收斂裁示——L5 重排語義輔助只消費這 5 種）

> 「to use 第一性原則、對抗性審查，以及 `.opencode/skills/*` propoer skills +
> global proper skills to prepare commits message……And make sure comments 通過
> 語言認知學的團隊成員 review，沒有把我在 context 對話中的意圖，太過精減，變成
> low entropy text。你應該改寫並擴展我的 context，變成 high entropy context」
> （2026-08-13 全域元指令——**本 task 的寫作契約**：每一條 to-do/契約必含主上
> 原話 verbatim + 推理鏈 + 否決軌跡 + 代價，禁止壓縮成單行結論。R5-R14 已依此
> 重寫，spec keystone 同標準）

## Goal（重排願景）

**最終目標 = 產生 zh-TW 全文重新排版（可選功能）**：引入 NLP（tok/pos/ner）+ 句界
（EOS）不是只為翻譯，而是**為全書重排儲備語義結構與排版線索**。本 task 確立
**排版線索分層契約**並落實「**排版線索全程保留、零丟失**」到處理路徑（T04 優先）。

**`\u3000`（U+3000 全形空格）= 小段落分隔（≈ 重排的 `<br/>`）**——是**排版線索**，
不是垃圾。它該被**斷句**（EOS 依標點切句、`\u3000` 作為句間分隔保留），且必須
**保留在句界投影中**（供重排渲染）。

## 排版線索分層（重排渲染藍圖）

> ⚠️ **歷史 / 可選投影（2026-08-13 REDESIGN 對齊）**：下表「來源」欄的 **EOS
> 投影為「可選，非前置」**——首版重排 **L2-L4 來源 = 現有 segment / source 線索**
> （`\u3000` 在 source 天然保留、`…` 在 source 天然保留；EOS 投影落地後才啟用
> L3/L4 細分），不需 EOS 語言學句界即可重排。EOS 是長段細分可選優化（契約 7，
> 見上 REDESIGN 段），本表保留 EOS 投影為「落地後的進階細分」軌跡，非首版前置。

| 層 | 排版線索 | 來源（首版 = segment/source；EOS = 可選） | 重排渲染（zh-TW） |
|---|---|---|---|
| L0 章節 | 章/節邊界、空行 | source（upstream 零處理） | 章節結構 |
| L1 段落 | 空行分隔 | source | `<p>` |
| **L2 小段分隔** | **`\u3000`（全形空格，句首）** | **source 天然保留（`\u3000` 在段內）；EOS 投影 C' 保留 = 可選** | **`<br/>` + 縮排** |
| L3 句子 | 句末標點（。！？…） | source 天然保留（句末標點在段內）；EOS 投影細分 = 可選 | 句號邊界 |
| L4 語氣單位 | `…`（省略號）獨立句 | source 天然保留（`…` 在段內）；EOS 投影拆獨立句 = 可選 | 保留中文省略號 `……` |
| L5 標注 | tok/pos/ner（專名/語氣詞） | HanLP | 重排時語義輔助 |

**不變契約**：排版線索（L0-L4）是**非語義內容**（不進翻譯語義判定），但**必須
保留為重排資產**——**首版由 `source` 單層持有**（upstream 零處理，天然保留
`\u3000`/`…`）；EOS `sentences` 投影（T04 C' 保護）落地後為**可選第二層**
（同 `source` 逐字元契約 `"".join(sentences) == source`），**零丟失**。

## Background（實證）

- 真實語料（state/ 三本 ja 書 6,442 段）：419 段含空格（`\u3000` 為主）；
  324 段現行 EOS `strip=True` 吞 `\u3000` → join != source → 保真守則拒絕寫入
  （**排版線索在投影層丟失 = 缺陷**）。
- **C' 保護策略實測（2026-08-13，`eos_preserve_probe.py`）**：
  predict 前 `\u3000` → `\x01` 佔位符 → predict → 還原：
  - 斷句一致性 **5/5**（佔位符零干擾 EOS 斷句）
  - join(sentences) == source **逐字元成立 5/5** → 保真守則**不需改動**，324 段恢復
  - `\u3000` 落在**句首**（`'\u3000なにひとの裸…'`）→ 小段分隔位置線索保留
- upstream 設計 = 零特殊處理：`trans_novel/` 全域對 `\u3000`/`…` 0 匹配（.strip()
  內建 + 翻譯自然處理）；譯文 18,795 段 `\u3000` = 0（純排版）、`…` = 1,245
  （6.6%，語氣語義，譯文保留為 `……`）；`segmenter.py:25` `_SENT_SPLIT` 早已把
  `…` 當句界標點。
- 出處：`08-10-T04-nlp-sentence-split/research/eos-real-corpus-evidence.md`。

## Requirements

1. **契約確立（spec）**：排版線索分層（L0-L5）寫入 `.trellis/spec/backend/`——
   `\u3000` = 小段分隔（`<br/>` 等價）、`…` = 句界標點 + 語氣單位；非語義但不丟失。
2. **T04 修正（C' 保護策略，已獲主上批准）**：`_sentence_projection` predict 前
   `source.replace("\u3000", "\x01")`、predict 後 `sentence.replace("\x01", "\u3000")`——
   排版線索保留、join 逐字元成立、324 段恢復；保真守則不變。
3. **`…` 測試固化**：獨立 `…` 句 = 正確輸出（句界標點 + 語氣單位），測試斷言防誤修。
4. **影響面盤點**：ingest/segmenter、assemble、postprocess 對排版線索的處理一致性
   （重排願景下的後續消費端契約）。

## 復活 to-do items（2026-08-13 全量 review 既有 tasks/archive/spec 後補入）

> 來源：`@explorer` 兩條並行掃描（active+archive tasks 工件 / `.trellis/spec/**`）+
> `trellis mem` 歷史對話回收（語料出處：ses_0066f7dc… 2026-08-13 主上裁示鏈、
> HANDOFF_0812_1738/2151/2351）。
> **已由本 prd 覆蓋者不重複**（C' 保護、保真守則、`…` 測試、spec 契約 AC#1、影響面盤點
> Requirement 4）。
> 每條 = 概念 + **意圖鏈（為什麼這條存在、主上怎麼想的、回答哪個設計問題）** +
> 證據出處（verbatim 原文）——不是只有一行 to-do。

### R5. L1 真自然段定義（重排 `<p>` 的來源）

**意圖鏈**：NLP 管線的 `--paragraph P` 目前是字數驅動的連續塊（`_pack_contiguous`
L2929 包裝）——它是**批處理語意**，不是源文的自然段。但主上要「全書重排」時，
`<p>` 對應的是**源文空行分隔的自然段落**，不是字數塊。若拿字數塊當 `<p>`，重排
出來就是任意截斷的假段落。所以重排願景要求把「真自然段 = 源文空行分隔」確立為
L1 段落的定義，與 chunk 語意明確分離。

**證據（verbatim）**：`08-11-prepare-nlp-loop/design.md:133-140`——「`--paragraph P`
指『章內第 P 個**連續塊**（text_segments 依序包進 token 上限的批次）』，**不是
自然段**……② 若有穩定自然段資訊（源文空行分隔），後續可升級為真自然段映射
（T04 EOS 之後的候選）」。

**to-do**：在 meta task 的 paragraph 語意中新增「真自然段（空行分隔）」定義與
升級路徑；重排 `<p>` 來源 = 真自然段，非字數塊。

### R6. L2 `<br/>` 渲染機制重用（不需新引擎）

**意圖鏈**：重排時 `\u3000` → `<br/>` + 縮排。assemble 已存在 `\n` → `<br>`
機制（writer.py:480-487）——**同一個 `<br>` emitter 通道**。不要為 `\u3000`
另造渲染引擎；但**重用的是 emitter，不是現有 writer 對 U+3000 的自動支援**
（writer.py:480-487 只辨識 `\n`，不識 `\u3000`——語言認知學 review 2026-08-13
修正）——重排 projection 必須**新增專用規則**把 L2 `\u3000` 映射為換行/`<br>`，
再走既有 emitter。這符合主上「minimal running system」一貫裁示。

**證據（verbatim）**：`archive/2026-08/08-09-polish-standalone/prd.md:14`——
「**`\n` → `<br>` 機制已存在**：assemble 把 target 文字中的 `\n` 渲染為 XHTML
`<br>`（`writer.py:480-487` `_append_text_with_breaks`）。→ expand 段內多段不需要
新機制。」；design.md:157 權衡表「`<br>` 非真正段落」的代價已記錄。

**to-do**：重排 projection 新增 `\u3000`→`<br/>` 專用映射規則（`\u3000`→`\n` 前導
或直插 `<br/>`），重用 `_append_text_with_breaks` emitter；定縮排渲染規格。

### R7. reflow 渲染器 = 新 projection stage（跨層定位）

**意圖鏈**：assemble 的定位是 projection stage（把某個版本投射成產出）——
zh-TW 重排渲染器是**同框架的新投影**：source/sentences → 排版產出。這個定位
決定它**只讀、不改 source、不寫回**——與「動 source = 全書重譯」硬約束相容。

**證據（verbatim）**：`archive/2026-08/08-09-polish-standalone/design.md:9`——
「report/assemble = projection stage（把版本投射成產出）」。

**to-do**：確立重排渲染器契約落點（assemble 家族新投影 stage），寫入 spec。

### R8. 空段保留 = L0/L1 空行邊界載體

**意圖鏈**：空段（source 空白）看起來「沒內容」，但它是**章節/段落的空行邊界
載體**——重排渲染器要靠它知道「這裡有段落分隔」。sidecar 空段也產條目（同構
硬約束）正是為此：空段不丟，邊界就不丟。
**限制（語言認知學 review 2026-08-13 修正）**：純文字 ingest **不產空 Segment**
（`text_reader.py:43` `[p.strip("\n") for p in parts if p.strip()]` 濾空白塊、
`models.py:57` `text_segments` 以 `source.strip()` 濾空）——空段保留僅在**特定
ingest 明確保留空 Segment** 時成立；text reader 的空行邊界保留策略是**未解
gap**（重排承諾全書 `<p>` 前需另立 task 實測）。

**證據（verbatim）**：`08-13-T05-sidecar-contract/design.md:65-67`——「空段
（source 空白）：全量 segments 含空段 → runner 對空段仍需產 index 值一致的
條目……**不能跳過空段**（跳過即破壞同構）」；`.trellis/spec/backend/flow-diagrams.md:261`
同款。

**to-do**：渲染器保留空段 = 空行/段落邊界；消費端以 index 值配對、禁數組位置；
另立 task 實測 text reader 空行邊界保留策略（目前純文字路徑無法經 sidecar 還原空行）。

### R9. source_digest 級聯守則（重排不得改 source）

**意圖鏈**：重排是「讀線索 → 投射產出」，**不是改源文**。源文改邊界或章節重排
→ `source_digest` 變 → NLP sidecar + corrections 全數判無效重跑（全書重標註）。
這是重排工具必須守的邊界：重排器絕不寫回 source；章節重排是顯式接受重標註代價
的動作，不能隱含觸發。

**證據（verbatim）**：`archive/2026-08/08-10-T01-r18-resume-nlp/prd.md:60-62`——
「源文改邊界或章節重排時 digest 改變 → 觸發 NLP 重跑」；`flow-diagrams.md:249`——
「源文改邊界/重排即變」。

**to-do**：spec 明載「重排不改 source」+ 章節重排的重標註代價。

### R10. L5 投影失效語意（analyzer_id 複合身分）

**意圖鏈**：重排消費端讀 `sentences`（L3/L4）時要知道它還能不能用。`analyzer_id`
複合身分變 → 舊 sidecar 判無效重跑——**失效語意完全靠 analyzer_id，不靠
schema_version**（版本欄位已移除）。重排器必須先校驗 analyzer_id 再消費投影。

**變因（五態，2026-08-15 架構 C 擴充）**：`analyzer_id` 五態——
① `"<mtl>"`（EOS 停用、dict 空、MTL 整包）② +`eos:<eos_model>`（EOS 開/關/換
模型）③ +`dict:<dict_identity>`（NER dict 修正）④ 並存 ⑤
**`phase:<tok>|<pos>|<ner>`（架構 C per-phase 模型——換任一 per-phase 模型 →
phase 段變 → 舊 sidecar 判無效重跑；缺省 phase 以 `-` 表示，全 null dict 維持
MTL 格式）**。格式 SSOT = `.trellis/spec/backend/flow-diagrams.md`「架構 C
模型層」段。

**證據（verbatim）**：`flow-diagrams.md`「2026-08-15 真書實錘」EOS 段——「EOS
開/關/換 EOS 模型 → `analyzer_id` 複合身分變 → 舊 sidecar 判無效重跑——
`source_digest` 不涵蓋 EOS 設定，失效語意完全靠 analyzer_id」（原 file:line
`:325` 已隨架構 C 段插入漂移，改以段落錨定位）；`flow-diagrams.md`「架構 C
模型層」段（2026-08-15：per-phase 模型變更同為失效變因）。

**to-do**：重排消費端契約含 analyzer_id 校驗步驟（五態皆須校驗）。

### R11. sidecar 只讀 + 相容 raw 投影欄位（先例）

**意圖鏈**：若未來 L0/L1/L5 需要投影欄位（如章節結構、真自然段映射），走 T04
`sentences` 的先例——**相容 raw 投影欄位可新增、永不 bump 版本**、不違 sidecar
只讀（寫入者僅 HanLP runner）。重排的結構投影若寫 sidecar，必須同此規則。

**證據（verbatim）**：`flow-diagrams.md:270`——「相容 raw 投影欄位（如 T04 可選
`sentences`）可新增但**永不 bump 版本**……sidecar 是只讀 raw baseline」。

**to-do**：spec 記「重排結構投影走相容欄位先例」。

### R12. postprocess 不得破壞 join 逐字元等價

**意圖鏈**：`punct.py`（中文全角標點規範化）若在源文側動標點，會打破
`"".join(sentences) == source`（L2/L3 線索保留的根基）。規範化必須在投影完成
之後或對譯文側進行，不得逆向吞源文排版線索。

**證據**：`directory-structure.md:50`（postprocess 僅一行記載，spec 零細節——
本條同時補 spec 缺口）；`flow-diagrams.md:251`（join 逐字元契約）。

**to-do**：spec 補 postprocess 互動守則 + 影響面盤點納入 punct.py。

### R13. Segment 模型欄位契約（anchor/resource_href spec 缺口）

**意圖鏈**：重排/回填消費端依 `anchor`/`resource_href` 定位 Segment，不依數組
位置。但 spec 對 `index/source/kind/anchor/resource_href` 語義**零記載**（僅
directory-structure.md:43 一行）。重排依賴回填定位 → 先立契約。

**證據**：`directory-structure.md:43`——「`ingest/`……`models.py`
（`Document→Chapter→Segment`），`segmenter.py`」；explorer 確認 anchor/resource_href
全 spec 零命中。

**to-do**：spec 補 Segment 欄位語義契約（已在 directory-structure.md 補入，見
「排版線索契約」節）。

### R14. assemble 回填規格 + L0-L5 回寫 spec

**意圖鏈**：spec 對排版線索只有 flow-diagrams.md:251 一行引用；assemble 回填
（`<p>`/`<br/>`/縮排/空行映射）零契約。本 task 的收尾 = 把 L0-L5 全表 + 主上
原話 + 實證出處回寫 spec——**讓未來 AI session 直接讀 spec 就懂重排契約**，
不再被低熵一行引用誤導。

**證據**：`flow-diagrams.md:251`（一行引用指向 task prd）；`directory-structure.md:49`
（assemble 僅一行）。

**to-do**：已完成 keystone——`.trellis/spec/backend/layout-clues-reflow.md`
（SSOT，附主上原話出處索引 ★1-★10）；flow-diagrams.md:251 / directory-structure.md
/ index.md 已改指該檔。

## Acceptance Criteria

- [ ] `.trellis/spec/backend/` 有「排版線索分層 + `\u3000`=`<br/>` + `…`=語氣單位」契約
      （附實證出處 + 主上原話）
- [ ] T04 `_sentence_projection` 實作 C'：含 `\u3000` 段 sentences 寫入且保留 `\u3000`
      （324 段恢復，join 逐字元成立）
- [ ] T04 測試：`\u3000` 保護寫入 + `…` 獨立句斷言 + 既有保真/fallback 測試不破
- [ ] 影響面盤點結果記錄

## Out of Scope

- 實際 zh-TW 重排渲染器（EPUB/HTML 排版器——未來消費端，本 task 只定契約）
- 全形→半形轉換、字體/樣式設計
- 不改翻譯語義（排版線索不進翻譯判定）
- 不從 source 移除任何排版線索（source 是排版線索第一持有層，動它 = source_digest 變 → 全書重譯）
