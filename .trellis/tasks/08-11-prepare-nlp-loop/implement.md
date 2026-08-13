# prepare-nlp 命令家族執行計畫（implement.md）

> Meta task: `08-11-prepare-nlp-loop`。
>
> **版本狀態（2026-08-13）：REDESIGN 定稿 CURRENT（v12 CURRENT，局部被取代）/
> v9, v3 DEPRECATED**。
> 2026-08-13 主上多輪 redesign 裁示後，部分 v12 checklist 步驟被取代。**現行執行
> 以 §「REDESIGN 執行 Checklist（2026-08-13）」為準**；v12 checklist 中被取代的
> 步驟標 `[DEPRECATED by REDESIGN（2026-08-13）]`。v12 基底（sidecar 只讀 raw、
> corrections 單檔、overlay 純函數）不變。完整契約 SSOT = prd.md「REDESIGN 定稿」段。
>
> **版本狀態（2026-08-12）：v12 CURRENT / v9, v3 DEPRECATED**。
> 現況一句話：執行計畫已對齊 **v12**——corrections.json 單檔合一 SSOT、sidecar
> 只讀 raw baseline、overlay 消費端即時純函數不落盤、review-nlp 只寫
> corrections.json、T09 接線傳 threshold kwarg。
>
> 前序版本軌跡：
> - **v3（DEPRECATED）**：3 命令 + TSX lexicon + freeze + HanLP dict 注入。
> - **v9（DEPRECATED，本文檔舊主體）**：prepare-nlp / review-nlp + 雙檔
>   ledger（pos.json/ner.json）+ overlay 覆寫 sidecar 重建。
> - **v12（CURRENT，本文檔現主體）**：v9 被 Oracle P0 + 主上「why so many json」
>   推翻後的三處硬改。v9 全文保留於 **Appendix A（DEPRECATED，Deprecated by
>   v12）**，不刪決策軌跡。
>
> 設計依據：`design.md`（v12）+ `08-10-T03-glossary-llm-loop/research/
> pos-llm-fix-design.md`（意圖原典 §8 v12）+ `flow-diagrams.md`（v12）。
> T03（08-10-T03-glossary-llm-loop）已 v12 落地核心碼。

## 依賴順序總覽（v12）

```
Gate A: 08-10-T01-r18-resume-nlp 完成（sidecar 契約：digest/analyzer id 校驗兩項）── 必等（已落地 2026-08-11）
Gate A′: 08-13-T05-sidecar-contract（T05 簡化 sidecar 契約）── 必等（已落地 2026-08-13）：移除 `schema_version`/`source_lang` + index 同構。決策鏈：主上「不要 json schema version」→ schema_version 零讀者移除；「index 系統要全系統一致」→ runner 遍歷 `chapter.segments` 全量，sidecar 與 chapter JSON 同構（index 值一一對應，消費端以 index 值配對、禁用數組位置）；source_lang 與 analyzer_id 隱含重複 → 移除；Rerun 不影響（校驗僅 digest+analyzer_id，含舊欄位檔仍判有效）。SSOT：`flow-diagrams.md`「附：已定型 sidecar 契約」T05 段（:234-273）。
Gate B: 08-10-T02-nlp-config-params 完成（config.yaml nlp: 區段）── 必等（已落地 2026-08-12）
Gate C: 08-10-T03-glossary-llm-loop 完成（★ v12 核心：corrections API + refine.py + prepare-nlp/review-nlp 主體）── 已 v12 落地（收尾）
Gate D: 08-10-T04-nlp-sentence-split（EOS 句界）── 可延後，不阻塞命令層（--sentence 用現有 segment_ref）；REDESIGN 後 = nlp_digest 機制本體 SSOT（契約 6）
Gate E: 08-11-T05-nlp-lexicon 完成（corrections 資料層模組，與 T03 ledger.py 同模組收斂）── 命令層地基，必等
Gate F: 08-11-T06 prepare-nlp-cmd / T08 prepare-nlp-review ── 命令層（T07 DEPRECATED 不實作）
Gate G: 08-12-translator-nlp-consume（T09：overlay 即時套用接線 + threshold kwarg）── 必等；REDESIGN 後 = 對接 T04 nlp_digest 機制（T04 owns 計算/寫入，T09 只消費端 skip 判定）
──► meta 整合（本任務 Phase 5）
```

