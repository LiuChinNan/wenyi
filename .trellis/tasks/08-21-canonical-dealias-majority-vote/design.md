# Design — canonical de-alias + majority-vote merge(恢复决议版)

## 1. Scope / Trigger

- 主上决议:LLM auto 全流程;全字段 MAJOR VOTING;canonical 应用于 analysis.json + glossary.db;喜欢的书才手动 review。
- 变更核心:`orchestrator.py` `_reconcile_bible` + `analyzer.py` merge 语义 + 新增 canonical 层与 CLI。
- 复用:digest 门控骨架(:1470-1586)、`merge_character_bible` 调用点、glossary aliases 列(store.py:47)。

## 2. 目标数据流

```
逐章 staging (raw source, 不变, Q6=B)
   │
   ▼
归并时 canonicalize (Q6=B: merge 时 de-alias):
   输入 = sampling + staging raw + glossary aliases
   LLM 提案簇 {canonical: {aliases, manual}} → canonical.json (SSOT, Q-F=A)
   失败标 retryable, 不写 accepted
   │
   ▼
digest 按 canonical source 计 (先 de-alias 再 digest)
   │
   ▼
逐角色 1 次 vote-merge (全字段, Q1=C/Q4=A/Q5=A):
   逐 key 逐值计票 (per-key-per-value, 嵌套叶键同法)
   多数 → 抽样 tie-break → 信息量最大 → LLM 自由裁决 + conflict
   │
   ├─► analysis.json: characters/terms (+aliases) + conflicts + digests
   └─► glossary.db: 保留被并入行 + canonical 主条目 aliases 同步 + term_conflicts
```

## 3. 契约

### 3.1 canonical.json(SSOT, Q-F=A/C)
```
state/<book>/canonical.json:
{
  "version": 1,
  "characters": {
    "波多江秀一": {"aliases": ["波多江", "秀一", "俺"], "manual": false}
  },
  "conflicts": [
    {"canonical": "波多江秀一", "key": "gender",
     "values": {"男": 3, "女": 1}, "resolved": "男", "reason": "多数"}
  ],
  "terms": { "全裸": {"aliases": ["全裸生活", "すっぽんぽん", "裸"]} }
}
```
- `manual:true` LLM 不覆盖(Q-H=A)。
- 文件 hash 纳入 reconcile 门控:变 → 受影响 canonical 角色重 merge。

### 3.2 canonicalize
- 归并时执行(Q6=B),不做独立逐章 delta 通道;失败 → 该 source 自为 canonical + 标 retryable,不写 accepted,重跑收敛。

### 3.3 MAJOR VOTING(逐角色 1 次 strong, Q4=A)
- 输入 = 抽样 entry + 该角色全部章 raw 证据。
- **逐 key 逐值计票**(Q5=A):同值多章 → 多数直接赢;平票 → 抽样 tie-break;抽样无值 → LLM 选信息量最大者;再平 → LLM 自由裁决 + 记 conflict。
- 嵌套字段逐叶键同法计票(illustrate_reference 12 键 / sexual_desire 5 键;实证:768 值 79% ≤20 字符,短值可 exact 计票)。
- 抽样仅作 tie-break 权威,不作普通一票。
- 失败 → 回退抽样 entry(零中断)。

### 3.4 conflict 落点(Q-G=A)
- 角色:`canonical.json["conflicts"]`;术语:沿用 `term_conflicts`(现表不扩展)。
- 不写 glossary status,不影响翻译注入。

### 3.5 glossary.db 同步(实证修正:保留被并入行)
- `terms_in`(store.py:534)按 source+aliases 匹配(:149-150)→ **被并入行必须保留**(删行丢正文命中,如「柊木さん」在正文出现时无法命中「柊木小姐」译法)。
- canonical 主条目 upsert aliases(∪ canonical aliases);被并入行保留原 source→target(独立译法不丢)。
- target 冲突 → 记 term_conflicts(不覆写既有 target,sacrosanct)。

### 3.6 CLI(Q-A=C)
```
trans-novel canonical list <book>    # 映射/conflict 表格
trans-novel canonical edit <book> <source> --canonical ... [--alias ...]
```
- edit 改 canonical.json(manual:true)→ hash 变 → 受影响角色重 merge。

## 4. 兼容 / 迁移

- 存量书:证据已有(character.json/term.json),只重跑归并重建 bible,不重跑 chapter 分析;旧 25 条 characters 丢弃(Q7=A)。
- 老 analysis.json 无 aliases/conflicts:读取容忍缺失。
- digest key raw→canonical:首轮全量重 merge 一次,其后稳定。

## 5. Error Matrix

| 条件 | 行为 |
|------|------|
| canonicalize LLM 失败 | 该 source 自为 canonical,标 retryable,不写 accepted |
| 投票 LLM 失败 | 回退抽样 entry |
| manual 条目 vs LLM 提案 | manual 赢,LLM 不写 |
| canonical.json hash 变 | 受影响角色重 merge |
| 证据不变 + canonical 不变 | digest 命中,零 LLM、逐位元不变 |
| glossary 既有 target | 不覆写(append-only aliases + term_conflicts) |

## 6. 成本(实证)

- 1 次角色 canonicalize + ~8 次角色投票 + ~31 次术语投票(仅多章出现术语,83 中 31)。

## 7. Tests Required

- 单元:canonicalize 提案/失败 retryable/manual 不覆盖。
- 单元:vote 裁决链四分支(fake_llm:多数/抽样 tie-break/信息量/自由裁决+conflict);嵌套叶键计票;跨章冲突收敛(与野 5 target → 1)。
- 单元:canonical.json hash 门控(改 → 受影响角色重 merge)。
- 集成:真实书重跑,25 条 → gold fixture 5 簇 exact;glossary 被并入行保留、独立译法保留、conflict 记录;digest 稳定重跑逐位元不变。
- CLI:list/edit 行为 + 双写。