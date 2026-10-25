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
