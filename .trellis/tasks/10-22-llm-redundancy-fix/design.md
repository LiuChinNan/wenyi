# Design — LLM 重複請求修復

對應 research：`.trellis/workspace/LiuChinNan/research/2026-1022-llm-request-redundancy-review.md`（三輪章）。
本檔只寫技術設計；需求與驗收在 `prd.md`。

## 1. M1a — client 層 in-flight coalescing

### 現狀（證據已收口）
- `trans_novel/llm/base.py` `complete()`：`cache.get(key)` → miss 走 `self._complete` → 完成後 `cache.put(key, text)`。put 延後到回應完成 → **併發同 key 窗口全穿透**（14:11 同 key 18 秒内兩重打；14:16:23 秒級 5 連同 payload 僅後 4 次 memo 命中）。
- 錯誤路徑不 put（`only-success put` 契約，`llm-replay-and-echo-guard.md`）— 必須保留：14:04:05 的 7 分鐘空回應未入快取是**正確行為**（僅顯示 14:11:12 同 key miss 的謎點已縮小為「put 延遲 + 輪級重入」兩因）。
- `set_replay_cache` 有三個呼叫點（runtime.py:157 / cli.py:1446 / cli.py:2143）。實作時先驗證各呼叫點注入的是否同一 instance、canonicalize 路徑是否經過它（`grep canonicalize` → understanding.py:1303 → runtime.analyzer → agent._ask_json → runtime.client）。若發現異構 instance，視為 M1a 子缺陷一併修（統一走 runtime.client）。

### 設計
```
LLMClient:
  _inflight: dict[str, threading.Event | tuple[Event, str]]  # key -> 訊號
  _inflight_lock: threading.Lock

complete(messages, ...):
  key = build_replay_key(...)          # 既有
  cached = replay.get(key); if hit → 回放（既有路徑）
  with _inflight_lock:
      if key in _inflight:             # 併發同 key → 等第一筆
          ev = _inflight[key]
          釋放鎖; ev.wait(timeout=provider_timeout+slack)
          成功 → cached = replay.get(key) → 命中即回放（emit "llm_inflight_coalesced"）
                 逾時或原呼叫失敗 → 自行走 provider（不連坐）
          return
      _inflight[key] = Event()         # 註冊先手；put/replay.get 復用第一筆成果
  try:
      text = self._complete(...)       # 既有，錯誤 raise
      cache.put(key, text)
      return text
  finally:
      with _inflight_lock: ev = _inflight.pop(key, None); ev.set()
```
- 逾時語意：wait 用 `ev.wait(t)`，t 取 provider 層逾時 +30s slack；逾時者自行重新走 provider（避免永久卡死）。
- waiter 逸出後**以 loop 重入** get→註冊→provider 流程（禁遞迴）；多 waiter 情形依舊各自重入。
- `cache.put` 發生於 finally 的 `ev.set()` **之前**（成功序：put → set → waiter 見證事件後 cache.get 必中；失敗序：set 無 put → waiter cache.get 為 None → 重入自行重打，不回放錯誤回應＝only-success put 契約保持）。
- in-flight 表不持久化、不改 replay cache 格式、不設長度限制（保護原則不受影響）。
- canonicalize 輪級守衛（防禦第二層根因——同輪重入）：`understanding.py` `_reconcile_bible` 層加「同輪 in-flight canonicalize → 直接復用首次提案」旗標（普通 dict + lock 即可，非全系統鎖）。若調查證明 canonicalize 已過同一 client 的 coalescing，此守衛仍保留作為語意層保險（成本低）。

### 證據閘（先於 coalescing 編碼）[對抗性審查新增]
- 14:11:12 同 key miss 發生在 put 落地**之後**——coalescing 解釋不了它；cache 檔零 canonicalize 條目。
- 檢查 `set_replay_cache` 三呼叫點（runtime.py:157 / cli.py:1446 / cli.py:2143）是否同一 process 同一 instance；
  grep canonicalize→agent→client 全鏈確認無旁路 client。
- 判定樹：異構 instance → 統一走 runtime.client（M1a 修復主體）；跨進程 → coalescing 仍實作（便宜、
  確定排除 in-flight 窗口），但 ROI 預期重設並記入 research（跨進程鎖為 Out-of-scope）。

### 收口後的設計
- `tests/test_llm_inflight_coalescing.py`：fake provider 計數器 + 兩線程同 key → provider 只打一次；第二呼叫回放同文本；一分一敗時敗者不污染成功者。
- 輪級守衛測試：同輪第二次 canonicalize 呼叫復用。

## 2. M1b — prompt 穩定區前置重排（範圍：canonicalize + 單叢 voteMerge）

- `trans_novel/agents/prompts.py` `CANONICALIZE_USER`：動區（`$char_sources`/`$term_sources`）與穩定區（`$existing`/`$glossary_aliases`/`$sampling`）對調 →
  `book_brief → existing → glossary_aliases → sampling → char_sources → term_sources`。
