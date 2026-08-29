# 逐章证据增量归并回 book-scope bible（option C）

## Goal
把逐章分析产生的新角色/术语，在每章处理后**增量归并**回 book-scope 的 rich bible，并让下一章的
`known_context` 读到这份已归并的 bible（规范化名字/别名/笔记），而非仅原始证据。
归并范围限定为本章**新出现/证据变化**的 source（digest 门控），既有 bible 条目冻结，避免错误复利传播。

## Background / Why
- 当前：逐章循环 (`orchestrator.py:1308-1323`) 把 raw per-chapter evidence 存盘；下一章的
  `known_context` 来自 `_render_accumulated` (`:1333`)，它从 `load_character_evidence()` 派生
  **原始证据**，不是归并后的 bible。rich bible 只在结尾一次性由 digest 增量归并产出
  (`:1500-1569`)，且不反馈给逐章分析。
- 痛点：逐章分析看不到规范化的 bible（别名、合并笔记），跨章一致性弱；用户要的流是
  prescan → 逐章(带 book-scope 上下文) → 存证据 → **增量归并新条目回 bible (LLM)** → 下一章带更新 bible。
- 已存在的 digest 增量归并机制 (`:1500-1569`) 天然只 merge 证据变化的 source，可直接复用为「每章调用」。

## Requirements
- 在逐章循环内，每章 `save_character_evidence`/`save_term_evidence` (`:1322-1323`) 之后，调用现有
  digest 增量归并（产出/更新 `analysis["characters"]`/`analysis["terms"]`），仅对本章新 source 或证据
  变化的 source 触发 LLM `merge_character_bible`。
- 既有 bible 条目冻结：新章节证据只**追加吸收**新别名/笔记（append-only），不覆写既有 rich 字段。
- `known_context`（下一章）改为派生自归并后的 bible (`analysis["characters"]`/`terms`)，使模型看到
  规范化名字；保留退化为原始证据的 fallback。
- 结尾既有归并 (`_merge_bible`) 保留不变（幂等、digest 门控），与增量归并共用同一机制。

## Out of Scope
- 不改 prescan 取样策略（1, n/2, n）——另行任务。
- 不每章全量重归并（option B，已否）。
- 不动 glossary store 的 SSOT 长度约束（见 `no-length-drop` 任务）。
- 不改 per-chapter 准入闸（source 字面命中）与 LLM 输出长度保护原则。

## Acceptance Criteria
- [ ] 逐章循环每章后，`analysis["characters"]` 含本章新 source 的归并条目（events.jsonl 出现
      `bible_character_merged` 且仅限新/变化 source）。
- [ ] 下一章 `known_context` 渲染自 bible（含 canonical target/别名），验证 prompt 文本含已归并名字。
- [ ] LLM 归并呼叫数 ≈ 新 source 数（digest 门控，非每章全量）；`bible_merge_skipped` 在证据不变时触发。
- [ ] 既有条目 rich 字段不被后续章覆写（append-only；用 events.jsonl + 单元断言验证）。
- [ ] `pytest` 相关用例通过（含新增：增量归并只 merge 新 source、known_context 取自 bible）；`ruff` 全绿。
- [ ] 真实书重跑：逐章角色覆盖不低于当前（evidence 级）且 bible 反馈无回归。

## Notes
- 风险：bible 反馈环可能把错误归并条目传给下游章。缓解：delta-only（新 source 才 merge）+ 既有冻结 +
  逐章 GATE 仍强制本章 raw source 字面命中（bible 名字仅作上下文，不强制模型采用）。
- 复用 `exp-1` 代码地图与现有 `_merge_bible` digest 逻辑，避免重写。
