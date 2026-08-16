# Design — JA NER 修正架構 A2（迴圈 1-10）

> **版本狀態**：A2 現行契約（2026-08-16 主上四連裁示定案 + 本 session P0/P1a 裁示）。
> SSOT = `prd.md` + 本檔 + `implement.md` + `HANDOFF_0816_1041.md`（brainstorm 收斂）+
> `HANDOFF_0816_1241.md`（四連裁示）。主上原話 verbatim 內嵌本檔，不指涉別檔；
> 一字不改含錯拼。所有技術斷言標實錘出處；空想不參與決策（主上：「空想的 error
> 沒資格參與決策。找出實際 ja -> zh_TW 會錯的例子出來」）。

## 0. 設計動機（主上原話 verbatim，為什麼要 A2）

**tok/pos 不能修 ja NER（brainstorm 起點，HANDOFF_0816_1041.md:22-27）**：

> 「1. Since using HanLP will not accpet dict for TOK.
> 2. LLM suggest don't pass TOK / POS into LLM prompt, only pass NER into LLM prompt
> 3. Does fixing NER and refine NER will produce more NER tags?
> 4. Then Pass NER to existing analysis and glossary building
> I want to make sure fixing NER and re-run with refined NER will produce more NER tags?」

**Q5 答（迴圈觸發）**：

> 「NO, fixing NER should trigger glossary/analysis /translate.
> BUT IF TOK/POS + dict will not help NER, I want to drop TOK/POS」

**Q3 答（只傳 NER 的原因）**：

> 「A (passing POS + NER too norsy) + B (NLP POS will mislead LLM POS)」

**離題 Q3（dict_tags 修錯切）**：

> 「OK, does `MTL ner task dict_tags 直接注入` can fix MIS TOKEN issue?
> Like in some chatper and some stances, it's token list is `羽根/田女史`
> CAN I use NER/dict to fix it output `羽根田 (person)`? span two inner token?」

**推導**：主上要 NER 修正迴圈閉合（fix NER → 重跑 → 產生更多 NER → 進 analysis/
glossary/translate）；tok/pos 若幫不了 NER 就砍（ja 實錘三路皆死，見 §1）。本
design 的核心問題 = 「如何讓主上能續修 NER」（價值排序：主上續修 100 分 > LLM
修正 80 分 > NLP 初稿 60 分，master-quotes §1）。

## 1. 核心事實鏈（實錘）

1. **ja 無單任務 NER 模型**（`hanlp.pretrained.ner` 全文：僅 zh MSRA 3 款 + en CONLL03）→ ja NER 唯一來源 = 京都 MTL 內部 ner task。
2. **tok 修正對 ja NER 無路可走**（三路實錘）：無單任務 NER / MTL tok dict_force 搞壞輸出（`波多江`→`江波多江`）/ `_apply_tok_dict`（runner.py:677-680）只改 tok/pos。
3. **NER `dict_tags` 直通唯一通路**（實錘）：跨 token 修正錯切 `('羽根','田') → ('B-PERSON','E-PERSON')` 產出 `('羽根田','PERSON',12,14)`；**key 必須用 MTL 實際錯切 token**（期望切分 `('羽根田','先生')` 無效——HANDOFF_0816_1041.md:126 關鍵教訓）。
4. **自由 label 實錘**：`('S-PERSON:FEMALE',)` / `('S-BODY',)` 都生效（主上最後一問「Can I mark NER as PERSON:FEMALE? / Can I mark NER as BODY (not MSRA tag?)」→ 實測通過）。
5. **join 保真實錘**：ch4 seg199 `"".join(tok) == source`（45==45）✅。
6. **regex 衝突**：`_BMESO_TAG_RE = ^(?:O|[BMESI]-[A-Za-z_]+)$`（refine.py:37）擋 `S-PERSON:FEMALE` → 需放寬（`TYPE:SUBTYPE` + 純字母自由 label）。
7. **reviewed 陷阱（主上 S1 指正）**：reviewed flag 放 nlp.json 會被 `prepare-nlp --apply` 重跑覆寫沖掉 → **reviewed SSOT 必須在 manual dict**，nlp.json reviewed 欄位 = 派生渲染。
8. **真書 ner 條目 100% list 形狀**：`['生のこ', 'PERSON', 15, 16]`（全書 1533 條）；span `[start,end)` = 半開 token index 區間——**非 design 原本假設的 dict**（HANDOFF_0816_1241.md:70）。
9. **sidecar seg keys**：`index/tok/pos/ner`（**無 source**）；chapter seg keys：`index/source/kind/target/anchor/resource_href/cont/meta`（**無 source_annotated**）→ Segment model（ingest/models.py:22）需加欄位（HANDOFF_0816_1241.md:80-81）。

