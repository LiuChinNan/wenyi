# T04 執行計畫 — nlp_digest per-stance 失效重譯機制（implement.md）

> Task: `08-10-T04-nlp-sentence-split`。
>
> **版本狀態（2026-08-13）：REDESIGN 定稿 CURRENT（v1 DEPRECATED）**。本任務
> REDESIGN 後核心交付 = **nlp_digest per-stance 失效重譯機制**（主上多輪裁示
> 收斂：改 NER/斷句 → 只重譯受影響窗口 k..k+N，避免全書重翻）。EOS 句界資產
> （v1 已落地）保留為長段細分可選優化。契約 SSOT = prd.md「REDESIGN 定稿」段。
> 實作前必讀：prd.md → design.md → 本檔。
>
> **⚠️ 本檔是 high-entropy 契約**：每步附 Why/主上原話/實錘，禁止精減成
> checkbox 流水。語料庫：`.trellis/tasks/08-11-prepare-nlp-loop/research/master-quotes.md`。

## 目標一句話

建立 **nlp_digest per stance** 失效機制：每句譯文記錄其翻譯輸入版本戳記
（analyzer_id + overlay 後標注窗口），標注變更 → 戳記不符 → 只重譯失效窗口
（自己 + 後 N 句），其餘原樣保留——把「改 NER/斷句 → 重跑 translate」從
「章級/全書」收斂為「句級窗口」。

> **引爆點（主上原話，一字不改）**：「等等，我不懂 ja，所以我只能看譯出來的
> zh_TW 對照上下文，猜測是不是譯錯了。所以回來修正 ner，來重跑整個 PIPELINE。
> 當然要重譯。改了斷句，不重譯，如何 apply new NER & new zh_TW OUTPUT?」
> 「當然，要避免全書重翻，但是要確保修正 ner 後有改斷句的 chapter 要重譯吧」
> ——**主上核心約束 = 避免全書重翻，只重譯受影響窗口。**

## 不做（Out of Scope，違者 = 設計違約）

- ✗ 不改 Document / segmenter / translator 對齊 / manifest（翻譯單位 = 現有
  segment = stance，已實錘 ch10 218 段中位 31 字元）
- ✗ **NER dict_tags 注入端**（屬 T06：手動白名單 + corrections ner_dict_tags
  → MTL ner task 注入 + **dict identity 計算**——本任務只在 runner
  `analyzer_id_for` 收 dict_identity 參數併入複合身分，不自己算）
- ✗ **translator prompt 接線（$nlp_annotations render + overlay 接線 + 整合
  驗證）**（屬 T09）——**nlp_digest 機制本體（config / 計算 / skip 判定 /
  meta 寫入 / 測試）= 本任務 T04 owns**，T09 只在 orchestrator 翻譯流程對接
  T04 交付的機制（不重複實作計算/寫入；**P1 所有權矛盾已統一，勿再寫 T09
  自建 `_compute_nlp_digest`**）
- ✗ corrections 結構遷移（屬 T03/T05：kind → pos/ner_dict_tags 頂層 key）
- ✗ 不設計「EOS 重切 segments」路線（引爆全書重譯 + corrections 靜默失效）

## 執行 Checklist（REDESIGN）

### Step 1：失效窗口參數（不新增 config key，沿用既有 `pipeline.rolling_context_segments`）

- [x] **不新增 `nlp.retranslate_context_sentences`**（主上裁示 2026-08-13 原話：
  「No `retranslate_context_sentences` config, use `rolling_context_segments`
  config instead」）。N = rolling_context_segments（既有 config，預設 6，
  實錘 config.py:139 PipelineConfig）；窗口 = k..k+N（只 +N——主上改議原話
  「only +N, no -N」；digest 窗口與前文譯文窗口同源 → 語境閉合）。
- [x] config.yaml 樣例註釋：`pipeline.rolling_context_segments` 補「兼作
  nlp_digest 失效窗口」註記（最小改動）——**已落地**（config.py:57、
  config.yaml:24 註釋）
