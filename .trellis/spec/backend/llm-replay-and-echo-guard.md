# LLM 請求重放守衛：位元組級 memoize + translate echo guard（2026-10-22）

> 兩條契約同源於 onethree 校園女神書實測日誌審查（909/3268 = 27.8% 位元組級
> 重複請求、16.8MB chars 浪費；ch24 30 段 target==source 簡體 echo）。
> 證據與 file:line 錨點見
> `.trellis/tasks/10-22-vote-replay-memoize/research/llm-redundancy-analysis.md`。

---

## §1 根因：vote source-mismatch 門檻誤判 fallback 燒錄環

- `vote_merge_character` / `vote_merge_term` 的 `source_mismatch` 判定
  **必須簇感知**：known names = {source} ∪ aliases ∪ {base.source} ∪ 章證據
  source 字面（`_known_source_names`，analyzer.py）。
- 判死的唯一條件 = llm_source 與**全部** known names 都 `_source_matches` 不中。
- LLM 回簇內非 canonical 名（alias / 抽樣 base.source / 證據字面）→
  **強制正名** `data["source"] = source` 後走正常合併路徑；source 欄仍受
  `_source_form_on_accept`（源文本字面契約）管轄，digest keying 不動。
- 為何關鍵：fallback → digest 永不推進（R3 follow-up 設計：失敗不寫指紋）
  → 輸入未變 → digest 相同 → 逐章 reconcile 重發同一請求 → 同一門檻再死。
  實測 `老陈` 同一 digest `merged` 事件 30+ 次、vote fallback 1,505 次。
- **教訓**：「失敗不寫指紋、下輪重試」是正確設計；壞在誤把可救的回應判死。
  任何 gate 的死路徑都要問一句：成功率為零時會不會形成逐章重放環？

## §2 LLM 位元組級 replay memoize（保險層）

- `LLMClient.complete` 入口 memoize：key =
  sha256(stage|tier|json_mode|max_tokens|messages canonical json)
  （`trans_novel/llm/replay_cache.py:build_replay_key`）。
- **契約語意**：同一 payload 必同答案——位元組級重放，不截斷、不設輸出長度
  上限（llm-output-preservation.md 照適用；memoize 是重放非丟棄）。
- 只有**成功回應**才 `put`（失敗/raise 不入快取，避免污染下輪重試）。
- 命中時照樣成對寫 log（request/response 各帶 `memoized: true`）+
  `llm_replay_hit` 事件——log 只增不斷，重複率統計仍可算。
- 持久化：`state/<book>/llm_replay_cache.json`，原子寫（同構
  `write_json_atomic`，本地實作避免 llm → pipeline 循環 import）；
  `flush_every=16` 批次落盤 + **`usage_summary()` 為確定收尾點 flush**
  （各 CLI 命令收尾都打用量快照；未達 16 批閾值的尾巴 key 由此落盤）。
  實證教訓：單批 run（只 1 筆 put）無收尾 hook 時快取整批丟失。
- 綁定面：`PipelineRuntime.bind_llm_events()`（prepare/translate 主鏈）、
  web、glossary refine。散置單發命令（srt/glossary review/merge 等）
  漏綁屬可接受（不故障，僅少省錢）；要補時走同一 `set_replay_cache`。
- `config.llm.replay_cache`：CLI 預設**開**；測試顯式關（`enabled=False`
  或 config 置 False，避免 fake provider 測試被快取短路）。
- 限界：位元組級 = 手動 prompt 同字重跑會重放上輪答案（契約記載，可接受）。

## §3 translate 對話段簡體 echo 守衛

- 問題：短對話段 LLM 把簡體源文原樣照抄成 zh-TW target；寫入層原無守衛
  → 簡體進 epub（實證 ch24 30 段；14:12:23 批次 echo、14:16–14:17
  單段重試連續 echo）。
- 純函數守衛 `_is_source_echo(source, target)`
  （`trans_novel/pipeline/translation.py`）：去空白相等 **且** 源文 CJK 字符
  數 **> 6** 才判 echo（`少喝点，少喝点` 6 CJK 是邊界不觸發，單測覆蓋）。
- 調用處另行 gating `kind=="text"`——heading/meta/TOC 類 target==source 合法。
- 三態：批內正譯 → 直接寫；echo → 走既有單段重試**一次**；重試仍 echo →
  **拒寫**（target 留空）+ `translate_echo_rejected` 事件
  （chapter/segment/reason），**不中斷管線**；拒寫段 target 空，
  下次 resume `_resume_batches` 自然重譯（自愈，non-manual 迴圈）。
- 共用入口：`_apply_segment_target`（寫入 + polished=False + nlp_digest），
  正常與 echo 重試兩路都走它，避免旗標語意分叉。
- 回填歷史存量（本 task 已做）：掃 `chapters/ch*.json` 全部 text 段
  target==source（>6 CJK）→ target 置 None（備份於系統 temp
  `chapters_bak_1022`）；共 39 段 11 章。守衛只防未來，存量要顯式清。

---

## 品質清單（改動此契約區時自查）

1. gate 死路徑的「重試環」審查（§1 教訓）。
2. memoize hit/put 鎖序 + 只成功放 put + 日誌成對性（§2）。
3. echo 守衛閾值/白名單單測三態全綠（§3）。
4. 涉及 digest keying 的 source 欄寫入只能經 `_source_form_on_accept`。
