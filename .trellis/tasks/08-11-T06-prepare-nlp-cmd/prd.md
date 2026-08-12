# PRD — prepare-nlp 命令 v9：標注 + LLM 修正 POS + ledger 寫入 + overlay 重建（RE-SCOPED）

> 父任務：`08-11-prepare-nlp-loop`（meta）。
>
> **版本狀態（2026-08-12）：v9 RE-SCOPE / v3 DEPRECATED**。原 v3 職責
> 「清空 nlp/ 全量重建 + HanLP dict 注入 + glossary.db 錨點同步」已作廢
> （v3 方向整條被 v9 取代）；本任務 **re-scope 為 v9 的 prepare-nlp 命令**：
> HanLP 標注 → LLM 全書自動修正 POS（kind=pos）→ correction ledger 寫入 →
> 確定性 overlay 重建 sidecar。v3 原 PRD 全文保留於 **Appendix A（DEPRECATED）**。
> 設計依據：`08-10-T03-glossary-llm-loop/research/pos-llm-fix-design.md`
> （意圖原典 §3.3 命令面）+ meta design.md §2.1。

## Goal（v9）

Fork 現行 `prepare --nlp`（cli.py:559）為獨立命令
`trans-novel prepare-nlp <book> [--confidence X]`：HanLP tok/pos/ner per
chapter（現有 runner 邏輯不改）→ LLM 全書自動修正 POS（filter kind=pos）→
套用規則寫入 correction ledger（conf ≥ 門檻自動寫；低 conf 留 ledger 帶 key
不套用）→ **從 ledger 確定性 overlay 重建 sidecar**（消 LLM 重跑隨機）。
冪等（兩層，Oracle review 2026-08-12）：HanLP 層 sidecar digest 未變 → 跳過
重標註；**LLM refine 層以 per-chapter refine provenance 判斷（非 digest）**——
既有有效 sidecar 未跑過 refine 仍須完成全書 LLM pass（見 Requirement 6）。

**不做（v3 舊職責作廢）**：glossary.db 錨點同步、source-lexicon.tsv、freeze、
HanLP dict 注入重標註、清空 nlp/ 全量重建。dict_tags 投影（word→tag 純映射）
仍由本命令從 ledger 生成（Oracle #2），但那是給 HanLP 的**輔助投影**，不是
修正主通道。

## Background（證據）

- **主上 6 步規格第 2-3 步**（意圖原典 §0.3，一字不改）：「Use HanLP to token /
  POS / NER. use LLM to 修正/回寫 POS 標注（POS.json 可能是 nlp JSON 的側車檔，
  或 HanLP 的 POS 詞典）by all book。with default confidence level upper
  (should be in config.yaml)」
- **Oracle 審查**（意圖原典 §2）：① confidence 不進 sidecar（V1 不遷移）→ 留
  ledger；② metadata word→{pos,...} 不能直接作 dict_tags → ledger = SSOT、
  T06 生成純映射投影；③ fix 必帶 occurrence + from-match 驗證、僅 scope=global
  升全域；④ **prepare-nlp 只 filter kind=pos**（review-nlp 才 pos+ner）；
  ⑤ ledger revision + 翻譯前確定性 overlay 重建（消重跑隨機）；⑥ 真 HanLP +
  真 provider smoke。
- **套用規則**（意圖原典 §3.3，全自動 C5）：
  - confidence ≥ 門檻（config `confidence_upper` 或 `--confidence`）→ 寫入
    ledger pos.json（upsert，revision+1；同 target+occurrence 衝突 → 高
    confidence 勝，低者記 comment）
  - confidence < 門檻 → 留 ledger 帶 key，不套用（`--show-low` 可掃，C6）
  - scope=global 且無歧義 → 全域條目（升 dict_tags 投影）；scope=local →
    僅列舉 occurrence 套用
- **overlay**：`apply_pos_ner_overlay(sidecar, ledger_pos, ledger_ner)` 從 ledger
  確定性重建 sidecar segments pos/ner 欄位（sidecar=投影，不寫 confidence，
  V1 schema 不遷移）；lexical_evidence 重聚供 extractor 用（extractor 間接
  通道保留，雙通道皆吃新標注）。
- **sidecar 契約 owner = T01**（[定]：schema_version + source digest + analyzer
  id + segments + lexical_evidence）；舊 `aggregate` key 檔視為缺失重跑。
- **digest 兩值**（Oracle review 2026-08-11 釐清）：T01 `source_digest`
  （sidecar 欄位，runstore.py:37-52）= source-only SHA-256，僅驗源文；
  `rebuild_fingerprint` = `hash(source_digest + analyzer_id + dict_identity)`
  只供判斷「dict 變了才重跑」。v9：ledger 變更由 `revision` 承擔（overlay
  重跑條件 = ledger revision 變 or sidecar digest 變）。

