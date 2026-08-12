# PRD — review-nlp 命令 v9：範圍 refine POS/NER + confidence 覆蓋 + --show-low（RE-SCOPED）

> 父任務：`08-11-prepare-nlp-loop`（meta）。
>
> **版本狀態（2026-08-12）：v9 RE-SCOPE / v3 DEPRECATED**。原 v3 職責
> 「prepare-nlp-review：LLM 候選 → source-lexicon.tsv pending」已作廢
> （v3 方向整條被 v9 取代）；本任務 **re-scope 為 v9 的 review-nlp 命令**：
> 範圍（chapter/sentence/paragraph）內 LLM review/refine POS+NER → 套用規則
> 寫 correction ledger → overlay 重建 → 印 diff；`--confidence` 覆蓋門檻、
> `--show-low` 掃低 confidence。v3 原 PRD 全文保留於 **Appendix A（DEPRECATED）**。
> 設計依據：`08-10-T03-glossary-llm-loop/research/pos-llm-fix-design.md`
> （意圖原典 §3.3 命令面）+ meta design.md §2.2。

## Goal（v9）

提供 `trans-novel review-nlp <book> [--chapter N] [--sentence S] [--paragraph P] [--confidence X] [--show-low]`：
範圍（可組合，缺省 = 全書）內 LLM refine 源文 **POS + NER** 標注（主上規格
第 5 步：review/refine POS/NER by chapter or by stance with arg to override
confidence level upper）→ apply_fixes（同 prepare-nlp 套用規則）→ overlay
重建 → 印 diff（from → to + confidence + comment + occurrence）。
**不審譯文（C4）**、無翻譯 gate、無 shadow overlay（不產 changes/patch）。

## Background（證據）

- **主上 6 步規格第 5 步**（意圖原典 §0.3，一字不改）：「Use `review-nlp`
  command to review/refine POS /NER by chapter or by stance with arg to
  override confidence level upper.」
- **定案 1A+1B（by stance = sentence + paragraph 都要）**（意圖原典 §0.4）：
  - `--sentence S`：segment 級，segment_ref `ch{N}-text{M}`（沿
    review_loop.py:751 segment.ref——現有標注即有，**不綁 EOS**）
  - `--paragraph P`：章內 text_segments 連續塊（沿 _pack_contiguous
    L2929 包裝；CLI 顯示段落序）
  - 可與 `--chapter` 組合
- **Oracle 審查**（意圖原典 §2）：① confidence 不進 sidecar（V1 不遷移）→
  留 ledger；③ fix 必帶 occurrence + from-match 驗證；④ **review-nlp 修
  pos+ner**（prepare-nlp 只修 pos）；⑤ ledger revision + 確定性 overlay 重建；
  ⑥ 真 HanLP + 真 provider smoke。
- **定案 3（low-confidence 出口）**（意圖原典 §0.4）：主上原提「maybe
  confidence is nlp/ch*.json's key. with `review-nlp --show-low`」——Oracle
  修正為 confidence 帶 key 留 **correction ledger**（sidecar V1 不遷移），
  `--show-low` 掃 ledger。**精神不變：低 confidence 可查、可轉人工**（C6：
  COMMENT 機制，同 glossary conflicts → resolve）。
- **套用規則**（同 prepare-nlp，意圖原典 §3.3）：conf ≥ 門檻（config 或
  `--confidence` 覆蓋）→ 寫 ledger（upsert，revision+1）；< 門檻 → 留 ledger
  帶 key 不套用；scope=global 升 dict_tags 投影；scope=local 僅列舉
  occurrence。
- **LLM 輸出契約**：同 prepare-nlp 的 fixes[]（JSON schema）；`_ask_json`
  parse 失敗回退預設值（Agent 契約，不中斷管線）。

## Requirements（v9）

1. CLI：`trans-novel review-nlp <book> [--chapter N] [--sentence S] [--paragraph P] [--confidence X] [--show-low]`
2. **範圍解析**（可組合，缺省全書）：
   - `--chapter N` 單章
   - `--sentence S` 單句（segment_ref `ch{N}-text{M}`，沿 review_loop.py:751）
   - `--paragraph P` 段落（章內 text_segments 連續塊，沿 _pack_contiguous
     L2929 包裝；CLI 顯示段落序）