> **分解註記（2026-08-12，v12）**：原 v9 Phase 1-4 執行內容已隨 v12 重新映射——
> Phase 1（corrections 資料層）→ T05 + T03 ledger.py corrections API；Phase 2
> （prepare-nlp 命令）→ T06；Phase 3（prepare-nlp-set）→ **T07 DEPRECATED 不實作**；
> Phase 4（review-nlp 命令）→ T08；translator 消費標注 → **T09（overlay 即時純
> 函數接線 + threshold kwarg）**。T03 已 v12 落地核心碼，本 meta 保留 Phase 0
> 連結 + Phase 5 整合收尾。
>
> **分解註記（2026-08-13，REDESIGN）**：T04 收斂為「per-stance 標注進 translator +
> nlp_digest 失效重譯」；NER 修正全走 HanLP dict_tags。下方 v12 checklist 中被
> REDESIGN 取代的步驟已標 `[DEPRECATED by REDESIGN（2026-08-13）]`；REDESIGN
> 新增/改動的步驟列於「REDESIGN 執行 Checklist（2026-08-13）」。

## REDESIGN 執行 Checklist（2026-08-13，現行）

> 主上 2026-08-13 多輪裁示收斂。完整 7 契約見 prd.md「REDESIGN 定稿」段。此
> checklist 只列 REDESIGN 相對 v12 的新增/改動執行項；v12 基底（sidecar 只讀 raw、
> corrections 單檔、POS overlay、refined 綁 digest）沿用不重列。

### RD-1 corrections 資料層結構（契約 5，T05）
- [ ] corrections 結構改**頂層 `pos` 陣列 + `ner_dict_tags` 對映**，取代
  `entries 帶 kind`（契約 5）；`kind` 欄位移除（頂層 key 當 hint）
  `[DEPRECATED by REDESIGN（2026-08-13）]`：v12 Phase 1「corrections.json 單檔
  合一靠 kind 區分」被此取代（單檔載體不變，僅結構變）。
- [ ] `ner_dict_tags` 序列化：API 層 tuple dict（`{("前詞1","前詞2","秀一くん"):
  ("O","O","S-PERSON")}`）於 on-disk JSON 用 **list-of-objects**
  `[{"tokens":["前詞1","前詞2","秀一くん"],"tags":["O","O","S-PERSON"]}]`；load 時
  轉 tuple dict 供 HanLP 注入（契約 3）。（JSON object key 不能是 tuple/list——
  array-as-key 亦無效 JSON，舊「`{"["前詞1"...]": [...]}`」提案作廢。）
- [ ] `pos` 條目保留 `{target, from, to, occurrences, scope, confidence, comment,
  source, updated_at}`（去 kind）；from 保留（契約 4）。
- [ ] 驗證：`tests/test_corrections.py` 全綠 + 新增頂層 pos/ner_dict_tags 結構
  用例；舊 `entries 帶 kind` 檔遷移用例。

### RD-2 NER dict_tags 注入端（契約 3，T06）
- [ ] T06 實作 NER dict_tags 注入：手動白名單 + corrections `ner_dict_tags` 合流
  → 注入 MTL pipe ner task（`pipe.tasks["ner/..."].dict_tags = {...}`）。
- [ ] key = N-gram tuple（2 prefix + target 或 target + 2 suffix）；value = 等長
  BMESO tuple（官方例 `{('名字','叫','金华'): ('O','O','S-PERSON')}`）；**無
  kind、無 from**（dict_tags 純覆寫，longest-prefix-matching）。
- [ ] 注入時機 = **prepare-nlp 重跑**：sidecar 落 dict 修正後 NER 標注；**寫入者
  仍僅 HanLP runner**（sidecar 只讀 raw 契約不破）。**無 NER overlay**。
- [ ] `_PIPE_CACHE` key 納入 dict 身份（REDESIGN 後 NER dict_tags 全走，此為
  硬需求，防跨書污染）。
- [ ] 驗證：改 dict_tags → 重跑 prepare-nlp → sidecar NER 標注變 + source_digest
  不變（源文未變，僅標注變）。

