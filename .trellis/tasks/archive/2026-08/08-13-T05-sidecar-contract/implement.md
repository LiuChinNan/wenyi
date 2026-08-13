# T05 執行計畫 — sidecar 契約簡化（implement.md）【已完成 2026-08-13】

> Task: `08-13-T05-sidecar-contract`。設計依據：`design.md` + `flow-diagrams.md`
> T05 契約（:234-264）。
>
> **版本狀態（2026-08-13）：v1 LANDED（全部 checklist 完成、tests 全綠）**。
> 本檔保留執行清單（標完成狀態）+ 落地後實證（行號、測試結果）+ 交接註記；
> 決策軌跡與對抗性審查見 prd.md / design.md。

---

## REDESIGN 影響（2026-08-13）

> SSOT：`08-10-T04-nlp-sentence-split/prd.md`「REDESIGN 定稿」段。T04 收斂為
> 「per-stance 標注進 translator + nlp_digest 失效重譯機制」。本段標記對本執行
> 計畫的影響。

### 對已完成落地：零影響、不需重做

- 本計畫 Step 1-6（runner.py/runstore.py/refine.py/cli.py/測試/spec 校準）**已落地
  且 REDESIGN 不改 sidecar schema**——四項裁示（schema_version/source_lang 移除、
  index 同構、index 值配對）**原樣有效**。
- `nlp_digest` 在 chapters 譯文側 `segments[].meta.nlp_digest`，**不在 nlp sidecar**，
  不影響本計畫 sidecar 寫入（Step 1 runner.py:337-380）與校驗（Step 2
  runstore.py:311-348）。

### 對「不做」清單：需補註

- 本計畫「不做」含「✗ 新欄位 / 新抽象」——REDESIGN 的 nlp_digest 落在**譯文側
  chapters**，非本計畫 sidecar 範圍，不違反本計畫 Out of Scope。
- NER 修正 = dict_tags（runner 載 pipe 注入，契約 3）→ 本計畫 sidecar「寫入者
  僅 HanLP runner」硬約束**仍成立**；「無 NER overlay」——本計畫提及 corrections
  overlay（Step 3/警示）語意**限縮為 POS**。

### 對測試：不破

- 本計畫測試（test_nlp.py TestSidecarContractT05）只斷言 sidecar 欄位/同構；
  REDESIGN 的 NER dict_tags 注入、nlp_digest 失效機制屬 T06/T09 職責，不影響
  sidecar 契約測試。

### 交接註記（Step 6 spec 校準）後續

- flow-diagrams.md / glossary-guidelines.md 已標 T05 `[定]`——REDESIGN 定稿後，
  corrections 結構（kind → pos/ner_dict_tags）屬 **T04 影響面（T03/T05 行）**，
  後續 spec 校準由 T04 側處理；本計畫 sidecar 契約段不受影響。

---

## 目標一句話（含 Why）

移除 sidecar `schema_version` / `source_lang` 兩欄位（零讀者，主上明令：
「不要 json schema version」；Rerun 不影響），runner 改遍歷 `chapter.segments`
全量使 sidecar segments 與 chapter JSON **同構**（主上：「index 系統要全系統
一致」；index 值一一對應），消費端以 index 值配對、禁用數組位置。

**價值座標**（繼承 T03）：raw 非資產、重跑便宜；貴的是 LLM（cloud）。因此
「能不動就不動」——任何觸發全書重標註的變更都是違約（Rerun 不影響硬約束）。

---

## 不做（Out of Scope，違者 = 設計違約）

- ✗ corrections.json 的 schema_version（LEDGER_SCHEMA_VERSION）——**不動**
  （主上裁示僅針對 sidecar；ledger 是人工續修入口，P1-5 嚴格校驗必須保留）
- ✗ 改 source_chapter_digest payload（design §3：digest 逐 byte 不變，改 = 全書重跑）
- ✗ 新欄位 / 新抽象 / 新 class / 無關重構
- ✗ 不 git commit（AGENTS.md 硬門檻）

---

## 執行 Checklist（**全部完成 2026-08-13**）