3. **LLM refine**（**kinds=["pos","ner"]**——Oracle #4）：範圍內 chapters +
   sidecar → fixes[]（必帶 occurrence/from/to/scope/confidence/comment）
4. **套用規則**（同 prepare-nlp）：conf ≥ 門檻寫 ledger（T05 模組 upsert，
   revision+1）；< 門檻留 ledger 帶 key 不套用；scope=global 升 dict_tags
   投影
5. **overlay 重建**：`apply_pos_ner_overlay(sidecar, ledger_pos, ledger_ner)`
   確定性重建 → 重譯全章生效（ledger 跨章共享 SSOT）
6. **印 diff**：from → to + confidence + comment + occurrence（主上可視化
   檢視修正）
7. **`--confidence X`**：覆蓋 config `confidence_upper` 門檻（主上規格 arg to
   override）
8. **`--show-low`**：掃 **ledger** 中 confidence < 門檻條目列出（不寫 sidecar，
   COMMENT 機制，C6）
9. **不審譯文**（C4）、無「全書翻譯完成」gate、無 shadow overlay（不產
   changes/patch）
10. 並行寫入安全：寫 ledger 用原子寫 + `.run.lock`（與 T06 共用）

## Acceptance Criteria（v9）

- [ ] 範圍組合生效：`--chapter N` / `--sentence S`（segment_ref）/ `--paragraph P`
      （連續塊）單獨與組合皆只處理指定範圍
- [ ] 修 POS + NER（kinds 兩者皆修）
- [ ] 套用規則正確：conf ≥ 門檻 → 寫 ledger + overlay；< 門檻 → 留 ledger 帶
      key 不套用
- [ ] `--confidence X` 覆蓋 config 門檻（門檻規則：`confidence ≥ threshold` 才套用——
      提高 threshold → **更少**修正套用；降低 → 更多。Oracle review 2026-08-12 修正）
- [ ] `--show-low` 列出 ledger 中 confidence < 門檻條目（含 target/from/to/
      confidence/comment/occurrence）
- [ ] diff 輸出格式正確（from → to + confidence + comment + occurrence）
- [ ] overlay 重建後重譯生效（ledger revision 變化 → 重譯全章）
- [ ] **不寫回 sidecar 非 baseline/overlay 路徑**（nlp/ch*.nlp.json 寫入者限
      HanLP runner baseline + overlay 覆寫；review-nlp 只改 ledger）；
      **不產翻譯 target**；**不寫 glossary.db**
- [ ] 無翻譯 gate：未翻譯完成的書也可 review-nlp
- [ ] `_ask_json` 失敗 → 回退預設值不中斷管線（fake LLM 測試）
- [ ] 真 HanLP + 真 provider smoke（Oracle #6）：真實單章 → 單一 span POS/NER
      修正 → overlay → 捕獲 prompt → live 驗證
- [ ] 新增測試（fake LLM / 契約 parse 失敗 / 範圍解析）；全套件測試綠

## 依賴 / 關係（v9）

- **必等**：T05（ledger 資料層模組）；T01（sidecar 契約，讀取 nlp json 輸入
  格式）
- 實務輸入：T06 產出（或現行 `prepare --nlp` 產出）的 sidecar + T03 ledger
- 與 T06 共用 ledger 資料層與 overlay（lock 協定）
- 可延後：T04（EOS 句界，`--sentence` 用現有 segment_ref）

## Out of Scope（v9）

- 直接 patch sidecar 非 baseline/overlay 路徑（已定案：sidecar = 投影，寫入者
  限 HanLP runner baseline + overlay 覆寫）
- 審 ZH 譯文（C4，主上自己看）
- 產出翻譯 target / 寫 glossary.db（全域禁止）
- 全書翻譯審校（現行 review 命令，不改動）
- prepare-nlp 的「全書 LLM 修正 pass」（→ T06；本命令是針對性 refine）
- EOS 句界整合（→ T04）

---

## Appendix A（DEPRECATED，2026-08-12）：v3 原 PRD 全文

> **本附錄為 v3 原 PRD 完整保留（決策軌跡，不刪）**。v3 已作廢，本任務
> re-scope 為 v9 review-nlp 命令。**任何未來 AI session 讀到本附錄時必須
> 知道：這是歷史方向，不是現行設計。**

### v3 Goal

