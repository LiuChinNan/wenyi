# 設計：FOREIGN_LANG 外國語抽取類型

## 邊界（改動範圍）

- `trans_novel/glossary/store.py`：`TERM_TYPE_PRIMARY_ORDER` 加 `FOREIGN_LANG`（26→27），`TERM_TYPE_PRIMARY_SET` 自動派生。
- `trans_novel/agents/prompts.py`：
  - `_TERM_TYPE_GUIDE` 加 `FOREIGN_LANG` 行（語義 + 例詞）。
  - `GLOSSARY_EXTRACTOR_SYSTEM` 加「外國語」抽取段（單獨一類、標原文語言+原字、target 掛書級 scope、收錄門檻）。
  - `render()` 加 `$aging`、`$gene` 兩個 `setdefault`（預設空串）。
- `trans_novel/glossary/extractor.py`：**不改**——type 值經 `extract()` 讀取（`type_primary` 或 `type`，extractor.py:191），白名單外自動歸一；新類型入白名單後自動流通。

## 資料流

```
LLM 回傳 type_primary=FOREIGN_LANG
  → extractor.extract 讀取（extractor.py:191）
  → validate_term_claim（writer=extractor）→ _normalize_term_type
  → FOREIGN_LANG 已入白名單 → 保留（不再降級 TERM）
  → upsert_term 入 glossary.db SSOT
```

## 外國語抽取段設計（prompts.py）

放在 `GLOSSARY_EXTRACTOR_SYSTEM` 的「必須抽取」清單，作為**第 4 類**（既有 1 專有實體 / 2 稱呼變體 / 3 固定表達）：

```
4. 外國語（單獨一類）：源文中出現的外國語——
   (a) $src_label 原文直出的外語（如正文直接寫英文/法文詞）；
   (b) 經 $src_label 文字轉寫的外國語（如片假名轉寫：オナニー=英文 onanism、フリーター=英文 freeter）。
   每條須標明：原文語言（英文/法文…）+ 具體原字（進 note）。
   target 不得直譯原文外語：依當地語言（如日文）轉化後的語義定譯；
   target 推導掛書級 scope 變數（$aging 年齡演變、$gene 基因/種族 scope），不硬編碼。
   收錄門檻：只收「譯者需要裁決」（前後譯名一致性）的外國語；
   常見片假名外語（マンション/コンビニ）不收，防炸量。
```

- 依 `prompts-conventions §8`：此段指令文本放在 JSON 示例收尾 `}` **之後**，不進花括號內。
- 依 `prompts-conventions §9`（Qwen3.5-27B 需可模仿具體值）：外國語 JSON 示例用具體例值（如 `{"source":"オナニー","target":"自慰","type":"FOREIGN_LANG","note":"英文 onanism 的片假名轉寫"}`），不用抽象佔位。

## 書級 scope 變數（$aging / $gene）

- 依 `prompts-conventions §2`（safe_substitute 單遍）：`$aging`、`$gene` 以 `render()` 的 `setdefault` 注入為**已解析具體字串**（預設空串），值內不得再含 `$` 佔位。
- 語意：target 推導掛到書級 scope（年齡演變 / 基因種族），使外國語 target 隨書級脈絡定譯，不硬編碼直譯原文。
- 預設空串時，外國語段退化為「依當地語言轉化語義定譯」，不影響既有輸出（向後兼容）。

## 取捨（geju / goudi / razor）

- **geju（拔高）**：外國語升為一級類型（`FOREIGN_LANG`），而非僅 `type_secondary` 細分——符合主上「單獨一類 extract」裁示。
- **goudi（落地最小可行）**：只改 3 處（store 白名單 + guide + extractor prompt + render 兩個 setdefault）；跑 `pytest -k glossary` 驗證。不新增 DB 欄位、不建 record class、不建獨立 renderer（glossary-guidelines §3 駁回範圍）。
- **razor（剃刀）**：原文語言+原字進 `note`（Q1 定案，不新增 `origin_language`/`origin_word` 欄位）；收錄門檻=裁決需求（防炸量）；`$aging`/`$gene` 預設空串、向後兼容，不強製書級 scope 注入管線。
- **對抗性審查**：
  - 過抽風險：「外國語」若成寬泛類會把常見片假名外語全抽（マンション/コンビニ）→ 用「裁決需求」門檻擋住。
  - `safe_substitute` 單遍殘留：`$aging`/`$gene` 以 setdefault 值注入，值內無 `$` 佔位，`render(src="ja")` 無裸佔位殘留。
  - JSON 示例畸形：外國語指令放 `}` 之後，花括號內只放欄位。
  - 白名單漂移：改 `TERM_TYPE_PRIMARY_ORDER` 一處，`test_term_type_guide.py` 斷言 guide 類型 ⊆ 白名單 + 三處模板注入。

## 回滾

- 回滾 = 還原 `store.py`（`FOREIGN_LANG` 移出白名單）+ 還原 `prompts.py`（guide 行 + extractor 段 + 兩個 setdefault）。
- 已入庫的 `FOREIGN_LANG` 條目在回滾後會被 `_normalize_term_type` 歸一回 `TERM`（白名單外），不炸庫。
