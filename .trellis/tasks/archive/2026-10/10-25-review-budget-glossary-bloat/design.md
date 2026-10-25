# Design：review/polish 請求總帳對齊

> **實作偏離（2026-10-25，以 `notes.md` 為準）**：
> (1) polisher 的折半與術語子集落在 `agents/polisher.py::rewrite`（真實請求粒度是
> `_pack_by_budget` 子批），`pipeline/translation.py` 零改動；
> (2) 預算折半事件命名為 `review_budget_split`（`review_chunk_split` 已被 JSON 畸形
> 拆半佔用，不得混用）。
> 其餘與本文一致。

> 對應 `prd.md` R1–R6。所有數字皆為本次量測（腳本口徑：以專案內同一
> `prompts.render*` 渲染後 `ceil(chars/1.4)`，與 `llm/budget.py:29`
> `_PROMPT_CHARS_PER_TOKEN` 一致）。

## 0. 量測基線（實作前後對照用）

| 場景 | 現況 est | 修後 est（模擬） |
|---|---|---|
| ch2 chunk0（reviewer） | 148,690（實跑 148,025） | ≤ 95,822 |
| ch2 首 polish 子批（1,800 chars） | 128,515 | ≤ 94,212 |
| 全書 review 塊數 | 121（源文 5,400 chars/塊） | 393 |
| 全書 polish 子批數 | ~700（源文 1,800 chars/批，未折半） | 436 |
| 單段仍超帳（per-chunk glossary） | — | 0 / 12,353 段 |

模擬條件：chunk 級 glossary 過濾 + 章級 character 子集 + render-aware 折半。
**未模擬** regional block 移除（維持現契約）。

## 1. 核心策略：單一渲染器（SSOT），估算與實送同一份 prompt

新增 `Reviewer.build_messages(...) -> list[dict]`（`agents/reviewer.py`）：

```python
@classmethod
def build_messages(cls, src, tgt, *, sources, targets, glossary_terms,
                   characters=None, speakers=None, statuses=None,
                   regional_system="", regional_terms="") -> list[dict]:
    """一次性渲染 reviewer system+user；估算與實送共用，禁第二份渲染邏輯。"""
```

- `review_result` 改為 `messages = self.build_messages(...)` 後直接 `client.complete(messages, ...)`。
- `review_workflow.review_chapter` 的預算估算呼叫**同一函式**取 `messages`，
  `(system, user) = (messages[0]["content"], messages[1]["content"])`。
- 若渲染有分支（regional 命中/未命中），兩邊走同參數 → 結果一致；
  不等即為程式錯誤，由 R2 的 `review_chunk_budget` 事件在整合測試中比對
  `est_tokens` 與實際 `messages` 長度守（見 implement.md V3）。

理由：現況 `reviewer.review_result` 內聯組 prompt；若在 pipeline 另寫一份估算渲染，
任何模板/注入改動都會讓估算與實送漂移，重回本次事故（估算低估 → 實送爆帳）。
polisher 同法：`Polisher.build_messages(mode, ...)` 由 `_rewrite_once` 與
`translation.run_chapter_polish_pass` 共用。

## 2. R1 reviewer 逐 chunk 術語過濾

位置：`pipeline/review_workflow.py` `review_once` 內、渲染前。

```python
chunk_source_text = "\n".join(srcs)
chunk_terms = GlossaryStore.terms_in(terms, chunk_source_text)   # terms = 章級候選池
```

- `terms` 仍由 `review_round`（`review_workflow.py:366-370`）以章源文產出（**候選池**），
  這段不動；只是不再整池入 prompt。
- 匹配一律 `GlossaryStore.terms_in`（NFKC + source/alias 命中 + 跳過 provisional），
  與 `Translator._filter_batch_terms`（`translator.py:104-105`）同口徑。
- 空子集 → `prompts.render_glossary([])` 渲染 `（暂无）`（既有行為）。

## 3. R2 render-aware 切塊

```
coarse = pack_contiguous(text_segs, segment.max_chars_per_batch * 3)   # 保留現行粗分
budget = input_budget_for(ledger, CLAMP_FLOOR)                          # 95,904
final  = 對每個 coarse 塊做 split_batch_by_budget(塊, render_cb, budget, item_label="審校塊")
```

- `render_cb(ck)` = 用 §1 的 `build_messages` 對該塊渲染 → 回 `(system, user)`。
  `estimate_prompt_tokens` 已在 `split_batch_by_budget` 內完成折半遞迴。
- 保留粗分（5,400 源文字元）為上界：小章（ch0/ch1）塊不變 → 呼叫數與現況相同，
  只有真的超帳的章才被切細。
- `ledger is None`（LEGACY）→ **完全不進入**此分支，走現行 `pack_contiguous` 結果，
  prompt byte-identical（測試守）。
- 單段仍超帳 → `split_batch_by_budget` 既有 `ValueError("单条審校塊仍超预算...")`
  fail-loud，`review_chapter` 記 `review_chunk_budget_impossible` 事件
  （欄位 `chapter` / `segment_index` / `est_tokens` / `budget_tokens`）後原樣拋出。
- 預算不可行守衛：若 `len(system)+len(regional)` 的 est 已 ≥ budget（regional block
  或模板膨脹導致），在**任何 LLM 呼叫前**以 `review_budget_impossible` fail-loud，
  避免燒完全書才在最後一章炸。

新增事件（metadata-only，無正文）：

| 事件 | 時機 | 欄位 |
|---|---|---|
| `review_chunk_split` | `len(final) > len(coarse)` | `before` / `after` / `blocks`（沿用 consistency 命名） |
| `review_chunk_budget` | 每個最終塊送出前 | `chapter` / `chunk_base` / `segment_count` / `est_tokens` / `budget_tokens` / `terms` |

