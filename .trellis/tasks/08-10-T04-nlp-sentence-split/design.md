# T04 設計 — HanLP EOS 句子邊界投影（design.md）

> Task: `08-10-T04-nlp-sentence-split`（父：`08-11-prepare-nlp-loop` meta）。
>
> **版本狀態（2026-08-13）：REDESIGN 定稿 CURRENT（v1 DEPRECATED）**。本任務經
> 主上多輪 redesign 裁示收斂為「**per-stance 標注進 translator + nlp_digest 失效
> 重譯**」——現行契約以 prd.md「REDESIGN 定稿」段為準；v1（下方）語意（EOS 投影、
> 消費端選用）被取代，保留決策軌跡不刪。本檔 v1 設計的技術資產（analyzer_id 複合、
> u3000 佔位保護 C'、EOS 載入）仍有效，屬 REDESIGN 契約 7（長段細分可選優化）。
>
> **⚠️ 本檔是 high-entropy 契約**：R1-R6 附主上原話（一字不改，含錯拼）、決策
> 演進鏈、被否決選項、實錘出處。**禁止精減成結論式摘要**（主上 2026-08-13 批判
> 「You always summary my context into low entropy text. you bad always.」）。
> 語料庫：`.trellis/tasks/08-11-prepare-nlp-loop/research/master-quotes.md`。

## REDESIGN 定稿設計（2026-08-13，與 prd 定稿對應）

> 完整契約見 prd.md「REDESIGN 定稿」段（7 契約，含主上原話全文）。本段只列設計落地點。
>
> **引爆點（主上原話，一字不改）**：「等等，我不懂 ja，所以我只能看譯出來的
> zh_TW 對照上下文，猜測是不是譯錯了。所以回來修正 ner，來重跑整個 PIPELINE。
> 當然要重譯。改了斷句，不重譯，如何 apply new NER & new zh_TW OUTPUT?」
> 「當然，要避免全書重翻，但是要確保修正 ner 後有改斷句的 chapter 要重譯吧」
> ——**本任務 REDESIGN 的全部動機：修正 → 只重譯受影響窗口，避免全書重翻。**
> 拆解三層意圖（勿精減）：① 主上不懂 ja，唯一判斷依據是 zh_TW 譯文 vs 上下文
> 對照；② 修正 NER 後**必然重譯**（沒有「改 NER 不重譯」的假閉環選項）；③
> **硬約束 = 避免全書重翻**——「受影響」如何精確界定 = 本任務全部設計空間。
>
> **設計地基（主上價值排序）**：HanLP 便宜可重跑 → raw 不是資產；LLM 修正 80 分、
> 主上續修 100 分 → 設計核心 = 讓主上續修順暢（修正能正確觸發最小重譯）。

### R1 翻譯單位 = 現有 segment（= stance）
- **不動**：Document / segmenter / translator 對齊 / manifest。實錘：ch10 218 段、
  source 中位 31 字元（段≈句）→ 不需句子層。
- **Why**：主上領悟「FUCK! existing repo are already stance level tranlating」
  （master-quotes §4）——翻譯單位已對齊，另建句子層 = 重構 Document → 引爆全書
  重譯 + corrections 靜默失效（occurrences 四元定位依賴現有 segments 結構）。
- **被否決**：v1「EOS 句界投影進 translator 網格」路線（降為 R6 可選優化）。

### R2 失效機制 = nlp_digest per stance（翻譯輸入戳記，N = 前文譯文窗口）[2026-08-13 主上裁示更新]
- `nlp_digest[i] = sha256(analyzer_id + overlay後標注[i-N..i])`，
  N = **`config.pipeline.rolling_context_segments`**（既有 config，預設 6；
  **不新增 `nlp.retranslate_context_sentences`**，主上裁示 2026-08-13）。
