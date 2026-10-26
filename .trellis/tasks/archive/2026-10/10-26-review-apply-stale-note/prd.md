# review-apply tail message split: note for superseded count

## Goal

Addendum to the segment-gate task (no unarchive, open another lightweight task): the count source of the superseded row in the cross-batch overridden segment is given exceptional handling in the tail message when stale rows skip silently. Zero behavior change: stale row evaluation compares against other viable source suggested per (chapter,index) matching current, breaking down into overdue N segments (of which M segments have already been superseded by newer suggestions from review-<id> etc.). Tests synced.

## Requirements

- TBD

## Acceptance Criteria

- [ ] TBD

## Notes

- Keep `prd.md` focused on requirements, constraints, and acceptance criteria.
- Lightweight tasks can remain PRD-only.
- For complex tasks, add `design.md` for technical design and `implement.md` for execution planning before `task.py start`.
# review-apply 尾訊息拆分：被取代計數註記（segment-gate addendum）

## Goal

跨次情境：段已套 S1（較新 review 建議），再從舊 review 套 S2 → stale 靜默跳過，
尾訊息只見「过期 N 段」，看不出該段是被較新建議*取代*而非人為改壞。尾訊息拆分。

## Requirements

- R1（零行為變更）：判定/寫入契約全部不動；僅 summary 層增拆分與 CLI 訊息。
- R2（拆分來源）：標記 stale row 時，比對**其他 viable 候選**同 `(chapter,index)`
  的 `suggested_target == current` → 命中者計 `stale_superseded`（附來源
  review-<id>，最新者）；未命中 → 一般 stale。
- R3（CLI）：stale>0 且 superseded>0 → `过期跳过 N 段（其中 M 段已被较新建议
  取代）`；superseded 全命中不變既有文案（僅增註記）。
- R4（處置候選）：`stale_superseded` 計入既有 stale_skipped 総數，不單獨進
  result.json 新欄（契約面最小）；summary 只在訊息層拆。

## Acceptance Criteria

- [ ] AC1：同批多源已有 `superseded_count`（既有）不受影響；本 task 只覆蓋
  跨次選單情境。
- [ ] AC2：fixture——舊源 stale 行 current == 較新源 suggested → 尾訊息含
  `其中 1 段已被较新建议取代`，總 stale 計數不變、零寫入照舊。
- [ ] AC3：無命中 → 訊息不含取代註記（與現行一致）；CLI 零 stale → 無註記。

## Out of Scope

- 老格式快照鏈、取代版本強套選項（另行裁量）。
## Notes

- 輕量：PRD-only；單 service 訊息組裝處 + CLI 各一小改 + 測試 3 支。
