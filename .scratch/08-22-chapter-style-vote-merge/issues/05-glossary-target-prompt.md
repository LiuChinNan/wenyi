# 05 — glossary 术语 target 场景注入（prompt 增强）

**What to build:** 不修改 `GlossaryExtractor`（翻译后运行，只能记录不能决定 target）。在 `vote_merge_term` prompt 与 ANALYZER prompt 加一句「target 须贴合全书语域/称呼习惯（如校园小说称呼用 同学/学长 而非 小姐/女士）」——零额外调用。验证 extractor prompt 未变、target 字面校验不变。

**Blocked by:** 03（投票升级使 book_brief 更强）

**Status:** ready-for-agent

- [ ] vote_merge_term prompt 含场景化 target 指引
- [ ] ANALYZER prompt 含场景化 target 指引
- [ ] extractor prompt 与 target 校验不变
