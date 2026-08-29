# 設計 v10（final）— LLM 修正 POS/NER 標注閉環：主上意圖原典 + 完整決策軌跡

> **本文檔是 high-entropy 意圖原典**：完整保留主上在對話中給出的原始意圖、
> 每一版設計的偏航與糾正過程、主上原話、底層約束與代價，供任何未來 AI session
> 完整理解「為什麼這樣設計」，而非只看到結論式摘要。
>
> 主上明確批評（2026-08-12）：「You're previous update are useless and let other
> AI session always misleaded. you bad always.」「You always summary my context
> into low entropy text.」——**教訓：不得把對話脈絡壓成結論，必須擴展重寫為
> high-entropy context。**
>
> 本文檔分三層：
> - **§0 主上意圖原典**（對話軌跡，最優先閱讀）
> - **§1 版本軌跡**（每版設計的完整內容、偏航原因、代價，不刪）
> - **§2+ 最終設計**（v10 定稿：契約、流程、檔案）

---

## §0. 主上意圖原典（對話軌跡，2026-08-12）

### 0.1 問題的起點

主上手上有一批 **fine-tuned NER 產物**（更可信的 token/實體序列），要修正
舊的 POS 標注（HanLP 預測，R-18 語料不可信）。最初的指令：

> 「我需要的是一個 loop: 它 review 每個 initial POS（可能是 HanLP 或
> tokenized sequence 的產物），讓 LLM 確認/修正/回寫。」

### 0.2 主上的底層約束（從對話中反覆強調，不可違背）

| # | 約束 | 原文/來源 | 設計含義 |
|---|---|---|---|
| C1 | **不信任本地 LLM** | 「不信任本地 LLM」 | 必須用 cloud LLM（config tier）|
| C1′ | **tier ≠ provider（Oracle review 2026-08-12）** | `refine_tier: strong` 是品質等級，非 provider | C1 的保證 = **操作前提**：`llm.provider` 須為 cloud provider（deepseek/openai/openrouter/gemini 等），非 ollama/vllm 本地；smoke（Oracle #6）實跑真 provider 驗證。不得以 tier 隱含 cloud 保證 |
| C2 | **不信任 HanLP 的 POS/NER 標注** | 「不信任 HanLP」 | HanLP 標注只是「初始值」，必須被 LLM 覆核 |
| C3 | **主上不懂 JA，只能看最終 ZH 譯文** | 「不懂 JA，只能看最終 ZH 譯文」 | 主上的審核介面 = ZH 譯文；這是唯一人工回饋通道 |
| C4 | **不要 LLM 審 ZH 譯文** | 「你錯了。不需要 LLM agent 去審 ZH 譯文。我會自己看 ZH 譯文來判斷 POS / NER 標注對不對。」 | LLM 只修源文標注（POS/NER），不審譯文 |
| C5 | **fixer 全自動** | 「任何 fixer 都是自動的」 | 修正動作不逐步問主上 |
| C6 | **半自動 = 自動修正留 comment + confidence，低 confidence 透過 COMMENT 機制轉主上 review** | 「repo 已有 review/qa pipeline。人家會留下 comment, confidence level. level 不高的會透過特定的 COMMENT 讓我 review」 | 沿 repo 既有 review/qa 模式（glossary conflicts → resolve）|

### 0.3 三次方向糾正的完整軌跡

#### 第一次偏航（我的錯）：設計了「LLM 批量審核 + 自動閉環」

- 我最初的設計：LLM 偵測 glossary + 自動閉環（類似 reviewer.py 模式）。
- 主上否決：「No, it's loop steps: 1. manually refine glossary terms
  2. dump glossary terms as global asset and can pass into HanLP dict」。
- 主上強化：「FUCK YOU! it is like data science data cleaning loop!」——
  **這是資料清理循環：人工是審核者**（當時的方向：人工 refine → dump 資產 →
  HanLP dict 注入反哺斷詞）。此方向後來被第三次糾正取代，見 0.4。

#### 第二次偏航（我的錯）：設計了「LLM 審 ZH 譯文」

- 我設計 v4-v6：LOOP 三驗證門、G4 人工金標、TranslationScrutinizer 審譯文。
- 主上否決：「**你錯了。不需要 LLM agent 去審 ZH 譯文。我會自己看 ZH
  譯文來判斷 POS / NER 標注對不對。**」
- 主上補充半自動定義：「我如果覺得 ZH 譯文錯了，我應該做什麼 persistent
  annotation 來重跑一次 pipeline」「任何 fixer 都是自動的。repo 已有
  review/qa pipeline。人家會留下 comment, confidence level. level 不高的
  會透過特定的 COMMENT 讓我 review」。

#### 第三次糾正（定稿方向）：主上親寫 6 步規格

