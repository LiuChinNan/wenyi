# 01 — 元文本章判定（`_is_meta_chapter`）

**What to build:** 单一 SSOT helper `Orchestrator._is_meta_chapter(ch) -> bool`：源文 <1000 字符 → meta；兜底首 3 段命中出版字段（著者/発行/Cover Illustration/電子版発行）→ meta；**禁止 `^【` 作签名**（叙事章首段全为 `【…】`）。所有消费者只读此结果。

**Blocked by:** None — can start immediately.

**Status:** done (test 绿：test_style_vote.TestMetaChapter)

- [x] `^【` 不误杀叙事章
- [x] 短章（<1000）判 meta；长叙事章保留