- **N 值三階段演進（勿只留最新版——本契約最高熵決策）**：
  - ① 初議：「yes nlp_digest should include -N + target_stance + +N stances NLP output?」
  - ② 改議：「2. Yes, but I changed my mind, only +N, no -N.」——digest[i] 只蓋
    [i-N..i]，失效範圍 k..k+N（rolling 語意：前文含改句新譯文 → 後面受影響；
    前面不受影響）。
  - ③ 定案：「2. No `retranslate_context_sentences` config, use
    `rolling_context_segments` config instead」——N 直接用既有 key。
  - ③ 的因果（審查發現 → 裁示）：舊 N=新增 key（預設 2）< 前文譯文窗口
    `rolling_context_segments=6`（config.py:139 實錘）→ k+3..k+6 是「舊語境下的
    譯文」卻被保留 → 語境不閉合。主上裁示 N 直接用既有 key → digest 窗口與前文
    譯文窗口**同一個 N** → 語境閉合：改句的新譯文正好涵蓋其前文影響範圍。
- **語意 = 翻譯輸入戳記**（主上裁示 3：「Fix and make sure nlp_digest 是「翻譯
  輸入戳記」 in upcoming tasks」）：digest 蓋的是「該句翻譯時 LLM 實際看到的輸入」
  （analyzer_id + overlay 後標注窗口），窗口 = 前文譯文窗口 → 改句的新譯文
  剛好涵蓋其前文影響範圍，語境閉合。**輸入變 → 戳記變 → 該句失效重譯。**
- 落點：chapters `segments[].meta.nlp_digest`（譯文側戳記）。
- skip 判定改（orchestrator:1452 擴展）：`target 非空 AND nlp_digest == 重算` →
  保留；不符 → 重譯 k..k+N（前文含改句新譯文，只 +N，主上裁示）。
- 計算：overlay 純函數 + 字串 hash per stance，便宜。

### R3 NER 修正 = HanLP dict_tags（全走，無 kind/from）[2026-08-13 主上裁示 A 案更新]
- 注入端：prepare-nlp 重跑時 `pipe.tasks["ner/..."].dict_tags = {...}`
  （MTL tasks dict 實錘 multi_task_learning.py:111；NER tag_ner.py:110）。
- 格式（官方 ner_stl.ipynb 實錘，**勿猜**——主上 1.6 原話：「FUCK, can you
  reference HanLP usage, don't guess and adding suck keys usless」）：
  `{('前詞1','前詞2','target'): ('O','O','S-PERSON')}`
  （2 prefix + target，主上定案「better 2 prefix + target NER or target NER +
  2 suffix」）或 `{('target','後詞1','後詞2'): ('S-PERSON','O','O')}`。
- **Why 無 kind/from**（主上 1.7 裁示「kind, from 移除」+ 1.6 原話「Why from?
  I don't need `from`」）：dict_tags 是官方原生 N-gram 覆寫機制
  （TupleTrieDict.parse_longest，tagger.py:185-191 純覆寫），修正後標注語意自帶，
  不需 from（防錯位是 POS LLM 全書自動修正才需要的，見 R4）；通道區分由頂層
  key 當 hint（R5）。
- 來源：手動白名單檔 + corrections `ner_dict_tags`（自動生成），合流注入。
- **失效觸發（主上裁示 A 案）**：dict identity = hash(手動白名單 +
  corrections `ner_dict_tags` revision/內容)，**由 T06 注入端計算**，併入
  `analyzer_id` 複合身分（v1 §2.3 複合格式擴展，見下）——dict 變 → analyzer_id
  變 → `nlp_chapter_is_valid` 判無效 → sidecar 重標註 → NER 變 → nlp_digest 變
  → 重譯窗口。**空 dict → analyzer_id 與現況 byte 相同**（向後相容）。
