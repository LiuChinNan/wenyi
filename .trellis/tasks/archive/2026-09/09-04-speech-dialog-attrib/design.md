# Design — Character pragmatics fields + dialog attribution

## 架構與邊界

- 不新增 JSON 檔。兩處擴充既有結構：
  1. `analysis.json` characters 內新增 `pragmatics` 物件（7 欄扁平 schema）。
  2. `Segment.meta` 新增 `speaker / conf / status`（dialog 歸屬）。
- glossary.db schema 不動。代名詞/敬語/語氣標記不進 glossary 主條；pragmatics 另家於 analysis.json。
- 新命令掛既有 CLI 下（對標 `nlp fix` 互動形狀），不另起入口。
- 單格式切換：舊 `speech` 欄視為 legacy 草稿，不加 fallback；analyzer 只產 `pragmatics`。

## 資料契約

### pragmatics（analysis.json characters[] 內）

```json
"pragmatics": {
  "tenor": "權力/親疏/距離：平輩、親近、可直接說話",
  "deixis": "人稱與稱呼：中文用「我/你」，直呼名字，不升格為您/先生",
  "stance": "立場姿態：害羞但願意、吐槽式接受、非支配",
  "act": "言語行為：直接回應、低緩和、少客套",
  "modality": "情態：確定性中等，欲望高，義務低",
  "register": "語域：口語、短句、自然男性青年語感",
  "target_voice": "目標語生成規約：台灣繁中用自然口語；不用老子/本大爺/您；情慾直接但不江湖腔；避免密集語尾詞模仿日文"
}
```

- 7 欄固定、扁平、全為字串；對齊現有 prompt JSON 風格（短 key、少巢狀、示例可直接模仿）。
- guideword 來源：`tenor`=SFL 人際語域；`deixis`=人稱/稱呼/社會指示；`stance`=立場姿態；`act`=speech act + politeness；`modality`=確定/義務/欲望；`register`=正式度/口語度/節奏；`target_voice`=工程層目標語生成規約。
- `target_voice` 必須用 `$tgt_label` 寫，可含具體偏好/禁用詞；不得只重述 source markers。
- 禁止 source echo key：不得再使用 `jishou/keigo/habits` 作 schema 欄位；`俺/アタシ/ぞ/ぜ` 可在欄位文字中作證據，但不是主欄。
- 禁止第二 SSOT：不得另建 `keigo -> target rule` 硬編映射表；translator/reviewer 只讀 `target_voice` 與其他 guideword。
- 逐章抽取經 `normalize_chapter_evidence` 同款三閘（source 命中章源文 / 無控制符 / 白名單）；書級用 MAJOR VOTING 收斂（多數→抽樣 tie-break→LLM 裁決），`note` 同款 rich 策略；不因長度丟欄。

### speaker（Segment.meta 內）

```json
"meta": {"speaker": "与野", "conf": 0.82, "status": "auto"}
```

- `status`：`auto`（AI 預填）/ `confirmed`（人工）/ `unresolved`（判不出）/ `mixed`（一段多聲）。
- `Segment.kind` 不動（仍 text|heading），零遷移；`to_dict/from_dict` 自然序列化。
- 人工 `confirmed` 為最高權威，後續 batch 沿用不重判。

## 資料流

1. prepare/analyze：逐章抽 pragmatics 證據 → vote merge → `analysis.json` 定稿。
2. dialog 標記：掃原文 segment，AI 判 speaker+conf 寫 `meta`（status=auto；低 conf→unresolved）。
3. `speech fix <input> --chapter N`：列該章 dialog 段（seg id＋原文頭＋AI 歸屬＋conf），stdin 選號定 speaker；`--idx <ch>/<seg>` 單錨直標；寫回 `chapters/ch{n}.json`，provenance=human。
4. translation：batch 攜 characters（含 pragmatics）＋本批各 seg `meta.speaker`；prompt 用 `target_voice` 在目標語重生成語氣；unresolved/mixed 段只用書級預設語域。
5. polish/review：同份输入；reviewer 逐句核 tenor/deixis/stance/act/modality/register/target_voice，發現即改寫。
6. QA：僅告警計數 `pragmatics_mismatch: n`，exit 0，不阻斷。

## 相容與遷移

- 舊 state 缺 `pragmatics`/`meta.speaker` 即視為 unresolved 路徑，管線行為與今日一致。
- 舊 `speech` 欄不讀、不轉、不相容；重跑 prepare/analyze 生成 `pragmatics`。這是單格式收斂，避免雙格式漂移。
- 回滾：刪 pragmatics 欄＋清 meta 鍵即回舊行為；`speech fix` 未跑過的書零影響。

## 權衡

- segment 級捨句級精度：一段多角（地之文夾台詞）判 mixed 走預設，首版不處理句級切分（對齊/回填全鏈改，留後續）。
- 7 欄扁平捨深巢狀：保留語言學 guideword，但合併 power/distance/affect 等子維度，降低 prompt JSON 退化與投票成本。
- target_voice 存檔捨硬編映射：翻譯決策直接落目標語規約；新增語向由 analyzer 產該語向規約，不另建 source-language enum 映射表。
- QA 告警捨阻斷：首版誤攔率未知，先觀測計數再決定是否升級阻斷。

## 運營

- 冪等：`speech fix` 重跑同值覆寫；`confirmed` 不被 AI 重填覆蓋（只升 auto→confirmed，不降）。
- 觀測：events 記 `speech_fix`（ch/seg/speaker/provenance）與每批 `pragmatics_mismatch` 計數。