- **對抗性審查擴大範圍**：`VOTE_MERGE_CHARACTER`（單叢主路徑）與 `VOTE_MERGE_TERM` 模板同樣「動區在前、穩定區在後」（canonical 區塊開頭、書風格基準+雙語政策在後），是 2015+601 請求類的 cache 毒源——同步重排為穩定區在前、per-叢/詞 canonical+evidence 最後。
- 近零語意變化：不改任何規則文字/schema；delta 放尾端使 vLLM chained-block 前綴吃滿穩定區。誠實註記：模型對 Section 順序有 recency 效應，行為非位元組級不變；以既有回歸測試 + 下輪 translate 實跑對拍為邊界（約束：不新增 prompt 專門測試）。
- 既有回歸測試若 pin 了 Section 順序 → 按新契約更新（更新點須在 commit 敘述列出）。

## 3. R4 — glossary render dedup

- 定位 render 已有對照表（選擇注入段）的 SSOT 函式（`grep "既有對照表\|render" trans_novel/glossary/`），在 cluster 迭代處依 source 鍵 dedup（保留首現，與既有行序契約一致）。
- 渲染層修復；db 不動；重複列的構造側（存入端重複鍵）僅記事件不阻塞。

## 4. M3 — vote_merge_term 批合併

- `analyzer.py` 新 `vote_merge_term_batch`（保留舊 `vote_merge_term` 單詞路徑做 fallback 契約）：
  - 輸入：最多 ~20 詞（config 開關 `bible.term_merge_batch_size: 20`，0=關閉回退單詞路徑——保守開關，主上可隨時關）。
  - prompt：共用 system（現有 system + 「逐詞獨立、各 source 僅對陳該詞」明令）；user = 穩定書級區塊在前 + 每詞 `【術語 canonical】source` 區塊依序鋪開（穩定區前置同時吃 cache 紅利）。
  - 輸出：`{"terms": [{...}]}`；解析後 count assert == 輸入詞數；缺詞/壞 JSON 詞走單詞 fallback（不連坐）；單詞結果寫入契約沿用既有 `_reduce_terms` 收尾路徑。
  - max_tokens 依批放大（顯式：批 N 詞 → max_tokens >= N × 單詞輸出上限，統一 100k 帳面已足，仍顯式計算防未來調參破保護）。
- 主上約束：**不新增 prompt 專門單元測試**；parse/count assert/fallback 是確定性邏輯，照常寫測試。

## 5. M2 — vote_merge_character 批合併（fallback-only）

- 僅同輪 fallback 叢入批（6-12 叢）；主 merge 單叢路徑原封未動。
- **Go/No-Go 閘（goudi 裁決）**：Lane 5 開工前須滿足兩條，否則 M2 降級為「跳過、留待下輪」——
  (a) M3 批合併實跑（或至少解析/回退測試）無品質回歸信號；
  (b) Lane 1-2 實測顯示 fallback 重投仍是主要殘餘浪費（否則 B2 封頂後的殘餘量不值得複雜度）。
- prompt 與 M3 同構：`{"characters": [{...}]}` keyed-by-canonical；驗證 gate：每筆 aliases 只收該叢 canonical 名字面命中（複用既有 source 命中檢查 `_valid_claim` 白名單閘，不新增長度閘）；count assert + 批內壞 JSON 叢局部 salvage 走既有單叢 fallback。
- 風險閘：叢間互抄由「輸出 aliases/token 必須命中該叢 source 清單」驗證，未命中即且回退，不寫入。

## 6. 兼容性 / 回滾

- 全部改動向後相容既有 state 格式（不改 manifest/analysis schema；批合併只改 LLM 呼叫形態與解析）。回滾 = git revert 單 commit 粒度（M1a、M1b、R4、M3、M2 各自獨立 commit 候選）。

## 6.1 全局停損規則（stop rule）

- Lane 1 證據閘證明重複主要來自跨進程 → coalescing 照做、ROI 記錄重設，不引入跨進程鎖。
- M3 批出現品質回歸信號（aliases 命中率下降 / 回退率 > 單詞路徑 2×）→ M3 回退 config 關閉，M2 自動不開工。
- 證據閘證明 M1b 佈局假設錯誤（canonicalize 實測 cache 高命中）→ M1b 範圍縮減至 voteMerge 模板（最不可能被 cache 部分救援的類），不硬做。
- 實測中 translate（PID 是否仍在跑，開工前 `ps -p 73310` 核驗）；跑完前不重啟該書管線。

## 不確定點（實作期裁決）

- canonicalize 是否經過 runtime.client 同一 replay cache —— 已升級為 Lane 1 **證據閘**（先於編碼，判定樹見 §1）。
- `llm_replay_cache.json` 中零 canonicalize 條目的第三解——跨進程 spew；證據閘判定為真時：本任務僅記事件警示與 ROI 重設（不引入跨進程鎖，超出範圍），不影響 coalescing 實作。