## Requirements（v9）

1. CLI：`trans-novel prepare-nlp <book> [--confidence X]`；沿用 `.run.lock`
   跨進程鎖
2. **HanLP 標注**：per chapter tok/pos/ner（現有 runner 邏輯不改，
   `HanLPRunner.run_document` runner.py:141-178）
3. **LLM 修正 pass**（全書，per chapter batch，**kinds=["pos"]**——Oracle #4；
   tier = config `refine_tier`；輸入 = source text + HanLP pos/ner + tok +
   tagset 白名單提示（CTB/npcmj）；輸出 = fixes[] 必帶 occurrence）：
   ```json
   {"fixes": [
     {"kind": "pos", "target": "ペニス", "from": "NN", "to": "NR",
      "occurrences": [{"chapter": 3, "segment": 17, "token": 5}],
      "scope": "global", "comment": "專名（器官）", "confidence": 0.97},
     {"kind": "pos", "target": "橋", "from": "NN", "to": "NR",
      "occurrences": [{"chapter": 1, "segment": 3, "token": 2}],
      "scope": "local", "comment": "此處為人名，僅本處", "confidence": 0.85}
   ]}
   ```
4. **套用規則**（全自動）：conf ≥ 門檻寫 ledger（T05 模組 upsert）；< 門檻留
   ledger 帶 key 不套用；scope=global 升 dict_tags 投影（word→tag 純映射，
   傳 HanLP 輔助，Oracle #2）
5. **overlay 重建**：`apply_pos_ner_overlay(sidecar, ledger_pos, ledger_ner)`
   確定性重建 sidecar；lexical_evidence 重聚（orchestrator `_load_lexical_evidence`
   :372-390 消費）
6. **冪等**（Oracle review 2026-08-12 修正——**digest skip ≠ LLM refine 已跑**）：
   - HanLP 標注層：sidecar digest 未變 → 跳過該章重標註
   - **LLM refine 層：以 per-chapter refine provenance 判斷**（ledger 記錄該章
     已 refine 的 revision + 章指紋），非 sidecar digest——既有有效 sidecar
     （如 `prepare --nlp` 產出、未跑過 refine）digest 不變**仍須完成全書 LLM
     pass**；`--force` 強制重跑 refine
   - 無 sidecar / 舊 `aggregate` key → 視為缺失重跑（baseline + refine 皆跑）
7. **安全守則**：sidecar 寫入者限兩類（Oracle review 2026-08-12 閉合）——
   **HanLP runner**（寫 raw baseline）與 **overlay**（覆寫為修正後產物）；
   V1 schema 不遷移、不寫 confidence；glossary.db / chapters / manifest 一律不動
8. 模型選擇/功能開關讀 `config.yaml` `nlp:` 區段（T02 產物）+ confidence_upper
   /refine_tier/refine_batch_size（T03 擴充）；無區段 = 現狀（auto）

## Acceptance Criteria（v9）

- [ ] `prepare-nlp` 產出 sidecar（V1 契約欄位）+ ledger pos.json（revision+1、
      occurrence 定位、from-match 驗證）
- [ ] confidence ≥ 門檻 → 自動寫 ledger + overlay 套用；< 門檻 → 留 ledger 帶
      key 不套用（--show-low 可掃）
- [ ] 只修 POS（kind=pos）：NER 不動（review-nlp 才修 NER）
- [ ] scope=global → dict_tags 投影生成（word→tag 純映射）；scope=local →
      僅列舉 occurrence 套用
- [ ] overlay 確定性：同 ledger + 同 sidecar → 同輸出（重跑不漂移，Oracle #5）
- [ ] 冪等：HanLP 層 digest 未變 skip 重標註；**LLM refine 層 per-chapter
      provenance 判斷（非 digest）**——既有 sidecar 未 refine 仍跑 LLM pass；
      `--force` 強制重跑 refine；重跑不重複套用
- [ ] **sidecar V1 不遷移**：無 confidence 欄位；寫入者限 HanLP runner（baseline）
      與 overlay（覆寫）（驗證：非此兩路徑不得寫 sidecar）
- [ ] glossary.db 零變動（ledger 不觸 store）
- [ ] 舊 `aggregate` key nlp 檔 → 視為缺失觸發重標註，不靜默退化
- [ ] `prepare --nlp` 舊命令行為保留（並存，不刪除）
- [ ] 真 HanLP + 真 provider smoke（Oracle #6）：真實單章、單一 span POS 修正
      → overlay → 捕獲 prompt → live 驗證
