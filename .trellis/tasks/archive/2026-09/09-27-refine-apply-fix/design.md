# Design：refine apply 修复

## 边界

- 只动 refine 研究→确认闭环：`trans_novel/agents/prompts.py`（1 处输出规约）、
  `trans_novel/glossary/refiner.py`（截断）、`trans_novel/speech_web.py`
  （400 包错 + `note_only` + 响应字段）、`frontend/src/components/RefineChat.tsx`、
  `frontend/src/types.ts`（字段）。
- 不动：全局 `revision=max(updated_at)` 契约、冲突保护语义（旧译法保留）、
  SSOT 键 64 上限、翻译消费 `note` 的方式。

## 数据流/契约

1. prompt 双轨（`GLOSSARY_REFINE_SYSTEM:1065,1074-1075`）：
   `note`＝短落地注（≤64 字，进库给 translator）；
   `rationale`＝长理由（仅展示，不入库，现状已不入库 `refiner.py:172-180`）。
   只改输出规约文字，不新增 prompt 单元测试（调度硬约束；靠既有回归测试）。
2. 截断点选 `Refiner.apply`（CLI `cli.py:2155` 与 web 共用）：
   新增 `NOTE_MAX_LEN=64`（refiner 内定义，不复用 SSOT 键常量以免语义混淆），
   `suggestion.note[:64]` 后再组 `GlossaryTerm`。`apply` 返回仍是
   `'inserted'|'unchanged'|'conflict'`（签名不动）。
3. `POST /refine/apply` 请求加可选 `note_only: boolean`（缺省 false）：
   true 且库内有既有条目时，`suggestion.target = existing.target` 后再 `apply`，
   强制走 `unchanged` 合并分支（`store.py:886-908`）只写备注/别名/读音。
   响应加 `note_truncated: boolean`（`len(proposal.note)>64`）。
   `RefineApplyResult` 同步加字段（`types.ts:279-285`）。
4. 错误包错：`refiner.apply` + `set_keep` 包 `try/except ValueError` → 400
   `{"error": <code>}`（错误码沿用 `validate_term_input` 体系，
   如 `invalid_term_target_rule:*`）；409 stale 语义不变、零写入。
5. 前端 staleness（`RefineChat.tsx:30-57,86-87,111`）：
   清提案只跟 `[term]`；`[revision]` 变化只拉冲突 + 标 stale 提示条，
   提案卡保留（`proposalIsCurrent` 改判 `proposalContext.term===term`），
   确认按钮保留并附 `title` 说明“将以新 revision 提交，库已变可能 409”；
   确认仍传当前 `revision`，以后端 409 为准，409 走现有 `onStale()`。
6. 冲突文案：`result.upsert_result==='conflict'` 显示“未覆写：已记冲突，
   去下方冲突列表裁决”（revision 变化会自动重拉冲突列表），
   附次按钮“仅写备注/别名”→ 同 proposal + `note_only:true` 重发。
   `note_truncated` true 显示“备注超 64 字已截断入库，完整理由见依据”。

## 兼容/迁移

- `note_only` 可选字段，老前端不发即原语义；`note_truncated` 新增只读字段。
- 已入库长 `note` 不追溯截断（只影响新写入）；`パイズリ` 当前 `note=' '` 下次
  同 target 确认即被覆盖。
- `cli glossary refine` 路径自动获得截断（同 `Refiner.apply`），无输出变化
  （静默截断；CLI 可后续加 warning，不在本次）。

## 权衡

- 截断放 `apply` 而非 `research`：`research` 保持“所见即所得”（提案卡展示
  完整模型输出），写库侧收敛；代价是提案卡 `note` 与最终入库 `note` 可能差
  64 截断——由 `note_truncated` 警告显式告知。
- 不做 per-term revision：全局 revision 契约牵连所有写路径，改契约风险大；
  改前端消费方式 + 后端 409 兜底达到同样效果。
