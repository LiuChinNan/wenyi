# Design：術語 type_primary / type_secondary 全鏈路接線

## 邊界與契約

- **SSOT**：`type_primary`（主要語義類別，受控詞表）+ `type_secondary`（受控子類型自由字串）。舊 `type` 欄位保留為**向後相容鏡像**，既有消費端（prompt 注入、報表等讀 `type` 的路徑）行為不變。
- **回退規則**（單一方向）：`type_primary` 空 → 回退 `type`；反向永不發生。`type_secondary` 無回退，空即空。

## 資料流

```
LLM (GLOSSARY_EXTRACTOR / ANALYZER)
  → parse（extractor.py / analyzer.py）     ← 新增讀取 type_primary/type_secondary + 回退
  → GlossaryTerm dataclass                  ← 新增兩欄位
  → GlossaryStore.upsert_term / from_row    ← DB 兩新欄
  → merge/refiner/orchestrator/cli 建構點   ← 透傳 existing.*，不洗掉
```

## 各層改動

### 1. `glossary/store.py`
- `GlossaryTerm` 加欄位：`type_primary: str = ""`、`type_secondary: str = ""`（放 `type` 之後，保持欄位語意相鄰）。
- `_add_column_if_missing()`：加 `self._add_col_if_missing("type_primary", "TEXT")`、`self._add_col_if_missing("type_secondary", "TEXT")`。
- `from_row`：還原兩欄（容忍列缺失——用 `"col" in row.keys()` guard，與 provenance/keep 同款寫法）。
- `upsert_term` 的 INSERT/UPDATE 欄位清單補上兩欄。
- `validate_term_input` / `validate_term_claim`：不對兩新欄設長度上限（LLM 輸出保護；glossary 僅 source/target SSOT 鍵受 64 上限約束）。

### 2. `glossary/extractor.py`（parse 端）
- `GlossaryTerm(...)` 建構處：
  ```python
  type_raw = _text(d.get("type"), "术语")
  type_primary=_text(d.get("type_primary")) or type_raw,
  type_secondary=_text(d.get("type_secondary")),
  ```

### 3. `agents/analyzer.py`
- `_TERM_FIELDS` 是否納入新欄位：先查其用途（identity 比對 vs 序列化白名單）。`_TERM_IDENTITY_FIELDS = ("target","reading","type")` **不動**（identity 變更會造成既有庫重複條目）。若 `_TERM_FIELDS` 用於 term.json 匯出/比對，則加入兩欄並同步 analyzer.py:522/544 的建構點。

### 4. 建構點透傳（保留既有值）
- `pipeline/orchestrator.py:2306,2343`：`type_primary=existing.type_primary or merged值`、同款 note。
- `cli.py:2857`（review apply split 路徑）：`type_primary=old.type_primary`、`type_secondary=old.type_secondary`。
- `glossary/refiner.py:86`：RefineSuggestion 若無新欄資訊 → 不傳（預設空字串），靠 upsert 不覆寫空值的既有語意；若 upsert 對空字串會覆寫成空，需在 upsert 或此處做「空讓位有值」。

### 5. `agents/prompts.py:478`
- 刪除舊 `"type":"地名/组织/术语。"` 指令，改為 `"type": "deprecated—輸出 type_primary 即可"`？**否**：直接移除 `type` 鍵會破壞「輸出格式契約不變」的保守性。決策：**保留 `type` 鍵但註明與 type_primary 同義（可省略），以 type_primary 為準**。extractor 端回退邏輯已保證兩種形態都能吃。
- **強化 type_primary 指令**（實證：日常物件全被泛型「術語」吃掉）：
  - 明確規則順序：命名實體 → OntoNotes 5.0 NER 類型；非 NER → 受控詞表 enum，**禁止輸出詞表外的值、禁止用 TERM/術語當 catch-all**。
  - 加 few-shot 一行範例：`如『冷蔵庫』→ ITEM(家電)、『ゼミ』→ CONCEPT(academic_term)、『渋谷』→ GPE。`
- **extractor 兜底調整**：預設值 `"术语"` 會把 LLM 未填的條目洗成泛型——改為空字串讓 absence 可見？**否**：`type` 欄位有下游消費者依賴非空。決策：保留兜底但僅作用於 `type` 鏡像欄；`type_primary` 缺失時回退 `type` 原值（含 LLM 自填的受控外值），不做 host 端詞表過濾（避免丟 LLM 輸出），品質由 prompt 契約 + 抽樣驗收把關。

