# PRD — source-lexicon 詞典模組 + upsert_term "filled" 規則

## Goal

建立 `state/<book>/source-lexicon.tsv` 的讀寫模組（SSOT #1 的資料層）：TSV 3 欄解析/寫入、freeze 標記、去重；並完成 glossary `upsert_term` 契約小改——「existing.target 為空 → 直接填充、不記 conflict」。本 task 是命令層（T06/T07/T08）的共用基礎，不包含任何 CLI 命令。

## Background（證據）

- SSOT #1 = source lexicon，僅原文側（哪些詞、什麼詞性），控制 NLP 分詞，可凍結、每輪迭代更新（meta prd.md §核心模型）。
- 契約（meta design.md §2.3）：`source<TAB>type<TAB>status`；`type` ∈ `noun|person|honorific|verb|adj`（原文 segmentation override 提示，非翻譯契約、非 NER 保證——Oracle P1）；`status` ∈ `pending|confirmed`；第一行可選 header；`#` 開頭為註解。
- 位置：`state/<book>/source-lexicon.tsv` + `state/<book>/source-lexicon.frozen`，**nlp/ 之外**（Oracle P0-1：防被 prepare-nlp 清空；任何命令不得刪除）。
- `upsert_term` 現行語意（store.py:380-437）：新 source 才 insert；既有 target 相同 → unchanged；不同 → conflict 保留舊值。錨點同步（target 空）撞既有非空 target 會走 conflict 分支打成假衝突 → 契約小改：`existing.target` 為空 → 直接填充（store.py:428 前加判斷）。現有庫無空 target 條目 → **零影響**，僅錨點受益（Oracle P0-2 + 主上「只增不刪」定案）。

## Requirements

1. `LexiconStore`（或同名模組）提供 TSV 讀寫：
   - 讀：解析 3 欄 TSV（支援選用 header、`#` 註解、UTF-8）；型別/狀態非法值報明確錯誤
   - 寫：原子寫（沿用 `write_json_atomic` 模式或同級保證）；保留註解與既有順序
   - 去重：by `source+type`（review 候選合併時用）；不可有重複 (source,type) 行
2. freeze 標記：
   - `source-lexicon.frozen` 寫入/判讀（一輪版本凍結）；`unfreeze` 解除（Oracle kill-list：非永久不可修改）
   - freeze 後全表視為 confirmed（T07 命令層消費此語意）
3. `rebuild_fingerprint` 計算：`hash(source_digest + analyzer_id + dict_identity)`——供 T06 判斷「dict 變了才重跑」；**只供 prepare-nlp 使用，不寫入 sidecar、不與 T01 `source_digest`（source-only）混稱**（Oracle review 2026-08-11 釐清）
4. `upsert_term` 契約小改：existing.target 為空 → 直接填充新 target、**不記 conflict**；existing.target 非空 → 行為不變（相同 unchanged / 不同 conflict 保留舊值）。附測試。
5. 模組不直接寫 glossary.db（除上述 upsert_term 契約外零耦合）；不產 CLI。

## Acceptance Criteria

- [ ] TSV roundtrip：含 header + `#` 註解 + 3 欄資料的檔讀寫後內容等價（順序/註解保留）
- [ ] 非法 type/status（如 `type=foo`、缺欄）→ 明確錯誤，非靜默跳過
- [ ] 去重：同 (source,type) 重複寫入 → 合併為一（或明確報錯，二選一並寫入 prd 決策）
- [ ] freeze 寫入 `.frozen`、判讀正確；unfreeze 後解除；freeze 狀態可由 T07/T08 讀取
- [ ] `rebuild_fingerprint` 計算正確（含 dict_identity；重複計算穩定）；不含 dict 身份變更時值改變
- [ ] `upsert_term`：existing.target 空 → 直接填充、無 conflict；target 相同 → unchanged；target 不同 → conflict 保留舊值（回歸）
- [ ] 現有庫（含空 target 語意）不受影響：既有 extractor/refine/seed 測試綠
- [ ] 新增單元測試覆蓋 TSV 解析/寫入/去重/freeze + upsert_term 空 target 路徑；全套件測試綠

## 依賴 / 關係

- **前置：無**（本 task 是命令層的地基，可最先進行）
- 被消費：T06（prepare-nlp-cmd：錨點同步讀 lexicon + 調 upsert_term）、T07（prepare-nlp-set：list/confirm/freeze CLI 包這層）、T08（prepare-nlp-review：候選合併入 TSV）
- 上游契約：r18-resume-nlp（T01）的 sidecar digest 與本模組無直接耦合，但 T06 重標註判斷會同時用兩者

## Out of Scope

- 任何 CLI 命令（list/confirm/freeze 命令 → T07）
- dict 組裝 / HanLP dictionary 注入（→ T06 + T03 C 通道）
- 錨點同步流程（「existing.target 非空 → SKIP」守則在 T06 命令層）
- LLM 候選（→ T08）
- glossary.db 任何刪除/重建語意（全域禁止）
