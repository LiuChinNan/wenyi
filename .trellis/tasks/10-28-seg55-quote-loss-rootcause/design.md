# Design: 確定性補引號（A）+ 偵測計數（C）

## 邊界

- 改 `trans_novel/postprocess/punct.py`、3 個 postprocess 呼叫點（`pipeline/translation.py:737`、
  `pipeline/annotations.py:210`、`pipeline/docx_styles.py:189`）、`tests/test_newfeatures.py`。
- spec：`prompts-conventions.md` §25 擴充補引號契約；新增 `llm-io-forensics.md`（法證對位法）。
- 本輪**不改寫 `state/` 歷史語料**（規則上線後重跑屬另案，需批准）。

## 決策（R2 裁決 ＝ A+C）

**選 A+C**：postprocess 級確定性補引號＋修復計數回報。
**否決 B（重譯 254 段）**：燒 LLM、會變動措辭需重新審，且不保證不合規不再發生；留作 A 覆蓋不足時的退路。
**否決「只偵測不修」**：讀者的對話/敘述難分辨問題不解決。
**否決行內詞語級自動補**（源文 `、「恋バナ」` 型）：插入點需語義對位，錯誤成本高；實測此型全書僅 1 段，YAGNI。

## 契約

### 1. 觸發條件（三個都成立才補）

1. **邏輯段源文**為整段對話：`source.strip().startswith("「") and source.strip().endswith("」")`
   （源文含未配對引號、或行內詞語級 → 不觸發）
2. **譯文完全沒有任何引號字形**：`「」『』“”‘’"` 全部缺席（實測陷阱：必須測全集合，
   只測左引號會把 `‘’`/`」`-only 誤判為漏失）
3. 該邏輯段非純空譯文

**動作**：`target → 「target」`，只加首尾字元，**不刪不改**既有內容（LLM 輸出保護原則）。

### 2. API（向後相容）

```python
def restore_missing_dialogue_quotes(target: str, source: str) -> tuple[str, bool]
    # 回 (新譯文, 是否有補)；不碰 postprocess 之外的字元
def count_missing_dialogue_quotes(texts: Sequence[str], sources: Sequence[str]) -> int
    # 純偵測：回符合觸發條件的段數（供 C 的計數回報，不做修改）
def normalize_zh_segments(texts, continuations=None, sources=None) -> list[str]
    # 新增 sources（選填、與 texts 等長）；sources=None 時行為與現行完全相同
    # 補引號在標點規範化「之前」做，讓標點規則照常處理整段
```

長度不符 → `ValueError`（與既有 `continuations` 同一契約）。

### 3. 續段（cont）處理

與既有狀態機同組：以 `cont=True` 歸屬同一邏輯段，源文取該組 source 串接判定，
`「` 補在組內首段、`」` 補在組內末段。實測語料 254 段全為 `cont=False`，
但續段支援不可省（同一段被切開時會補錯位置）。

### 4. 偵測回報（C）

呼叫端在章末標點规范化後取 `count_missing_dialogue_quotes(...)` 的**修復前**計數，
寫入該書既有 per-book 事件日誌（與 `llm_truncated` 同管道），事件名
`punct_dialogue_quotes_restored`，欄位 `{chapter, candidates, repaired}`。
判讀：新書該計數應趨近 0；非 0 即代表翻譯端不合規仍在發生（gate 語義，不是錯誤）。

### 5. 與 10-27 zh_TW 規則的關係

互補不衝突：10-27 負責「已有引號的字形收斂為 「」」；本任務負責「完全沒引號的對話段補回」。
順序：先補（本契約）→ 再做標點規範化（既有）。

## 風險與代價

- 源文是直接引語、譯文刻意改成間接陳述的段，會被補上引號（語氣略變）。實測此類無法由形狀排除，
  以事件計數＋抽樣核對把關；選 B 才能完全避免。
- 規則只認 `「…」` 完整外殼：源文 `「…」他说` 型（引號後還有敘述）不補，保守不漏補。

## Rollback

單次 commit 內 revert 即回滾；無 state 遷移、無 schema 變更。語料未重跑 → 線上語料不受影響。
