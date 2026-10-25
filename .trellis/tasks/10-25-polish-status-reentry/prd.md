# PRD：p1 粗掃 / p2 精工的分工修正（polish 永不觸發）

> 觸發：2026-10-25 主上觀察「跑完 `pipe_p1.sh` 再跑 `pipe_p2.sh`，p2 開頭被跳過、
> 整本 `polished` 旗標仍全 False」。
> 證據語料：`state/全裸が合法のセックス大国に来たのに_日本人のオタ入ってるむちむち眼鏡の女の子とだけセックスしまくる話/`
> （39 章全 done、3034 個 text 段 `polished is False`、`llm_request_logs.jsonl` 26 MB / 507 組請求）

## 問題（全部已實證）

### P1 `translate --polish` 對已 done 章完全不生效

`cli.py` 把 `--polish` 寫進 `config.pipeline.polish`；該值只在
`translation.py:700`（章末潤色遍）與 `translation.py:649`（事件欄位）被讀。
章級工作選擇器是 `translation.py:266`：

```python
targets = store.pending_chapters()   # runstore.py:398-401 → status != STATUS_DONE
```

p1 的 `translate --no-polish` 把全書翻完 → 全部 `done` → p2 的
`translate --polish` 得到空 list → `translate_chapter` 一次都不進 →
章末潤色遍永不觸發。

實測 `events.jsonl`：

```
15:55:03 translate_run_started  {"chapters": [], "total_segments": 3036}
15:55:03 translate_run_finished {"total_segments": 3036}
15:55:03 titles_skipped         {"reason": "already_translated_or_reused"}
```

同秒開始同秒結束、`chapters` 為空 = 0 次 LLM 請求。

`llm_request_logs.jsonl` 507 組請求的 `stage` 分佈**完全沒有 `Polisher`**：

| stage | calls |
|---|---|
| Analyzer（cheap） | 205 |
| GlossaryExtractor（cheap） | 160 |
| Translator（strong） | 133 |
| Reviewer（cheap） | 4 |
| title_translate | 2 |
| language_detect / Synopsizer / ReviewAgent | 各 1 |

`usage.json` 的 `by_stage` 同樣無 `polish` 條目。

### P2 潤色機制本身是好的，壞的是分工

不是 polish 不會動，是它根本沒被觸發。兩份實證：

- `tests/test_orchestrator.py:247` `test_translate_with_polish_flips_flag_and_persists`：
  `pipeline.polish=True` → 章末潤色遍成功 → `polished=True` 且增量落盤。
- 真實語料有兩份 `state/` 目錄 text 段 `polished=True`（3845 段 / 349 段），
  證明端到端可行。

即：只要**翻新章**時 `polish=True`，旗標就會翻 True。問題是 p1 先把章翻完
（且 `--no-polish`），p2 就再也沒有「新章」可翻。

### P3 `understand --dialog` 在 prepare 之後是 0 請求

`prepare_for_translation`（`orchestrator.py:86-135`）本身就走完整
`ensure_understanding` → `UnderstandingService.build()`（extract + reduce + dialog）。
之後的 `understand --dialog` 只靠指紋/摘要跳過：

- `_map_chapter_evidence`：`empty_confirmed` 且指紋未變 → 跳（`understanding.py:465-466`）
- `_finalize_bible`：digest 驅動，證據不變不重呼 merge
- `_prefill_dialog`：`dialog_fingerprint` 未變且無 `auto`/`unresolved` 段 → 跳（`understanding.py:729`）

實測：`dialog_prefill` 只出現在 `09:57:24`（32 章）與 `12:00:18`（28 章）；
p2 的 `15:54:56` 只有 `dialog_char_filter`（該事件在指紋判定**之前**無條件記錄，
`understanding.py:700-706`），`dialog_prefill` = 0。

`understand --dialog` 相對 `prepare` 的唯一增量是 `retry_empty_confirmed=True`
（`orchestrator.py:531`）。保留該行有價值，但它是「補救」不是「再掃一次」。

### P4 附帶浪費（本次不改，記錄）

