# PRD：Review/Polish prompt 總帳爆量（ledger 閘）與 glossary 注入策略修訂

> 觸發：2026-10-25 `bash pipe_p2.sh ./onethree-那些年，属 于我的校园女神（改写）.epub`
> 全書審校 R1 於 ch2 首塊 abort：`请求总帐不足：ledger=100000，est_input=148025，输出下限=4096`
> 證據：`state/那些年_属于我的校园女神_改写/events.jsonl`（`review_finished status=failed`
> `termination=error`，同 run 無 `run_steps_finished`；`output/*.epub` 仍為 2026-10-23 23:51 舊檔）。

## 問題（已實證，非推論）

### P1 review 掃描首次請求就爆總帳

`Reviewer.review_result`（`agents/reviewer.py:83-101`）把「整章術語快照 + 書級 character
語用檔 + regional `review` stage block」全部塞進單一請求；`review_chapter`
（`pipeline/review_workflow.py:1496-1497`）切塊只按
`segment.max_chars_per_batch * 3 = 5,400` 的**源文字元**，完全不參照
`cfg.llm.max_tokens`（= 100,000）與 `CLAMP_FLOOR`（4,096）。

實測拆帳（以專案內同一渲染函式重算 ch2 chunk0，與實跑 est_input 差 0.45%）：

| 元件 | chars |
|---|---|
| `reviewer_system` | 4,074 |
| regional `review` stage block | 45,668 |
| 章級 glossary（1,117 條） | 130,022 |
| `numbered_pairs`（塊內對照） | 12,613 |
| `render_pragmatics_lock`（書級 81 名角色） | 15,663 |
| 合計 | 208,166 → ÷1.4 = **148,690 est** |

可用輸入 = 100,000 − 4,096 = 95,904 → 爆帳。

### P2 全書 35/37 章都不合格

以同一渲染口徑逐章計算首塊 est（不含 regional block 就已 100k–170k；含則僅 ch0/ch1 過線）：

- ch0/ch1 命中術語僅 11/12 條 → est 47,806 / 50,028（實跑 Strata 日誌 27,219 / 29,226 tokens，對得上 `usage`）
- ch2 起每章命中 1,003–1,847 條，glossary 單獨 110k–204k chars

即：**不是 ch2 特別糟，是 review 路徑對這本書整體不可用**。

### P3 純「拆更小塊」不可行

塊變小只降 glossary；`system + regional block` 46,718 est + pragmatics 15,663 chars 是常數。
實測：單段最壞（per-chunk glossary）est 88,457 — 勉強過；但**章級 glossary 不變**時
單段 est 仍 140k+。全書 render-aware 對半拆，若維持章級 glossary：

- O1（章級 glossary + 書級 chars）→ 12,316 塊，12,314 塊連單段都超帳
- O3（章級 glossary + 章級 chars）→ 12,316 塊，12,314 塊超帳

**結論：章級 glossary 注入在 ledger=100,000 下數學上不可能**（ch7 章 glossary 單獨
204,527 chars = 146k est > 95,904）。必須改注入範圍，不是只改切塊。

### P4 polisher 同病灶（本次未觸發，因翻譯是 resume 空跑）

`translation.py:785-828` 把章級 `term_snapshot` 原樣交給 polisher，`polisher.py:455`
全量渲染。ch2 一個 1,800-char 潤色子批 est = **128,515** > 95,904。
本次 run 翻譯 0 秒完成（`titles_skipped`、`translate_run_started/finished` 同秒）→
`--polish` 完全沒跑，所以沒炸；下次有新段落翻譯就同類 abort。

### P5 spec 已把現況寫成契約，其前提被本書否證

- `spec/backend/review-pipeline.md:47` 與 `:183-190`（§6 Gotcha）明文寫：
  reviewer **不做 chunk 級再裁剪**，理由是「對詞條多的章是 token 略增，但有界於章」，
  並告誡「勿以『全量注入』誤報」。
  該理由基於舊書（ch20 只 4 條）；本書實測 1,117 條 / 130,022 chars，不是「略增」。
- 反面：`spec/backend/prompts-conventions.md:727` 已定契約「**術語是 batch 內事**」——
  `Translator._filter_batch_terms`（`translator.py:104-105`）在 `_call_batch` 開頭以
  `GlossaryStore.terms_in` 過濾，`chapter_term_snapshot` 只是「章級候選池」。
  reviewer / polisher 是此契約的兩個例外（無過濾），且兩個例外都正好爆帳。
- `spec/backend/glossary-guidelines.md:1665` 寫「translator/polisher：章級」——
  與 polisher 實作一致，但與 `prompts-conventions.md:727` 的 batch 內事契約張力未解。

→ 本任務必須同時**修 spec**（否證前提 + 兩處張力收斂），否則下一個人會再改回來。

### P6 glossary 規模本身（C 線，品質/成本）

`glossary.db` 4,062 條；ch2 命中 1,117 條中 455 條是 ≤2 字（49,508 chars，38%）。
單字條目 28 條含 `网/水/干/操/啊/嗯/呜/啵/嘭` 等語氣/常用字；作者名
`onethree`、書名變體 `那些年，属于我的校园女神(改写)` 也在表內。
**但這是品質與成本議題，不是 P3 的解法**（短條目只佔 38%，全砍仍爆）——不得用它
當 P1–P4 的藉口。

## 需求

### R1 reviewer 逐 chunk 術語過濾（對齊既有 batch 內事契約）

