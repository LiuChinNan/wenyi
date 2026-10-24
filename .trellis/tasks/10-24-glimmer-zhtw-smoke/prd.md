# muse glimmer 30b zh_TW output smoke test

## Goal

確認 vLLM 自託管的 muse glimmer 30b 能輸出 zh_TW（台灣繁體＋在地用語），而非通用 zh／簡體或大陸用語。現況仍用 Qwen 3.5-27B（`config.yaml` openai-compatible `localhost:18001`，實測 `/v1/models` 僅有 `Qwen3.5-27B`＝`Huihui-Qwen3.8-27B-abliterated-NVFP4`），本任務只加 smoke test，不切換預設模型。

## Requirements

- 新增 pytest real-call smoke test（直調 `VLLMClient.complete`，測模型裸能力，不走 Translator／prompt＋glossary 注入）。
- 連線：`provider=vllm`，`base_url=http://localhost:18001/v1`（與現 config 同址）。
- 模型選擇（TDD 基線）：未設 `GLIMMER_MODEL` 時測已部署模型（現況 `Qwen3.5-27B`，已驗證 5 案全綠）；明確設置 `GLIMMER_MODEL=<id>` 時測指定模型，未部署則 skip。切換後以 `GLIMMER_MODEL=<glimmer-id>` 跑同一測，不改碼。
- 斷言兩層（詞表來源＝`../github.ai.translate.localization-tw/references/vocabulary.md`＋`linguipedia-cross-strait.md`）：
  1. 字形層：輸出為繁體，無簡體殘留。
  2. 用語層：11 必過樣本——5 IT（軟體／硬體／程式碼／網路／伺服器／資料庫／影片／資訊／計程車／捷運）＋5 校園中長句（大陸 師兄師姐師弟師妹 → 台灣 學長學姐學弟學妹）＋1 球類運動（枱球／台球 → 撞球；桌球在台灣指 table tennis，不可混用）。
- 公平性：system prompt 不含答案映射（只說轉為台灣繁體）；`temperature=0` 貪婪解碼，測模型知識不測採樣運氣；學姊／學姐皆接受。
- 測試檔標記 `@pytest.mark.slow`＋`integration`，預設 suite 可用 `-m "not slow"` 跳過；無 endpoint 時 `pytest.skip`，不失敗。
- 不動現有 `config.yaml` 預設模型；不提交 key／內網資訊，全經 env 注入。

## Acceptance Criteria

- [x] `tests/test_glimmer_zhtw_smoke.py` 存在，檔頭註明執行方式：`uv run pytest tests/test_glimmer_zhtw_smoke.py -s`（預設測已部署模型）；切換後 `GLIMMER_MODEL=<glimmer-id>` 指定測 glimmer。
- [x] Qwen 基線（TDD green）：預設＋`GLIMMER_MODEL=Qwen3.5-27B` 皆 10 樣本全過、零簡體字（`temperature=0` 下連跑 2 次皆綠）。
- [x] 已知 Qwen 缺口（TDD red，待 glimmer 驗證）：球類 `枱球→撞球` 一案 Qwen 輸出 `桌球`（台灣指 table tennis，錯項運動），測試嚴格判紅；glimmer 目標 11/11 全綠。
- [x] `GLIMMER_MODEL=muse-glimmer-30b` 未部署時 skip，不失敗、不污染既有 suite。
- [ ] glimmer 驗收（待）：同一測 11/11 全綠。
- 實測紀錄（2026-10-24，served 名 `Qwen3.5-27B`、權重 `Muse-Glimmer-30B-Abliterated-Aggressive-NVFP4`，temperature=0 公平 prompt）：glimmer 3/11——僅傳統化、不做台灣用語轉換（代碼／打車／地鐵／師兄師姐／考研／桌球全殘留；第 7 案甚至殘留簡體 `师`）。同條件 Qwen 10/11。thinking 開關（qwen/openai 方言 high）輸出逐字相同、仍 3/11——server 端似忽略 thinking 旗標。注意：此為裸模型直調；生產走 Translator＋glossary 注入，結論僅限參數內知識。
- [x] `uv run pytest tests/ -m "not slow"` 全綠（2026-10-24：2047 passed）。

## Notes

## Decision（2026-10-24，主上裁決：暫守 Qwen 結案）

- 裸模型直調（公平 prompt，temperature=0）：Qwen 10/11，glimmer 3/11；thinking 開關無效。
- 生產路徑（Translator＋glossary 注入）未測——裸測差距過大（3/11 vs 10/11），先不切換。
- smoke test 保留作迴歸門檻：glimmer 任何時候 11/11 全綠＋預設 suite 全綠，方可重提切換。

- 定位為「模型能力 smoke／integration」，非 prompt 回歸（遵循 ORCHESTRATION：不為 prompt 新增斷言式單元測試）。
- 詞表示例（來自 sibling project，可在 implement 時凍結子集）：
  - 軟件→軟體，硬件→硬件？→硬體，代码→程式碼，网络→網路，服务器→伺服器，数据库→資料庫，视频→影片，信息→資訊／訊息，出租车→計程車，地铁→捷運。
- 實測 endpoint 現況：`curl localhost:18001/v1/models` 僅回 `Qwen3.5-27B`，故初版 test 須以 skip-first 寫法落地，待 glimmer 部署後再跑真斷言。

## Open — 待 start 前確認

1. `GLIMMER_MODEL` 正式 ID？（部署後提供，如 `muse-glimmer-30b` 或 HF repo 名）
2. thinking／reasoning 開關？（Qwen 檔位用 `thinking:true`；glimmer 是否需要 `request_overrides`？先預設不開，有問題再調）
3. 檔名＋marker：`tests/test_glimmer_zhtw_smoke.py`＋`slow` 可否？
