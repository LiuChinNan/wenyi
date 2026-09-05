# Design — Glossary FOREIGN_LANG source與IDIOM獨立type

## 決策（Q1-Q3 定案）

- Q1 定案：只收核心短語。整句歌詞/劇文不入 glossary（`_is_structural_reject` 不動，`store.py:67-76`）；整句放 note 說明語境。
- Q2 定案：note 約定先行，零 DB 遷移。格式 `原語: <語言> <原字拼寫>`（例 `原語: 英語 propaganda`）；證偽（解析失敗/漏檢）再轉結構欄位。
- Q3 定案：FOREIGN_LANG 僅「譯法依賴原文」者歸；サラリーマン/ゼミ等維持 NORP/CONCEPT。

## 邊界與優先序

1. `IDIOM` 優先於 `FOREIGN_LANG`：文化/雙關義主導者歸 IDIOM（如 賢者タイム、手押し車轉用），原語拼寫仍寫進 note。
2. `FOREIGN_LANG` 條件：target 選字依賴知曉原文（オナニー/フェラチオ/ルージュ/レジュメ是；日常借詞否）。
3. `IDIOM` 收錄：俗語/諺語/成語/歌詞核心短語/劇文短語/文化承載/雙關/轉用隱喻；出現 1 次亦收（豁免日常通用詞不收門檻）；仍受 `_MAX_TERM_LEN=64` + 整句拒收約束。
4. `type_secondary` 作 idiom_kind：`proverb/saying/lyric/drama_quote/wordplay/cultural_ref/metaphor`（自由字串，prompt 受控， 현황 slang 等舊值不動）。

## 契約變更

- `store.py`：`TERM_TYPE_PRIMARY_ORDER` 加 `IDIOM`；`validate_term_claim`（或 `validate_term_input`）加 FOREIGN_LANG 硬閘：type==FOREIGN_LANG 且 note 無 `原語:` 標記 → `ValueError(missing_orig_spelling)`。`_normalize_term_type` 自動覆蓋直寫路徑。
- `prompts.py`：`_TERM_TYPE_GUIDE` 加 IDIOM 條 + FOREIGN_LANG 原字例句 + 上述優先序 + IDIOM 豁免收錄句；`_ANALYZER_ENTITY_FIELDS` terms.note 約定加一句原語/還原要求（沿既有「音寫須還原」句式）。
- 回填：term.json 樣本 ch2（2 筆 FOREIGN_LANG 補原語）、ch11（あばたもえくぼ→IDIOM/lyric）、ch15（快楽の電気椅子→IDIOM/metaphor）經 manual/review 路徑（`validate_term_claim(writer="manual")`）。

## 相容與回滾

- 舊 glossary.db：只加白名單成員，無列變更，讀寫相容；舊 FOREIGN_LANG 缺原語者在下次 refiner/manual 觸發前不炸（硬閘僅擋新寫入）。
- 回滾：revert 白名單 + prompt + 樣本回填即回；`_normalize_term_type` 會把 IDIOM 歸 TERM（需先改回填目標再 revert 程式，避免髒資料）。
