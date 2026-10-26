# review-apply 成功文案釐清：明示已寫回 chapters

## Goal

AC8 實證：成功輸出「导出物仍是旧文本…重跑 assemble」被誤讀為 chapters 未更新。修正 review-apply 成功訊息文案：明確列出寫回 chapters/ch*.json 的章集合、applies/ 僅回滾快照定位、assemble 提示另指 output/ 產物。

## Requirements

- TBD

## Acceptance Criteria

- [ ] TBD

## Notes

- Keep `prd.md` focused on requirements, constraints, and acceptance criteria.
- Lightweight tasks can remain PRD-only.
- For complex tasks, add `design.md` for technical design and `implement.md` for execution planning before `task.py start`.

# review-apply 成功文案釐清：明示已寫回 chapters

## Goal

AC8 真書實證（apply-20261026-015949-103493）：主上把成功輸出尾段
「导出物仍是旧文本：重跑 assemble 重建 epub/txt 等产物才会反映本次修改」誤讀為
chapters 未更新（實際 5 段已寫進 chapters/ch2.json、ch16.json 的 target——逐項
實證 True）。修正成功訊息文案，消除歧義。

## Requirements

- R1：成功訊息第一行明示**已寫回**：`已写回 chapters/：ch2、ch16 共 5 段`。
- R2：明示快照定位：`applies/<id>/ 仅回滚快照，非数据主源`。
- R3：assemble 提示與「写回 chapters」訊息分離，明示其對象是 output/ 產物
  （epub/txt…），不得緊接套用統計後混淆閱讀。
- R4：零行為變更——契約、落盤、事件、退出碼不動；純 CLI print 文案 + 對應測試
  斷言更新。

## Acceptance Criteria

- [ ] AC1：成功輸出含「写回 chapters/」與章號列表（單/多章、章序 ASC）。
- [ ] AC2：apply 目錄訊息附「回滚快照」定位注記。
- [ ] AC3：assemble 提示句不含會被誤讀為「chapters 仍未更新」的歧義詞。
- [ ] AC4：既有測試斷言同步改（關鍵子串），全量不回歸。

## Out of Scope

- 任何落盤行為/CLI 參數/結果契約變更。
## Notes

- 輕量 task：PRD-only，_test_ 斷言同步即可。