- **A 案歷史脈絡（勿當新機制）**：v9 曾有 `rebuild_fingerprint =
  hash(source_digest + analyzer_id + dict_identity)`（T06 prd:464）但 v12 作廢時
  一起丟掉——A 案 = 把被丟掉的失效鏈起點找回來。P0 實錘：改 NER dict → 
  `nlp_chapter_is_valid`（source_digest + analyzer_id 不變）→ 章節 skip
  （runner.py:363-366）→ digest 不變 → 重譯永不觸發（主上引爆點場景做無用功）。
- `analyzer_id` 複合格式擴展（v1 §2.3 資產擴充）：
  ```
  analyzer_id = "<mtl>"                        # EOS/dict 皆停用（現況 byte 相同）
  analyzer_id = "<mtl>|eos:<eos_model>"        # EOS 啟用
  analyzer_id = "<mtl>|dict:<dict_identity>"   # dict 修正啟用（EOS 停用）
  analyzer_id = "<mtl>|eos:<eos>|dict:<dict_identity>"  # 兩者皆啟用
  ```
  由 runner `analyzer_id_for` 建構（本任務實作）；dict_identity 參數由 T06
  注入端提供（prepare-nlp 命令組裝）。
- sidecar NER = dict 修正後 span（寫入者仍僅 HanLP runner，契約不破）。
- **無 NER overlay**（dict_tags 已落 sidecar）。

### R4 POS 修正 = corrections（保持 v12）
- overlay 消費端即時（refine.py:493）；POS 保留 from（from-match 防錯位）。
- **Why POS 不走 dict_tags**（主上三點裁示 2「POS 修正：保持 corrections」）：
  POS 無手動通道需求，LLM 自動 + from-match 已足夠；dict_tags 是 NER 專用。

### R5 corrections 結構（主上裁示 B）
- 頂層 `pos` / `ner_dict_tags` 取代 `kind`；`pos` 條目含
  {target, to, from, occurrences, scope, confidence, comment}。
- **主上原話（結構精簡動機）**：「1. OK, keep only one from or like
  state/**/ch*.json keep only digest」「2. why kind 欄位? keep pos / ner key as
  hint?」——載體極簡（少檔案少欄位，人工續修容易，master-quotes §5/§11）。
- 影響 T03/T05（結構）、T06（注入端）、T08（review-nlp 產 ner_dict_tags）、
  T09（消化 + nlp_digest 接線）。

### R6 EOS 降級
- EOS 載入/analyzer_id 複合/u3000 佔位（v1 資產）保留；句子細分僅「長段可選優化」。
- 語義擴散工具不可得（HanLP 2.1.3 無 ja SDP/coref/SRL/AMR，實測）→
  N 窗口 config（`pipeline.rolling_context_segments`）。
- **u3000 排版線索裁示**（master-quotes §9）：`\u3000` 是小段落分隔（≈重排
  `<br/>`）是排版資產非垃圾——C' 佔位保護已落地（predict 前 `\u3000`→`\x01`、
  還原後保留；實測 324 → 0 join-fail），**勿再當缺陷修**。

---

## ⚠️ v1 設計主體（§1-§10 以下全部）＝ DEPRECATED by REDESIGN（2026-08-13），僅決策軌跡

> **[v1 EOS 投影設計全文，保留決策軌跡]**。REDESIGN 後本任務現行設計 = 上方
> 「REDESIGN 定稿設計」段（R1-R6，對應 prd 契約 1-7）。**§1-§10 的 EOS 句界投影
> 設計不是現行交付**——核心交付已改為 nlp_digest 失效重譯機制（R2）、NER dict_tags
> 通道（R3）、corrections 結構 B（R5）；EOS 資產（analyzer_id 複合、u3000 佔位、
> sentences 投影）僅為契約 7「長段細分可選優化」保留，**不綁首版**。任何未來 AI
> session 讀本檔，以「REDESIGN 定稿設計」段為準；下方 v1 細節（§2 Gate、§3 資料
> 契約、§7 驗證 V1-V3）是歷史設計與已驗證技術資產，非現行需求。

## 1. 目的與邊界（v1，DEPRECATED by REDESIGN——現行見 R1-R6）

