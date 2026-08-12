# Design — LLM 修正 POS/NER 閉環（v12，sidecar 只讀 + corrections.json 合一）

> 對應 prd：同目錄 `prd.md`（v12）；完整意圖軌跡：`research/pos-llm-fix-design.md`
> （v10 為意圖原典，v12 於 §8）。本檔為 v12 定稿設計。
>
> **v12 相對 v10 的三處硬改**（主上定案 A + Oracle P0）：
> ① sidecar 從「可被 overlay 覆寫」→ **只讀 raw baseline**；
> ② pos.json/ner.json 雙檔 → **corrections.json 單檔合一（entries 帶 kind）**；
> ③ `apply_pos_ner_overlay` 從「落盤重建」→ **消費端即時純函數（不寫檔）**。
> 其餘（occurrence 雙 key / refined provenance / 半自動 / 無正文跳過 / cloud
> allowlist / --force）繼承 v10 已驗證契約，不重述理由。

## 1. 閉環資料流（v12）

```
prepare-nlp <input>
  HanLP tok/pos/ner → sidecar raw（state/<book>/nlp/ch{N}.nlp.json，V1，只讀）
  → LLM 全書修正 POS（filter kind=pos）→ corrections.json
     （conf ≥ 門檻自動寫，低 confidence 留 key）
  → translate（apply_pos_ner_overlay(sidecar, corrections) 即時套用 →
     傳 translator）        # T09 接線
  → 主上 review ZH 譯文 → 發現錯
  → review-nlp [--chapter N | --sentence ch3:text15:seg17 | --paragraph P]
               [--confidence X] [--show-low]
  → 範圍內 LLM refine POS+NER → 高 conf 寫 corrections、低 conf 留 key
     （review-nlp 不碰 sidecar、不碰 chapters）
  → translate 重譯 → 主上再看 → 收斂
```

**半自動定義**（沿 repo glossary conflicts + resolve 模式）：LLM fixer 全自動
跑；高 confidence 自動寫 corrections 不問主上；低 confidence 帶 confidence key
留 corrections，`--show-low` 列出轉主上檢視（主上可手改 corrections.json，同
`glossary resolve` 精神）。

## 2. 產物契約（v12：corrections.json SSOT + sidecar raw 只讀）

- **nlp sidecar**（現有，**V1 schema 不遷移**）：`state/<book>/nlp/ch{N}.nlp.json`，
  `{chapter, source_lang, analyzer_id, schema_version:1, source_digest,
  segments:[{index, tok[], pos[], ner[]}], lexical_evidence}`（runner.py:250-260）。
  **sidecar = 只讀 raw baseline**（HanLP runner 唯一寫入者）。任何修正路徑
  （apply_fixes / overlay / review-nlp）**不得寫 sidecar**。overlay 結果只在
  記憶體消費端使用，不落盤。
- **corrections.json**（新增，**唯一 SSOT**，取代 v10 pos.json/ner.json）：
  `state/<book>/nlp/corrections.json`：
```json
{"schema_version": 1, "revision": 7,
 "refined": {"3": {"kinds": ["pos"], "revision": 7, "updated_at": "..."}},
 "entries": [
  {"kind": "pos", "target": "ペニス", "to": "NR", "from": "NN",
   "occurrences": [{"chapter": 3, "text_index": 15, "segment_index": 17, "token": 5}],
   "scope": "global", "confidence": 0.97,
   "comment": "專名（器官），pos 應為 NR",
   "source": "prepare-nlp|review-nlp", "updated_at": "..."},
  {"kind": "ner", "target": "東京大学", "to": "B-ORG", "from": null,
   "occurrences": [{"chapter": 3, "text_index": 4, "segment_index": 4, "token": 1}],
   "scope": "local", "confidence": 0.88,
   "comment": "機構名", "source": "review-nlp", "updated_at": "..."}]}
```
  每條必帶：
  - `kind` ∈ {pos, ner}（**v12 合一關鍵**：POS+NER 同檔，靠 kind 區分）；
  - `occurrences`（Oracle #3，v10 雙 key）——**chapter/text_index/segment_index/
    token 四元定位**。text_index = text_segments 過濾後序（models.py:55-57，
    不連續），segment_index = chapter JSON 原始 `segment.index`；與
    `SegmentRef.ref = ch{N}:text{M}:seg{K}`（review_evidence.py:40-57）同構。
    from-match 驗證（現標注 == from 才套用，防錯位；ner 的 from 可為 null）；
  - `scope`：`global`（全書一致，T06 升 dict_tags 投影）/ `local`（僅列舉
    occurrence）；
  - `confidence` + `from` + `to` + `comment` + `source` + `updated_at`（provenance）；
  - `refined`（v10 沿用）：**per-chapter refine provenance 落點**——
    `{chapter: {"kinds": [...], "revision": N, "updated_at": ...}}`；refine 層
    冪等判斷用（「該章已跑到哪個 revision」的 SSOT）。
