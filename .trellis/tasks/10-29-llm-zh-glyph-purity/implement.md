# Implement: LLM 中文產出字形純化

前置：`design.md` §2（純函式契約）、§3（7 個掛點）、§4（相容性）。
回滾點：每個 Gate 一個 commit 草稿（不擅自 commit）。

## Gate 0 — 純函式（先紅後綠）

- [ ] `trans_novel/postprocess/glyph.py`：`purify_zh_glyphs(text, *, target)`
      （語言閘 `is_tw_target`；含假名 CJK 連續段保護；其餘 `zhconv.convert(chunk,"zh-tw")`）
- [ ] `tests/test_postprocess_glyph.py`（新檔，確定性邏輯照常寫測試）：
      污染轉對／`会うために会った`＋`そのままのあたしでいる`＋`売却`＋`台風` 保護逐字不動／
      `心里→心裡`、`里→裡`、`干部→幹部`／冪等（二次逐字相同）／
      `target="en"`、`target="zh_CN"` no-op／空串與純 ASCII no-op
- [ ] 驗證：`uv run pytest tests/test_postprocess_glyph.py -q` 綠

## Gate 1 — 譯文寫回點（掛點 1–5）

- [ ] `pipeline/translation.py:833`（標點規範化之後）／`:985`／`:1560`
- [ ] `pipeline/polish.py:129`
- [ ] `pipeline/review_apply.py:1284`
- [ ] 各點只加一行 `purify_zh_glyphs(x, target=self._runtime.config.language.target)` 級呼叫
      （目標語取用點統一，勿在各處重新解析 config）
- [ ] 驗證：`uv run pytest tests/test_translation*.py tests/test_polish*.py tests/test_review*.py -q`
      → 若 fake 輸出含簡體造成斷言差異，**逐條判斷**（預期行為變更 vs 真回歸），
      需要時更新斷言並在 commit message 註明「譯文寫回新增字形純化」

## Gate 2 — 註記層（掛點 6）

- [ ] `agents/editor_notes.py::generate_batch`：validate 之後對 `note.text` 純化
      （`quote` 不動；純化放在三閘之後，避免影響 quote 命中判定）
- [ ] `tests/test_editor_notes_agent.py`：一條斷言（回傳 text 已純化、quote 保持源文逐字）
- [ ] 驗證：`uv run pytest tests/test_editor_notes_agent.py tests/test_editor_notes_render.py -q`

## Gate 3 — 梗概與書級 analysis（掛點 7）

- [ ] `agents/analyzer.py`：兩處 digest 取出點純化；analysis 字串值純化
      （跳過 `source`/`reading` 鍵；递归 dict/list，不改結構）
- [ ] `tests/test_analyzer_*.py`：digest 純化斷言；analysis `target` 純化、`source` 逐字不變
- [ ] 驗證：`uv run pytest tests/test_analyzer*.py tests/test_chapter_bible_reconcile.py -q`

## Gate 4 — 全量與實書

- [ ] `uv run ruff check trans_novel tests`
- [ ] `uv run pytest -q`（全量；glimmer live 煙霧留最後單跑）
- [ ] 實書 ch12：`uv run trans-novel editor-notes '<書>.epub' --chapter 12 --clear --yes`
      → 用 design §1 的掃描腳本核對該章註記污染 = 0（或僅殘留無假名日文漢詞，如實列出）
- [ ] spec：`prompts-conventions.md` 新增條目（字形純化契約：語言閘、日文保護區、
      冪等、7 掛點、不做資料修復）；`index.md` 掛行

## 驗收（對應 prd.md Acceptance）

1. 純函式單測全綠（含冪等與 no-op 矩陣）
2. ch12 重跑後註記污染 0（實測掃描，非宣稱）
3. 全量 pytest 綠＋ruff 綠
4. 渲染端零改動、既有註記渲染測試全綠
5. commit 草稿把「行為變更（寫回點純化）」與「機械變更（import/測試更新）」分開陳述

## 不做

- 不引入新依賴、不做一次性資料修復、不改 prompt 文案、不為 prompt 加測試檔。