**Why（第一性）**：翻譯網格的原子單位目前是「字數段 + 標點 regex」（
`ingest/segmenter.py:25` `_SENT_SPLIT`，零寬後行斷言）。EOS 句界能力讓
`--sentence` 定位與未來對齊享受**語言學句子邊界**（引號內句末標點、縮寫、
多語標點等 regex 弱點）。**不是要取代 segmenter**——是為 sidecar 增加一個
**句界投影**（第三投影，同源文分析的第二/三投影語意，prd 定案），消費端可選用。

**What**：
1. HanLP runner 載入 EOS 模型（zh + ja 共用 `UD_CTB_EOS_MUL` 多語模型），
   對每個 segment source 產生句子邊界。
2. sidecar `segments[]` 增加**可選欄位** `sentences: list[str] | None`
   （每 segment 的 EOS 句界細分）；寫入者**僅 HanLP runner**（v12 硬契約①）。
3. `analyzer_id` 擴充為**複合身份**（MTL + EOS 段），使 EOS 模型/開關變更
   自動失效舊 sidecar（T01 digest 契約精神）。
4. 消費端（T08 review-nlp `--sentence` 細分）可選用句界投影；無投影 → 原路。

**Not（Out of Scope）**：
- 不取代/不修改 `ingest/segmenter.py` 的 Document segments 切分（segments
  結構、text_index/segment_index 語意**完全不變** → occurrences 定位不受影響）。
- 不涉及版本遞增——**schema_version 已移除（T05，2026-08-13，主上裁示「不要
  json schema version」）**，sidecar 現行無版本欄位；`sentences` 為可選欄位，
  缺欄位 ≠ 無效（§3.2）。
- 不改 translator / batch packing / overlay / corrections.json。
- 不訓練模型、不換引擎（HanLP 唯一）。

---

## 2. 決策軌跡與 gate 閉合

### 2.1 Gate 1（ja EOS 模型）— 閉合

**選了什麼**：ja 與 zh 共用 `UD_CTB_EOS_MUL` 多語 EOS 模型。

**證據**：
- 本地 `hanlp/pretrained/eos.py:6`：全套件**唯一** EOS 模型常量
  `UD_CTB_EOS_MUL`（Schweter & Ahmed 2019，train on UD 2.3 + CTB9）；
  `eos.py:9` `ALL={}` 無第二模型。
- 外部查證（librarian）：`MUL` = multilingual，UD 2.3 涵蓋 100+ 語言
  （含 UD_Japanese-GSD / UD_Japanese-PUD）→ **無 ja 專屬模型，但多語模型
  推理可處理日文**。官方 demo `sent_split.py` 用中日英混合文本驗證
  （日文片假名 + 「」 + ！正確切句）。
- 組件機制 `hanlp/components/eos/ngram.py:69,191-242`：
  `NgramSentenceBoundaryDetector.predict(data, batch_size, strip=True)`，
  字符級（不需先 tokenize），掃描 `config.eos_chars` 標點 → window 樣本 →
  logits > 0 判 EOS → 依 offset 切句。**eos_chars 存於模型 zip config，
  本地未下載，日文標點（。？！）是否全在候選集需 spike 實測**（§7 驗證）。

**否決了什麼**：否決「ja 無 EOS → 本任務縮小為 zh-only」——多語模型已涵蓋
日文，無需縮小；否決「引進非 HanLP 句界引擎」（授權 + 成本，違反底層約束）。

**殘餘風險（已接受）**：日文標點在 eos_chars 的覆蓋需 spike 驗證（§7 V2）；
若 spike 失敗 → ja 走 regex fallback（§5），zh 不受影響。

### 2.2 Gate 2（句界 vs max_chars 共存）— 閉合

**選了什麼**：**EOS 句界是投影，不是重切**——Document segments 維持
`_split_text`（regex + 字數貪心）+ `batch_segments` 字數預算（
`segmenter.py:47-66,147-161`）完全不動。EOS 只在 sidecar 投影層記錄
「此 segment 可細分為哪些語言學句子」。

