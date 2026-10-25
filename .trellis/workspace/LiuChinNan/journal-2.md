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
