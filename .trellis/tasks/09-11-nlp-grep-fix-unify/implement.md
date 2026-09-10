# Implement: 统一 occurrence 渲染与索引契约

## 执行顺序
1. **重构渲染核心**：把 `_nlp_print_hit_segment`（`cli.py:1826`）内部拆出「单匹配渲染」核心，新增 `_nlp_render_occurrence(n, ch, seg_index, occurrence, surface, tok, pos, hit_toks, before, after, translation)`，输出 `[n] ch:seg:occ surface` + tok 行 + pos 行 + 譯文行。保留 EAW 对齐与反白逻辑。
2. **改 `nlp-util --grep --grep`**（`cli.py:1970-1994`）：段内 `ranges` 循环，每 range 单独算 `hit_toks` 并调用 `_nlp_render_occurrence`，全局 `n` 递增；`ch` 标签沿用现有 basename。translation 复用 `_nlp_get_cached_translation`。
3. **改 `nlp-fix fix` 选号清单**（`cli.py:2885` `_print_occurrences` + 调用点）：
   - 加 sidecar 按章缓存辅助 `_nlp_load_sidecar_seg`。
   - 对每个 occurrence 加载 seg、算第 occ.occurrence 个 term 的 char span → `hit_toks`、取譯文，调 `_nlp_render_occurrence`，索引 `ch{chapter}:seg{segment}:occ{occurrence}`。
   - fix 加 `--before/--after` 选项（默认 3），透传给渲染器。
   - seg 缺失时退化为原 snippet 行，不中断。
4. **`--idx` 双分隔符**（`cli.py:2487` + 错误提示）：`re.split(r"[/:]", idx)`；同步 `_nlp_anchor_exists`（`cli.py:2860`）分隔符与计数基（`_nlp_segment_search_text`）。

## 验证命令
```
uv run trans_novel nlp-util --grep 波多江くんっ --skip-reviewed        # 看每匹配块 + 譯文 + 选项号
uv run trans_novel nlp-fix fix All.epub 波多江くんっ --type PERSON --male --alias-to 波多江秀一   # 看完整 morph 块 + 譯文；选 a 写入不变
uv run trans_novel nlp-fix fix All.epub 波多江くんっ --idx 2:274:1 --type PERSON --male --alias-to 波多江秀一   # 冒号锚点
uv run trans_novel nlp-fix fix All.epub 波多江くんっ --idx 2/274/1 ...  # 斜杠锚点（兼容）
uv run ruff check trans_novel/cli.py
uv run pytest -q
```
先本地用真实语料（All.epub 的 `state/` 下 nlp sidecar + chapters）手测上述 1–3 条；`--idx` 用 `grep_term` 实测存在的一个三元组。

## Review Gate
- 渲染块在两命令视觉一致（tok/pos 对齐、反白、譯文行）。
- 索引 `ch:seg:occ` 可直接粘进 `--idx`。
- 不破坏 `--pos` / `skip_reviewed` / manual dict 写入。

## Rollback
- 仅渲染分支改动，git checkout 相关 hunk 即可回滚；无数据格式变更。
