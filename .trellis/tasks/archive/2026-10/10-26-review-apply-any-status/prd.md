# review-apply source gate: any review status can apply

## Goal

Source gate must be status-agnostic: viability = changes non-empty only (running/failed inclusive). Remove status exclusion from _list_candidates and _require_completed from --review-id path; annotate empty-changes exclusion with the real status so users see '未跑完' vs '跑完但零建議'; mark non-completed sources in the menu; update messages/docstring/spec/tests.

## Requirements

- TBD

## Acceptance Criteria

- [ ] TBD

## Notes

- Keep `prd.md` focused on requirements, constraints, and acceptance criteria.
- Lightweight tasks can remain PRD-only.
- For complex tasks, add `design.md` for technical design and `implement.md` for execution planning before `task.py start`.
# review-apply 來源閘：任何 status 都可套用

## Goal

主上指令：「I want all status can apply」。現行 `_list_candidates` 與
`--review-id` 都硬性要求 `status=completed`，菜單把它印成
「状态 running（仅 completed 可套用）」——狀態不該是套用許可的判準；能否
套用的唯一判準是「這筆記錄有沒有可套的 changes」，以及逐段 `base_target`/
快照鏈核對（既有契約）。

## 前置證據（實測，2026-10-26）

真書 10 筆 review：4 筆未完成/零建議者 `changes` 皆 0——
- `review-20261026-083711-342235` running, termination=not_started, 10 chunks, 0 changes
- `review-20261025-162652-899670` running, termination=not_started, 3 chunks, 0 changes
- `review-20261025-155503-220690` failed (502 structured_output_failed), 0 changes
- `review-20261026-012513-681949` completed, 0 changes

`ReviewRunStore` 只在 finish 時把 `changes` 寫進 `result.json`，故未完成的
review 必然 0 changes。**結論：拔狀態閘不會讓這 4 筆變成可套用**；它們會落到
「沒有修改建議」並附真實狀態（見 R2），不再誤導成「狀態不合格」。此 PRD 的
價值是契約簡化 + 未來若中斷記錄能帶部分 changes 時可直接套用。

## Requirements

- R1（viability）：`changes` 非空即 viable，**status 不參與判定**
  （running/failed 一律可列、可選、可 `--all` 合併）。
- R2（剔除理由）：剔除只剩「沒有修改建議」一種，並標真實狀態：
  - completed → `没有修改建议（changes 为空）`
  - 非 completed → `没有修改建议（状态 <status>，未跑完即中止）`
- R3（菜單標記）：非 completed 的來源行必須可見標記（例：`[状态 running]`
  或 tail `（未完成）`），讓主上知道內容可能不完整——僅提示，不阻擋。
- R4（`--review-id`）：`_require_completed` 移除；直通路徑接受任何 status。
  該章無 changes 仍走既有「没有可套用的修改建议」錯誤（不新增狀態錯）。
- R5（文案）：`_no_source_message` 去掉「仅 completed 且含修改建议的可用」；
  模組 docstring / CLI docstring / spec 同步（舊條款標 SUPERSEDED，不刪）。
- R6（不動）：逐段三態閘、`_SnapshotChain`、STATUS_DONE 前置閘、座標 SSOT、
  `applied[]`/`usage.json`/事件契約、選號 4-tuple 全維持。

## Acceptance Criteria

- [ ] AC1：fixture（status=running 且 changes 非空）→ 列入 viable、可選、可套用寫回。
- [ ] AC2：fixture（status=failed 且 changes 非空）→ `--review-id` 直通可套用。
- [ ] AC3：running/failed 但 changes 空 → 剔除理由含真實狀態（不得再出現
      「仅 completed 可套用」字樣，全檔 grep 為 0）。
- [ ] AC4：CLI 來源菜單對非 completed 來源顯示未完成標記（running/failed 各一測）。
- [ ] AC5：真書 `review-apply` 菜單：那 4 筆理由改為「没有修改建议（状态 …）／（changes 为空）」，
      `--review-id review-20261026-083711-342235 --chapter N` 的錯誤不再是狀態錯。
- [ ] AC6：全量 `uv run pytest tests/ -q` 只餘既有 `test_glimmer_zhtw_smoke` 環境失敗；ruff 綠。

## Out of Scope

- 從 `chunks/*.json` 的殘存 issues 回推 changes（salvage）——另案，需主上裁示。
- 狀態為 running 的記錄若與正在跑的 review 同時寫入的競態（review 不動 chapters，
  且寫入為原子；apply 鎖已存在）。
