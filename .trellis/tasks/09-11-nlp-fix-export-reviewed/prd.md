# PRD — nlp-fix export 默认仅已审 + import 幂等修复

## 背景 / 问题
1. `nlp-fix export` 当前复用 `export_candidates`，导出**全量**（glossary.db 全 status + analysis 三档原始抽取 + no_db 声明），无任何 reviewed 过滤。用户预期它只导出「已审 TERMS」。
2. `nlp-fix import` 回放时，对已在 `glossary.db` 的 term 仍走 `validate_term_claim(writer="manual")`，被 FOREIGN_LANG 硬闸（`store.py:727` `missing_orig_spelling`）拒收 → **导出/导入不幂等**，违反 docstring「reentrant, 冪等」承诺。实测：`upsert 1073、skipped 2`（セミフレアパンツ / NTR，旧数据 type=FOREIGN_LANG 但 note 缺 `原語:`）。

## 需求
### R1 — `nlp-fix export` 默认仅导出已审
- 新增 `--all` 选项（默认 `False`）。
- 默认（`--all` 不传）：仅导出「已审」term。
- `--all`：导出全量（当前行为，等同 `glossary export` 工作清单内容）。

### R2 — 「已审」定义（reviewed_only 过滤规则）
- **包含**：
  - `glossary.db` 中已有条目（SSOT），**但排除 `status == "retired"`**（主上裁示：retired 不属「真正在用的已审 term」）。
  - `no_db` 手动声明（`no_db_terms` 未綁 anchor + NER entry 已綁 anchor，no_db=true）。
- **排除**：
  - `glossary.db` 中 `status == "retired"` 的条目（reviewed_only 模式）。
  - 来自 `character.json`/`term.json`/`canonical.json` 的**纯 analysis 原始抽取**，且其归一 key 不在 db、且无审查信号（target 空 且 status 空 且 keep==0）。
- 注：`--all` 模式（reviewed_only=False）导出 db 全量含 retired（等同 `glossary export` 工作清单）。

### R3 — `glossary export` 行为不变
- `glossary export`（cli.py:2322，生成 `glossary_candidates.csv` 人工审查工作清单）**保持全量**。仅给 `export_candidates` 加 `reviewed_only: bool = False` 参数，`glossary export` 不传（默认 False）。

### R4 — import 幂等（修复 missing_orig_spelling skip）
- `import_pack` 普通行：若 `term.source` 已存在于 `glossary.db`，跳过 `validate_term_claim` 硬闸，直接 upsert（幂等回放）；不存在的新 term 仍走完整校验。
- 效果：已在 SSOT 的旧 FOREIGN_LANG（缺 `原語:`）term re-import 不再被 skip；新 FOREIGN_LANG 缺 `原語:` 仍拒收。

## 验收标准
- A1：`nlp-fix export`（无 `--all`）产出 csv 不含纯 analysis 未审 term、不含 `status=retired` 的 db 条目；含 db 非-retired 条目 + no_db 声明。
- A2：`nlp-fix export --all` 产出 = 当前全量（与 `glossary export` 内容一致，除 filename）。
- A3：`glossary export` 产出不变（回归：既有测试不破）。
- A4：seed db 含 FOREIGN_LANG 缺 `原語:` note 的 term，对该 term 跑 `import_pack` 普通行 → 不再 skipped（upsert 成功）；新 FOREIGN_LANG 缺 `原語:` 仍 skipped。
- A5：确定性逻辑有单测覆盖（export reviewed_only 过滤 + import 幂等）。
- A6：`uv run ruff` + `uv run pytest tests/test_nlp_fix_io.py` 绿。

## 不做
- 不修整用户书中既有的坏数据（セミフレアパンツ / NTR 的 note）；代码层幂等即可，数据清理由用户决定。
- 不改 `glossary export` 语义。
- 不为 prompt 模板新增单测。