### Step 1：runner.py（trans_novel/nlp/runner.py）【完成】

- [x] 刪 `"schema_version": NLP_SCHEMA_VERSION` 寫入 —— **runner.py:337-380**
      （docstring 標 T05；save 內容不再含該欄）
- [x] 刪 `"source_lang": self.source_lang` 寫入 —— 同上
- [x] `chapter.text_segments` → `chapter.segments`（全量）—— **runner.py:362-369**
- [x] **空段同構守則**（design §4）：全量 segments 含空段 → 空段也產條目
      （tok/pos/ner 空、sentences 缺省），維持同長同序同 index；不跳過空段
      —— runner.py:362-369（`**self._sentence_projection(...)` 對空段回空，
      sentences 缺省）
- [x] `NLP_SCHEMA_VERSION` 無其他讀者 → 一併刪除 import/常數 —— **已刪**
      （rg 確認 trans_novel/ 零殘留）

### Step 2：runstore.py（trans_novel/pipeline/runstore.py）【完成】

- [x] 刪 schema_version 校驗；`nlp_chapter_is_valid` docstring 更新
      （校驗 = source_digest + analyzer_id 兩項）—— **runstore.py:311-348**
      （:322-325 docstring 標 T05；:344-348 只查 digest + analyzer_id）
- [x] `NLP_SCHEMA_VERSION` 常數（:34 原）僅此用 → 刪 —— **已刪**

### Step 3：連帶語意審查（design §3 結論驗證）【完成】

- [x] `refine.py:98-137`：確認 text_index 注入是否依「sidecar 數組位置」——
      若是 → 改為依 segment.index 查 text_segments 序（occurrences 四元定位
      語意必須維持「text_segments 過濾後序」）——
      **實證結論**：`annotate_text_indices`（refine.py:98-123）本就以
      `segment.index` 值查序（`order = {seg_index: pos ...}`），**非數組位置**；
      docstring 標 T05 強化契約（:107-111：「消費端一律以 index 值查序，禁用
      數組位置；空段不注入 text_index」）。函式本體無需改。
- [x] `ledger.py:28` occurrences 消費端：同上審查 —— **儲存語意不變**；
      occurrences 的 text_index 維持過濾後序，與 segment_index（原始 index 值）
      正交；錯位根源在注入端（已由 Step 3 消滅）
- [x] 兩者皆以 index 值查序（非數組位置）→ 不動，只寫實作註記 —— **done**
      （設計階段結論成立，實作註記已寫）

### Step 4：測試（tests/test_nlp.py）【完成】

- [x] 更新/新增：sidecar 寫入不再含 schema_version/source_lang ——
      **test_nlp.py:959-964** `test_sidecar_without_schema_version_and_source_lang`
      （assertNotIn 兩欄位；digest/analyzer 保留）
- [x] 新增：舊格式檔（含 schema_version/source_lang 欄位）→ `nlp_chapter_is_valid`
      仍 True（Rerun 不影響）—— **test_nlp.py:79-119** `test_nlp_chapter_is_valid`
      （舊格式含兩欄 → valid；**schema_version=999 → 仍 valid**（校驗已移除）；
      新格式 → valid）
- [x] 新增：segments 與 chapter JSON 同構——含空段章節，sidecar segments
      長度 == chapter.segments 長度、index 值一一對應 ——
      **test_nlp.py:969-979** `test_sidecar_segments_isomorphic_with_chapter`
      （同長 + index 序列相等）
- [x] 新增：空段條目產出（tok/pos/ner 空、sentences 缺省）——
      **test_nlp.py:981-993** `test_empty_segment_entry_produced`
      （`_doc_with_empty_segment` :920-941 造含空段 Document）
- [x] Step 3 有改 → text_index 注入測試釘住「過濾後序」語意 ——
      `annotate_text_indices` 語意由 refine/cli 既有測試 + docstring 契約承載
      （函式本體未改，無新增需求）
- [x] 既有測試斷言舊欄位者 → 更新為新契約 —— **done**

### Step 5：驗證【完成，實測輸出】

