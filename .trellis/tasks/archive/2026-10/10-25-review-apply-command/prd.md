# review-apply 命令：把 Review 影子修改建议落进正式章节

## Goal

新增 `trans-novel review-apply` 命令（纯落盘、零 LLM）：读取指定 review 运行的
`result.json` `changes`（每章每段一条 `suggested_target`），经交互选号确认后把
建议写回 `chapters/ch<N>.json` 的 `segment.target`，附 before/after 快照可回滚。

## 背景与确认事实（已核实，勿重复勘察）

- 2026-10-25 实测（state/全裸が合法…/reviews/）：review 修完的 131 筆影子補丁
  從未寫進 chapters——兩次 review `content_digests` 全同；第 4 次 review 重報
  同位置 issue 105 個。根因：review 是只讀階段（`review_workflow.py:3`、
  `cli.py:1581`），`changes[].suggested_target` 全庫無 consumer。
- changes 結構（`review_workflow.py:119-160 _review_net_changes`）：
  `{chapter, index, suggested_target, issue_keys, review_result}`；
  `index` 為 `enumerate(chapter.text_segments)` 的 text_index 位置座標（本書
  與 `segment.index` 欄位值恰巧相等，但 apply 以 enumerate 位置為準——
  `text_segments` 過濾空白 source 段，兩者可分歧）。
- `result.json.issues`（盲審後仍 open 的未解問題）沒有有效補丁，apply 套不了；
  apply 僅落地 `changes`，不代表全書乾淨。
- 陷阱：running/failed 運行的 result.json issues/changes 均為 0 或殘缺
  （run-20261025-162652、run-20261025-211021）→ 只准取 status=completed 來源。
- 可複用機制（polish 已踩過）：`store.lock()`（fcntl 不可重入）、
  `write_json_atomic`、`StageRun` before/after 快照骨架（polish_run.py:27-114）、
  `content_digest`（runstore.py:798）與 review 側 `_review_content_digest`
  （review_workflow.py:90，基於 eff+target）。
- `nlp/grep.py:233 parse_selection` 為選號 SSOT（`1,2 3-5` / `a` / `r`）；
  消費端：cli.py:2462（nlp fix）、cli.py:2752（speech fix）。暫無 `-N` 語法。

## Requirements

- R1（命令）：`review-apply <input>`；`--review-id` 可选（默认取最新
  status=completed 的 review； running/failed 一律不選並報錯說明）、
  `--chapter` 可选（限選 scope 該章結果，全書 run 亦視為覆蓋該章）、
  `--all` 非交互全選。
- R2（交互選號，主上 2026-10-25 裁示）：仿 `nlp fix` 选号風格——逐條列出
  `[n] ch<chapter> seg<index> 舊 → 新` 後 stdin 提示
  `选号（如 1,2 3-5 -11 / a=全选 / r=全拒；回车=全拒）：`。
  `parse_selection` 擴 `-N`/`-N-M` **排除**語法；回傳擴 4-tuple
  `(selected, accept_all, reject_all, excluded)`；`a -5` 由呼叫端以總數折算。
  兩既有消費端同步改 4 值解包（向後相容：過去 `-N` token 被忽略）。
- R3（新鮮度閘）：寫模式下重算 `review_content_digest` 與該 review
  `content_digests` 比對；不一致 → 拒絕（Exit 1、零寫入），提示先重跑 review。
- R4（冪等）：`suggested_target` == 現行 target 的段跳過並計數（不重複寫）。
- R5（快照與落盤）：`store.lock()` 內逐章 load → enumerate 位置改
  `segment.target` → `save_chapter`；有變更章才寫 before/after 整章快照於
  `state/<book>/applies/apply-<ts>/`；`write_json_atomic`。
- R6（記錄）：result.json 記 `scope / content_digests / source_review_id /
  applied[] / skipped_idempotent / unresolved_issue_count`；事件
  `review_apply_started/finished`；usage.json 零增量寫一次（無 LLM，
  不走 flush_usage）。
- R7（不動 polished / source / 段拓撲）：僅改 `target`；禁 `segment.index`
  查找回退。
- R8（輸出）：打印「套用 N 段 · 冪等跳過 M · 未解 issues K 項仍需 review」+
  提醒 assemble 重建導出物才反映新文本。

## Acceptance Criteria

- [ ] AC1：R4 冪等——同批建議中 suggested==現值 的段 0 寫入且計數正確。
- [ ] AC2：R3 拒絕——手動改一章 target 後 apply 被拒，Exit 1、零寫入。
- [ ] AC3：選號——`1,2 3-5`、`1-31 -11`、`a`、`r`、回車五種輸入的
  selected/excluded 折算正確（`parse_selection` 決定性測試）。
- [ ] AC4：快照——每個被改章的 before 快照存在且 diff 只含 target。
- [ ] AC5：最小寫入——未選段、未觸章 byte 級不變；`polished`/source 不動。
- [ ] AC6：來源閘——`--review-id` 指到 running 運行 → 報錯拒用
  （run-211021 反例）。
- [ ] AC7：真書演練——對實書 `--all` 套用 131 筆 → `assemble` 重渲後
  `review --chapter 2` 不再重報 ch2 seg12；全量 pytest + ruff 綠。

## Out of Scope

- 不套用 `issues` 未解問題；不做 per-issue 挑選 UI / Web 面板（後續 task）。
- 不改 review / qa 命令的只讀性；不嵌進 translate 一鍵流程。
- 不做自動回滾命令（手動以 before 快照覆回已足）。
