# PRD: editor-notes `--clear` 強制清註記重跑

## Why（問題）

偵測端決定論性（同 prompt → 同候選）造成系統性缺口：**既有註記段一旦偵測不再提出，
無任何機制 revisit**。實證（ch12，10-29 三連 run）：segs 15/21/74 穩定不被提出 →
4 條契約違反的舊生理註記（Cooper 韌帶／副交感／不應期）永久殘留；「全書重跑自然覆蓋」
已被證偽（同 prompt 同結果）。主上當下裁定「接受殘留」，隨後要求補 `--clear`：
**強制清除範圍內既有註記、整個回爐**，讓舊資料／換 preset 後能徹底重來。

## What（改什麼）

1. CLI `editor-notes` 新增 `--clear`（清除後重跑）與 `--yes`（跨過確認閘）。
2. **確認閘（數量提示）**：`--clear` 未帶 `--yes` 時 = dry-run：只統計將被清的註記
   （總數＋逐 kind），零 LLM 呼叫、零狀態變更，列印後退出並提示補 `--yes`。
   計數含 All.epub 的 5 條付費 legacy 註記（同 kind 無法機械辨識，靠數量提示保護）。
3. `--clear --yes`：先把範圍內**啟用 kind** 的既有註記清除（逐章、主線程、
   `editor_notes_cleared` 事件帶計數），再照常跑偵測＋生成。
4. 非啟用 kind 的註記一律保留（對齊既有「降級不刪」規則）。
5. 摘要新增 `notes_cleared`（與 clear 預覽的 `clear_preview`）。

## 不做

- 不做 `--keep-legacy` 機械辨識（主上選數量提示＋`--yes` 閘）。
- 不改偵測/生成 prompt、判準、三閘、渲染端。
- 不動主流程 hook（translate/review 內嵌註記步驟預設 `clear=False`，行為不變）。
- 不為 prompt 加測試；只為確定性邏輯（計數/清除/閘）寫測試。

## 邊界與風險

- **先清後跑 = 明示資料損失**：清除後若生成失敗（provider 掛），該章註記不會自動回復
  （P0「生成失敗不清已付費註記」只保護**非 clear** 路徑；clear 是用戶明示意圖，
  由 `--yes` 閘承擔）。此語義必須寫進 help 文案與 spec。
- 清除只動 `Segment.meta["editor_notes"]`，正文/其他 meta 不動。
- 全書 `--clear --yes` 成本 ≈ 首次全書註記（重生成全部）。
- 冪等語義微調：clear run 的「本輪候選段」範圍擴大＝全部段先清、候選段重新生成；
  非候選段結果＝無註記（偵測判定不落註記，如 ch12 segs 15/21/74）。

## Acceptance（可觀測驗收）

1. `editor-notes <book> --chapter 12 --clear`（無 `--yes`）→ 列印既有 14 條
   （lang 2／literary 4／coach 6／supplement 2）與提示；`llm_request_logs.jsonl`
   無新增条目；ch12.json 位元組不變。
2. 同命令加 `--yes` → 舊 14 條全清、按新契約重生；`editor_notes_cleared` 事件存在
   且計數=14；重生後 segs 15/21/74 不再帶舊生理註記（無註記或新契約註記皆合格）。
3. 非啟用 kind 註記在 `--clear --yes` 後保留（單測覆蓋）。
4. 預設路徑（無 `--clear`）行為逐字不變：既有 run 測試全綠。
5. `uv run pytest -q` 全綠＋`uv run ruff check` 綠。

## 實測結果（2026-10-29，ch12 真書）

- 預覽閘：`--chapter 12 --clear` → 列 14 條（lang 2／literary 4／coach 6／supplement 2）；
  `llm_request_logs.jsonl` 行數不變（0 呼叫）；`ch12.json` 與 clear 前**逐字相同**（cmp）。
- `--clear --yes` → `editor_notes_cleared` total=14、by_kind 四 kind 齊；重生 4 條
  （coach seg1/seg3、supplement seg1/seg14），**禁詞殘留 0**（Cooper 韌帶／副交感／
  不應期／骨盆神經全消失）→ 驗收 2 成立。
- 密度警告（使用須知）：單次 `--clear --yes` 只產出**本輪偵測提出的**註記（ch12 14→4）。
  既有 14 條是多次 run 累積的結果（非候選段舊註保留）。要恢復密度：`--clear --yes`
  之後再跑不带 clear 的 run 逐步累積。
- 順帶觀察（本任務範圍外）：註記文字存在**簡體字混入**（节奏／反复／接纳／于），
  clear 前 13/14 條既有註記同樣有此現象 → 非 clear 造成，屬生成端字形純化待辦。
- 回歸：`uv run pytest -q` 2326 passed / 12 skipped；`ruff check` 綠；
  editor-notes 單測 15 條（新增 3：預覽閘、clear 無候選也清、非 clear 路徑 notes_cleared=0）。
