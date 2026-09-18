# understand重跑speaker全null修復

## Goal

`understand` 重跑後指定書目 dialog speaker 恢復有效歸屬。以 `state/<book>/` JSON 為唯一 SSOT，不讀源 epub。

## Requirements

- 範圍限定：`state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All/*.json` only，最新即準。
- 鏈路：`cli understand` → `UnderstandingService.build(run_dialog)` → `_prefill_dialog` → `DialogAttributor.attribute_chapter`。只查此鏈，不擴散。
- 方法：第一性原則（回到候選段/角色表/LLM回包三事實）+ 對抗審查（每假設給證偽指令）+ `geju` 開框、`goudi` 落地、`implement` 修、`code-review` 驗；`.opencode/skills/*` 按需。
- 空想 error 不參與決策：每個根因候選須附實測命令 + 輸出或真實語料 file:line。
- 最小修改：不改形狀口徑（09-06 方案 A：non_dialog 清 key；非候選段不寫 key；confirmed/mixed 跳過）。

## Acceptance Criteria

- [ ] 實測給出候選段數/角色表數/LLM回包分布，定位唯一根因（file:line + 復現指令）。
- [ ] 修後重跑指定書：有對話章出現 `speaker非null + status=auto`，或證偽（真零候選/真空角色表）並給計數證據。
- [ ] 冪等：confirmed/mixed 不降級；非候選段無 speaker key；non_dialog 清 key。
- [ ] `uv run ruff check .` 全綠；相關 `pytest` 全綠。
- [ ] 無無關重構、無 prompt 新增單測檔（既有迴歸守衛即可）。

## Notes

- 實測基線：chapters 全段 6541，有 speaker 3035 皆 `None/unresolved`，無 speaker 3506；ch0 3 段零 speaker key。候選判定、角色表、LLM失敗三者必有一為主因。
