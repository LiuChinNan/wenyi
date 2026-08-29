# Implement：语用翻译准则并入 prompts.py

## 有序清单
1. 在 `prompts.py` 顶部常量区（PUNCT_RULE 之后、`_DEFAULTS` 之前）新增两个模块常量：
   - `PRAGMATIC_FAITHFULNESS`：语言无关语用保真原则（纯中文，无 `$`）。
   - `JA_PRAGMATIC`：JA 专属机制（纯中文，无 `$`）。
2. 在 `render()`（`prompts.py:895`）增加两个默认值：
   - `kwargs.setdefault("pragmatic", PRAGMATIC_FAITHFULNESS)`
   - `kwargs.setdefault("ja_pragmatic", JA_PRAGMATIC if src == "ja" else "")`
3. 在以下 SYSTEM 模板插入 `$pragmatic` 与 `$ja_pragmatic` 占位（位置见 design.md）：
   - `TRANSLATOR_SYSTEM`（原 `8.` JSON 顺延 `9.`）
   - `REVIEWER_SYSTEM`
   - `REVIEW_AGENT_SYSTEM`
   - `POLISHER_SYSTEM`
   - `POLISHER_EXPAND_SYSTEM`
   - `POLISHER_DRILL_SYSTEM`
   - `TITLE_TRANSLATOR_SYSTEM`
4. 不改任何 `*_USER` 模板、不改 `render()` 其它逻辑、不改 `_DEFAULTS`。

## 内容撰写准则
- 常驻块：忠实≠逐字；保存 语义+语用+文学效果；Translation-Loss 检测器；优先顺序；译注规则；人物声音/暧昧/反讽/garden-path/否定范围等。举例可用 JA 作「例如」但规则语言无关。
- JA 块：漢字振假名双層、当て字、表記差異、人名文字游戏、語呂合わせ、方言参与笑点、日式外来语、日中同形词、文化信息、敬語变化、大丈夫 speech-act、否定疑问句。仅日语源出现。

## 验证命令（验收）
```
uv run ruff check trans_novel/agents/prompts.py
python - <<'PY'
from trans_novel.agents import prompts as p
for name in ["translator_system","reviewer_system","review_agent_system",
             "polisher_system","polisher_expand_system","polisher_drill_system",
             "title_translator_system"]:
    ja = p.render(name, src="ja")
    en = p.render(name, src="en")
    assert "语用保真" in ja and "Translation Loss" in ja, name
    assert ("敵（とも）" in ja) or ("マンション" in ja) or ("義理チョコ" in ja), name
    assert ("敵（とも）" not in en) and ("マンション" not in en) and ("義理チョコ" not in en), name
    assert "$pragmatic" not in ja and "$ja_pragmatic" not in ja, name
    assert "$pragmatic" not in en and "$ja_pragmatic" not in en, name
    print("OK", name)
PY
uv run pytest tests/ -k prompt -q  # 若有相关用例
```

## 回滚点
- 单文件改动；`git checkout -- trans_novel/agents/prompts.py` 还原。
- 不提交直到用户确认（Phase 3.4）。