### RD-3 review-nlp 產出分流（契約 3/5，T08）
- [ ] 修 **POS** → `pos` 條目（overlay 消費，保留 from，契約 4）。
- [ ] 修 **NER** → 產 **`ner_dict_tags`**（dict_tags 形式，契約 3），不再產
  `kind=ner` 的 corrections 條目 `[DEPRECATED by REDESIGN（2026-08-13）]`。
- [ ] 修 NER 後提示/觸發 prepare-nlp 重跑（dict_tags 注入 sidecar 才有生效）。
- [ ] 驗證：`review-nlp` 修 NER → corrections 產 `ner_dict_tags`；重跑
  prepare-nlp → sidecar NER 變。

### RD-4 translator 接線 + nlp_digest（契約 2/6，T09）
- [ ] T09 吃 sidecar（**NER 已 dict 修正後標注**）+ **POS overlay 即時純函數**
  （`apply_pos_ner_overlay(sidecar, corrections, threshold=config.nlp.confidence_upper)`）
  → `$nlp_annotations` 區塊；無 sidecar → None 原路退化。
- [ ] **nlp_digest per stance 接線（契約 6）**：`nlp_digest[i] = sha256(analyzer_id +
  overlay後標注[i-N..i])`，N = **`pipeline.rolling_context_segments`**（預設 6，
  不新增 key，主上裁示 2026-08-13）。
- [ ] **skip 判定擴展（orchestrator:1452）**：`target 非空 AND nlp_digest ==
  重算值` → 保留；不符 → 重譯窗口 **k..k+N**。**避免全書重翻**（主上核心約束）。
- [ ] （不新增 `nlp.retranslate_context_sentences` config key；沿用既有
  `pipeline.rolling_context_segments`）
- [ ] 驗證：改 NER dict → 重跑 prepare-nlp → sidecar NER 變 → digest 變 →
  只重譯失效窗口（其餘原譯保留）；改 POS corrections → overlay 變 → 同 window。

**RD-4 決策 Why（為何 N = `pipeline.rolling_context_segments`，勿當隨手設的常數）**：
- N 是三階段演進的最終裁示（master-quotes §7）：初議 -N..+N → 改議只 +N →
  定案直接用既有 `pipeline.rolling_context_segments`（預設 6，不新增 key）。
- **語境閉合**：digest 失效窗口與 translator 前文譯文窗口**同一個 N**——若用較小
  的 `nlp.retranslate_context_sentences`（預設 2），k+3..k+6 是「舊語境譯文」卻被
  保留 → 語境不閉合（實錘 config.py:57 `rolling_context_segments: int = 6`）。
- **主上裁示 3（master-quotes §8）**：nlp_digest 是「翻譯輸入戳記」——蓋「該句翻譯
  時 LLM 實際看到的輸入」；輸入變 → 戳記變 → 該句失效。實作時保持此語意，勿退化成
  「標注 hash」。
- 所有權：**計算/寫入屬 T04，T09 只對接**（P1 統一，見 prd REDESIGN 影響面表）。

### RD-5 EOS 降級 + 語義擴散不可得（契約 7，T04）
- [ ] EOS 降為「長段細分」可選優化（非核心，不綁首版）；`--sentence` 用
  segment_ref（不改）。
- [ ] 語義擴散（SDP/coref/SRL/AMR/STS）：HanLP 2.1.3 無 ja 模型（實測 introspect）
  → 不實作自動擴散，用 N 窗口 config（`pipeline.rolling_context_segments`）取代
  （契約 6/7）。

**RD-5 決策 Why（為何不做自動語義擴散，代價是什麼）**：
- 原欲用語義工具把一條修正自動擴散到全書同句型。但 **HanLP 2.1.3 無 ja 語義模型**
  （實測 introspect：SDP zh/en only、coref 模組不存在、SRL zh only、AMR en/zho、
  STS zh only）→ 自動擴散**技術上不可行**（master-quotes §契約 7 因果）。
- 替代：N 窗口失效重譯。**代價**：修正只影響失效窗口 k..k+N，同句型其他處需逐處
  修正——這是「避免全書重翻」（主上核心約束）下的權衡，非疏漏。

### RD-6 收斂與回歸
- [ ] 全書 smoke（真 HanLP + 真 provider）：改 NER dict → 重跑 → 只重譯失效
  窗口 → 主上檢視譯文改善。