- **Why**：舊 N=新增 key（預設 2）< 前文譯文窗口 6 → k+3..k+6 是舊語境譯文
  卻被保留（語境不閉合，審查 P1）；主上裁示直接用既有 key，同一個 N 閉合。

### Step 2：nlp_digest 計算（純函數，可測）——翻譯輸入戳記

- [x] `trans_novel/nlp/`（或 runstore 層）新增
  `nlp_digest_for(analyzer_id, overlay_segments, i, n) -> str`：
  `sha256(analyzer_id + overlay後標注[i-N..i] 的 tok/pos/ner)`——只 +N，
  **N = `pipeline.rolling_context_segments`**（主上裁示 2）。——**已落地**
  （`trans_novel/nlp/digest.py`，純函數無 I/O）
- [x] **翻譯輸入戳記語意**（主上裁示 3 原話：「Fix and make sure nlp_digest 是
  「翻譯輸入戳記」 in upcoming tasks」）：digest 蓋「該句翻譯時 LLM 實際看到的
  輸入」（analyzer_id + overlay 後標注窗口）；輸入變 → 戳記變 → 該句失效重譯。
- [x] overlay 輸入 = `apply_pos_ner_overlay`（refine.py:493，T03 產物）結果；
  無 sidecar → 無 digest（None 語意，既有退化）——**已落地**（orchestrator
  `_nlp_digest_map`：sidecar 無效/缺 → 回傳 None → 沿用 target 續跑）

### Step 3：skip 判定擴展（trans_novel/pipeline/orchestrator.py:1452 現行擴展）

- [x] 現行：批內 target 全非空 → 整批跳過（實錘 runner.py:363-366：
  `nlp_chapter_is_valid` 只查 source_digest + analyzer_id → **P0 假閉環根源：
  dict 變不觸發重標註 → digest 不變 → 重譯永不觸發**——本 Step 就是要讓
  analyzer_id 含 dict 段後此鏈成立）
- [x] 改：逐句比對 `target 非空 AND segments[].meta.nlp_digest == 重算值`
  → 保留；不符 → 該句失效——**已落地**（`_resume_batches` 加 `retainable`
  參數，缺省 = 既有 target 行為）
- [x] 失效句 ±0（含自己）+ 後 N 句組成重譯窗口（連續 → 一個批次請求；
  前文譯文含改句新譯文 → 只 +N 語意，主上裁示）——**實作裁定：不另做 +N
  擴展**（見下方「決策軌跡」偏離 ①）
- [x] 舊 chapters（無 nlp_digest 欄位）→ 視為失效重譯（一次遷移後即穩定）

### Step 4：譯文寫入時記錄 nlp_digest

- [x] 翻譯完成後 `segments[].meta.nlp_digest` 寫入（chapters 原子寫既有）——
  **已落地**（`_translate_chapter` 譯後寫入）
- [x] review/polish 新鮮度（content_digest，runstore:52-76）不受影響（欄位加在
  meta，payload 不變——需驗證）——**已驗證**：`content_digest` payload 不含
  meta 欄位，新鮮度不受影響

### Step 5：測試（tests/test_nlp_digest.py 或併 test_nlp.py）

- [x] digest 計算：+N 窗口語意（改 i → digest[k..k+N] 變、digest[k-1] 不變——
  驗證「只 +N 不 -N」的主上改議）——**已覆蓋**（改 index 3 → digest[3..5] 變）
- [x] skip 判定：target 在 + digest 匹配 → 保留；digest 變 → 重譯窗口
- [x] overlay 後標注變（corrections 改）→ digest 變（fake corrections）
- [x] **analyzer_id 含 dict 段變 → digest 變**（A 案失效鏈端到端，fake dict）
  ——**接縫標記**：consumer wiring（config-derived aid 感知 dict）屬 T06，
  以 `test_dict_augmented_sidecar_requires_t06_consumer_wiring` 明示未閉合
- [x] 無 sidecar / 舊 chapters（無 digest）→ 退化路徑
- [x] `rolling_context_segments` N=0 / 預設 6 邊界

