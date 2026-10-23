# Lane 1 證據閘 — M1a race 閘判定（編碼前必做）

> 對應 design.md §1「證據閘（先於 coalescing 編碼）」與 implement.md Lane 1 第一項。
> 判定樹：異構 instance → 統一走 runtime.client（M1a 修復主體）；跨進程可疑 →
> coalescing 照做，但 ROI 預期重設並記入本檔；不引入跨進程鎖（design §6.1 停損規則）。

## A. set_replay_cache 三呼叫點核對（file:line）

| 呼叫點 | 檔案:行 | client instance | 進程 |
|---|---|---|---|
| pipeline 主鏈 | `trans_novel/pipeline/runtime.py:157` | `runtime.client`（`build_client(config)`，runtime.py:129；analyzer/synopsizer/translator/reviewer/polisher/extractor/… 全部共用，runtime.py:132-140） | pipeline 命令進程（prepare/translate 等，cli.py:1537/1774 `PipelineRuntime(config, client=build_client(config))`） |
| speech web | `trans_novel/cli.py:1446` | 本地新建 `build_client(config)`（cli.py:1436）→ 該 web server 進程專用 | web server 長駐進程 |
| glossary refine | `trans_novel/cli.py:2143` | 本地新建 `build_client(config)`（cli.py:2134） | refine 命令進程 |

**判定：異構 instance 存在（跨進程層）**：
- pipeline 進程內：單一 client（runtime.client），所有 Agent 共用 → in-flight coalescing 在該進程內完全生效（wave 並行 `_map_chapter_evidence` 的並發 LLM 呼叫會命中 coalescing）。
- web server / refine 各為獨立 OS 進程，各持 client + 各持一份**內存** replay cache（初始化時從
  `state/<book>/llm_replay_cache.json` 載入，`trans_novel/llm/replay_cache.py:104`）；
  跨進程僅能透過「已 flush 的 JSON」分享，內存副本會 stale。

## B. canonicalize 全鏈核對（無旁路 client）

- `understanding.py:1303` → `self._runtime.analyzer.canonicalize_sources(...)`
- `analyzer.py:1661` `canonicalize_sources` → `analyzer.py:1720` `self._ask_json(system, user, tier="cheap", default=None)`
- `agents/base.py:26-86` `Agent._ask_json` → `client.complete_json` → `LLMClient.complete`（base.py:97）

**結論：全鏈走同一 `runtime.client`，無旁路 client。** ✅

## C. 判定樹結論 + ROI 重設記錄

- **異構 instance → M1a 修復主體 = `LLMClient.complete` 的 in-flight coalescing**（同進程併發同 key 合併；
  05:36:25/39/54 三連同文、14:10:54→14:11:12 18 秒間隔重複送 → 同進程併發/重入窗口，coalescing 可消滅）。
- **跨進程疑點成立**：`state/…/llm_replay_cache.json` 零 canonicalize 條目 + 14:11:12 的 miss 發生在
  14:11:10 put 之後 → 與「web/refine 進程持有初始化時載入的 stale 內存 cache 副本」一致。
- **ROI 預期重設（本檔即記錄）**：
  - coalescing 只解決**同進程 in-flight 窗口**（05:36 三連、14:10/14:11 18 秒重複送）。
  - 跨進程重複（web server / refine 進程各持 stale cache）不在本任務範圍——**不引入跨進程鎖**
    （design §6.1 停損規則：跨進程為主因時 coalescing 照做、ROI 重設、不引入跨進程鎖）。
  - 後續可選：進程啟動時重載 cache 檔 / 各進程 flush 頻率加高（另一 lane / 下輪）。

## D. provider 逾時值來源（wait timeout 依據）

- `LLMConfig.timeout` 預設 600 秒（`trans_novel/config.py:150`、:25 doc 預設 600）；
  OpenAI-compatible 家族經 `OpenAI(..., timeout=self.cfg.timeout)`（`_openai_compatible.py:200`）；
  Gemini 用 `cfg.timeout * 1000` ms（`gemini.py:193`）。
- 實證 14:04 空回應 ~7 分鐘（接近 600s 逾時量級）→ in-flight wait timeout = provider_timeout + 30s slack。
- 實作：`LLMClient.provider_timeout` 由 provider `__init__` 設值（OpenAI-compatible 基類 + Gemini），
  base 未設時回退 600 常數；wait = provider_timeout + 30。
