# Merge speech-marker pronoun lists into single SSOT

## Goal

`store.py` 与 `understanding.py` 各有一份日文代名词/敬语硬编码，值已漂移。合并为一份 SSOT，消除双源漂移；值集取并集收紧（Q1 决策 A，主上 2026-09-05 确认）。

## Confirmed facts

- `trans_novel/glossary/store.py:381-402`：`_SPEECH_MARKER_RAW`（19 项：一/二人称 + 变体 `あんた/テメェ/てめえ` + 指示代名 `ヤツ/やつ` + 敬语后缀裸词）→ `_match_text` 归一（NFKC+casefold）→ `_SPEECH_MARKER_STOPLIST`，`is_speech_marker(source)` 精确命中。调用方：`extractor.py:178`、`analyzer.py:662,689`（seed）、`store.validate_term_claim:711`（auto writer 拒收）、`review_term_verdict:220`（`noise/speech_marker`）。spec 定位：`glossary-guidelines.md:382` 称其为唯一 predicate。
- `trans_novel/pipeline/understanding.py:155-163`：`_SPEECH_MARK_PRONOUNS`（11 项，含 `自分/拙者/我輩/うち/わし`，缺 store 侧变体）+ `_SPEECH_MARK_SUFFIXES`（7 后缀）→ `_is_speech_mark(canon)`（精确 OR `endswith` 后缀）。调用方：`_sync_glossary_aliases:1714,1746` R6 `drop_speech_marks` 门。spec：`canonical-dealias.md §3.6` R6；`orchestrator-architecture.md:91` 注记 orchestrator 内重复定义。
- 语义差：store 只精确拦裸词（`さん` 拦，`田中さん` 不拦）；understanding 后缀 `endswith` 拦派生（`田中さん` 拦）。两处各有专属值：store 独有 `わたし/アタシ/きみ/おまえ/あんた/テメェ/てめえ/ヤツ/やつ`，understanding 独有 `自分/拙者/我輩/うち/わし`。
- `agents/langprofile.py:47` 的 `私/僕/俺/あたし` 与 `agents/analyzer.py:948` 的 `代名詞（俺/僕/私/君/お前 等）` 系 prompt 举例非逻辑，不在本次合并范围。
- 现有测试：`tests/test_glossary.py:805` `test_is_speech_marker_predicate`（覆盖 store 侧变体 `あんた/テメェ/てめえ/ヤツ/やつ`）、`tests/test_canonical_vote.py:829-958` R6、`tests/test_analyzer_speech.py:275` 零污染。并集新增的 `自分/拙者/我輩/うち/わし` 尚无测试覆盖。
- 决策记录（主上确认）：自称/敬语禁入 glossary headword 对翻译品质有益——glossary 是全局静态指称契约，自称/敬语是随说话人×听者×场景变化的语义指示；信号由 `analysis.json` pragmatics 七栏（`target_voice` 目标语可执行指令，不得抄源标记）+ canonical alias 承载，链条见 `translator.py:98` `render_pragmatics_lock`。详见 `design.md`。

## Requirements

- R1：SSOT 落 `glossary/store.py`（与 spec“唯一 predicate”一致）；`understanding.py` 删除本地表，改 import。
- R2：保留两种判定语义：裸词精确命中（glossary 准入）与后缀 `endswith` 派生判定（R6 canonical 同步），共用同一底层 raw 元组。
- R3：值集取并集（Q1-A）：pronouns = `_SPEECH_MARKER_RAW` 代名词部分 ∪ `_SPEECH_MARK_PRONOUNS`；suffixes = `_SPEECH_MARK_SUFFIXES`（两处后缀一致，经归一去重）。
- R4：更新 spec 中指向重复定义的注记（`orchestrator-architecture.md:91` 及相关）。
- R5：`ruff` + 现有 speech/canonical/glossary 测试全绿；`langprofile.py` 与 `analyzer.py` prompt 举例不动。

## Acceptance Criteria

- [ ] `rg _SPEECH_MARK_PRONOUNS` 仅剩 SSOT 一处；`understanding.py` 无本地代名词字面量表（后缀元组亦归 SSOT）。
- [ ] `is_speech_marker("テメェ") == True`、`is_speech_marker("綾小路") == False` 保持；并集新增 `自分/拙者/我輩/うち/わし` 在 store 侧亦拒收；R6 `田中さん` 派生过滤与 `あんた/テメェ/ヤツ` 系变体行为保持。
- [ ] `python -m pytest tests/test_glossary.py tests/test_canonical_vote.py tests/test_analyzer_speech.py` 全绿；`ruff check` 全绿。
- [ ] spec 重复定义注记已更新；`design.md` 决策记录已归档。

## Out of scope

- `langprofile.py` / `analyzer.py` prompt 举例改动。
- 新语言对（如 en）的 speech-marker 表；本次只并 ja 现有值。
- `LANGUAGE_PAIR_RULES` 假名闸门改动。
- pragmatics 覆盖率验证（另起一行，不在本 task）。
