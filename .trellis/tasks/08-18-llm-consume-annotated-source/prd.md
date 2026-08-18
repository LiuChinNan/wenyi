# F2 PRD：LLM 消费内联 annotated source

## 依赖
**F1**（`fix-nlp-extra-format`）—— `<X-NER>` 格式 + XML 转义须先落地，F2 才能消费正确格式。

## 需求
1. analyzer / summarizer / translator 的 source 槽改为 `seg.source_annotated or seg.source`（回退，堵 None 致命）。
2. 按批检测：批内任一 segment 有 `source_annotated` → **inline 模式**：
   sources 用 annotated-or-raw，且 T09 `nlp_ann = ""` 抑制独立块 + 附加 `INLINE_ANNOTATION_RULE`。
3. translator 输出强制 `strip_inline_ner` 剥离残留 `<X-NER>` 标签（泄漏安全网）。
4. 新增 `INLINE_ANNOTATION_RULE`（`agents/prompts.py`）：说明 `<X-NER type=... attr=...>` 语义 + 译文须纯中文无标签。
5. 未修正段（无 `source_annotated`）保持 legacy：raw source + T09 块（行为不退化）。

## 验收
- 有 `source_annotated` 的批：translator 收到 annotated source，`nlp_annotations` 空，INLINE 规则附加，输出无 `<X-NER>`。
- 无 `source_annotated` 的批：raw source + T09 块正常。
- 泄漏测试：构造含 `<X-NER>` 的 model 输出 → stripper 剥净。
- analyzer / summarizer 同样收到 annotated-or-raw source。
- `uv run pytest` 全绿；`uv run ruff check .` 全绿。
