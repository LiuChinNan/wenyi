# 前端术语研议missing_orig_spelling调试与Web错误日志

## Goal

修掉术语「ハーレム」在术语研议（chat）中 `ApiError: missing_orig_spelling` 的错误，并建立 web 侧错误日志，使下次无需用户复现即可定位。

## Background（已确认事实）

- state 目录：`state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All/`（`glossary.db` + `events.jsonl` 2.4MB + `llm_request_logs.jsonl` 5.2MB 存在）。
- DB 实证：`ハーレム → 群交 | type=FOREIGN_LANG | type_secondary=slang | note含「原語: 英語 harem」| status=conflict`（直查 `glossary.db`，2026-09-28）。
- 硬闸位置：`trans_novel/glossary/store.py:727-728` `validate_term_claim`——type 归一后 `FOREIGN_LANG` 且 note 无 `原語:` → `ValueError("missing_orig_spelling")`。
- refine prompt 缺口：`GLOSSARY_REFINE_SYSTEM (prompts.py:1059-1076)` 只要求 note≤64字进库，从未指示 FOREIGN_LANG 须带 `原語:`；LLM suggestion 几乎必缺该标记。
- apply 继承陷阱：`refiner.py:182-196` `apply()` 用 `existing.type`（FOREIGN_LANG）+ `suggestion.note[:64]` 组新 Term 再 `validate_term_claim(writer="refiner")`——LLM note 无 `原語:` 即炸；既有 note 的 `原語:` 被丢弃未合并。
- research 零校验：`refiner.research()` 无任何 validate 调用，理论上抛不出 `missing_orig_spelling`；`speech_web.py:1013-1061` research handler 无 try/except、无日志、无落盘。
- 前后端错误契约弱：后端 `ValueError→400 {"error": str}`（裸字符串，无 code/request_id）；前端 `RefineChat.tsx:106-107,125-127` 只 `setError(String(e))` 显示 `ApiError: ...`，无时间、无请求体、无追溯手段；`speech_web.py:1150-1152` `log_message` 被静默。
- 推论已确认：报错发生在「确认应用 / 仅写备注」即 apply 路径（用户 2026-09-28 确认 A），非 research 路径。

## Requirements

- R1：复现并定位「ハーレム」`missing_orig_spelling` 的确切触发路径（research vs apply），给出 file:line 证据链。
- R2：修复该路径——FOREIGN_LANG 在 refine 链路上不因 LLM note 缺 `原語:` 而整单失败（保留硬闸对全新非法写入的拦截）。
- R3：web 侧错误日志持久化——每次 refine research/apply（含 400/409/503/500 与未捕获异常）写盘，含 timestamp、endpoint、term、revision、proposal 摘要、error code/message；下次同类报错可直接查日志，无需用户复现。
- R4：前端错误展示带上可追溯信息（至少 error code + 时间或 log 位点），不只 `ApiError: xxx`。
- R5：回归守卫——既有 `tests/test_glossary.py` FOREIGN_LANG 用例 + refine 相关测试全绿；新增用例覆盖「既有 FOREIGN_LANG + LLM note 缺原語 → apply 不炸且原語保留」。

## Acceptance Criteria

- [ ] 在指定 state 下讲清报错来源（research/apply 的 handler 行号 + validate 触发行号），有实测命令输出或日志行作证据。
- [ ] 同条件下「ハーレム」研议 confirm 全链路成功（或按设计降级为可用状态），不再出现裸 `missing_orig_spelling`。
- [ ] 构造一次失败请求，`state/<book>/` 下（或约定位置）能找到对应错误日志行，无需重启复现。
- [ ] 前端错误条显示 code/时间戳（或日志位点），而非仅 `ApiError: missing_orig_spelling`。
- [ ] `ruff` + 相关 pytest 绿。

## Out of Scope

- 全量重写 speech_web 错误码体系；本次只动 refine research/apply 两条路径 + 通用错误日志钩子。
- 翻译质量调优（ハーレム译「群交」vs「後宮」不在本次裁决）。

## Open Questions

- 无阻塞项。设计见 `design.md`，执行见 `implement.md`。