- **T06 投影**：從 corrections.json 生成 word→tag 純映射傳 HanLP dict_tags
  （ledger metadata 不能直接作 dict_tags，投影屬 T06；僅 scope=global 入）。
- **--show-low**：掃 **corrections.json** 中 confidence < 門檻條目（不掃 sidecar；
  sidecar 維持 V1 schema）。

## 3. 新模組 / 變更

### 3.1 `trans_novel/nlp/refine.py`（新，LLM 修正核心，prepare/review 共用）

- `class PosNerRefiner(Agent)`：`refine_chapter(chapter_data, kinds,
  confidence_upper)` → 建議清單 `[{"kind": pos|ner, "target", "from", "to",
  "occurrences", "scope", "comment", "confidence"}]`。
  - 輸入：source segments + HanLP pos/ner/tok + tagset 白名單提示；
  - **occurrence 必帶**（Oracle #3，v10 雙 key）：chapter/text_index/
    segment_index/token 四元；from-match 驗證；scope ∈ {global, local}；
    **NER span schema 相容（Oracle P1）**：B-ORG 等必須對應 msra 真實標籤
    空間，不得混用非 msra 的 ORGANIZATION 字串；多 token entity ≠ 單 tok；
  - `_ask_json(system, user, tier=refine_tier, key="fixes")` + 結構驗證
    （kind ∈ kinds、to/comment/confidence/occurrences 必填、confidence ∈ [0,1]；
    沿 reviewer.py:96-131 ReviewOutputError 模式）；失敗回退 → 空建議不中斷。
- `apply_fixes(chapter_segments, fixes, corrections, confidence_upper)
  -> (applied, low_conf)`：
  - **prepare-nlp 呼叫時 kinds=["pos"]**（Oracle #4：prepare 只修 POS）；
    review-nlp 呼叫 kinds=["pos","ner"]；
  - **只寫 corrections.json**（v12 硬改：apply_fixes **不動 sidecar**；sidecar
    寫入者僅 HanLP runner，無第二路徑）；
  - 高 confidence → 寫 corrections（upsert + revision+1；同 target+kind+
    occurrence 衝突 → 高 confidence 勝、低者記 comment，同 store.py upsert_term
    模式）；
  - 低 confidence → 留 corrections 帶 confidence key 不套用（--show-low 可掃）；
  - scope=global → 全域條目（T06 升投影）；scope=local → 僅列舉 occurrence；
  - **成功 refine 後更新 corrections `refined[chapter]`**（kinds/revision/
    updated_at，v10 provenance 落點）。
- `apply_pos_ner_overlay(sidecar: dict, corrections: dict) -> dict`：**純函數**
  （**v12 硬改**）：輸入 sidecar raw + corrections，回傳套用後的 sidecar 形狀
  dict（segments 的 pos/ner 欄位被 corrections 覆寫；from-match 通過才套用）。
  **不寫檔、不寫 sidecar**（消費端 translate 呼叫，結果僅用於當次翻譯）。
- prompts：`prompts.py` 加 `NER_POS_REFINE_SYSTEM/USER` Template + `_DEFAULTS`
  兩 key；tagset 白名單（CTB/npcmj）+ NER 真實標籤空間提示；langprofile 注入
  （src_label 等）。

### 3.2 `trans_novel/cli.py` — `prepare-nlp` / `review-nlp` 命令