> 「對不起，這不我要的。我要的是這個:
> 1. `prepare-nlp` command
> 2. Use HanLP to token / POS / NER.
> 3. use LLM to 修正/回寫 POS 標注（POS.json 可能是 nlp JSON 的側車檔，或
>    HanLP 的 POS 詞典）by all book。with default confidence level upper
>    (should be in config.yaml)
> 4. following `translate` command. and I review final ZH translation and
>    I found error:
> 5. Use `review-nlp` command to review/refine POS /NER by chapter or by
>    stance with arg to override confidence level upper.
> 6. Use `translate` command to translate again」

這是 v8/v9 的骨架，一字不改。

### 0.4 三個後續定案（主上明確回答）

1. **by stance = by sentence + by paragraph 都要**（1A + 1B）：`--sentence S`
   （segment 級，`ch{N}-text{M}`）+ `--paragraph P`（段落聚合級）都要，
   可與 `--chapter` 組合。
2. **translator 直接吃 nlp 標注**（選項 B）：勘察發現「translator 不吃 nlp」
   後，主上回：「Yes, I want translator to reference or 直接吃 nlp」——
   不走 glossary 間接通道，overlay 後標注進 translator prompt。
3. **low-confidence 出口**：主上原提「maybe confidence is nlp/ch*.json's
   key. with `review-nlp --show-low`」——Oracle 審查後修正為 confidence 帶
   key 留 **correction ledger**（sidecar 維持 V1 schema 不遷移），
   `--show-low` 掃 ledger。**精神不變：低 confidence 可查、可轉人工**。

### 0.5 為什麼最終設計長這樣（第一性原則重構）

- **問題本質**：源文 POS/NER 標注錯 → 譯文錯。主上看譯文（C3）發現錯 →
  需要一條「譯文錯誤 → 源文標注修正」的回饋迴路。
- **誰來修**：LLM 修源文標注（C4：不修譯文）；全自動（C5）；低 confidence
  轉主上（C6）。
- **主上看到什麼**：prepare-nlp（全書自動修 POS）→ translate → 看譯文 →
  review-nlp（針對性修 POS/NER）→ translate。就這六步。
- **信任模型**：LLM 修正品質不可全信 → confidence 門檻（config.yaml 可調、
  review-nlp 可覆蓋）；高 confidence 自動寫入、低 confidence 留 ledger 供
  主上 `--show-low` 檢視。沿 repo 既有「自動產建議 + 人工裁定少數」模式
  （glossary conflicts → resolve、review arbitration unresolved）。

### 0.6 v10 實產物契約對齊（2026-08-12，章節 JSON 實證審查）

> 觸發：主上要求讀實際 `state/<book>/chapters/ch{N}.json` 找 good design。
> 對抗性審查發現 v9 與真實產物 5 處錯位，v10 修正（方向不推翻）。

| # | v9 缺陷（實證） | v10 修正 |
|---|---|---|
| 1 | occurrence 定位 key `{chapter, segment, token}` 語意未定義——`text_segments` 過濾非空段後 index 不連續（models.py:55-57），章內原始 `segment.index` ≠ text 序 | **雙 key：`{chapter, text_index, segment_index, token}`**；text_index = text_segments 過濾後序、segment_index = chapter JSON 原始 index；與 `SegmentRef.ref = ch{N}:text{M}:seg{K}`（review_evidence.py:40-57）同構 |
| 2 | `--sentence ch{N}-text{M}` 格式與既有 SegmentRef.ref 不一致 | `--sentence` 改沿 **`ch{N}:text{M}:seg{K}`**；解析沿 review_evidence.py:140 segment_ref |
| 3 | per-chapter refine provenance 無落點（冪等契約懸空） | ledger 加 **`refined: {chapter: {kinds, revision, updated_at}}`**；`mark_refined`/`is_refined`（ledger.py） |
| 4 | apply_fixes「upsert ledger + overlay」雙寫 vs sidecar 寫入者契約（僅 runner + overlay）矛盾 | **apply_fixes 只寫 ledger**；overlay 一律由 `apply_pos_ner_overlay` 整檔確定性重建 |
| 5 | 全書 LLM pass 對表紙/目次等無正文章燒 token（實證 ch0 表紙 3 段、ch1 目次 10 段） | **無 tok 段/無實質正文章跳過 refine**（sidecar 仍產，僅跳 LLM pass） |

補充實證事實（v10 記錄，供未來 session）：
- `nlp/` 目錄在 meta 任務實作前**不存在是預期**（prepare-nlp 才產 sidecar）；
  不得以此質疑設計（主上 2026-08-12 糾正）。
- `chapter.meta.source_digest` 是**中文摘要文字**（非 hash），與 nlp sidecar
  的 `source_digest`（SHA-256，runstore.py:37 `source_chapter_digest`）**同名
  異義**；spec 引用時須指明是 runstore 的 SHA-256 digest。
