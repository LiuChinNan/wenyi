# PRD：術語 type 欄位改為 type_primary / type_secondary 受控枚舉

## 背景

`glossary.db` 的 `type` 欄為 LLM 自由生成字串（含 "XXX/ZZZ" 複合格式）。實測語料
（`state/全人類が全裸で…始まりました_All/glossary.db`，1806 列）出現 **96 個相異值**：
同概念多拼寫（術語/术语/术語/TERM/TERIM）、拼錯字（SETING/METAPHER）、中英兩套體系並存、
複合值順序不穩定（動作/外貌 vs 外貌特徵/動作）。

`prompts.py` 已處於半遷移狀態：`:477` 已定義 `type_primary`/`type_note` 新格式，
但 `:697`、`:781` 仍輸出舊的自由格式。

## 問題（有證據）

1. **dedup 破壞**：`extractor.py:110-126` 的去重簽名含 `(source, type, aliases)`，
   type 拼寫不同 → 同一術語被當多條。
2. **匯出分組失效**：`store.py:293,554` 按 `ORDER BY type, source` 排序，亂值讓分組無意義。
3. **無寫入閘門**：`store.py:316` 明示 type 不做白名單強制。
4. **prompt 三處不一致**：新舊格式並存，輸出不可預期。

## 需求

- R1：schema 增加 `type_primary`（白名單枚舉）與 `type_secondary`（受控子類型短標籤）兩欄；
  舊 `type` 欄保留唯讀相容，不再寫入新資料。
- R2：primary 枚舉 = OntoNotes 5.0 NER 子集（PERSON/ORG/LOC/EVENT/WORK_OF_ART）
  + 既有非 NER 集（TERM/CONCEPT/SETTING/BODY_PART/ACTION/STATE/TITLE/ITEM）
  + 語料證據新增（PHRASE/ONOMATOPOEIA/APPEARANCE），共 16 值。
- R3：（2026-08-25 主上決定）secondary 為自由文字，不做詞表白名單驗證；
  prompt 僅建議 snake_case 短標籤並列舉常見範例。主上已審閱受控詞表方案後否決。
- R4：存量遷移——96 個現值按 research/type-migration-mapping.md 全量映射到新欄位，
  其中 9 個 ⚠ 值需人工複核確認後才套用。
- R5：統一 prompts.py 三處 term JSON schema 為 primary/secondary 格式；
  支援 json_schema 的 provider 用 enum 語法約束 primary。
- R6：extractor dedup 簽名與 store 排序改用 `type_primary`。

## 不做

- 不改 glossary SSOT 鍵（source/target）邏輯。
- 不刪除舊 `type` 欄（唯讀相容）。
- 不引入外部本體（WordNet/FrameNet 等）作為 secondary 來源。
- 不做 gender 欄位的同類整治（另案）。

## 驗收標準（可觀測）

- V1：`select count(*) from glossary where type_primary is null or type_primary=''` = 0。
- V2：`select count(distinct type_primary) from glossary` ≤ 16。
- V3：dedup 簽名與匯出排序均不含 `type_secondary`（程式碼審查確認）——
  secondary 自由文字不影響去重與分組。
- V4：遷移前後 source+target 集合不變（無列遺失）；`note` 含被降級原值的列數 = 閘門攔截數。
- V5：`uv run ruff check .` 與 `uv run pytest tests/ -k glossary` 通過。
- V6：對照書跑一次 extract→store 流程，新寫入列的 type_primary 全部落於枚舉內。