### 6. term `note` 契約（prompts.py 兩處 + 歸併一處）
- `_ANALYZER_ENTITY_FIELDS` terms 條目的 `"note":""` 補填寫指令：
  > "note":"该术语本身的语义解释：它是什么、在本书中指涉什么概念/物件/设定；禁止填写角色行为、剧情事件、章节叙事；简洁单一说明，不得重复拼接。"
- `VOTE_MERGE_TERM_SYSTEM`：輸出 JSON 的 note 欄位補同一契約提示，並加一句「note 以術語語義為準歸併，劇情性證據不入 note」。
- 不動 characters 的 note 指令（已有契約且正常）。
- **不設 host 端長度上限**（LLM 輸出保護）；品質靠 prompt 契約 + 實測抽樣驗收。

## ⚠️ 既存契約衝突（規劃中發現，需主上裁決）

spec `glossary-guidelines.md §1.8.4.1`（task `08-25-glossary-extract-gates` 已落地）定義了**另一套 type 白名單 SSOT**：

- `store.py` 的 `TERM_TYPE_ORDER`（9 值中文詞表：`人物/地名/组织/术语/招式/称谓/敬称/口癖/固定表达`）+ `TERM_TYPES`
- `GLOSSARY_EXTRACTOR_SYSTEM` 的 `$term_types` 占位由 render() 注入同一來源；**禁止 prompt 內寫第二份清單**
- `validate_term_claim` 第一步把白名單外 type（如「動作」「SETING」「METAPHER」）**歸一化到 `TYPE_TERM`（术语），不 reject**

這解釋了實測亂象的另一半根因：prompt 同時存在 `$term_types`（中文 9 值）與 `type_primary`（OntoNotes + 英文 enum）**兩套競爭詞表**，LLM 混填；白名單外值又被 normalize 成「術語」→ 泛型吃掉一切。

### 方案 A（主上裁決採用，並加碼：移除舊 type 詞彙）

**主上 2026-08-26 裁決：A + 「Remove old type」。最終設計：**

1. **不新增 `type_primary` 欄位**——既有 `type` 槽位直接承載新詞表（`TERM_TYPE_PRIMARY_ORDER`：OntoNotes NER 類型 + 非 NER enum），只新增 `type_secondary` 欄。避免雙欄並存與鏡像同步。
2. **舊詞表退役**：`TERM_TYPE_ORDER` / `TYPE_TERM` / `$term_types` 注入路徑刪除或標 DEPRECATED；prompt 只注入新詞表（`$term_type_primaries` 或沿用 `$term_types` 占位名以減少 render() 改動——實作時擇一，禁止兩份清單）。
3. **LLM 輸出契約**：prompt 移除 `"type":"地名/组织/术语。"` 舊指令；terms 條目輸出 `type`（= 新詞表值）+ `type_secondary`；不再要求 `type_primary` 鍵名（避免三個名字指同一物）。extractor/analyzer parse 端：優先讀 `type_primary`（相容已跑過的 prompt 版本）、回退 `type`，值一律過白名單 normalize。
4. **normalize 預設**：白名單外值 → 歸一化到新詞表的泛型項 `TERM`（沿用 §1.8.4.1「normalize 不 reject」先例）；legacy 中文值（人物/地名/组织…）讀取時容忍不炸，新寫入一律新詞表。
5. **下游消費端**：讀 `.type` 的既有路徑（prompt 注入、報表）不需改——欄位還在、語意升級為新詞表值。

| 方案 | 取捨 |
|---|---|
| 採用：`type` 槽位就地升級為新詞表 + `type_secondary` 新欄 | 單欄單詞表，無鏡像；舊資料讀取容忍（legacy 值留存量，重跑後自然置換） |
| 否決：新增 `type_primary` 欄 + `type` 鏡像 | 雙欄雙寫，漂移風險，違「remove old type」指示 |

## Rollout / Rollback

- Rollout：加一欄 `type_secondary`（`_add_col_if_missing`），開舊庫自動升級；不需重跑翻譯管線；舊列 legacy type 值讀取容忍。
- Rollback：revert commit 即可；db 多出的 `type_secondary` 空欄無害。

## 驗證

- 單元測試覆蓋：parse 回退（type_primary/type 兩形態）、from_row 缺列 guard、upsert 往返、合併建構點不洗值、白名單外 normalize 到 TERM、假名閘門（口癖 type_secondary 白名單 + analyzer 路徑擋日文 target）。
- 實測：對新版 state 目錄重跑 glossary 抽取一章（fake 或真 provider），確認 term.json/glossary.db 出現新詞表 type + 非空 type_secondary、note 為術語語義說明。
