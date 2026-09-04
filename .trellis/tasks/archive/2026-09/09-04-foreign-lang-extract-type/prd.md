# 新增 FOREIGN_LANG 外國語抽取類型

## Goal

在 glossary 抽取器（`GLOSSARY_EXTRACTOR_SYSTEM`）新增一個**獨立的外國語抽取類**：把源文中出現的外國語（無論是 `$src_label` 原文直出的外語，還是經 `$src_label` 文字轉寫/片假名轉寫的外語）單獨成類抽出，標明原文語言（英文/法文…）與具體原字，並配合原文語境推導 target——**不得直接直譯原文外語**，因為當地語言（如日文）已把該外語轉化為本地語義。

## Background（證據）

- `state/全人類…/term.json` 已 ad-hoc 抽出外國語：`オナニー`（note「英文 onanism 的片假名轉寫」）、`フリーター`（「英文 freeter 的片假名轉寫」）、`ボッキマン`（「ボキ+マン」）。目前沒有獨立類型，靠 note 手動標。
- 26 類型白名單 SSOT 在 `store.py:26-33`（`TERM_TYPE_PRIMARY_ORDER`）；`store.py:24`「白名單外歸一到 TYPE_TERM」——新類型不進白名單會被 `validate_term_claim` 靜默降級成 TERM。

## Requirements

1. **新增 primary 類型 `FOREIGN_LANG`**：`store.py` 的 `TERM_TYPE_PRIMARY_ORDER` 加入 `FOREIGN_LANG`（26→27），並同步 `TERM_TYPE_PRIMARY_SET`（自動派生）。
2. **`_TERM_TYPE_GUIDE`**（`prompts.py:480-500`）新增 `FOREIGN_LANG` 一行：語義 + 例詞（如「英文/法文等外語在源文的直出或片假名轉寫，需標明原文語言與原字」）。
3. **`GLOSSARY_EXTRACTOR_SYSTEM`**（`prompts.py:822-854`）新增「外國語」抽取段：
   - 單獨一類抽出：源文直出的外語 + 經 `$src_label` 轉寫的外語。
   - 每條標明：原文語言（英文/法文…）+ 具體原字（進 `note`，不新增欄位——Q1 定案）。
   - **target 不得直譯原文外語**：依當地語言（如日文）轉化後的語義定譯；target 推導掛到**書級 scope 變數**（`$aging` 年齡演變 scope、`$gene` 基因/種族 scope），不硬編碼。
   - **收錄門檻**（Q3）：只收「譯者需要裁決」（前後譯名一致性）的外國語；常見片假名外語（マンション、コンビニ）不收，防炸量。
4. **book-scope 變數**：`render()` 新增 `$aging`、`$gene` 兩個 `setdefault`（預設空串），供 `GLOSSARY_EXTRACTOR_SYSTEM` 的 `$aging`/`$gene` 佔位引用（依 prompts-conventions §2 單遍規則，以 setdefault 值注入，值內不得再含 `$` 佔位）。

## Constraints

- 遵守 `llm-output-preservation`：除 `glossary/store.py` 的 `_MAX_TERM_LEN=64` SSOT 鍵例外外，不得因長度丟棄 LLM 回傳。
- 遵守 `prompts-conventions §8`：JSON 示例花括號內只放欄位；外國語指令文本放收尾 `}` 之後。
- 遵守 `glossary-guidelines §1.8.4.1`：白名單擴充只改 `store.py` 一處，同步 `TERM_TYPE_PRIMARY_SET`，跑 `pytest tests/ -k glossary`。
- 遵守 `prompts-conventions §3`：persona 身份句保持恰好 1 句，不新增身份塊。

## Acceptance Criteria

- [ ] `FOREIGN_LANG` 已入 `TERM_TYPE_PRIMARY_ORDER`（白名單 27 類型），`TERM_TYPE_PRIMARY_SET` 同步。
- [ ] `_TERM_TYPE_GUIDE` 含 `FOREIGN_LANG` 行；`tests/test_term_type_guide.py` 防漂移測試綠（guide 類型名 ⊆ `TERM_TYPE_PRIMARY_ORDER`，三處模板皆含注入）。
- [ ] `GLOSSARY_EXTRACTOR_SYSTEM` 含「外國語」抽取段（單獨一類、標原文語言+原字、target 掛 `$aging`/`$gene` 書級 scope、收錄門檻）。
- [ ] `render()` 註冊 `$aging`、`$gene`（預設空串），`render(name, src="ja")` 無裸佔位殘留（prompts-conventions §2 驗證）。
- [ ] `ruff check` + `pytest tests/ -k glossary` 全綠。
- [ ]（可選）對該書 state 重跑 extractor，確認外國語條目現被歸類為 `FOREIGN_LANG`。

## Notes

- 關鍵決策（主上 2026-09-04 定案）：A（新增 primary 類型）；原文語言+原字進 `note`（不新增欄位）；target 掛書級 scope 變數 `$aging`/`$gene`；收錄門檻=裁決需求。