- `prepare_nlp(input, confidence: float|None=None)`：`_prepare_impl` 跑完
  HanLP sidecar（raw baseline）後 → 逐章 `PosNerRefiner.refine_chapter
  (kinds=["pos"])` → `apply_fixes`（confidence 缺省取 config.nlp.confidence_upper）。
  - **不 overlay 寫回 sidecar**（**v12 硬改：刪除 v10 cli.py:608-610 的
    `save_nlp_chapter(apply_pos_ner_overlay(...))`**）；
  - **跳過無正文章**（v10 沿用）：無 tok 段或無實質正文的章（封面/目次/版權頁）
    不跑 LLM refine、不寫 `refined`——sidecar 仍產（HanLP 層），僅跳過 LLM pass。
- `review_nlp(input, chapter: int|None=None, sentence: str|None=None,
  paragraph: int|None=None, confidence: float|None=None, show_low: bool=False)`：
  - 範圍：--chapter N / --sentence `ch{N}:text{M}:seg{K}`（v10：沿 SegmentRef.ref
    格式，review_evidence.py:56；text M = text_segments 過濾後序、seg K =
    chapter JSON 原始 segment.index，雙 key 皆需）/ --paragraph P（章內
    text_segments 連續塊，沿 _pack_contiguous L2929；可組合）；--sentence 解析
    沿 review_evidence.py:140 segment_ref；
  - --confidence X override config 門檻；
  - --show-low：掃 **corrections.json** 列 confidence < 門檻條目；
  - 流程：載入範圍 chapters → refine（kinds=["pos","ner"]）→ apply_fixes →
    印 diff（from → to + confidence + comment + occurrence）；
  - **review-nlp 不讀寫 sidecar、不讀寫 chapters**（**v12 硬改**：只 append/
    upsert corrections.json）。
- 沿用 review 命令的 typer Option 模式（cli.py:576-608）。

### 3.3 `trans_novel/assemble/translator.py` + `prompts.py` + orchestrator

> **> 已移交 T09（08-12-translator-nlp-consume，2026-08-12 主上定案 A）**：
> 本節設計作為 T09 基底，translator 消費標注的實作/測試由 T09 承擔
> （T09 design §2.2-2.4）。本節保留決策軌跡（不刪），T03 不再實作。

- `orchestrator._process_batch`：翻譯前 `runstore.load_nlp_chapter(ci)` →
  `apply_pos_ner_overlay(sidecar, corrections)`（**即時純函數**，讀 corrections）→
  傳 translator `nlp_annotations=`；無 sidecar → None（原路退化）。
  **> 移交 T09：接線細節見 T09 design §2.4，T03 不實作。**

### 3.4 `trans_novel/nlp/ledger.py` → corrections 載體（保留模組名，改寫入檔）

- 模組名維持 `nlp/ledger.py`（SSOT 語意不變），但**寫入檔從 pos.json/ner.json
  雙檔改為 corrections.json 單檔**（v12 D1 合一）。
- `load_corrections(path) -> dict`（缺檔 → 空 `{schema_version:1, revision:0,
  refined:{}, entries:[]}`）；`upsert_entry(corrections, entry)`（revision+1、
  衝突裁定，occurrence key = chapter+kind+text_index+segment_index+token）；
  `mark_refined`/`is_refined`（v10 provenance 落點）；
  `list_low_confidence(corrections, threshold)`（--show-low 用）；
  `to_dict_tags_projection(corrections) -> dict[str,str]`（T06 投影，僅
  scope=global）；`write_corrections(path, corrections)`（write_json_atomic）。
- **移除 v10 `applied: bool` 偏差**（handoff §3：ledger.py 含 applied 偏差需清）。

### 3.5 `trans_novel/config.py` + config.yaml

- `NlpConfig`（config.py:172-184）擴充：`confidence_upper: float = 0.9`、
  `refine_tier: Tier = "strong"`、`refine_batch_size: int = 20`。
- `config.yaml` 加：
  ```yaml
  nlp:
    confidence_upper: 0.9
    refine_tier: strong
    refine_batch_size: 20
  ```