- [ ] 收斂測試：一輪 review-nlp 後 corrections revision 無變化 → 停。
- [ ] ruff + pytest 全綠；既有翻譯回歸（無 sidecar 書、glossary extractor 不變）。
- [ ] Phase 3.3 spec update：corrections 頂層 pos/ner_dict_tags 結構 + NER
  dict_tags 注入 + nlp_digest 失效機制寫入 `.trellis/spec/backend/`。

## 執行 Checklist（v12）

### Phase 0：介面凍結與連結
- [x] `task.py add-subtask 08-11-prepare-nlp-loop <child>`（8 個：T01-T08 +
      T09——已完成連結，2026-08-11/12 核實）
- [x] 把 design.md §5 介面契約寫入各 child prd.md（v12 映射已同步，2026-08-12）
- [ ] 驗證：`task.py list` 顯示 subtask 關係

### Phase 1：corrections 資料層 → **T05-nlp-lexicon + T03 ledger.py（corrections API）**
- [ ] **corrections.json 單檔合一**（取代 v9 pos.json/ner.json 雙檔）：
  `load_corrections(path) -> dict`（缺檔 → `{schema_version:1, revision:0,
  refined:{}, entries:[]}`；**對已存在檔一次嚴格校驗 schema_version/revision/
  refined/entries 型別，不符 → `ValueError("invalid_corrections:<reason>")`，
  不 setdefault 寬容**，P1-5）
  `[DEPRECATED by REDESIGN（2026-08-13，契約 5）]`：**結構改頂層 `pos` 陣列 +
  `ner_dict_tags` 對映**，非 `entries 帶 kind`（見 RD-1）。單檔載體、load 嚴格
  校驗不變。
- [ ] `upsert_entry(corrections, entry)`：revision+1；同 target+kind+occurrence
  衝突 → 高 confidence 勝，低者記 comment（occurrence key = chapter+kind+
  text_index+segment_index+token）；原子寫（write_json_atomic）
  `[DEPRECATED by REDESIGN（2026-08-13，契約 5）]`：`kind` 欄位移除，POS 條目
  進 `pos` 陣列（upsert key = chapter+text_index+segment_index+token）；NER 走
  `ner_dict_tags`（無此衝突語意）。
- [ ] `mark_refined`/`is_refined`（**P1-2：kinds + source_digest 全匹配才視為
  已 refined**；缺 digest 舊 record → 未 refined）
- [ ] `list_low_confidence(corrections, threshold)`（--show-low 用）
- [ ] `to_dict_tags_projection(corrections, threshold=0.9)`（T06 投影：
  word→tag 純映射；**僅 scope=global 且 conf ≥ 門檻入投影**；含 threshold kwarg）
  `[DEPRECATED by REDESIGN（2026-08-13，契約 3）]`：NER dict_tags 升級為修正
  主通道（手動白名單 + corrections `ner_dict_tags` 合流，見 RD-2）；此投影
  函式若保留僅作 POS 用或由注入端取代。
- [ ] `write_corrections(path, corrections)`
- [ ] **移除 v9 ledger 的 `applied: bool` 偏差**（applied 分類移到 apply_fixes，
  門檻政策與儲存分離）
- [ ] 驗證：手動建立/更新/衝突/降 confidence → 檔案內容正確、revision 遞增；
  `tests/test_corrections.py`（取代 v9 test_ledger.py）全綠：空 / upsert
  revision / 衝突裁定 / low-conf 過濾 / refined 綁 digest / 投影（global 入、
  local 不入、threshold 過濾）/ 單檔合一（pos+ner 同檔靠 kind）
  `[DEPRECATED by REDESIGN（2026-08-13，契約 5）]`：改驗頂層 `pos`/`ner_dict_tags`
  結構（見 RD-1）。

### Phase 2：`prepare-nlp` 命令 v12 → **T06-prepare-nlp-cmd（RE-SCOPE）**
- [ ] cli.py 新命令 `prepare-nlp <book> [--confidence X]`（`_prepare_impl` nlp 分支獨立）
- [ ] HanLP tok/pos/ner per chapter（現有 runner 邏輯不改）→ **sidecar raw
  （只讀，不覆寫）**
- [ ] LLM 修正 pass（kind=pos，tier = config refine_tier）：source + HanLP 標注 +
  tagset 白名單 → fixes[]（必帶 occurrence 雙 key/from/to/scope/confidence）
