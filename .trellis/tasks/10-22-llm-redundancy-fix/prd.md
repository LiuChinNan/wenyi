# LLM 重複請求修復：race 閘 / prompt 重排 / 批合併

## Goal

消滅 log 實證的 LLM 重複請求浪費與其根因，並導入低風險批合併。
證據源：`.trellis/workspace/LiuChinNan/research/2026-1022-llm-request-redundancy-review.md`（三輪深查）、
`state/那些年_属于我的校园女神_改写/llm_request_logs.jsonl`（4137 對）、`llm_replay_cache.json`（404 條，零 canonicalize 條目）。

## Requirements（按風險序，全部為已接受 findings）

### R-M1a canonicalize race 閘（client 層 in-flight coalescing + 輪級守衛）
- 實證：2026-10-22 `REQ 14:10:54 → put 14:11:10 → REQ 14:11:12 同 key 仍真打 provider`、
  `14:04:05 → 14:10:52 空回應（錯誤路徑不 put）`、`05:36:25/39/54 三連同文、同秒 5 連 Translator（1 演 + 4 memo）`。
- replay cache `put` 在回應完成後執行 → **in-flight 併發窗口內同 payload 全穿透**。
- cache 檔零 canonicalize 條目 → 存在 client instance 異構或跨進程持有各自快取的疑點，實作時先驗證（`grep -n "set_replay_cache"` 呼叫面）。
- 修法：`LLMClient.complete` 增加 in-flight 并發合併（同 key 併發呼叫等待第一筆完成後回放，事件 `llm_inflight_coalesced`）；canonicalize reconcile 輪加單飛閘（同輪已有 in-flight canonicalize → 等待/復用），錯誤回應仍不回放（保持 only-success put 契約）。

### R-M1b prompt 穩定區前置重排（模板重排，近零語意變化）
- 實證：當前模板序為 動區（char_sources/term_sources delta 名單）在前、穩定區（124k manual map + 38k aliases + 24k sampling）在後 → vLLM chained-block prefix cache 每次失效，79 次呼叫 10.3M chars 幾乎全 miss。
- **對抗性審查擴大**：單叢 voteMerge 模板同構排序問題（2015+601 請求類）。
- 修法：`CANONICALIZE_USER`、`VOTE_MERGE_CHARACTER`（單叢主路徑）、`VOTE_MERGE_TERM` 一併重排為 穩定區在前、delta/canonical+evidence 也就是動區最後；不改任何語意文字與 schema，僅調 render 次序。誠實註記：非位元組級零行為變化（recency 效應），以既有回歸測試 + 實跑對拍為邊界。

### R-R4 glossary render dedup
- 實證：已有對照表 render 出重複 cluster 列（如 小傑/林穎兒 ×2）。
- 修法：render 前依 source 鍵 dedup（保留首現）；僅渲染層，不動 glossary.db。

### R-M3 vote_merge_term 批合併（低風險試金石先行）
- 實證：601 requests / user_avg 5.9k，一詞一請求；固定板 + thinking floor 每呼叫重付。
- 修法：批 10-20 詞/請求，輸出陣列 keyed-by-source；逐詞 count assert + 局部 salvage（批內單詞解析失敗不連坐，走既有 fallback）；max_tokens 隨批放大（不得截斷，LLM 輸出保護原則）。

### R-M2 vote_merge_character 批合併（fallback-only 折衷）
- 實證：2015 requests（71 叢 × 多輪 fallback 重投）為最大請求類；叢間互抄為實證品質風險（「与野。波多江」拼垃圾史）。
- 修法：**僅打包同輪 fallback 的叢**成一個修補請求（批 6-12 叢）；主 merge 維持單叢不動；逐叢 canonical 限定 + 驗證 gate（source 必須命中該叢 canonical 名之一）+ count assert + 批內局部 salvage。

### R-R2 usage 計量修補（stretch，田間低優先）
- 實證：cache_hit_rate=0.0 為計量缺口（vLLM `/metrics` 實測 67% 命中，`prompt_tokens_details: null`）。
- 修法：`_openai_compatible` 現已讀 `cached_tokens`（null 時為 0，不破壞）；本項僅在 usage_summary 增註「vLLM 需以 `/metrics` 核算」提示與文件註記，不做跨進程 metrics poll。後續若 provider 升級回填 `prompt_tokens_details` 自動生效。

## 不做什么（Out of Scope）

- 跨階段「project init mega 合併」：因果序擋死（書 >180k window、extractor 需譯文、canonicalize 需全 raw 集）——見 research 三輪章。
- M4 翻譯批距（1800→3600+）A/B：僅 config 實驗，不屬本任務代碼改動。
- R5 雙鍵 translator+extractor 同請求：品質契約重，另案。
- 為 prompt 改動新增專門單元測試（既有回歸測試守衛 byte-identical / 子串斷言）；確定性邏輯（coalescing、dedup、批 parse、count assert）照常寫測試。
- 不碰 `trans_novel/config.yaml`（現跑 runtime 用根目錄 `./config.yaml`）。

## Acceptance Criteria（可觀測）

1. **M1a**：併發同 key 測試（測試檔內模擬兩線程同時 `complete` 相同 payload，且已有 in-flight）→ 第二呼叫不觸發 provider（計數器=1），事件 `llm_inflight_coalesced` 出現；錯誤回應不會被 in-flight/成功快取回放（既有 only-success 測試全綠）。canonicalize 輪級：同輪重入不重送（單飛閘單元測試）。
2. **M1b**：三個模板（CANONICALIZE_USER、VOTE_MERGE_CHARACTER、VOTE_MERGE_TERM）重排後輸出含全部原有 Section（穩定區先、動區最後）；既有回歸測試（含 byte-identical / canonicalize 相關）全綠或按契約更新；`pytest` 全綠。
3. **R4**：構造含重複 cluster 的 glossary render 輸入 → 渲染結果無重複列（dedup 單元測試）。
4. **M3**：批化後單元測試：N 詞輸入 → 輸出 count == N；單詞壞 JSON → 該詞走 fallback、其餘詞照常入庫；長批不截斷（max_tokens 依批放大）。既有 terms 測試全綠。
5. **M2**（條件制）：Go/No-Go 閘通過（M3 無品質回歸 + fallback 重投仍是主要殘餘浪費）才開工；僅 fallback 叢入批；主 merge 路徑行為不變（既有測試不動即綠）；批內叢閘測試（source 未命中 → 叢局部 fallback）。
6. **R2**：usage_summary 增註出現（不含 cache hit 假數）。
7. 全域：`uv run ruff check` + `uv run pytest` 全綠；`git status` 僅含本任務檔案。

## Constraints

- 台灣中文文檔/註解；識別符英文。
- 禁 push/PR/commit（Phase 3.4 一併呈報待主上確認）。
- 一次只派一個實作/check agent（串行 lane）。
- LLM 輸出不得因長度丟棄/截斷（`llm-output-preservation.md`）；批化必須同步放大 max_tokens。