- 定位 key 出處：`Segment.index` = 章內原始序；`text_segments` = 過濾
  `source.strip()` 非空段（models.py:54-57）；`SegmentRef` 持
  global_ordinal/chapter/text_index/segment_index 四元（review_evidence.py:
  40-53）。

---

## §1. 版本軌跡（DEPRECATED 歷史，完整內容，不刪）

> 每版保留：方向、內容、偏航原因、代價。任何未來 AI 讀到舊設計時必須知道
> 它為什麼被廢棄，避免重蹈。

| 版本 | 狀態 | 方向 | 內容 | 廢棄原因（含主上原話） |
|---|---|---|---|---|
| v1 | DEPRECATED | 線性 | LLM 標注修正 → 翻譯，無閉環 | 無收斂機制，不是 loop |
| v2 | DEPRECATED | LOOP 三驗證門 | 形狀/共識/生效三門 | Oracle 判機器門只能證「形狀」，共識/生效不成立 |
| v3 | DEPRECATED | 字典資產注入 | 修 tok 依賴 + HanLP dict 注入 | 方向偏離：主上要的是「修正標注」，非「注入斷詞」 |
| v4 | DEPRECATED | 審譯文 + 人工金標 | 吸收 Oracle NO-GO：G4 人工金標、G2 規則定死、穩定收斂 | 仍以「LLM 審譯文」為核 → 主上否決 |
| v5 | DEPRECATED | 對齊 repo review/qa | 沿 reviewer/arbitration 模式 | 同上，未脫「審譯文」框架 |
| v6 | DEPRECATED | 譯文審核介面 | TranslationScrutinizer 審 ZH 譯文 | 主上：「不需要 LLM agent 去審 ZH 譯文。我會自己看」 |
| v7 | DEPRECATED | annotation store | persistent annotation + Diagnoser + pending 清單 | 主上：「對不起，這不我要的」+ 重述 6 步規格 |
| v8 | DEPRECATED | 主上 6 步直譯 | prepare-nlp/review-nlp/translate 閉環 | Oracle：資料契約未閉合（V2 schema / SSOT / occurrence）|
| **v9** | DEPRECATED | 主上 6 步 + Oracle 契約修正 | Oracle 六項落地契約閉合 | v10：實產物契約對齊（occurrence 雙 key / refined / overlay 單寫入者）|
| v10 | DEPRECATED | v9 + 章節 JSON 實證契約對齊 | occurrence 雙 key（SegmentRef 同構）/ `refined` provenance / **apply_fixes 只寫 ledger + overlay 覆寫 sidecar** / 無正文章跳過 | **被推翻**：Oracle P0——overlay 覆寫唯一 raw baseline → 無法由 ledger 確定性重建 sidecar、from-match 失效；主上另否決「分太多 json」（pos.json/ner.json 雙檔）|
| v11 | DEPRECATED | v10 + baseline 分離（新增 ch{N}.baseline.json） | 試圖修 P0：baseline 分離 | **主上否決**：「Why so many json?」——sidecar=baseline 快取、glossary loop 才是參考 |
| **v12** | **CURRENT** | v11 + 主上定案 A | **sidecar = 只讀 raw**（永不覆寫）/ **corrections.json 單檔合一（POS+NER 帶 kind）** / **overlay = 消費端（translate）即時純函數不落盤** / review-nlp 只寫 corrections；繼承 v10 雙 key + refined + 半自動 + 無正文跳過 + cloud allowlist + --force | — |

### v3 舊方向（glossary dump 資產 → HanLP dict 注入）為何作廢

- 舊方向：人工 refine glossary → dump `assets/glossary/{lang}.json` →
  `hanlp.load(dictionary=資產)` 反哺斷詞。
- 作廢原因：主上第三次糾正把方向改為「**LLM 自動修正 POS/NER 標注 +
  translator 直接吃**」。dump/dict 注入的斷詞反哺若未來仍需要，屬 T06
  （prepare-nlp-cmd）範圍，不在本任務。**本任務不實作 dump/dict 注入**。

---

## §2. Oracle 審查（2026-08-12，判 v8 NO-GO → v9 修正）

> Oracle 用第一性原則 + 對抗性審查 + geju/goudi。**方向不推翻**（主上規格
> 不動），六項落地契約問題 v9 逐項修正：

