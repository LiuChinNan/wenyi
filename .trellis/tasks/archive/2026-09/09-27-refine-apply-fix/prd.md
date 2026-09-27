# 术语研议 refine apply 修复：note 双轨、提案 stale、冲突文案

## Goal

`术语研议（chat）`研究有建议、确认应用后术语库实际无变化的问题彻底修复：短 `note` 进库供翻译、长理由仅展示不入库；提案不因无关写入消失；`conflict` 明确告知去裁决；后端错误码可读。

## Confirmed facts（有证据）

- `research` 正常：`state/…_All/llm_request_logs.jsonl:1030-1031`，`パイズリ→乳交`，`target` 2 字合规。
- `apply` 11:45 进库成功，结果 `conflict`（`events.jsonl`），按设计保留旧译法（`trans_novel/glossary/store.py:909-916`），只记 `term_conflicts #937` + 置 `status='conflict'`。
- `乳交`是用户 UI 手改（现 `provenance=human`，`note=' '`）；手改后全局 `revision`+1，旧提案变 stale。
- `rationale` 从不入库（`trans_novel/glossary/refiner.py:172-180` 只取 `note`）；`note` 无长度闸（64 只卡 `source/target/alias`，`store.py:647,665,677`），长 `note` 全进库并污染翻译上下文。
- `revision=max(updated_at)` 全局（`speech_web.py:479-487`）；前端 `revision` 一变就 `setProposal(null)`（`RefineChat.tsx:30-57`），`proposalIsCurrent` 不符时静默 `return`（`:86-87`）。
- `_handle_glossary_refine_apply` 内 `refiner.apply` 的 `ValueError` 无 `try`，校验不过直接 500。

## Requirements

1. note 双轨：LLM 输出短 `note`（≤64，给 translator 的落地注，进库）+ 长 `rationale`（仅提案卡展示，不入库）。`rationale` 不变。
2. 超长 `note` 策略已定（2026-09-27 用户决策）：后端硬截断到 64 字 + 回 `note_truncated:true` 警告仍入库；完整推理保留在 `rationale`（仅展示），无信息丢失。
3. 提案 staleness：只在 `term` 变化时清提案；`revision` 变化只标 stale + 保留确认按钮，后端 409 裁决；任何单次确认给出明确原因（`title`/提示）。
4. `conflict` 诚实文案：`upsert_result=conflict` 时显示“未覆写：已记冲突 #id，去裁决”，链到 `resolve`；提供“仅写备注/别名”次按钮（走 `target` 一致的 `unchanged` 合并分支 `store.py:886-908`）。
5. 后端 `ValueError` 包成 `400 {code}`，不再 500；`409` 保持零写入。
6. prompt 模板只靠既有回归测试守卫，不新增 prompt 单元测试（项目调度硬约束）。

## Acceptance Criteria

- [ ] 同 `target` 重确认可写 `note/aliases`（如 `パイズリ` 提案 `note` 落库可见）。
- [ ] `note>64` 时后端截断到 64 字入库，响应含 `note_truncated:true`，UI 显示截断警告。
- [ ] 研究后改任意无关术语，`パイズリ` 提案卡不消失，确认给出明确 stale 提示或后端 409 文案。
- [ ] `target` 不同时确认，UI 显示冲突编号+裁决入口，术语库旧译法不变。
- [ ] 非法 `target`（如含假名）确认返回 400 可读错误码，非 500。
- [ ] `ruff` + 前端类型检查 + 相关 `pytest` 通过。

## Out of scope

- per-term revision（全局 `max(updated_at)` 契约不动，只改前端消费方式）。
- 翻译 prompt 消费 `note` 的截断/加权改法。
- glossary SSOT 键（`source/target`）64 上限变更。

## Notes

- Q1 已决策（硬截断+警告仍入库），无遗留阻塞问题。
