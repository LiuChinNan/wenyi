# PRD — correction ledger 資料層模組（RE-SCOPED from source-lexicon 詞典模組）

> 父任務：`08-11-prepare-nlp-loop`（meta）。
>
> **版本狀態（2026-08-12）：v9 RE-SCOPE / v3 DEPRECATED**。原 v3 職責
> 「source-lexicon.tsv 讀寫模組 + upsert_term 空 target 填充契約小改」已作廢
> （v3 方向整條被 v9 取代，見 meta prd.md §子任務分解）；本任務 **re-scope 為
> correction ledger 資料層模組**——v9 命令層（T06 prepare-nlp / T08 review-nlp）
> 的共用資料地基。v3 原 PRD 全文保留於 **Appendix A（DEPRECATED）**。
> 設計依據：`08-10-T03-glossary-llm-loop/research/pos-llm-fix-design.md`
> （意圖原典 §3.2 產物契約）+ meta design.md §3（資料契約）。

## Goal（v9）

建立 `state/<book>/nlp/pos.json` + `ner.json`（**correction ledger，修正 SSOT**）
的讀寫模組（`trans_novel/nlp/ledger.py`）：條目 upsert（帶 occurrence /
confidence / provenance）、revision 遞增、同 target+occurrence 衝突消解
（高 confidence 勝）、low-confidence 查詢（供 `review-nlp --show-low`）、
scope=global 條目列舉（供 T06 dict_tags 投影）。本 task 是命令層（T06/T08）
的共用基礎，**不包含任何 CLI 命令**。

## Background（證據）

- **v9 核心模型**（meta design.md §1）：correction ledger = **唯一 SSOT**；
  nlp sidecar（V1）是衍生投影，由 overlay 確定性重建；ledger 不觸 glossary
  store。Oracle 審查（意圖原典 §2）：① confidence 不進 sidecar（V1 不遷移）；
  ② ledger = 唯一 SSOT，dict_tags 投影由 T06 從 ledger 生成；③ fix 必帶
  occurrence（from-match 驗證）；⑤ ledger revision + 確定性 overlay 重建
  （消 LLM 重跑隨機）。
- **ledger 產物契約**（意圖原典 §3.2）：
  ```json
  {"schema_version": 1, "revision": 7, "entries": [
    {"target": "ペニス", "pos": "NR", "from": "NN",
     "occurrences": [{"chapter": 3, "segment": 17, "token": 5}],
     "scope": "global", "confidence": 0.97,
     "comment": "專名（器官），pos 應為 NR",
     "source": "prepare-nlp|review-nlp", "updated_at": "..."}]}
  ```
  `ner.json` 同構（`"ner": "B-ORG"`）。每條必帶 occurrences / scope /
  confidence / from / comment / source / updated_at（provenance）。
- **原子寫模式**：沿用 `write_json_atomic`（repo 既有）+ `.run.lock` 跨進程鎖。
- **upsert 語意參考**（store.py:380-437 `upsert_term` 三路徑：insert / unchanged /
  conflict 保留舊值）——ledger 沿用「保留語意」精神，但衝突消解規則不同：
  **同 target+occurrence → 高 confidence 勝，低者記 comment**（意圖原典 §3.3 套用規則）。

## Requirements（v9）

1. `LedgerStore`（`trans_novel/nlp/ledger.py`）提供 pos.json / ner.json 讀寫：
   - 讀：解析 ledger（schema_version / revision / entries）；缺檔 → 空 ledger
     （revision 0）；schema_version 不符 → 明確錯誤（不靜默遷移）
   - 寫：原子寫（沿用 `write_json_atomic` 模式）；revision+1（每次寫入遞增，
     供 overlay 重建判斷「ledger 變了才重跑」與收斂判斷「一輪無新修正」）
   - upsert：by **`(kind, target, scope, occurrence)`**（見下 Oracle 註）；同
      identity → 合併（高 confidence 勝，低者記 comment）；不同 occurrence →
     各自保留
     > **Oracle review 2026-08-12 修正（identity 與 global 合併語意閉合）**：
     > - **upsert identity = `(kind, target, scope, occurrence)`**——`occurrences`
     >   陣列內每一項都是獨立 identity；scope=global 條目若列多個 occurrence，
     >   每個 occurrence 獨立判衝突（不同 occurrence 各自保留，合併 = 同一
     >   occurrence 同 target 的新建議覆蓋舊建議）
     > - **global 條目的全域語意 = 列舉的 occurrences 之外，另標「全書一致」**：
     >   T06 dict_tags 投影消費的是 `scope=global` 條目的 `target→to` 純映射
     >   （不依 occurrence）；local 條目只消費列舉 occurrence
     > - 同 target 同時有 global 與 local 條目（如「ペニス」global NR + 某章
     >   local 例外）→ **各自保留**（global 投影 dict_tags；local 列舉套用，
     >   套用時以 local 優先——occurrence 命中 local 則用 local 的 to）
2. **查詢介面**：
   - `low_confidence(threshold)`：列 confidence < 門檻條目（供 `--show-low`，
     COMMENT 機制，C6）
   - `global_entries(kind)`：列 scope=global 條目（供 T06 dict_tags 投影）
   - `by_occurrence(chapter, segment, token)`：供 overlay 套用時 from-match 驗證
3. **from-match 驗證支援**：overlay 套用時現標注 == from 才套用（防錯位）；
   ledger 層提供條目→(target, from, to) 的讀取
4. 模組不直接寫 sidecar（overlay 屬 T03/T06）；不寫 glossary.db（SSOT 治理）；
   不產 CLI
5. **key 正規化**：target 正規化與 glossary matcher 同（NFKC + casefold，
   意圖原典 §5 不變契約）

## Acceptance Criteria（v9）

