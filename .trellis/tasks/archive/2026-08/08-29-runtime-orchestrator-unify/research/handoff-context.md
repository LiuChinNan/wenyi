# Handoff — Runtime vs Orchestrator 大重構（Direction B 結構性後果）

> 產出脈絡：upstream v0.5.1 同步任務（`.trellis/tasks/08-29-sync-v0.5.1/`）完成後的 @oracle 架構審查結論。
> 本文件是給下一個 session（執行大重構）的高熵上下文。讀完即可開工，不需回溯本對話。

## 目標（一句話）
刪除 `Orchestrator` 內 ~3,860 行 legacy domain implementation，讓 `PipelineRuntime` 成為唯一 Agent 持有者與唯一執行路徑（services only）。

## 根因證據（file:line；來源 = @oracle 審查 + 構造案例重現，符合 AGENTS.md 證據規則）

### 雙 Agent 持有 → `source=auto` 語言分叉 [KNOWN] HIGH
- `trans_novel/pipeline/runtime.py:1-9` 宣稱唯一持有全部 Agent；但 `trans_novel/pipeline/orchestrator.py:204-207` 又自建 `Polisher/BackTranslator/Reviewer/Translator`。
- `runtime.py:322-332` `apply_language()` 更新 runtime agents 但**漏掉 runtime `backtrans`**。
- `orchestrator.py:2583` `_apply_language()`（更新 legacy agents）在整條 pipeline **無呼叫路徑**；標準啟用路徑走 `preparation.py:240-244` → `runtime.apply_manifest_languages()`。
- Review service 被注入 legacy callback（`orchestrator.py:211-215`），而 review 實際優先走 callback（`review_workflow.py:373-383`）→ 新 service 被強制導回 legacy `_review_chapter()`（`orchestrator.py:332`）。
- **構造案例重現**（最小樣本實測，可重跑驗證）：
  ```text
  PipelineRuntime(auto).apply_language("ja")
  → {"config": "ja", "translator": "ja", "backtrans": "auto"}          # backtrans 漏同步
  Orchestrator(auto)._runtime.apply_language("ja")
  → {"runtime_reviewer": "ja", "legacy_reviewer": "auto",
     "legacy_translator": "auto", "legacy_polisher": "auto",
     "legacy_backtrans": "auto"}                                        # legacy 全沒同步
  ```
- 影響：預設 `Config.source_lang="auto"` 時，legacy review/polish/backtranslation 帶 `auto` 進 prompt，新 service 帶 `ja`——同一本書兩套語言狀態。

### Orchestrator 不是 façade；新舊 implementation 並存 [KNOWN] HIGH
- `orchestrator.py:1-17` 文件宣稱不直接依賴 agents/NLP/thread pool/狀態；實際 `orchestrator.py:35-93` 直接 import 全部。
- 待刪 legacy 方法：`_review_chapter`(:332)、`_process_batch`(:657)、`_translate_chapter`(:3515)、`_resume_batches`(:138)、`_apply_language`(:2583)。
- 平行 service 版本：`translation.py:39`、`review_workflow.py:1399`。

### 雙 Store：同名實體、不同生命週期 [KNOWN] HIGH
- 新：`trans_novel/review/evidence.py` + `trans_novel/review/run_store.py`（自管 JSON atomic write）。
- 舊：`trans_novel/pipeline/review_evidence.py` + `trans_novel/pipeline/review_run.py`（繼承 `StageRun`；`orchestrator.py:88-89` import 舊版）。
- `review_workflow.py`、`agents/review_loop.py` 用新位置；orchestrator 用舊位置。兩份 code 已分叉。

## 重構方向（oracle 裁示，主上同意）
1. Service implementation 為**唯一**執行路徑；刪除 Orchestrator 自建 Agent 與 legacy callback 注入。
2. 測試 seam = 注入 protocol/function 到 Service constructor；**禁止** service→façade 反向導回。
3. 保留 `trans_novel/review/*`；`pipeline/review_*` 先標 `DEPRECATED`，legacy path 移除後刪除。
4. `apply_language()` 必須同步 `backtrans`。
5. 邊界規則（沿用）：改既有命令→原位改；上游沒有的新功能→新命令檔；doc 同步。

## 硬約束（主上 guideline，違反即停）
- **LLM auto merge 是目標**：不加任何 LLM QA/review/回譯步驟，減 LLM 開銷；只有主上最愛的書才手動 review。
- **空想 error 不參與決策**（AGENTS.md 最高優先）：任何錯誤聲稱需 state/ 實例或構造案例重現，附出處。
- 最小化修改；不做無關重構、不順手格式化。
- 禁 <5 行 thin wrapper、禁新增小類；重複邏輯抽公共函式。
- 命名：Art of Readable Code + CEFR B2（領域名詞/慣用縮寫除外）。
- early-exit 降縮排；SSOT；不加新 fallback。

## 現狀基線（refactor 起點，已驗證）
- 分支 `my-v0.5.1` = v0.5.1（base `d5f4af6`）+ merge `feat-v0.4.1`（209c style 層）+ 4 個 port checkpoint + schema-key fix。
- checkpoint 鏈：`546d7bd`(cli) → `491d01c`(canonical/style vote) → `e1bffc6`(orchestrator port) → `42d253f`(schema keys 正規化)。僅本地，未 push。
- 測試：**1301 passed / 77 failed / 12 skipped**。77 = 58（v0.5.1 既有 env：test_llm/test_usage/test_llm_retrying/test_srt）+ 5（`test_architecture_boundaries` **故意失敗**——主上選擇保留 user-arch，Orchestrator 直接暴露 `_sample_text`/`_review_chapter`/`_translate_titles`；**重構完成後這 5 個預期反轉為綠**）+ 14（session 起點既有：test_review_agent 3、test_glossary 1、test_evidence_merge::TestEndToEnd 1、test_assemble 2 等）。
- `feat-v0.4.1`（c096291）與 `main` 未動。`unused/events.jsonl`、`unused/.events.lock` 是測試產物，保持未暫存。
- 驗證指令：`uv run pytest -q`、`uv run ruff check .`。

## 未決策項（重構時一併請主上裁決）
- **Review 是否退出預設 `run_all`**：code 事實 [KNOWN]——`config.yaml:44-60` 開 review+agent loop+fix loop+兩輪 clean confirm；`review_workflow.py:695-703` 只寫 shadow overlay，永不 merge 回正式 chapter。但實證面：全人類這本書的 state/ **無 review 產物、usage.json 無 review 階段紀錄**（review 從未在此書跑過）→「成本白付」影響標 [INFERRED]，不參與決策。方向候選：(a) 把已通過盲審的 patch 寫回正式 chapter（符合 auto-merge），(b) review 移出預設流程、只留顯式命令。

## Suggested skills
- `trellis-before-dev` — 動工前讀 `.trellis/spec/backend/` 相關指南
- `hai-architecture` — APoSD 視角審雙路徑拆除順序（先拆 callback 還是先拆 store）
- `hai-razor` — legacy 方法 Keep/Merge/Delete 逐項裁決
- `trellis-check` — 收尾全範圍驗證

## Redaction
無敏感資訊（無 API key／密碼／PII）。
