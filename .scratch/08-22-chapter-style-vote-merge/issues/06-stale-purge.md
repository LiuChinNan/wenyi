# 06 — 存量 purge（元文本证据，四层）

**What to build:** 重跑时清除元文本章污染证据（非只 staging）：① 清 meta 章 chapter_analysis ② 从 character.json/term.json 移除该章证据 ③ 从 analysis.json terms/sampling_terms 移除**仅元文本证据**的条目 ④ glossary.db 删除「source 不在任一叙事章源文且不在叙事证据」的自动条目。**删除清单先展示确认**（AGENTS.md 硬门）。谓词验收：`全裸` 保留（叙事命中）；フランス書院/千代田区/電子版/鵠/全人類/ハーレム乱交三昧/睦月堂 消失。

**Blocked by:** 01, 02

**Status:** ready-for-agent

- [ ] 四层 purge 实现
- [ ] 删除清单展示确认后执行
- [ ] 谓词验收：全裸保留、纯元文本术语消失