- [ ] 套用規則：conf ≥ 門檻寫 corrections（upsert）；< 門檻留 corrections 帶 key
  不套用；scope=global 升 dict_tags 投影（word→tag 純映射，T06 注入端）
  `[DEPRECATED by REDESIGN（2026-08-13，契約 3）]`：NER dict_tags 改由手動白名單 +
  corrections `ner_dict_tags` 合流注入（見 RD-2）；scope=global 升投影語僅適用
  POS。
- [ ] **不 overlay 寫回 sidecar**（**v12 硬改①：刪除 v9 的
  `save_nlp_chapter(apply_pos_ner_overlay(...))`，cli.py 608-610 位址已清）**
- [ ] **C1′ cloud allowlist**：refine 前校驗 llm.provider 為 cloud；
  ollama/vllm/fake 須 `--force` 才允許（否則拒絕）
- [ ] 冪等（**兩層**）：
  - HanLP 標注層：sidecar digest 未變 → 跳過該章重標註（runstore.py:304 既有）
  - **LLM refine 層：以 corrections `refined[chapter]`（kinds + source_digest
    全匹配，P1-2）判斷**——既有有效 sidecar（如 `prepare --nlp` 產出、尚未跑過
    LLM refine）digest 不變但仍需完成全書 LLM pass；`--force` 強制重跑 refine
    （cli.py:712 `skip_refined=not force`）
  - 驗證：拿一個只有 sidecar（無 corrections refine 記錄）的書 → `prepare-nlp`
    → 該章仍執行 LLM pass 並寫 corrections；重跑 → 真 skip；--force → 重跑
- [ ] 無正文章（表紙/目次，無 tok 段）跳過 LLM pass（sidecar 仍產，僅跳 LLM）
- [ ] 驗證：`uv run trans-novel prepare-nlp sample_ja` → sidecar 生成（不覆寫）
  + corrections.json 寫入（含 occurrence/confidence）；重跑 skip；low-conf
  條目不套用

### Phase 3：`prepare-nlp-set` → **T07（DEPRECATED，不實作）**
- [ ] ~~list / confirm / freeze / unfreeze~~ —— v9 方向作廢，不建此命令
- [ ] 替代：低 confidence 走 `review-nlp --show-low`（COMMENT 機制，C6）

### Phase 4：`review-nlp` 命令 v12 → **T08-prepare-nlp-review（RE-SCOPE）**
- [ ] cli.py 新命令 `review-nlp <book> [--chapter N] [--sentence S] [--paragraph P] [--confidence X] [--show-low]`
- [ ] 範圍解析：chapter / sentence（segment_ref **`ch{N}:text{M}:seg{K}`**，
  沿 review_evidence.py:140 segment_ref）/ paragraph（text_segments 連續塊，
  沿 _pack_contiguous L2929 包裝；CLI 顯示段落序，用「塊 (chunk)」不稱「段」）
- [ ] LLM refine（kinds=["pos","ner"]）→ apply_fixes（同 Phase 2 規則）→
  印 diff（from → to + confidence + comment + occurrence）
  `[DEPRECATED by REDESIGN（2026-08-13，契約 3/5）]`：改「修 POS → pos 條目、
  修 NER → ner_dict_tags」（見 RD-3）；diff 輸出分 POS/ner_dict_tags 兩通道。
- [ ] `--show-low`：掃 **corrections.json** 列 confidence < 門檻條目
- [ ] **review-nlp 只寫 corrections.json，不碰 sidecar、不碰 chapters**
  （**v12 硬改**）
- [ ] `_ask_json` parse 失敗回退預設值（不中斷）；無翻譯 gate
- [ ] 驗證：`uv run trans-novel review-nlp sample_ja --chapter 0 --sentence
  ch0:text3:seg17` → corrections revision+1、diff 輸出；`--show-low` 列表正確；
  **sidecar raw 位元組不變（hash 比對）**

