# 呼叫點盤點與 schema 化評估（2026-08-25）

來源：@explorer 全倉掃描（20 個 `_ask_json`/`complete_json`/`complete(json_mode)` 呼叫點，現狀零 schema）。

## 本期目標：固定長度批次類

| 呼叫點 | 輸出形狀 | 等長約束 | 現有失敗處理 |
|---|---|---|---|
| `agents/polisher.py:387` | `{"polished":[{"i":int,"text":str}]}` | i 恰為 {0..n-1} | 分級恢復：整批糾偏重投 ≤2、對半拆重投、硬拋 |
| `assemble/translator.py:66` | `{"translations":[str]}` | len==n | AlignmentError → align_retry_limit+1 次 → 逐段兜底 |
| `pipeline/orchestrator.py:2803` | `{"titles":[str]}` | len==batch | log + 拋 RuntimeError |
| `agents/reviewer.py:184`（BackTranslator） | `{"backtranslations":[str]}` | len==n | default=[]；check() 長度不符跳過 |

## 後續候選（本期不做）

- reviewer footer（`reviewed_segments==n`+`complete:true` 末位鍵序語義——JSON Schema 鍵序非語義，風險大）
- review_loop 兩相協議 / review_fixer 欄位集合恰等
- analyzer 章證據白名單對齊（`additionalProperties:false` 對齊 `_CHARACTER_FIELDS`）
- glossary extractor / refiner（source PK 身份）
- nlp/refine 兩通道（tags 長度綁 N-gram 窗口）
- annotation_aligner（marked_target 為含標記自由文字，schema 收益低）

## 太自由難 schema-化

analyzer.analyze 書級散文欄位、canonicalize_sources 任意鍵 dict、vote_merge_style conflicts 任意值、rich field sub_attrs 自由子鍵、consistency `where` 自由字串。

## xgrammar 實證（@librarian 讀原始碼確認）

- `minItems/maxItems` 支援且強制：`json_schema_converter.cc` `GenerateArray` → `Repeat(min,max)`；pinned `min==max==N` = 恰好 N 項。
- 不支援關鍵字靜默忽略；vLLM 顯式 xgrammar 後端對部分關鍵字前置 400（uniqueItems/multipleOf/patternProperties 等），auto 回退 guidance。
- **禁用關鍵字清單**（本任務 schema 一律避開）：`uniqueItems`、`contains`、`minContains/maxContains`、`multipleOf`、`patternProperties`、`propertyNames`、string `format` 白名單外值、`pattern` 混 `minLength/maxLength`。
- Gemini docs 列 minItems/maxItems 為支援欄位；生成層強制執行未確認。
