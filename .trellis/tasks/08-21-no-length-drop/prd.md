# PRD — 禁止因長度丟棄 LLM 輸出（除 glossary SSOT 鍵）

## Why（為什麼做）
LLM 呼叫昂貴，其產出不該因長度被丟棄。實證：逐章角色分析 21 章中 19 章 `characters` 全空
（`character.json` + `events.jsonl` 證實 LLM 實際有回傳有效 JSON，係被准入闸丟棄）。
根因：`analyzer.normalize_chapter_evidence` 的 `_valid_claim` 把 glossary 的
`_MAX_TERM_LEN=64` SSOT 鍵約束，誤用到全部標量欄位（含 `note`/`age`/`sexual_*`/
`style_note` 等描述值），任一欄位超長即丟整條角色。書級 `analyze()` 無此閘 → 看似
「成功」，造成「逐章失敗 / 書級成功」的錯覺。

主上 2026-08-21 定案原則：**除 `trans_novel/glossary/store.py` 外，任何模組不得因長度
丟棄 LLM 回傳資料。** glossary 的長度上限僅約束 `source`/`target` 這兩個 SSOT 鍵，是許可例外。

## What（改什麼）
1. `trans_novel/agents/analyzer.py`
   - `_valid_claim`（~:75）：移除 `len(field) > _MAX_TERM_LEN` 長度判斷，僅保留
     source 字面命中章源文（防捏造）+ 控制字符（防注入）+ 巢狀結構遞歸控制字符校驗。
   - `normalize_chapter_evidence`（~:180）：`style_note` 不再因長度清空，僅因控制字符清空。
   - 移除已無用的 `_MAX_TERM_LEN = 64`（:18）並更新相關 docstring / 註釋。
2. `tests/test_glossary_agents.py`（~:153-164）：原 `test_normalize_chapter_evidence_overlength_dropped`
   斷言「超長 target 被丟」已過時 → 改為斷言「超長欄位被保留」，並補「控制字符仍丟棄」測試。
3. 文檔（主上要求「加入 spec & AGENTS.md」）：
   - 新增 `.trellis/spec/backend/llm-output-preservation.md`，並在 `index.md` Guidelines
     Index 表補一行。
   - `AGENTS.md` 末尾新增 `LLM-OUTPUT-PRESERVATION` 區塊（置於受管 block 之外，避免被
     `trellis update` 覆寫）。

## Don't（不做什麼）
- **不**動 `glossary/store.py:296-307` 的長度閘（SSOT 鍵約束，許可例外）。
- **不**動「截斷餵給 LLM 的 INPUT」的 `[:N]`（analyzer.py:302、synopsis.py:31 等）：
  那是限制輸入 token，非丟棄輸出；改它們反而增成本，與「LLM 貴」自相矛盾。
- **不**動 `review_loop.py:470-471` 的計數上限：那是 count cap 非 length cap，且防
  review 爆炸，屬獨立考量；僅標注，不擅改（待主上另裁）。
- 不新增與本次無關的重構。

## Verify（怎麼驗收）
1. 對 `events.jsonl` 中 21 條逐章原始 LLM 輸出重跑 `normalize_chapter_evidence`
   （修復後函式），預期各章 `characters` 非空（對比修復前 19/21 空）。
   命令：`uv run python -c "..."`（見 implement.md）。
2. `uv run pytest tests/test_glossary_agents.py -k normalize` 全綠。
3. `uv run ruff check trans_novel/agents/analyzer.py tests/test_glossary_agents.py` 全綠。
4. `uv run ruff check .` 無新錯（line-length 100；E501 豁免中文 prompt）。