- [ ] 全套件測試綠（含 test_refine / test_ledger / test_overlay + CLI 路徑）

## 依賴 / 關係（v9）

- **必等**：T01（sidecar 契約）、T02（config nlp: 區段）、T03（ledger 契約 +
  overlay 函式語意，in_progress）、T05（ledger 資料層模組）
- 被消費：T08（review-nlp 讀/寫 ledger 共用資料層 + overlay）
- 可延後：T04（EOS 句界，不綁首版）

## Out of Scope（v9）

- LLM refine 產出（→ T03 契約 / 本命令修正 pass）
- review-nlp 命令（→ T08）
- EOS 句界（→ T04，可延後）
- glossary.db 清庫/重建（全域禁止）；`glossary-set` 命令（v3 已砍，仍不建）
- source-lexicon.tsv / 錨點同步 / freeze（v3 作廢，見 Appendix A）
- 敬稱治理（→ 08-10-glossary-honorific-support）

---

## Appendix A（DEPRECATED，2026-08-12）：v3 原 PRD 全文

> **本附錄為 v3 原 PRD 完整保留（決策軌跡，不刪）**。v3 已作廢，本任務
> re-scope 為 v9 prepare-nlp 命令。**任何未來 AI session 讀到本附錄時必須
> 知道：這是歷史方向，不是現行設計。**

### v3 Goal

Fork 現行 `prepare --nlp`（cli.py:559）為獨立命令
`trans-novel prepare-nlp <book> [--force]`：以 HanLP dictionary（global 資產
∪ per-book 凍結 lexicon）全量重建 `nlp/` sidecar，並把凍結 set 的
noun/person/honorific 以 source-anchored 錨點（target 空）增量同步進
glossary.db——**只增不刪、冪等、任何書可跑**。

### v3 Background（證據）

- **Oracle P0-2**：空 target 全量清空/覆寫會刪真實翻譯決策 → 本命令「不清庫、
  不刪既有 target」；**P0-1**：set.tsv 在 nlp/ 內會被清空 → lexicon 在書根。
- 錨點同步逐條守則（meta design.md §2.1）：existing 不存在 → insert 錨點
  （target 空）；existing.target 空 → merge（冪等；T05 契約小改後直接填充）；
  **existing.target 非空 → SKIP**（防空 target upsert 走 conflict 分支把既有
  詞打成假衝突）。
- `upsert_term` 天生保留語意（store.py:380-437）；verb/adj 僅進 dict。
- dict 組裝：global 資產（`assets/glossary/{lang}.json`，T03 產物）∪ per-book
  凍結 lexicon——**唯讀投影**，per-book set 不回寫全域資產（Q6=C）。
- 已知 bug 動機：`aggregate` 舊 key 靜默不注入（orchestrator.py:372）；
  「クリトリ|ス」切散需 lexicon 修正驗證。

### v3 Requirements

1. CLI：`trans-novel prepare-nlp <book> [--force]`；沿用 `.run.lock`
2. **重建語意**：清空 `nlp/` → 以組裝 dict 全量重標註（含 dictionary）
3. **dict 組裝**：global 資產 ∪ per-book 凍結 lexicon → HanLP dictionary
   （C 通道）；`_PIPE_CACHE` key 含 dictionary 身份
4. **sidecar 寫入**：依 T01 契約；舊 `aggregate` 視為缺失重跑
5. **glossary 錨點增量同步**：凍結 set noun/person/honorific → upsert_term
   錨點（target 空），逐條守則；verb/adj 僅進 dict
6. **冪等**：無 `--force` 且 `rebuild_fingerprint` 未變 → skip
7. **安全守則**：source-lexicon.tsv / `.frozen` 永不被刪除或覆寫
8. 模型選擇/功能開關讀 `config.yaml` `nlp:` 區段

### v3 Acceptance Criteria

- 新書/已 prepared 書跑 prepare-nlp → 產出完整 sidecar；重跑 skip；
  `--force` 強制重建；dict 注入後「クリトリス」不再切散；錨點同步空 target
  入 glossary.db、既有非空 target SKIP；冪等；verb/adj 不入 glossary.db；
  source-lexicon.tsv 前後不變；舊 aggregate 觸發重標註；`prepare --nlp` 並存；
  全套件測試綠。

### v3 依賴 / Out of Scope

- 必等 T01/T02/T03/T05；被消費 T08（review 讀 nlp json）；可延後 T04
- Out of Scope：LLM 候選（→T08）、set CLI（→T07）、EOS（→T04）、
  glossary.db 清庫/重建（全域禁止）、`glossary-set`（已砍）、敬稱治理
