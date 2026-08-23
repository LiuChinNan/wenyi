# 逐章 Bible 增量归并契约（Chapter Bible Reconcile）

> 2026-08-21 落地（task `08-21-chapter-bible-reconcile`，option C）。解决逐章
> 角色/术语证据在跨章时名字漂移、下一章 known_context 读不到规范化名字的问题。

## 1. Scope / Trigger

- 触发：prepare 逐章证据管线中，每章分析产出 `chapter_analysis`（含
  `characters`/`terms`/`style_notes`），需要**累积成 book-scope bible** 并
  回灌下一章的 `known_context`。
- 核心不变量：**bible 是 append-only 的累积真相**；既有的 bible 条目冻结，
  新/变化的 source 才触发归并；归并结果（规范化名字）通过
  `_render_accumulated` 进入下一章 `known_context`。
- **2026-08-22 進化（task `08-21-canonical-dealias-majority-vote`）**：歸併語義
  已由「per-source `merge_character_bible`（無投票）」升級為「canonical de-alias
  + MAJOR VOTING」——`merge_character_bible` 已由 `vote_merge_character` 取代；
  證據先經 canonical 映射歸一，digest 按 canonical source 計，逐 canonical 角色
  vote-merge。完整契約見 `canonical-dealias.md`。本檔 digest 門控骨架不變。

## 2. Signatures

```python
# trans_novel/pipeline/orchestrator.py
def _reconcile_bible(self, store, analysis: dict, book_brief: str | None)
    -> tuple[dict, int]:
    """digest 门控的归并核心。返回 (analysis[含 analysis["characters"]],
    merged_count)。shared by _finalize_bible 与 _incremental_reconcile。"""

def _incremental_reconcile(self, store, book_brief: str | None) -> None:
    """逐章循环每章后调用：读取累积 evidence → _reconcile_bible → 写回
    bible（store 内的 book-scope 累积结构）。"""

def _render_accumulated(self, store) -> str:
    """优先渲染归并后的 bible（analysis["characters"]），bible 为空时退化
    为 raw evidence。输出即下一章 known_context 的内容。"""

# trans_novel/agents/analyzer.py:312
def merge_character_bible(existing: dict, incoming: dict) -> tuple[dict, int]:
    """逐 source 归并；digest 未变的 source 跳过（幂等）；返回 (merged, n)。"""
```

## 3. Contracts

- **digest 门控**：每个 source 的 `source_digest` 未变 → 跳过归并（幂等，
  重复跑不产生重复条目）。digest 变化 → 仅该 source 触发归并。
- **append-only**：bible 已有 canonical 名字条目时，新 evidence 的同名 source
  归并进该条目；**同名但来源冲突**（不同 source 指向不同 canonical）→ 冻结
  既有条目，新 source 作为独立条目 append，不静默覆盖。
- **next-chapter feed**：`_render_accumulated` 输出进入 `known_context`
  （`_map_chapter_evidence` 中 `known_context = self._render_accumulated(store)`），
  使下一章 analyzer 读到规范化名字，抑制漂移。
- **style notes**：`_finalize_bible` 仍独占 style notes 处理；`_reconcile_bible`
  只管 characters/terms，不碰 style。

## 4. Validation & Error Matrix

| 条件 | 行为 |
|------|------|
| source_digest 未变 | 跳过该 source 归并（幂等） |
| source_digest 变化 | 仅该 source 归并，merged_count+1 |
| 同名不同源（canonical 冲突） | 冻结既有，append 新条目（不覆盖） |
| bible 为空（首章/无归并） | `_render_accumulated` 退化 raw evidence |
| merge_character_bible 抛错 | 由调用方 Agent 回退默认值，不中断管线 |

## 5. Good / Base / Bad Cases

- **Good**：第 3 章新增一个角色 → 仅该 source 归并，第 1/2 章条目不变；
  第 4 章 known_context 含全部 3 章规范化名字。
- **Base**：单章重跑（digest 不变）→ `merged_count == 0`，bible 不变。
- **Bad**：把 raw evidence 直接当 bible 回灌 → 下一章读到未归并的漂移名字
  （本契约要消除的状态）。

## 6. Tests Required

`tests/test_chapter_bible_reconcile.py`（已落地，4 用例）：
- digest 门控：仅新 source 归并，既有跳过。
- 幂等：evidence 不变重跑 → merged_count==0。
- bible 优先渲染 + raw 退化：bible 非空渲染 bible，空时退化 raw。
- 共用核心：`_finalize_bible` 与 `_incremental_reconcile` 经同一
  `_reconcile_bible` 路径。

断言点：`merged_count` 值、`analysis["characters"]` 条目数、`_render_accumulated`
输出含规范化名字。

## 7. Wrong vs Correct

#### Wrong
```python
# 每章重新从 raw evidence 拼 known_context，不累积 bible
known_context = render_raw_evidence(store)  # 漂移、无规范化
```

#### Correct
```python
# 逐章归并回 bible，下一章读归并结果
self._incremental_reconcile(store, book_brief)
known_context = self._render_accumulated(store)  # 含规范化名字
```

## Common Mistake

> **Warning**: 不要在 `_reconcile_bible` 内对描述性字段（note/age/sexual_*/style_note）
> 套长度上限——违反 LLM 输出保护原则（见 `llm-output-preservation.md`）。归并只守
> digest 门控 + append-only，不裁剪内容。

