# Design — bible merge 字段领地守卫

## 边界

改动收敛在两个文件：
- `trans_novel/agents/analyzer.py` — A1/A2/A3
- `trans_novel/pipeline/understanding.py` — A4
- `tests/` — 确定性逻辑（计数/切分/校验函数）回归测试照常；prompt 文件不动、不为 prompt 写新单测。

## A1 字段领地（核心）

现况：`_resolve_votes`（analyzer.py:934-1019）对非 identity 字段平票统一走
`_union_clauses`（`。` 拼接 top-3）。

目标：在非身份 union 分支（analyzer.py:1007-1016）前插入**领地判定**：

```
公告（invariant）：union 只属于 prose；领地判定先于 union。
- first_chapter：数值域。平票 → resolved[leaf_key] = min(int(v) for v in winners)
  （winners 为平票值字符串集，`int()` 需同样容错；reason="首章取早"）。
- 受控词表（type / type_secondary，与 _TERM_IDENTITY_FIELDS 对齐 + type_secondary）：
  下沉到 R7 逻辑 → unresolved.append(leaf_key)（交 LLM 自由裁决，conflicts 一致走
  现有 _identity_conflicts 通道）。
- 其余（prose）：现有 `_union_clauses` 路径原样。
```

实现形状：新增小函数 `_field_territory(leaf_key) -> Literal["numeric","controlled","prose"]`，
`first_chapter` → numeric；`{"type", "type_secondary", "type_primary"}` → controlled；默认 prose。
`_CHARACTER_IDENTITY_FIELDS`/`_TERM_IDENTITY_FIELDS` 语义不动（identity 已有 R7 分支）。

影响面：vote_merge_term / vote_merge_character 共用 `_resolve_votes`，两者都受益；
character 的 pragmatics.* 是 prose，领地判定不含它们 → 行为不变。

## A2 包裹壳解包

`vote_merge_character` 得到 LLM `data` 后、单根校验前：

```
.unwrap: if data 为 dict 且仅含 (characters|terms) key，值为 len==1 list[dict] → 取其 dict。
```

`_is_single_root_object` 本体不动（SSOT 校验语义）；解包在 `_ask_json` 返回之后、校验
之前。若解包后 source 与请求的 canonical 不一致 → 维持现有 source_mismatch fallback。
多元素壳/空壳 → 维持 fallback。

## A3 seed 边界 int 容错

`analyzer.py:1198/1225` 两处 `int(ch/tm.get("first_chapter", 0))` 换 `_parse_first_chapter(val)`：

```
def _parse_first_chapter(val) -> int:
    int 原样；str：regex r"\d+" 全部命中 → min(ints)；无命中/None/其他 → 0。
```

保留全部非数字文本不改写 target/note（LLM 输出保护原则）。

## A4 digest 命中零 LLM 回填

`_reduce_terms_v2`（understanding.py:1905-1913）命中分支：

```
entry 缺失时：不 remerge。从既有素材构建最小回填 entry：
  dict(sampling_entry) 若有 → 覆盖 source=canon、aliases=term_aliases.get(canon, [])、
  first_chapter = min(各证据 int first_chapter)（复用同函数内既有逻辑）；
  无 sampling → 依 evidence 第一条 seed。
  记 log_event("term_digest_entry_backfill", source=canon)。
```

发生条件本质是上一轮 crash 后 terms 与 digest 失步——一次性自愈，之后收敛。

## 数据流 / 不变量

- 裁决链不变：多数 → 抽样 tie-break → 领地分化（R7 vs min vs union）→ unresolved（LLM）。
- 存档契约：analysis.json 中 `first_chapter` 恒 int；`type_secondary` 恒受控词表值（≤1 值）。
- 收敛不变量（B）：证据不变 → 每轮失败集 ⊆ 上轮失败集且本轮内同 canon 至多重投一次。

## 决策轨

- 2026-10-21 主上裁示方案走 geju「kill the wrong concept」：非散文字段的 union整个砍掉
  （留 prose 路径），不保留兼容开关。
- 领地判定放 `_resolve_votes` 单点（SSOT），不在两个 vote_merge 调用点各自判。
