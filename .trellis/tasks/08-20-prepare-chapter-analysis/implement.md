# Implement — prepare 逐章分析三階段證據管線

## 執行順序

1. **prompts**:`trans_novel/agents/prompts.py` 新增 `analyzer_chapter_system` / `analyzer_chapter_user`(中文,JSON 輸出約束,shape 對齊書級)
2. **analyzer**:`trans_novel/agents/analyzer.py` 新增 `Analyzer.analyze_chapter(source_text, book_brief) -> dict`(cheap tier,失敗回退 `{}`);`seed_glossary` 支援 `first_chapter` 真實值(entry 帶 `first_chapter` 欄位,預設 0 向後相容)
3. **orchestrator**:`trans_novel/pipeline/orchestrator.py`
   - `_build_understanding` 擴展:todo 判定 `not ch.meta.get("chapter_analysis")`;每章並行 submit `analyze_chapter`;落盤 `meta["chapter_analysis"]`
   - 新增靜態方法 `_merge_chapter_evidence(loaded, chapters) -> dict`(純 Python 合併 characters/terms 去重 + style_deltas 聚合)
   - Phase 3:覆寫 `analysis["characters"/"terms"]`、寫 `analysis["style_deltas"]`、`save_analysis`、glossary 重 seed
   - 事件:`book_understanding_chapter_analysis_saved` / `book_scope_aggregated`
4. **測試**:`tests/` 新增或擴展單元測試(merge 去重/first_chapter/空證據不崩;analyze_chapter 回退)

## 驗證指令

```bash
uv run ruff check trans_novel tests
uv run pytest tests/ -x -q
```

## Review gates

- 設計契約對齊:cheap tier 逐章、strong 僅抽樣、失敗回退、老書相容、純 Python 彙總
- 續跑冪等:todo 判定 + 彙總自愈

## Rollback

- 全部變更為新增方法/欄位,不破壞既有呼叫;回滾 = revert 本任務 diff
- 老書不觸發新邏輯(無 chapter_analysis 自動補跑,不崩)