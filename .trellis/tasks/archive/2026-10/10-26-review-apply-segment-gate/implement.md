# implement.md — 逐段新鮮度閘執行計劃

## 步驟

1. **管線側（R1）**：`_review_net_changes` changes append 增 base_target；
   `tests/test_review_workflow.py` 既有斷言鍵同步 + 新增 base_target 斷言。
2. **service 側（R2-R4/R6）**：
   - `_list_candidates`：viability 條件改 `completed ∧ changes 非空`；
     刪 digest 類剔除與 `_no_source_message` 中糾纏語。
   - `_merge_results`：刪 ctx 互檢；row 保留 `base_target`
     （從 change dict 帶上）。
   - 逐段三態篩：pending / idempotent / stale 三流（鎖外現值讀取沿用既行的
     pending 準備段——其位置即現行 pre-filter 段，改判準即可）。
   - summary 增 `stale_skipped`；`_cancelled_outcome` 同步字形。
   - 空集 ValueError message 更新（含三態計數）。
3. **CLI**：成功輸出補 `stale_skipped N`（>0）；其他零改動。
4. **測試（test_review_apply.py）**：
   - fixture 全面帶 base_target 重造；舊 42 支斷言同步（viable/排除清單相關）。
   - 新增：AC1 凍結殺除（apply ch2 後 ch3 仍可用，同 fixture 兩輪 service 跑）
   - AC2 三態、AC3 舊格式 fail-soft、AC4 空集訊息、`stale_skipped` 欄、
     STATUS_DONE 閘不回歸、menu 不再出 digest 剔除語。
5. **驗證命令**：`uv run pytest tests/test_review_apply.py tests/test_review_workflow.py -q`；
   全量 `uv run pytest tests/ -q`（僅既有 smoke 環境失敗可受）；
   `uv run ruff check trans_novel/ tests/`。
6. **AC5 真書演練（parent 做）**：實書選一覆蓋多章的 review 逐章 apply 兩章後
   第三章仍可用。

## 風險檔 / 回滾

- review_workflow 契約面僅增一欄（寫出不讀入）→ 既有讀者零影響。
- 回滾 = git revert 單 commit。