### Phase 5：整合與收尾（本 meta 直接負責）
- [ ] 前置：T03/T05/T06/T08 完成（各自驗證通過）
- [ ] **T09 接線（08-12-translator-nlp-consume）**：orchestrator 翻譯前
  `load_nlp_chapter(sidecar raw)` + `load_corrections` →
  `apply_pos_ner_overlay(sidecar, corrections, threshold=config.nlp.confidence_upper)`
  （**消費端即時純函數，不落盤、不寫 sidecar**）→ 傳 translator
  `nlp_annotations=`；無 sidecar → None 原路退化
  `[REDESIGN（2026-08-13，契約 2/3/6）]`：T09 吃 sidecar（NER 已 dict 修正後
  標注，不需 overlay NER）+ POS overlay；另接線 nlp_digest per stance + skip
  判定（見 RD-4）。
- [ ] translator prompt 區塊：user prompt 加 `$nlp_annotations`（【專有名詞
  對照表】後、【前文譯文】前）；system 加「標注是理解輔助，與語境衝突以語境
  為準」規則；壓縮格式（`0: ペニス/NR`，無 ner 省略）+ refine_batch_size 上限
  （**> T09 owns**）
- [ ] 全書 smoke（Oracle #6 真實驗證）：真實單章 → 單一 span POS 修正 →
  overlay 即時純函數 → 捕獲 prompt → live translate → 主上檢視譯文改善
- [ ] 收斂測試：一輪 review-nlp 後 corrections revision 無變化 → 停
- [ ] 既有翻譯流程回歸：glossary extractor 行為不變；無 sidecar 書翻譯正常
- [ ] ruff + pytest 全綠；`uv run trans-novel --help` 顯示 prepare-nlp / review-nlp
- [ ] 最後 2.2 全範圍檢查（`.trellis/scripts/get_context.py --mode packages` →
  各 package Quality Check）
- [ ] Phase 3.3 spec update（corrections.json 契約 + sidecar 只讀 + overlay 純
  函數 + BMESO dict_tags 寫入 `.trellis/spec/backend/`；flow-diagrams.md 已含
  v12 段落）

## 驗證命令速查（v12）

```bash
uv run trans-novel prepare-nlp <book> [--confidence X]
uv run trans-novel review-nlp <book> [--chapter N] [--sentence S] [--paragraph P] [--confidence X] [--show-low]
uv run trans-novel translate <book>          # overlay 即時純函數套用（T09 接線）
uv run pytest tests/test_corrections.py tests/test_refine.py tests/test_overlay.py -q
uv run pytest tests/test_cli.py tests/test_nlp.py -q
uv run pytest
uv run ruff check .
```

## 風險檔案 / 回滾點（v12 + REDESIGN）

| 風險 | 檔案 | 回滾 |
|---|---|---|
| LLM 修正品質不穩 | refine pass | 高 confidence 門檻（0.9）；低 conf 留 corrections 不套用；主上 --show-low 檢視 |
| 同詞異義誤覆寫 | apply_fixes | occurrence 定位（雙 key）+ from-match 驗證（POS from 必填；NER 走 dict_tags 無 from，契約 3）；僅 scope=global 升 POS 投影 |
| NER dict_tags 誤注入 / 過度覆寫 | MTL ner task 注入 | N-gram key 帶前後文（2 prefix/suffix）防同詞異義；誤注入 → 編輯 corrections `ner_dict_tags` → 重跑 prepare-nlp 重新注入；`_PIPE_CACHE` key 納入 dict 身份 |
| LLM 重跑隨機漂移 | overlay 純函數 | corrections revision + 確定性純函數重建（同標注同輸出，不落盤）|
| 誤寫 sidecar / V1 違約 | overlay | sidecar 是只讀 raw，重跑 HanLP 即恢復（raw 非資產）；confidence 永不寫 sidecar；dict_tags 注入在 runner 內部，寫入者仍僅 HanLP runner |
| 拆回 pos.json/ner.json 雙檔 | ledger.py | corrections.json 單檔合一（違者 = v9 復辟）|
| 全書誤重翻（REDESIGN 核心風險）| nlp_digest skip 判定 | 標注變 → digest 變 → 只重譯失效窗口 k..k+N；撤回 corrections 標注 → digest 回復 → 原譯保留 |
| translator prompt 變長 | translator | 壓縮格式（`0: ペニス/NR`）+ refine_batch_size 上限 |
| LLM parse 失敗 | prepare-nlp/review-nlp | `_ask_json` 回退預設值，不中斷 |
| corrections 併發損毀 / 型別漂移 | ledger.py | 原子寫 + `.run.lock` + load 嚴格校驗（P1-5）；corrections 為 SSOT 可手動編輯 |
| 本地 LLM 當生產修正源 | refine pass | C1′ cloud allowlist；ollama/vllm/fake 須 --force |

