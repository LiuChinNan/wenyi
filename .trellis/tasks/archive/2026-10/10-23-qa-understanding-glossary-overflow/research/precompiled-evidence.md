# 预置证据档案（来自前任务，起跑免重查）

- 来源：archive/2026-10/10-23-title-batch-glossary-overflow/research/
  （r2-injection-sites.md、r2-similar-injection-risk.md——注入点代码级证据、实测量级、GO 结论）
- spec 契约：.trellis/spec/backend/prompts-conventions.md §21（标题批注入与请求预算）
- 实测基线（state/那些年_属于我的校园女神_改写/glossary.db）：
  - terms_active() = 4018 条（ok 3784 + conflict 234，无 retired）
  - render 全表 = 408,035 字符；est 272,024 token（÷1.5）
  - 输入预算 = max_model_len 180,000（vLLM /v1/models 实测）− reserve 100,000 = 80,000
  - title 批修复后对照：136 条命中子集 = 15,405 字符（≈3.8%）
- 站点 A 触发链：orchestrator.py:219/430 → ReviewService.run_consistency_qa
  （review_workflow.py:693）→ ConsistencyChecker.check（consistency.py:49 全表 +
  _chapter_digests 600 字/章）
- 站点 B 触发链：understanding.py:_translate_titles（831-1140）；测试入口
  tests/test_assemble.py:1166、tests/test_orchestrator.py:2181
