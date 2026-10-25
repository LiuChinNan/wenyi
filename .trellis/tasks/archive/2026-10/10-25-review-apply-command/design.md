# design.md — review-apply 命令

## 1. 模塊邊界（orchestrator-architecture 契約：領域邏輯歸 service，Orchestrator 不動）

| 檔案 | 新/改 | 內容 |
|---|---|---|
| `trans_novel/pipeline/review_apply.py` | **新** | `ReviewApplyService`（_domain service_）、`ApplyRunStore(StageRun)`、`ReviewApplyOutcome` |
| `trans_novel/cli.py` | 改 | 新增 `review_apply` 命令（rich_help_panel="质量检查"），直呼 service，不過 Orchestrator（與 `polish`/`review` 同型，B2 入口模式） |
| `trans_novel/pipeline/runstore.py` | 改 | 把 `review_workflow.py:90 _review_content_digest` **原樣搬移**為公開 `review_content_digest(chapters)`（與 `content_digest`/`source_chapter_digest` 同置；review 是新鮮度判定共用地點）；`review_workflow.py` 改 import（無 `_` 別名外部消費者，grep 已驗證僅自身 3 處） |
| `trans_novel/nlp/grep.py` | 改 | `parse_selection` 擴充 `-N` 排除語法（§3） |
| `trans_novel/nlp/fix.py` 呼叫點 | 改 | `cli.py:2462`、`cli.py:2752` 兩處 4-tuple 解包 |

## 2. ApplyRunStore（仿 `PolishRunStore`，polish_run.py:27-114）

