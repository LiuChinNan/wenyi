# PRD: 统一 nlp-util --grep 与 nlp-fix fix 的 occurrence 渲染与索引契约

## 背景 / 为什么做
用户（不懂日文）依赖 `nlp-util --grep` 的 morph 渲染（tok + POS tag + 譯文）判断术语工作边界；
`nlp-fix fix` 的交互选号清单却不显示譯文、也不显示 morph，且索引格式与 `--idx` 不一致，无法复用。

三处确认真问题（见 review 结论）：
1. `nlp-fix fix` 选号清单无譯文（`grep_term` 只扫 `seg.source`，`Occurrence` 无 translation 字段）。
2. 索引格式不一致：清单打 `ch2:seg274 occ1`，`--idx` 只解析斜杠 `2/274/1`；用户期望冒号 `2:274:1` 可直接粘贴。
3. `nlp-util --grep` 无选项号、同段多匹配只一个段级 header；用户期望 grep 风格 morph 渲染 + 每匹配独立选项号，且 grep 与 fix 共用同一渲染。

## 决策（已与用户确认）
- **Q1=A**：显示与 `--idx` 统一为冒号 `ch:seg:occ`（`[n] 2:274:1 surface`）；`--idx` 同时接受 `:` 与 `/`（兼容旧脚本）。
- **Q2=B**：`nlp-fix fix` 每个 occurrence 复用完整 morph 渲染（tok + pos + 譯文）。
- **Q3=A**：`nlp-util --grep` 与 `nlp-fix fix` 共用同一渲染器；grep 也输出 `[n]` 选项号，同段多匹配拆多号。

## 范围
### 改什么
- 抽共享渲染器 `_nlp_render_occurrence(...)`：打印 `[n] ch:seg:occ surface` + tok 行（窗口 + 命中反白）+ pos 行 + `→ 譯文：...`。
- `nlp-util --grep --grep` 路径：改为按「每匹配」渲染（同段多匹配 → 多个 `[n]` 块），调用共享渲染器；保留 `--before/--after` 窗口语义。
- `nlp-fix fix` 选号清单：改用共享渲染器（加载 sidecar 取 tok/pos + 加载譯文）；索引改冒号 `ch:seg:occ`。
- `--idx` 解析：接受 `ch:seg:occ` 与 `ch/seg/occ` 两种分隔符；错误提示同步。
- `_nlp_anchor_exists` 计数基准确认与 `grep_term` 一致（基于 segment 检索文本 `join(sentences)`，docstring 保证 == source）；分隔符兼容冒号。

### 不改什么（边界）
- `nlp-util --pos` 路径保持现状（无术语匹配概念、无选项号、无譯文）——本次只动 `--grep` 与 `nlp-fix fix`。
- 不动 `grep_term` 的 occurrence 级枚举与 `skip_reviewed`（csv occurrence 级）语义；不动 `nlp-util --grep --skip-reviewed` 的 manual-dict segment 级语义。两命令各自保留现有枚举/过滤来源，仅共用「视觉渲染块」。
- 不新增单元测试（prompt/渲染属展示层，靠现有回归 + 手工验收）。

## 验收标准（可观测）
1. `uv run trans_novel nlp-util --grep 波多江くんっ --skip-reviewed` 输出：每条匹配一个 `[n] ch:seg:occ surface` 块，含 tok 行、pos 行、`→ 譯文：...`；同段多匹配出现多个连续 `[n]`。
2. `uv run trans_novel nlp-fix fix All.epub 波多江くんっ --type PERSON --male --alias-to 波多江秀一` 选号清单：每个 occurrence 显示完整 morph 块 + 譯文，索引为 `ch:seg:occ`；选 `a` 后行为不变（仍写 manual dict）。
3. `--idx 2:274:1` 与 `--idx 2/274/1` 均被接受且定位同一锚点（用真实语料中存在的一个 occurrence 验证）。
4. `ruff` + `pytest` 绿。