## 2. 架構（迴圈 1-10）

```
fix-nlp（改造）                      prepare-nlp --apply（改造）         apply-nlp（新命令）
─────────────────                   ───────────────────────            ─────────────────
--idx 定位錨 → --to 期望實體        增量重標（dict 影響章才標）        讀 manual dict occurrences
  → grep --to 全書掃錯切型態        dict_tags 注入 MTL ner task        → tokens-join length 定位
  → 逐型態 dict_tags key           → sidecar ner 已修正              （tokens N-gram 匹配 → 累計
  → manual dict（= reviewed SSOT）  → nlp.json 形狀不變（raw list）    offset → 驗證 source 命中）
  → csv 記錄（--list-new 用）        reviewed 判定 = consumer 讀取時   → 完整 free label inline
       │                            比對 manual dict occurrences      → chapter.json
       │                                │                             source_annotated（逆向組裝）
       ▼                                ▼
nlp_dict.manual.json              nlp/ch{n}.nlp.json（ner 修正，raw）
       │                                │
       └── fix-nlp --list-new ──────────┘
            entities/nouns noreview 待辦（console + ner_candidates.csv）

extractor（改造）：只吃 entities_reviewed + nouns_reviewed（prompt）
                  entities_noreview + nouns_noreview → 待辦（--list-new）
```

**為何 source replace 而非 NER span 渲染（COT 推理鏈，HANDOFF_0816_1241.md:104-109）**：

1. **結構性死結**：ja 無單任務 NER + MTL 內部重切（餵 token 被忽略）+ NER dict_tags
   不能拆 token（key = 完整 token 序列）→ 型態 3/4（token 內二次錯切）**無法以
   NER dict_tags 乾淨修正**。修 = 需 tok 重切（ja tok 通道已移除）或 source 層繞過。
2. **source replace 的關鍵領悟**：source 字元序永遠正確（原書正文），錯切只發生在
   MTL token 層 → 期望 surface 天然是 source 子字串 → 型態 1-4 差異在 source 層
   全部抹平 → 產出 `<PERSON>羽根田</PERSON>先生……` 天然乾淨。
3. **tokens-join length 定位優於 str.find**：manual dict `tokens` 是確定性的
   （fix-nlp 掃描寫入的實際錯切 token 序列）→ N-gram 匹配 → 累計長度 = 絕對
   offset，零模糊；str.find 在同段多出現/連體 token 時不確定。
4. **逆向組裝**：由後往前 replace，前面未處理 offset 不受後面插入影響（插入點
   皆在已處理位置之後）——多點 replace 標準解法。

## 3. 資料契約

### 3.1 `nlp_dict.manual.json`（reviewed SSOT）
- 頂層 `{"ner": [], "tok": [], "pos": []}` 不變
- **fix-nlp 寫入 ner 條目 = 已 review**（SSOT：不存在獨立的 reviewed flag 檔）
- ner 條目擴充（主上裁示 2026-08-16 A/B，verbatim：「A. 完整 free label / B.
  occurrence 記錄範圍 = 全書錯切出現 to make me review also」）：
  ```json
  {"tokens": ["羽根","田","先","生のこ"], "tags": ["B-PERSON","E-PERSON","O","O"],
   "surface": "羽根田", "label": "PERSON",
   "occurrences": [{"chapter": 4, "segment": 199, "occurrence": 1}, ...]}
  ```
  - `tokens/tags`：dict_tags key（實際錯切 token 序列，等長 label）——既有 shape 保留
  - `surface`：期望實體字串（`--to` 值）——apply-nlp source replace 的錨
  - `label`：完整自由 label（`--tag` 值，如 `PERSON:FEMALE` / `BODY`）——apply-nlp inline 用完整值（主上裁示 A）
  - `occurrences`：**全書該 surface 的錯切出現清單**（主上裁示 B）——`--to` 掃描收集，非只錨點；apply-nlp 全標、csv/list-new 全列供主上 review 校正
