# 07 — 真实书集成冒烟

**What to build:** 对真实书 `全人類が全裸で…All` 跑预扫路径，验证：每叙事章 chapter_analysis 含 6 键 + style_note；元文本章（ch0/1/7/8/9/20）无 chapter_analysis 且暂存无其证据；analysis.json 6 键由投票产出、style_guide 非空、style_conflicts 固定 schema；glossary 谓词验收；digest 稳定重跑逐位元不变；记录 usage.json Analyzer/strong/cheap token delta。

**Blocked by:** 04, 05, 06

**Status:** ready-for-agent

- [ ] 集成测试/冒烟脚本覆盖上述验收
- [ ] 真实书重跑通过全部谓词验收
- [ ] usage.json delta 记录
