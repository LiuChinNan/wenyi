# F1 PRD：fix-nlp --extra + X-NER 渲染格式

## 需求
1. `fix-nlp` 新增 `--extra` 选项（自由文本，默认空）。
2. `--extra` 写入 manual dict `ner` entry（render-only，类比 `surface_offset`），**不进** HanLP dict_tags。
3. `--extra` 写入 `ner_candidates.csv` 新增 `extra` 列。
4. apply-nlp 渲染格式由 `<TAG>TERM</TAG>` 改为
   `<X-NER type="$TAG" attr="$EXTRA">TERM</X-NER>`；extra 空则省略 `attr`；XML 转义（attr 用 `quoteattr`，content 用 `escape`）。
5. 仅 `--tag` 进 NER dict（既有行为不变），extra 仅用于渲染。

## 验收
- `fix-nlp --extra "full name"` 后 manual dict entry 含 `extra`；`apply-nlp` 后 `source_annotated` 含
  `<X-NER type="PERSON:MALE" attr="full name">波多江秀一</X-NER>`。
- extra 含 `"` / `&` / `<` → 转义后 XML 不破。
- `ner_candidates.csv` 含 `extra` 列且值正确；`lexicon --side new` 仍可读（DictReader）。
- `ner_dict_tags_for_hanlp` 输出不含 extra（转换忽略未知 key）。
- `uv run pytest` 全绿；旧 `<TAG>` 格式断言已更新；新增 extra / 转义测试。
