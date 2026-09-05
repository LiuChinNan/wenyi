# 01: POC 證實/證偽 T1（JA_PRAGMATIC 死定義）

**What to build:** 一次唯讀驗證：拿 TRUE translator send（`llm_prompts.jsonl` / merged 049-050 同源 call）證明 system prompt 含 PUNCT/PRAGMATIC 指紋、無 JA 專屬指紋，且 `render()` 源把該佔位強制空字串。T1 當場成立或推翻。

**Blocked by:** None (can start immediately).

**Status:** ready-for-agent

- [ ] POC 腳本跑過，輸出 PASS/FAIL + 指紋行錨點
- [ ] 结论寫回 `research/prompt-trim-patch-draft.md` T1 行（KNOWN 維持或改 GUESS/推翻）