---

## Appendix A（DEPRECATED，2026-08-12）：v9 執行計畫全文

> **Deprecated by v12（2026-08-12，主上定案 A + Oracle P0）**。本附錄為 v9
> 執行計畫**完整保留（決策軌跡，不刪）**。v9 已作廢，被 v12（本文檔主體）取代。
> **任何未來 AI session 讀到本附錄時必須知道：這是歷史執行計畫，不是現行計畫。**
> v9 作廢原因：Oracle 裁 P0（overlay 覆寫唯一 raw baseline）+ 主上否決
> 「why so many json」（pos.json/ner.json 雙檔過多）。v12 改 corrections.json
> 單檔 + sidecar 只讀 + overlay 消費端即時純函數。

### v9 依賴順序總覽

```
Gate A: 08-10-T01-r18-resume-nlp 完成（sidecar 契約）── 必等（已落地 2026-08-11）
Gate B: 08-10-T02-nlp-config-params 完成（config.yaml nlp: 區段）── 必等（已落地 2026-08-12）
Gate C: 08-10-T03-glossary-llm-loop 完成（correction ledger + LLM 修正 + overlay + translator 吃標注）── 必等（in_progress）
Gate D: 08-10-T04-nlp-sentence-split（EOS 句界）── 可延後，不阻塞命令層
Gate E: 08-11-T05-nlp-lexicon 完成（correction ledger 資料層模組）── 命令層地基，必等
Gate F: 08-11-T06 prepare-nlp-cmd / T08 prepare-nlp-review ── 命令層（T07 DEPRECATED 不實作）
──► meta 整合（本任務 Phase 5）
```

### v9 執行 Checklist

- **Phase 0**：介面凍結與連結（與 v12 同，已完成）
- **Phase 1：correction ledger 資料層 → T05**：ledger 模組（pos.json/ner.json
  雙檔讀寫 `{schema_version:1, revision, entries:[{target, pos|ner, from,
  occurrences, scope, confidence, comment, source, updated_at}]}`）；upsert 衝突
  裁定 + revision+1；low-conf 查詢 + scope=global 列舉；原子寫
- **Phase 2：`prepare-nlp` 命令 v9 → T06**：cli.py `prepare-nlp`；HanLP 標注；
  LLM 修正 pass（kind=pos）；套用規則寫 ledger；**overlay 重建
  `apply_pos_ner_overlay(sidecar, ledger_pos, ledger_ner)`（從 ledger 確定性
  重建 sidecar 標注，lexical_evidence 重聚）**；冪等兩層（digest skip ≠ refine
  已跑；per-chapter refine provenance；--force）
- **Phase 3：`prepare-nlp-set` → T07（DEPRECATED，不實作）**
- **Phase 4：`review-nlp` 命令 → T08**：cli.py `review-nlp`；範圍解析
  （chapter / sentence `ch{N}-text{M}` / paragraph）；LLM refine（pos+ner）→
  apply_fixes → **overlay 重建** → 印 diff；--show-low 掃 ledger
- **Phase 5：整合與收尾**：translator 吃標注（`_call_batch` 加 nlp_annotations；
  prompt 加區塊；orchestrator 載入 overlay 後標注）；全書 smoke；收斂測試；
  extractor 回歸；ruff + pytest 綠

### v9 驗證命令速查

```bash
uv run trans-novel prepare-nlp <book> [--confidence X]
uv run trans-novel review-nlp <book> [--chapter N] [--sentence S] [--paragraph P] [--confidence X] [--show-low]
uv run trans-novel translate <book>          # 吃 overlay 後標注
uv run pytest
uv run ruff check .
```

### v9 風險檔案 / 回滾點

