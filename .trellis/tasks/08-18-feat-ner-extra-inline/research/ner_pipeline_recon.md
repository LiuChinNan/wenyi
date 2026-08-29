# NER extra + inline annotated source — 代码 recon 基底

> 实证来源：@explorer (exp-1) 对 `trans_novel/` 的 grep/读，所有锚点经 file:line 校验。
> 用途：F1（格式/存储）与 F2（LLM 消费）implement agent 的共享证据。

## 1. `fix-nlp` NER 通道（A2）

- 命令定义：`trans_novel/cli.py:1730`（`fix_nlp` typer），选项 `--idx <ch>/<seg>/<tok>`、`--to <surface>`、`--tag <label>`。
- handler：`cli.py:1049` `_fix_nlp_impl` → 路由 `_fix_nlp_ner`（`cli.py:1198`）。
- `--tag` 校验：`refine.is_valid_ner_tag(f"S-{label}")`（`cli.py:1215` / `refine.py:48` BMESO 正则）。
- 全書掃描：`refine.collect_surface_variants`（`cli.py:1272`）→ 每个 variant 建 entry。
- **manual dict entry 形状**（`cli.py:1317`）：
  `{"tokens", "tags", "surface", "label", "occurrences", [surface_offset]}`。
  `surface_offset` 是既有的 **render-only** 字段（partial 锚定），不进 HanLP。
- 写入 manual dict：`ledger.MANUAL_DICT_FILE = "nlp_dict.manual.json"`（`ledger.py:377`）。
- HanLP dict 转换：`ner_dict_tags_for_hanlp`（`ledger.py:266`）只取 `tokens/tags`，忽略未知 key；
  带 `surface_offset` 的条目被跳过（不进 dict_tags，`ledger.py:286-287`）。
  → **新增 `extra` 字段同理：render-only，转换/校验须忽略它**。

## 2. `ner_candidates.csv`

- 写入函数：`cli.py:322` `_write_ner_candidates_csv`，`fieldnames = ["chapter","segment","occurrence","surface","label","reviewed"]`（`cli.py:331`）。
- **覆盖写**（`cli.py:332` `open(path,"w")`）：每次 fix-nlp 重写整份 → CSV 是**每调用快照，非累积账本**。
  持久家是 manual dict。
- 调用点：`cli.py:1337`（fix-nlp, reviewed=True）与 `cli.py:1454`（lexicon --side new, reviewed=False），共用同一档。
- 读者：`lexicon --side new` 用 `csv.DictReader`（`cli.py:2200`）→ **加列向后兼容**。

## 3. `source_annotated` — 当前 write-only 孤儿字段

- 字段定义：`ingest/models.py:32` `source_annotated: str | None`（平行 source，不覆写）。
- **唯一写入点**：`cli.py:1915` `seg_obj.source_annotated = rendered`（在 `_apply_nlp_impl` / apply-nlp）。
- **仅 NER 修正段非 None**：无 NER entry 的 segment 保持 None（`test_cli.py:2403/2560/2674` 证实）。
- **全 repo 无 reader**：grep `*.py` 仅在 cli.py(写)/models.py(定义)/refine.py(函数名)/tests。
  agents/、pipeline/、assemble/writer.py **均不引用** → 现是孤儿字段。
- 旧渲染格式：`cli.py:1901` `f"<{entry['label']}>{surface}</{entry['label']}>"`。

## 4. 既有的 LLM 注解通道（T09 / 契約 2）—— 与 F2 冲突点

- translator prompt 变量 `$nlp_annotations`（`agents/prompts.py:71`）；glossary extractor 也有（`prompts.py:415`）。
- 构建：`orchestrator.py:1768-1780` → `nlp_ann = render_source_annotations(batch_segs)`（`nlp/annotations.py:16`，
  渲染 sidecar `tok/pos/ner` 为 `{idx}: tok/pos [ner]` 行）。
- **附加规则**：`translator.py:43-44` 仅 `if nlp_annotations:` 才 append `NLP_ANNOTATION_RULE`（`prompts.py:33-36`）。
  → **设 `nlp_ann=""` 即自动抑制规则**，零额外开关。
- glossary 通道：`glossary/extractor.py:34` `render_nlp_annotations`（reviewed entities/nouns）—— **F2 不动此通道**（用户未点名）。

## 5. source 注入点（F2 改动处）

| Agent | 文件:行 | 变量 | 当前值 |
|---|---|---|---|
| analyzer | `agents/analyzer.py:29` | `$sample` | raw `sample_text` |
| summarizer | `agents/synopsis.py:28` | `$source` | `source_text[:8000]` |
| translator | `assemble/translator.py:45-58` | `$numbered_source` | `prompts.numbered(sources)` |
| translator 源 | `orchestrator.py:3240` | `sources` | `[s.source for s in batch]` |

## 6. translator 输出契约（F2 安全网依据）

- 输出：`_ask_json(..., key="translations")` → `list[str]`（`translator.py:62-68`）。
- **等长契约是段级**：`len(items) != n` → `AlignmentError`（`translator.py:67-68`）。
  inline 标签在 **source（输入）**，不影响段数对齐 → 只需防**泄漏进 target**。
- **当前无 tag-stripper**（postprocess 仅标点规范化）→ F2 必须新增 `strip_inline_ner`。
- 回写：`orchestrator.py:1782-1783` `s.target = t`。

## 7. F2 设计结论（已与用户敲定走 B）

- source 槽改 `seg.source_annotated or seg.source`（回退，堵 None 致命）。
- 按批检测 `has_inline = any(s.source_annotated for s in b)`：
  - True → `nlp_ann = ""`（抑制 T09 块 + 规则），附加 `INLINE_ANNOTATION_RULE`；sources 用 annotated-or-raw。
  - False → legacy（raw source + T09 块）。
- translator 输出后 `items = [strip_inline_ner(it) for it in items]`（强制剥离）。
- `INLINE_ANNOTATION_RULE`（新增 `prompts.py`）：说明 `<X-NER type=... attr=...>` 语义 + 译文须纯中文无标签。
- glossary extractor T09 不动。
- **F2 依赖 F1**：`<X-NER>` 格式 + XML 转义须先由 F1 落地。
