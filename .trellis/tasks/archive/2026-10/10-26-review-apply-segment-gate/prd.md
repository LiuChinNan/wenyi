# review-apply 新鮮度閘改逐段 diff：殺全書 digest 凍結

## 背景（真書實證）

- apply-20261026-082108-199324 演練（review-20261026-020952-640158，全書 review
  47 問題/139 建議）：主上採**逐章人工 apply** 工作流——apply ch2 的 1 段後，
  想在同 review 繼續 apply ch3 → **整批凍結**：全書 ctx digest 已變，所有
  review 全數被剔除（「正文自审校后已变更」），ch3-ch47 未動章的建議全不可用。
- 主上裁示：「The review apply target should be segment based diff, not whole
  book」——套用許可應逐段判定，與套用粒度對齊。

## 根因

現行 viable 閘 = `review_content_digest(全書) == result.content_digests.context`
（task 10-26-...selection-display 定案）。閘粒度（全書）≫ 套用粒度（單段）：
任一段套用即汙染全書 digest。

## Goal

套用判定改為**逐段 diff**；套 N 段只凍結那 N 段（過期/冪等），其餘段與其他章的
建議**不受影響**。逐章 apply 工作流可用。

## Requirements

- **R1（管線側）**：`_review_net_changes` 每筆 changes 增
  `'base_target': baseline.get(location)`（評審當時 target 舊值；baseline 已算好，
  純寫出）。不動其餘 review 邏輯。
- **R2（apply 側閘改造）**：殺「全書 digest 相符」作為 viability 條件。viable
  ⇔ completed ∧ changes 非空（與 ctx digest 無關）。
- **R3（逐段判定）**：合併後每 row 三態：
  1. `current == base_target` → 可套用（正常列行）；
  2. `current == suggested_target` → 冪等跳過 `skipped_idempotent`；
  3. 其他（正文已被人工改過）→ **靜默跳過 + 計數 `stale_skipped`**（主上裁示，
     不列行不阻擋；summary 記錄數字）。
  舊 review（無 base_target 欄）→ 每段視作 case 3 過期（明示 reason：
  「無 base_target（舊格式記錄，無法逐段核）」→ 走 R3-3 靜默跳過計數）。
- **R4（--all/選後為空語義）**：合併+逐段篩後 rows 為空 → 現行 ValueError
  不建目錄（含 zero viable），message 列 stale/idempotent 計數。
- **R5（menu 顯示）**：來源菜單不再顯示「digest 不符」剔除理由；改顯示 completed
  全列（status=running/failed/changes 空剔除理由保留）。菜單行加
  「建議 M 項」（既有）——不新增估算 IO。
- **R6（result.json）**：summary 增 `stale_skipped`；`content_digests` 欄續寫
  （統計參考），**不再用於拒絕判定**；`applied[]` 其餘契約不變。
- **R7（chapter 過濾時序不變**：`--chapter` 仍在合併後過濾；篩後為空 →
  既有「审校范围不含第 N 章」語義若源全不覆蓋該章保留，新狀況（覆蓋但全冪等/
  全 stale）→ ValueError + 計數說明。

## Acceptance Criteria

- [ ] AC1（凍結殺除）：fixture——review A 覆蓋 ch2+ch3，apply ch2 的 1 段後，
  再跑 apply --> ch3 的 rows 仍可用（逐段 base 相符）。
- [ ] AC2：`current==base` 正常套；`==suggested` 冪等；人工已改段 →
  `stale_skipped` 計數、不列行、零寫入。
- [ ] AC3：舊格式記錄（無 base_target）→ 全部 stale_skipped 計數，
  fail-loud 訊息含原因，不炸不半套。
- [ ] AC4：管線 changes 增 `base_target`；既有 review 測試 + review-apply
  42 測試全綠不回歸（允許斷言同步）。
- [ ] AC5：真書演練——重審 ch3（或任一新章）→ apply ch3 幾段 → 同 review
  其他章建議仍可用（凍結殺除實證）。

## Out of Scope

- `qa` 命令、consistency_qa 重入閘（不同閘，不動）。
- review/qa 其餘邏輯（僅 R1 一行寫出）。
- 「未觸及未解 issues」統計語義。

## Notes

- 複雜 task：prd+design+implement 三件套後 start。
- 停止規則：實作後 fixture 全綠 + 真書 AC5 演練過即收；不做網面/自動套用。
