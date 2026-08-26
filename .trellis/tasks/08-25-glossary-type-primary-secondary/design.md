# Design：type_primary / type_secondary 受控枚舉

## 邊界與資料流

```
LLM (extract/refine prompts)
  → json_schema enum 約束 primary（provider 支援時）
  → extractor.py 解析
  → store.py 寫入閘門：primary 白名單 / secondary 詞表驗證，違規降級不丟資料
  → glossary.db（新欄 type_primary, type_secondary；舊 type 唯讀）
  → resolver / 匯出 / dedup 全部改讀 type_primary
```

## 契約

### PRIMARY 枚舉（16 值，寫死於 `store.py` 常數）

- OntoNotes 5.0 NER 子集：`PERSON ORG LOC EVENT WORK_OF_ART`
- 既有非 NER 集（prompts.py:477 已有）：`TERM CONCEPT SETTING BODY_PART ACTION STATE TITLE ITEM`
- 語料證據新增：`PHRASE`(743列) `ONOMATOPOEIA`(75列) `APPEARANCE`(31列)

選擇 OntoNotes 5.0 的理由 [KNOWN]：命名實體粗粒度分類的事實標準，
prompt 已在 :477 引用，無需新發明。非命名實體（術語/動作/擬聲等）NER 不覆蓋，
故保留自有固定集。

### SECONDARY：自由文字（2026-08-25 主上決定）

**不做受控詞表、不做寫入閘門。** 主上審閱封閉詞表方案後否決，secondary 維持自由文字。

- prompt 僅建議：snake_case 短標籤、列舉常見範例（sexual_act, clothing, fictional_disease…），
  「無合適則留空字串」
- 不定義 `_SECONDARY_TYPES` 常數，不驗證
- 隔離措施：dedup 簽名與匯出排序只用 `type_primary`（見下節），
  secondary 亂值不影響去重/分組——核心問題由 primary 白名單解決

> 決策軌跡：原設計為 31 種子受控詞表 + 閘門降級（見 research/type-migration-mapping.md
> 的 secondary 種子段，保留作 prompt 範例素材）。主上認定自由文字即可，LEGACY。

### 寫入閘門（僅 primary；對齊 LLM 輸出保護原則）

```python
if term.type_primary not in _PRIMARY_TYPES:
    term.note = _merge_note(term.note, f"[type降級] primary={term.type_primary!r} secondary={term.type_secondary!r}")
    term.type_primary = TYPE_TERM          # fallback TERM
    term.type_secondary = ""               # 連同降級，避免殘留錯配子類
```

原值進 `note`，不靜默丟棄；閘門攔截計數可觀測（驗收 V4）。
secondary 不驗證（主上決定）。

### Schema 變更

- `_add_col_if_missing("type_primary","TEXT")`、`_add_col_if_missing("type_secondary","TEXT")`
  （沿用 store.py:232 既有模式，零破壞遷移）
- 舊 `type` 欄停止寫入；讀取端 fallback：`type_primary or legacy_map(type) or TYPE_TERM`

### Dedup 簽名與排序

- `extractor.py:110-126`：`(source, type, aliases)` → `(source, type_primary, aliases)`
- `store.py:293,554`：`ORDER BY type_primary, source`
- `analyzer.py:58` 投票 identity：`type` → `type_primary`

### 全仓觸點（詳見 research/touchpoint-inventory.md）

- `_SOURCE_ONLY_TYPES`（store.py:23-30,151）：舊中文常數成員判斷 →
  改為新枚舉集 `{TITLE, PHRASE}` 等價映射（称谓/敬称→TITLE、口癖/固定表达→PHRASE）
- `render_glossary`（prompts.py:1035）：prompt 顯示改用 `type_primary`，
  影響 reviewer/polisher/consistency/review_fixer/translator 六個消費端
- `refiner.py apply()`：插入改帶新欄位，不再寫死預設
- `cli.py:2373,2574` 顯示、`:2441` set --field 白名單：加 type_primary/type_secondary
- `runstore.py` term.json：dict 直通，新欄自動隨行，免改
- **現狀 bug 順手修**：`analyzer.py:38` 白名單丟棄 LLM 已輸出的 type_primary——
  本任務完成後此浪費自然消除

## Prompts 統一

三處改為同一 JSON 形狀（以 :477 為基準）：
- `:477` 保留，`type_note` 更名語義對齊 `type_secondary`（或沿用鍵名，見 implement 決策點）
- `:697`、`:781` 換成 `"type_primary": "<enum>", "type_secondary": "<受控詞表|空>"`
- provider 支援 json_schema 時，primary 用 `"enum":[...]` 生成期約束
  （`llm/providers/_openai_compatible.py:78` 已有此能力路徑）

## 遷移

一次性腳本（放 `scripts/` 或 task research 附帶）：
1. 讀全表 → 按 research/type-migration-mapping.md 映射
2. ⚠ 9 值先輸出複核報告，人工確認後才寫入
3. 寫入走同一寫入閘門（遷移即閘門的第一個真實測試）
4. dry-run 模式預設開啟，輸出 diff 統計後才實寫

## 取捨

- **雙欄並存 vs 直接改 type 欄**：選並存。舊欄唯讀保留回滾路徑；成本僅儲存空間。
- **secondary 受控 vs 自由**：主上裁定自由文字。代價：secondary 可能重現拼寫亂象；
  對沖：dedup/排序只用 primary，亂值被隔離在展示層。
- **json_schema enum vs 純 prompt 約束**：兩者都做。schema enum 擋住支援的 provider，
  閘門兜底不支援的。

## 回滾

新欄位為加欄遷移，回滾 = 停止寫入新欄 + 讀取端恢復 fallback 到舊 `type`；
無破壞性操作。遷移腳本執行前自動備份 glossary.db（時間戳 copy）。
