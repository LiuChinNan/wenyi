# 02 — 逐章风格 schema 扩展（6 绝对键）

**What to build:** `analyze_chapter` 输出 6 绝对风格键（tone/narration/pacing/register/dialogue_style/rhetoric，短值）+ 保留 `style_note`；`normalize_chapter_evidence` 白名单增 6 键；`orchestrator._map_chapter_evidence` 落盘 6 键；幂等标记升级（已有含 6 键的 chapter_analysis → 跳过）。

**Blocked by:** 01

**Status:** done (test 绿：test_style_vote.TestChapterStyleKeys)

- [x] analyze_chapter 返回 6 键
- [x] normalize 保留 6 键 + 控制字符清空
- [x] 幂等标记升级（缺 6 键 → 重分析）
