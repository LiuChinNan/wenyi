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

> **主上原話（master-quotes §5，一字不改）**：「2. why kind 欄位? keep pos / ner
> key as hint?」「1. OK, keep only one from or like state/**/ch*.json keep only
> digest」→ 頂層 key 取代 kind、只 POS 保留 from。
> 決策表連結：prd.md 契約 5（原話全文 + 演進）+ flow-diagrams.md 契約 5 段。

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
- [ ] **POS-only overlay 收斂（P1-6）**：資料 API 收斂為
  `apply_pos_overlay(sidecar, corrections, *, threshold, text_segment_indices)`；
  **函式內只讀 `corrections["pos"]`**；caller **禁止自行篩 `entries`**
  （orchestrator.py:439-442 現行手動 `filter kind==pos` 應被取代）；`text_segment_indices`
  列為**必要參數**（見 RD-4）。
- [ ] **legacy migration（P1-7 + 主上 2026-08-13 定案：禁止「或捨棄」，T05 職責）**：
  load 偵測 legacy `entries`（含 `kind`）→ **fail-fast** 報錯
  `invalid_corrections:legacy_entries_requires_manual_migration`（**不自動猜
  N-gram**）+ **落遷移清單** `state/<book>/nlp/legacy_ner_migration.json`
  （每條含出處欄位：`occurrence`/`target`/`from`/`to`/原 `occurrences`）；
  **原子備份**（時間戳副本）+ **可重跑**（冪等，重跑不重複）+ **測試 fixtures**
  （legacy entries 與遷移後結構皆有用例）。候選重建與人工 review 寫入屬 T06（RD-2）。
- [ ] 驗證：`tests/test_corrections.py` 全綠 + 新增頂層 pos/ner_dict_tags 結構
  用例；舊 `entries 帶 kind` 檔 → fail-fast 報錯 + 落清單（非靜默轉換）用例。

### RD-2 NER dict_tags 注入端（契約 3，T06）

> **主上原話（master-quotes §4/§6，一字不改）**：「FUCK, can you reference HanLP
> usage, don't guess and adding suck keys usless. ... It's only `ner.dict_tags =
> {('名字', '叫', '金华'): ('O', 'O', 'S-PERSON')}`」「dict_tags is N-gram to target
> NER. better **2 prefix + target NER** 或 **target NER + 2 suffix**」。
> 決策表連結：prd.md 契約 3 + flow-diagrams.md 契約 3 段。

- [ ] **A 案演進鏈（主上 2026-08-13，出處 HANDOFF_0813_1808:54-61,164-171）**：
  dict identity（手動白名單 + corrections `ner_dict_tags` 的 revision/hash）併入
  `analyzer_id_for` 複合身分——**復活 v9 被丟掉的「失效鏈」**：dict 變 →
  analyzer_id 變 → sidecar 重標註 → NER 變 → nlp_digest 變 → 只重譯失效窗口。
  v12 曾因「refined digest 只判 LLM 是否重跑 refine」而讓 dict 變動不觸發重譯，
  A 案把「NLP 標注變 → 該句失效」重新接回 translator（主上引爆點：
  「改了斷句，不重譯，如何 apply new NER & new zh_TW OUTPUT?」）。
  實測出處：tests/test_nlp_digest.py:407-427（`digest_map is None` 重現三 consumer
  斷鏈）；runner.py:97-136,174-237（`analyzer_id_for` 已接受 dict_identity 參數）。
- [ ] T06 實作 NER dict_tags 注入：手動白名單 + corrections `ner_dict_tags` 合流
  → 注入 MTL pipe ner task（`pipe.tasks["ner/..."].dict_tags = {...}`）。
- [ ] key = N-gram tuple（2 prefix + target 或 target + 2 suffix）；value = 等長
  BMESO tuple（官方例 `{('名字','叫','金华'): ('O','O','S-PERSON')}`）；**無
  kind、無 from**（dict_tags 純覆寫，longest-prefix-matching）。
- [ ] 注入時機 = **prepare-nlp 重跑**：sidecar 落 dict 修正後 NER 標注；**寫入者
  仍僅 HanLP runner**（sidecar 只讀 raw 契約不破）。**無 NER overlay**。
- [ ] `_PIPE_CACHE` key 納入 dict 身份（REDESIGN 後 NER dict_tags 全走，此為
  硬需求，防跨書污染）。