| # | Oracle 缺陷 | v9 修正 |
|---|---|---|
| 1 | confidence 寫入 sidecar 需 V2 schema/遷移；現 pos[] 字串、ner[] span（runner.py:199-209），schema 嚴驗（runstore.py:304-338） | **confidence 不進 sidecar**。correction ledger（pos.json/ner.json）帶 confidence + provenance；sidecar 保持 V1 schema 不遷移（衍生投影）|
| 2 | metadata word→{pos,...} 不能直接作 HanLP dict_tags 的 word→tag | **ledger = 唯一 SSOT**；sidecar 是投影（overlay 重建）；T06 從 ledger 生成 dict_tags 投影（word→tag 純映射）|
| 3 | 按 target 全書覆寫 → 同詞異義/未切詞必誤覆寫 | **fix 必帶 occurrence**（chapter/segment/token-span/from-match）；僅明確全域規則（scope=global）才升 ledger 全域條目 |
| 4 | prepare 僅修 POS（prd），design 卻修 NER → 不一致 | **prepare-nlp 只 filter kind=pos**；review-nlp 修 pos+ner（主上規格本就如此）|
| 5 | sidecar、POS/NER.json 都可寫，優先序/跨章重算未定；LLM 重跑隨機 | **ledger revision + 翻譯前覆蓋重建**（從 ledger 確定性重建 overlay，消隨機）|
| 6 | implement 全 mock，無真實驗證；--paragraph 編號/映射未定 | **補真 HanLP + 真 provider smoke**；--paragraph = 章內 text_segments 連續塊（沿 _pack_contiguous 包裝，CLI 顯示段落序）|

**Oracle geju 判斷**：「正確目標 = per-book correction ledger 驅動衍生
sidecar，不是三份可寫真相。」
**Oracle goudi 判斷**：「最小步 = 真實單章、固定 sidecar、單一 span POS
修正 → overlay → 捕獲 prompt → live smoke；無法穩定定位 span 或重跑結果
漂移即停。」

---

## §3. 最終設計（v10）：閉環 6 步

```
1. prepare-nlp <input>
     HanLP tok/pos/ner → sidecar（state/<book>/nlp/ch{N}.nlp.json，現有 V1）
     LLM 全書自動修正 POS（filter kind=pos）→ correction ledger pos.json
     （conf ≥ config 門檻自動寫；低 confidence 留 ledger 帶 key 不套用）
2. translate <input> → 主上讀 ZH 譯文
3. 發現譯文錯（源文 POS/NER 標注錯 → 譯錯）
4. review-nlp <input> [--chapter N] [--sentence S] [--paragraph P]
     [--confidence X] [--show-low]
     範圍內 LLM review/refine POS+NER，X 覆蓋 config 門檻
5. translate <input> 重譯 → 主上再看
6. 收斂：譯文對 / 無新修正
```

### 3.1 半自動定義（沿 repo 既有模式）

- LLM fixer **全自動**跑（不逐步問主上）；
- confidence ≥ 門檻 → 自動寫入 ledger + overlay 重建（主上無感）；
- confidence < 門檻 → 留 ledger 帶 confidence key（可查）；
- `review-nlp --show-low` → 列出低 confidence 項轉主上檢視（COMMENT 機制，
  同 glossary conflicts → `glossary resolve` 模式）。

### 3.2 產物契約（ledger SSOT + sidecar 投影）

- **nlp sidecar**（現有，**V1 schema 不遷移**）：
  `state/<book>/nlp/ch{N}.nlp.json` — `{chapter, source_lang, analyzer_id,
  schema_version:1, source_digest, segments:[{index, tok[], pos[], ner[]}],
  lexical_evidence}`（runner.py:250-260, runstore.py:200-207）。
  **sidecar = 衍生投影（只讀）**。
> **Oracle review 2026-08-12 修正（寫入者語意閉合）**：早期 v8 表述
> 「唯一寫入者 = overlay」與「HanLP 先產 sidecar」看似矛盾，實為兩階段產物：
  > - **raw baseline**（首寫者 = HanLP runner）：`prepare --nlp` / `prepare-nlp`
  >   的 HanLP 標注直接落盤 = 未套 ledger 的原始標注（V1 schema，含
  >   `source_digest`）；
  > - **overlay 產物**（寫入者 = `apply_pos_ner_overlay`）：同檔被覆寫為
  >   「baseline + 已套用 ledger 修正」的確定性結果（Oracle #5）。
  > 語意統一為：**sidecar 只由兩類寫入者碰——HanLP runner（寫 baseline）與
  > overlay（覆寫為修正後產物）；任何其他路徑寫 sidecar 都是違約**。已套用
  > 的 ledger revision 由 ledger 自身 `revision` 欄位承載（sidecar V1 不新增
  > 欄位、不遷移）。