- **C1′ cloud allowlist（Oracle P1）**：refine 執行前校驗 `llm.provider` 為
  cloud provider；ollama/vllm/fake 跑 refine 必須 `--force` 才允許（否則拒絕，
  避免本地 LLM 當生產修正源）。

## 4. 不變的契約

| 契約 | 驗證 |
|---|---|
| glossary.db 是 SSOT | corrections 不觸 glossary store |
| **corrections.json 是修正 SSOT** | sidecar 是 raw 衍生、overlay 不落盤 |
| **sidecar 只讀** | 寫入者僅 HanLP runner；apply_fixes/overlay/review-nlp 不得寫 |
| translator 對齊保證 | 等長數組 + 逐段兜底不破（translator.py:61-64,107-123）|
| 無 sidecar 退化 | nlp_annotations=None → 既有 translator 測試不破 |
| sidecar V1 schema 不遷移 | confidence/provenance 留 corrections，不寫 sidecar |
| Agent 契約 | _ask_json 失敗回退、stage 自動 |
| 冪等 | **兩層**：HanLP 層 sidecar digest 未變 → 跳過重標註（runstore.py:304）；
  **LLM refine 層以 corrections `refined[chapter]`（kinds+revision）判斷**（v10
  落點）；--force 強制重跑 refine |
| 字典 key 正規化 | 與 glossary matcher 同（NFKC+casefold）|

## 5. 檔案變更清單

| 檔案 | 動作 |
|---|---|
| `trans_novel/nlp/refine.py` | 新增（PosNerRefiner / apply_fixes / apply_pos_ner_overlay 純函數）|
| `trans_novel/nlp/ledger.py` | 改：寫入 corrections.json 單檔（取代 pos.json/ner.json）、移除 applied 偏差 |
| `trans_novel/agents/prompts.py` | 加 NER_POS_REFINE_SYSTEM/USER + _DEFAULTS；translator nlp 區塊與規則 → T09 owns |
| `trans_novel/cli.py` | 加 prepare-nlp（filter pos，不 overlay 寫回）/ review-nlp（pos+ner + 範圍 + --show-low，只寫 corrections）；**刪 608-610 overlay 寫回** |
| `trans_novel/assemble/translator.py` | **→ T09 owns** |
| `trans_novel/pipeline/orchestrator.py` | **→ T09 owns**（overlay 即時套用接線）|
| `trans_novel/config.py` + `config.yaml` | NlpConfig 擴三欄位 + cloud allowlist 校驗 |
| `tests/test_refine.py` | 新：refine 建議 / apply_fixes 高/低 conf / 衝突 / occurrence / NER span |
| `tests/test_corrections.py` | 新（取代 test_ledger.py）：upsert/revision/衝突/low-conf/refined/投影/單檔合一 |
| `tests/test_overlay.py` | 新：apply_pos_ner_overlay 純函數（輸入 raw + corrections → 輸出 dict，不寫檔）|
| `tests/test_translator_nlp.py` | **→ T09 owns** |
| `tests/test_cli.py` | 擴：prepare-nlp / review-nlp 命令路徑 |
| `tests/test_nlp_real.py` | 擴：真 HanLP + 真 provider smoke（Oracle #6，cloud allowlist）|

## 6. 風險與緩解

- **LLM 修正品質不穩** → 高 confidence 門檻保守（0.9）；低 confidence 留
  corrections 不套用，主上 --show-low 檢視；失敗回退不中斷。
- **同詞異義誤覆寫** → occurrence 定位 + from-match 驗證（Oracle #3）；僅
  scope=global 才升 T06 投影。
- **sidecar 標注與語境衝突** → system 規則：以語境為準，不機械照搬。
- **LLM 重跑隨機漂移** → corrections revision + overlay 確定性純函數重建
  （Oracle #5；v12 不落盤，每次 translate 由 corrections 確定性重建）。
- **多章一致性** → corrections 是跨章共享 SSOT，overlay 重建後全章一致；
  review-nlp 改 corrections → 重譯全章生效。
- **本地 LLM 當生產修正源（C1′）** → cloud allowlist 校驗，ollama/vllm/fake
  須 --force。
