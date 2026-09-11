# Implement: `nlp-fix fix --canonical` + 合并 canonical edit

## 执行顺序
1. **review_loop.py**：新增 `set_canonical_mapping(run_dir, source, canonical_name, type_="auto", *, error_on_conflict=True)`（见 design.md D2）。
   - 复用 `_get_runstore` / `RunStore.load_canonical` / `save_canonical`。
   - 冲突检测遍历 characters/terms；self-master 与 alias-to 两路径合一。
   - 提示文案按 D5。
2. **review_loop.py `fix_all`**：加 `canonical: bool = False` 参数；在 alias_to 分支前：
   - 互斥检查 → ValueError；self-master / alias-to 改调 `set_canonical_mapping`；
   - 移除旧 `upsert_canonical_alias` 调用，`canonical_updated` 由写入成功决定。
3. **cli.py `nlp_fix_fix`**：
   - 选项加 `canonical: bool = typer.Option(False, "--canonical", help="把本 term 注册为 canonical/master（self-master）")`。
   - DB 路径：把 `canonical` 透传给 `fix_all(...)`。
   - `--no-db` 路径（2653-2656）：按 D4 改写，冲突 → Exit 2 + tip。
   - 互斥检查也可在 cli 层早退（更友好），但 fix_all 内已兜。
4. **cli.py `canonical edit`**：改为调用 `set_canonical_mapping`，删重复逻辑（保留 `--alias` 多值附加与 `--type` 校验）。
5. **tests**：新增 `tests/test_nlp_fix_canonical.py`（或并入 test_nlp_fix_io.py）：
   - `test_canonical_flag_registers_self_master`：构造临时 run_dir + canonical.json，跑 fix_all(canonical=True) → characters 含条目、manual=true。
   - `test_alias_to_unregistered_errors`：fix_all(alias_to="未註冊") → raises ValueError 且 tip 含命令。
   - `test_alias_to_conflict_errors`：先挂 M1，再 alias_to M2 → ValueError 冲突 tip。
   - `test_canonical_when_already_alias_errors`：先 alias→M1，再 --canonical → ValueError 冲突 tip。
   - `test_canonical_idempotent`：重复 --canonical → 成功。
   - `test_alias_to_flag_mutually_exclusive`：canonical=True 且 alias_to 设 → ValueError。
   - 用 `RunStore`（或临时目录）造 canonical.json；无 LLM。
6. **docs**：usage.md / zh 的 `nlp-fix fix` 选项表加 `--canonical` 行；修订先前 gotcha（「须先 canonical edit」改为「用 `--canonical` 同命令注册」）；说明冲突会报错而非静默。

## 验证命令
```
uv run ruff check trans_novel/glossary/review_loop.py trans_novel/cli.py
uv run pytest tests/test_nlp_fix_io.py tests/test_nlp_fix_canonical.py -q
```
- 全绿；A1–A5 由测试覆盖。
- 可选实书 smoke：`uv run trans-novel nlp-fix fix All.epub 波多江秀一 --type PERSON --male --canonical`（应 canonical 注册，无 False）。

## 回滚点
- 若 `canonical edit` 重构引入回归：保留旧逻辑副本，先回退 cli 改动，helper 单独验证。
- 冲突检测若误伤合法重挂：确认 `error_on_conflict` 仅对「异 master」触发，同 master 幂等放行。
