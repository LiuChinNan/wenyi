# Design: `nlp-fix fix --canonical` + 合并 canonical edit

## 现状（证据）
- `nlp-fix fix --alias-to <master>` → `upsert_canonical_alias(run_dir, term, alias_to)`
  （review_loop.py:160-212）。三闸，闸3（master 须已在 canonical.json 簇）失败**静默返回 False**
  → 输出 `canonical=False`，无报错。空 `--alias-to ''` 在 `fix_all` 被 `if alias_to:` 跳过（no-op）。
- `canonical edit <book> <source> --canonical <name> --type character|term|auto`
  （cli.py:4114-4164）直接写 canonical.json，静默把 source 从其他簇移除。
- `fix_all`（review_loop.py:47-157）DB 路径：`alias_to` 非空才 `upsert_canonical_alias`；
  `--no-db` 路径（cli.py:2653-2656）同样调用，但无 try/except 包裹。

## 设计决策

### D1. `--canonical` 形态 = bool flag（self-master）
用户示例 `nlp-fix fix B 波多江秀一 --type PERSON --male --canonical` 为裸 flag。
故声明 `canonical: bool = typer.Option(False, "--canonical")`，**不取值**。
取值场景（alias 到异名 master）仍走 `canonical edit`，不在此 flag 支持。

### D2. 共享 helper `set_canonical_mapping`
新增 `trans_novel/glossary/review_loop.py::set_canonical_mapping`：
```python
def set_canonical_mapping(
    run_dir: str | None,
    source: str,
    canonical_name: str,
    type_: str = "auto",
    *,
    error_on_conflict: bool = True,
) -> None:
    """把 source 挂到 canonical_name（source==canonical_name 即 self-master）。
    冲突/未注册时抛 ValueError(tip)；成功原子写 canonical.json。
    """
```
逻辑：
1. run_dir 空或 canonical.json 不可载 → 若 self-master 则建空结构；否则 ValueError（应不会到这）。
2. 推导 field：`type_=="auto"` 同 `canonical edit`（source 在 characters 簇或别名→character，否则 term）；
   `character`→characters，`term`→terms。
3. **冲突检测**：遍历 characters/terms 所有条目，若 `source` 出现在某 entry.aliases 且该 entry 名
   `!= canonical_name` → 冲突；或 `source` 本身是某簇的 key 且 `!= canonical_name` → 冲突。
   冲突且 `error_on_conflict` → `raise ValueError(conflict_tip)`。
4. alias-to 情形（`source != canonical_name`）：若 `canonical_name` 不在目标 field 簇
   → `raise ValueError(not_registered_tip)`。
5. 从其他簇/条目移除 source（一 alias 只属一簇）。
6. 确保 `canon[field][canonical_name]` 存在（`{"aliases":[], "manual":True}`），加 source 进 aliases，
   `manual=True`；原子 `save_canonical`。

`canonical edit` cli 改为调用此 helper（保留原语义，移除重复逻辑）——满足「合并 canonical edit」。

### D3. `fix_all` 接入
`fix_all` 新增参数 `canonical: bool = False`。在 `--alias-to` 分支前插入：
- `if canonical and alias_to:` → `raise ValueError("--canonical 与 --alias-to 互斥")`。
- `if canonical:` → `set_canonical_mapping(run_dir, term, term, type_=derive(type), error_on_conflict=True)`
  （self-master）。
- `elif alias_to:` → `set_canonical_mapping(run_dir, term, alias_to, type_=derive(type), error_on_conflict=True)`。
`derive(type)`：PERSON/CHARACTER→"character"，否则 "auto"（复用 canonical edit auto 逻辑）。
移除原 `upsert_canonical_alias` 调用（被 helper 取代）；`canonical_updated` 改为：
  self-master 或 alias 写入成功 → `True`；否则（如 run_dir 空）→ `False`。

DB 路径（`fix_all` 内）已有 `except (OSError, ValueError)` 包裹（cli.py:2752）→ ValueError 转 Exit 2 并打印
`错误：{tip}`，提示自然呈现。