- ja：只寫 ner 段；zh/en：三通道

### 3.2 nlp.json reviewed 判定（主上裁示 2026-08-16：A 案，verbatim「OK, a」）
- **nlp.json 形狀不改**（真書實錘：ner 條目 100% list 形狀 `['生のこ','PERSON',15,16]`，全書 1533 條）——保持 raw MTL 輸出，**不新增 reviewed 欄位**
- **reviewed SSOT = manual dict occurrences**：`occurrences` 存在（非空）= reviewed；lexicon 拆分（3.4）/extractor/list-new 一律以 manual dict occurrences 為 reviewed 判定源，nlp.json 維持純 raw
- 派生渲染改為「判定」，不寫回 nlp.json：consumer 讀取時（或 --list-new 掃描時）比對 manual dict occurrences → 標 reviewed/noreview
- **否決 B 案（nlp.json 加 reviewed 欄位）**：真書 ner 條目 100% list 形狀，破壞既有 sidecar 形狀需 migration → A 案不寫回。**代價**：consumer 每次讀取需比對 manual dict（O(n) 開銷，可忽略——manual dict 條目數遠小於 ner 條目數）。

### 3.3 chapter.json `source_annotated`（新增欄位）
- 不覆寫 `source`；Segment 層級平行欄位（U2 A 定案）
- **渲染來源 = source 直接 string replace**（主上裁示 2026-08-16，verbatim：「Dont force on rendering source_annotated from NER tokens. Can we source_annotated from source? with string replace from splited NER TOKENS?」——非 TOK context replace）
- **定位 = tokens-join length**（主上提案 2026-08-16，verbatim：「Maybe we still can reference joined NER TOKEN length to hit str_replace start from bytes?」；真書 ch4 型態 1-4 實錘 4/4 全過）：
  1. 前置：段級 `"".join(tok) == source` 驗證（真書 ch4 型態 1-4 全 True；失敗段跳過）
  2. manual dict 條目的 `tokens`（實際錯切 token 序列）N-gram 在 sidecar tok 匹配，occurrence 序號消歧（同段同 tokens 多出現 → 第 k 次匹配）
  3. `abs_off = sum(len(t) for t in tok[:start_tok]) + join(tokens).find(surface)` → 驗證 `src[abs_off:abs_off+len(surface)] == surface` → 命中才 replace
  4. 包完整 free label：`<PERSON:FEMALE>羽根田</PERSON:FEMALE>`（主上裁示 A：完整 label，非主 label）
- **為何不用純 str.find**：同段同 surface 多出現（seg342 實錘：`……羽根田先生……羽根田先生……`，前綴連體 token `……羽根田`）會錯標；tokens 匹配定位只標「tok 層確認錯切且已 fix」的出現——與 reviewed = manual dict 語意一致
- **組裝順序 = abs_off 降序（由後往前 replace）**（主上指正 2026-08-16，verbatim：「Notice that, one stance may have more than one NER; fix one NER will cause secord NER's place to swifted」——真書 ch10 seg56 實錘 3 NER 同段；**由後往前處理，前面未處理 offset 不受後面插入影響**，插入點皆在已處理位置之後）
- 多條目子串衝突（`羽根田` vs `羽根田先生` 同位置）：**長 surface 優先**（排序 key：abs_off 降序，同 off 時長 surface 先）；短 surface 落在已標區間 → 跳過
- 原 TOK context replace 方案（span→offset + join 保真）**否決**：型態 3/4（token 內二次錯切 `田先生……`/`田先生、す`）無法以 NER dict_tags 乾淨修正，source replace 直接繞過。主上原話（HANDOFF_0816_1241.md:25-26）：「ok, help me desgin rederning rule for emitting: - 型態 3：('羽根','田先生……') → (B,E) → 產出 羽根田先生……/PERSON ❌ 把「先生……」（敬稱+省略號）包進實體。 - 型態 4：('羽根','田先生、す') → (B,E) → 產出 羽根田先生、す/PERSON ❌ 把「、す」... Make it clean <PERSON>羽根田</PERSON>先生 to annaotated stance without fixing NER tagging clear. Like add regex annotataion for token splitting to rendering?」
- 保真守則：join 驗證 + offset 驗證雙保險，任一失敗 → 該段/該 occurrence 跳過不標註（不靜默錯標）