- **correction ledger**（新增，**唯一 SSOT**）：`state/<book>/nlp/pos.json`：
```json
{"schema_version": 1, "revision": 7,
 "refined": {"3": {"kinds": ["pos"], "revision": 7, "updated_at": "..."}},
 "entries": [
  {"target": "ペニス", "pos": "NR", "from": "NN",
   "occurrences": [{"chapter": 3, "text_index": 15, "segment_index": 17, "token": 5}],
   "scope": "global", "confidence": 0.97,
   "comment": "專名（器官），pos 應為 NR",
   "source": "prepare-nlp|review-nlp", "updated_at": "..."}]}
```
  `ner.json` 同構（`"ner": "B-ORG"`）。每條必帶：
  - `occurrences`（Oracle #3，**v10 雙 key**）——chapter/**text_index**/
    **segment_index**/token 四元（text_index = text_segments 過濾後序、
    segment_index = chapter JSON 原始 index，與 SegmentRef 同構）；
    from-match 驗證（現標注 == from 才套用，防錯位）；
  - `refined`（v10）——per-chapter refine provenance（kinds/revision/
    updated_at），refine 層冪等判斷用；
  - `scope`：`global`（全書一致，T06 升 dict_tags 投影）/ `local`（僅列舉
    occurrence）；
  - `confidence` + `from` + `comment` + `source` + `updated_at`（provenance）。
- **T06 投影**：從 ledger 生成 `word→tag` 純映射傳 HanLP dict_tags
  （Oracle #2——ledger metadata 不能直接作 dict_tags，投影在 T06）。
- **--show-low**（主上定案 3 精神）：掃 **ledger** 中 confidence < 門檻的
  條目（sidecar 維持 V1 schema，不寫 confidence）。

### 3.3 命令面

#### `prepare-nlp <input> [--confidence X]`

1. HanLP tok/pos/ner per chapter（現有 runner 邏輯，不改）→ 寫 **raw baseline**
   （上述 §3.2 語意：未套 ledger 的原始標注）。
2. LLM 修正 pass（全書，per chapter batch，kinds=["pos"]；**以 per-chapter
   refine provenance 判斷是否已跑過，非 sidecar digest**——Oracle review
   2026-08-12；既有有效 sidecar 未跑過 refine 仍須完成全書 pass）：輸入 = source
   text + HanLP pos/ner + tok + tagset 白名單提示（CTB/npcmj）；輸出 =
   修正建議（必帶 occurrence 定位）：
```json
{"fixes": [
  {"kind": "pos", "target": "ペニス", "from": "NN", "to": "NR",
   "occurrences": [{"chapter": 3, "text_index": 15, "segment_index": 17, "token": 5}],
   "scope": "global", "comment": "專名（器官）", "confidence": 0.97},
  {"kind": "pos", "target": "橋", "from": "NN", "to": "NR",
   "occurrences": [{"chapter": 1, "text_index": 3, "segment_index": 3, "token": 2}],
   "scope": "local", "comment": "此處為人名，僅本處", "confidence": 0.85}
]}
```
3. 套用規則（全自動）：
   - confidence ≥ 門檻 → 寫入 ledger pos.json（upsert，revision+1；同
     target+occurrence 衝突 → 高 confidence 勝，低者記 comment）；
   - confidence < 門檻 → 留 ledger 帶 key，不套用（--show-low 可掃）；
   - scope=global 且無歧義 → 全域條目（T06 升投影）；scope=local → 僅列舉
     occurrence 套用；
   - **apply_fixes 只寫 ledger**（v10：sidecar 不動）；章成功 refine 後更新
     ledger `refined[chapter]`（kinds/revision/updated_at）。
4. overlay 重建：**一律由 `apply_pos_ner_overlay` 從 ledger 確定性重建**
   sidecar 標注（消 LLM 重跑隨機；sidecar 寫入者僅 HanLP runner + overlay）。
5. 冪等：digest 未變 → 跳過該章（runner.py:242 模式）；**refine 層以
   ledger `refined[chapter]`（kinds+revision）判斷**（v10 落點）；無正文
   章（表紙/目次，無 tok 段）跳過 LLM pass。

#### `review-nlp <input> [--chapter N] [--sentence S] [--paragraph P] [--confidence X] [--show-low]`

- 範圍（可組合；缺省 = 全書）：
  - `--chapter N` 單章；
  - `--sentence S` 單句（segment_ref **`ch{N}:text{M}:seg{K}`**，沿
    review_evidence.py:140 segment_ref / :56 SegmentRef.ref）；
  - `--paragraph P` 段落（章內 text_segments 連續塊，沿 _pack_contiguous
    L2929 包裝；CLI 顯示段落序）；
- `--confidence X` 覆蓋 config 門檻；
- `--show-low`：掃 ledger 列 confidence < 門檻條目（COMMENT 機制）；
- 流程：載入範圍 chapters → refine（kinds=["pos","ner"]）→ apply_fixes →
  印 diff（from → to + confidence + comment + occurrence）。

### 3.4 config.yaml（default confidence level upper）