`review_chapter` 內每個 chunk 以自己的源文取
`GlossaryStore.terms_in(章級候選池, "\n".join(chunk 源文))` 再渲染。
匹配一律走 `GlossaryStore.terms_in`（SSOT），禁另寫 matcher。
章級候選池（`review_workflow.py:366-370`）**保留**，只是不再整池入 prompt。

### R2 reviewer 切塊改為 render-aware 預算

切塊基準從「源文字元 5,400」改為
`budget.input_budget_for(ledger, CLAMP_FLOOR)` 的 token 口徑：
以與真實請求**同一個**渲染函式產生 `(system, user)`，`estimate_prompt_tokens`
超預算則折半重算（沿用 `budget.split_batch_by_budget` 語意，`item_label` 明確標示）；
單段仍超預算 → fail-loud（`ValueError`），不得靜默送出。
ledger 未配置 → 完全走現行 LEGACY 行為（byte-identical，不新增分支語意）。

### R3 reviewer 角色語用檔改章級子集

`review_round` 目前把 `analysis.characters`（書級 81 名，15,663 chars）整包傳給
`review_chapter`。改為每章呼叫
`char_index.select_chapter_characters`（`agents/char_index.py:177`，SSOT：
四信號併集 + 空索引回退書級 + `chapter_char_index_empty_fallback` /
`chapter_char_index_small_passthrough` 事件不變），把子集往下傳。
不新增第二套角色篩選邏輯。

### R4 polisher 逐子批術語過濾 + 潤色遍預算切分

`run_chapter_polish_pass`（`translation.py:785-828`）：
子批以 `terms_in(章級候選池, 子批源文)` 過濾後才給 polisher；
子批本身以 R2 同口徑 render-aware 折半（`max_chars_per_batch` 保留為粗分上限）。
`polisher.py` 不改渲染契約（仍照傳入清單渲染）。

### R5 spec 修訂（契約必須跟上）

- `review-pipeline.md:47` + §6 Gotcha：改寫為「章級候選池 + chunk 級命中子集注入」，
  附本次實測（1,117 條 / 130,022 chars / est 148,690）作否證證據，
  並保留 LEGACY 敘述為歷史紀錄（`LEGACY` 標記，不刪）。
- `prompts-conventions.md:727`：把 reviewer/polisher 從「例外」改為「同一 batch 內事契約的
  消費端」，補 request-budget 折半條目。
- `glossary-guidelines.md:1665`：章級 → 章級候選池 + 批/塊級命中子集。

### R6 glossary 審計報告（C 線，report-first，不動 DB）

產出一份 `research/glossary-audit.md`：以可重跑腳本量測並列出候選，**不刪不改**
`glossary.db`。至少量測：

1. `len(source) <= 1` 條目全列（28 條）
2. 語用/語氣標記類是否違反 speech marker stoplist 契約（`glossary-guidelines` 相關節）
3. 書名/作者名變體重複條目
4. 每章命中數分布（≥80% 章節命中的 716 條清單）
5. 短條目（≤2 字）造成的字元佔比（ch2 = 38%）

刪除/合併一律留待主上裁決（另開任務），本任務只交報告。

## 非目標

- 不改 `cfg.llm.max_tokens`（ledger 對齊服務端 n_ctx，屬部署層）
- 不改 regional `review` stage block（45,668 chars 是既有 append-only 注入契約
  `regional-injection.md`／`prompts-conventions.md` §23）
- 不改 consistency／translator 既有已達標路徑
- 不改 glossary.db（R6 只出報告）
- 不動 `pipe_p2.sh` / `pipe_all.sh` 的 `--qa`（另一獨立缺陷，見 §遺留）

## 遺留（另案，不在本任務）

- `pipe_p2.sh:13` 與 `pipe_all.sh:16` 用 `trans_novel review --qa`，但 `review`
  子命令只有 `--chapter`（`cli.py:1524-1532`），`--qa` 在 `translate`（`cli.py:1227`）。
  → 需主上決定：(a) 腳本改 `translate --polish --qa` + `review`；或 (b) 確認
  `config.pipeline.review: true` 已讓 `translate` 內跑過 review，第二次 `review`
  是刻意的重審還是重複成本。

## 驗收（可觀測）

1. 重跑觸發指令不 abort：
   `uv run trans_novel review "./onethree-那些年，属于我的校园女神（改写）.epub"`
   → stdout 出現 `Agent 审校完成`；`events.jsonl` 出現 `review_finished` 且
   `status != "failed"`；全檔不含 `请求总帐不足`。
2. 預算證明：新增事件 `review_chunk_budget`（欄位 `chapter` / `chunk_base` /
   `segment_count` / `est_tokens` / `budget_tokens`），重跑後
   `jq -r 'select(.event=="review_chunk_budget") | .est_tokens' events.jsonl` 的最大值
   ≤ 95,904。
3. 注入縮減證明：`reviews/<id>/rounds/` 內既有 `initial-*.json` trace 的請求 chars
   對比修前基線（ch2 chunk0：208,166 → 預期 < 96k×1.4）。實測對照寫入實作報告。
4. 潤色路徑：對含未潤色段落的章跑 `uv run trans_novel polish <input>`（或 translate
   到新段落）→ 無 `请求总帐不足`；ch2 首子批 est 由 128,515 降到 ≤ 95,904。
5. 回歸：`uv run pytest tests/test_review_agent.py tests/test_review_polish.py
   tests/test_llm_budget.py tests/test_consistency_budget.py tests/test_cli.py`
   全綠；`uv run ruff check trans_novel` 無新增。
6. LEGACY 不變：ledger 未配置時（測試用 FakeClient + `max_tokens=None`）既有
   review 行為與 prompt byte-identical（既有測試守）。
