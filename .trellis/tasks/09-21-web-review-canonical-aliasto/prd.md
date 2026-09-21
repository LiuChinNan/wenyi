# Web term review 支援 --canonical/--alias-to 變體

## Goal

Web 術語審查存檔失敗可修：當 term 已是某 canonical master 的 alias 時，
Web 必須能表達 CLI 已有的 `--canonical`（提升為 master）/ `--alias-to`（掛靠 master）
兩種變體，而非只能報錯叫用戶回 CLI。

## Background

- 後端 `fix_all(store, ..., canonical: bool, alias_to: str)` 兩參數皆有，
  且互斥（並存 → `ValueError("--canonical 与 --alias-to 互斥")`）。
- 無兩參數的 plain fix 命中 alias 守門（`review_loop.py:132-152`）→ 400
  `『X』已是 canonical master『Y』的 alias……運行 nlp-fix fix X --type T --canonical`。
- Web 現狀：`/glossary/fix` 與 batch 只傳 `alias_to`，**從不傳 `canonical`**；
  前端 `TermCard` 可編 target/type/subtype/gender/extra，**無 alias_to 輸入、無 canonical 控制**。
  `useGlossaryReview`/`saveAll`/`GrepScroller` 的 `alias_to` 透傳已就緒，只缺輸入端；
  `canonical` 則前後端型別皆缺。

## Requirements

- R1：`TermCard` 新增 alias_to 文字輸入（指向 master 名），寫入 dirty，隨 saveAll 與 GrepScroller 行送出。
- R2：`TermCard` 新增 canonical 提升控制（checkbox，「提升為 master」），寫入 dirty，隨 saveAll 與 GrepScroller 行送出。
- R3：兩者互斥（前端互斥：勾 canonical 清掉 alias_to；填 alias_to 退勾 canonical；後端 400 已有，錯誤顯示於面板）。
- R4：後端 `_handle_glossary_fix` 與 batch `nlp-fix-apply` 行接受 `canonical` 布林並透傳 `fix_all`。
- R5：前端型別（`GlossaryFixRequest` / `GlossaryDirtyOp` / `NlpFixRow`）新增 `canonical?: boolean`。

## Acceptance Criteria

- [ ] A1：alias term（例 `ゼミ`）在 Web 勾「提升為 master」後保存成功，不再 400；DB 與 canonical.json 與 CLI `--canonical` 等效。
- [ ] A2：填 alias_to 指向已註冊 master 後保存成功；與 CLI `--alias-to` 等效。
- [ ] A3：兩者並存送出 → 後端 400 互斥錯誤，面板顯示錯誤，零寫庫。
- [ ] A4：既有測試全綠；新增前後端測試鎖定 R1–R3。
- [ ] A5：不改變列表 API 鍵名、不動 translator/assemble、不動 adopt 路徑。

## Non-Goals

- 列表顯示 master/alias 身份（無需改列表 API）。
- CSV schema 變更（batch 行由前端組裝，無 CSV 改動）。

## Model note（已查實，2026-09-21）

- per-alias 獨立譯名**是現行模型，不是被否決的**：alias surface 是 glossary.db 獨立 PK row，
  自帶 target；`alias_to`/canonical 只做身份歸組（canonical.json + canonical row 的
  `aliases` 雙寫，不覆寫 alias row 的 target）。
- 實證（state 全人類…_All/glossary.db）：`ゼミ`→`研討課`（aliases `[]`）與
  `羽根田ゼミ`→`羽根田教授的研討會`（aliases `["ゼミ"]`）並存，兩 row 兩譯名。
- 故本任務正是要讓 Web 也能建出這種形狀（alias_to 輸入 + canonical 提升），
  與 CLI `--canonical`/`--alias-to` 等效。
