# F2 implement

## 有序步骤
1. `orchestrator.py:~3240` 改 `sources = [s.source_annotated or s.source for s in batch]`；
   批循环（`~1766`）加 `has_inline = any(s.source_annotated for s in b)` 与 `nlp_ann` 分支
   （inline → `""`，legacy → `render_source_annotations(batch_segs)`）。
2. `agents/prompts.py` 新增 `INLINE_ANNOTATION_RULE`（说明内联标注语义 + 译文须纯中文无标签）。
3. `assemble/translator.py:43-44` 加 `elif any("<X-NER" in s for s in sources): system += "\n" + prompts.INLINE_ANNOTATION_RULE`。
4. `nlp/refine.py` 新增 `strip_inline_ner(text: str) -> str`；`translator.py` `_ask_json` 后套用
   `items = [strip_inline_ner(it) for it in items]`（在 `len(items)!=n` 校验之前或之后均可，建议之后）。
5. `agents/analyzer.py` / `agents/synopsis.py`：source 槽改 `source_annotated or source`（截断前替换）。
6. 测试：inline / legacy 双路径 + 泄漏剥离 + analyzer / summarizer 收到 annotated-or-raw。

## 验证命令
- `uv run ruff check .`
- `uv run pytest`（focus: translator / analyzer / synopsis / orchestrator 相关测试）
- 真书 smoke（依赖 F1）：`fix-nlp --extra` → `apply-nlp` → `translate` 某章 →
  断言 `segment.target` 无 `<X-NER>` 且译文体现 extra 语义。

## Review gate
- 确认 inline 模式不双重喂（T09 块为空）。
- 确认 `strip_inline_ner` 不误伤正常中文（仅剥 `<X-NER...>...</X-NER>` 及残留裸标签）。