## 4. R3 章級 character 子集

`review_round` 迴圈內，每章：

```python
chapter_characters, _matched = select_chapter_characters(
    store.log_event, chapter.index, characters, text_segs
)
```

（`agents/char_index.py:177`，SSOT：四信號併集，空索引回退書級，
`count<=3` 直通書級；事件名沿用 `chapter_char_index_empty_fallback` /
`chapter_char_index_small_passthrough`。）

- `review_chapter(characters=chapter_characters)` 往下傳。
- `store` 已在 `review_round` 參數列（`store: RunStore`）。
- 效果（實測 ch2）：81 名 → 15 名，pragmatics lock 15,663 → ~2.9k chars。
- 殘留風險：reviewer 失去「全書其他角色」語用檔。判定：reviewer 只裁決本塊段落，
  跨塊/跨章一致性由 `ConsistencyChecker`（章摘要 block + 命中子集）與
  `ReviewConflictArbiter` 負責，非 reviewer 職責；且 fallback 事件保留可觀測性。
  **此風險未以 A/B 品質實驗驗證**（誠實標記），若主上要求 A/B，另案量測。

## 5. R4 polisher

`run_chapter_polish_pass`（`translation.py:785-828`）：

1. 子批源文 → `terms_in(term_snapshot, "\n".join(sources))`，只傳命中子集給 polisher。
2. 子批以 §3 同口徑 render-aware 折半（`_pack_contiguous` 的
   `max_chars_per_batch` 保留為粗分上界）。
3. 失敗語意不變：子批折半後仍失敗 → `polish_deferred` 事件 + 該子批保持
   `polished=False`，其餘子批繼續（`polished` 段級解耦契約不動）。
4. `Polisher._rewrite_once` 的 `glossary`/`pragmatics_lock` 渲染契約不改；
   只改「傳進來的是什麼」。

## 6. R5 spec

| 檔案 | 動作 |
|---|---|
| `spec/backend/review-pipeline.md:47` | 表格列改寫：章級候選池 → chunk 級命中子集；加 `review_chunk_budget` 事件欄 |
| `spec/backend/review-pipeline.md:183-190`（§6 Gotcha） | 保留原敘述並標 `LEGACY`（含「token 略增」原話），新增否證段：1,117 條 / 130,022 chars / est 148,690 / ledger 100,000 |
| `spec/backend/prompts-conventions.md:727` | reviewer/polisher 由「例外」改為同一 batch 內事契約消費端；補 request-budget 折半與 `build_messages` SSOT 條目 |
| `spec/backend/glossary-guidelines.md:1665` | 「章級」→「章級候選池 + 批/塊級命中子集」 |

## 7. 未採用的替代方案（含量測否證）

| 方案 | 為何不用 |
|---|---|
| 只加總帳閘、不改注入 | 實測 12,314 個單段塊仍超帳 → 不可行（prd §P3） |
| 只把塊切到單段強行通過 | 章級 glossary 130k–204k chars 不隨塊縮小；單段 est 仍 140k+ |
| 提高 `llm.max_tokens` | 需服務端 n_ctx 同步（Strata 100,000），屬部署層，非程式修 |
| 移除 regional `review` block | 45,668 chars 只佔一部分；ch7 glossary 單獨 146k est，仍超帳 |
| 砍 glossary 條目當解法 | 短條目只佔 38% 字元；全砍仍爆（prd §P6）。走 R6 報告另案 |
| 直接改 `_PROMPT_CHARS_PER_TOKEN` 放寬 | 本次實測反而**高估**（2.46 chars/token）→ 放寬只會讓真實請求逼近 100k 視窗，不留輸出餘裕 |

## 8. 相容性與回滾

- **LEGACY 路徑（ledger 未配置）完全不受影響**：新邏輯全部掛在
  `if ledger is not None` 分支後；LEGACY 仍用 `pack_contiguous` 原結果、
  原渲染、原 prompt。
- **review 斷點續跑快取**：`chunk_id` 含 `base{chunk_base}-n{len}`；塊變小後舊 id
  不匹配 → 自然 miss 重跑（不主動清 `chunks/`）。已完成的舊 review 目錄仍可讀；
  `_try_cached_subchunks` 遞迴探測在新塊邊界下仍有效。
- **成本方向**：review 121 → 393 塊（3.25×），polish 子批略減；由
  `review_chunk_budget` 事件可逐塊核算。若主上不接受 3.25×，替代槓桿是 R6 的
  glossary 瘦身（另案），不在本任務。
- **回滾**：改動集中在 `agents/reviewer.py`（+build_messages）、
  `agents/polisher.py`（+build_messages）、`pipeline/review_workflow.py`、
  `pipeline/translation.py`（polish pass）四檔 + spec 三檔 → 單 commit revert 即回滾。

## 9. 風險

| 風險 | 等級 | 緩解 |
|---|---|---|
| 估算與實送漂移（本次事故根因） | 高 | §1 單一渲染器 + 整合測試比對 `est` vs 實際 messages 長度 |
| 切塊變細導致呼叫數上升 | 中 | 保留 5,400 粗分上界；事件可量測；glossary 瘦身另案 |
| character 子集讓 reviewer 少看角色 | 中 | SSOT 重用 + fallback 事件；A/B 未驗證，已誠實標記 |
| polisher 折半改變潤色批次邊界，輸出風格輕微漂移 | 低 | 只在超帳時才折半（既有小批不受影響）；潤色契約（等長、索引物件）不變 |
| 測試對 prompt 內容做字串斷言 | 中 | implement.md V5 先跑全套並逐條 reconcile；只准改「因契約變更而不成立」的斷言，需在實作報告列出 |
