# 書級風格上下文注入

## 背景（Why）

書級分析欄位（content_rating/genre/tone/style_guide 等 9 欄）目前只有部分流入下游 prompt：

- 段落翻譯/polisher/ReviewFixer：經 `style_brief()` 已收到風格，但 **`content_rating` 是死欄位**（全倉零消費點）
- 標題翻譯（orchestrator.py:2738-2751）：只收 glossary + titles，無任何書級上下文
- glossary 術語抽取（extractor.py:142-151）：只收 glossary/source/target/nlp_annotations，無書級風格指導

目標：讓題材/分級意識貫穿術語生產、標題翻譯與段落翻譯（例：校園題材「○○君→○○同學」而非「○○先生」；R-18 分級提示譯者保持原文尺度、不自我審查）。

## 已定決策

- **不做 per-term 語義 scope**（主上 2026-08-24 定案 A）：術語應用維持純字面匹配（store.py），全書一致譯法靠生產時 prompt 指令即可。
- **content_rating 加進 `style_brief`**（主上 2026-08-24 定案 A）：一處改動惠及全部 6 個消費方。
- **標題翻譯注入 `$style` + `$digests`**：digests 為 N-1/N/N+1 三章 `meta.source_digest`（源文梗概），缺章給空串。

## 需求（What）

### R1. style_brief 加入 content_rating
- `trans_novel/agents/analyzer.py` `style_brief()`（:894-922）：在 genre 塊之後加 `內容分級：<content_rating>` 行，缺欄位自動跳過（向後兼容舊 analysis.json）。
- 生效範圍（6 個消費方，均在 orchestrator.py）：translate 主流程 :1115、_finalize_bible :1252、book_synopsis :1289、_map_chapter_evidence :1340、ReviewFixer :3553、polish :4688。

### R2. 標題翻譯注入 style + 相鄰章摘要
- `trans_novel/agents/prompts.py` `title_translator_user`（:437-445）加 `$style`、`$digests` 佔位符；SYSTEM（:422-435）加一句說明：風格簡報供把握命名語域，相鄰章摘要供判斷標題所指場景。
- 呼叫點 orchestrator.py:2738-2751：傳入 `style=style_brief(analysis)` 與當批各標題所屬章的 N-1/N/N+1 digest（從 `chapters/chN.json meta.source_digest` 取；缺則空串）。
- 時序安全：標題翻譯在全書譯完後執行（:1152-1154），digest 在翻譯前已由 `_build_understanding` 全量生產（:1228-1359）。`book_understanding` 關閉時 digest 全缺 → 全空串，不報錯。

### R3. glossary 抽取注入書級風格
- `trans_novel/glossary/extractor.py` `extract()`（:142-151）加 style 參數 → `glossary_extractor_user` 新增 `$style` 佔位符（prompts.py）。
- 簽名穿透三層：orchestrator.py:3276-3312 `_extract_batch_glossary` → `extract_and_store`（:263-274）→ `extract`。style 由呼叫點用已有的 `style_brief(analysis)` 結果傳入。
- 注入內容用完整 style_brief 輸出（含角色表）；token 成本可接受（抽取為 cheap tier、每批一次）。

## 不做（Non-goals)

- per-term 語義 scope / GlossaryTerm scope 欄位 / terms_in 改動
- content_rating 從 schema 移除
- `glossary_history_user`（_align_with_first_occurrences）注入——首次譯法校準走 fast tier 字面對齊，無需風格
- 任何匹配引擎行為變更

## 驗收標準（Verify）

1. `uv run pytest tests/ -k "style_brief or title or extractor"` 全綠；新增測試：
   - style_brief 含 content_rating 行；缺 content_rating 的舊 analysis 不產生空行
   - title_translator_user 渲染含 $style/$digests 內容；digest 缺失時渲染為空
   - glossary_extractor_user 渲染含 style；extract() 未傳 style 時向後兼容（預設空串）
2. `uv run ruff check .` 通過
3. 手工驗證（可選）：對 state/ 全裸日常 書跑 render 冒煙，確認 prompt 文本含「內容分級：R-18…」
