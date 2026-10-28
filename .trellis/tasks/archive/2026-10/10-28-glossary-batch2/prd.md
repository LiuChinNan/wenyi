# PRD：Glossary 第二批（parent）

## Why

第一批 `669765c`（約束分級 binding）修的是 **prompt 面**：段標分級、`TARGET_ZH_TW_RULE` 收窄、extractor note 規格禁樣板。三處仍漏：

| 面 | 現況 | 證據（2026-10-28 實測） |
|---|---|---|
| 資料面 | 寫入端無任何 note 內容閘。`validate_term_input` 只清 aliases、不動 note（`store.py:749` `return replace(term, aliases=cleaned)`）；`upsert_term` 原樣寫入（`:883/:906/:929`） | 全庫唯一 note 閘是 FOREIGN_LANG「原語:」檢查（`store.py:787`） |
| 檢查面 | 跨章一致性掃描把 glossary 全量丟給 LLM 判「術語譯法是否前後統一」，無 type／binding 過濾（`consistency.py:151` `all_terms()` → `:166` `terms_in` subset；legacy `:239` `terms_active()`） | 主庫描述性條目佔 67.5%（subtype=onomatopoeia 21.1%） |
| 存量面 | 舊 DB 樣板 note 持續被 `render_glossary` 注入 prompt | 主庫 152/1126（13.5%）；那些年庫 3071/4062（75.6%） |

新 prompt 只約束**未來抽取**，管不到既有 3223 條樣板，也管不到 QA 輸入集合。

## 任務地圖

| Child | 交付 | 依賴 |
|---|---|---|
| `10-28-note-boilerplate-ingest-gate` | `strip_note_boilerplate()` SSOT ＋ 寫入端套用（extractor/refiner/analyzer 直寫；manual 豁免） | 無（首發，定義函數與 pattern） |
| `10-28-legacy-note-render-mask` | `render_glossary` 套用同一函數遮蔽存量樣板（DB 零遷移） | 需 C1 函數存在 |
| `10-28-qa-anchor-term-exemption` | 量測 → 是否按 `binding_of` 收斂 QA 注入池（預設可能為 kill） | 需 `binding_of`（已於 `669765c` 落地） |

**順序**：C1 → C3 → C2 落地（C2 的量測可提前做，但落地決策必須等量測報告）。

## 跨 child 驗收

- **A1**：三個 child 共用**同一個** `strip_note_boilerplate`（`store.py`）。全倉不得出現第二份樣板 pattern 清單（grep pattern 常數名可驗）。
- **A2**：每個 child 收尾時各自跑 `uv run pytest -q` 全綠 ＋ `uv run ruff check trans_novel tests` 淨。
- **A3**：C1 與 C3 對同一 note 的判定必須一致（同一函數保證；以共用樣本清單驗）。
- **A4**：C2 若量測結論為「不做」，須回報數據並 kill，不得留半套程式碼或死碼。

## 不做（parent 層）

- 不改 `TARGET_ZH_TW_RULE`、段標文案、extractor note 規格（`669765c` 已定案）。
- 不動 `GLOSSARY_MERGE_SYSTEM` 的「统一理由」（`prompts.py:1381/:1385`）——是合併裁決理由，非一致性樣板。
- 不做 DB 大批遷移／清洗（C3 走渲染遮蔽，DB 零改動、零備份需求）。
- 不改抽取範圍規則（`prompts.py:1174`「只抽這本書才有的或全書必須一致的專有名詞」）。該規則與實測 67.5% 描述性條目矛盾——抽取端為何仍大量產出軟條目，需獨立量測（dump 抽樣對照 type 分佈），屬另案。