- [ ] pos.json / ner.json roundtrip：寫入 → 讀回內容等價（含 revision 遞增、
      occurrences / confidence / provenance 完整保留）
- [ ] upsert：同 (kind, target, scope, occurrence) 重複寫入 → 高 confidence 勝，
      低者記 comment；不同 occurrence → 各自保留
- [ ] global/local 並存（Oracle review 2026-08-12）：同 target 同時有 global 與
      local 條目 → 各自保留；`by_occurrence` 命中 local 時以 local 的 to 優先
      （overlay 套用語意）
- [ ] revision 語意：每次寫入 +1；空 ledger 起始 revision 0；重建判斷正確
- [ ] `low_confidence(threshold)` 過濾正確（= 門檻邊界測試：等於門檻算過、
      小於算低）
- [ ] `global_entries` / `by_occurrence` 查詢正確
- [ ] schema_version 不符 → 明確錯誤，不靜默遷移
- [ ] 原子寫：並發/崩潰模擬下檔案不損毀；`.run.lock` 生效
- [ ] **glossary.db 零耦合**：模組不 import / 不寫 store 層
- [ ] 新增單元測試（test_ledger.py）覆蓋上述；全套件測試綠

## 依賴 / 關係（v9）

- **前置：無**（本 task 是命令層的地基，可最先進行）
- 被消費：T06（prepare-nlp-cmd：LLM fixes 寫 ledger + overlay 重建 +
  dict_tags 投影讀 global_entries）、T08（review-nlp：refine 寫 ledger +
  --show-low 掃 low_confidence）
- 上游契約：r18-resume-nlp（T01）的 sidecar 契約（overlay 套用時讀取
  segments 做 from-match）；與本模組無直接耦合
- 與 T03（glossary-llm-loop，v9 主體 in_progress）分工：**T03 定 ledger 契約
  與 overlay 函式語意**（意圖原典 §3.2/§3.5），本任務實作資料層；若 T03 已
  含資料層實作，本任務縮為補測試/對帳（在 child prd 標記）

## Out of Scope（v9）

- 任何 CLI 命令（prepare-nlp → T06；review-nlp → T08）
- overlay 重建函式（`apply_pos_ner_overlay` → T03 定義 + T06 整合）
- dict_tags 投影生成（→ T06）
- LLM refine / fix 產生（→ T03/T06/T08）
- glossary.db 任何寫入/刪除語意（全域禁止）
- source-lexicon.tsv / upsert_term 契約小改（v3 作廢，見 Appendix A）

---

## Appendix A（DEPRECATED，2026-08-12）：v3 原 PRD 全文

> **本附錄為 v3 原 PRD 完整保留（決策軌跡，不刪）**。v3 已作廢（主上第三次
> 方向糾正——「LLM 自動修正標注 + translator 直接吃」取代「人工 review →
> set → freeze → dict 注入」），本任務 re-scope 為 ledger 資料層。
> **任何未來 AI session 讀到本附錄時必須知道：這是歷史方向，不是現行設計。**

### v3 Goal

建立 `state/<book>/source-lexicon.tsv` 的讀寫模組（SSOT #1 的資料層）：TSV 3 欄
解析/寫入、freeze 標記、去重；並完成 glossary `upsert_term` 契約小改——
「existing.target 為空 → 直接填充、不記 conflict」。本 task 是命令層
（T06/T07/T08）的共用基礎，不包含任何 CLI 命令。

### v3 Background（證據）

- SSOT #1 = source lexicon，僅原文側（哪些詞、什麼詞性），控制 NLP 分詞，
  可凍結、每輪迭代更新（meta prd.md §核心模型）。
- 契約（meta design.md §2.3）：`source<TAB>type<TAB>status`；`type` ∈
  `noun|person|honorific|verb|adj`；`status` ∈ `pending|confirmed`；第一行可選
  header；`#` 開頭為註解。
- 位置：`state/<book>/source-lexicon.tsv` + `state/<book>/source-lexicon.frozen`，
  **nlp/ 之外**（Oracle P0-1：防被 prepare-nlp 清空）。
- `upsert_term` 現行語意（store.py:380-437）：新 source 才 insert；既有 target
  相同 → unchanged；不同 → conflict 保留舊值。錨點同步（target 空）撞既有
  非空 target 會走 conflict 分支打成假衝突 → 契約小改：`existing.target` 為空
  → 直接填充（store.py:428 前加判斷）。現有庫無空 target 條目 → 零影響。

### v3 Requirements

1. `LexiconStore` 提供 TSV 讀寫：讀（3 欄 TSV、header/註解/UTF-8、非法值報錯）、
   寫（原子寫、保留註解與順序）、去重（by source+type）
2. freeze 標記：`.frozen` 寫入/判讀；freeze 後全表視為 confirmed
3. `rebuild_fingerprint` 計算：`hash(source_digest + analyzer_id + dict_identity)`
4. `upsert_term` 契約小改：existing.target 空 → 直接填充、不記 conflict；非空
   → 行為不變。附測試
5. 模組不直接寫 glossary.db（除 upsert_term 契約外零耦合）；不產 CLI

### v3 Acceptance Criteria

- TSV roundtrip（header + 註解 + 3 欄等價）；非法 type/status 明確錯誤；
  去重合併；freeze/unfreeze 判讀；rebuild_fingerprint 穩定；upsert_term 空
  target 填充無 conflict；既有 extractor/refine/seed 測試綠；新增單元測試。

### v3 依賴 / Out of Scope

- 前置無；被消費 T06（錨點同步）/T07（set CLI）/T08（候選合併）
- Out of Scope：CLI 命令（→T07）、dict 組裝/注入（→T06+T03）、錨點同步流程
  （→T06）、LLM 候選（→T08）、glossary.db 刪除/重建（全域禁止）
