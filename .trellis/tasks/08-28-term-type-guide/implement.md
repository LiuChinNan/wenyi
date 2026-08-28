# Implement：執行清單

> 順序執行。回滾點：全部變更單一 commit。

## 1. 查證

- [ ] 讀 `prompts.py:482/:706/:794` 三處 type 描述現狀 + `$term_types` 供應端
      （render 側怎麼生成 enum 清單）
- [ ] 讀 `glossary/store.py:27-40` 白名單 26 值（唯一類型名來源）

## 2. `_TERM_TYPE_GUIDE` 常數

- [ ] 新增模組級常數：26 類型 × 一行描述（官方語義中文化 + 書中例詞）+
      「本書虛構/原創產物 → SETTING」裁決規則句 + TERM 禁 catch-all 警告
- [ ] 常數內不得含 `$` 占位

## 3. 注入三處

- [ ] `:482` _ANALYZER_ENTITY_FIELDS：type 欄位描述改為引用 guide（串接）
- [ ] `:706` vote-merge term：同上
- [ ] `:794` extractor：與 `$term_types` 整合（design.md 機制 2，擇一，單一事實來源）

## 4. 測試

- [ ] 三處模板渲染（ja→zh_TW）含 guide 內容（SETTING 規則句 + 例詞句）
- [ ] guide 類型名 ⊆ `TERM_TYPE_PRIMARY_ORDER`（從 store.py import 斷言）

## 5. 全量驗證

- [ ] `uv run ruff check .`
- [ ] `uv run pytest tests/`

## 6. 不做

- 白名單資料、type 閘、type_secondary、存量遷移、其他欄位描述