提供 `trans-novel prepare-nlp-review <book> [--chapter N]`：LLM（cheap tier）
逐章讀原文 + `nlp/ch{N}.nlp.json`（tok/pos/ner），判斷分詞/實體錯誤，產出
候選 `{source, type, reason}` 合併入 `source-lexicon.tsv` 標記 `pending`；
取證（reason/章節/fingerprint）另存可丟棄 `nlp/review-<ts>/`。**不寫回
nlp json、不產翻譯 target、不寫 glossary.db**（source-side only）。

### v3 Background（證據）

- 現行 review 有「全書翻譯完成」gate + shadow overlay（changes/patch）→
  本命令是**輕量版**：無 gate、無 overlay（meta design.md §2.2）。
- Q5 已決（A：候選直接進 set 檔）：review 候選直接寫入 source-lexicon.tsv
  標記 `pending`，`prepare-nlp-set` 只做過濾確認。
- Oracle P2：TSV 保持三欄 SSOT——reason 不進 TSV；取證是 review 元資料，
  存可丟棄 `nlp/review-<ts>/`。
- LLM 輸出契約：JSON schema `{candidates:[{source,type,reason}]}`；
  `_ask_json` parse 失敗回退預設值。
- 典型候選：被切散的詞（「クリトリ|ス」→ クリトリス）、人名（NER 漏抓）、
  敬稱附著、動詞/形容詞複合形。
- freeze 期間合併被拒（提示先解凍）——freeze 狀態由 T05 模組讀取。

### v3 Requirements

1. CLI：`trans-novel prepare-nlp-review <book> [--chapter N]`（預設全章）
2. 輸入：每章原文 + nlp json（T01 sidecar 契約）
3. LLM 職責（cheap tier，逐章）：判斷分詞/實體錯誤 → 候選
   `{source, type, reason}`；type ∈ noun|person|honorific|verb|adj
4. SSOT 寫入：候選合併入 source-lexicon.tsv 標 pending（T05 去重 by
   source+type；已 confirmed 跳過；已 pending 更新 reason 不重複）
5. 取證另存（可丟棄）：`nlp/review-<ts>/ch{N}.json`——reason 不進 TSV
6. 不寫回 nlp json（無 patch 層）；不產翻譯 target；不寫 glossary.db
7. freeze 狀態：凍結中 → 拒絕合併並提示先解凍
8. 並行寫入安全：多章候選合併 TSV 用原子寫 + lock（與 T07 共用協定）

### v3 Acceptance Criteria

- 逐章產出候選並合併入 TSV 標 pending；`--chapter N` 只處理指定章
- 去重：同 (source,type) 不重複插入；已 confirmed 的 source 跳過
- 不寫回 nlp json（內容/mtime 不變）；不產翻譯 target；不寫 glossary.db
- 取證檔含候選 + reason + 章節 + fingerprint；TSV 維持三欄
- 凍結中執行 → 明確拒絕 + 提示先解凍
- `_ask_json` 失敗 → 回退預設值不中斷（fake LLM 測試）
- 新增測試（含 fake LLM / 契約 parse 失敗路徑）；全套件測試綠

### v3 依賴 / Out of Scope

- 必等 T05（lexicon TSV 模組）；T01（sidecar 契約）；實務輸入 T06 產出；
  與 T07 共用 TSV 並行寫入（lock 協定）；可延後 T04
- Out of Scope：直接 patch nlp json（已定案不做）、產出翻譯 target / 寫
  glossary.db（全域禁止）、全書翻譯審校（現行 review 命令不改動）、EOS
  句界整合（→T04）

---

## 作廢對照（v3 → v9，防止誤讀）

| 面向 | v3 prepare-nlp-review（DEPRECATED） | v9 review-nlp（CURRENT） |
|---|---|---|
| 命令名 | prepare-nlp-review | review-nlp |
| LLM 角色 | 產候選（只讀，不寫）| 自動修正寫 ledger（refine pos+ner）|
| 輸出 | TSV pending + review-<ts>/ 取證 | ledger entries + overlay 重建 + diff |
| 範圍 | --chapter N | --chapter / --sentence / --paragraph 組合 |
| confidence | 無 | --confidence 覆蓋 + --show-low 掃描 |
| SSOT | source-lexicon.tsv | correction ledger |
| 人工介面 | prepare-nlp-set confirm | --show-low（COMMENT 機制）+ 主上看譯文 |
