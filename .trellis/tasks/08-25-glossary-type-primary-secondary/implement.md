# Implement：執行清單

前置：`uv sync`；所有指令在 repo root 執行。

## 順序

1. **[ ] store.py：常數 + schema + 閘門**
   - `_PRIMARY_TYPES`（16 值 frozenset）
   - `_add_col_if_missing` 加 `type_primary` / `type_secondary`
   - 寫入路徑套 design.md 閘門邏輯（僅驗 primary；降級進 note，不丟資料；
     secondary 自由文字不驗證）
   - 讀取 fallback：`type_primary or TYPE_TERM`
   - 驗證：`uv run pytest tests/ -k glossary`

2. **[ ] extractor.py：dedup 簽名改 type_primary**（:110-126 三處 + :177 解析新欄位）
   - 驗證：`uv run pytest tests/ -k extract`

3. **[ ] analyzer.py + refiner.py**
   - `:38` `_TERM_FIELDS` 加 type_primary/type_secondary（修掉丟棄 LLM 輸出的現狀 bug）
   - `:58` 投票 identity 換 type_primary；`:499,521` seed 對應新枚舉
   - refiner.apply() 插入帶新欄位

4. **[ ] prompts.py：三處統一**
   - `:697`、`:781` 改 primary/secondary 格式，附 primary 完整枚舉與
     secondary snake_case 建議範例（非強制清單）
   - `:477` 核對鍵名一致性（type_note vs type_secondary 決策：統一為 `type_secondary`，
     因「note」語義易與自由備註混淆）
   - json_schema 路徑加 primary enum
   - `render_glossary`(:1035) 顯示改 type_primary

5. **[ ] store.py 收尾**：`_SOURCE_ONLY_TYPES` 改新枚舉等價集
   （称谓/敬称→TITLE、口癖/固定表达→PHRASE）；set_term_field 白名單加新欄；
   snapshot 匯出排序改

6. **[ ] cli.py**：`:2373,2574` 顯示、`:2441` set --field help 加新欄

7. **[ ] 遷移腳本**（dry-run 預設、備份 db、⚠9 值複核報告）
   - 對照書實跑 dry-run → 人工確認映射報告 → 實寫
   - 驗證：PRD V1–V4 SQL 條件全綠

8. **[ ] 測試補齊**：閘門降級案例、遷移映射抽樣案例、dedup 不再因拼寫分裂；
   更新受影響測試檔：test_glossary / test_glossary_agents / test_review_agent /
   test_evidence_merge / test_style_vote(:392) / test_canonical_vote /
   test_orchestrator / test_chapter_bible_reconcile / fake_llm.py

## 全域驗收

```bash
uv run ruff check .
uv run pytest tests/
# V1-V3:
sqlite3 <book>/glossary.db "select count(*) from glossary where type_primary is null;"
sqlite3 <book>/glossary.db "select count(distinct type_primary) from glossary;"
```

## 回滾點

- 步驟 1-3 後可獨立回滾（git revert；未動 db）
- 步驟 4 前 db 自動備份；回滾 = 還原備份檔

## 審查閘門

- ⚠9 值映射需主上複核（research/type-migration-mapping.md 標記列）
- secondary 為自由文字（主上已裁定），無詞表凍結步驟