**為什麼**：① 若 EOS 重切 segments → `source_digest`（含
`segment.index + segment.source`，runstore.py:37-52）變 → 全書重標註 **且**
manifest 斷點失效 → 已譯部分重譯（燒 LLM，違反「貴的是 LLM」）；② occurrences
四元定位（text_index/segment_index）依賴現有 segments 結構，重切會使其靜默
失效（審查 F2）。投影路線**兩者皆避開**。

**代價**：消費端拿到的仍是「字數段」容器，句子邊界需在消費端再細分一次
（O(段數) 極小）；翻譯網格 AC 降級為「提供句子級細分能力」（§6.2）。

### 2.3 Gate 3（digest/analyzer 失效語意）— 閉合

**現況**：`nlp_chapter_is_valid`（runstore.py:314-350）兩項校驗：source_digest、
**analyzer_id**（**T05（2026-08-13）[定]**：schema_version 已移除，主上裁示
「不要 json schema version」；既有含舊欄位的檔仍判有效，Rerun 不影響）。
`analyzer_id` 目前 = MTL 模型名（runner.py:163-165，
`analyzer_id_for` runner.py:78-91）。`source_digest` 只 hash
（chapter.index, text_index, segment.index, segment.source）四元——**不含 EOS**。

**問題**：EOS 開關/模型變更 → source_digest 不變 → 舊句界被當有效（prd
Background 已寫死的靜默誤用風險）。

**選了什麼**：`analyzer_id` 擴充為複合身份：

```
analyzer_id = "<mtl_model>"                # EOS 停用（現況，向後相容）
analyzer_id = "<mtl_model>|eos:<eos_model>" # EOS 啟用
```

`nlp_chapter_is_valid` 的 analyzer_id 校驗（runstore.py:348）**既有邏輯即覆蓋**
——EOS 開/關或換模型 → analyzer_id 變 → 舊 sidecar 判無效 → 重標註（raw 非資產，
重跑便宜，主上價值觀）。**不改 runstore 校驗邏輯**，只改 runner 身份建構。

---

## 3. 資料契約（v1）

### 3.1 sidecar 欄位擴充（可選，V1 不 bump）

> **T05（2026-08-13）[定]**：`source_lang` / `schema_version` 兩欄位已移除
> （零讀者，見 spec 契約 SSOT）；`segments[].sentences` 可選欄位契約保留。

```json
{
  "chapter": 0,
  "analyzer_id": "NPCMJ_UD_KYOTO_TOK_POS_CON_BERT_BASE_CHAR_JA|eos:UD_CTB_EOS_MUL",
  "source_digest": "...",
  "segments": [
    {
      "index": 3,
      "tok": ["..."],
      "pos": ["..."],
      "ner": ["..."],
      "sentences": ["第 1 句。", "第 2 句。"]   // NEW 可選欄位；EOS 停用/失敗 → 缺省
    }
  ],
  "lexical_evidence": {}
}
```

| 欄位 | 語意 | owner |
|---|---|---|
| `segments[].sentences` | **可選** `list[str] | 缺省`。該 segment source 的 EOS 句界細分（拼接後 == source，逐句原文）。EOS 停用、模型不可用、或模型輸出為空 → **不寫此欄位**（行為與現況相同） | HanLP runner（唯一寫入者） |
| `analyzer_id` | 複合身份（§2.3）。**EOS 停用時格式與現況 byte 相同**（向後相容，既有 sidecar 不因此失效） | runner `analyzer_id_for` |