p2 的 `translate --polish` 未帶 `--no-review --no-qa`，`run_all`
（`orchestrator.py:484-497`）依 `config.yaml`（`review: true`、`consistency_qa: true`）
已跑 review + qa + report + assemble；p2 隨後又明寫 `review`、`qa` → 各跑兩趟。
p2.sh 本次不動，待主上另行指示。

## 決策（第一性原理 + 對抗性審查）

**前提問題**：潤色這一步的缺口在哪裡？

三條都被實證否證的路線（決策軌跡，勿重提）：

| 路線 | 為何否證 |
|---|---|
| 給 `polish` 加全書入口（`--chapter` 可省略 / 加 `--all`） | 違反「不新增 flag、不改既有 CLI 契約」；且 p2.sh 根本不呼叫 `polish` |
| p1 不翻正文，讓 p2 的 `translate --polish` 從 pending 開始 | 可行但代價是丟掉粗稿；且主上要求「用既有的 flag 與既有的 status 欄位」 |
| 在 `polish` 命令裡另寫工作偵測（`PolishSweep` / `run_all`） | 重複造 `polished` 這個既有 status 欄位；已 revert |

真正的缺口（單一）：**`polished` 是唯一沒有重入的狀態欄位。**

同一個程式庫裡，另外兩個狀態欄位都有狀態驅動重入的**意圖**：

- `meta.status`（對話歸屬）→ `_prefill_dialog` 對 `auto`/`unresolved` 段重跑
  （`understanding.py:727-731`）
- `meta.chapter_analysis_status` → `_map_chapter_evidence` 對 `failed`/`empty_confirmed` 重投
  （`understanding.py:465-467`）
- `polished` → **完全沒有重入**。章一旦 `done` 就不再進 `translate_chapter`

### 更正（2026-10-25，第二個缺陷）

前一段把 `meta.status` 當成「已經有重入」的範本是**錯的**：它有重入程式碼，但被兩個缺陷
抵銷，實際等於沒有重入。

1. `apply_language`（`runtime.py:336-358`）只更新 8 個 agent，**漏 `dialog_attributor`**。
   `Agent.__init__` 綁的 `self.src = config.source_lang` 是 `auto`；
   `_is_candidate` 對 `src != "ja"` 一律回 `False` → 零候選 → 零 LLM。
2. 空跑仍**無條件**寫 `dialog_fingerprint`；而舊指紋來自 `_analyzer_profile`
   （讀 `config.source_lang`＝已解析的 `ja`，不是 agent 的 `auto`），與新值相同
   → `needs_rerun` 為 `False`（全段無 status）→ **永久 skip**。

實證（`state/全裸が合法の…`）：全書 `llm_response` 無 dialog stage、60 章
`dialog_prefill segments=0 auto=0 unresolved=0`、3036 段 `meta.status` 全 `None`、
`meta.speaker` 一個都沒有。而該書 `dialog_char_filter` 顯示每章仍有 2–4 個角色候選、
`ch2` 有 13 個「」候選段 → 本該送 LLM。

所以本次同時修這兩處，否則 `pipe_p2.sh` 的 `understand --dialog` 對這類書永遠是空跑。
  （`translation.py:266` `targets = pending_chapters()`），而章末潤色遍只活在
  `translate_chapter` 內（`translation.py:700`）。

所以修法是補上與前兩者同構的重入，觸發者是**既有的 `--polish` flag**，
工作偵測是**既有的 `polished` 欄位**。不新增 flag、不改 CLI、不動 p2.sh。

## 範圍

### 本次做

1. `Chapter.unpolished_segments`（`ingest/models.py`）：`polished` 判定的唯一一處定義。
   原本同一語義在 `translation.py` 與 `polish.py` 各寫一次，本次收斂為 SSOT。
2. `TranslationService.repolish_unpolished_chapters`（`translation.py`）：
   對 `done` 但仍含未潤色段的章補跑既有 `run_chapter_polish_pass`。
   逐章沿用子批失敗 `polish_deferred` 續跑語義；已全潤色的書 0 次 LLM。
