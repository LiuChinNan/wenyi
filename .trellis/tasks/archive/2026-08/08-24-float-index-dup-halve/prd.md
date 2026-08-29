# PRD：索引型別寬容 + 偽造索引/重複段砍半恢復

## 為什麼做（Why）

實測案例（`polish_errors.jsonl` 22:54 記錄，expected=19 got=22）：模型把一段拆成
兩份複製、偽造**中點索引 10.5** 硬塞湊數（got[11] i=10.5 與 got[12] i=11 文字完全
相同），結尾另有同文字三連重複（got[19..21]）。現行代碼把非整數 `i` 歸
`invalid_polished_item` 硬拋——但實證顯示這是段複製漂移，硬拋讓整章白跑。
主上裁定：模型結果不可信時當失敗處理，走砍半恢復。

## 要改什麼（What）

僅動 `trans_novel/agents/polisher.py` 校驗與恢復 + 測試：

1. **整數浮點寬容**：`isinstance(i, float) and i.is_integer()` → 靜默轉 `int`
   接受（JSON 數字無 int/float 語義區分，無損轉換）。
2. **真分數索引（如 10.5）**：新錯誤碼 `fractional_polished_index`（PolisherError），
   歸可恢復類——**砍半重投一次**（語義同 EmptyContentError 的 `empty_splits`
   上限 1），不走糾偏重投；單段或已砍過 → 上拋。
   其餘型別違規（缺 `i`/`text`、型別錯且非浮點整數）維持
   `invalid_polished_item` 硬拋不變。
3. **相鄰重複段偵測**（嚴格定義）：按 `i` 排序後，相鄰兩項 `text` 去空白後
   完全相同，**且對應輸入原文不同**（`sources[k] != sources[k-1]`）
   → 新錯誤碼 `duplicate_polished_item`，砍半重投一次。
   - 原文本來就相同的相鄰段 → 合法，不觸發（小說合法重複）。
   - 不做字元數門檻、不做出現次數統計、不做模糊相似度（主上裁定）。
   - `sources is None` 時無對齊依據 → 跳過此偵測（保守）。
4. 砍半比例維持 **1/2**（主上問過 2/3：token 成本兩者相同、D8 實證小批更穩，
   故不改）。

## 不做什麼（Not）

- 不加採樣參數調整（temperature/repeat_penalty 屬 vLLM 側，無實證不動）。
- 不動 Gemini provider / translator / reviewer。
- 不做模糊相似度比對（重複只比去空白後完全相等，且必須輔以原文對齊，YAGNI）。

## 驗收標準（Verify）

- `uv run pytest tests/test_polisher_modes.py -q` 全綠；全套 `uv run pytest -q` 無回歸；
  ruff 任務範圍通過。
- 行為驗收：
  - `i=10.0`（float 整數值）→ 正常接受，返回對應 text。
  - `i=10.5` → `PolisherError(reason="fractional_polished_index")`，
    批>1 時砍半各重投一次（呼叫數斷言）；成功則整批完成。
  - 相鄰兩項 text 完全相同且對應原文不同 → `reason="duplicate_polished_item"`,
    砍半路徑同上。
  - 相鄰兩項 text 相同但對應原文也相同 → 不觸發。
  - 不相鄰的重複（中間隔了其他段）→ 不觸發（只查相鄰）。
  - 缺 `i` / `i="abc"` / 缺 `text` → 仍 `invalid_polished_item` 硬拋。
  - 單段批遇分數索引/重複段 → 直接上拋；已砍過再犯 → 上拋。
