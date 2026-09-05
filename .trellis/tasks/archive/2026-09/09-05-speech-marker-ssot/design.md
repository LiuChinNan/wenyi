# Design：speech-marker SSOT 合并

## Why（为什么并）

双源漂移：`store._SPEECH_MARKER_RAW`（19 项）与 `understanding._SPEECH_MARK_PRONOUNS`（11 项）各有专属值。
同属「非指称稳定→禁 glossary headword」同一概念（决策见 `prd.md` Confirmed facts 末条：glossary 是全局静态指称契约，
自称/敬语是语用指示，信号由 pragmatics 七栏 + canonical alias 承载）。
`orchestrator-architecture.md:91` 已注记重复定义，本次消除。

## What（改什么）

SSOT 落 `trans_novel/glossary/store.py`：

- `_SPEECH_PRONOUNS_RAW`：现 `_SPEECH_MARKER_RAW` 代名词部分 ∪ `_SPEECH_MARK_PRONOUNS`
 （新增 `自分/拙者/我輩/うち/わし`；`君` 去重一项）。
- `_HONORIFIC_SUFFIXES_RAW`：现 `_SPEECH_MARK_SUFFIXES`
 （`さん/くん/ちゃん/君/様/殿/先生`，两处一致）。
- `_SPEECH_MARKER_STOPLIST`：由上两元组经 `_match_text` 归一派生（保持既有裸词精确语义；
  既有 `_SPEECH_MARKER_RAW` 名称保留为别名或更新引用点，二选一，implement 定）。
- 谓词：
  - `is_speech_marker(source)`：签名行为不变（归一精确命中，供 extractor/seed/claim/verdict）。
  - `is_speech_mark(canon)`（由 `understanding._is_speech_mark` 上移公开化）：
    精确 OR 归一后 `endswith` 任一后缀，供 R6 `_sync_glossary_aliases`。
    上移后归一收紧（旧实现非归一精确比对）：半角/兼容变体新命中属预期收紧。
- `trans_novel/pipeline/understanding.py`：删 `_SPEECH_MARK_PRONOUNS` /
  `_SPEECH_MARK_SUFFIXES` / `_is_speech_mark` 本地定义，改 `from ..glossary.store import is_speech_mark`
 （注意 `understanding.py` 顶层已 import `GlossaryStore, GlossaryTerm, source_matches_text`，
  同行追加，无循环依赖：store 从不 import pipeline）。
- spec：`orchestrator-architecture.md:91` 重复定义注记改为「已合并至 `store`，`understanding` 只 import」；
  `glossary-guidelines.md:382`「唯一 predicate」处补第二谓词 `is_speech_mark`（R6 派生判定）说明。

## 不做什么

- `langprofile.py:47`、`analyzer.py:948` prompt 举例不动。
- `LANGUAGE_PAIR_RULES`、honorific 策略、pragmatics schema 不动。
- 不新建测试档；并集新增 5 词的覆盖直接扩 `test_glossary.py:805` 现有表（确定性逻辑允许扩表，见 ORCHESTRATION 约束）。

## Tradeoff（并集行为变更）

store 准入新增拒收 `自分/拙者/我輩/うち/わし`。通用词本就不该进专名库；
真名误伤（如店名含 `うち`）走既有 `manual` 覆写路径（`validate_term_claim` 不拦截 manual）。
`tests/test_glossary.py:812` 已有变体拒收先例，同类扩展。

## Verify（怎么验收）

- `rg _SPEECH_MARK_PRONOUNS` 唯一命中 SSOT；`rg _is_speech_mark` 定义仅 `store.py`。
- `python -m pytest tests/test_glossary.py tests/test_canonical_vote.py tests/test_analyzer_speech.py` 全绿。
- `ruff check trans_novel/glossary/store.py trans_novel/pipeline/understanding.py` 全绿。
- 回滚点：仅两源码文件 + 两 spec 段落，revert 即回。
