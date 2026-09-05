# Glossary FOREIGN_LANG source與idiom獨立type brainstorm

## Goal

譯者對兩類詞不再誤判：外來語知原文、文化承載詞不直翻。FOREIGN_LANG 補齊原文拼寫可追溯；新增獨立 `IDIOM` 主類型收俗語/諺語/成語/歌詞/劇文/雙關等，不管出現次數。

## Confirmed Facts（證據）

- 主類型白名單 SSOT：`trans_novel/glossary/store.py:26-35`（`TERM_TYPE_PRIMARY_ORDER`），`FOREIGN_LANG` 於 09-04 加入；歸一規則 `_normalize_term_type`（`store.py:239-251`）：白名單外一律歸 `TERM`。
- FOREIGN_LANG 定義：`trans_novel/agents/prompts.py:546`——須標明原文語言與具體原字，target 依語義定譯不得直譯。但 schema 無結構欄位：`_TERM_FIELDS`（`agents/analyzer.py:49`）= source/target/reading/type/type_secondary/note；原文拼寫只能塞 note。
- term.json 實證：FOREIGN_LANG 僅 2 筆（ch2 プロパガンダ/センセーショナル，note 遊離英文）；同類外來語散落他型：シチュエーション/フローラル/ダイレクト（ch4 TERM）、オナニー（ch12 ACTION）、ルージュ/レジュメ/フェラチオ（ch13）等。FOREIGN_LANG 何時用無裁決規則。
- `type_secondary` 自由字串直讀：`glossary/extractor.py:195-197`，`analyzer.py:693-701`；無白名單。
- 無 IDIOM 型。候選散落各處：あばたもえくぼ/アバターも抉ろう（ch11 歌詞誤聽）、快楽の電気椅子（ch15 比喻）、臨戦態勢（ch10 性隱喻）、賢者タイム（ch6）、仁王立ち（ch14/ch18）、ちんぷんかん（ch17）、手押し車（ch6 體操轉用）。
- 寫入邊界：`validate_term_claim` → `validate_term_input`（`store.py:662-693`），type 白名單歸一 + alias 清洗；analyzer 直寫路徑由 `upsert_term` 兜底（`store.py:764-767`）。

## Requirements（草案）

- R1 FOREIGN_LANG 可追溯：每條 FOREIGN_LANG 在 note（或新結構欄位）載明 `原語 + 原字拼寫`，缺失視為不完整。既有 2 筆回填；外來語散落他型者依裁決規則重歸類或維持（需規則）。
- R2 新增主類型 `IDIOM`：收俗語/諺語/成語/歌詞/劇文/文化承載/雙關等不建議直翻者；`type_secondary` 載 idiom_kind（如 proverb/slang/lyric/wordplay/cultural_ref/metaphor）。出現 1 次亦收（豁免日常通用詞不收門檻）。
- R3 裁決規則進 prompt：FOREIGN_LANG vs IDIOM vs TERM/CONCEPT 邊界 + 例句，`store.py` 白名單與 `prompts.py` 指南同改；`_normalize_term_type` 不洗掉新類型。
- R4 回填 term.json 樣本（至少 ch2/ch11/ch15 候選），驗證渲染/注入消費不斷。

## Acceptance Criteria

- [ ] `TERM_TYPE_PRIMARY_ORDER` 含 `IDIOM`；`prompts.py` 有 IDIOM + FOREIGN_LANG 原字規則與例句
- [ ] FOREIGN_LANG 條目 100% 有原語拼寫（note 約定或新欄位，擇一全書一致）
- [ ] 樣本章 idiom 候選已歸 `IDIOM` 且 `type_secondary=idiom_kind`
- [ ] `uv run ruff check .` + `uv run pytest` 全綠；舊 glossary.db 讀寫相容

## Out of Scope

- 全書既有術語一次性大回填（先樣本驗證）
- DB 新欄位遷移（除非 note 約定被證偽）
- occurrence 計數/抽取召回閾值重調（另議）

## Decisions

- Q1 定案（只收核心短語）：整句不入 glossary，`_is_structural_reject` 不動；整句放 note 說明。
- Q2 定案（note 約定先行）：格式 `原語: <語言> <原字拼寫>`，零 DB 遷移；證偽再轉結構欄位。
- Q3 定案（FOREIGN_LANG 從嚴）：僅譯法依賴原文者歸；サラリーマン/ゼミ等維持原類型。

## Open Questions

- 無阻擋項。執行細節見 `design.md`（優先序 IDIOM>FOREIGN_LANG、idiom_kind 受控值）。