```yaml
nlp:
  confidence_upper: 0.9      # 修正回寫門檻（default），review-nlp 可 --confidence 覆蓋
  refine_tier: strong        # LLM refine 用 tier
  refine_batch_size: 20      # per chapter 建議批
```
NlpConfig（config.py:172-184）擴充：confidence_upper / refine_tier /
refine_batch_size。

### 3.5 translate 吃新標注（主上定案 B：translator 直接吃 nlp）

- 通道：`prepare-nlp`/`review-nlp` → ledger 修正 → **確定性 overlay 重建
  sidecar** → `translate` 時 orchestrator 從 sidecar 讀標注 → 傳 translator。
- translator 改動（assemble/translator.py）：
  - `_call_batch` 加 `nlp_annotations: list[dict] | None = None`；
  - user prompt 加 `$nlp_annotations` 區塊（【專有名詞對照表】後、【前文
    譯文】前，沿 prompts.py:10 靜態→動態排列）；
  - system 加規則：源文 NLP 標注（tok/pos/ner）是理解輔助——專名、器官、
    人名、地點等按標注辨識，避免因詞義多義/分詞分歧誤譯；標注與語境衝突
    時以語境為準，不機械照搬。
- orchestrator 改動：翻譯步驟載入 sidecar 標注（無 sidecar → None 原路
  退化，向後相容）。
- overlay 函式 `apply_pos_ner_overlay(sidecar, ledger_pos, ledger_ner)`：
  從 ledger 確定性重建 segments pos/ner 欄位（sidecar=投影，不寫
  confidence，V1 schema 不遷移）；lexical_evidence 重聚供 extractor 用
  （extractor 間接通道保留，雙通道皆吃新標注）。

### 3.6 收斂準則

- 主上確認譯文正確 → 停；
- 一輪 review-nlp 後無新修正（ledger revision 無變化）→ 停（標注已穩）；
- 同 target+occurrence 連續 2 輪修正建議相同但主上仍不滿意 → 停，主上
  人工裁定。

---

## §4. 檔案變更清單（v10）

| 檔案 | 動作 | 對齊依據 |
|---|---|---|
| `trans_novel/nlp/refine.py` | 新增（PosNerRefiner + apply_fixes + apply_pos_ner_overlay）| Agent 基類 + Runner 模式 |
| `trans_novel/nlp/ledger.py` | 新增（ledger SSOT：upsert/revision/conflict/low-conf/投影）| store.py upsert_term 模式 |
| `trans_novel/agents/prompts.py` | 加 NER_POS_REFINE_SYSTEM/USER + _DEFAULTS；translator_system/user 加 nlp 標注規則與區塊 | prompts.py:33-73,503-537 |
| `trans_novel/cli.py` | 加 `prepare-nlp`（filter pos）/ `review-nlp`（pos+ner + 範圍 + --show-low）| cli.py prepare/review 模式（Typer）|
| `trans_novel/assemble/translator.py` | `_call_batch` 加 nlp_annotations 參數；system/user 加標注規則 | translator.py:22-65 |
| `trans_novel/pipeline/orchestrator.py` | 翻譯步驟 overlay 後傳 translator（無 sidecar 向後相容）| orchestrator 翻譯呼叫點 |
| `trans_novel/config.py` | NlpConfig 擴：confidence_upper/refine_tier/refine_batch_size | config.py:172-184 |
| `config.yaml` | nlp 區塊加三 key | 對照現有 token_mtl/token_eos/models |
| `state/<book>/nlp/pos.json` + `ner.json` | 產物（ledger，含 revision/occurrences/confidence）| repo 慣例 |
| `tests/test_refine.py` / `test_ledger.py` / `test_overlay.py` / `test_translator_nlp.py` | 新增 | runner/translator 測試模式 |
| `tests/test_cli.py` | 擴：prepare-nlp / review-nlp 命令路徑 | typer CliRunner 模式 |
| `tests/test_nlp_real.py` | 擴：真 HanLP + 真 provider smoke（Oracle #6）| test_nlp_real.py 現有模式 |

## §5. 不變的契約

| 契約 | 驗證 |
|---|---|
| glossary.db 是 SSOT | ledger 不觸 glossary store |
| **ledger 是修正 SSOT** | sidecar/投影皆衍生（確定性重建）|
| translator 對齊保證 | 等長數組 + 逐段兜底不破（translator.py:61-64,107-123）|
| 無 sidecar 退化 | nlp_annotations=None → 既有 translator 測試不破 |
| sidecar V1 schema 不遷移 | confidence/provenance 留 ledger，不寫 sidecar |
| Agent 契約 | _ask_json 失敗回退、stage 自動 |
| 冪等 | **兩層（Oracle review 2026-08-12）**：HanLP 層 digest 未變 → 跳過重標註；**LLM refine 層以 per-chapter refine provenance 判斷（非 digest）——既有有效 sidecar 未跑過 refine 仍須完成全書 LLM pass**（runstore.py:304 既有 + 修正）|
| 字典 key 正規化 | 與 glossary matcher 同（NFKC+casefold）|