**契約決策（審查 F1 閉合）**：`sentences` 為**可選欄位**——**schema_version 已
移除（T05，2026-08-13，主上裁示「不要 json schema version」）**，sidecar 現行
無版本欄位、不需 bump。理由：① meta v12 硬契約「V1 不遷移」針對
confidence/provenance 不進 sidecar——語意是「修正載體不遷移」，非「欄位永凍」；
② 可選欄位對舊檔**零破壞**（缺欄位 ≠ 無效，`nlp_chapter_is_valid` 兩項校驗
不受影響）；③ 要句界 → 開 `token_eos` 重跑 `prepare-nlp`（analyzer_id 變 →
自動重標註），無需版本遷移。**結論：不 bump 版本，不與 T03 協商版本遞增
（本設計已替代 T04 prd 中「加入時遞增 NLP_SCHEMA_VERSION」的舊提議——該提議
與 v12「V1 不遷移」矛盾，v1 設計以可選欄位解）。** **T05（2026-08-13）[定]：
schema_version 欄位已移除（主上裁示「不要 json schema version」）——「不 bump
版本」的結論由「欄位整個移除」取代；`sentences` 可選欄位契約與「缺欄位 ≠
無效」語意不變。**

### 3.2 與 corrections/refined 的關係（審查 F2 閉合）

- segments 結構不變 → **occurrences 四元定位不變** → corrections 零影響。
- `refined[chapter]` 綁 source_digest（不變）→ refine 冪等不受 EOS 影響。
- **EOS 變更 → analyzer_id 變 → sidecar 重標註 → 重標註後 refined 的
  source_digest 不變 → refine 記錄仍匹配**——此為**正確語意**：源文沒變，
  corrections 與 refine 皆有效；只有 raw 句界投影重算（便宜）。

### 3.3 與 T02 `token_eos` 開關的介面

- `config.yaml:58` `token_eos: auto|yes|no`（config.py:193 已落地）。
- runner.py:167-183 已具 `eos_enabled` / `eos_model_name`（白名單校驗），
  **但無載入/切分邏輯**（:169 註釋明言屬 T04）——本任務補上載入 + 投影寫入。
- **既有測試更新**：`tests/test_nlp.py:642-658` 的
  `test_token_eos_yes_ja_no_eos_model` 語意為「ja 無 EOS 模型」——v1 設計
  ja 用多語模型，該測試需改為「ja 使用 UD_CTB_EOS_MUL 多語模型」。
- spec 校準：`.trellis/spec/backend/flow-diagrams.md:265`「token_eos 為
  EOS 選擇/校驗開關（非句分割執行）」——維持，本任務只補執行面。

---

## 4. 資料流（EOS 投影一輪）

```
① prepare-nlp（token_eos=yes）
     HanLP MTL（tok/pos/ner）→ parse_segment（runner.py:205-223，不改）
     EOS 模型 lazy load（沿用 _PIPE_CACHE，key 含 eos 身份）
     → 對每 segment.source 呼叫 NgramSentenceBoundaryDetector.predict
     → segments[].sentences 寫入 sidecar（runner 唯一寫入者）
     analyzer_id = "<mtl>|eos:<eos_model>"
② nlp_chapter_is_valid（runstore.py:314-350）
     source_digest / analyzer_id 兩項校驗（T05：schema_version 已移除，Rerun 不影響）
     EOS 開/關/換模型 → analyzer_id 變 → 舊檔無效 → 重標註（自動）
③ 消費端（T08 review-nlp --sentence 細分，選用）
     讀 sidecar → segments[].sentences 存在 → 該 segment 細分為句子
     無 sentences 欄位 → 原 segment（行為與現況相同）
```

---

## 5. Fallback 與錯誤處理

