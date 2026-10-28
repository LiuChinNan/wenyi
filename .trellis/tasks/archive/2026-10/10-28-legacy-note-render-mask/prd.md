# PRD：存量 note 渲染端遮蔽

Parent：`.trellis/tasks/10-28-glossary-batch2`　前置：`10-28-note-boilerplate-ingest-gate`（需其 `strip_note_boilerplate`）

## Why

新 prompt 只約束未來抽取；既有 DB 的樣板 note 仍被每輪注入。實測：

| DB | note 含「全書/統一/一致」 | 全庫 |
|---|---|---|
| 全人類…All（主庫） | 152 | 1126（13.5%） |
| 那些年_属于我的校园女神_改写 | 3071 | 4062（75.6%） |

`render_glossary`（`prompts.py:1589`）是全部 prompt 注入的**唯一渲染器**，共 9 個消費端：

`pipeline/translation.py:1345`、`assemble/translator.py:60`、`agents/review_fixer.py:129`、`agents/consistency.py:166`、`agents/consistency.py:239`、`agents/polisher.py:541`、`agents/reviewer.py:95`、`agents/translator.py:149`、`glossary/extractor.py:184`

改一處 = 覆蓋全部。相較 DB 遷移（需備份、可回滾腳本、無法回頭），渲染端遮蔽**零資料風險且可逆**——這是本 child 選渲染而非遷移的理由。

## What

- **R1**：`render_glossary` 在渲染 `备注:` 前對 `t.note` 套用 `strip_note_boilerplate()`（與 C1 同一函數，禁止第二份 pattern 清單）。
- **R2**：`note_max_len` 語義保持——**先剝離、後截斷**（截斷屬 INPUT 側許可例外，`prompts.py:1596-1598` 契約不變）。附帶效果：`extractor.py:184` 的 `note_max_len=24` 會保留更多語義內容。
- **R3**：兩段標（`GLOSSARY_RIGID_HEADER`／`GLOSSARY_ANCHOR_HEADER`）、逐 source 去重、單行格式、空集 `（暂无）` 一律不動。
- **R4**：**DB 零改動**。`glossary dump`／CSV export／人工檢視仍見原 note——本 child 只治 prompt 面，明文列為非目標。
- **R5**：pattern 常數由 `store.py` 持有並在模組層預編譯；`prompts.py` 只呼叫函數，不持有 pattern。

## Acceptance

- **A1**：存量抽樣（主庫取 10 條樣板 note）→ `render_glossary` 輸出行內無「全書/必須/統一/一致」樣板句，語義句仍在。
- **A2**：純語義 note（不含樣板）→ 渲染逐字不變（回歸防誤刪）。
- **A3**：`note_max_len` 交互測試：樣板＋語義混合 note 在 `note_max_len=24` 下輸出為「剝離後前 24 字＋…」，與未剝離版本不同且更貼近語義。
- **A4**：兩段渲染、去重、空集行為的既有測試全綠（不因本 child 改動）。
- **A5**：`uv run pytest -q` 全綠、`uv run ruff check trans_novel tests` 淨。

## 不做

- 不清洗 DB、不寫遷移腳本（已列為非目標）。
- 不改任何 prompt 模板文字。
- 不改 `note_max_len` 的預設值或截斷語義。
- 不動 `extra`／`aliases`／`target` 的渲染。
