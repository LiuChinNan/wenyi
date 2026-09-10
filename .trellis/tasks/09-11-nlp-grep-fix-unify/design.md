# Design: 统一 occurrence 渲染与索引契约

## 现状（证据）
- `nlp-util --grep`：`cli.py:1867` `nlp_util`；渲染 `_nlp_print_hit_segment`（`cli.py:1826`）；
  每命中段渲染一次（多匹配合并为 union 窗口 + 全命中反白），header = `[ch].nlp.json:{seg.index}`，**无选项号、无譯文行触发需 translation 参数（已有，但仅段级一次）**。
- `nlp-fix fix`：`cli.py:2407`；清单 `_print_occurrences`（`cli.py:2885`）打 `ch{ch}:seg{seg} occ{occ} {surface} ...{snippet}...`，**无 tok/pos、无譯文**。
- `--idx` 解析：`cli.py:2487` `parts = idx.split("/")`，仅斜杠。
- 譯文来源：`_nlp_get_cached_translation`（`cli.py:1799`）读章 JSON `seg.target`，按章缓存。
- morph 命中映射：`_nlp_find_ranges` / `_nlp_tok_offsets` / `_nlp_ranges_to_tok_indices`（`cli.py:1766-1796`）。
- 检索空间：`_nlp_segment_search_text`（`cli.py:1741`）= `join(sentences)`（docstring 保证 == source 保真；旧 sidecar 回退 `join(tok)`）。

## 数据契约
- `Occurrence` dataclass（`nlp/grep.py:19`）：`chapter/segment/occurrence/surface/snippet`。本任务**不扩展**该结构（渲染所需的 char span 由渲染器在 sidecar 上即时重算，避免双源漂移）。
- 索引三元组：`(chapter 1-based, segment = 0-based seg.index, occurrence 1-based)`。显示与 `--idx` 统一为 `ch:seg:occ`。

## 设计

### 1. 共享渲染器 `_nlp_render_occurrence`
新增函数（建议放 `cli.py` 邻近 `_nlp_print_hit_segment`）：
```
_nlp_render_occurrence(n, ch, seg_index, occurrence, surface,
                       tok, pos, hit_toks, before, after, translation)
```
打印：
```
  [n] ch:seg:occ surface
  (tok 行：窗口 = [min(hit)-before, max(hit)+after] clamp；命中反白 bold yellow)
  (pos 行：EAW 对齐)
    → 譯文：...   (translation 为 None 时省略该行)
```
窗口/对齐/反白逻辑复用现有 `_nlp_print_hit_segment` 内部实现，避免重寫。实现方式：把 `_nlp_print_hit_segment` 重构为「接收单个匹配 hit_toks + 元数据」的内部核心，外层按匹配循环调用。

### 2. `nlp-util --grep --grep` 改为每匹配渲染
当前循环：`for seg: ranges=_nlp_find_ranges(...); hit_toks=union(ranges); 渲染一次`。
改为：`for seg: 对每个 range（occ_i 从 1）单独算 hit_toks=_nlp_ranges_to_tok_indices([range], offsets); 全局 n+=1; 调 _nlp_render_occurrence(n, ch, seg.index, occ_i, grep, tok, pos, hit_toks, before, after, translation)`。
- `ch` 标签：沿用现有 `os.path.basename(path).partition(".nlp.json")[0]`（如 `ch11`）。
- translation：复用现有 `_nlp_get_cached_translation`（按章缓存，零新增 I/O）。
- `--before/--after` 选项保留，作用于每匹配窗口。
- `--pos` 路径不动。

### 3. `nlp-fix fix` 选号清单改用共享渲染器
- 新增 sidecar 加载缓存：`_nlp_load_sidecar_seg(store, ch) -> {seg_index: seg}`（按章缓存，避免每 occurrence 重读）。
- 对 `grep_term` 回传的每个 `occ`（n 从 1）：
  - seg = sidecar_seg.get(occ.segment)；缺 → 退化为原 snippet 行（不崩）。
  - 取 `search_text = _nlp_segment_search_text(seg)`；找第 `occ.occurrence` 个 `term` 的 char span（`find` 循环，与 `grep_term` 同基）；`hit_toks = _nlp_ranges_to_tok_indices([span], _nlp_tok_offsets(tok))`。
  - `translation = _nlp_get_cached_translation(store, occ.chapter, occ.segment, cache)`。
  - 调 `_nlp_render_occurrence(n, f"ch{occ.chapter}", occ.segment, occ.occurrence, occ.surface, tok, pos, hit_toks, before, after, translation)`（`before/after` 给 fix 加选项，默认 3）。
- 交互选号（`parse_selection`）逻辑不变：用户仍输入 `1,2 3-5 / a / r`，编号对应渲染出的 `[n]`。

### 4. `--idx` 解析兼容冒号
`cli.py:2487` 改为：`parts = re.split(r"[/:]", idx)`；`len(parts)!=3` 报错提示两种格式；`ch/seg/occ` 仍 int。错误文案同步两种分隔符。
`_nlp_anchor_exists`（`cli.py:2860`）：分隔符兼容同上；计数基准确认用 `_nlp_segment_search_text(seg_data)`（== source）替代 `join(tok)`，与 `grep_term` 对齐。

## 兼容性 / 回滚
- `--idx` 旧脚本用斜杠仍可用（双分隔符）。
- grep 输出格式变化（段级 → 每匹配块）：属展示层，无数据写入影响；如需回滚仅还原渲染分支。
- 不动 glossary DB / manual dict 写入路径，fix 选 `a` 后行为不变。

## 风险
- 两命令枚举来源不同（grep 用 sidecar 检索文本；fix 用 `grep_term` 章 source）。docstring 保证 `join(sentences)==source`，故 occ 编号与 char span 应对齐；若真实语料出现偏差，表现为某块高亮错位（非崩溃），届时再统一枚举源。本任务不预修（避免空想改动）。