| 情境 | 行為 |
|---|---|
| `token_eos` 停用 / `eos_enabled` False | 不載 EOS；`sentences` 不寫；analyzer_id 與現況 byte 相同（**零退化**） |
| EOS 模型載入失敗（網路/本地缺檔/白名單外） | 記 warning，**不中斷管線**；該章 `sentences` 缺省 → 消費端原路；analyzer_id 不含 eos 段（下次重跑若模型可用會補上） |
| EOS 輸出為空 / 與 source 拼接不符 | 該 segment 不寫 `sentences`（防寫入無效句界）；不 raise（Agent 契約：單點失敗不中斷）。**`\u3000` 排版線索保護（2026-08-13 主上裁示，重排願景）**：`\u3000`（U+3000 全形空格）= 小段落分隔（≈ `<br/>`），是排版線索非垃圾——**C' 已落地**：predict 前 `\u3000`→`\x01` 佔位、predict 後還原（runner.py `_sentence_projection`），join(sentences) == source 逐字元成立、`\u3000` 保留句首。實測：佔位符零干擾 EOS 斷句（5/5），419 段全量 join-fail **324 → 0**。重排契約見 `08-13-zh-tw-full-reflow` task |
| ja 日文標點不在 eos_chars（spike 驗證失敗） | ja 走 regex fallback：不寫 `sentences`；zh 不受影響（§7 V2 判定） |
| 舊 sidecar（無 sentences 欄位） | **有效**（V1 不 bump）；無句界能力，不重跑、不報錯 |

錯誤處理沿 `.trellis/spec/backend/error-handling.md` 例外階層：模型載入
失敗用既有 HanLP 載入異常路徑（runner 既有 `_ensure_pipe` 模式），EOS
投影失敗**一律降級不中斷**。

---

## 6. 消費端契約（T08 介面，首版選用）

### 6.1 review-nlp `--sentence` 細分（交給 T08，本任務只定契約）

- `--sentence S` 定位語意不變（segment_ref `ch{N}:text{M}:seg{K}`，
  review_evidence.py:48-50）。
- **新選項（可選，T08 決定是否首版加）**：`--sentence S --subsentence i`
  或 `--sentence S` 命中 segment 時若存在 `sentences`，diff/refine 範圍可
  細分到第 i 句（segment source 的 substring 定位）。
- 無 `sentences` → 細分不可用，行為與現況相同。

### 6.2 翻譯網格 AC 降級（審查 F5 閉合）

- prd AC「翻譯輸出網格粒度為句子級」**降級**為「**提供句子級細分能力
  （句界投影），消費端選用**」。理由：translator 消費的是 `_pack_contiguous`
  字數批次（orchestrator.py:2929-2943），不改 batch packing 的前提下
  「網格句子級」不可兌現；句子級翻譯網格列為後續（EOS 投影落地後再議）。

---

## 7. 驗證計畫

### V1 單元/契約測試（無需真模型）

- `eos_enabled` / `eos_model_name`（zh/ja 皆回 UD_CTB_EOS_MUL；白名單校驗）
- analyzer_id 複合：EOS 停用 → `<mtl>`（與現況 byte 相同）；EOS 啟用 →
  `<mtl>|eos:UD_CTB_EOS_MUL`；`nlp_chapter_is_valid` 對 analyzer_id 變更
  判無效（fake runner，不跑真模型）
- sidecar 寫入：EOS 啟用 → `sentences` 寫入（mock predict 回固定句界）；
  EOS 停用/失敗 → 無 `sentences` 欄位，其餘欄位與現況相同
- fallback：predict raise → 不中斷、不寫欄位
- 舊 sidecar（無 sentences）→ `nlp_chapter_is_valid` 仍有效

### V2 gate spike（真模型）— 已執行（2026-08-13）

**結果：通過** ✅（`hanlp.load(UD_CTB_EOS_MUL)`，模型 5.4MiB 下載至
`~/.hanlp/eos/`）：

- `eos.config.eos_chars = ['\n','；','!','"','？','。','！','؟','：','-','.','»','।','”','…','?','۔',',',';','．','_','“','·','」','－',']',':']`
- **ja 標點（。！？）全在 eos_chars（missing: NONE）** → ja 正式啟用成立
- ja 品質：`彼女は言った。「本当に、大丈夫なの？」そう聞かれて、僕は頷いた。`
  → `['彼女は言った。', '「本当に、大丈夫なの？」', 'そう聞かれて、僕は頷いた。']`
  （`。」` 引號內句界正確）
