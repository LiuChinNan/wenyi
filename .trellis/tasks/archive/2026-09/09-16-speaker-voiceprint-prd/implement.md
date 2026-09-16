# implement.md — Maximal payload 執行計畫

> 前置：`prd.md` + `design.md` 已 review；執行須先 `task.py start`（本檔寫完後停等 review，不自行 start）。
> 上下文讀序：本任務 `implement.jsonl` 條目 → `prd.md` → `design.md` → 本檔。

## Checklist（順序執行，前一步綠才往下）

- [ ] 0. `[VERIFY]` 調用方穿線：讀 `pipeline/understanding.py` 的 `attribute_chapter` 調用點，確認 `characters` 來源、`source_digest` / `book_synopsis` 可達路徑；若簽名需加參，在此定案並更新 design.md（不猜）。
- [ ] 1. 確定性邏輯 + 測試（可單測，非 prompt 文本）：
  - roster builder：FULL record → 去 `illustrate_reference` → 穩定序列化（含 `pragmatics` 七欄未知占位過濾，沿 `prompts.py:1366-1378` 語義）。
  - X-NER attrs 解析：與 `char_index.py:27-30` 同形，attrs 原樣保留（禁白名單硬編碼；空缺不補 null）。
  - 命令：`uv run pytest tests/test_dialog_prefill.py -q` 全綠；新增測試覆蓋 builder/parser（含 `alias-to` 有/無、空屬性省略）。
- [ ] 2. 模板改動（不寫專門單測，靠迴歸守衛）：
  - `DIALOG_ATTRIBUTION_SYSTEM` 加 attrs 契約；身份句就地改；全靜態（無批變量）。
  - `DIALOG_ATTRIBUTION_USER` 加 roster/digest/synopsis/attrs 四塊，靜態→動態排序；`render()` 新 kwarg 走 `setdefault`（沿 `prompts-conventions.md` §1）；常量內禁 `$` 佔位（§2）；JSON 示例括號內只放欄位（§9）。
  - 冒烟：`render("dialog_attribution_system"/"dialog_attribution_user", src="ja")` 無裸 `$` 殘留、身份句恰一句。
- [ ] 3. R5 preflight + split-only（host 最小改動）：
  - 發 LLM 前量測 mandatory payload；超 budget 只拆小 batch（候選段自身必留）；mandatory+單段仍超 → 中止記 chars/tokens，禁靜默回退；截斷對半拆重試語義保留（`error-handling.md`）。
- [ ] 4. A/B 證偽程序（ ch19 同批，gold ≥20 段，抽樣/標註/schema 先寫死；每條件 ≥3 次；gold 須含無 X-NER 首跑形 + 有 X-NER 二跑形，見 prd Two-pass）：
  - 記 state revision + template/model/sampling hash + 用量（`llm/base.py:53-55`、`llm/usage.py:49-62` 口徑）。
  - 指標：correct-auto 率、wrong-auto 數、false-unresolved、canonical 違約、non-dialog 誤寫、p50/p95 prompt_tokens、overflow/retry。
  - 門：B 任一新增 wrong-auto，或超 budget 且零修正 → revert B，回報（不自動留第三態）。
- [ ] 5. 全量驗證：`uv run ruff check .` + `uv run pytest -q` 全綠；`trellis-check` 一次。

## Review gates

- 每步：lint + 對應測試綠。
- 最後一步：full-scope 2.2（全部受影響包 spec Quality Check）→ `trellis-check` → 用戶 review。
- prompt 文本變更無專門單測：由 `tests/test_dialog_prefill.py` 既有迴歸守衛（§11 Tests Required）。

## Rollback points

- Step 1–2：revert builder/模板即回 A（host 寫路徑未動）。
- Step 3：preflight 獨立開關，關即回舊 batching。
- Step 4 fail：revert 全部 B 改動；state 無新形狀殘留（寫入鍵集合不變）。
- 破壞性 git 操作禁（未明確指令前禁 push/rebase/reset/clean；commit 走 Phase 3.4 流程）。
