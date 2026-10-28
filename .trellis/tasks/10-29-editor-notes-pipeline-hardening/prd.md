# editor notes 硬化：資料遺失修復＋結果回報＋章級併發＋一級 step

## Goal

把 `editor notes` 從「掛在 review 尾巴的 hook」升為 pipeline 一級公民，並修掉審查發現的唯一不可逆風險（生成失敗清空已付費註記）。

## 來源（2026-10-29 審查，`9be4c06~1...HEAD` 兩軸＋架構審查）

| # | 缺口 | 證據 |
|---|---|---|
| P0 | **生成失敗會刪掉候選段的既有註記** | `pipeline/editor_notes_run.py:93-101` 依 `refreshed` 無條件刪；`agents/base.py:50-88` `_ask_json` 失敗回 `default={}`，與「模型判定不需要」不可區分。實測 probe：detect 成功 + generate 拋錯 → `notes_replaced: 1`、舊註記變 `None` |
| P1 | **主流程不回報註記結果** | `orchestrator.py:503-515` 回傳 dict 無 notes 鍵；hook 回傳值 `:481-483` 丟棄。使用者跑完 `pipe_p2.sh` 無法得知註記狀態（2026-10-28 實際困惑來源） |
| P2 | **章級零併發** | `editor_notes_run.py:172` 純序列；檔內 `ThreadPool` 出現 0 次。39 章 3,036 段估 ~80 分；模板 `review_concurrency`／`chapter_analysis_concurrency` 已有 wave 契約 |
| P3 | **非一級 step** | `orchestrator.py:48` `ALL_STEPS` 無 notes；`translate` 有 `--review/--polish/--qa` 覆寫卻無 `--notes`，只能改 config 檔 |

## 需求

### A. 生成失敗不清存量（P0，先做）

- 替換語義由「本輪被偵測為候選」改為「**本輪該段該 kind 生成成功**」。
- 生成失敗（LLM 例外、JSON 解析失敗、`notes` 非 list）→ 該批所有候選段的該 kind 舊註記**原樣保留**。
- 生成成功但模型對某候選段不給註記 → 視為「模型判定不需要」，照舊移除（既有語意不變）。
- 部分成功：同一段候選兩個 kind、只有一個 kind 生成失敗 → 只保留該 kind 的舊註記。

### B. 結果回報（P1）

- `run_steps`／`_finish_steps_locked`／`run_review` 回傳 `editor_notes` 摘要（含 enabled/kinds/notes_written/notes_replaced/chapters）。
- `translate` CLI 在收尾印一行註記摘要（總閘關閉 → 不印）。

### C. 章級併發（P2）

- 新 `PipelineConfig.editor_notes_concurrency`（預設 1，`ge=1, le=8`），模式比照 `chapter-bible-reconcile §10`：wave 內 LLM 並行、**主線程依章序落盤**。
- `=1` 時與現行序列實作 byte-identical（產物＋事件序）。
- 章級隔離前提：每章 `meta` 寫入獨立檔，`_apply_notes` 只碰當前章。

### D. 一級 step（P3）

> 2026-10-29 主上修正：**editor notes 不需要在 review 後才能跑**——註記只依賴定稿譯文
> （translate＋polish），review 不是前置。故 notes 改成緊接 translate 之後、review
> **之前**的獨立 step，並移除 `run_review` 內的自動 hook（不再搭 review 便車）。

- `ALL_STEPS` 加入 `notes`（位置：translate 之後、review 之前）。
- `_finish_steps_locked` 開頭（glossary_scope 之前）執行：`if "notes" in steps:`（取代原
  `{"review","assemble"} & steps` 的隱式觸發與 review 後位置）。
- `run_all` 依 `config.language.editor_notes` 決定是否加 `notes` step。
- `run_review` 移除 hook：`review` 指令（`steps=={"review"}`）**不再**順帶產生註記
  （單獨補跑請用 `trans-novel editor-notes` 或 translate 全流程）。
- `translate` 新增 `--notes/--no-notes` 覆寫總閘；`--chapter` 模式與其他收尾旗標同樣列為不可併用。

## 約束（不做）

- 不動 registry／三閘／渲染契約（本次只動 orchestration 與替換語義）。
- 不移除 `EditorNote.at` 欄位（存量 state 相容；清理另案）。
- 不重跑實書全書註記（成本 ~500k tok）；驗證用 fake provider ＋合成書。
- 不改 prompt 文案；不新增 prompt 專用測試檔。

## 驗收標準（可觀測）

1. **P0**：`detect` 成功 + `generate` 拋錯 → 舊註記仍在、`notes_replaced == 0`（新回歸測試）；成功但回空 → 舊註記移除（既有語意不回歸）。
2. **P1**：`run_steps` 回傳 `result["editor_notes"]["notes_written"]` 可用；總閘關閉時為 `None`。
3. **P2**：`editor_notes_concurrency=1` 與 `=2` 對同一 fake 書產生**完全相同的 state**（逐章 JSON 相等）；config 非法值（0／9）ValueError。
4. **P3**：`steps={"translate","notes"}` 會跑註記；`steps` 無 `notes` → 不跑；`steps={"review"}`
   **不跑**註記（與 review 解耦）；`translate --no-notes` 不跑且 `--chapter` 併用報錯；notes
   在 review **之前**執行（事件序可驗）。
5. `uv run pytest` 全量綠（排除 worktree 已知髒 test_docx／test_cli／test_glimmer_zhtw_smoke）；ruff 綠。
6. spec `prompts-conventions §28`／`orchestrator-architecture` 同步；index 掛行。