> **Q7-B/Q9 更新（2026-08-15/16，主上裁示；下方 P0-3/P2-4 為舊設計語，已落地但
> API/檔名變更，不得照舊實作）**：
> - **CURRENT**：`resolve_dict_state(corrections_path, nlp_dir)` 回 **4-tuple**
>   `(ner_dict_tags, tok_dict, pos_dict_tags, dict_identity)`（orchestrator
>   `_resolve_ner_dict_state` 委託）；**僅讀 `nlp_dict.manual.json` 的
>   `ner/tok/pos` 三通道**；舊 `ner_dict_tags.manual.json` **不讀、不遷移**
>   （Q9 直接刪，主上原話：「我沒有要 併讀/遷移 呀? 我不是叫你直接刪嗎?」）。
> - 下方舊語中 `resolve_ner_dict_state` → 現行 `resolve_dict_state`；
>   `ner_dict_tags.manual.json` → `nlp_dict.manual.json`。
> - [x] **dict identity 端到端契約（P0-3，T06，已閉合 2026-08-14 + Q7-B 更新）**：
>   **同一 `dict_identity` 傳入四 consumer**：① `_run_nlp_annotate` 建 runner
>   （`HanLPRunner(..., dict_identity=, dict_tags=, tok_dict=, pos_dict_tags=)`）
>   ② `_load_lexical_evidence` ③ `_nlp_digest_map` ④ `_load_overlay_annotations`
>   （T09 標注通道）；runner `_ensure_pipe` cache key 含 `|dict:<identity>` 段 +
>   `_inject_dict_tags` 注入 ner + pos task。**接受準則已達**：改 dict → sidecar
>   重跑 → consumer 皆以同一 identity 判有效 → digest 變 → 僅 `k..k+N` 重譯
>   （seam test `test_dict_augmented_sidecar_consumed_after_t06_wiring` 閉合）。
> - [x] **三通道白名單（P2-4 更新，Q7-B/Q9 定案）**：單檔
>   `state/<book>/nlp/nlp_dict.manual.json` 頂層三 key `{"ner": [], "tok": [],
>   "pos": []}`（tok 條目 = 錯切 N-gram → 期望切分；pos/ner 沿 dict_tags 語意
>   等長 tuple）。**merge rule**：manual-over-generated（同 key manual 勝）/
>   canonical sort（合流後 canonical bytes 排序）；**identity hash 涵蓋三通道
>   canonical bytes**。**Q9：舊 `ner_dict_tags.manual.json` 不讀不遷移直接刪**
>   （真書舊檔已刪；測試 `test_legacy_manual_ner_file_ignored` 鎖定）。
>   > **merge rule 來源標記 [INFERRED]**：manual-over-generated / canonical sort
>   > 為設計收斂結論，非主上原話 verbatim；推導與否決軌跡：**被否決
>   > generated-over-manual**——LLM 新建議（80 分草稿）覆寫主上手動白名單
>   > （100 分續修入口），人工判定被機器遮蔽且無法確定性撤銷；manual 勝代價 =
>   > 人工舊判定可遮蔽新生成結果（須人工改 manual 才撤銷），但 100 分 > 80 分
>   > 價值排序可接受。
> - **人工白名單 CLI 入口 = `fix-nlp` 命令（2026-08-15 主上定案，T08 已落地）**：
>   主上三點確認 verbatim（HANDOFF_0815_0041.md §2）：① 命令名 `fix-nlp`；
>   ② `--type` 用 IOBES（`[BMESI]-TYPE` 含 I，如 `S-PERSON`）；**或依 HanLP
>   white_dict 設計（主上：看 HanLP 實際設計再定）**——落地查證後採 IOBES
>   （官方 ner_stl.ipynb 實錘 `S-PERSON` + tagger.py:205-231 setter 接受 BMESO
>   tuple；white_dict 為另一注入通道語意不同，未採）；③ LLM 自動通道同機制
>   （全書共享語境擴散，非取首個）。`fix-nlp <book> --chapter N --stance M
>   --term X --type TAG [--token-index I]` → 錨段定位 → 全書共享語境掃描 → 寫
>   manual 檔。**Q5 A+B 三通道擴展（2026-08-15）**：`--tok X --split Y` /
>   `--pos X --tag T` 直寫對應通道；`--ner` 自動推導 tok/pos 段（Q1-A）。
>   錨 = segment + token index（同段重複 token 需 `--token-index`；未指定 →
>   明確錯誤，不靜默取首個）；門檻 = 共享 N-gram 全長（不可降 1-token，
>   真書實錘「美佳は」5 標 8 不標）。完整契約見 flow-diagrams.md 契約 3「fix-nlp
>   命令 + 錨定消歧契約」。
> - [x] **manual JSON read/write 收斂 ledger（ora-1 二輪 P1-b，Q7-B 更新）**：
>   `load_manual_dicts` / `write_manual_dicts`（ledger.py）——寫入前整檔
>   `_validate_manual_dicts_shape` 驗證（未知 key / 畸形條目拒絕）+
>   `write_json_atomic`；畸形檔（如 `{"ner": [{}], ...}`）fix-nlp 當下報錯
>   （Exit 1），**不延遲到 T06 注入**（因果：原 CLI 只驗頂層 list、
>   `existing = loaded` 原樣寫回畸形 item → T06 注入端才炸；否決「靜默過濾」
>   （沿用 legacy migration「資料不靜默丟失」政策 [INFERRED]，出處 P0-2 共享表
>   flow-diagrams.md:145-180）與「保留到注入端」（延遲失敗 + 假成功））。[出處：
>   ora-1 二輪發現，非主上裁示]
- [ ] 驗證：改三通道 dict → 重跑 prepare-nlp → sidecar 標注變而 source_digest
  不變（源文未變，僅標注變）；`resolve_dict_state(corrections_path, nlp_dir)`
  回 4-tuple，四 consumer 使用同一 `dict_identity`（非 None）。

