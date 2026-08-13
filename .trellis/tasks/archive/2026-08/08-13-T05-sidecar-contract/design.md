# T05 設計 — sidecar 契約簡化（design.md）【已落地 2026-08-13】

> Task: `08-13-T05-sidecar-contract`。**契約 SSOT 分工（2026-08-13 語言認知學
> review 修正，避免雙 SSOT）**：`flow-diagrams.md`「附：已定型 sidecar 契約」段
> T05 標記（:234-264）= **sidecar schema/同構契約 SSOT**；
> `layout-clues-reflow.md` = **排版線索與重排契約 SSOT**。兩者不互搶「契約 SSOT」
> 稱號——本檔談 sidecar 欄位/同構以 flow-diagrams 為準，談排版線索/重排以
> layout-clues-reflow 為準。
>
> **版本狀態（2026-08-13）：v1 LANDED（code 完成、tests 全綠）**。本檔寫
> 落地決策、對抗性審查結論與**實際落地行號**；契約本身見 spec。設計依據：
> prd.md §0（主上原話 + 四項裁示軌跡）+ flow-diagrams.md T05 契約。

---

## REDESIGN 影響（2026-08-13）

> SSOT：`08-10-T04-nlp-sentence-split/prd.md`「REDESIGN 定稿」段。T04 收斂為
> 「per-stance 標注進 translator + nlp_digest 失效重譯機制」，取代 v1「EOS 句界
> 投影」。本段標記 REDESIGN 對本設計（sidecar 契約落地）的影響。

### 影響 1：sidecar 契約原樣保留，nlp_digest 不在 sidecar

- `nlp_digest` 寫 **chapters `segments[].meta.nlp_digest`（譯文側）**，**不是
  nlp sidecar**——本設計 §1-§4（四項裁示、index 同構、消費端 index 值配對）
  不受影響，不加 sidecar 欄位。
- **Rerun 不影響（§5）仍成立**：`nlp_chapter_is_valid` 只查 source_digest +
  analyzer_id（runstore.py:311-348）；`nlp_digest` 是**譯文側**失效判定，不進
  sidecar 校驗路徑，不破壞本設計 §5 的 Rerun 硬約束。

### 影響 2：NER dict_tags 注入 → sidecar「寫入者僅 HanLP runner」仍成立

- REDESIGN 契約 3：NER 修正 = HanLP dict_tags 全走（手動白名單 + corrections
  `ner_dict_tags` 合流注入 `pipe.tasks["ner/..."].dict_tags`），注入時機 =
  prepare-nlp 重跑。**dict_tags 是 runner 載 pipe 時注入，非外部寫 sidecar** →
  sidecar 寫入者仍僅 HanLP runner，本設計「只讀 raw」契約不破。
