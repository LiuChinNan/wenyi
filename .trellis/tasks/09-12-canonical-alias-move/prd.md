# nlp-fix fix --alias-to 允許搬移已佔用 alias（僅鎖未註冊 master）

## Goal
修復 bug：`nlp-fix fix X --alias-to Y` 在 X 已被別的 master 佔為 alias 時誤報「衝突」、阻擋合法搬移。
讓 `--alias-to` 與 `canonical edit` 語意一致：target 已存在則搬移，target 未註冊才報錯。

## Requirements
- `build_canonical_update` 移除「source 已是別 master 的 alias → 衝突 Exit 2」的閘（review_loop.py 313-324 整塊）。
- 保留：控字元閘 (255-259)、未註冊 master 閘 (264-279, require_registered=True)、reassignment 迴圈 (326-333，負責搬移)、H1 move (335-342)。
- `error_on_conflict` 參數保留（仍管控字元閘）。
- `--alias-to Y`：Y 未註冊 → 報錯提示 `nlp-fix fix Y --canonical`（既有行為）；Y 已註冊 → 搬移（不再報錯）。

## Acceptance Criteria
- [ ] `nlp-fix fix X --alias-to Y`（X 是 Z 的 alias，Y 已註冊，經 set_canonical_mapping 預設 error_on_conflict=True）→ 不 raise；Z.aliases 不再含 X、Y.aliases 含 X。
- [ ] 同簇 + 跨簇各一測試通過（test_alias_to_moves_when_source_claimed_by_other_master）。
- [ ] 既有測試全過：test_strict_mode_still_blocks（未註冊仍 raise）、rotation/H1/跨簇合法不受影響。
- [ ] ruff 通過。
- [ ] glossary-guidelines.md 衝突矩陣更新：`--alias-to` 允許搬移（等同 canonical edit）；僅 target 未註冊才 Exit 2。

## Notes
- 這是前一個 task（09-11-nlp-fix-canonical-flag）實作引入的 bug，非新功能。
- 不刪 `canonical edit`、不改 require_registered、不動 glossary.db merge/keep。
