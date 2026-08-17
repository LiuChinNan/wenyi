# lexicon CLI（new/reviewed 四組檢視）+ manual dict 搬移驗證

## Goal

新增 `lexicon` 命令，統一檢視章級詞彙證據（lexical_evidence）四組：
`{nouns, entities} × {new, reviewed}`。讓主上能分別輸出 new（未審核）或
reviewed（已審核）側的 nouns/entities，取代現況「reviewed 側無檢視入口、
輸出散在 fix-nlp 下、命名 noreview 難懂」的狀態。

## Requirements

### R1. lexicon 命令（A 案，主上裁示）

- `trans-novel lexicon <book> --side new|reviewed [--kind nouns|entities|all]`
- 聚合全書各章 `nlp/ch{N}.nlp.json` 的 `lexical_evidence`，依 manual dict
  reviewed surface 拆分四組，輸出指定側
- 命名用 `new` / `reviewed`（取代 `noreview` 語意；`new` = 未審核待辦）
- 重用既有 `ledger.split_lexical_evidence` / `reviewed_surfaces`
  （reviewed SSOT = manual dict ner surface，consumer 讀取時比對，不寫回 nlp.json）
- console 輸出：surface 列表（entities 附 label）；無資料時明確提示

### R2. fix-nlp --list-new 移除（主上裁示 C）

- 刪除 `fix-nlp --list-new` flag + `_fix_nlp_list_new_impl`
- lexicon 承接其職責：`--side new` 輸出 console + `ner_candidates.csv`
  （reviewed=false 行，D7 欄位 chapter,segment,occurrence,surface,label,reviewed）
- `fix-nlp` 修正寫入 reviewed=true 行的機制不動

### R3. manual dict 搬移驗證（已定案 Q7-B，2026-08-17）

- 驗證：所有 consumer 讀 `state/<book>/nlp_dict.manual.json`（run_dir 根），
  無 `nlp/` 子目錄殘留引用
- 驗證：無實際資料檔案需搬（現況全 repo 無此檔）

## Acceptance Criteria

- [ ] `uv run trans-novel lexicon <book> --side new` 輸出 = 現 `fix-nlp --list-new`
      同內容（nouns + entities 未審核）
- [ ] `--side reviewed` 輸出已審核側（manual dict surface 命中）
- [ ] `--kind nouns|entities` 過濾正確；缺省 all
- [ ] `--side` 必填、非法值報錯；無 manual dict 時 reviewed 側為空、new 側全列
- [ ] 單測：四組拆分正確（含舊兩組向後相容）、reviewed 判定與 fix-nlp 一致
- [ ] `fix-nlp --list-new` 移除：flag 不存在、`_fix_nlp_list_new_impl` 刪除、
      其測試改掛 lexicon --side new
- [ ] grep 驗證：`trans_novel/` 內無 `nlp/` 子目錄路徑引用 manual dict

## Notes

- 輕量任務：PRD-only
- 搬移本身已完成（ledger.py:604 定案 + 全 consumer 已指向 run_dir 根），
  本任務只驗證不開發