## 8. Rich 欄位結構化合成（2026-08-23 `08-23-rich-synthesis-redesign`）

### 8.1 Scope / Trigger
- Trigger：角色 rich 欄位（human/age/note/sexual_*/illustrate_reference）原為
  自由文字/巢狀 dict，無矛盾記錄、無跨章證據溯源；靜態多數會刪除少數觀測
  （如 C杯 vs F杯、男胸 vs 女胸）。改為 host 驗證的結構化物件。
- 屬 cross-layer 資料模型變更（canonical.json 內 character 條目 rich 欄位形狀），
  需 code-spec 深度。

### 8.2 Signatures
```python
# trans_novel/agents/analyzer.py
def _parse_rich_field(raw: Any, base: Any) -> Any: ...
def _validate_rich_struct(raw: dict, base: Any) -> Any: ...
def _rich_to_text(value: Any) -> str: ...

# vote_merge_character 内部 rich 合成
merged[k] = _parse_rich_field(data.get(k), base.get(k))   # k in _CHARACTER_RICH_FIELDS
# 初始 merged 已排除 rich 欄位（計票層 _is_rich_leaf 不計 rich 葉鍵）
```

### 8.3 Contracts
- **rich 欄位值形狀**（canonical character 條目）：
  ```python
  {
    "sub_attrs": {str: str},                 # 子維度鍵→值（如 hair/body）
    "conflicts": [                           # 矛盾記錄（不得靜態多數刪除）
      {"dimension": str, "values": {值: 票數}, "evidence_refs": [章序, ...]}
    ],
    "evidence_refs": [章序, ...],            # 整欄位證據溯源
  }
  ```
- **向下兼容**：舊字串（如 `"日本人"`）或舊巢狀 dict（如 `{"hair": "长发"}`）
  仍合法；`_parse_rich_field` 把舊巢狀包成 `{"sub_attrs": {...}, "conflicts": [], "evidence_refs": []}`。
- **prompt 約束**（`VOTE_MERGE_CHARACTER_SYSTEM`）：rich 欄位改結構化物件輸出；
  矛盾經 `conflicts` 記錄並附 `evidence_refs`；「章證據非獨立觀測，性別/身體/時間演變
  欄位禁用靜態多數刪除」。

### 8.4 Validation & Error Matrix
| 條件 | 行為 |
|------|------|
| LLM 回結構化物件（含 sub_attrs/conflicts/evidence_refs） | 直接採用，host 校驗形狀 |
| LLM 回舊巢狀 dict | 自動包裝為 `{"sub_attrs": {...}, "conflicts": [], "evidence_refs": []}` |
| LLM 回字串 | 原樣保留（舊格式/遷移） |
| conflicts 缺 `dimension` | 丟棄該條；全空 → 回退 base |
| sub_attrs 非 str→str | 僅保留可 `_text` 的鍵；空 → 回退 base |
| 全空/畸形 | 回退 `base`（抽樣已知值），**不寫空串覆蓋** |

### 8.5 Good / Base / Bad Cases
- **Good**：C杯(2章) vs F杯(1章) → `sub_attrs.breast="C杯"` + `conflicts=[{dimension:"breast",values:{"C杯":2,"F杯":1},evidence_refs:[1,2,3]}]`；少數保留。
- **Base**：單章重跑（rich 全空）→ `_parse_rich_field` 回退 `base`，rich 欄位不變。
- **Bad**：把 rich 當普通 leaf 計票、靜態多數刪除少數 → 矛盾消失（本契約要消除的狀態）。

### 8.6 Tests Required
- `tests/test_canonical_vote.py::TestRichFieldHelpers`：
  - `test_parse_structured_dict`：結構化物件解析、conflicts/evidence_refs 保留。
  - `test_parse_legacy_nested_wrapped`：舊巢狀自動包裝。
  - `test_parse_malformed_falls_back_to_base`：畸形/全空回退 base（非 None/空串）。
  - `test_parse_string_migration`：字串原樣保留；空串回退 base。
  - `test_rich_to_text_renders`：字串/結構化/舊巢狀/空 渲染正確。
- `tests/test_canonical_vote.py::TestVoteMergeCharacter::test_nested_leaf_vote_converges`：
  `merged["illustrate_reference"]["sub_attrs"]["hair"]=="长发"` 且 conflicts/evidence_refs 為 list。

### 8.7 Wrong vs Correct
#### Wrong
```python
# rich 當普通 leaf 計票，平票靜態多數取最多數，少數觀測被丟
merged[k] = _prefer_known(resolved_nested.get(k), merged.get(k))  # 無矛盾記錄
```
#### Correct
```python
# host 驗證結構化物件，矛盾經 conflicts 保留，畸形回退已知值
merged[k] = _parse_rich_field(data.get(k), base.get(k))
```

### 8.8 已知不一致（follow-up）
- `merge_character_bible`（orchestrator 增量路徑，非 `vote_merge_character`）仍產舊巢狀
  rich；因 `rich_bible_brief` 走 `_rich_to_text` 兼容渲染不影響輸出，但 canonical 內兩路
  格式未統一，建議後續統一為結構化物件。

## 关联

- `llm-output-preservation.md`：归并层不丢 LLM 输出。
- `glossary-guidelines.md` §7：prepare 逐章证据管线 + provenance（同源 digest 概念）。
- `flow-diagrams.md`：prepare-nlp 逐章管线上下文。
