# 術語 type 全描述指南——OntoNotes 語義 + 虛構產物歸 SETTING

## Goal

術語 `type` 欄位的分類指引目前只有類型名清單、無定義，LLM 分類靠猜。本任務：
1. 為白名單全部 26 個類型寫一行描述（OntoNotes 5.0 官方語義 + 非 NER 受控定義），
   抽共用常數注入所有 type 生產者模板。
2. 新增裁決規則：**本書虛構/原創產物（書中才存在的病毒、制度、世界觀元素）→ SETTING**
   （例：`服食ウイルス` → SETTING，type_secondary 照舊 fictional_disease）。

## 背景證據（2026-08-28 實查）

- type schema 散落 **3 處各自為政**：`prompts.py:482`（_ANALYZER_ENTITY_FIELDS，
  書級+逐章共用）、`:706`（vote-merge term）、`:794`（extractor，走 `$term_types`
  既有注入點）——三處描述詳略不一。
- 白名單 SSOT：`glossary/store.py:27-40` `TERM_TYPE_PRIMARY_ORDER` **26 值**
  （OntoNotes 18：PERSON/GPE/ORG/LOCATION/FAC/LOC/WORK_OF_ART/EVENT/NORP/PRODUCT/
  LANGUAGE/DATE/TIME/CARDINAL/ORDINAL/PERCENT/MONEY/QUANTITY + 非 NER 8：
  TERM/CONCEPT/SETTING/BODY_PART/ACTION/STATE/TITLE/ITEM）。prompt 建議值全在
  白名單內（08-25 PRD 的「16 值」描述已過時，以 store.py 為準）。
- OntoNotes 5.0 官方 17 類英文定義已抓取（hanlp.hankcs.com/docs/annotations/ner/
  ontonotes.html）：PERSON=People including fictional、GPE=Countries cities states、
  LOCATION=Non-GPE locations、FACILITY=Buildings airports…、PRODUCT=Vehicles
  weapons foods (not services)、EVENT=Named hurricanes battles wars sports events、
  WORK_OF_ART=Titles of books songs 等。專案用短名（FAC/ORG/WORK_OF_ART）。
- 實料佐證：`服食ウイルス`（書中虛構病毒）被標 `TERM`+secondary `fictional_disease`
  ——歸 SETTING 更符合「世界觀元素」語義（主上裁決）。

## Requirements

- R1（共用常數）：`prompts.py` 新增 `_TERM_TYPE_GUIDE`——26 類型 × 一行描述
  （OntoNotes 類型用官方語義中文化；非 NER 類型用專案定義；每類型附書中例詞）；
  含裁決規則「本書虛構/原創產物 → SETTING」與反例（真實存在的事物不歸 SETTING）。
  模式照 `_ANALYZER_BILINGUAL_POLICY` 前例（共用常數串接進模板本體）。
- R2（注入 3 處）：`:482` analyzer fields、`:706` vote-merge、`:794` extractor
  （與既有 `$term_types` enum 注入整合，不重複兩份清單）。三處描述一律出自同一常數。
- R3（防漂移）：測試斷言 ①三處模板渲染後含 guide 关鍵內容；②guide 中出現的
  類型名 ⊆ `TERM_TYPE_PRIMARY_ORDER`（從 store.py import，防兩處漂移）。
- R4（邊界）：不動白名單本身、不動 type 閘/歸一邏輯、不動 type_secondary 機制、
  不回寫存量 glossary 既有 type（遷移另案）。

## 不做什麼

- 不改 `TERM_TYPE_PRIMARY_ORDER` 資料、不改 `review_term_verdict`/extractor 閘。
- 不做存量 glossary type 遷移。
- 不動 prompt 其他欄位（source/target/note 描述照舊）。

## 驗收標準（可觀測）

- V1：三處模板渲染（ja→zh_TW）後含 `_TERM_TYPE_GUIDE` 內容（抽測 SETTING 虛構
  規則句 + 至少 3 個類型描述句）。
- V2：防漂移測試——guide 類型名 ⊆ 白名單；三處模板皆含注入。
- V3：`uv run ruff check .` + `uv run pytest tests/` 全綠。
- V4：實書試跑抽樣層，人工複查 type 分佈（`服食ウイルス` 類虛構產物 → SETTING、
  `冷蔵庫` → ITEM、`ゼミ` → CONCEPT）。

## 落地後操作

與待跑的 12 章重析合併觀察（無需額外清檔——type 描述變更影響新析出條目）。
