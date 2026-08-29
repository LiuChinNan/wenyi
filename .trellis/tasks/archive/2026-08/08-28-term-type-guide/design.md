# Design：_TERM_TYPE_GUIDE 共用常數

## 邊界

只動 prompt 文本（type 欄位指引）；不動白名單資料、閘、歸一邏輯、其他欄位描述。

## 機制

1. **共用常數模式**（照 `_ANALYZER_BILINGUAL_POLICY` 前例，prompts-conventions §5）：
   `_TERM_TYPE_GUIDE` 為模組級字串常數，Python 串接進三個模板本體，
   `render()` 單趟替換照常工作。常數內**不得含 `$` 占位**（注入值規則）。
2. **extractor 整合**：`:794` 的 type 描述走 `$term_types` 變數（enum 清單由
   render 側注入）。整合方式二擇一（實作時以現有 `$term_types` 供應端為準）：
   - a) `$term_types` 供應端改為輸出 `_TERM_TYPE_GUIDE` 內容；
   - b) type 欄位描述串接 `_TERM_TYPE_GUIDE`、`$term_types` 僅留 enum 短清單。
   原則：**單一事實來源**，不得兩份清單並存。
3. **描述撰寫原則**：
   - OntoNotes 18 類：官方英文語義中文化（PERSON=人含虛構人物、GPE=國家都市州、
     LOCATION=非 GPE 地理、FAC=建築設施、ORG=組織機構、PRODUCT=產品載具食品、
     EVENT=命名事件、WORK_OF_ART=作品名、NORP=民族宗教政治群體、LANGUAGE=語言、
     DATE/TIME/CARDINAL/ORDINAL/PERCENT/MONEY/QUANTITY=時間數量值）；
     LOC 與 GPE/LOCATION 並存的取捨照白名單現狀（不刪不改）。
   - 非 NER 8 類：TERM=泛型兜底（**禁 catch-all**，能更精確就精確）、
     CONCEPT=抽象概念/制度/學術領域、SETTING=世界觀設定/**本書虛構原創產物**、
     BODY_PART=身體部位、ACTION=動作行為、STATE=狀態、TITLE=稱謂頭銜、
     ITEM=物品器具家電。
   - 每類型附書中例詞（從本書語料：服食ウイルス→SETTING、冷蔵庫→ITEM、
     ゼミ→CONCEPT、渋谷→GPE…）。
   - 裁決規則句：本書虛構/原創產物（書中才存在的病毒、制度、規則、世界觀元素）
     → SETTING；真實世界存在的事物不歸 SETTING。
4. **token 預算**：26 行 ≈ 400–600 tok × 三處模板；type 驅動 glossary 分組/匯出，
   品質收益 > 成本。

## 風險

| 風險 | 緩解 |
|---|---|
| 三處模板漂移（改一漏二） | R3 防漂移測試：三處渲染皆含 guide；guide 類型名 ⊆ 白名單（import SSOT） |
| prompt 增長推高 thinking 燒盡機率 | type 指引屬 system 常駐；燒盡已有 llm_ask_fallback 遙測可觀測；若復發按既定旋鈕處理 |
| 存量 glossary type 與新指引不一致 | 明確 out-of-scope（遷移另案）；新析出條目才套新指引 |

## 回滾

單一 commit；`git revert` 即回原狀。
