# Implement — nlp-fix export 默认仅已审 + import 幂等修复

## 顺序
1. `export.py` — `export_candidates` 加 `reviewed_only` 参数 + 过滤逻辑
2. `cli.py` — `nlp_fix_export` 加 `--all` 选项
3. `fix_io.py` — `import_pack` 普通行幂等
4. 测试 — `tests/test_nlp_fix_io.py` 加确定性单测
5. 校验 — ruff + pytest

## 1. export.py:237 `export_candidates`
- 签名加 `reviewed_only: bool = False`（置于 `filename` 后，keyword-only）。
- db 条目循环（export.py:278-281）改为：`reviewed_only` 模式下跳过 `status == "retired"`：
  ```python
  for c in db_candidates:
      if reviewed_only and (c.get("status") or "") == "retired":
          continue
      key = _normalize_key(c["term"])
      if key not in seen:
          seen[key] = c
  ```
- 在合并阶段（export.py:283-306）的 analysis 循环内：
  ```python
  for c in analysis_candidates:
      key = _normalize_key(c["term"])
      if key in seen:
          base = seen[key]
          # 补全空栏（不变）
          ...
      else:
          if reviewed_only and not (c.get("target") or c.get("status") or c.get("keep", 0) == 1):
              continue  # 纯未审 analysis 原始抽取，丢弃
          seen[key] = c
  ```
- no_db 段（export.py:356-427）不变（始终追加）。

## 2. cli.py:2374 `nlp_fix_export`
- 加参数 `all_terms: bool = typer.Option(False, "--all", help="导出全量（含未审 analysis 原始抽取）；默认仅已审")`。
- 调用改为 `export_candidates(..., filename="nlp_fix_pack.csv", reviewed_only=not all_terms)`。
- 更新 docstring：默认仅已审；`--all` 全量 replay 包。

## 3. fix_io.py:223 `import_pack` 普通行
- 在 `validated = gstore.validate_term_claim(gt, writer="manual")` 前：
  ```python
  existing = gstore.get_term(term)
  if existing is not None:
      validated = gt
  else:
      validated = gstore.validate_term_claim(gt, writer="manual")
  ```
- 其余（upsert / set_keep / idx 重套 NER）不变。

## 4. 测试（tests/test_nlp_fix_io.py）
新增 `class TestExportReviewedOnly`：
- `test_reviewed_only_drops_unreviewed_analysis`：seed db 1 term + `character.json` 含 1 未审 term（empty target/status/keep=0）。`export_candidates(..., reviewed_only=True)` → 输出仅 db term；`reviewed_only=False` → 两者都在。
- `test_reviewed_only_keeps_no_db`：seed `no_db_terms` claim。`reviewed_only=True` 仍含该 claim（no_db=1）。
- `test_reviewed_only_excludes_retired`：seed db 含 1 个 `status="retired"` term + 1 个 `status="ok"` term。`reviewed_only=True` → 仅 ok term；`reviewed_only=False` → 两者都在。
- `test_reviewed_only_keeps_analysis_with_signal`：analysis 行带 target。`reviewed_only=True` 仍含（审查信号）。

新增 `class TestImportIdempotentForeignLang` 或并入 `TestImportPackNoDb`/新增：
- seed db 含 `GlossaryTerm(source="NTR", target="", type="FOREIGN_LANG", note="", provenance="auto")`（`upsert_term` 不校验，可直入）。
- `import_pack([normal row for "NTR" (type FOREIGN_LANG, note 无 原語:)], run_dir, store)` → 断言 `(up, ...) == (1, ...)` 且 `skipped == 0`（幂等，不 skip）。
- 对照：新 term（db 无）同款 FOREIGN_LANG 缺 原語: → `skipped == 1`（闸门保留）。

## 5. 校验
```bash
uv run ruff check trans_novel/glossary/export.py trans_novel/cli.py trans_novel/nlp/fix_io.py tests/test_nlp_fix_io.py
uv run pytest tests/test_nlp_fix_io.py -q
```
- 既有 `test_export_no_db_rows` / `TestExportFilenameSplit` 等默认 `reviewed_only=False` 不受影响，须仍绿。
- `glossary export` 回归：`uv run pytest tests/test_glossary_review_loop.py -q`（不传 reviewed_only，行为不变）。

## 回滚点
- 若 `--all` 默认方向需翻转，仅改 cli.py 一处 `reviewed_only=not all_terms` 极性 + 参数语义。
- import 幂等若需更保守（仅对 missing_orig_spelling 放行），改 fix_io.py 为 try/except ValueError 且 existing 命中时放行；当前方案（existing 即跳过整闸）更简。
