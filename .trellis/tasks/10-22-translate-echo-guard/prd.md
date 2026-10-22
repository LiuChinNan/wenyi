# PRD：translate 對話段簡體 echo 守衛

## 問題（實證，非空想）

- `state/那些年_属于我的校园女神_改写/chapters/ch24.json`：30 段 `kind=text` 的
  `target.strip() == source.strip()`（簡體原文照抄成 target），檔案 10-22 02:21 落盤。
- 舊碼日誌證據：14:12:23 Translator 批次回應開頭整段 echo 簡體；
  14:16:23–14:17:39 單段重試通道連續回簡體 echo（回應 85–1873 chars）。
- 對照：15:30:18 新碼批次 29/29 全部正常 zh-TW，零 echo → echo 是 LLM 行為 +
  寫入層無守衛，非 prompt 改動問題。

## 需求

translate 批次結果寫入 `Segment.target` 前（以及既有單段重試通道）：

1. **守衛**：`kind=="text"` 且 `target.strip()==source.strip()` 且中文字符數>6
   → 判定 echo 失敗，**不寫入**該段，走既有單段重試。
2. **重試一次**：重試回應若為正譯 → 正常寫入；仍 echo → 拒寫入
   （target 留空），log `translate_echo_rejected` 事件（段落 index + 原因）。
3. **不中斷**：拒寫段不 abort 管線（Agent 契約：失敗不中斷；etal 段下次
   resume 再補）。
4. **白名單例外**：heading/meta/目錄類段落不套守衛（target==source 合法）。

## 驗收

1. 單測三態：正常譯→寫入；echo→重試後正譯→寫入；echo 兩次→拒寫+事件+target 空。
2. `uv run pytest tests/test_translation* ruff tests` 相關回歸全綠；ruff clean。
3. 重跑書（e2e）時 ch24 命中段不再出現簡體 target==source（口服項，隨父 task e2e 驗證）。

## 不做

- 不動 prompt 模板（echo 是 LLM 對短對話段的行為；prompt 修屬回歸守衛償層另議）。
- 不回填歷史 ch24 30 段（下次 resume 命中空 target 自然重譯；手動迴另議）。
