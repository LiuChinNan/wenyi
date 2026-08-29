# 修復分析師/歸併 prompt 語言漂移：描述欄位日文混入，應為台灣繁體中文

## 背景與證據

實測 `state/全人類が…_All/`（target_lang=zh_TW）：

- 逐章證據（`chapters/chN.json` → `meta.chapter_analysis`）描述性欄位混入日文散文：
  全書合計假名 10139 / 中文 28840（26%）；最嚴重 ch5（54%）、ch13（52%）。
- 歸併後 `character.json` rich bible：假名 4764 / 中文 14829（24%）。
- `term.json`：407 條中 43 條 target 含日文（如 `リモコン→テレビリモコン`）。
- 下游危害：merged rich bible 經 `render_rich_side_info` 注入每章翻譯 prompt。

根因（已查證）：

1. `_ANALYZER_FILL_RULE` 只有一句語言約束、埋在 user prompt 尾端，
   對抗日文主導輸入（原文 + known_context + schema 混英文說明）力道不足。
2. MAJOR VOTING 歸併語言盲：同義中日兩版被當不同候選值計票，
   日文版可靠多數票勝出——投票機制放大上游漂移。
3. `_ANALYZER_ENTITY_FIELDS` 內部分欄位說明為英文
   （sexual_desire_and_arousal 子欄位、illustrate_reference 範例），語言訊號混亂。

## Requirements

改動集中在 `trans_novel/agents/prompts.py`（純 prompt 工程，零管線邏輯變更）：

- R1 強化 `_ANALYZER_FILL_RULE`：明確雙語政策——所有描述性欄位一律以流利的
  `$tgt_label` 散文書寫；僅 `source`/`reading`/原文引句可用 `$src_label` 原文；
  禁止以 `$src_label` 書寫描述性內容。使用 `$src_label`/`$tgt_label` 占位符，
  不得硬編碼「日文」「台灣繁體中文」字樣。
- R2 投票歸併裁決規則：在 `VOTE_MERGE_CHARACTER_SYSTEM`、`VOTE_MERGE_TERM_SYSTEM`
  （及高熵路徑 `MERGE_CHARACTER_SYSTEM` 如適用）加入語言裁決規則——
  同義候選值存在 `$tgt_label` 版本時優先取用或改寫為 `$tgt_label`；
  不得因多數票輸出 `$src_label` 散文。同樣只用占位符。
- R3 `_ANALYZER_ENTITY_FIELDS` 中英文欄位說明改寫為中文
  （保留欄位語義一字不丟；`$tgt_label` 占位符照舊）。
- R4 不加任何語言丟棄閘／不改 `normalize_chapter_evidence`
  （守 LLM 輸出保護原則 `.trellis/spec/backend/llm-output-preservation.md`）。
- R5 存量修復（重跑歸併階段）屬操作步驟，不在本次代碼範圍；PRD 僅記錄後續指令。

## 不做什麼

- 不改 analyzer.py / orchestrator.py / runstore.py 邏輯。
- 不做語言檢測丟棄、不截斷、不新增校驗閘。
- 不動 glossary SSOT 鍵長度例外。
- 不批量重跑 state（另行操作）。

## Acceptance Criteria

- [ ] `prompts.py` 中新增/改寫的約束文本全部使用 `$src_label`/`$tgt_label` 占位符，
      無硬編碼語言名（grep 驗證）。
- [ ] `python3 -c "from trans_novel.agents import prompts"` 可導入無錯；
      `prompts.render("analyzer_chapter_system", src="ja", tgt="zh_TW")` 渲染結果
      含「台灣繁體中文」且不含殘留 `$` 占位符。
- [ ] 渲染 `merge_character_system`、`vote_merge_character_system`、
      `vote_merge_term_system`、`analyzer_chapter_system`、`analyzer_user` 五個模板，
      輸出均含強化後的雙語政策文本。
- [ ] `ruff check trans_novel/agents/prompts.py` 通過。
- [ ] 相關 pytest（若有 prompts 測試）通過。
