# Implement：執行清單

## 順序

1. **store.py 資料模型 + 遷移**
   - [ ] `GlossaryTerm` 加 `type_primary: str = ""`、`type_secondary: str = ""`（`type` 之後）。
   - [ ] `from_row` 還原兩欄，用 `"col" in row.keys()` guard。
   - [ ] `_add_column_if_missing()` 加兩欄；upsert INSERT/UPDATE 涵蓋兩欄。
   - [ ] 不設長度上限（LLM 輸出保護）。
2. **解析端**
   - [ ] `extractor.py:207` 建構點：`type_primary=_text(d.get("type_primary")) or type_raw`、`type_secondary=_text(d.get("type_secondary"))`。
   - [ ] `analyzer.py:522,544` 同款；檢查 `_TERM_FIELDS` 用途決定是否納入新欄（`_TERM_IDENTITY_FIELDS` 不動）。
3. **建構點透傳**
   - [ ] `orchestrator.py:2306,2343`、`cli.py:2857`、`refiner.py:86`：保留既有值 / 空讓位有值。
4. **Prompt**
   - [ ] `prompts.py:478`：terms 條目 `type` 指令整併（指向 type_primary 為準）；`note":""` 補術語語義契約（禁劇情敘事/重複拼接）。
   - [ ] `VOTE_MERGE_TERM_SYSTEM`：note 同契約。
5. **測試**
   - [ ] parse 回退（有/無 type_primary 兩形態）、from_row 缺列 guard、upsert 往返、合併建構點不洗值。

## 驗證命令

```bash
uv run ruff check .
uv run pytest
# prompt 渲染抽檢
uv run python -c "from trans_novel.agents import prompts as p; s=p.render('glossary_extractor_system', src='ja'); print('type_primary' in s, '语义解释' in s)"
```

## Review gates

- Gate 1（步驟 1-3 後）：`uv run pytest tests/test_glossary.py` 綠。
- Gate 2（全完成後）：trellis-check 全範圍審查 + 實測一章抽取。

## Rollback

- revert commit；db 多出的空欄無害（from_row 有 guard）。