- **無 NER overlay**：本設計 §4「消費端（translate/extractor/**corrections
  overlay**）以 index 值配對」中的 **overlay 語意限縮為 POS**（契約 4，refine.py:493
  消費端即時純函數）；「NER overlay 寫 sidecar」語意 → **[DEPRECATED by
  REDESIGN（2026-08-13）]**。

### 影響 3：corrections 結構 kind → pos/ner_dict_tags

- 頂層 `kind` 移除以 `pos` + `ner_dict_tags` 取代（契約 5）。本設計 §7 警示
  「corrections.json 的 schema_version（LEDGER_SCHEMA_VERSION）與 sidecar 無關」
  保留，但讀 corrections 結構者不得再用 kind 欄位判讀。

### 影響 4：對「重排願景關聯」段的互動

- 本設計「重排願景關聯」段所述 sidecar 同構（空段載體、index 值配對、source_digest
  逐 byte）**仍為重排願景的有效前置**；EOS 句界投影（v1）已被 REDESIGN 降級為
  可選優化（契約 7）——重排排版線索主力回歸現有 segment 層級 + sidecar 標注
  （tok/pos/ner = per-stance 標注，契約 2）。「重排願景關聯」段若有「EOS 是
  重排前置」語意 → 標 [DEPRECATED by REDESIGN（2026-08-13）]。

---

## 重排願景關聯（2026-08-13 主上裁示）[2026-08-13 補]

> 「我要引入 nlp + tok + ner 就是要以後要做全書重新排版。很明顯，\u3000 是
> 小段落的分隔，可以視為以後重新排版的 `<br/>`。」（主上原話，一字不改）

**意圖鏈**：sidecar 同構契約（空段也產條目、index 值配對、禁數組位置）在重排
願景下的角色升級——**空段不只是「同構硬約束」，它是 L0/L1 空行/段落邊界的
持久化載體**：重排渲染器靠 sidecar 的空段條目知道「這裡有段落分隔」，不能跳過。
**限制（語言認知學 review 2026-08-13 修正）**：純文字 ingest 不產空 Segment
（`text_reader.py:43` 濾空白塊、`models.py:57` 濾空）——空段載體僅在**特定
ingest 明確保留空 Segment** 時成立；text reader 空行邊界保留是未解 gap
（見 layout-clues-reflow.md §2.1）。
- 空段守則 = layout-clues-reflow.md L1 段落層的 sidecar 落地；
- `source_digest` 逐 byte 不變 = 重排「讀線索 → 投射產出、不改 source」的合法性
  前提（源文改邊界/章節重排 → digest 變 → NLP 全數判無效重跑）；
- 相容 raw 投影欄位先例（`sentences` 可選欄位、永不 bump 版本）= 未來若需新增
  L0/L1/L5 結構投影欄位的規則。

契約 SSOT：`.trellis/spec/backend/layout-clues-reflow.md` §2-§4。

---

## 1. 落地範圍（四項裁示 → code 變更點，含實際行號）

| # | 裁示 | code 變更（設計） | 實際落地 |
|---|---|---|---|
| 1 | 移除 `schema_version` | `runner.py` 刪寫入；`runstore.py` 刪校驗；`NLP_SCHEMA_VERSION`（runstore.py:34 原）無其他讀者則刪 | **runner.py:337-380**（寫入不再含該欄）；**runstore.py:311-348**（校驗只查 source_digest + analyzer_id）；**`NLP_SCHEMA_VERSION` 常數已刪**（rg 確認 trans_novel/ 零殘留） |
| 2 | 移除 `source_lang` | `runner.py` 刪寫入 | 同上（runner.py:337-380） |
| 3 | index 全系統一致 | `runner.py` `chapter.text_segments` → `chapter.segments` 全量 | **runner.py:362-369** 遍歷全量；空段也產條目（`{index, tok:[], pos:[], ner:[], sentences 缺省}`） |
| 4 | lexical_evidence 定位 | 零變更預期；審查 translator 路徑未誤用即不動 | **未動**（審查確認 orchestrator.py:1596-1598 extractor 專用通道，translator 路徑無誤用） |

---

## 2. 主上原話（決策依據，完整軌跡見 prd.md §0）

> **「不要 json schema version」** —— schema_version 移除的依據。v12 已定
> 「V1 不遷移」，版本欄位零讀者；防禦性欄位在永不遷移契約下是死重。
>
> **「index 系統要全系統一致」** —— index 同構的依據。sidecar segments 與
> chapter JSON segments 必須同構，消費端以 index 值配對、禁用數組位置。
>
> **「You always summary my context into low entropy text. you bad always.」**
> —— 本檔寫成 high-entropy 決策軌跡的原因（主上對過去 AI 的批評）。

---

## 3. 對抗性審查：index 同構後的連帶語意（prd R3 要求，本任務唯一非機械變更點）

改遍歷全量 `chapter.segments` 後，三處依 **text_segments 過濾後序** 的位置
語意是否被破壞——**設計階段逐項審查 + 落地階段實證驗證**：

| 位置 | 現況（語意） | 改全量後 | 處置（結論 + 實證） |
|---|---|---|---|
| `source_chapter_digest` payload（runstore.py:37-52） | `(chapter.index, text_index, segment.index, segment.source)`，text_index = enumerate(text_segments) 位置 | segment.index 值不變、source 不變；text_index 是過濾後序，與 segment 一一對應 | **不動**：digest 對同一章**逐 byte 不變**，既有 sidecar 不失效、不重跑。若改 digest 反而觸發全書重標註（違反 Rerun 不影響）。實證：test_nlp.py:966-967 `test_sidecar_without_schema_version_and_source_lang` 斷言 `data["source_digest"] == source_chapter_digest(doc.chapters[0])`——digest 語意未變 |
| `refine.py:98-137` text_index 注入 | sidecar segments 依 text_segments 順序產出，注入 text_index（過濾後序） | sidecar segments 變為全量——**text_index 語意需維持「text_segments 過濾後序」**（occurrences 四元定位用），不能隨 index 值 | **改為依 segment.index 值查 text_segments 序**：`annotate_text_indices(segments, text_segment_indices)`（refine.py:98-123）——`order = {seg_index: pos for pos, seg_index in enumerate(text_segment_indices)}`，**以 index 值查序，禁用 sidecar 數組位置**；空段（index 不在序列中）不注入 text_index。實證：cli.py:602-605 呼叫點 |
| `ledger.py:28` occurrences 定位 | chapter/text_index/segment_index/token 四元；text_index = text_segments 過濾後序 | 同上 | **儲存語意不變**（occurrences 的 text_index 仍是過濾後序）；消費端（refine 路徑 cli.py:602-605）以 index 值查序後注入，錯位根源消滅 |

**結論（已驗證，2026-08-13）**：
- **digest 不動**——改 = 全書重標註，違反 Rerun 不影響（設計階段已定，落地
  時以測試釘住 byte 不變）。
- **refine/cli 的 text_index 注入改為「index 值 → text_segments 序」**——原
  設計疑慮「注入邏輯若依 sidecar 數組位置計算需改」；實際檢查 `annotate_
  text_indices` 本就以 `segment.index` 查序（設計時已依 index 值實作），改
  全量後此模式變成強制，**無需改函式本體，只強化契約**（docstring 標 T05）。
- **ledger 儲存語意不變**——`occurrences` 四元定位的 text_index 維持過濾
  後序，與 index 同構契約互不衝突（text_index 是「過濾後序」、segment_index
  是「原始 index 值」，正交）。

---

## 4. 消費端配對契約（寫死）

- sidecar `segments[].index` 值 == chapter JSON `segments[].index` 值（同構）。
- 消費端（translate/extractor/corrections overlay）一律以 **index 值** 配對，
  **禁用數組位置**。
- 空段（source 空白）：全量 segments 含空段 → runner 對空段仍需產 index 值
  一致的條目（tok/pos/ner 空、sentences 缺省），維持同構；**不能跳過空段**
  （跳過即破壞同構）。
- text_index（occurrences 四元定位用）是 **text_segments 過濾後序**，與
  segment_index（原始 index 值）**正交**——兩者不可混淆：
  - text_index = 該段在 `chapter.text_segments` 中的位置（過濾空段後）；
  - segment_index = 該段在 `chapter.segments` 中的原始 index 值（全量序）。

---

## 5. Rerun 不影響（硬約束，不可妥協）

- 移除 schema_version/source_lang 後：既有 sidecar（含舊欄位）**仍判有效**，
  不觸發重標註。
- `nlp_chapter_is_valid` 只查 source_digest + analyzer_id；**不查欄位存在性**
  （runstore.py:344-348）。
- 測試覆蓋：舊格式檔（含 schema_version/source_lang）→ valid；
  **schema_version=999（不符）→ 仍 valid**（test_nlp.py:99-106——校驗已移除，
  任何版本值都不再檢查）。

---

## 6. 代價與風險

| 風險 | 緩解 | 回滾 |
|---|---|---|
| 改全量後 refine/ledger text_index 錯位 | §3 審查（`annotate_text_indices` index 值查序）+ 釘住測試 | 重跑 prepare-nlp（raw 非資產） |
| 空段破壞同構 | §4 空段守則 + 測試（test_nlp.py:981-993 `test_empty_segment_entry_produced`） | 重跑 prepare-nlp |
| digest 誤改觸發全書重跑 | §3 結論：digest 不動 + 測試驗證 digest byte 不變 | 無（不動即無風險） |
| 既有測試斷言舊欄位 | 更新測試為新契約（test_nlp.py:959-964） | — |

**代價說明**：sidecar 檔案因空段條目略增（維持同構的必要成本）；消費端
契約從「數組位置」（隱含）變成「index 值」（明示）——後續新消費端必須
遵守，否則錯位。

---

## 7. 警示（給未來 AI）

- **不要恢復 sidecar 的 `schema_version` / `source_lang`**（主上明令移除；
  尤其 schema_version = 「不要 json schema version」）。
- **不要「順手」改 digest payload**——digest 逐 byte 不變是硬契約；改 =
  全書重標註 + LLM refine 重跑（貴）。
- **corrections.json 的 schema_version（LEDGER_SCHEMA_VERSION）與 sidecar
  無關**——主上裁示僅針對 sidecar；ledger 是人工續修入口，P1-5 嚴格校驗
  必須保留（ledger.py:87-88）。
- **text_index（過濾後序）≠ segment_index（原始 index 值）**——兩者正交；
  新消費端注入 text_index 一律走 `annotate_text_indices`（refine.py:98-123），
  不要自己發明數組位置算法。
- **先讀 code 再問**：`annotate_text_indices` 是 index 值查序的實作範本；
  runner.py:362-369 是全量遍歷 + 空段條目的範本。
