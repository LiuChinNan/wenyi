# PRD：情緒增益檔位 emotion_gain（config 三檔 + 六模板注入 + 雙檔驗證）

## 背景

2026-10-26 review 誤判案例（ch5 seg40）暴露系統性規則缺口：

- 原文：`嗚呼……と覚悟を決める俺に向かって、彼女は尋ねてきた。`
- 舊譯：`正當我抱著「啊……完了……」的覺悟時，她開口問了。`
- reviewer 依 `added`（.prompts.py:260「译文凭空增加原文没有的信息」，無豁免條款）刪成 `啊……`。

診斷（已證據確認）：translator / reviewer / review_agent 模板都注入了
`PRAGMATIC_FAITHFULNESS` + `JA_PRAGMATIC`（render() :1454-1455 實測驗證），但
兩個區塊內容都沒有「情緒顯化」判準；reviewer 端的 `added` 定義、
`TARGET_ZH_TW_RULE`「不得加入原文沒有的語氣」、語用段只談「損失」，
三件事都壓向字面保守，故 systemically 反情緒顯化。

主上裁示（2026-10-27）：忠實≠1:1。主上速讀、情緒字眼捕捉弱，需要可配置的
情緒放大檔——譯文讀者心理反應要能被瞥見。故本任務把「翻譯強度」升為
一等公民：config 三檔，全系統共享，爭執（嚴 vs 鬆）以檔位消除。

## 需求

R1. `config.yaml` 新增 `emotion_gain` 檔位，三值：
    - `faithful`（預設；現狀行為＋低承諾判準，見 D2）
    - `amplified`（允許並鼓勵把原文形式手段——感嘆詞/省略/拖音/破折/句末助詞——
      承載的心理狀態顯化為目標語具體語言；例 `あっ……→糟了……`、
      `嗚呼……覚悟→「啊……完了……」`）
    - `loud`（在 amplified 基礎上再加強顯化強度；供速讀/R-18 高氛圍段）
R2. 事實層三檔皆禁放大：不得新增人物/因果關係/時空/數量等可驗證命題、
    不得定型曖昧指涉。放大只作用於情緒/語用層。
R3. 六模板注入：translator / polisher（含 drill、expand）/ reviewer /
    review_agent / review_arbiter / review_fixer 依檔位取得對應判準段。
R4. reviewer 的 `added` 裁決與 arbiter 的 added 證據閘依檔位運作：
    - amplified/loud 檔：形式承載情緒的顯化不算 added
    - faithful 檔：仍報 added（現狀＋低承諾閘強化）
R5. 驗證：構造集雙檔（faithful vs amplified）對照驗證（見 A3）。
R6. 修掉 prompts.py:127-128 過時註解（稱 ja_pragmatic 被強制空串）。

## 約束

- 前綴快取契約：改動全為 system 模板內靜態常數文案，每 run 恆定；
  禁止 per-batch/per-segment 動態注入（遵循 prompts-conventions §快取）。
- ORCHESTRATION 約束：不為 prompt 模板新增單元測試檔；注入接線與
  config 解析屬確定性邏輯，可由既有 pytest 守衛或新增少量非 prompt 測試。
- 全繁體中文文案、檔位值為英文字串（faithful/amplified/loud）。
- 預設 `faithful`：不改變未配置使用者的現狀行為。
- glossary refine 不注入（術語不承載情緒；YAGNI）。

## 驗收標準（可觀測）

A1. `uv run python -c` render smoke：六模板（faithful 與 amplified 各一次）
    均含對應檔位判準段關鍵子串；faithful 文案不含 amplified 關鍵字。
A2. `uv run ruff check trans_novel && uv run pytest tests -x -q`（或現行
    full-suite 命令）通過；config 非法檔位值 fail-loud（ValueError）。
A3. 構造集雙檔驗證（≥15 對日中對照×faithful/amplified×≥3 次）：
    - amplified 檔：感嘆詞顯化類（`嗚呼→完了`、`あっ→糟了`）不再報 added
    - 三檔：命題型增譯（新增因果、指涉定型、時空/數量新增）全攔
    - faithful 檔：行為與任務前 reviewer 一致（同構造集錯誤集不劣化）
    - 三檔：missing（情緒被抹平）檢出不降
A4. ch5 seg40 在 `amplified` 檔下重跑 review：不再產生 added 建議；
    （基線如有 shadow 變更，由主上確認是否回復舊譯。）
A5. `emotion_gain` 進 metrics 事件（沿 metrics.py:147 honorific_strategy 先例），
    保留 trace 能力。

## 不做（out of scope）

- 程式碼啟發式後過濾 added issue（oracle 砍：正則分不出 `あっ→糟了` 型真增譯）
- issue 類型拆分 added-fact/added-pragmatic（YAGNI；真實語料證實需要再拆）
- numeric factor（1.2/1.5）進 prompt；用命名檔位
- glossary refine 注入、drill 之外的 analyzer 類 agent 注入
- "完了" 在 ch5 的最終取捨裁決（屬 amplified 檔驗證結果輸出，由主上定案）