- [x] `uv run pytest tests/test_nlp.py -x -q` —— **47 passed in 0.24s**
      （含 TestSidecarContractT05 3 測 + TestRunStoreNlp 更新）
- [x] `uv run pytest -q` —— **602 passed, 1 skipped, 40 subtests passed**
      （corrections/ledger/overlay 全不破）
- [x] `uv run ruff check trans_novel/ tests/` —— **All checks passed**

### Step 6：spec 校準（Phase 3.3，落地後）【已完成 2026-08-13】

- [x] `flow-diagrams.md` T05 標記：`[設，未落地]` → `[定]` —— **已落地**
      （flow-diagrams.md「附：已定型 sidecar 契約」T05 段，:234-273，主上原話
      :248「不要 json schema version」、:256「index 系統要全系統一致」、
      警示 :268-273；含實際落地行號 runner.py:337-380 / runstore.py:311-348 /
      refine.py:98-123 / cli.py:602-605，並補完整決策軌跡）
- [x] glossary-guidelines.md §3/Common Mistakes：T05 例外標記改為已落地 ——
      **已落地**（:267 裁示更新 blockquote；:345-347 已落地邊界 + T05 兩欄位更新；
      :519-523 Common Mistakes 警示 + sidecar 契約 + index 同構 + corrections
      勿混淆）

---

## 落地實證（行號一覽）

| 檔案 | 行號 | 變更 |
|---|---|---|
| `trans_novel/nlp/runner.py` | :337-341（docstring）、:362-369（全量遍歷 + 空段條目）、:371-380（save 無兩欄位） | T05 核心 |
| `trans_novel/pipeline/runstore.py` | :311-348（`nlp_chapter_is_valid` 兩項校驗）、:322-325（docstring） | 校驗簡化 |
| `trans_novel/nlp/refine.py` | :98-123（`annotate_text_indices` index 值查序）、:107-111（T05 契約註記） | 消費端契約 |
| `trans_novel/cli.py` | :602-605（refine 路徑以 index 值呼叫 `annotate_text_indices`） | 消費端契約 |
| `tests/test_nlp.py` | :79-119、:915-993（TestSidecarContractT05 3 測） | 新契約測試 |

---

## 風險 / 回滾點

| 風險 | 緩解 | 回滾 |
|---|---|---|
| refine/ledger text_index 錯位 | design §3 審查（index 值查序）+ 釘住測試 | 重跑 prepare-nlp（raw 非資產） |
| 空段破壞同構 | 空段守則 + 測試 | 重跑 prepare-nlp |
| digest 誤改觸發全書重跑 | digest 不動 + 測試驗證 byte 不變 | 無 |

---

## 交接註記

- **spec 校準**（Step 6）**已完成（2026-08-13）**：flow-diagrams.md T05 標記
  已 `[設]` → `[定]`（:234-273）、glossary-guidelines.md 例外標記已改為已落地
  （:267, :345-347, :519-523）——交接完成，無待辦。
- **T04（EOS 句界）同批次共享 runner.py/runstore.py**——兩任務改動需協調
  （先後皆可，測試全綠為準）；T04 的 `segments[].sentences` 可選投影與 T05
  全量遍歷相容（空段 sentences 缺省，兩契約正交）。
- **git 狀態**：T05 相關變更未 commit（AGENTS.md 硬門檻）；commit 屬主
  session Phase 3.4 職責。

---

## 警示（給未來 AI）

- **不要恢復 sidecar 的 `schema_version` / `source_lang`**——主上明令移除，
  任何人「順手加回」都是違約。
- **不要「順手」改 digest payload**——digest 逐 byte 不變是硬契約；改 =
  全書重標註 + LLM refine 重跑（貴）。
- **消費端配對一律用 index 值，禁用數組位置**——新消費端（translate/
  extractor/corrections overlay）都要遵守；注入 text_index 一律走
  `annotate_text_indices`（refine.py:98-123）。
- **corrections.json 的 schema_version（LEDGER_SCHEMA_VERSION）與 sidecar
  無關**——ledger 是人工續修入口，P1-5 嚴格校驗必須保留（ledger.py:87-88）。