3. `run()` 在章迴圈後呼叫它，條件 `pipeline.polish and only_chapter is None`。
4. `apply_language`（`pipeline/runtime.py`）補上 `dialog_attributor`：此前其 `src`
   停在 `"auto"`，`_is_candidate` 全數回 `False`，全書對話歸屬零候選零 LLM。
5. `_prefill_dialog`（`pipeline/understanding.py`）把 agent 實際 `src` 納入
   `dialog_fingerprint` 輸入：使上述空跑造成的既有指紋必然失配，每章重問一次後收斂。
6. **QA re-entry 閘（`qa_digest`）**：`qa` 原本每次全書重掃、無任何跳過。改為
   章級輸入摘要 `qa_block_digest(label, snippet)`（`ConsistencyChecker._chapter_blocks`
   為唯一來源）+ 書級三指紋（`system_digest` / `ledger` / `glossary_fingerprint`）。
   全同且上次 `completed` → 0 請求、回傳上次 issues；否則重跑並寫
   `qa/qa-<stamp>/result.json`。
   **硬限制（實測撞牆）**：章級摘要不能寫進 `chapters/*.json`——
   `test_review_never_modifies_body_or_translation_state` 以章檔位元組比對守
   Review 只讀契約，而 QA 在 Review 內被呼叫。故 `qa_digest` 存於 QA 記錄，
   不落章檔。第一版寫 `chapter.meta["qa_digest"]` 被該測試擋下，已改。
7. 回歸測試 9 支：潤色重入生效 / 潤色重入冪等 / apply_language 覆蓋全部 agent
   （屬性掃描，非硬列清單）/ auto 語言下對話真的送出並寫回 / 指紋追蹤 agent src /
   QA 跳過且回傳同一份 issues / QA 因正文變更失效 / QA 因術語表變更失效 /
   QA failed 記錄不復用。全部以 RED 驗證（關掉修正 → 必須 fail）。
8. spec 契約更新：`polish-pipeline.md`、`chapter-bible-reconcile.md` §15.8、
   `regional-injection.md`、`prompts-conventions.md`、`review-pipeline.md`（新增 QA re-entry 節）。

### 本次不做

- **不新增 flag、不改任何 CLI 參數契約**（`polish --chapter` 仍必填）。
- **不動 `pipe_p2.sh`**；`pipe_p1.sh` 維持原樣（含 `translate --no-polish` 粗稿）。
- 不動 `translate_chapter` 內的章末潤色遍語意。
- 不動 review/qa 重複執行（p2 的 `translate --polish` 已含 run_all 的 review+qa，
  隨後兩行再跑一次；需改 p2.sh，在範圍外）。
- 不處理 `polished=False` 遺留書的一次性補救腳本（既有 `polish --chapter N` 可逐章跑）。

## 驗收標準（可觀測）

| 項 | 指令 | 預期 |
|---|---|---|
| A1 重入生效 | `uv run pytest tests/test_orchestrator.py -q -k repolish or reenters` | pass |
| A2 重入冪等 | 同上 `-k idempotent` | pass，且 0 次潤色請求 |
| A3 RED 證明 | 暫時把重入條件改 False 後跑 A1 | 必須 fail（否則測試無鑑別力） |
| A4 無新 flag | `uv run trans_novel polish --help` | 選項仍只有 `--chapter` / `--mode` / `--full` |
| A5 p2 未動 | `git diff --name-only pipe_p2.sh` | 只有先前既有的工作區變更，無本次編輯 |
| A6 全量回歸 | `uv run pytest -q` | 2087 passed / 12 skipped / 2 failed（glimmer smoke 需活體 Strata，環境性） |
| A7 靜態 | `uv run ruff check trans_novel/` | All checks passed |
| A8 SSOT | `grep -rn "polished is False" trans_novel/` | 只命中 `models.py` 一處實作（其餘為 docstring） |

## 風險

- `translate`（`pipeline.polish=true`）在已翻完但未潤色的書上，會一次補完整本潤色，
  成本等同全書潤色。這是 flag 名稱承諾的行為，但屬**大幅成本**，需知情。
- 潤色改寫 target 後不回寫 `context.json`（與既有獨立 `polish` 命令一致）；
  下一次 `translate` 續跑時滾動上下文可能落後。既有債務，本次不擴大。