| 風險 | 檔案 | 回滾 |
|---|---|---|
| LLM 修正品質不穩 | refine pass | 高 confidence 門檻（0.9）；低 conf 留 ledger 不套用；主上 --show-low 檢視 |
| 同詞異義誤覆寫 | apply_fixes | occurrence 定位 + from-match 驗證；僅 scope=global 升投影 |
| LLM 重跑隨機漂移 | overlay 重建 | ledger revision + 確定性重建（同標注同輸出）|
| 誤寫 sidecar / V1 違約 | overlay | sidecar 是投影，重跑即恢復；confidence 永不寫 sidecar |
| translator prompt 變長 | translator | 壓縮格式（`0: ペニス/NR`）+ refine_batch_size 上限 |
| LLM parse 失敗 | prepare-nlp/review-nlp | `_ask_json` 回退預設值，不中斷 |
| ledger 併發損毀 | ledger.py | 原子寫 + `.run.lock`；ledger 為 SSOT 可手動編輯 |

---

### v9 的 Appendix A（DEPRECATED，2026-08-12）：v3 執行計畫全文

> **本附錄為 v3 執行計畫完整保留（決策軌跡，不刪）**。v3 已作廢，被 v9
> 取代。**任何未來 AI session 讀到本附錄時必須知道：這是歷史執行計畫，不是
> 現行計畫**。v3 作廢原因見 `research/pos-llm-fix-design.md` §0.3 第三次糾正
> （主上親寫 6 步規格）。

#### v3 依賴順序總覽

```
Gate A: 08-10-T01-r18-resume-nlp 完成（sidecar 契約）── 必等（已落地 2026-08-11）
Gate B: 08-10-T02-nlp-config-params 完成（config.yaml nlp: 區段）── 必等（已落地 2026-08-12）
Gate C: 08-10-T03-glossary-llm-loop 完成（dump 資產 + HanLP dictionary C 通道）── 必等
Gate D: 08-10-T04-nlp-sentence-split（EOS 句界）── 可延後
Gate E: 08-11-T05-nlp-lexicon 完成（source-lexicon.tsv 模組 + upsert_term 契約小改）── 必等
Gate F: 08-11-T06 prepare-nlp-cmd / T07 prepare-nlp-set / T08 prepare-nlp-review ── 命令層
──► meta 整合（本任務 Phase 5）
```

#### v3 執行 Checklist

- **Phase 0**：介面凍結與連結（與 v9 同，已完成）
- **Phase 1：source-lexicon 基礎 → T05**：source-lexicon.tsv 讀寫模組（TSV 3
  欄；原子寫；frozen 標記）；`rebuild_fingerprint`；`upsert_term` 契約小改
- **Phase 2：`prepare-nlp` 命令骨架 → T06**：cli.py `prepare-nlp`；dict 組裝；
  runner 接受 dictionary；`_PIPE_CACHE` key 含 dictionary 身份；重建語意
  （清空 nlp/ 重標註 + glossary.db 錨點增量同步）；無 --force 且
  rebuild_fingerprint 未變 → skip
- **Phase 3：`prepare-nlp-set` → T07**：list / confirm / freeze / unfreeze
- **Phase 4：`prepare-nlp-review` → T08**：逐章 LLM 讀 nlp json → 候選合併入
  TSV pending；取證存 nlp/review-<ts>/
- **Phase 5：整合與收尾**：全書 smoke（① prepare-nlp ② review ③ set confirm
  ④ freeze ⑤ prepare-nlp ⑥ 解凍下一輪）；extractor 回歸；ruff + pytest 綠

#### v3 驗證命令速查

```bash
uv run trans-novel prepare-nlp <book> [--force]
uv run trans-novel prepare-nlp-review <book> [--chapter N]
uv run trans-novel prepare-nlp-set <book> list|confirm|freeze|unfreeze
uv run pytest
uv run ruff check .
```

#### v3 風險檔案 / 回滾點

| 風險 | 檔案 | 回滾 |
|---|---|---|
| 誤刪 source-lexicon（SSOT） | prepare-nlp 清空邏輯 | lexicon 在書根 nlp/ 之外；任何命令不得刪除 |
| 誤動 glossary.db | prepare-nlp 重建 | 重建作用域僅 nlp/；sqlite3 驗證 |
| _PIPE_CACHE dict 污染 | nlp/runner.py | cache key 含 dictionary identity |
| lexicon 併發合併損毀 | source-lexicon 寫入模組 | 原子寫 + lock；TSV 可手動修復 |
| LLM 候選 parse 失敗 | prepare-nlp-review | `_ask_json` 回退預設值，不中斷 |
