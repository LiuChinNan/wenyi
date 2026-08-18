# F2 design

## 模式切换（按批）
`orchestrator.py` 翻译批循环（`~1766-1780`）：
```python
has_inline = any(s.source_annotated for s in b)
sources = [s.source_annotated or s.source for s in b]
if has_inline:
    nlp_ann = ""                       # 抑制 T09 独立块 + 规则
else:
    nlp_ann = render_source_annotations(batch_segs)   # legacy T09
```
证据：`translator.py:43-44` 仅 `if nlp_annotations:` 才附加 `NLP_ANNOTATION_RULE`
→ 设空即自动抑制，零额外开关。

## translator 改动
- `assemble/translator.py:43-44`：
  ```python
  if nlp_annotations:
      system += "\n" + prompts.NLP_ANNOTATION_RULE
  elif any("<X-NER" in s for s in sources):
      system += "\n" + prompts.INLINE_ANNOTATION_RULE
  ```
- `_ask_json` 取得 `items` 后强制剥离（加在 `translator.py:62-68` 之后）：
  `items = [strip_inline_ner(it) for it in items]`。
- `strip_inline_ner` 新增于 `nlp/refine.py`：正则剥 `<X-NER[^>]*>([^<]*)</X-NER>` → `\1`，
  并清残留裸标签（防模型输出 `<X-NER>` 无闭合）。

## analyzer / summarizer
- `agents/analyzer.py:29` `$sample` 源改 `seg.source_annotated or seg.source`（找 sample_text 构建处）。
- `agents/synopsis.py:28` `$source` 源改 `seg.source_annotated or seg.source`（截断 `[:8000]` 前替换）。
- 两者 system 在含 `<X-NER` 时同样附加 `INLINE_ANNOTATION_RULE`（保持一致语义）。

## 不动
- glossary extractor 的 T09（`extractor.py:34`）保持原样（用户未点名，属 glossary 通道）。
- 等长契约（段级，`translator.py:67-68`）：inline 标签在 **source 输入**，不触 `len(items)!=n` 段数对齐。

## 测试
- 有 / 无 `source_annotated` 两路径：inline 模式 `nlp_annotations` 空 + INLINE 规则；legacy 模式 T09 块。
- 泄漏：mock translator 返回含 `<X-NER>` → 断言 target 剥净。
- analyzer / summarizer 收到 annotated-or-raw。