### 3.4 lexicon 拆分（U4/K4 定案）
- `lexical_evidence` → 四組：`entities_reviewed/entities_noreview/nouns_reviewed/nouns_noreview`
- reviewed 判定 = 派生規則（同 3.2）
- extractor 只吃 `*_reviewed`；`*_noreview` 供 --list-new
- **主上原話（A2-3 + Q1）**：「keep extractor 高频名词（tok+pos 聚合）for me review, prompt 只留 REVIEWED NER」「Yes, prompt 只剩 REVIEWED NER 注入段，名詞聚合退到 review 用。」
- **代價（主上接受）**：fix-nlp 尚未修正的 entities/nouns 不注入 extractor prompt（淨短）；原始正確但未 review 的實體丟失 → glossary 可能漏詞（HANDOFF_0816_1041.md:183「只留 REVIEWED 的召回損失」）——主上 D3 A 已定逐條標記，但「未修但正確」的處理未明（跨任務接縫註記）。

### 3.5 `ner_candidates.csv`（K3 定案 + 主上裁示 B 擴充）
- 位置：`state/<book>/ner_candidates.csv`
- 欄位：`chapter,segment,occurrence,surface,label,reviewed`
  - 每行 = **一個錯切出現**（主上裁示 B：全書錯切出現清單，非只錨點，供主上 review 校正）
  - `occurrence`：該段 source 中第 k 次出現序號（1 起；tokens-join 定位用 occurrence 消歧同段同 tokens 多出現）
  - `reviewed`：true = 已寫入 manual dict（fix-nlp 完成）；false = --list-new 掃出尚未修
- 由 fix-nlp（寫入時）+ --list-new（輸出時）共用

## 4. 命令規格

### 4.1 `fix-nlp`（重造，cli.py）
```
# ner 通道（ja/zh/en）
fix-nlp <book> --idx <ch>/<stance>/<tokN> --to <surface> --tag <label>
#   --to  = 期望實體 surface（grep 錨）：掃全書所有出現 → 依錨語境取錯切型態
#           （suffix/prefix 側，沿 scan_shared_context_ngrams 機制擴充為「以 surface 為錨」）
#   → 逐型態產 dict_tags key（實際錯切 token 序列）→ manual dict ner 段
#   → occurrence 收集（主上裁示 B）：**全書該 surface 的錯切出現清單**
#     （每出現：chapter/segment/該段第 k 次出現；非只錨點）
#   → csv 記錄（suggested_tag = --tag；reviewed = true）
# tok 通道（zh/en；ja 移除）
fix-nlp <book> --idx <ch>/<stance>/<tokN> --tok <錯切NG> --split <a,b>
# pos 通道（zh/en；ja 移除）
fix-nlp <book> --idx <ch>/<stance>/<tokN> --pos <token> --tag <POS>
# 待辦清單
fix-nlp <book> --list-new
#   顯示 entities_noreview + nouns_noreview（console）+ 寫 ner_candidates.csv
```
- 舊 `--chapter/--stance/--term/--token-index` 移除；`--idx <ch>/<stance>/<tokN>` 取代
- ja：tok/pos 通道報「已移除」（A2-4 + K2 分流，主上：「fix-nlp --tok/--pos remove」）

