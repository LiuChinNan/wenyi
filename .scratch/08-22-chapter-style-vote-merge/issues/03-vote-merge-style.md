# 03 — 书级风格 MAJOR VOTING 合并（`vote_merge_style`）

**What to build:** `Analyzer.vote_merge_style(chapter_values, sampling, book_brief) -> dict`：1 次 strong 调用，逐 key 归并同义描述计多数 → 抽样 tie-break → LLM 裁决 + conflict；同调用合成 `style_guide`（string 3-6 条）；输出 6 键 + `style_conflicts`（固定 schema 列表）。无证据/失败 → 回退抽样 6 键 + 空 style_guide（零中断）。

**Blocked by:** 02

**Status:** done (test 绿：test_style_vote.TestVoteMergeStyle)

- [x] 成功路径解析 6 键 + style_guide + conflicts
- [x] 失败回退抽样 + 空 style_guide
- [x] 无证据 → 零 LLM 直接回抽样