### RD-3 review-nlp 產出分流（契約 3/5，T08）

> **主上原話（master-quotes §10，一字不改）**：「Use `review-nlp` command to
> review/refine POS /NER by chapter or by stance with arg to override confidence
> level upper.」
> **狀態**：**目標 = NER output**（修 NER → 產 `ner_dict_tags`）；**現碼 = POS-only**
> （T08 當前 `kinds=["pos"]`，NER pipeline 未落地）；**解除條件 = NER
> parser/validator/test 完成**——在此之前，下列 NER 步驟皆為 target 契約，勿視為
> 現有。決策表連結：prd.md 契約 3/5 + flow-diagrams.md 契約 3/5 段。

- [ ] 修 **POS** → `pos` 條目（overlay 消費，保留 from，契約 4）。`[CURRENT：POS
  已落地]`
- [ ] 修 **NER** → 產 **`ner_dict_tags`**（dict_tags 形式，契約 3），不再產
  `kind=ner` 的 corrections 條目 `[DEPRECATED by REDESIGN（2026-08-13）]`。
  `[TARGET：NER parser/validator/test 完成後才落地]`
- [ ] 修 NER 後提示/觸發 prepare-nlp 重跑（dict_tags 注入 sidecar 才有生效）。
- [ ] 驗證：`review-nlp` 修 NER → corrections 產 `ner_dict_tags`；重跑
  prepare-nlp → sidecar NER 變。

### RD-4 translator 接線 + nlp_digest（契約 2/6，T09）

> **主上原話（master-quotes §3/§8，一字不改）**：「TOK / POS / NER 的 per santance
> output 要跟 source santance 一起餵給 LLM translator，以增進翻譯正確率」
> 「3. Fix and make sure nlp_digest 是「翻譯輸入戳記」 in upcoming tasks」。
> 決策表連結：prd.md 契約 2/6 + flow-diagrams.md 契約 6 段（owner/status/驗收矩陣）。

- [ ] T09 吃 sidecar（**NER 已 dict 修正後標注**）+ **POS overlay 即時純函數**
  （`apply_pos_overlay(sidecar, corrections, *, threshold=config.nlp.confidence_upper,
  text_segment_indices=[...])`，P1-6）→ `$nlp_annotations` 區塊；無 sidecar → None
  原路退化。
- [ ] **batch-scope 對齊（P0-4，T09，防「改後段污染前段」）**：T09 依**目前 batch
  的 `Segment.index`** 取 sidecar rows，**只 render 該 batch** 的標注——**禁止
  chapter 級全載**（08-12-translator-nlp-consume/implement.md:50-65 現規劃 chapter
  級 `_load_overlay_annotations`，與此衝突，改 batch 級）。**digest 與 prompt 以
  相同 stance 序列為 SSOT**（digest.py:50-81 涵蓋 `[i-N..i]`）——prompt 注入的
  stance 序須與 digest 計算的 stance 序一致。**測試**：改後段 annotation 不得改
  前段 batch prompt/digest。
