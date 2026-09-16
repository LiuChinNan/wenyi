# Design — nlp-fix export 默认仅已审 + import 幂等修复

## 边界与契约
- 仅改 `trans_novel/glossary/export.py`（`export_candidates` 加参数）、`trans_novel/cli.py`（`nlp_fix_export` 加 `--all`）、`trans_novel/nlp/fix_io.py`（`import_pack` 普通行幂等）。
- 不动 `glossary export` 工作清单语义；不动 `merge_pack_to_candidates`（跨书）。
- 不改数据模型 / schema。

## 改动 1：`export_candidates` 加 `reviewed_only` 参数（export.py:237）
签名：
```python
def export_candidates(run_dir, glossary_db_path, *, pair="ja->zh-TW",
                      filename="glossary_candidates.csv", reviewed_only=False) -> str:
```
逻辑（在合并阶段 `seen` 构建时）：
- db 条目（`_collect_from_glossary`）→ 入 `seen`（SSOT = 已审）；**`reviewed_only` 模式下跳过 `status == "retired"`**：
  ```python
  for c in db_candidates:
      if reviewed_only and (c.get("status") or "") == "retired":
          continue
      key = _normalize_key(c["term"])
      if key not in seen:
          seen[key] = c
  ```
- analysis 条目（character/term/canonical）：
  - 若 `key in seen`（已命中 db）→ 仅补全空栏（不变）。
  - 若 `key not in seen` 且 `reviewed_only`：
    - 有审查信号（`target` 非空 或 `status` 非空 或 `keep==1`）→ 入 `seen`。
    - 否则（纯未审原始抽取）→ **丢弃**。
  - 若 `key not in seen` 且非 `reviewed_only` → 入 `seen`（当前行为）。
- `no_db_terms` / no_db NER entry 段（export.py:356-427）→ 始终追加（手动已审声明），不受 `reviewed_only` 影响。

> 判定「已审」的单一来源 = db 存在 或 no_db 声明 或 analysis 行带审查信号。实现上用 `seen` 是否已含 db key + 行级审查信号两道判定，避免重复遍历。

## 改动 2：`nlp_fix_export` 加 `--all`（cli.py:2374）
```python
@app.command("export")
def nlp_fix_export(
    input: str = typer.Argument(...),
    all_terms: bool = typer.Option(False, "--all", help="导出全量（含未审 analysis 原始抽取）；默认仅已审"),
) -> None:
    ...
    csv_path = export_candidates(store.run_dir, store.glossary_path,
                                 pair=pair, filename="nlp_fix_pack.csv",
                                 reviewed_only=not all_terms)
```
docstring 更新：默认仅已审；`--all` 全量（replay 包兼容旧行为）。

## 改动 3：`import_pack` 普通行幂等（fix_io.py:223-249）
现状：
```python
validated = gstore.validate_term_claim(gt, writer="manual")
result = gstore.upsert_term(validated)
```
改为：
```python
existing = gstore.get_term(term)          # 已存在 SSOT？
if existing is not None:
    validated = gt                         # 幂等回放：跳过 validate 硬闸
else:
    validated = gstore.validate_term_claim(gt, writer="manual")
result = gstore.upsert_term(validated)
```
- `get_term` 已存在（store.py:627）。
- `upsert_term` 内部仍做 type 归一（store.py:801），跳过 `validate_term_claim` 不影响归一。
- 仅影响「已存在 term」的回放；新 term（existing is None）仍完整校验 → FOREIGN_LANG 缺 `原語:` 新条目仍拒收（闸门意图保留）。
- no_db 路径不受影响（走 `validate_pack_row`，不触 FOREIGN_LANG 闸）。

## 幂等性论证
- 旧数据：db 含 FOREIGN_LANG 缺 `原語:` 的 term → `get_term` 命中 → 跳过闸 → upsert 成功，不再 skipped。
- 全量 round-trip：`export`（默认已审，含 db 全部）→ `import` → 每个 db term 命中 existing → 全部幂等，0 skipped（除非真有新增坏 term）。
- 回归：`glossary export` 不传 `reviewed_only`（默认 False）→ 行为不变。

## 开放点（默认决策，可推翻）
- retired term 默认**排除**（主上裁示 B：只导出真正在用的已审 term）。`--all` 仍含 retired。
- 「审查信号」判定用 target/status/keep 三字段；不读 `ner_candidates.csv`（occurrence 级与 term 级 pack 不同轴，且 no_db 已覆盖手动 NER）。

## 风险
- 改 `nlp-fix export` 默认行为：依赖「全量 pack」的旧脚本需显式加 `--all`。属预期行为变更，PRD R1 已声明。
- 幂等跳过 validate：已存在 term 若 pack 行带新坏 target/type，会直接 upsert 覆盖（manual 路径本就允许覆盖）。replay 场景下 pack 来自同一书同一 SSOT，风险可控。
