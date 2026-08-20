# Tickets — prepare 逐章分析三階段證據管線

> 依 `to-tickets` skill 依賴序編號（blockers 在前）。每個 ticket = 一個可獨立
> 單元測試的垂直切片，附 blocking edges + 驗收測試。狀態：ready-for-agent。

## 01 — analyze_chapter 逐章分析（cheap tier + 失敗回退）

**What to build:** `Analyzer.analyze_chapter(source_text, book_brief)` 對單章源文
跑 cheap tier LLM，解析出該章 characters/terms/style_delta，shape 與書級一致；
空源文直接回退、LLM 失敗/非 dict 回退 `{}`，不中斷管線。

**Blocked by:** None — can start immediately.

**Status:** ready-for-agent

- [ ] cheap tier 調用（tier 記錄 = "cheap"）
- [ ] characters/terms 清洗為 list、style_delta 清洗為 str
- [ ] 空源文 → `{}` 且零 LLM 調用
- [ ] 非 dict 響應 → `{}`

## 02 — seed_glossary 真實 first_chapter（向後相容）

**What to build:** `seed_glossary` 在 `first_chapter_from_merge=True` 時逐條讀 entry
自帶 `first_chapter`；預設（抽樣熱身）仍寫 0，簽名向後相容。`upsert_term` 支援
`replace_first_chapter` 覆寫既有佔位值。

**Blocked by:** None — can start immediately.

**Status:** ready-for-agent

- [ ] `first_chapter_from_merge=True` → 寫入 entry 真實 first_chapter
- [ ] 預設 → first_chapter 仍 0（向後相容）
- [ ] 重 seed 覆寫抽樣熱身的 chapter 0 佔位值

## 03 — `_merge_chapter_evidence` 純 Python 合併

**What to build:** 靜態方法遍歷 manifest 章序的 `chapter_analysis`，角色/術語按
source 歸一去重；同名合併 first_chapter=最早章、note 取非空較長、gender 非空優先；
style_delta 非空去重聚合。零 LLM。

**Blocked by:** 01（消費 analyze_chapter 產物 shape）

**Status:** ready-for-agent

- [ ] 同名角色/術語去重 + first_chapter 取最早
- [ ] note 衝突取較長、gender 非空優先
- [ ] style_deltas 非空去重
- [ ] 空證據/無 chapter_analysis → 空結構不崩
- [ ] 空白 source / 空 style_delta 跳過

## 04 — Phase 3 書級彙總覆寫 + glossary 重 seed

**What to build:** `_build_understanding` 尾段用 merge 結果覆寫
`analysis["characters"/"terms"]`、寫 `analysis["style_deltas"]`、`save_analysis`，
並以彙總結果重 seed 術語庫（真實 first_chapter）。事件
`book_understanding_chapter_analysis_saved` / `book_scope_aggregated`。

**Blocked by:** 02, 03

**Status:** ready-for-agent

- [ ] 逐章分析落盤 `chapter.meta["chapter_analysis"]` + save_chapter
- [ ] 彙總覆寫書級 scope（characters/terms/style_deltas 非空）
- [ ] glossary 重 seed 且 first_chapter 為真實最早章（非 0）
- [ ] 事件日誌寫入

## 05 — 續跑冪等 + 老書相容

**What to build:** 已分析章節續跑跳過（`"chapter_analysis" not in ch.meta` 判定），
不重複消費 LLM；失敗回退的空證據落盤後續跑也不重跑；老 analysis.json / 無
chapter_analysis 章節不崩。

**Blocked by:** 04

**Status:** ready-for-agent

- [ ] 續跑第二次：逐章分析調用數 = 0
- [ ] 失敗回退空證據落盤後，續跑不重跑該章
- [ ] 無 chapter_analysis 章節自動補跑、不崩
