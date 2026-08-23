# Design：语用翻译准则并入 prompts.py

## 机制总览
`render(name, *, src="ja", tgt="zh", **kwargs)`（`prompts.py:895`）用 `safe_substitute` 渲染内置 `Template` 字典 `_DEFAULTS`。它已自动注入 `src_label`/`tgt_label`/`lang_guidance`/`term_guidance`/`punct_rule` 等。

方案：在 `render()` 增加两个自动默认值：
- `pragmatic` → 常驻语用保真常量（任意 `src` 都注入）
- `ja_pragmatic` → 仅 `src == "ja"` 时注入 JA 专属常量，否则空串

目标 SYSTEM 模板内插入 `$pragmatic` 与 `$ja_pragmatic` 占位（位置在输出格式指令之前）。

## 数据/常量设计
新增两个模块级常量（定义在 `PUNCT_RULE` 等附近）：
- `PRAGMATIC_FAITHFULNESS`：语言无关原则。改编自用户准则的通用机制（句尾否定/反转、延迟揭露、同音/双关/挂词、惯用语功能 vs 伏笔、委婉/speech-act、否定疑问、反讽、人物声音追踪、主语/指涉歧义、刻意暧昧、性暗示强度、否定/引用范围、Translation-Loss 检测器 + 优先顺序 + 译注规则）。举例可用 JA 案例作「例如」但不依赖 JA。
- `JA_PRAGMATIC`：JA 专属机制（漢字振假名双層、当て字、表記差異、人名文字游戏、語呂合わせ、方言参与笑点、日式外来语、日中同形词、文化信息、敬語变化、大丈夫 speech-act、否定疑问句）。仅日语源注入。

常量文本不含 `$`，避免 Template 误解析（值传入 `safe_substitute` 不会被二次展开，但为安全仍避免）。

## 插入位置
- `TRANSLATOR_SYSTEM`：在现有 `7. $punct_rule` 之后、`8. 仅输出 JSON` 之前，新增条目引入 `$pragmatic` 与 `$ja_pragmatic`；原 `8.` JSON 指令顺延为 `9.`。
- `REVIEWER_SYSTEM` / `REVIEW_AGENT_SYSTEM`：在问题类型枚举之后、输出协议之前，追加「须核查语用/文学效果损失（Translation Loss）」段，含 `$pragmatic` `$ja_pragmatic`。
- `POLISHER_SYSTEM` / `POLISHER_EXPAND_SYSTEM` / `POLISHER_DRILL_SYSTEM`：在「不改变原意/不增删信息」原则之后追加「保留人物声音与语用效果，不得稀释」段，含 `$pragmatic` `$ja_pragmatic`（扩写/精简已各自有语域约束，补充语用保真即可）。
- `TITLE_TRANSLATOR_SYSTEM`：在标题规则后追加「标题中的双关/挂词/同音须保存」段，含 `$pragmatic` `$ja_pragmatic`。

## 兼容性 / 回滚
- 所有新增为**纯增量**；`render()` 默认值为新增 key，不影响未引用它们的模板。
- 回滚点：git 仅改 `prompts.py` 一个文件；`git checkout -- trans_novel/agents/prompts.py` 即还原。
- 无 DB / 状态变更；无需迁移。

## 风险
- 常量含 `$` 导致 `safe_substitute` 报错或残留 → 实施后用渲染脚本验证无残留。
- 误把 JA 专属塞进常驻块 → 验收 2 会抓出（src=en 不应含 JA 标记）。
- 与既有「绝不增译」规则表面冲突 → 措辞明确「忠实≠逐字但不得无据增删」，与既有「不堆砌翻译腔/按口癖译出辨识度」一致。