- batch 模式（list[str]）正常
- **已知限制（非阻塞）**：混合中英 + 直引號 edge case 開引號被吞
  （`"你好！！！` / `"——他说。` 切兩段）——zh/ja 源文多用「」/「」對應良好；
  EOS 是投影、消費端選用，且不落 Document，風險已列 §9
- 判定：**ja 正式啟用**（無需 fallback）；直引號 edge case 記錄為消費端
  已知限制，不阻塞本任務。

### V3 回歸

- EOS 停用路徑：既有 `prepare --nlp` 行為 byte 相同（analyzer_id 不變）
- occurrences/corrections 測試全綠（segments 結構不變）
- `uv run pytest` + `uv run ruff check .` 全綠

---

## 8. 實作要點（進 implement.md 前摘要）

| # | 檔案 | 變更 |
|---|---|---|
| 1 | `trans_novel/nlp/runner.py` | `_EOS_MODELS` 加 ja 鍵（同 UD_CTB_EOS_MUL）；`eos_model_name` 放寬 ja；lazy load EOS pipe（`_PIPE_CACHE`，key 含 eos 身份）；`parse_segment`/`run_document` 補 `sentences` 投影寫入；`analyzer_id`/`analyzer_id_for` 複合化 |
| 2 | `tests/test_nlp.py` | 更新 `test_token_eos_yes_ja_no_eos_model`（ja → 多語模型）；新增 V1 契約測試 |
| 3 | `config.yaml`（樣例註釋） | 若有需更新 token_eos 註釋（「屬 T04」→ 已落地） |
| 4 | `.trellis/spec/backend/` | flow-diagrams.md 句界投影段落（Phase 3.3） |

不改：`runstore.py`（校驗邏輯已覆蓋）、`segmenter.py`（Document 切分不動）、
`corrections`/`refine.py`/`orchestrator.py`（消費端 T08 另行）。

## 9. 風險與回滾

| 風險 | 緩解 | 回滾 |
|---|---|---|
| ja 標點不在 eos_chars | V2 spike 先驗；失敗走 ja fallback | 關 `token_eos` → analyzer_id 回 `<mtl>` → 舊 sidecar 恢復有效 |
| EOS 句界品質差（過度切句） | 投影不落 Document（消費端選用）；消費端可只用部分句界 | 不影響現行翻譯路徑 |
| `sentences` 寫入與 source 不符 | 拼接驗證，不符不寫 | 重跑 prepare-nlp |
| analyzer_id 複合誤破壞既有 sidecar | EOS 停用時 byte 相同（向後相容測試 V1） | 無（停用即恢復） |

## 10. 警示（給未來 AI）

- **EOS 是投影，不是重切**：Document segments / occurrences / corrections
  一律不動；誰把 EOS 做成「重切 segments」誰就引爆全書重譯 + corrections
  靜默失效（審查 F2/F3）。
- **schema_version 已移除（T05，2026-08-13）**：sidecar 現行無版本欄位。
  `sentences` 是可選欄位；「加入欄位就遞增版本」是 T04 prd 舊提議，與 v12「V1
  不遷移」矛盾，v1 已解（§3.1 契約決策），T05 後「版本欄位整個移除」。
  警示：**勿復辟 schema_version/source_lang**——零讀者欄位不寫 sidecar（Rerun
  不影響）。
- **analyzer_id 複合是失效機制**：EOS 變更靠 analyzer_id 變自動重標註，
  不靠 source_digest（它不涵蓋 EOS）。
- **ja 沒有專屬 EOS**：UD_CTB_EOS_MUL 是多語模型，zh/ja 共用；別再去
  找「ja EOS」。
- **勿自行 commit**（AGENTS.md 硬門檻）：commit message 寫 `./git_commit_msg`，
  主上確認後才執行。