- [ ] **nlp_digest per stance 接線（契約 6）**：`nlp_digest[i] = sha256(analyzer_id +
  overlay後標注[i-N..i])`，N = **`pipeline.rolling_context_segments`**（預設 6，
  不新增 key，主上裁示 2026-08-13）。
- [ ] **skip 判定擴展（orchestrator:1452）**：`target 非空 AND nlp_digest ==
  重算值` → 保留；不符 → 重譯窗口 **k..k+N**。**避免全書重翻**（主上核心約束）。
- [ ] （不新增 `nlp.retranslate_context_sentences` config key；沿用既有
  `pipeline.rolling_context_segments`）
- [ ] 驗證：改 NER dict → 重跑 prepare-nlp → sidecar NER 變 → digest 變 →
  只重譯失效窗口（其餘原譯保留）；改 POS corrections → overlay 變 → 同 window；
  **改後段 annotation → 前段 batch prompt/digest byte 不變（batch-scope 對齊）**。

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

> **主上原話（master-quotes §9，一字不改）**：「『\u3000 是排版字符（小段落分隔 ≈
> 重排 <br/>），無關翻譯語義……排版線索要保留（重排資產），不是丟棄』」——EOS 降級
> 的目標是**保留排版線索**，不是純句界優化；語義擴散（SDP/coref/SRL/AMR/STS）依
> 主上「空想 error 不參與決策」僅限實測可行的做法（見下方 Why）。
> 決策表連結：prd.md 契約 7 + flow-diagrams.md 附錄（EOS/排版線索）。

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

> **主上原話（master-quotes §1，一字不改）**：「NLP 初稿一點都不重要。LLM REVIEW
> 修過才 80 分，我還能續修才重要，才 100 分。」——收斂判準服務「主上續修」，不
> 是服務一次跑完。
>
> **RD-6 狀態拆解（防未來 AI 重做 ledger）**：
> - **T05 已完成（ledger.py schema-B APIs + tests 落地）**：`load_corrections` /
>   `upsert_pos` / `upsert_ner_dict_tag` / `ner_dict_tags_for_hanlp` + legacy/NER/
>   roundtrip tests（見 T05 AC 已勾項）——**不要再重做 corrections 資料層**。
> - **T06 / T08 / T09 未完成**：dict resolver 注入（RD-2）、NER 產出（RD-3）、
>   translator 接線 + nlp_digest（RD-4）皆為 target；其接縫與驗證是 RD-6 剩餘工作，
>   非 ledger 重寫。

- [ ] **P1-4 integration acceptance**：頂層 `pos` 完成後，`rg "entries"` /
  `grep "kind"` 於 overlay / nlp_digest / CLI `--show-low` 三路徑**無殘留讀取**
  （overlay/digest 只讀 `corrections["pos"]`；CLI low-confidence 只掃 `pos`）；
  legacy `kind=ner` entry 不得由 overlay 消費。
- [x] **真書實錘（2026-08-15，契約 8——prepare-nlp 假成功修復）**：主上跑
  `prepare-nlp *ID119844961*.epub` 得「处理 0 章，套用 0 条，跳过 13 章」
  no output（exit 0 假成功）。根因：`nlp` 是 optional extra（pyproject.toml:
  32-36）→ `uv sync`(.venv) 不裝 hanlp → `_ensure_pipe` RuntimeError
  （runner.py:380）→ `_run_nlp_annotate` 靜默吞（orchestrator.py:782-788）
  → refine 全 skip → exit 0。**修復已落地**：`_raise_if_no_nlp_sidecar`
  （cli.py）零 sidecar 硬報錯 + RuntimeError 進 except 清單（exit 1）+
  `nlp.refine_enabled` 開關（config.py）。**驗證實錘**：.venv 跑 →
  「prepare-nlp 無法執行：未安裝 hanlp/torch」+ exit 1；conda（有 hanlp
  2.1.3）跑同書 → 13 sidecar 產出 + 「標注完成（refine_enabled: false，
  跳過 LLM 修正）」+ 無 corrections.json + exit 0。**SSOT 詳細脈絡見
  flow-diagrams.md「2026-08-15 真書實錘」段 + prd 契約 8**。
- [ ] 全書 smoke（真 HanLP + 真 provider）：改 NER dict → 重跑 → 只重譯失效
  窗口 → 主上檢視譯文改善。
