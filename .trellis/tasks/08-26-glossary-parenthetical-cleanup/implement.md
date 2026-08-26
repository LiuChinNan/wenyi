# Implement — Glossary 括號污染源清洗

## 步驟（順序）

1. **store.py**：新增 `split_parenthetical_source` 於 `source_matches_text` 之後。
   - import `re`（檔頭已 import？若無則加）。
   - 正則 `PAREN_SPLIT = re.compile(r"^\s*(.+?)\s*[（(]\s*(.+?)\s*[)）]\s*$")`。
   - 函式：`m = PAREN_SPLIT.match(source.strip())`；無 → None；inner/outer 空 → None；
     `if not source_matches_text(inner, source_text): return None`；`return (inner, outer)`。

2. **extractor.py** `extract()`：在 `source = _text(d.get("source"))` 與 `target = _text(d.get("target"))` 之後插入：
   ```python
   _split = split_parenthetical_source(source, source_text)
   if _split is not None:
       source, _outer = _split
       if not target:
           target = _outer
   ```
   並於檔頭 import `split_parenthetical_source`。

3. **cli.py** `_run_glossary_review`：
   - 簽名加 `source_text: str | None = None`。
   - apply 迴圈中，對 `rec["verdict"] == "keep"` 且 `split_parenthetical_source(t.source, source_text)` 返回 `(inner, outer)` 者：
     - `old = store.get_term(t.source)`；若 `old is None` 跳過。
     - 重建 term（帶入 old 欄位，source=inner，target=old.target or outer，status="ok"）。
     - `if store.get_term(inner) is not None: store.delete_term(t.source)`
       `else: store.delete_term(t.source); store.upsert_term(new_term)`。
     - `split += 1`；`rec["source"] = inner`；`rec["split_from"] = t.source`。
   - summary 回傳加 `"split": split`；report summary 加 `"split": split`。

4. **cli.py** `glossary_review`：呼叫前組 `source_text`：
   ```python
   source_text = "\n".join(getattr(ch, "source", "") for ch in store.load_chapters())
   ```
   傳 `source_text=source_text` 給 `_run_glossary_review`。
   輸出行：`if summary.get("split"): line += f"，已拆分 {summary['split']}"`。

## 驗證指令

- `uv run ruff check trans_novel/glossary/store.py trans_novel/glossary/extractor.py trans_novel/cli.py`
- `uv run pytest tests/ -k "glossary or extractor or reviewer" -q`
- 手測（選用）：對既有含 `xxx(yyy)` 的 glossary 跑 `glossary-review --apply` 觀察拆分報告。

## 測試新增

- `tests/test_glossary_agents.py`（或 test_glossary.py）：
  - `test_split_parenthetical_source`：命中/未命中/無括號/空群組/全形括號。
  - `test_extractor_splits_parenthetical_source`：fake client 回 `xxx(yyy)`+空 target+source_text 含 `xxx` → 入庫 `source=xxx,target=yyy`；inner 未命中 → 丟棄。
  - `test_review_split_parenthetical_apply`：GlossaryStore 種 `xxx(yyy)`；fake reviewer 回 keep；`_run_glossary_review(apply=True, source_text=含xxx)` → 庫中 `xxx`、舊條目消失、`split=1`；dry-run 不改庫但 record 標 `split_from`。
