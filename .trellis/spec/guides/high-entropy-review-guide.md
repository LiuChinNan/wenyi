# High-Entropy Writing & 語言認知學 Review Guide

> **Purpose**: 本專案契約文件（PRD/DESIGN/implement/spec）的寫作與審查基準。
> 主上 2026-08-13 全域元指令（原文，一字不改）：
> 「to use 第一性原則、對抗性審查，以及 `.opencode/skills/*` propoer skills +
> global proper skills to prepare commits message……And make sure comments 通過
> 語言認知學的團隊成員 review，沒有把我在 context 對話中的意圖，太過精減，變成
> low entropy text。你應該改寫並擴展我的 context，變成 high entropy context」
> （2026-08-13 全域元指令——**寫作契約**：每一條 to-do/契約必含主上原話 verbatim
> + 推理鏈 + 否決軌跡 + 代價，禁止壓縮成單行結論）
>
> 主上另一句批判（引為警示）：「You always summary my context into low entropy
> text. you bad always.」——**把主上意圖壓成結論式摘要 = 失敗**，曾導致其他 AI
> session 誤判決策因果。

---

## 1. 為什麼要 high-entropy

**問題**：AI 傾向把對話壓縮成「定案 X」式結論。但主上的設計決策帶有：
原話 verbatim（含錯拼）→ 決策演進鏈 → 被否決選項 → 代價 → 實錘出處。
壓縮後因果鏈斷裂，未來 AI session 只看到結論、看不到「為什麼」，就會：
- 誤判哪個機制現行（如把 v12 舊語當現行契約）
- 重蹈被否決的路線（如再寫 T09 自建 `_compute_nlp_digest`）
- 把歷史快照當現行設計（如「overlay 套 POS+NER」）

**反例（主上原話出處）**：master-quotes.md:135-138；T04 prd.md:10-14 檔頭警告。

## 2. 寫作契約（每一條 to-do / 契約必含）

| 元素 | 要求 |
|---|---|
| 主上原話 | **verbatim，一字不改含錯拼**（blockquote 引用） |
| 決策演進鏈 | 初議 → 改議 → 定案，勿只留最新版（例：N 值三階段） |
| 被否決選項 | 明確寫「否決了什麼 + 為什麼」 |
| 代價 | 選 A 的代價是什麼 |
| 實錘出處 | file:line 或 HANDOFF 編號或實測命令+輸出 |
| 版本標記 | 檔頭標 CURRENT / DEPRECATED / DONE，過時語標 `LEGACY` 不刪 |

## 3. 語言認知學 Review 準則（E1-E6 六維評分）

> 移植自 archive `08-12-spec-prd-rewrite-v13/design.md` §3（2026-08-13 定案，
> 昇華為常駐準則）。**任何契約文件 diff 提交前，若主上要求「過語言認知學
> review」，依本節執行。**

### 3.1 Review 者

- **oracle（對抗性審查）+ orchestrator 自檢（雙重驗證）**。
- oracle 讀 `git diff` 中重寫的檔案，逐檔評分。

### 3.2 評分維度（每維 1-5 分，共 6 維，滿分 30）

| # | 維度 | 5 分標準 | 1 分標準（失敗）|
|---|---|---|---|
| E1 | 意圖完整性 | 主上原話/決策原由完整可讀，未轉述失真 | 只剩結論表，原話消失 |
| E2 | 決策軌跡 | 選/否決/代價完整呈現，含備案 | 只有「定案 X」，無 why |
| E3 | 對抗性論證 | Oracle finding + 裁定 + 處理逐項列 | 審查結果被吞掉 |
| E4 | 契約精確度 | 現行契約正確無舊語殘留（如無 schema_version、無「overlay 套 POS+NER」當現行） | 舊格式當現行 |
| E5 | 歷史保留 | 舊版 appendix 完整 + DEPRECATED 標記 | 舊版被刪 / 無標記 |
| E6 | 未來導向 | 警示「勿重蹈」存在、閱讀者可重演決策 | 讀完仍不知「為什麼」|