### Step 6：驗證

- [x] `uv run pytest -q` 全綠（無回歸——EOS 停用路徑 byte 相同）——**已驗證**：
  602 passed / 21 failed；21 個 failure 與乾淨 base 完全相同（576 passed /
  21 failed），非本次回歸
- [x] `uv run ruff check .` 全綠——**已驗證**：本次範圍全綠；全量失敗僅
  `.opencode/`、`.trellis/` 既有未受管檔
- [ ] 真書 smoke（可選）：改一條 corrections → translate → 只有窗口句重譯——
  **跳過**：state/ 無 nlp/ sidecar，機制不啟動（需 HanLP prepare-nlp 產
  sidecar，成本高）；整合測試已覆蓋等價路徑

### Step 7：spec 更新（Phase 3.3）

- [x] `.trellis/spec/backend/`：nlp_digest 失效契約 + 窗口 =
  `pipeline.rolling_context_segments`——**已落地**（flow-diagrams.md REDESIGN
  契約 6；index.md Pre-Dev Checklist）——本輪再補：**語言認知學 review 準則
  昇華**（.trellis/spec/guides/high-entropy-review-guide.md）
- [x] T04 prd/design 已標 REDESIGN（本輪完成）；跨任務標記見 prd「REDESIGN 影響面」
  ——**本輪再補**：prd「REDESIGN 影響面」段後新增「實作完成 + Oracle 審查裁定」
  段（決策軌跡落檔，防未來 AI 誤判）

---

## 實作完成摘要（2026-08-13，tre-1 implement + tre-2 check + ora-1 oracle 三輪）

> 本段是本任務**執行結果 SSOT**。先前 commit（bf5cc4b）只落 PRD/DESIGN 契約，
> 執行結果與審查裁定只留在 session 對話——**未來 AI 讀 implement.md 以為未實作**，
> 主上痛批「previous update are useless and let other AI session always
> misleaded」（2026-08-13）。本段補齊：做了什麼、偏離什麼、誰裁定。

### 交付檔案

| 檔案 | 變更 |
|---|---|
| `trans_novel/nlp/digest.py` NEW | `nlp_digest_for(analyzer_id, overlay_segments, i, n)` 純函數 |
| `trans_novel/nlp/runner.py` | `analyzer_id_for` + `HanLPRunner` 收 `dict_identity` 參數併入複合身分 |
| `trans_novel/nlp/__init__.py` | 匯出 `nlp_digest_for` |
| `trans_novel/pipeline/orchestrator.py` | `_resume_batches` retainable 參數、`_nlp_digest_map`、`_translate_chapter` skip 判定 + meta 寫入 |
| `trans_novel/config.py` / `config.yaml` | `rolling_context_segments` 註釋補記 |
| `tests/test_nlp_digest.py` NEW | 19 tests（tre-2 加 1 條 NER-overlay 回歸） |

### 決策軌跡（偏離與裁定，勿精減）

**偏離 ①（tre-1 自述，ora-1 + orchestrator 複核接受）：失效窗口不另做「+N 擴展」**
- 契約文字：「失效句 + 後 N 句組成重譯窗口」。實作：**不顯式擴展**。
- **Why**：digest 公式窗口重疊已自帶語意——digest[i] = hash([i-N..i])，標注第
  k 段變 → 含 k 的所有 digest[k..k+N] 全變 → 失效範圍自動 = k..k+N（與主上
  「only +N」裁示一致，無需再擴）。若再顯式 +N 擴展，會在「斷點續跑缺譯段」
  （target 空、標注未變）時誤重譯 N 句已譯內容，違反既有續跑效率。
- 實測：`test_nlp_digest.py` 改 index 3 → digest[3..5] 變、digest[2] 不變
  （+N 語意成立）。

**偏離 ②（tre-1 自述，ora-1 接受）：dict 失效鏈端到端留接縫給 T06**
- runner 收 `dict_identity`（T04 職責）已落地並單測；consumer 側（config-derived
  aid 感知 dict）屬 T06（T06 prd.md:81-96「dict identity 計算職責 = T06」）。
