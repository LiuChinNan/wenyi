# implement.md：note 樣板剝離閘（寫入端）

Parent：`.trellis/tasks/10-28-glossary-batch2`

## 前置（Gate 0 — 不通過不得寫 pattern）

1. 抽真實樣本（零 LLM）：

```bash
sqlite3 "state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All/glossary.db" \
 "select source, type, note from glossary
  where note like '%全書%' or note like '%全书%' or note like '%統一%' or note like '%统一%' or note like '%一致%'
  order by updated_at desc limit 20;"
```

```bash
sqlite3 "state/全人類が全裸で日常生活を送ることになった結果_女友達と３人でハーレム乱交三昧の日々が始まりました_All/glossary.db" \
 "select source, type, note from glossary
  where note not like '%全書%' and note not like '%全书%' and note not like '%統一%' and note not like '%统一%'
    and note not like '%一致%' and length(note) > 8
  order by updated_at desc limit 20;"
```

2. 逐條人工判定「這句該不該刪」，寫入 `research/pattern-samples.md`（表格：source / note / 判定 / 理由）。
3. **Gate 0 驗收**：40 條全數有判定；命中的 20 條裡若有任一條屬純語義句，先修 pattern 規格（回 PRD R2）再繼續。

## 步驟

### 1. 函數 + 單測（RED → GREEN）

- 在 `trans_novel/glossary/store.py` 的 `binding_of()` / `TERM_TYPE_RIGID_SET` 之後新增 `strip_note_boilerplate()`；pattern 常數與函數同址（SSOT，勿散落到 prompts.py）。
- 先寫 `tests/test_glossary.py` 的測試（A1 六個 case），確認 RED（函數不存在 → ImportError 或斷言失敗），再實作至 GREEN。

驗證：`uv run pytest tests/test_glossary.py -q`

### 2. 套用寫入端（兩處）

- `validate_term_input` 回傳改為 `replace(term, aliases=cleaned, note=strip_note_boilerplate(term.note))`（`store.py:749`）。
- `upsert_term` 入口：`manual=False` 時 `term = replace(term, note=strip_note_boilerplate(term.note))`，位置在 type 歸一之後、`BEGIN IMMEDIATE` 之前。
- 確認 `manual=True` 路徑完全豁免。

驗證：`uv run pytest tests/test_glossary.py tests/test_glossary_agents.py -q`

### 3. 寫入端行為測試（A2）

- extractor writer 寫入含樣板 note → `get_term()` 讀回無樣板句、語義句仍在。
- `manual=True` 寫入同一 note → 逐字保留。
- 既有測試若斷言 note 逐字相等且樣本含樣板句 → 該斷言屬本 child 的預期行為變更，同批更新並在 PR 說明記錄。

驗證：`uv run pytest tests/test_glossary.py -q`

### 4. 收尾

```bash
uv run pytest -q
uv run ruff check trans_novel tests
```

## 回滾點

改動 = 1 個新函數 + 2 處 `replace`，revert 單檔 `store.py` 即可；無 schema 變更、無 DB 寫入路徑以外的副作用。

## 風險清單

| 風險 | 緩解 |
|---|---|
| 過度剝離毀掉「原語:」句 → FOREIGN_LANG 條目被 `:787` 拒收 | R2 硬排除項 + A1 專測 |
| 誤刪 merge 的「統一理由」 | R2 硬排除項（含「理由」不刪）+ A1 專測 |
| 既有測試斷言 note 逐字 | Gate 0 樣本核對時一併 grep 既有斷言，預先列出受影響測試 |
| pattern 簡繁漏寫 | 兩個 class 都要求簡繁雙寫，樣本涵蓋簡體樣本（主庫與那些年庫混雜） |

## 執行記錄（2026-10-28）

三輪往返，全部由主 orchestrator 以全庫量測裁決，非風格偏好：

| 輪 | 內容 | 觸發證據 |
|---|---|---|
| 1 | 句級剝離＋寫入端套用＋渲染端遮蔽（合併 C1/C3 一條 lane） | Gate 0 的 40 條樣本 |
| 2 | ① `validate_term_input` 加 `origin != "manual"`（PRD R3.3 被上層吃掉）② P1b 補 `作`＋`譯文`（2/40 漏剝離）③ 尾端懸掛 `；` rstrip | 主 orchestrator 讀 diff＋`review_loop.py:127`→`:181` 呼叫鏈實證 |
| 3 | 句級→**子句級**＋括註深度感知＋`須`／P1d 對照表規則 | 全庫量測：句級剝空 6.3%/17.0%，子句級 1.2%/0.0% |

**未採納的提案（附理由，避免日後重提）**：

- 「括註內容不參與樣板判定」：全庫「只因括註才命中」的子句 12 條，其中 10 條改完反而把 provenance 留在 prompt（那些年 `譯文採用「自慰」（與既有對照表…一致）` 類），淨效果 2 好 10 壞 → 不做，列為 spec §22 已知殘留。
- 「P1d 擴 `存在衝突`」：`莉々子` 的「與既有對照表目標…存在衝突」是**資訊**不是樣板，剝掉會讓譯者失去衝突警示 → 不做。

**最終驗收**：目標測試 198 passed、ruff 淨；全庫量測 主庫 279 變動/13 空/殘留 0、那些年 3566/1/10（殘留皆語義句）、冪等違反 0。