### 3.3 判定規則

- 單維 ≤ 2 分 → **該檔不通過**，回重寫。
- 全部 ≥ 3 分 → 通過。
- 隨機抽 3 檔評分（meta prd / meta design / 任一 child prd），全部通過 = review 通過。

### 3.4 Review 檢查清單（oracle 逐檔對照）

- [ ] 檔頭版本狀態標記存在且正確（REDESIGN 定稿 / v12 CURRENT / DEPRECATED）
- [ ] 主上原話引用存在（至少 1 處，非轉述）
- [ ] 決策軌跡含「否決了什麼 + 為什麼」
- [ ] Oracle finding 有處理結果（接受/拒絕/降級 + 理由）
- [ ] 舊版 appendix 存在且標 DEPRECATED
- [ ] 執行結果落檔（checklist 勾選 + 完成摘要）——防「code 已實作、文件未勾」
      造成未來 AI 誤判未實作
- [ ] 跨任務接縫有註記（誰 owns 什麼、哪條鏈未閉合）

### 3.5 實務檢查點（本專案現行契約語，2026-08-13）

- sidecar 現行欄位 = `source_digest` + `analyzer_id`（+ segments/lexical_evidence），
  **無 schema_version / source_lang**（T05 移除，勿復辟）。
- corrections 現行 = **結構 B**：頂層 `pos` + `ner_dict_tags`（REDESIGN 2026-08-13
  已落地，`entries/kind` 為 v12 歷史，勿復辟）。
- overlay 僅 POS；NER 全走 HanLP dict_tags（T06 注入端）。
- nlp_digest 窗口 N = `pipeline.rolling_context_segments`（既有 key，預設 6，
  不新增 `retranslate_context_sentences`）；只 +N 不 -N。
- analyzer_id **五態（2026-08-15 架構 C）**：① `"<mtl>"`（EOS 停用、dict 空、
  MTL 整包）② +`eos:` ③ +`dict:` ④ 並存 ⑤ **`phase:<tok>|<pos>|<ner>`**
  （per-phase 模型，缺省 phase 以 `-` 表示；全 null per-phase dict → 維持 MTL
  格式與 legacy byte 相同）；空 dict byte 相同。四態為 T04 歷史基底
  （DEPRECATED by 架構 C）。
- `\u3000` 是排版線索（≈`<br/>`），非垃圾（zh-tw-full-reflow 契約）。

---

## 4. 常見失敗模式（寫作時自我檢查）

| 失敗模式 | 徵兆 | 修正 |
|---|---|---|
| Low-entropy 摘要 | 主上原話被轉述/刪除 | 貼回 verbatim blockquote |
| 只留最新裁示 | N 值三階段只剩定案 | 保留演進鏈表格 |
| 審查結果吞掉 | Oracle finding 無處理 | 列 finding + 裁定 + 理由 |
| 舊語當現行 | 「overlay 套 POS+NER」「schema_version」 | 標 DEPRECATED + 指到現行契約 |
| 執行結果未落檔 | checklist 全未勾但 code 已寫 | 勾選 + 完成摘要段 |
| 空想 error 參與決策 | 「會壞」無實錘 | 先實測/找語料，標 `[INFERRED]` 不當 blocker |

---

## 5. 語料來源

- 主上原話 SSOT：`.trellis/tasks/08-11-prepare-nlp-loop/research/master-quotes.md`
  （11 節，HANDOFF_0812~0813 編號出處；引用時帶出處）
- 決策軌跡實例：T04 prd「REDESIGN 定稿」段 +「實作完成 + Oracle 審查裁定」段、
  T04 implement「實作完成摘要」段
- 準則源出處：archive `08-12-spec-prd-rewrite-v13/design.md` §3（2026-08-13）
