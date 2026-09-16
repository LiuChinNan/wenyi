# 标题翻译词表 scope 过滤

## Goal

`title_translate` 不再走全表：1035 行/44407 字/占 prompt 93.9%（line 1847）降至仅命中标题切片者。
标题译名一致性不受损（命中标题仍注入）。

## Background（证据，不重议）

- 全裸书实测（`archive/2026-09/09-06-glossary-dump-trim/research/real-state-evidence.md:55,79`）：
  title line 1847 = 1035 行全表、44407 字、93.9314%；Translator 最大仅 239 行/10148 字。
- `config.yaml:65` scope=chapter，但标题双路径疑似绕过：
  `pipeline/translation.py:895` 用 `glossary.all_terms()` 直接渲染；
  `pipeline/understanding.py:851` 用 `glossary.terms_active()` 未过滤。
- 最小解锚点：`pipeline/translation.py:559-566` 章快照（`terms_in(title_text)` 复用），
  `glossary/store.py:1148-1168` `terms_in`（纯 Python，source/别名命中，跳 provisional）。
- 通道区分（parent 决策）：标题 scope 属 translator 决策胶囊，与 known_context 身份映射减法正交。

## Requirements

- R1：双标题路径（translation.py + understanding.py）不再渲染全表/全 active，
  改按 batch 标题文本 `terms_in` 过滤后渲染。
- R2：过滤键 = batch 内标题拼接文本（titles only，不含 digests，避免回灌膨胀）。
- R3：`provisional` 草稿不注入（沿用 `terms_in` 既有语义）；`conflict` 照常注入。
- R4：空命中时渲染空表，prompt 不破（需确认 `render_glossary([])` 行为）。
- 非目标：不改行格式（dump-trim 终稿已锁）；不碰 Translator/Reviewer/Polisher 章快照；
  不新增 prompt 专门单测（调度硬约束）。

## Acceptance Criteria

- [ ] 标题请求词表零全表：行数/字符数 ≤ 命中标题切片者（全裸书复测 line 1847 场景 < 50 行量级，而非 1035）。
- [ ] 标题术语命中仍注入：构造含已知 source/别名标题，断言注入包含该行。
- [ ] `pytest -k glossary` 绿；ruff 绿。
- [ ] 标题译名一致性回归：命中术语标题译名与修前一致（抽查）。

## Out of Scope

- known_context 蒸馏（另子任务）；glossary 行格式（已归档终稿）。
- per-title 逐条切片（首刀只做 batch 级；若 batch 仍大再议）。

## Open Questions

- 無（Q1 已封存待議，主上 0906 指示 pending 期間不再追問；重啟時再議）。

## Parked Decisions（重啟入口，勿動他處）

- P-Q1：驗收範圍 A=雙路徑同修（batch 標題文本過濾，同 helper）/ B=只修 translation.py。
  新證據：`understanding.py:622 _translate_titles` 全倉零調用者（死入口），選 B 實際只剩
  `translation.py:895` 一處活代碼；選 A 則另含死入口同步（防復活）。重啟時主上二選一。
- P-Q2：兩處術語源不一（`all_terms()` vs `terms_active()`）統一用哪個——`terms_in` 皆跳
  provisional，差異僅 retired/邊界；重啟時跟 P-Q1 一併定。詳見 `design.md`。