- `StageRun(prefix="apply", root_name="applies")` → `state/<book>/applies/apply-<ts>/`
- `result.json` 契約：`apply_id / status / termination / scope / content_digests /
  source_review_id / started_at / finished_at / summary / applied[] / error`
  （`applied[]` 每段：`{chapter, index, review_result, issue_key_count}`——不複製
  suggested_target，SSOT 仍在 reviews/*/result.json）
- `before/`：**僅有變更的章**才寫整章快照（`before/ch<N>.json`，回滾源）；
  `after/` 同構。零變更不建 before/。
- usage：零 LLM —— `save_usage({"totals": {}})` 一次（對齊 StageRun 慣例），
  不呼叫 `flush_usage`（無 client 增量可記）。

## 3. 互動選號（主上裁示：仿 `nlp fix` 选号風格）

```
[1] ch2 seg12  在市中心一間漂亮的飯店大廳裡，我嘆了口氣。 → 在市中心一間漂亮的飯店休息室裡，我嘆了口氣。
[2] ch2 seg64  …（舊 → 新各截半，全文給 row 行尾）
```

提示語：`选号（如 1,2 3-5 -11 / a=全选 / r=全拒；回车=全拒）：` → `sys.stdin.readline()`。

**`parse_selection` 擴充（SSOT，nlp/grep.py:233）**：

- 新增語法 `-N` / `-N-M`：從選集中**剔除**（svn resolve 式）。回傳擴為
  4-tuple `(selected, accept_all, reject_all, excluded)`；
  - `1,2 3-5 -11` → `{1,2,3,4,5}`，excluded `{11}`（剔除先收集，結尾統一從 selected 減除；`a -5` → accept_all=True + excluded `{5}`，由呼叫端以總數 N 折算）
  - 舊 3-tuple 消費端（nlp fix / speech fix）同步改 4 值解包；語法變更對既有輸入相容（過去 `-11` 被靜默忽略、無行為）。
- 排除超出編號範圍 / `a`、`r` 混數字 token：維持既有「容忍忽略」語義，`r` 優先級與現況一致（不混用提示中說明）。

## 4. service 流程（`ReviewApplyService.run(input, *, review_id, chapter, all, progress)`)

1. `_runstore_for` + `store.exists()` 早退；status 檢查：`manifest` 各章 `STATUS_DONE`（沿用 polish R3 語義，僅檢查將觸及的章）。
2. **來源 review 解析**（R1）：
   - `--review-id` 指定 → 該目錄 result.json 必須 `status=completed`；
   - 預設 → `_iter_review_results_newest` 倒序取第一個 `status=completed`；只有 running/failed 的運行 → 報錯列出目錄名與狀態（run-211021 實錘防誤選）。
   - `changes` 空 → 早退「此 review 無修改建議」。
3. **載入 `changes[]`**：`(chapter, index)` 座標 = review 之 `enumerate(text_positions)`（`_review_net_changes` SSOT）；`review_result` 原樣透傳。
4. **新鮮度閘（R3）**：`review_content_digest(load_all)` 與 result.json `content_digests.context` 比對（全書 run context==subject；章級 run 另比該章 subject）。不一致 → ValueError → Exit 1，零寫入（提示先重跑 review）。
   - 例外：apply 本身造成的重放（同一 review 第二次套用）——per-location 冪等由 R4 吸收，不在 digest 層特判（digest 必已不匹配 → 第二次 apply 會被閘擋；**這是預期行為**：冪等性只保證「同批建議不重寫」，不保證「任意重新套用」，AC1 的兩次套用都以 fresh review 為前提）。
5. **鎖內執行**（`store.lock()`，fcntl 不可重入 —— 鎖內只調 `load_chapter/save_chapter`，不調任何再取鎖的 apply 流程）：
   - 逐 `load_chapter(ci)`，`segs = chapter.text_segments`；`segs[pos].target = suggested_target`（以 enumerate 位置定址，禁 `segment.index` 查找）；`segment.polished` / source / 段拓撲不動（R7）。
   - `suggested == 現值`（冪等 R4）→ skipped_idempotent++，不寫該章。
   - 該章有 ≥1 變更 → before 快照 → 原位改 → `save_chapter` → after 快照。
6. **記錄**：`result.json`（§2 契約）、事件 `review_apply_started/finished`（store 事件日誌）、打印摘要「套用 N 段（冪等跳過 M）· 來源 review <id> · 未觸及未解 issues K 項」+ 提醒 assemble 重建導出物才反映新文本。
7. 錯誤路徑：任何異常 → `run.finish(status="failed", termination="error", ...)` 再 raise（review_workflow 錯誤路徑同構，先落盤再拋）。

## 5. 決策軌跡（geist/裁示）

| 決策 | 選擇 | 被否的替代 | 為什麼 |
|---|---|---|---|
| delta SSOT | 直接讀 review `result.json` | 持久化 pending_fixes.json | 雙源漂移（hai-ssot） |
| 驗證層 | 零 LLM（盲審已完成） | apply 再驗證一次 | 純開銷 |
| 座標 | enumerate(text_segments) 位置 | `segment.index` 查找 | 兩者可分歧（空白 source 段過濾），review SSOT 是位置不是 index 欄 |
| 交互模式（主上 2026-10-25 裁示） | 仿 nlp fix 选号（1,2 3-5 -11 / a / r），擴 `-N` 排除 | dry-run 預設 / 直接寫入 | 一条命令完成挑選+確認，與既有交互慣例對齊 |
| 非交互 | `--all` 全選（等價選 a） | 無 | CI / 批處理腳本需要 |

## 6. 風險與回滾

- 主要爆炸半徑 = `chapters/ch<N>.json`。三道閘：completed-only 來源、digest 拒絕、per-chapter before 快照。
- 回滾 = `applies/apply-<ts>/before/ch<N>.json` 原樣覆回（與 polish 快照同構）。不做自動回滾命令（手動覆回已足，YAGNI）。
- `parse_selection` 簽名 3→4 影響兩既有交互命令：行為僅新增「過去被忽略的 `-N` token」生效；測試端既有 `1,2 3-5` 斷言不改其值。

## 7. 不做（Out of Scope，見 prd.md）
