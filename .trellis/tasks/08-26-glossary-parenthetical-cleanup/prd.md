# Glossary 括號污染源清洗（A 提取前哨 / C 審校側拆分）

## Goal

術語庫中存在 `source` 形如 `xxx(yyy)` 的污染條目（xxx=原文標籤，yyy=譯文標籤被塞進 source）。
這類 source 在翻譯對齊時不會命中真實原文 `xxx`（`source_matches_text("xxx(yyy)", "xxx")` 失敗），
等同死條目。目標：

- **A（提取前哨）**：extractor 入庫前偵測 `xxx(yyy)`，拆為 `source=xxx` + `target=yyy`（或保留模型給的 target）。
- **C（審校側拆分）**：`glossary-review --apply` 對既有 `xxx(yyy)` 條目，審校通過後重鍵為 `xxx`。

**硬約束（用戶定）：mapping source first** —— 拆分前必須確認內層 `xxx` 真的命中源文
（`source_matches_text(inner, source_text)` 為真），否則不拆（避免誤拆合法的括號術語）。

## Requirements

- R1：新增共享函式 `split_parenthetical_source(source, source_text) -> tuple[str,str] | None`（置於 `glossary/store.py` 鄰近 `source_matches_text`）。
  - 正則：`^\s*(.+?)\s*[（(]\s*(.+?)\s*[)）]\s*$`，group1=內層 source，group2=外層 target。
  - 任一群組為空 → `None`。
  - `source_matches_text(inner, source_text)` 為假 → `None`（mapping source first）。
  - 否則回傳 `(inner, outer)`。
- R2（A）：`GlossaryExtractor.extract` 在 `source = _text(d.get("source"))` 之後、`_is_structural_reject` / `source_matches_text` 閘前，套用 R1。命中則 `source=inner`；若模型 `target` 為空則 `target=outer`。
- R3（C）：`_run_glossary_review` 新增 `source_text` 參數；`--apply` 時對 verdict=keep 且 source 命中 R1 的條目重鍵：
  - 取既有 term（`store.get_term(source)`），重建 `source=inner`、保留 type/gender/aliases/note/reading/first_chapter/status=ok/provenance/keep；`target` 取既有 target 或 outer。
  - 若 `inner` 已存在 → 直接 `delete_term(old)`（視為重複，丟棄污染條目）。
  - 否則 `delete_term(old)` + `upsert_term(new)`。
  - 計入 summary `split` 計數；report record 標記 `split_from=old_source`。
  - dry-run：僅在 record 標記拆分建議，不改庫。
- R4：`glossary_review` 命令從 RunStore `load_chapters()` 組出 `source_text` 傳入。

## Out of Scope

- 不改 reviewer prompt（拆分在 apply 層做，reviewer 仍只看 source 判定 keep/noise）。
- 不處理 `xxx(yyy)` 中 yyy 本身含括號的巢狀情形（極罕，交給既有閘丟棄）。
- 不動 translator / merge 邏輯。

## Acceptance Criteria

- [ ] `uv run ruff check trans_novel/glossary/store.py trans_novel/glossary/extractor.py trans_novel/cli.py`
- [ ] `uv run pytest tests/ -k "glossary or extractor or reviewer"` 全綠。
- [ ] 單元：R1 在 inner 命中源文時回 `(inner,outer)`；inner 未命中 / 無括號 / 空群組 → `None`。
- [ ] 單元（A）：fake client 回 `xxx(yyy)` + 空 target + source_text 含 `xxx` → 入庫 term `source=xxx,target=yyy`；inner 未命中 → 條目被丟棄。
- [ ] 單元（C）：GlossaryStore 種入 `xxx(yyy)`；fake reviewer 回 keep；`_run_glossary_review(apply=True, source_text=含xxx)` → 庫中為 `xxx`、舊 `xxx(yyy)` 消失、`split` 計數=1；dry-run 不改庫但 record 標 `split_from`。
