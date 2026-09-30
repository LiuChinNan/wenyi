# Web UI 與 CLI 方向值指派

## Goal

人類經 Web UI／CLI 指派四方向值；顯示中文，存英文 snake。

## Blocked by

09-30-gender-manual-gate（寫入閘先接受四值，本 task 才能端到端驗收）。

## Requirements

- CLI：`glossary set --gender` 說明更新四方向值；非法值維持 Exit 2。
- 前端：gender 下拉加四選項（顯示 `男→男` 等中文，值送 snake）；沿用既有 `gender-map` 機制，不動視覺設計。
- 純機械變更，不改版面／層級／動效。

## Acceptance Criteria

- [ ] UI 選方向值送出後 DB 讀回一致
- [ ] CLI 可寫四方向值，非法值 Exit 2
- [ ] 既有男／女／未知流程不變
