# Lane 1（M1a）trellis-check 報告 — inline 執行（deviation 紀錄）

> Deviation：`trellis-check` sub-agent 三次 dispatch（ses_e9ba55961ffeLZRT3Tgc8niPqA）皆因
> host 層 model unavailable（headroom-goo/glm-5.3-flash）失敗 → 依 fallback 由主 session
> 親審（2026-10-23）。workflow-state 非 inline 變體，此為基礎設施故障的例外處置。

## 檢查項判定

| # | 項目 | 判定 |
|---|---|---|
| 1 | spec 契約（llm-replay-and-echo-guard / llm-output-preservation / error-handling） | ✓ 滿足（only-success put 保留；無長度型丟棄；逾時語意不倒退） |
| 2 | prd AC#1 | ✓（併發同 key 計數==1、`llm_inflight_coalesced`、錯誤不回放、輪級重入不重送——測試覆蓋） |
| 3 | design §1 對照 | ✓ put 先於 ev.set()；loop 重入禁遞迴；逾時逸出重打；gemini/xo-compat `provider_timeout` 來源正確 |
| 4 | 輪級 fingerprint 生命週期 | ✓ 同輪 in-flight 限定（finally pop）；主鍵含全量輸入（MD5，確定性） |
| 5 | `_inflight_wait_override` | ✓ 測試專用後門，僅 None 預設、生產不設定（無死碼泄漏風險質變） |
| 6 | §10 wave 並行契約 | ✓ 無事件序變更（單飛閘不 emit 事件；LLM telemetry 完成序保留） |

##Inline check 找出並已修的缺陷（2 處，皆併發語意）

1. **base.py finally pop identity guard**：原 `self._inflight.pop(key, None)` 不驗 identity——
   先手逾時滯留 + 逸出者已重登記新 event 時，先手完成會誤刪逸出者 event → 第三路重新註冊並再打
   provider。修：`if current is ev` 才 pop（`trans_novel/llm/base.py` finally 塊）。
   註：非死鎖（wait timeout 保底），屬重複保護的邊界強化，與本任務目標同向。
2. **understanding.py 輪級註冊 TOCTOU**：`holder is None` 檢查與 `inflight[key] = holder` 之間
   非原子——兩線程同時通過空檢會各自成先手、各自打 provider（恰是 M1a 要擋的重複）。
   修：check-and-place 同持 `_canonicalize_inflight_lock`（雙資格單鎖內完成，`first_mover` 判定）。
   且接管路徑 pop 加 identity guard（兩個逾時等待者併發接管不互刪）。

## 驗證結果

- `uv run ruff check`（Lane 1 全檔）：All checks passed
- 定向 pytest（coalescing + replay_cache + chapter_bible_reconcile + canonical_vote + evidence_merge）：
  **142 passed**
- 全套 pytest：**1992 passed / 3 failed / 12 skipped**
  - 3 failed = `tests/test_docx.py` ×2（docx 輸出格式 CLI 未支援）+ `tests/test_term_type_guide.py` ×1
    （`DATE` 未入 `_TERM_TYPE_GUIDE`）——**pre-existing 既有債**，與 Lane 1 檔案零交集、
    不屬本任務任何 lane；不修，留待主上裁量。

## 遺留注意（非阻塞）

- 長滯留場景（provider > 600s）下 timeout 逸出會造成「等價重打」——屬設計內行為（不連坐），ROI 記錄於 lane1-evidence-gate.md。
- 跨進程 stale cache（web/refine 進程）風險不變，Out-of-scope（design §6.1 停損規則）。
