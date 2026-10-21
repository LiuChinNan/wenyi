# PRD — Fix bible merge kill-loop

## 问题

`pipe_p1.sh onethree-那些年，属于我的校园女神（改写）.epub` 每次运行 30-100 分钟后以
`错误：invalid literal for int() with base 10: '22。6'` 崩溃，且重跑不收敛（每次重做
~400-500 次 LLM 归并调用）。四症状同源：归并边界缺字段价值域契约 + fallback 无收口。
实证见 `research/debug-findings.md`。

## 交付目标（Why）

1. pipe 第二次起 understand 阶段收敛为 `bible_merge_skipped`（零 LLM 归并调用）。
2. 全书跑通：不再出现 int() 崩溃；`glossary.db`/`analysis.json` 无结构性非法值。

## 需求（What / 分两条 lane，同 task）

**Lane A — 字段领地守卫（根因修复，行为变更）**

A1. `_resolve_votes`（agents/analyzer.py）裁决规则按字段领地分化：
  - `first_chapter`（数值型）：平票 → 取 `min`（最早首章），零 LLM、禁止进入 union。
  - 受控词表字段（`type` / `type_secondary` 等 _TERM_IDENTITY_FIELDS 已含 type；type_secondary
    加入 identity-like 集）：平票且抽样无值 → unresolved 交 LLM 自由裁决，禁止 `。` 拼接。
  - 散文字段（note 等 prose）：保留现有 union 语义，不变。
A2. `vote_merge_character`（analyzer.py:1640）：接受 `{"characters":[{..}]}` 单元素包裹壳——
  解包后正常走 merged 流程；空壳/多壳仍 fallback。
A3. `seed_glossary`（analyzer.py:1198/1225）：`first_chapter` 值容错——非法字符串（含
  全角分隔的数字）按其中全部整数取 `min`；无整数 → 0（保底，不因长度丢 LLM 产出）。
A4. digest 命中但 `analysis["terms"]` 缺 entry（understanding.py:1905-1913）：零 LLM 回填
  ——从 glossary.db / canonical 既有来源重建占位 entry 并标记，不得重投 LLM。

**Lane B — 收敛不变量（可观测验收 + 停止规则）**

B1. 验收观测：连续两轮 run：
  - 第 2 轮 events.jsonl 出现 `bible_merge_skipped`（digest_hit）；
  - 第 2 轮 Analyzer/merge 类 LLM 调用数 ≈ 0；
  - 全程无 `invalid literal for int()`。
B2. 同 canon 在「证据 digest 未变」前提下连续 2 周期失败 → 不再每轮重试：
  已有 retryable 语义保留，但在 cycle 内**限一次重投**；二连失败后本轮跳过并 log
  （保给人工 nlp-fix 闭环的出口，不给静默吞）。

## 不做什么（Non-goals）

- 不重写 prompt 文本（Orchestrator 硬约束：prompt 不新增单测/重写）。
- 不调整 orchestrator 三连 invoke（digest 修好后第 2/3 次零成本，属无害）。
- 不重构 characters_digest/term keying（falsifier 触发时升级 hai-architecture，另行处理）。
- 不迁移/清洗既有 state 数据（A3 容错使旧 "22。6" 条目可顺利通过）。

## 验收标准（可观测）

```
# 1. 回归测试绿
uv run pytest tests/ -x -q

# 2. 行为验证（人工，由主会话执行）
./pipe_p1.sh <epub>   # 第 1 次：无 invalid literal，跑完全程
./pipe_p1.sh <epub>   # 第 2 次：events 出现 bible_merge_skipped；归并 LLM 调用 ~0
```