- [x] 收斂測試（**2026-08-15 落地**）：`test_review_nlp_converges_revision_unchanged`
  （test_cli.py）——二輪 `review-nlp --force`：第一輪 fake 回 1 條修正 →
  revision=1；第二輪 fake 回空 → revision 不變 → 停。9 個 review_nlp 測試通過。
- [x] ruff + pytest 全綠（**2026-08-15**：761 passed、1 skipped、54 subtests；
  ruff trans_novel/ tests/ 全綠）；既有翻譯回歸（無 sidecar 書、glossary
  extractor 不變）。
- [x] Phase 3.3 spec update（**2026-08-15 高熵補齊**）：corrections 頂層
  pos/ner_dict_tags 結構 + NER dict_tags 注入 + nlp_digest 失效機制已寫入
  `.trellis/spec/backend/flow-diagrams.md`；本輪新增「2026-08-15 真書實錘」
  段（prepare-nlp 失敗語意 + refine_enabled 開關，含主上原話/根因鏈/代價）+
  prd 契約 8 + design 2.1 step 6/7。

### RD-7 架構 C：每 phase 不同模型 + 三通道白名單 + glossary set（2026-08-15，現行）

> **主上 2026-08-15 裁示**：每 phase 用不同模型 + 各自 dict，一個接一個呼叫
> （pipeline 串接）。設計契約 = design.md §1.6（模型層）+ §1.7（三通道白名單 +
> glossary set）。**此段取代 RD-2/RD-3 的「單一 MTL 整包」前提**（模型選擇層），
> 修正通道契約（NER=dict_tags、POS=corrections overlay、nlp_digest 失效）不變。

- [ ] **config `nlp.models`（設計 §1.6）**：per-language per-phase 模型清單
  （ja 全 null = MTL fallback；zh/en 單任務）。讀 `config.yaml nlp.models[source_lang]`；
  缺省 = 京都 MTL 整包（向後相容）。
- [ ] **runner 模型選擇層**：tok 有單任務 → 用其 `dict_force`（執行時有效實錘）；
  pos/ner 有單任務 → 吃已分詞 token 列表 + `dict_tags`；全 null → 京都 MTL 整包
  （現況）。ja 的 tok 修正 = runner 後處理（MTL dict_force 無效實錘，tag_tok.py
  `transform_batch` no-op）。
- [ ] **三通道白名單單檔（設計 §1.7 Q7-B）**：`state/<book>/nlp/nlp_dict.manual.json`
  頂層 `{"ner": [], "tok": [], "pos": []}`（on-disk list-of-objects，load 轉 HanLP
  API 層 tuple dict）。`fix-nlp` 擴展 `--tok` / `--pos` / `--ner` 各自寫入；
  `--ner` 自動推導 tok/pos 段（Q1-A）。
- [x] **Q9 舊檔直接刪（非遷移；設計 §1.7 Q9，2026-08-16 主上裁示定案）**：
  `ner_dict_tags.manual.json` **直接刪、不遷移不併讀**——主上原話 verbatim：
  「`舊 ner_dict_tags.manual.json 併讀已實作`?? 我沒有要 併讀/遷移 呀? 我不是叫
  你直接刪嗎?」（master-quotes §14）。**已落地**：移除 `resolve_dict_state` 併讀
  邏輯（舊檔殘留亦被忽略，僅 `nlp_dict.manual.json` 生效）+ 刪真書舊檔
  （`state/那些年_属于我的校园女神_改写/nlp/ner_dict_tags.manual.json`，含
  「小熙/的/白领男 → S-PERSON」一筆隨刪除丟失）+ 測試鎖定
  `test_legacy_manual_ner_file_ignored`。
- [ ] **glossary set（設計 §1.7 Q6）**：`glossary set TERM --field value`（gender
  值域 男/女/未知）；顯式覆寫（upsert_term 現 COALESCE 不覆寫，store.py:416 需
  新路徑）；set 後提示手動重跑受影響章節（glossary 不在 nlp_digest → 不自動
  觸發重譯，主上接受）。
- [ ] 驗證：zh 假書單任務 pipeline 串接（tok→pos→ner，NER 吃已分詞 token）；
  ja 真書 MTL fallback 不變；fix-nlp 三通道寫入 + prepare-nlp 重跑注入生效；
  glossary set gender 覆寫 + 下游 prompt 注入。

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
