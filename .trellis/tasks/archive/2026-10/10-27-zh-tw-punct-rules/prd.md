# PRD: zh_TW 標點規則落地

## 背景與問題

1. **seg55 起大範圍引號漏失**（55-58、61-63、66、71、76-77、79、81-83、85、87、89-96、98-99、103、109-111…）：譯文 「」 集體消失，前後格式斷裂。review-apply 單段修改無法覆蓋 ~40 段，需先排查根因（polisher / review-fix 迴圈 / postprocess）。
2. **postprocess 標點規範化是大陸規則**：`postprocess/punct.py:29-37` `_convert_quotes` 把 「」→“”、『』→‘’。專案 target 只有 zh_TW（`config.py:352` 預設 `["zh_TW"]`；regional 只支援 `ja->zh_TW` / `zh->zh_TW`），大陸引號規則與 prompt 契約（要求 「」）互相矛盾。
3. **PUNCT_RULE 半吊子台化**：`agents/prompts.py:30-38` 文案指台灣繁體但內文混簡體字（句读/语序/转换），且句讀字串與後續子句黏連（原文 `…；、，` 是清單後接句讀逗號，非重複逗號——2026-10-27 實作時更正）。`render()`（:1510）不分 tgt 全域注入同一條，而 `TARGET_ZH_TW_RULE`（:41）已按 tgt 分流——分流機制存在卻沒用在 punct 上。
4. **注入覆蓋未知**：哪些 prompt 模板有 `$punct_rule` 佔位、哪些標點敏感模板漏了，未經系統性審查。

## 需求

R1. postprocess 標點規範化函式改為 **zh_TW 規則**（不再使用大陸規則）：
  - 日式引號 「」『』 **保留為正典**，不得轉 “”‘’；
  - 英式彎引號 “”‘’ 與直引號 " ' 反向收斂到 「」『』（撇號保留）；
  - 半角 , . ! ? : ; 緊鄰 CJK → 全形 ，。！？：；（保守策略沿用，不傷 9.11、Mr. Smith）；
  - 省略號 ……、破折號 —— 維持；
  - cont 續段引號開閉狀態傳遞機制保留。
R2. `PUNCT_RULE` 拆兩條：`PUNCT_RULE_TW`（台灣繁體，正典引號 「」『』）與現有大陸版 `PUNCT_RULE`（還原為純簡中文案、修掉混體與重複逗號）。`render()` 依 `langprofile.is_tw_target(tgt)` 分流注入；非 zh_TW target 行為不變。
R3. 審查所有 prompt 模板的 `$punct_rule` 覆蓋：產出覆蓋表（模板名 × 有無佔位 × 是否標點敏感），漏的補上。
R4. seg55 引號漏失根因排查：用實際語料（`state/`、translation_history、llm_prompts）定位引號在哪一階段消失（translate / polish / review-fix / postprocess）。只排查記錄，修法依證據另議；本 task 不修歷史語料。

## 約束

- 遵守 LLM 輸出保護原則：不得因長度丟棄 LLM 產出（本案無涉長度上限）。
- system 模板維持全靜態（快取契約），punct_rule 屬靜態字串，不受影響。
- 最小化修改：不順手格式化無關檔案；函式更名（normalize_zh → TW 語義名）屬行為語義變更，隨本次一併處理但明確標注。

## 驗收標準（可觀測）

- A1: `uv run pytest tests/ -k punct` 全綠；postprocess 新增 TW 案例斷言：「」輸入→「」輸出（不變）、“”→「」、halfwidth→全形。
- A2: `uv run python -c "from trans_novel.agents.prompts import render; ..."` 實測：tgt=zh_TW 時 rendered system 含 「」 契約指紋、不含 “ 指紋文案；tgt=zh 時仍含大陸版。
- A3: 覆蓋表存在於本 task `research/`，每個標點敏感模板有裁決（有佔位/補上/明確豁免）。
- A4: seg55 根因報告存在於 `research/`，含語料 file:line 證據；無證據處標 [INFERRED]。
- A5: 既有測試中所有「「」→“”」類斷言同步更新，`uv run pytest tests/` 全綠。