### 4.2 `prepare-nlp --apply`（改造）
- 語意：增量重標 + 套用 dict_tags
- 增量判定（主上 2026-08-16 補充，verbatim：「by grep term over orig text」）——以 `--to`/`--term` 的期望 surface 在**原始正文**（chapters/*.json source）grep，命中的章才重標；未命中的章跳過（沒命中就不需要）
- 既有 `nlp_chapter_is_valid`（analyzer_id/source_digest 未變跳過）仍生效，雙重保險
- reviewed 判定在 consumer 讀取時執行（3.2 A 案：nlp.json 不寫回，比對 manual dict occurrences）

### 4.3 `apply-nlp`（新命令）
```
apply-nlp <book> [--chapter N]   # default all（主上 C3：「手動 + 提供 --chapter 選項 (default all chapter)」）
```
- 讀 manual dict（reviewed 條目 = 有 occurrences）+ chapters/*.json source
- **source string replace 渲染**（主上裁示 2026-08-16）：每條目每 occurrence → tokens-join length 定位（3.3）→ 包完整 free label `<LABEL>surface</LABEL>`（裁示 A）→ 組裝 `source_annotated`
- **組裝順序：abs_off 降序（由後往前 replace）**——同段多 NER 時前面插入不偏移後續 offset（真書 ch10 seg56 實錘）；長 surface 優先
- 寫入 chapter.json（save_chapter / Segment 層級欄位）

### 4.4 `fix-nlp --list-new`
- 讀 nlp.json + manual dict → 找出 `*_noreview`（entities + nouns）→ console 清單 + csv（含全書錯切出現，reviewed=false 行）

## 5. 模組改動清單

| 檔案 | 改動 |
|---|---|
| `nlp/refine.py` | `_BMESO_TAG_RE` 放寬（`TYPE:SUBTYPE` + 自由 label）；`scan_shared_context_ngrams` 擴充「以 surface 為錨」變體掃描 + **occurrence 收集**（主上裁示 B：記全書錯切出現位置） |
| `nlp/ledger.py` | manual dict ner 條目 shape 擴充（`tokens/tags/surface/label/occurrences`）；reviewed 派生判定工具函式（依 manual dict 命中標 ner 條目） |
| `cli.py` | `fix_nlp` 重造（--idx/--to/--tag/--list-new，寫 surface/label/occurrences）；`prepare_nlp --apply` 增量；新命令 `apply-nlp`（source replace 渲染） |
| `ingest/models.py` | **`Segment` 加 `source_annotated: str \| None = None`**（真書 round-trip 實錘：save→to_dict→from_dict 需保留欄位） |
| `pipeline/runstore.py` | chapter.json Segment 層級 `source_annotated` 讀寫（配合 Segment schema） |
| `nlp/runner.py` | 不改 sidecar 形狀（reviewed 不寫入 nlp.json，A 案）——consumer 判定在 ledger 工具 |
| `glossary/extractor.py` | `render_nlp_annotations` 只吃 `*_reviewed`；lexicon 四組 |
| `pipeline/orchestrator.py` | `_load_lexical_evidence` 讀 lexicon 四組；extractor 注入只 reviewed |

### 本 session 追加（oracle 審查後 Orchestrator workflow 收斂，2026-08-16）

| 檔案 | 改動 |
|---|---|
| `pipeline/orchestrator.py` | `_run_nlp_annotate` 簽名統一 `(store, chapters, source_lang, progress)`；刪 `_resume_nlp_annotate` 淺層分支內聯至呼叫點 668；`apply_nlp_annotate` 收斂為完整 workflow `(store, *, progress=None) -> dict{"affected","surfaces"}`——manual dict 嚴格載入 → ner reviewed surfaces → source grep 受影響章 → 同一次 runner 呼叫重標（ner-only 行為不變，P0 主上裁示不修 zh/en tok/pos 套用） |
| `nlp/runner.py` | `run_document` 改 chapter-list 契約（tre-2 check 修正） |
| `cli.py` | `_prepare_nlp_apply_flow` 瘦身：只解析參數、顯示結果 |

## 6. 相容性與風險

| 風險 | 對策 |
|---|---|
| reviewed 派生依賴 manual dict 命中 → 錯切型態 key 與 span 對不準 | 派生判定用「N-gram token 序列命中」而非 surface 字串（實錘：dict_tags key 就是 token 序列）；apply-nlp 渲染不依賴 span（source replace） |
| `--apply` 增量範圍界定（dict 影響哪些章）| 掃描 manual dict 的錯切 N-gram 在哪些章 sidecar tok 出現 → 只重標那些章 |
| `_BMESO_TAG_RE` 放寬 → LLM/人工自創 label | 主上明令自由 label（「Can I mark NER as PERSON:FEMALE? / Can I mark NER as BODY (not MSRA tag?)」）；consumer 容忍未知 label（真書實錘：OPTIONAL/ARTIFACT/PERCENT 已存在） |
| 同一實體多錯切型態（`羽根/田` vs `羽根/田/先/生のこ` vs `羽根/田先生……`）| --to 掃描逐型態產 key；source replace 渲染在 source 層抹平型態差異（全型態同一 surface） |
| source replace 子串衝突（`羽根田` vs `羽根田先生`）| 長 surface 先 replace；occurrence 序號定位第 k 次出現 |
| 同段 surface 出現次數 < occurrence 序號 | 該 occurrence 跳過不標註（不靜默錯標） |
| source_annotated 注入 prompt 變長 | 只注入 reviewed（已修）→ 淨短 |
| 舊 chapter 無 source_annotated | consumer 退化不注入（byte 相同） |
| 舊 chapter Segment round-trip 丟 source_annotated | `Segment` 加欄位（ingest/models.py）+ round-trip 測試鎖定 |

### 本 session 已知限制（主上裁示不修，focus JA 翻譯）

- **P0（zh/en tok/pos 修正不被 `--apply` 套用）** [KNOWN][HIGH]：`cli.py:910` 只從
  `manual["ner"]` 取 `reviewed_surfaces`；tok/pos 通道（`cli.py:1158-1171`）只寫
  `manual["tok"]`/`["pos"]`；`cli.py:1179` 卻指示跑 `prepare-nlp --apply` → 只做
  zh/en tok/pos 修正時 `surfaces == set()`，`--apply` 成功返回但不重標 = **死資料**。
  主上裁示**不修**（現行書種只有 JA）；未來修法：三通道收斂單一 workflow（NER 以
  surface、tok/pos 以 `"".join(tokens)` 掃原文，任一命中交同一次 runner）。
- **P1a（manual NER entry label/BMESO tags 未驗證）** [KNOWN][HIGH]：`ledger.py:409-442`
  對 `label` 只檢查非空、`tags` 只檢查字串與等長；`cli.py:1815-1818` 直接插
  `<{label}>…</{label}>`；實測 `label="PERSON><INJECTED"` 產畸形 markup。主上裁示
  **不修**（ja 自由 label 需寬鬆 grammar，屬人工手改 SSOT 自我傷害）；未來修法：
  tag grammar 單一 SSOT 收斂 ledger。

## 7. 驗收命令（對應 prd Acceptance Criteria）

```bash
uv run trans-novel fix-nlp <ja_book> --idx 4/199/12 --to 羽根田 --tag PERSON:FEMALE
uv run trans-novel fix-nlp <ja_book> --list-new
uv run trans-novel prepare-nlp <book> --apply --chapter 4
uv run trans-novel apply-nlp <book> --chapter 4
uv run trans-novel apply-nlp <book>
# 驗證 source replace 渲染（型態 3/4 案例，ch4 seg342/379）：
#   seg342 source「羽根田先生……」→ source_annotated「<PERSON:FEMALE>羽根田</PERSON:FEMALE>先生……」
#   seg379 source「羽根田先生、すげえ」→「<PERSON:FEMALE>羽根田</PERSON:FEMALE>先生、すげえ」
uv run trans-novel fix-nlp <zh_book> --idx 0/3/5 --tok 错切 --split a,b   # zh 分流
uv run ruff check .
uv run pytest
```

## 8. 範圍外（新 task）

- **`prepare --update`**：analyzer 吃 REVIEWED NER（source_annotated 注入）+ seed_glossary 重跑 —— 主上 S3 定案拆新 task

## 跨任務接縫

- **08-11-prepare-nlp-loop（RD-7，已 commit bae5fb1 + archive）**：三通道 dict 串接
  infrastructure 是 A2 底層；A2 只改 consumer（fix-nlp/apply-nlp/extractor），不動
  runner 三通道本體。正交但共用同一批檔案（cli.py/ledger.py/extractor.py）。
- **08-12-translator-nlp-consume（T09）**：translator 吃標注——A2 的 source_annotated
  若進 translator prompt 會交叉，需同步設計（範圍外）。
- **glossary honorific-support / r18-seed-glossary**：正交（glossary 不在 nlp_digest，
  主上接受手動重跑）。
- **新 task（本 task 完成後建）**：`prepare --update`（analyzer 吃 NER + seed_glossary）。