## §6. 風險與緩解

- **LLM 修正品質不穩** → 高 confidence 門檻保守（0.9）；低 confidence 留
  ledger 不套用，主上 --show-low 檢視；失敗回退不中斷。
- **同詞異義誤覆寫** → occurrence 定位 + from-match 驗證；僅 scope=global
  才升 T06 投影。
- **translator prompt 變長** → nlp 區塊僅每段 tok/pos/ner 壓縮格式
  （`0: ペニス/NR`，無 ner 時省略），批上限 refine_batch_size 控制。
- **sidecar 標注與語境衝突** → system 規則：以語境為準，不機械照搬。
- **LLM 重跑隨機漂移** → ledger revision + overlay 確定性重建。
- **多章一致性** → ledger 是跨章共享 SSOT，overlay 重建後全章一致；
  review-nlp 改 ledger → 重譯全章生效。

---

## §7. 待確認 / 已定案

### 已定案（2026-08-12）

1. **by stance** = 1A + 1B：`--sentence S`（segment 級）+ `--paragraph P`
   （段落聚合級）都要，可與 `--chapter` 組合。
2. **translator 直接吃 nlp 標注**（選項 B）：overlay 後 sidecar 標注進
   translator prompt。
3. **low-confidence 出口**：confidence 帶 key 留 **ledger**（低 confidence
   項），`review-nlp --show-low` 掃 ledger 列出；sidecar 維持 V1 schema
   （Oracle #1 修正——主上原提「confidence 是 sidecar 標注的 key」，經
   Oracle 審查改為留 ledger，避免 V2 schema 遷移，精神不變）。

### 執行中（Phase 3.3 spec 更新，2026-08-12）

- 主上要求：用第一性原則、對抗性審查、geju + goudi + to_spec 更新
  所有 spec + 所有任務的 DESIGN/PRD（含 meta 與全部 child），舊內容
  標 DEPRECATED 保留為 appendix，並通過語言認知學團隊 review 確認意圖
  未過度精減。見 `.trellis/tasks/08-11-prepare-nlp-loop/` 及
  `.trellis/spec/backend/` 的同步更新。

---

## §8. v12 設計（2026-08-12，主上定案 A，CURRENT）

> 觸發：v10 實作被 Oracle 裁 NO-GO（P0：overlay 覆寫 raw baseline），主上
> 推翻整組設計並給出價值排序與「why so many json」質疑。v12 是 v10 的**最小
> 修正版**——只改三處硬合約，其餘繼承 v10 已驗證契約。完整工作規格見
> 同目錄 `prd.md` / `design.md` / `implement.md`（v12）。

### 8.1 主上原話（v12 決策依據，勿再犯）

1. **「HanLP 跑一次很貴（模型推斷）=> no true。LLM 跑才貴。為什麼我要引入
   nlp，就是他很快，還比較好。」** → HanLP 快、便宜、本地、可隨時重跑；
   **raw 不是資產，貴的是 LLM（cloud）**。sidecar 只讀 raw 即可，不需保護。
2. **「nlp 很快還比較好但又沒那麼好 60 分而已。LLM REVIEW 修過才 80 分，
   我還能續修才重要才 100 分。」** → 價值排序 NLP(60) < LLM auto-fix(80) <
   主上續修(100)；**設計核心 = 讓主上續修順暢**。
3. **「Why must splited to so many json? Keep source, final update state in
   one json?」** → 修正載體合一：pos.json/ner.json 雙檔 → **corrections.json
   單檔**（POS+NER 合一，entries 帶 `kind`）。
4. **「我都叫 task 是 LOOP 了，data cleaning loop 不能參考嗎」** → 人工裁決
   介面參考 glossary loop（extractor → term_conflicts → `glossary resolve`）；
   v12 的 `--show-low` 列低信心 corrections 項 → 主上手改 corrections.json。
5. **「我高估了機器的品質」** → 接受「機器 80 分、要人工續修」現實，不設計
   假閉環。

### 8.2 三處硬改（v12 vs v10）

| # | v10（被推翻） | v12（主上定 A） |
|---|---|---|
| ① | sidecar 可被 `apply_pos_ner_overlay` 覆寫為「baseline+修正」 | **sidecar = 只讀 raw baseline**（HanLP runner 唯一寫入者；apply_fixes/overlay/review-nlp 不得寫）|
| ② | pos.json + ner.json 雙檔 SSOT | **corrections.json 單檔合一**（POS+NER 靠 `kind` 區分）|
| ③ | overlay 落盤重建 sidecar | **overlay = 消費端（translate）即時純函數** `apply_pos_ner_overlay(sidecar, corrections) -> dict`，不寫檔 |

