# Journal - LiuChinNan (Part 2)

> Continuation from `journal-1.md` (archived at ~2000 lines)
> Started: 2026-10-25

---

## 2026-10-26 review-apply 命令（10-25-review-apply-command）

- 起因：真書實測兩次 review `content_digests` 全同、105 個 issue 位置重報——shadow delta
  無落盤 consumer。geju/goudi 定案：獨立 mutation 命令為唯一入口（不 embed review、不
  內嵌 translate、不做 pending_fixes 雙源）。
- 主上裁示：交互選號仿 `nlp fix` + `-N` 剔除語法；`parse_selection` 擴 4-tuple。
- 落地：review_apply.py（service + ApplyRunStore）、runstore 公開 `review_content_digest`、
  cli review-apply 命令、tests/test_review_apply.py（23 tests）。trellis-check 抓 2 缺陷：
  ①章狀態閘在寫入迴圈內 → 半套用（改鎖內前置全驗 + 回歸測試）；②error code 手拼繞過
  `error_record` whitelist（改 SSOT）。
- 真書演練：131 段落盤（28 章，只改 target）→ 二次套用被新鮮度閘零寫入拒絕 → assemble
  重渲 → 重審 ch2 初 6 項剩 2 項，原 seg12 不再報。真正的 propose→adopt→apply 閉環通了。
- 後續候選（未排）：selection folding 三處重複 → `resolve_selection(raw, total)` helper；
  `content_digests.subject` 語義分叉（apply=本次落盤章集合 vs review=被審範圍）需文件化；
  `unresolved_issue_count` 未隨 `--chapter` 過濾。

## 2026-10-26（續）review-apply 來源可選/合并 + 行顯示（10-26-review-apply-selection-display）

- 主上兩連裁示：來源不可「NO last review result only」→ viable 菜單多選合併；
  行顯示四要素（原文/舊譯/新譯/理由）。
- 落地：review_apply.py +454（_list_candidates/_merge_results/select_reviews 回呼/
  cancelled outcome）、cli 雙層交互 + R6 顯示、tests 23→42。
- check lane 掃到實證缺口：rows 理由行空——`changes[].issue_keys` 引用任意輪次
  issue，result.json `issues[]` 只留尾輪存活項（ch2 seg83 實證 key 在
  `rounds/002/final_issues.json`）。修：pool = result.json issues ∪
  rounds/*/final_issues.json（同鍵 result 權威覆蓋、輪次 IO 只對被選源）。
- AC8 真書：雙源合併 5 行（ch2×3 + ch16×2）、排除清單四類原因、衝突率 0%；
  全量 2136 passed / ruff 綠。
- check 遺留觀察（未修，記錄）：cancelled summary 缺 `unresolved_issue_count`
  形狀不對稱；`unresolved_issue_count` 多源重報會重複計數；head type×N 依 ≤3
  reasons 統計可能低估。


## Session 85: review-apply 閉環：影子建議落盤 + 來源可選/合併 + 行顯示四要素
<!-- trellis-session: v=2 fp=9f100309cf4c0f51 -->

**Date**: 2026-10-26
**Task**: review-apply 閉環：影子建議落盤 + 來源可選/合併 + 行顯示四要素
**Branch**: `my-v0.5.1`

### Summary

兩連 task（10-25-review-apply-command → e9aacff；10-26-review-apply-selection-display → cbc63be）：新增 review-apply 命令把 Review 影子修改建議落進正式章（三道閘：completed-only 來源 / review_content_digest 新鮮度 fail-closed / 鎖內 STATUS_DONE 前置全驗；before/after 快照；零 LLM）；再依主上裁示砍「默認最新」——viable review 菜單可單選/合併（newer-win + ctx 互檢整批拒 + r 取消零目錄），選號行升級原文/舊譯/新譯/理由四要素（理由池 = result.json issues ∪ rounds final_issues，實證修复 rows 理由空）。parse_selection 擴 4-tuple + -N 剔除。真書演練：131 段落盤 + 重審 ch2 6→2 項 seg12 不再重報；雙源合併 5 行衝突率 0%。全量 2136 passed；spec §Scenario review-apply 全契約入庫。

### Git Commits

| Hash | Message |
|------|---------|
| `e9aacff` | feat(cli): 新增 review-apply 命令——Review 影子修改建议唯一落盘入口（含选号语法扩充） |
| `cbc63be` | feat(review-apply): 来源 selectable/合并——viable 审显菜单砍「默认最新」，行显示四要素 |

### Status

[OK] **Completed**

## 2026-10-26（三）review-apply 成功文案釐清（10-26-review-apply-success-copy）

- AC8 實證：主上把成功輸出「导出物仍是旧文本…重跑 assemble」誤讀為 chapters
  未寫回（實際 5 段已寫進 ch2/ch16 target 逐項驗證 True）。文案問題非行為問題。
- 修：成功首行明示 `已写回 chapters/（ch2、ch16）共 5 段`；快照注記
  `回滚快照，非数据主源`；assemble 提示明示對象為 output/ 產物。四支 CLI
  測試斷言同步（fake service 補 applied[] 行）。42 passed、全量 2136 passed。
- 佐證：套用後零 viable → fail-loud 列排除原因正確；wait ch2 重審完成即新源。
