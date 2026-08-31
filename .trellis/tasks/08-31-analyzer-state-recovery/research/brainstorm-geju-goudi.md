# 腦暴記錄 — 第一性原理 + geju 格局 + goudi 落地

> 任務：`08-31-analyzer-state-recovery`。本檔記錄規劃階段的腦暴產出，
> 並整合 @oracle（ora-1）對抗性審查的兩個 P0 發現。

## 1. 第一性原理重導

- **根本問題**：分析失敗被序列化成「分析完成且無證據」。
- **第一性**：每章分析結果應帶 **狀態 + 指紋 + 有界恢復**；失敗不可偽裝成功。
- **推論**：病根不在模型參數（Oracle 已砍調參數方案），而在「結果沒有狀態化」。
  修法核心 = 分析結果狀態化，不是調模型參數（對齊 Oracle 主病裁決）。

## 2. geju 格局判斷

**Thesis**：把「分析結果狀態化 + 有界恢復 + 可再進入的 understand 命令」是正確方向；
但現行 design 有兩個 P0 讓它尚不可開工。

**Bold Takes（該砍/該留）**：
- 砍掉「冪等只看 key 存在」舊判定（`understanding.py:164-166`）。
- 砍掉「外層再 recover」造成 4 次請求的兩級重試衝突 → **只留一個 retry owner**（UnderstandingService 管 physical request budget）。
- 砍掉「顯式傳 `retry_empty=False`」——正常路徑不傳、不寫 migration 欄位（保持 byte-identical）。
- 保留完整 `build()` 路徑（migrate/finalize/glossary 同步）。

**Options 表**：

| 路徑 | 內容 | 裁決 |
|---|---|---|
| Conservative | 只加狀態欄位，不動 retry 結構 | 不夠：兩級重試衝突仍在 |
| Clean target | 單一 retry owner + 明確 outcome（scope/failure_kind/physical_request_count）+ 指紋含完整 prompt 輸入 | 目標態 |
| Staged | 先 Commit 1 縮版（單一 retry owner + 狀態機 + 指紋），再 Commit 2（understand + UnderstandingRunOptions） | **推薦**（對齊 Oracle 最小切面） |

## 3. goudi 落地壓力測試

- **Landing Judgment**：**GO**（方向對），但現 design 需先修兩個 P0 才開工。
- **最小可行切面（第一刀）**：單一 retry owner + 狀態機（valid/suspect_empty/empty_confirmed/failed）
  + 指紋 + exact-two-request fixture。先不做完整 profile fingerprint 的 prompt hash、不做 CLI。
- **Cut List**：不調模型參數、不做 OpenCC（Commit 3）、不做 thinking/溫度實驗（另案）、不加多餘功能。
- **Stop Rule**：新 analyzer profile 前 10 樣本 ≥3 次 suspect_empty → 停用該 profile。
- **Next Move**：先修 design.md 的兩個 P0，再動工 Commit 1。

## 4. Oracle 對抗性審查 P0/P1 摘要（ora-1）

**P0-1（retry_empty 與冪等）**：舊章缺狀態即 pending 會讓所有已有 chapter_analysis 的書重跑，
違反 byte-identical。修法：一般 prepare/translate 對無狀態舊資料保持原判定、不寫 migration 欄位；
只在 understand 恢復範圍內重新分類 legacy 空結果；正常路徑不顯式傳 False。

**P0-2（兩級重試衝突）**：現有 `analyze_chapter` 已可能請求 2 次（8000→4000），外層再 recover →
一次操作達 4 次，與「恰 1 次 / ≤2 次」矛盾。修法：只留一個 retry owner（UnderstandingService 管預算），
Analyzer 提供「單次、指定 window、指定 profile」呼叫；每個 recovery epoch 最多 2 個 HTTP 請求。

**P1**：
- 狀態機：`failed` 現無法產生（`analyzer.py:616-640` 吞例外回 {}）；`pending` 歧義；
  `empty_confirmed` 應只表示「可解析回應 + 兩經准入後全空」。
- 指紋：漏掉實際 prompt 輸入（src/tgt/book_brief/known_context/NER 規則）；溫度在全域/逐 tier `sampling`；
  profile hash 該含 provider/model/tier/thinking/sampling/max_tokens/prompt version。
- `_classify` 漏 `style_note`；「准入後全空」≠ 模型原始回覆全空。
- `understand` 完整 build 不保證未指定章 0 請求（reconcile_bible/finalize_style/synopsis 是全局副作用）。
- `reasoning_effort: low` 未驗證（client 單測只證 payload 組裝；server 是否採納未知）。

## 5. 對 design.md / implement.md 的修訂指令

1. §2.1 狀態：加 `in_flight` 或明確不持久化 pending；`failed` 可產生（Analyzer 回傳 outcome）。
2. §2.2 指紋：`source_window_fingerprint = sha256(實際 src[:8000])`；
   `analyzer_profile_fingerprint = canonical JSON hash`（provider/model/tier/thinking/sampling/max_tokens/prompt version/src/tgt）。
3. §2.3 有界恢復：單一 retry owner（UnderstandingService 管預算）；每 recovery epoch ≤2 請求；
   Analyzer 單次呼叫（指定 window/profile）。
4. §2.4 understand：`UnderstandingRunOptions(chapter_indices, retry_empty_confirmed)`；
   正常路徑不顯式傳 False；驗收 = 未選章 `Analyzer.analyze_chapter` 呼叫數 0；全局 merge/synopsis 副作用另列。
5. `_classify` 輸入含 `style_note` + `accepted_claim_count` + `raw_response_nonempty` + `meaningful_style_count`。