### 8.3 v12 閉環（最終 6 步）

```
1. prepare-nlp <input>
     HanLP tok/pos/ner → sidecar raw（只讀）→ LLM 全書修正 POS（kind=pos）
     → corrections.json（conf ≥ 門檻自動寫；低 confidence 留 key）
     （不 overlay 寫回 sidecar）
2. translate <input> → 主上讀 ZH 譯文            # overlay 即時套用（T09 接線）
3. 發現譯文錯（源文 POS/NER 標注錯 → 譯錯）
4. review-nlp <input> [--chapter N] [--sentence S] [--paragraph P]
     [--confidence X] [--show-low]
     範圍內 LLM refine POS+NER → 只寫 corrections.json（不碰 sidecar/chapters）
5. translate <input> 重譯 → 主上再看
6. 收斂：譯文對 / 無新修正
```

### 8.4 繼承 v10 的已驗證契約（不重述理由）

- occurrence 雙 key（chapter/text_index/segment_index/token，與 SegmentRef 同構）；
  from-match 驗證（Oracle #3）。
- `refined`（per-chapter refine provenance，冪等落點）。
- 半自動（confidence 門檻 + `--show-low` 轉人工，沿 glossary conflicts/resolve）。
- 無正文章（表紙/目次）跳過 LLM refine pass（省 token）。
- Oracle P1 仍有效：NER span 與真實 schema 相容（B-ORG ≠ msra 的 ORGANIZATION）、
  refined provenance per-ledger、cloud LLM allowlist 強制（C1′，ollama/vllm/fake
  須 --force）、`--force` 落地。
- 兩層冪等：HanLP digest 未變跳過重標註；refine 層以 `refined[chapter]` 判斷。

### 8.5 handoff 警示（給未來 session）

- 不把 HanLP 當貴資源；raw 可重跑可棄；貴的是 LLM（cloud）。
- 不設計 overlay 覆寫 sidecar；sidecar（若存在）只讀；修正只在 corrections.json；
  overlay 是消費端即時純函數。
- 先讀 repo code 再問主上；glossary conflicts/resolve loop 是參考範本。
- 主上續修（100 分）是設計核心；corrections.json 要有像 glossary resolve 的
  人工編輯介面（`--show-low` 列低信心項）。

### 8.6 T06 dict_tags 投影定案（主上 2026-08-12：BMESO + N-gram key）

> 主上原話（2026-08-12）：「I want NER's dict_tags with BMESO 標注集……
> update to spec about the usage from and the usage. And notice that dict_tags
> is N-gram to target NER. better **2 prefix + target NER** or **target NER +
> 2 suffix**。」
>
> 證據（HanLP 官方）：`Tagger.dict_tags` setter（tagger.py:205-225）key 支援
> str/tuple、value 支援 str/等長 tuple；`TupleTrieDict.parse_longest`
> （dictionary.py）trie 連續 n-gram 最長前綴匹配；demo_ner_dict.py /
> ner_stl.ipynb cell 9：`{('名字','叫','金华'): ('O','O','S-PERSON')}`。

- **NER dict_tags value = BMESO 標注集**（Begin/Middle/End/Single/Outside；
  HanLP 內部稱 IOBES，等價）：單 token 實體 `S-{TYPE}`、多 token `B/I/E` 拆分、
  非實體 `O`。**不是** corrections 的 msra span label（PERSON/ORGANIZATION），
  T06 投影時要轉。
- **key = N-gram tuple**（分詞後 token 序列，連續相鄰才匹配）：
  - 2 prefix + target：`{('前詞1','前詞2','實體詞'): ('O','O','S-TYPE')}`
  - target + 2 suffix：`{('實體詞','後詞1','後詞2'): ('S-TYPE','O','O')}`
  - 帶前後文避免同詞異義在全書誤覆寫。
- **from 的用法**：`from`（現標注）的 from-match 驗證只在 apply_fixes/overlay
  消費端；**dict_tags 投影不需要 from**（HanLP 按 n-gram 匹配即覆蓋）。
  POS 投影 value 直接用 pos tag（無 BMESO）。
- **來源**：scope=global 且 confidence ≥ threshold（同 overlay 門檻語意）；
  local 不入投影；同 target 多條保留首見（確定性）。
- 完整契約已同步 `flow-diagrams.md` 圖 2「T06 dict_tags 投影契約」與
  `glossary-guidelines.md` §6.3；`ledger.to_dict_tags_projection` docstring
  已標註（POS word→tag 基底，NER 由 T06 轉 BMESO N-gram）。
- **T06 交接**：08-11-T06-prepare-nlp-cmd 依此定案實作注入端。