- 以 `test_dict_augmented_sidecar_requires_t06_consumer_wiring` 明確標記接縫，
  **防未來 AI 誤判整鏈已閉合**。

**偏離 ③（tre-1 自述，ora-1 接受）：corrections 損壞 fail-fast**
- `_nlp_digest_map` 傳播 `ValueError`（沿 ledger.py:72-98 P1-5 嚴格校驗契約），
  不靜默降級為無 digest——靜默會保留「忽略 corrections 的舊譯文」。

**tre-2 修正（check 發現契約違規，已修）：NER 不過 legacy overlay**
- 原實作 `_nlp_digest_map` 把 NER corrections 也過 `apply_pos_ner_overlay`——
  違 REDESIGN「NER 修正全走 HanLP dict_tags sidecar、overlay 僅 POS」
  （prd 契約 3/4 + flow-diagrams.md REDESIGN 段）。
- 修正：overlay 輸入過濾為 POS 條目 only + 回歸測試。

**ora-1 P1（orchestrator 複核降級，非 blocker）：corrections 格式 SSOT**
- ora-1 finding：T04 消費 v12 `entries/kind`（ledger.py 現行），REDESIGN SSOT
  是 `pos/ner_dict_tags`（結構 B）。
- **orchestrator 複核裁定（2026-08-13，主上授權 senior 複核）**：
  ① 現行 SSOT 就是 v12（ledger.py:16-42 是實作中的載體；結構 B 是 T03/T05
  設計目標，未落地）——T04 消費現行 SSOT 是對的；② 無真實語料案例（4 本真書
  全無 nlp/，corrections.json 生產環境不存在）——空想 error 不參與決策；
  ③ 所有權邊界明文排除 corrections 遷移（T03/T05）。
  **處理**：P1 降級為跨任務文件註記（T03/T05 落地結構 B 時改
  `_nlp_digest_map` 的 `entries/kind` 讀取），**不**在 T04 加 adapter。
- **此裁定必須寫入**：未來 AI 讀到 T04 用 `entries/kind` 不得當 bug 修。

## 驗證命令速查

```bash
uv run pytest -q
uv run ruff check .
```

## 風險 / 回滾點

| 風險 | 緩解 | 回滾 |
|---|---|---|
| digest 窗口語意錯（±N 方向） | 只 +N 單元測試（Step 5） | 改回全批 skip（config N=0 語意） |
| overlay 後標注重算成本 | 純函數 + hash，per stance 便宜 | 無（raw 非資產） |
| 舊 chapters 遷移 | 無 digest → 失效重譯一次 | 一次性，之後穩定 |
| dict_tags 注入（T06 依賴） | T04 只管失效機制，不注入 | 分離：T06 完成前 NER 走舊路 |

## Appendix A — DEPRECATED v1 執行計畫（EOS 句界投影，2026-08-13 已被 REDESIGN 取代）

> **Deprecated by REDESIGN（2026-08-13）**。本段為 v1（EOS 句界投影）執行計畫
> 完整保留（決策軌跡，不刪）。REDESIGN 後 EOS 資產（analyzer_id 複合、u3000
> 佔位、sentences 投影）已落地保留為長段細分可選優化；現行執行計畫見上方
> 「執行 Checklist（REDESIGN）」。

### Step 1：runner.py EOS 載入 + 投影寫入（trans_novel/nlp/runner.py）

- [ ] `_EOS_MODELS` 加 ja 鍵：`{"zh": "UD_CTB_EOS_MUL", "ja": "UD_CTB_EOS_MUL"}`
  （設計 §2.1 gate 閉合：多語模型涵蓋日文，spike 通過）
- [ ] `eos_model_name`（runner.py:172-183）：ja 不再回 None；白名單
  `_KNOWN_EOS_MODELS` 校驗維持（zh/ja 皆回 UD_CTB_EOS_MUL）
- [ ] EOS pipe lazy load：沿用 `_PIPE_CACHE` 模式（runner.py:185-203 對照），
  cache key 含 eos 身份（防 `_PIPE_CACHE` dictionary 污染，meta design 風險 6）；
  EOS 停用 → 不載入（零成本）