### D4. `--no-db` 路径
cli.py:2653-2656 改为：
```python
canonical_updated = False
if canonical and alias_to:
    console.print("[red]错误：--canonical 与 --alias-to 互斥。[/]"); raise typer.Exit(2)
if canonical:
    try: set_canonical_mapping(run_dir, term, term, type_=..., error_on_conflict=True)
    except ValueError as e: console.print(f"[red]错误：{e}[/]"); raise typer.Exit(2)
    canonical_updated = True
elif alias_to:
    try: set_canonical_mapping(run_dir, term, alias_to, type_=..., error_on_conflict=True)
    except ValueError as e: console.print(f"[red]错误：{e}[/]"); raise typer.Exit(2)
    canonical_updated = True
```

### D5. 提示文案（tip）
- not_registered: `canonical master『{master}』尚未注册进 canonical.json。先运行：nlp-fix fix {master} --canonical（或 canonical edit {book} {master} --canonical {master} --type character）`
- conflict_alias: `『{source}』已 canonical 关联到『{existing}』。改挂：canonical edit {book} {source} --canonical {new}；或先解除。`
- conflict_selfmaster: `『{source}』已是其他 master（{existing}），不能同时 --canonical 自为主。先 canonical edit 改挂。`

### D6. Promotion / Rotation 语义（2026-09-11 用户拍板）

**核心原则**：canonical 操作 = move/re-parent，**不 delete**。

- **H1（source 是 master，经 --alias-to）→ MOVE 不 DELETE**：
  `nlp-fix fix 莉々子 --alias-to M`（莉々子 是 characters master，有 alias 莉々子ちゃん）：
  把 莉々子 从 characters 移除 key，其 alias（莉々子ちゃん）搬到 M.aliases；莉々子 自身也成为 M 的 alias。不丢任何 alias。

- **H2（canonical edit --type auto）→ 按 source 当前所在簇推断**：
  `canonical edit 静音さん --canonical 静音`（默认 --type auto）：静音さん 在 characters（静音 的 alias）→ 落在 characters，不跨簇。

- **Promotion / Rotation（--canonical 且 source 已是别 master 的 alias）**：
  `canonical.json` 现有 `characters[name_master]={aliases:[name_a1,name_a2,name_a3]}`：
  `nlp-fix fix name_a3 --type PERSON --canonical` → 旋转：
  `characters[name_a3]={aliases:[name_a1,name_a2,name_master], manual:true}`，
  且 `characters[name_master]` 整条删除（name_master 降为纯 alias 字符串）。
  即：新 master = source；其 aliases =（旧 master 的其余 alias 们）+ 旧 master 本身。

- **Plain-fix 守门（无 --canonical 也无 --alias-to）**：
  `nlp-fix fix name_a3 --type PERSON`（name_a3 是某 master 的 alias）→ 报错 Exit 2 + 提示：
  `『name_a3』已是 canonical master『name_master』的 alias。若要将它提升为 master，运行：nlp-fix fix name_a3 --type PERSON --canonical`
  （只有 term 确实是某 master 的 alias 才挡；term 是 master 本身或普通 term 不挡。）

**不变（R4 其余）**：
- `--alias-to T` 且 source 已是别的 master 的 alias（≠ T）→ 冲突报错（不旋转）。
- `--canonical` 且 source 不是任何 alias（全新/本身是 master）→ 正常 self-master 注册。

## 验收对应实现点
- A1：D1+D2 self-master 写 canonical.json。
- A2：D2 not_registered ValueError → D3/D4 Exit 2 + tip。
- A3：D2 冲突检测（alias-to 指向非所属 master）ValueError → Exit 2 + tip。
- A4：D6 旋转提升（--canonical 且 source 已是别 master 的 alias → 旋转，非冲突）。
- A5：D2 幂等（source 已在自身 aliases，无冲突，重设 manual=True）。
- R7：D4 --no-db 同样处理。
- R8：D2 共享 helper，canonical edit 复用。
