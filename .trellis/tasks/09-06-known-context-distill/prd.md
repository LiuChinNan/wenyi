# known_context 身份映射蒸餾

## Goal

analyzer 回饋上下文只留身份映射，消稀釋致角色掉（ch6/11/14/15），降 input tokens。

## Requirements

- `_render_accumulated` bible 分支只渲染 `  - target(source)[别名]`；刪 gender/note/rich/terms note 全行（terms 行只留 `target(source)[别名]`）。
- 空 `{}` 條目不渲染（spec §9.4 已知債，渲染端先擋，根治另行）。
- fallback raw 分支同格式（去 gender/note）。
- 檢出端不動：`normalize_chapter_evidence` 閘與 analyzer schema 全不動（只動回饋渲染）。

## Acceptance Criteria

- [x] known_context 行無 gender/rich/note；`()` 空行零出現。（實測 151→149 行，零 gender 片段）
- [x] 章對章（尤其 ch6/11/14/15）角色檢出全回（掉失實體逐字回歸）；digest 4/4 合規；
  術語 ch6/ch15 回收、ch11/ch14 舊過收回落（成分合 criteria，計數不可比，見 Technical Notes）。
- [x] ruff + `pytest tests/test_chapter_bible_reconcile.py tests/test_analyzer_recovery.py` 綠（23 passed；全量 1519 pass + 3 既有紅）。

## Out of scope

- glossary dump（sibling）；translator rich 去重（sibling）；merge 閘（sibling）。

## Dependencies

- 無前置，可與 `09-06-glossary-dump-trim` 同批（不同文件：understanding.py vs prompts.py/store.py）；Staged 前半。

## Technical Notes（證據錨點，勿刪）

- 主改點 `trans_novel/pipeline/understanding.py:934-984` `_render_accumulated`：
  bible 分支 `:944-967`（chars 帶 gender `:951`、terms 已身份 only `:966`；note/rich 本就未渲染）；
  fallback 分支 `:969-984`（chars 帶 gender `:978`）。
- 回饋注入點 `:342-343` wave 快照 → `:363,371,386,401,451` analyzer 調用；檢出閘
  `trans_novel/agents/analyzer.py:550-615` `normalize_chapter_evidence` 全不動
  （LLM 輸出保護：描述欄不限長，見 `.trellis/spec/backend/llm-output-preservation.md`）。
- 空 `{}` 已知債：`.trellis/spec/backend/chapter-bible-reconcile.md §9.4`（455 行中 19 行 `  - ()`）；
  稀釋假說出處 `./HANDOFF_0906_1002.md`（ch6/11/14/15 角色掉，digest 15/15 過）。
- 實差比 PRD 字面小：note/rich 已不在渲染中，真改量 = 去 gender + 四處空條目跳過
  （bible chars/terms、fallback chars/terms；terms 無 gender 但需空跳過）。