- [ ] 投影寫入：對每 segment source 呼叫
  `NgramSentenceBoundaryDetector.predict(source)`（hanlp
  components/eos/ngram.py:191-242，字符級不需先 tokenize）→
  寫 `segments[].sentences`
- [ ] **保真守則**：`"".join(sentences) == source` 才寫入；不符 → 不寫該段
  （防無效句界，design §5）
- [ ] **降級不中斷**：模型載入失敗 / predict raise / 輸出空 → 記 warning，
  該段不寫 `sentences`，管線不中斷（Agent 契約精神）
- [ ] `analyzer_id` 複合化（runner.py:78-91 `analyzer_id_for` + :157-165
  property）：EOS 啟用 → `"<mtl>|eos:<eos_model>"`；EOS 停用 → `"<mtl>"`
  （**與現況 byte 相同**，向後相容既有 sidecar）

### Step 2：測試更新與新增（tests/test_nlp.py）

- [ ] 更新 `test_token_eos_yes_ja_no_eos_model`（:642-658）→ ja 使用
  `UD_CTB_EOS_MUL` 多語模型（語意反轉：ja 有模型）
- [ ] 新增（V1 契約測試，mock 不跑真模型）：
  - analyzer_id 複合：停用 → `<mtl>` byte 相同；啟用 → `<mtl>|eos:UD_CTB_EOS_MUL`
  - `nlp_chapter_is_valid` 對 analyzer_id 變更判無效（fake runner）
  - sidecar 寫入：啟用 → `sentences` 寫入（mock predict 固定輸出）；
    停用/失敗 → 無 `sentences` 欄位，其餘欄位與現況相同
  - fallback：predict raise → 不中斷、不寫欄位
  - 舊 sidecar（無 sentences）→ `nlp_chapter_is_valid` 仍有效
  - 保真：join(sentences) != source → 不寫該段

### Step 3：config 樣例註釋（可選）

- [ ] `config.yaml:58` `token_eos` 註釋「T04 載入/句界」→ 已落地語意
  （若需微調，最小改動）

### Step 4：驗證

- [ ] `uv run pytest tests/test_nlp.py -q` 全綠
- [ ] `uv run pytest -q` 全綠（無回歸——EOS 停用路徑 byte 相同）
- [ ] `uv run ruff check .` 全綠
- [ ] 真模型 smoke（可選，模型已緩存）：`uv run python -c` 對 sample 章節
  predict 確認 `sentences` 寫入

### Step 5：spec 更新（Phase 3.3）

- [ ] `.trellis/spec/backend/flow-diagrams.md`：sidecar 加 `sentences` 可選欄位
  段 + analyzer_id 複合說明（token_eos 段已校準）
- [ ] 若 T04 prd 有「遞增 NLP_SCHEMA_VERSION」殘留 → 標 DEPRECATED
  （design §3.1 契約決策 + T05 schema_version 移除取代）

## 驗證命令速查

```bash
uv run pytest tests/test_nlp.py -q
uv run pytest -q
uv run ruff check .
```

## 風險 / 回滾點

| 風險 | 緩解 | 回滾 |
|---|---|---|
| EOS 品質差（過度切句） | 投影不落 Document；消費端選用 | 關 token_eos → analyzer_id 回 `<mtl>` → 舊 sidecar 恢復有效 |
| ja 標點缺漏 | spike 已驗證（missing NONE） | ja fallback（不寫 sentences） |
| 保真違反 | join==source 守則，不符不寫 | 重跑 prepare-nlp |
| analyzer_id 複合誤破壞既有 sidecar | 停用時 byte 相同（測試覆蓋） | 無（停用即恢復） |
| `_PIPE_CACHE` 污染 | cache key 含 eos 身份 | 進程重啟 |

## 交接

- 消費端契約（review-nlp `--sentence` 細分）→ T08，本任務只定 sidecar
  投影契約，不實作消費端。
